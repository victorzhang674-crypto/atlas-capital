"""Stage 40 Task 7 (plan R1-R8, R13, R15, R16, D8): the Event-Driven pod end to end on the
earnings world (`event_world`), its PM on FakeLLM and the real light research graph on fake
analysts. The acceptance criteria: a valid proposal offline, and **event exits trigger at
horizon** (each trade kind opened, the pod advanced session by session)."""

import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from event_world import (
    AGENT,
    CONFIG,
    DAY,
    POD,
    LightSpy,
    answer_from_prompt,
    build_event_world,
    draft,
    ed,
    event_pm,
    event_pod,
    listed,
    window_end,
)
from pm_helpers import user_text
from view_helpers import CAL

from atlas.agents.pods.base import PodBook, PodContext
from atlas.agents.pods.event_driven import (
    EventAction,
    EventBook,
    EventDrivenPod,
    EventSide,
    EventTrade,
    TradeKind,
    _World,
    event_book_fingerprint,
    event_driven_factory,
    never_confirmed,
)
from atlas.agents.pods.mandate import mandate_violations
from atlas.core.audit import AuditLog, EventType
from atlas.core.config import AtlasConfig
from atlas.core.errors import ConfigError, DataError, OrchestrationError
from atlas.core.run_context import run_context
from atlas.core.storage import Lake
from atlas.data.view import DataView
from atlas.llm import FakeLLM, LLMGateway
from atlas.orchestration.light_research import LightResearch, LightResearchGraph

L, S = EventSide.LONG, EventSide.SHORT
OPEN_ALL = {"NVDA": L, "AAPL": S, "MSFT": L, "JPM": None, "BAC": S}
"""One trade of each kind: pre-event longs (NVDA on an estimated date, MSFT), a pre-event short
with unconfirmed borrow (AAPL), a drift long (JPM) and a drift short (BAC) whose next earnings
come before its drift horizon."""

JPM_EXIT = min(CAL.offset(DAY, 21), CAL.offset(window_end(2), 60))
EXPECTED_EXIT = {
    "MSFT": date(2024, 5, 6),  # BMO 05-06: the reaction session
    "AAPL": date(2024, 5, 8),  # AMC 05-08 reacts 05-09: a short is out at the close before
    "NVDA": date(2024, 5, 14),  # estimated AMC 05-08: reaction 05-09 + the 3-session margin
    "BAC": date(2024, 5, 14),  # drift short: out before its 05-15 BMO earnings
    "JPM": JPM_EXIT,  # drift long: 21 sessions after entry
}
EARLIEST_REACTION = {"AAPL": date(2024, 5, 9), "BAC": date(2024, 5, 15)}


@pytest.fixture(scope="module")
def lake(tmp_path_factory: pytest.TempPathFactory) -> Lake:
    return build_event_world(tmp_path_factory.mktemp("event-pod"))


def _ctx(lake: Lake, day: date = DAY, config: AtlasConfig = CONFIG, **kwargs: Any) -> PodContext:
    return PodContext(DataView(lake, day, config), **kwargs)


def _check(report: Any, pod: EventDrivenPod, lake: Lake, day: date = DAY) -> None:
    members = pod.universe_members(_ctx(lake, day))
    book = pod.book_on(day)
    assert mandate_violations(report.proposal, pod.mandate, universe=members, book=book) == ()
    weights = report.proposal.target_weights or {}
    assert all(abs(w) <= 0.015 + 1e-12 for w in weights.values())
    assert report.proposal.views == ()


def _fill(pod: EventDrivenPod, report: Any, day: date) -> None:
    """The fills at the close: the pod's book becomes the proposal's weights."""
    pod.set_book(PodBook(POD, day, dict(report.proposal.target_weights or {})))


# --- a valid proposal offline -----------------------------------------------------------------


