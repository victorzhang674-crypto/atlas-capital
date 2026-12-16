"""Stage 40 Task 10 (mutation testing, part 8): the Event-Driven pod's edges that the mutants
of `event_driven.py` showed untested, end to end on the earnings world (`event_world`): the PEAD
settings it is built with, a dated book given to the constructor, the run's calendar and the
events horizon (variant lakes: a later BAC date, an estimated date 12 sessions ahead), the exact
texts of its triggers, refusals and research failures, what it hands its PM (the exact inputs,
the run id, the lessons), its log lines, the held names it exits, its clips and details, the
news and reaction-history limits, and the factory. Also the audit items A7 (the world's unused
borrow check) and A8 (the PM's unused `closing` input), removed."""

import dataclasses
import inspect
import re
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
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
    events_frame,
)
from pm_helpers import user_text
from structlog.testing import capture_logs
from view_helpers import CAL

from atlas.agents.memory import AgentMemory, HashEmbedder
from atlas.agents.pods.base import PodBook, PodContext
from atlas.agents.pods.event_driven import (
    EventAction,
    EventDrivenPod,
    EventSide,
    _World,
    event_driven_factory,
    event_evidence,
)
from atlas.agents.pods.mandate import Clip, MandateRule
from atlas.agents.trace import TraceStore
from atlas.core.config import AtlasConfig
from atlas.core.errors import ConfigError, LLMError, OrchestrationError
from atlas.core.storage import Lake
from atlas.data.view import DataView
from atlas.llm import FakeLLM, LLMGateway
from atlas.orchestration.light_research import LightResearch

L, S = EventSide.LONG, EventSide.SHORT
EVENT_CFG = CONFIG.pods[POD].event_driven
assert EVENT_CFG is not None


@pytest.fixture(scope="module")
def lake(tmp_path_factory: pytest.TempPathFactory) -> Lake:
    return build_event_world(tmp_path_factory.mktemp("event-pod-edges"))


def _ctx(lake: Lake, day: date = DAY, config: AtlasConfig = CONFIG, **kwargs: Any) -> PodContext:
    return PodContext(DataView(lake, day, config), **kwargs)


def _with_event(config: AtlasConfig, **fields: Any) -> AtlasConfig:
    """`config` with `pods.event_driven.event_driven` fields changed."""
    pod = config.pods[POD]
    assert pod.event_driven is not None
    new = pod.model_copy(update={"event_driven": pod.event_driven.model_copy(update=fields)})
    return config.model_copy(update={"pods": {**config.pods, POD: new}})


def _with_pead(config: AtlasConfig, **fields: Any) -> AtlasConfig:
    """`config` with `quant.alpha.pead` fields changed."""
    alpha = config.quant.alpha.model_copy(
        update={"pead": config.quant.alpha.pead.model_copy(update=fields)}
    )
    return config.model_copy(update={"quant": config.quant.model_copy(update={"alpha": alpha})})


def _pod(fake: FakeLLM, config: AtlasConfig = CONFIG, **kwargs: Any) -> EventDrivenPod:
    """The pod on `config`, its PM on `fake` (kwargs: the pod's own, plus `traces`)."""
    traces = kwargs.pop("traces", TraceStore())
    light = kwargs.pop("light", LightSpy().graph())
    return EventDrivenPod(
        POD, config.pods[POD], event_pm(fake, config, traces=traces), light=light, **kwargs
    )


# --- A7, A8: nothing unused -------------------------------------------------------------------


def test_the_world_holds_only_what_the_rules_read() -> None:
    # A7: the pod hands its own borrow check to the rules; the world never read the copy it held.
    assert "borrow" not in {f.name for f in dataclasses.fields(_World)}