def test_a_valid_proposal_offline(lake: Lake) -> None:
    spy = LightSpy()
    fake = FakeLLM({AGENT: answer_from_prompt(OPEN_ALL, conviction=0.8)})
    pod = event_pod(fake, spy=spy)
    report = pod.propose_report(_ctx(lake))
    _check(report, pod, lake)
    weights = report.proposal.target_weights
    assert weights == pytest.approx(
        {"NVDA": 0.004, "AAPL": -0.004, "MSFT": 0.004, "JPM": 0.012, "BAC": -0.012}
    )
    assert report.proposal.pod == POD and report.proposal.as_of == DAY
    details = report.details
    assert details["pm_status"] == "ok" and details["pm_error"] is None
    assert details["pre_candidates"] == ["NVDA", "AAPL", "MSFT"]  # by mean |CAR|
    assert details["post_candidates"] == ["JPM", "BAC"]  # by PEAD confidence
    assert spy.symbols() == {"NVDA", "AAPL", "MSFT"}  # only the pre-event names researched
    live = {t["symbol"]: t for t in details["live"]}
    assert {s: date.fromisoformat(t["exit_by"]) for s, t in live.items()} == EXPECTED_EXIT
    assert live["NVDA"]["kind"] == "pre" and live["JPM"]["kind"] == "post"
    assert "Opened:" in report.proposal.rationale
    assert listed(fake.calls[0]) == {
        "NVDA": "pre-event",
        "AAPL": "pre-event",
        "MSFT": "pre-event",
        "JPM": "post-event",
        "BAC": "post-event",
    }


def test_xom_under_the_floor_and_a_non_shortable_short_drift_are_not_candidates(
    lake: Lake,
) -> None:
    report = event_pod(FakeLLM({AGENT: answer_from_prompt({})})).propose_report(_ctx(lake))
    assert "XOM" not in report.details["post_candidates"]
    assert "PFE" not in report.details["post_candidates"]
    assert report.proposal.target_weights == {}


# --- event exits trigger at horizon -----------------------------------------------------------


def test_event_exits_trigger_at_horizon(lake: Lake) -> None:
    fake = FakeLLM({AGENT: answer_from_prompt(OPEN_ALL)})
    pod = event_pod(fake)
    report = pod.propose_report(_ctx(lake))
    _fill(pod, report, DAY)
    assert set(report.proposal.target_weights or {}) == set(EXPECTED_EXIT)
    fake.add(AGENT, None, answer_from_prompt({}))  # from now on: hold, open nothing
    day = DAY
    seen_exit: dict[str, date] = {}
    while day < JPM_EXIT:
        day = CAL.next_session(day)
        report = pod.propose_report(_ctx(lake, day))
        _check(report, pod, lake, day)
        weights = report.proposal.target_weights or {}
        for symbol, exit_by in EXPECTED_EXIT.items():
            if day < exit_by:
                assert symbol in weights, (symbol, day)
            elif day == exit_by:
                assert symbol not in weights and symbol in report.proposal.exits, (symbol, day)
                assert "hard exit" in report.details["closed"][symbol]
                seen_exit[symbol] = day
            else:
                assert symbol not in weights, (symbol, day)
        # a short with unconfirmed borrow is never held on its earnings reaction
        for symbol, reaction in EARLIEST_REACTION.items():
            if day >= reaction:
                assert symbol not in weights
        _fill(pod, report, day)
    assert seen_exit == EXPECTED_EXIT


def test_a_confirmed_borrow_holds_the_short_through_the_announcement(lake: Lake) -> None:
    fake = FakeLLM({AGENT: answer_from_prompt({"AAPL": S})})
    pod = event_pod(fake, shortability=lambda symbol: symbol == "AAPL")
    report = pod.propose_report(_ctx(lake))
    (trade,) = report.details["live"]
    assert trade["symbol"] == "AAPL" and trade["exit_by"] == "2024-05-09"
    assert trade["borrow_confirmed"] is True


def test_a_skipped_day_still_exits_overdue_trades(lake: Lake) -> None:
    fake = FakeLLM({AGENT: answer_from_prompt(OPEN_ALL)})
    pod = event_pod(fake)
    _fill(pod, pod.propose_report(_ctx(lake)), DAY)
    fake.add(AGENT, None, answer_from_prompt({}))
    later = date(2024, 5, 20)
    report = pod.propose_report(_ctx(lake, later))
    assert set(report.proposal.target_weights or {}) == {"JPM"}
    closed = report.details["closed"]
    assert set(closed) == {"MSFT", "AAPL", "NVDA", "BAC"}
    assert all(reason.startswith("overdue") for reason in closed.values())
    assert set(report.proposal.exits) == {"MSFT", "AAPL", "NVDA", "BAC"}


def test_the_pm_may_exit_early(lake: Lake) -> None:
    fake = FakeLLM({AGENT: answer_from_prompt({"JPM": None})})
    pod = event_pod(fake)
    _fill(pod, pod.propose_report(_ctx(lake)), DAY)
    fake.add(AGENT, None, answer_from_prompt({}, exits={"JPM"}))
    report = pod.propose_report(_ctx(lake, CAL.next_session(DAY)))
    assert report.proposal.target_weights == {} and report.proposal.exits == ("JPM",)
    assert report.details["closed"]["JPM"].startswith("PM:")


# --- state ------------------------------------------------------------------------------------


def test_a_same_day_redraft_starts_from_the_book_before_the_day(lake: Lake) -> None:
    fake = FakeLLM({AGENT: answer_from_prompt({"JPM": None})})
    pod = event_pod(fake)
    pod.propose_report(_ctx(lake))
    fake.add(AGENT, None, answer_from_prompt({"BAC": S}))
    again = pod.propose_report(_ctx(lake))
    assert set(again.proposal.target_weights or {}) == {"BAC"}
    assert "JPM" in listed(fake.calls[-1])  # still a candidate: the first draft is undone
    assert pod.event_book is not None and set(pod.event_book.trades) == {"BAC"}


def test_a_day_before_the_book_is_refused(lake: Lake) -> None:
    pod = event_pod(FakeLLM({AGENT: answer_from_prompt({})}))
    pod.propose_report(_ctx(lake, CAL.next_session(DAY)))
    with pytest.raises(ValueError, match="after"):
        pod.propose_report(_ctx(lake))


def test_each_event_is_decided_once(lake: Lake) -> None:
    fake = FakeLLM({AGENT: answer_from_prompt({})})
    spy = LightSpy()
    pod = event_pod(fake, spy=spy)
    pod.propose_report(_ctx(lake))
    pod.propose_report(_ctx(lake, CAL.next_session(DAY)))
    # only BAC is new: its 05-15 reaction is now 9 sessions ahead (it was a drift name on DAY)
    assert listed(fake.calls[-1]) == {"BAC": "pre-event"}
    assert spy.symbols() == {"NVDA", "AAPL", "MSFT", "BAC"}


def test_the_event_book_round_trips_into_a_new_pod(lake: Lake) -> None:
    fake = FakeLLM({AGENT: answer_from_prompt(OPEN_ALL)})
    pod = event_pod(fake)
    pod.propose_report(_ctx(lake))
    assert pod.event_book is not None
    saved = json.loads(json.dumps(pod.event_book.to_dict()))
    other = event_pod(FakeLLM({AGENT: answer_from_prompt({})}))
    other.set_event_book(EventBook.from_dict(saved))
    report = other.propose_report(_ctx(lake, CAL.next_session(DAY)))
    assert set(report.proposal.target_weights or {}) == set(EXPECTED_EXIT)


def test_a_book_of_other_settings_is_refused(lake: Lake) -> None:
    pod = event_pod(FakeLLM())
    with pytest.raises(ConfigError, match="other settings"):
        pod.set_event_book(EventBook.empty("not-the-fingerprint"))
    other = CONFIG.model_copy(
        update={
            "quant": CONFIG.quant.model_copy(
                update={
                    "alpha": CONFIG.quant.alpha.model_copy(
                        update={
                            "pead": CONFIG.quant.alpha.pead.model_copy(update={"car_full": 0.1})
                        }
                    )
                }
            )
        }
    )
    with pytest.raises(ConfigError, match="PEAD"):
        pod.propose_report(_ctx(lake, config=other))


def test_a_trade_on_a_name_that_left_the_universe_exits(lake: Lake) -> None:
    pod = event_pod(FakeLLM({AGENT: answer_from_prompt({})}))
    fp = event_book_fingerprint(CONFIG.pods[POD].event_driven, CONFIG.quant.alpha.pead)  # type: ignore[arg-type]
    trade = EventTrade("ZZZ", TradeKind.POST, 0.01, date(2024, 4, 29), date(2024, 5, 20), "k", 0.7)
    pod.set_event_book(EventBook(fp, date(2024, 4, 29), {"ZZZ": trade}))
    pod.set_book(PodBook(POD, date(2024, 4, 30), {"ZZZ": 0.01}))
    report = pod.propose_report(_ctx(lake))
    assert report.proposal.target_weights == {} and report.proposal.exits == ("ZZZ",)
    assert "left the universe" in report.details["closed"]["ZZZ"]


# --- fail safe --------------------------------------------------------------------------------