def test_the_pm_gets_exactly_the_inputs_it_reads(lake: Lake) -> None:
    # A8: the trades closing today are listed from the slate's forced exits; the `closing`
    # input was never read.
    assert "closing" not in inspect.signature(event_evidence).parameters
    pod = event_pod(FakeLLM({AGENT: answer_from_prompt({})}))
    seen: list[dict[str, Any]] = []
    run = pod.pm.run
    pod.pm.run = lambda ctx: (seen.append(dict(ctx.inputs)), run(ctx))[1]  # type: ignore[method-assign]
    pod.propose_report(_ctx(lake))
    (inputs,) = seen
    assert set(inputs) == {
        "slate",
        "live",
        "settings",
        "research",
        "history",
        "reactions",
        "news",
        "news_errors",
        "shortable",
        "pnl",
    }
    assert set(inputs["research"]) == {"NVDA", "AAPL", "MSFT"}
    assert inputs["history"]["AAPL"] == (0.05, -0.04, 0.06, -0.03)
    assert inputs["reactions"]["JPM"] == pytest.approx(
        {"gap_return": 0.03, "oc_return": 0.015, "car": 0.06}
    )
    assert [e.text for e in inputs["news"]["JPM"]] == [
        "JPM raises net interest income guidance",
        "JPM beats on trading revenue",
    ]
    assert inputs["news_errors"] == {}
    assert inputs["shortable"] == {"NVDA": True, "AAPL": True, "MSFT": True}
    assert inputs["pnl"] is None and inputs["live"] == {}


# --- the PEAD settings and the book -----------------------------------------------------------


def test_a_pod_built_with_other_pead_settings_trades_on_a_view_of_them(lake: Lake) -> None:
    cfg = _with_pead(CONFIG, drift_ann=0.07)
    pod = _pod(FakeLLM({AGENT: answer_from_prompt({})}), cfg, pead=cfg.quant.alpha.pead)
    assert pod.propose_report(_ctx(lake, config=cfg)).details["pm_status"] == "ok"
    message = (
        f"{POD}: the view's PEAD settings (quant.alpha.pead) differ from the pod's: build the "
        "pod with the settings it trades with"
    )
    with pytest.raises(ConfigError, match=f"^{re.escape(message)}$"):
        pod.propose_report(_ctx(lake, CAL.next_session(DAY)))


def test_a_pod_built_without_pead_settings_trades_with_the_defaults(lake: Lake) -> None:
    pod = _pod(FakeLLM({AGENT: answer_from_prompt({})}))
    assert pod.propose_report(_ctx(lake)).details["pm_status"] == "ok"
    with pytest.raises(ConfigError, match="PEAD settings"):
        pod.propose_report(_ctx(lake, CAL.next_session(DAY), _with_pead(CONFIG, drift_ann=0.07)))


def test_a_dated_book_given_to_the_constructor_cannot_redraft_its_day(lake: Lake) -> None:
    first = event_pod(FakeLLM({AGENT: answer_from_prompt({"JPM": None})}))
    first.propose_report(_ctx(lake))
    book = first.event_book
    assert book is not None and book.day == DAY
    pod = event_pod(FakeLLM({AGENT: answer_from_prompt({})}), event_book=book)
    with pytest.raises(ValueError, match="the book before it is unknown"):
        pod.propose_report(_ctx(lake))
    with pytest.raises(ValueError, match="the book before it is unknown"):
        pod.triggers(DataView(lake, DAY, CONFIG))


# --- the calendar and the events horizon ------------------------------------------------------


def _variant_lake(root: Path, frame: Any) -> Lake:
    lake = build_event_world(root)
    lake.write_table("events", frame, mode="overwrite")
    return lake


BAC_LATE = CAL.offset(DAY, 21)  # 2024-05-31, BMO: 30 calendar days ahead
CVX_ESTIMATED = CAL.offset(DAY, 12)  # 2024-05-17, 16 calendar days ahead


@pytest.fixture(scope="module")
def late_lake(tmp_path_factory: pytest.TempPathFactory) -> Lake:
    """BAC's next earnings moved to `BAC_LATE` (BMO), and CVX's 8-K of 52 weeks before
    `CVX_ESTIMATED` (BMO): an estimated date 12 sessions ahead."""
    frame = events_frame()
    bac = frame["symbol"] == "BAC"
    frame.loc[bac, "event_date"] = BAC_LATE
    frame.loc[bac, "event_id"] = f"yahoo-BAC-{BAC_LATE.isoformat()}"
    eight_k = CVX_ESTIMATED - timedelta(weeks=52)
    when = datetime.combine(eight_k, datetime.min.time(), UTC) + timedelta(hours=11)
    cvx = frame.loc[frame["symbol"] == "NVDA"].copy()
    cvx["symbol"], cvx["event_id"], cvx["event_date"] = "CVX", f"sec_8k-CVX-{eight_k}", eight_k
    cvx["time_of_day"], cvx["event_time"], cvx["available_at"] = "BMO", when, when
    frame = pd.concat([frame, cvx], ignore_index=True)
    for col in ("event_time", "available_at"):
        frame[col] = pd.to_datetime(frame[col], utc=True).dt.as_unit("us")
    return _variant_lake(tmp_path_factory.mktemp("event-late"), frame)


def test_a_drift_short_exits_before_next_earnings_a_month_ahead(late_lake: Lake) -> None:
    pod = event_pod(FakeLLM({AGENT: answer_from_prompt({"BAC": S})}))
    report = pod.propose_report(_ctx(late_lake))
    live = {t["symbol"]: t for t in report.details["live"]}
    # reaction on BAC_LATE (BMO): out at the close before, one session before the drift horizon
    assert live["BAC"]["exit_by"] == CAL.prev_session(BAC_LATE).isoformat()


def _estimated_lake(root: Path, ahead: int) -> Lake:
    """BAC's next earnings known only as an estimate (its 8-K of 52 weeks before the session
    `ahead` sessions after `DAY`, BMO)."""
    estimated = CAL.offset(DAY, ahead)
    frame = events_frame()
    frame = frame.loc[frame["symbol"] != "BAC"]
    eight_k = estimated - timedelta(weeks=52)
    when = datetime.combine(eight_k, datetime.min.time(), UTC) + timedelta(hours=11)
    bac = events_frame().loc[lambda f: f["symbol"] == "BAC"].head(1).copy()
    bac["event_id"], bac["event_date"] = f"sec_8k-BAC-{eight_k}", eight_k
    bac["source"] = "sec_8k"
    bac["time_of_day"], bac["event_time"], bac["available_at"] = "BMO", when, when
    frame = pd.concat([frame, bac], ignore_index=True)
    for col in ("event_time", "available_at"):
        frame[col] = pd.to_datetime(frame[col], utc=True).dt.as_unit("us")
    return _variant_lake(root, frame)


@pytest.fixture(scope="module", params=[23, 24])
def estimated_lake(
    request: pytest.FixtureRequest, tmp_path_factory: pytest.TempPathFactory
) -> tuple[Lake, int]:
    """`(lake, ahead)`: BAC's estimated date 23 sessions ahead (2024-06-04, 34 calendar days) or
    24, `drift_horizon_sessions + estimate_margin_sessions`, the last session whose estimate can
    still move the exit (part 11, `_world` m20 of run 3 reads one session short of it). Both are
    beyond the 21-session drift horizon; their earliest reactions (3 sessions of margin), 20 and
    21 sessions ahead, are inside it."""
    ahead = int(request.param)
    return _estimated_lake(tmp_path_factory.mktemp(f"event-estimated-{ahead}"), ahead), ahead