def test_an_llm_error_opens_nothing_and_exits_still_stand(lake: Lake) -> None:
    fake = FakeLLM({AGENT: answer_from_prompt({"MSFT": L, "JPM": None})})
    pod = event_pod(fake)
    _fill(pod, pod.propose_report(_ctx(lake)), DAY)
    failing = FakeLLM()  # no script: every call raises LLMError
    pod._pm = event_pm(failing)  # the same pod, its PM now failing
    day = date(2024, 5, 6)  # MSFT's hard exit
    report = pod.propose_report(_ctx(lake, day))
    assert report.details["pm_status"] == "failed" and report.details["pm_error"]
    assert set(report.proposal.target_weights or {}) == {"JPM"}  # held, not exited
    assert report.proposal.exits == ("MSFT",)
    assert "PM failed: nothing opens" in report.proposal.rationale
    # nothing was decided: the candidates come back the next session
    fake2 = FakeLLM({AGENT: answer_from_prompt({})})
    pod._pm = event_pm(fake2)
    pod.propose_report(_ctx(lake, CAL.next_session(day)))
    assert "BAC" in listed(fake2.calls[0])


def test_a_low_quality_answer_opens_nothing_but_its_exits_count(lake: Lake) -> None:
    fake = FakeLLM({AGENT: answer_from_prompt({"JPM": None})})
    pod = event_pod(fake)
    _fill(pod, pod.propose_report(_ctx(lake)), DAY)
    bad = draft(ed("JPM", EventAction.EXIT), ed("ZZZ", EventAction.OPEN, L))  # not every name
    fake.add(AGENT, None, bad)
    report = pod.propose_report(_ctx(lake, CAL.next_session(DAY)))
    assert report.details["pm_status"] == "low_quality"
    assert report.proposal.target_weights == {} and report.proposal.exits == ("JPM",)


def test_a_symbol_whose_research_failed_is_not_opened(lake: Lake) -> None:
    spy = LightSpy(fail={"AAPL"}, low={"NVDA"})
    fake = FakeLLM({AGENT: answer_from_prompt({"NVDA": L, "AAPL": L})})
    pod = event_pod(fake, spy=spy)
    report = pod.propose_report(_ctx(lake))
    assert "AAPL" not in listed(fake.calls[0])
    assert set(report.proposal.target_weights or {}) == {"NVDA"}
    assert "AAPL" in report.details["research_failed"]
    assert report.details["research"]["NVDA"]["low_quality"] == ["news_analyst"]
    assert "Research failed: AAPL" in report.proposal.rationale


def test_an_integrity_error_in_the_research_fails_loudly(lake: Lake) -> None:
    pod = event_pod(FakeLLM({AGENT: answer_from_prompt({})}), spy=LightSpy(integrity={"MSFT"}))
    with pytest.raises(OrchestrationError, match="integrity"):
        pod.propose_report(_ctx(lake))


def test_without_a_research_path_no_pre_event_name_is_listed(lake: Lake) -> None:
    fake = FakeLLM({AGENT: answer_from_prompt({})})
    pod = EventDrivenPod(POD, CONFIG.pods[POD], event_pm(fake), pead=CONFIG.quant.alpha.pead)
    report = pod.propose_report(_ctx(lake))
    assert report.details["pre_candidates"] == []
    assert report.details["pre_event_research"] == "unavailable"
    assert set(listed(fake.calls[0])) == {"JPM", "BAC"}


# --- triggers ---------------------------------------------------------------------------------


def test_triggers_name_why_a_decision_is_due_without_any_llm(lake: Lake) -> None:
    fake = FakeLLM({AGENT: answer_from_prompt(OPEN_ALL)})
    pod = event_pod(fake)
    reasons = pod.triggers(DataView(lake, DAY, CONFIG))
    assert any("pre-event" in r and "NVDA" in r for r in reasons)
    assert any("reaction" in r and "JPM" in r for r in reasons)
    assert fake.calls == []
    _fill(pod, pod.propose_report(_ctx(lake)), DAY)
    on_exit = pod.triggers(DataView(lake, date(2024, 5, 6), CONFIG))
    assert any("hard exit" in r and "MSFT" in r for r in on_exit)


def test_no_triggers_on_a_quiet_day(lake: Lake) -> None:
    fake = FakeLLM({AGENT: answer_from_prompt({})})
    pod = event_pod(fake)
    pod.propose_report(_ctx(lake))
    pod.propose_report(_ctx(lake, CAL.next_session(DAY)))
    assert pod.triggers(DataView(lake, date(2024, 5, 3), CONFIG)) == ()