def test_a_drift_short_exits_before_an_estimated_date_beyond_its_horizon(
    estimated_lake: tuple[Lake, int],
) -> None:
    # A10 (mutation run 2, `_world` m21): the events are read far enough ahead for the drift
    # rule — the horizon plus the estimate margin — so the short's hard exit is the session
    # before the earliest reaction (sessions 19 and 20), not the drift horizon (session 21).
    lake, ahead = estimated_lake
    pod = event_pod(FakeLLM({AGENT: answer_from_prompt({"BAC": S})}))
    report = pod.propose_report(_ctx(lake))
    live = {t["symbol"]: t for t in report.details["live"]}
    assert live["BAC"]["exit_by"] == CAL.offset(DAY, ahead - 3 - 1).isoformat()


def test_an_estimated_date_twelve_sessions_ahead_is_a_pre_event_name(late_lake: Lake) -> None:
    # A drift horizon of 5 sessions: the events are read 13 + 1 sessions ahead (the pre-event
    # window and the estimate margin), 20 calendar days, beyond the view's 14-day default.
    cfg = _with_event(CONFIG, drift_horizon_sessions=5)
    pod = event_pod(FakeLLM({AGENT: answer_from_prompt({})}), cfg)
    report = pod.propose_report(_ctx(late_lake, config=cfg))
    assert "CVX" in report.details["pre_candidates"]


def test_the_rules_count_sessions_on_the_runs_calendar(lake: Lake) -> None:
    # The view reads on the full calendar, but its config's calendar ends two weeks after the
    # day: the events horizon (25 sessions) is outside it and refused. The default calendar
    # (to 2030) would count it.
    cfg = CONFIG.model_copy(
        update={"calendar": CONFIG.calendar.model_copy(update={"end": date(2024, 5, 15)})}
    )
    pod = event_pod(FakeLLM({AGENT: answer_from_prompt({})}), cfg)
    view = DataView(lake, DAY, cfg, calendar=CAL)
    with pytest.raises(ValueError, match="calendar"):
        pod.propose_report(PodContext(view))


# --- exact texts ------------------------------------------------------------------------------


def test_the_triggers_are_exact(lake: Lake) -> None:
    pod = event_pod(FakeLLM({AGENT: answer_from_prompt({"MSFT": L, "JPM": None})}))
    view = DataView(lake, DAY, CONFIG)
    assert pod.triggers(view) == (
        "pre-event names: NVDA, AAPL, MSFT",
        "fresh earnings reactions: JPM, BAC",
    )
    report = pod.propose_report(_ctx(lake))
    pod.set_book(PodBook(POD, DAY, dict(report.proposal.target_weights or {})))
    exit_day = date(2024, 5, 6)  # MSFT's hard exit
    assert pod.triggers(DataView(lake, exit_day, CONFIG)) == (
        "hard exit: MSFT (hard exit 2024-05-06 (pre-event))",
        "pre-event names: BAC",  # its 05-15 earnings are now inside the window
    )


def test_a_name_that_left_the_universe_is_closed_with_that_reason(lake: Lake) -> None:
    pod = event_pod(FakeLLM({AGENT: answer_from_prompt({"JPM": None})}))
    pod.propose_report(_ctx(lake))
    narrow = CONFIG.pods[POD].model_copy(update={"universe": "pod_world_no_jpm"})
    del narrow  # the universe is the lake's: drop JPM from the view's members instead
    day = CAL.next_session(DAY)
    members = frozenset(pod.universe_members(_ctx(lake, day))) - {"JPM"}
    pod.universe_members = lambda ctx: members  # type: ignore[method-assign]
    report = pod.propose_report(_ctx(lake, day))
    assert report.details["closed"] == {"JPM": "the name left the universe"}


def test_an_integrity_error_names_each_failure(lake: Lake) -> None:
    pod = event_pod(FakeLLM({AGENT: answer_from_prompt({})}), spy=LightSpy(integrity={"MSFT"}))
    with pytest.raises(OrchestrationError) as raised:
        pod.propose_report(_ctx(lake))
    head = f"{POD}: an integrity error in the light research on {DAY}: "
    message = str(raised.value)
    assert message.startswith(head)
    parts = set(message.removeprefix(head).split("; "))
    assert parts == {
        f"MSFT/{n}: LookAheadError: MSFT: data after the cutoff"
        for n in ("news_analyst", "quant_analyst", "technical_analyst")
    }