# --- the pod's terms --------------------------------------------------------------------------


def _with(config: AtlasConfig, **mandate: Any) -> AtlasConfig:
    pod = config.pods[POD]
    pods = dict(config.pods)
    pods[POD] = pod.model_copy(update={"mandate": pod.mandate.model_copy(update=mandate)})
    return config.model_copy(update={"pods": pods})


@pytest.mark.parametrize(
    ("config", "needle"),
    [
        (_with(CONFIG, short_allowed=False), "both sides"),
        (_with(CONFIG, long_allowed=False), "both sides"),
        (_with(CONFIG, max_weight=0.01), "post_event_max_weight"),
    ],
)
def test_inconsistent_settings_are_refused(config: AtlasConfig, needle: str) -> None:
    with pytest.raises(ConfigError, match=needle):
        EventDrivenPod(POD, config.pods[POD], event_pm(FakeLLM()), pead=config.quant.alpha.pead)


def test_a_missing_section_is_refused() -> None:
    other = CONFIG.pods["global_macro"]
    with pytest.raises(ConfigError, match="event_driven"):
        EventDrivenPod("x", other, event_pm(FakeLLM()))


def test_one_audit_event_per_proposal(lake: Lake, tmp_path: Path) -> None:
    audit = AuditLog(tmp_path / "audit.jsonl")
    pod = event_pod(FakeLLM({AGENT: answer_from_prompt({"JPM": None})}), audit=audit)
    with run_context(as_of=DAY):
        report = pod.propose_report(_ctx(lake))
    lines = (tmp_path / "audit.jsonl").read_text().splitlines()
    (event,) = [json.loads(line) for line in lines]
    assert event["event_type"] == EventType.PROPOSAL and event["actor"] == POD
    assert event["payload"]["proposal"]["id"] == report.proposal.id
    assert event["payload"]["details"]["opened"] == ["JPM"]


def test_deterministic(lake: Lake) -> None:
    one = event_pod(FakeLLM({AGENT: answer_from_prompt(OPEN_ALL)})).propose_report(_ctx(lake))
    two = event_pod(FakeLLM({AGENT: answer_from_prompt(OPEN_ALL)})).propose_report(_ctx(lake))
    assert one.proposal == two.proposal and one.clips == two.clips
    assert one.details == two.details


def test_the_factory(lake: Lake) -> None:
    fake = FakeLLM({AGENT: answer_from_prompt({})})
    spy = LightSpy()
    build = event_driven_factory(LLMGateway(fake, CONFIG), light=spy.graph())
    pod = build(POD, CONFIG.pods[POD], CONFIG)
    assert isinstance(pod, EventDrivenPod) and pod.pm.name == AGENT
    report = pod.propose_report(_ctx(lake))
    assert report.details["pre_candidates"] == ["NVDA", "AAPL", "MSFT"]
    assert spy.symbols() == {"NVDA", "AAPL", "MSFT"}


# --- fail-safe reads (Task 10, A2) ------------------------------------------------------------


def _line(text: str, symbol: str) -> str:
    return next(line for line in text.splitlines() if line.startswith(f"- {symbol} ("))


def test_a_name_whose_instrument_cannot_be_read_is_never_shorted(
    lake: Lake, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = DataView.instrument

    def instrument(self: DataView, symbol: str) -> Any:
        if symbol in {"AAPL", "BAC"}:
            raise DataError(f"no instrument {symbol!r} in the instruments table")
        return real(self, symbol)

    monkeypatch.setattr(DataView, "instrument", instrument)
    fake = FakeLLM({AGENT: answer_from_prompt({"AAPL": S})})
    report = event_pod(fake).propose_report(_ctx(lake))
    assert report.details["post_candidates"] == ["JPM"]  # the BAC drift short is gone
    assert "a short is not allowed (not shortable)" in _line(user_text(fake.calls[0]), "AAPL")
    assert report.proposal.target_weights == {}  # the AAPL short is refused


def test_news_that_cannot_be_read_is_shown_as_unavailable(
    lake: Lake, monkeypatch: pytest.MonkeyPatch
) -> None:
    def news(self: DataView, symbol: str, *args: Any) -> Any:
        raise DataError(f"news of {symbol} cannot be read")

    monkeypatch.setattr(DataView, "news", news)
    fake = FakeLLM({AGENT: answer_from_prompt({"JPM": None})})
    report = event_pod(fake).propose_report(_ctx(lake))
    assert report.details["pm_status"] == "ok"
    assert set(report.proposal.target_weights or {}) == {"JPM"}
    text = user_text(fake.calls[0])
    assert "News on JPM is unavailable today: news of JPM cannot be read" in text
    assert "JPM beats on trading revenue" not in text


class _NoReportsFor:
    """A light path that returns no reports, and no failure, for `missing`."""

    def __init__(self, inner: LightResearchGraph, missing: str) -> None:
        self.inner, self.missing = inner, missing

    def run(self, symbols: list[str], day: date) -> LightResearch:
        found = self.inner.run(symbols, day)
        reports = {s: r for s, r in found.reports.items() if s != self.missing}
        return LightResearch(day, reports, found.failed, found.errors)


def test_a_pre_event_name_returned_without_reports_is_never_opened(lake: Lake) -> None:
    fake = FakeLLM({AGENT: answer_from_prompt({"MSFT": L, "NVDA": L})})
    light = _NoReportsFor(LightSpy().graph(), "MSFT")
    pod = EventDrivenPod(
        POD,
        CONFIG.pods[POD],
        event_pm(fake),
        pead=CONFIG.quant.alpha.pead,
        light=light,  # type: ignore[arg-type]
    )
    report = pod.propose_report(_ctx(lake))
    assert report.details["research_failed"] == {"MSFT": "no reports"}
    assert "MSFT" not in listed(fake.calls[0])
    assert set(report.proposal.target_weights or {}) == {"NVDA"}


def test_a_book_given_to_the_constructor_is_checked_and_continued(lake: Lake) -> None:
    with pytest.raises(ConfigError, match="other settings"):
        event_pod(FakeLLM(), event_book=EventBook.empty("not-the-fingerprint"))
    fp = event_book_fingerprint(CONFIG.pods[POD].event_driven, CONFIG.quant.alpha.pead)  # type: ignore[arg-type]
    trade = EventTrade("JPM", TradeKind.POST, 0.01, date(2024, 4, 29), date(2024, 5, 20), "k", 0.7)
    saved = EventBook(fp, date(2024, 4, 29), {"JPM": trade})
    pod = event_pod(FakeLLM({AGENT: answer_from_prompt({})}), event_book=saved)
    assert pod.event_book is saved
    report = pod.propose_report(_ctx(lake))
    assert report.proposal.target_weights == {"JPM": 0.01}  # held as the live trade
    assert "JPM" not in report.details["post_candidates"]


def test_the_reaction_row_of_a_name_without_reactions_is_empty(lake: Lake) -> None:
    cfg = CONFIG.pods[POD].event_driven
    assert cfg is not None
    world = _World(DataView(lake, DAY, CONFIG), CAL, {}, never_confirmed, cfg)
    assert world.reaction_row("ZZZ") == {}
    assert world.reaction_row("JPM") == pytest.approx(
        {"gap_return": 0.03, "oc_return": 0.015, "car": 0.06}
    )


# --- a restored book (Task 10, A6) ------------------------------------------------------------


def test_a_restored_book_cannot_redraft_its_own_day(lake: Lake) -> None:
    # A6: the book after DAY's decision does not say what the book before DAY was, so a
    # re-draft of DAY from it is refused (it must not start from an empty book).
    first = event_pod(FakeLLM({AGENT: answer_from_prompt(OPEN_ALL)}))
    first.propose_report(_ctx(lake))
    saved = first.event_book
    assert saved is not None and saved.day == DAY
    for pod in (
        event_pod(FakeLLM({AGENT: answer_from_prompt({})}), event_book=saved),
        event_pod(FakeLLM({AGENT: answer_from_prompt({})})),
    ):
        pod.set_event_book(saved)
        with pytest.raises(ValueError, match="before it is unknown"):
            pod.propose_report(_ctx(lake))
        with pytest.raises(ValueError, match="before it is unknown"):
            pod.triggers(DataView(lake, DAY, CONFIG))
        report = pod.propose_report(_ctx(lake, CAL.next_session(DAY)))  # the next day is fine
        assert set(report.proposal.target_weights or {}) == set(EXPECTED_EXIT)
        again = pod.propose_report(_ctx(lake, CAL.next_session(DAY)))  # and its re-draft
        assert again.proposal == report.proposal