def test_a_failed_research_is_recorded_with_its_errors(lake: Lake) -> None:
    pod = event_pod(FakeLLM({AGENT: answer_from_prompt({"MSFT": L})}), spy=LightSpy(fail={"MSFT"}))
    report = pod.propose_report(_ctx(lake))
    failed = report.details["research_failed"]
    assert set(failed) == {"MSFT"}
    assert set(failed["MSFT"].split("; ")) == {
        f"{n}: DataError: MSFT: no news today"
        for n in ("news_analyst", "quant_analyst", "technical_analyst")
    }
    assert report.details["research"] == {
        s: {"analysts": ["news_analyst", "quant_analyst", "technical_analyst"], "low_quality": []}
        for s in ("NVDA", "AAPL")
    }
    assert report.details["pre_event_research"] == "light"


class _NoErrorLight:
    """A light research run that reports MSFT failed with no error record and nothing else."""

    def run(self, symbols: list[str], day: date) -> LightResearch:
        return LightResearch(day=day, reports={}, failed={"MSFT": ()})


def test_a_failure_without_errors_and_a_name_without_reports_say_so(lake: Lake) -> None:
    # `LightResearch` does not require an error per failed symbol: the reason is then "failed";
    # a name neither reported nor failed is "no reports" (mutation run 2: `draft` m41, m42).
    pod = _pod(FakeLLM({AGENT: answer_from_prompt({})}), light=_NoErrorLight())
    report = pod.propose_report(_ctx(lake))
    assert report.details["research_failed"] == {
        "AAPL": "no reports",
        "MSFT": "failed",
        "NVDA": "no reports",
    }
    assert report.details["research"] == {}


def test_a_quiet_day_is_skipped(lake: Lake) -> None:
    fake = FakeLLM()
    pod = _pod(fake, light=None)
    # before any reaction or scheduled date is known: nothing to decide
    report = pod.propose_report(_ctx(lake, date(2023, 3, 15)))
    assert report.details["pm_status"] == "skipped" and fake.calls == []
    assert report.details["pre_event_research"] == "unavailable"


# --- what the PM is handed --------------------------------------------------------------------


def test_the_pm_gets_the_run_id_and_the_lessons(lake: Lake) -> None:
    mem_cfg = AtlasConfig.model_validate(
        {"agents": {"memory": {"embedder": "hash", "min_similarity": 0.0}}}
    )
    memory = AgentMemory(HashEmbedder(), config=mem_cfg)
    lesson = "Event lesson: drift shorts into results were stopped out."
    memory.add_lesson(AGENT, lesson, created_at=datetime(2024, 4, 1, tzinfo=UTC))
    fake = FakeLLM({AGENT: answer_from_prompt({})})
    traces = TraceStore()
    pod = _pod(fake, traces=traces)
    pod.propose_report(_ctx(lake, run_id="run-40", memory=memory))
    assert lesson in user_text(fake.calls[0])
    (trace,) = traces.traces(AGENT)
    assert trace.run_id == "run-40"


def test_an_llm_error_is_reported_and_logged(lake: Lake) -> None:
    def fail(request: Any) -> Any:
        raise LLMError("the model is down")

    pod = event_pod(FakeLLM({AGENT: fail}))
    with capture_logs() as logs:
        report = pod.propose_report(_ctx(lake))
    assert report.details["pm_status"] == "failed"
    error = report.details["pm_error"]
    assert "the model is down" in error
    assert {
        "event": "pod.pm_failed",
        "pod": POD,
        "as_of": DAY.isoformat(),
        "error": error,
        "log_level": "error",
    } in logs


# --- the proposal -----------------------------------------------------------------------------


def test_a_held_name_outside_the_event_book_is_exited(lake: Lake) -> None:
    pod = event_pod(FakeLLM({AGENT: answer_from_prompt({})}), book={"CVX": 0.01})
    report = pod.propose_report(_ctx(lake))
    assert report.proposal.exits == ("CVX",)
    # the pod exits it itself: the mandate adds nothing (mutation run 2: `draft` m139 left the
    # exit to the mandate's `exit_added` clip)
    assert report.clips == ()


def test_a_refused_open_is_a_clip_of_the_report(lake: Lake) -> None:
    pod = event_pod(FakeLLM({AGENT: answer_from_prompt({"MSFT": L}, conviction=0.3)}))
    report = pod.propose_report(_ctx(lake))
    assert report.clips == (
        Clip("MSFT", MandateRule.POD_RULE, "conviction 0.30 below 0.50: not opened"),
    )


# --- the world's limits -----------------------------------------------------------------------


def test_the_news_limit_and_lookback(lake: Lake) -> None:
    def news_of(cfg: AtlasConfig) -> list[str]:
        pod = event_pod(FakeLLM({AGENT: answer_from_prompt({})}), cfg)
        seen: list[dict[str, Any]] = []
        run = pod.pm.run
        pod.pm.run = lambda ctx: (seen.append(dict(ctx.inputs)), run(ctx))[1]  # type: ignore[method-assign]
        pod.propose_report(_ctx(lake, config=cfg))
        return [e.text for e in seen[0]["news"]["JPM"]]

    assert news_of(_with_event(CONFIG, news_limit=1)) == ["JPM raises net interest income guidance"]
    assert news_of(_with_event(CONFIG, news_lookback_days=1)) == []  # the stories are 2 days old


def test_unreadable_news_is_logged(lake: Lake, monkeypatch: pytest.MonkeyPatch) -> None:
    from atlas.core.errors import DataError

    def broken(self: DataView, symbol: str, *args: Any) -> Any:
        raise DataError(f"{symbol}: news table unreadable")

    monkeypatch.setattr(DataView, "news", broken)
    pod = event_pod(FakeLLM({AGENT: answer_from_prompt({})}))
    with capture_logs() as logs:
        pod.propose_report(_ctx(lake))
    for symbol in ("JPM", "BAC"):
        assert {
            "event": "event_pod.news_unavailable",
            "symbol": symbol,
            "error": f"{symbol}: news table unreadable",
            "log_level": "warning",
        } in logs


def test_the_reaction_history_limit(lake: Lake) -> None:
    cfg = _with_event(CONFIG, reaction_history=2)
    pod = event_pod(FakeLLM({AGENT: answer_from_prompt({})}), cfg)
    report = pod.propose_report(_ctx(lake, config=cfg))
    del report
    world = pod._world(DataView(lake, DAY, cfg), pod.event_book, frozenset({"AAPL"}))  # type: ignore[arg-type]
    assert world.cars("AAPL") == (0.05, -0.04)  # the newest two of four
    assert world.cars("KO") == ()  # no reactions


# --- the factory ------------------------------------------------------------------------------


def test_the_factory_builds_the_pm_on_the_atlas_config_with_its_kwargs(lake: Lake) -> None:
    # No repair round in this config: a bad answer is low quality at once.
    cfg = CONFIG.model_copy(
        update={"agents": CONFIG.agents.model_copy(update={"evidence_repair_retries": 0})}
    )
    cfg = _with_pead(cfg, drift_ann=0.07)
    fake = FakeLLM({AGENT: draft(ed("MSFT", EventAction.SKIP, conviction=0.0))})
    traces = TraceStore()
    pod = event_driven_factory(LLMGateway(fake, cfg), light=LightSpy().graph(), traces=traces)(
        POD, cfg.pods[POD], cfg
    )
    report = pod.propose_report(_ctx(lake, config=cfg))  # the config's PEAD settings: no refusal
    assert report.details["pm_status"] == "low_quality" and len(fake.calls) == 1
    assert len(traces.traces(AGENT)) == 1
