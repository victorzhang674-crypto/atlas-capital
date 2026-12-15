"""Stage 40 Task 7 (plan R8, D8): the Event-Driven PM agent with FakeLLM: its evidence, its
prompt and its output checks."""

import math
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
from event_world import AGENT, CONFIG, DAY, build_event_world, draft, ed, event_pm
from pm_helpers import system_text, user_text

from atlas.agents.context import AgentContext
from atlas.agents.pods.event_driven import (
    EVENT_MEMORY_QUERY,
    EventAction,
    EventDraft,
    EventPM,
    EventSide,
    EventSlate,
    EventTrade,
    PostCandidate,
    PreCandidate,
    TradeKind,
    UpcomingEvent,
    event_evidence,
    event_evidence_id,
    event_problems,
)
from atlas.core.audit import AuditLog
from atlas.core.config import EventDrivenPodConfig
from atlas.core.errors import ConfigError
from atlas.core.storage import Lake
from atlas.core.types import Evidence
from atlas.data.view import DataView
from atlas.llm import FakeLLM
from atlas.orchestration.research_graph import ResearchReports

CFG = EventDrivenPodConfig()
STAMP = datetime(2024, 5, 1, 11, 59, tzinfo=UTC)

PRE_AAPL = PreCandidate(
    event=UpcomingEvent("AAPL", date(2024, 5, 8), "AMC", "yahoo"),
    ahead=6,
    move=0.045,
    reactions=4,
    exit_long=date(2024, 5, 9),
    exit_short=date(2024, 5, 8),
    borrow_confirmed=False,
    earliest=date(2024, 5, 9),
)
PRE_PFE = PreCandidate(
    event=UpcomingEvent("PFE", date(2024, 5, 9), "BMO", "estimated"),
    ahead=3,
    move=None,
    reactions=0,
    exit_long=date(2024, 5, 14),
    exit_short=None,
    borrow_confirmed=False,
)
POST_BAC = PostCandidate(
    symbol="BAC",
    window_end=date(2024, 4, 23),
    car=-0.04,
    age=5,
    confidence=0.7333,
    exit_by=date(2024, 5, 14),
    borrow_confirmed=False,
)
LIVE = EventTrade(
    symbol="XOM",
    kind=TradeKind.POST,
    weight=0.012,
    opened=date(2024, 4, 25),
    exit_by=date(2024, 5, 24),
    key="XOM|2024-04-22",
    conviction=0.8,
)
CLOSING = EventTrade(
    symbol="CVX",
    kind=TradeKind.PRE,
    weight=-0.004,
    opened=date(2024, 4, 26),
    exit_by=DAY,
    key="CVX|pre|2024-05-02",
    conviction=0.8,
)
SLATE = EventSlate(
    day=DAY,
    pre=(PRE_AAPL, PRE_PFE),
    post=(POST_BAC,),
    forced_exits={"CVX": "hard exit 2024-05-01 (pre-event)"},
)
LISTED = ("AAPL", "PFE", "BAC", "XOM")


def _reports(symbol: str, *, low: frozenset[str] = frozenset()) -> ResearchReports:
    from event_world import light_report

    names = ("news_analyst", "quant_analyst", "technical_analyst")
    return ResearchReports({n: light_report(symbol, n, DAY) for n in names}, low_quality=low)


def _news(symbol: str, n: int) -> list[Evidence]:
    return [
        Evidence(
            id=f"news:{symbol.lower()}{k}",
            source="news",
            as_of=datetime(2024, 4, 30, 14, k, tzinfo=UTC),
            text=f"{symbol} story {k}",
        )
        for k in range(n)
    ]


def _inputs(**overrides: Any) -> dict[str, Any]:
    inputs: dict[str, Any] = {
        "slate": SLATE,
        "live": {"XOM": LIVE},
        "closing": {"CVX": CLOSING},
        "settings": CFG,
        "research": {
            "AAPL": _reports("AAPL", low=frozenset({"news_analyst"})),
            "PFE": _reports("PFE"),
        },
        "history": {"AAPL": (0.05, -0.04, 0.06, -0.03), "PFE": ()},
        "reactions": {"BAC": {"gap_return": -0.02, "oc_return": -0.01, "car": -0.04}},
        "news": {"BAC": _news("BAC", 2)},
        "shortable": {"AAPL": True, "PFE": False},
        "pnl": None,
    }
    inputs.update(overrides)
    return inputs


@pytest.fixture(scope="module")
def lake(tmp_path_factory: pytest.TempPathFactory) -> Lake:
    return build_event_world(tmp_path_factory.mktemp("event-pm"))


def _ctx(lake: Lake, **overrides: Any) -> AgentContext:
    return AgentContext(DataView(lake, DAY, CONFIG), inputs=_inputs(**overrides))


def _good() -> EventDraft:
    return draft(
        ed("AAPL", EventAction.OPEN, EventSide.LONG, 0.7),
        ed("PFE", EventAction.SKIP, conviction=0.0),
        ed("BAC", EventAction.OPEN, EventSide.SHORT, 0.9),
        ed("XOM", EventAction.HOLD, conviction=0.0),
    )


def _evidence(**overrides: Any) -> dict[str, Evidence]:
    inputs = _inputs(**overrides)
    items = event_evidence(
        inputs["slate"],
        inputs["live"],
        closing=inputs["closing"],
        research=inputs["research"],
        history=inputs["history"],
        reactions=inputs["reactions"],
        news=inputs["news"],
        news_errors=inputs.get("news_errors"),
        shortable=inputs["shortable"],
        pnl=inputs["pnl"],
        stamp=STAMP,
    )
    return {e.id: e for e in items}


# --- the agent --------------------------------------------------------------------------------


def test_the_pm_agent() -> None:
    assert (EventPM.name, EventPM.tier, EventPM.tools) == (AGENT, "deep", ())
    assert EventPM.output_schema is EventDraft
    assert event_pm(FakeLLM()).prompt_version == "pod_event_driven.j2@v1|"
    assert event_evidence_id("AAPL") == "event:AAPL"
    assert "earnings" in EVENT_MEMORY_QUERY


def test_missing_inputs_are_a_config_error(lake: Lake) -> None:
    ctx = AgentContext(DataView(lake, DAY, CONFIG), inputs={"slate": SLATE})
    with pytest.raises(ConfigError, match="needs inputs"):
        event_pm(FakeLLM({AGENT: _good()})).run(ctx)


# --- the evidence -----------------------------------------------------------------------------


def test_the_evidence_ids() -> None:
    ids = set(_evidence())
    assert {f"event:{s}" for s in LISTED} <= ids
    assert {
        f"research:AAPL:{n}" for n in ("news_analyst", "quant_analyst", "technical_analyst")
    } <= (ids)
    assert {"news:BAC:1", "news:BAC:2", "pod:pnl"} <= ids
    assert "event:CVX" not in ids  # closing whatever the PM says: not decided


def test_the_pre_event_item_states_the_event_and_the_exits() -> None:
    text = _evidence()["event:AAPL"].text
    for needle in (
        "2024-05-08 AMC",
        "6 sessions ahead",
        "earliest reaction 2024-05-09",
        "mean |CAR| 4.5%",
        "+5.0%",
        "close of 2024-05-09",
        "close of 2024-05-08",
        "borrow not confirmed",
    ):
        assert needle in text, needle
    pfe = _evidence()["event:PFE"].text
    assert "an estimate" in pfe and "No past reactions" in pfe and "not shortable" in pfe


def test_the_post_event_item_states_the_reaction_and_the_side() -> None:
    text = _evidence()["event:BAC"].text
    for needle in ("CAR -4.0%", "gap -2.0%", "open-to-close -1.0%", "5 sessions", "0.73"):
        assert needle in text, needle
    assert "must be SHORT" in text and "close of 2024-05-14" in text


def test_the_live_trade_item() -> None:
    text = _evidence()["event:XOM"].text
    assert "post-event" in text and "long 1.20%" in text and "close of 2024-05-24" in text


def test_a_low_quality_report_is_marked() -> None:
    ev = _evidence()
    assert "LOW QUALITY" in ev["research:AAPL:news_analyst"].text
    assert "LOW QUALITY" not in ev["research:AAPL:quant_analyst"].text
    assert "news_analyst sees AAPL beating estimates" in ev["research:AAPL:news_analyst"].text


def test_news_keeps_its_time_and_text() -> None:
    item = _evidence()["news:BAC:1"]
    assert item.text == "BAC story 0" and item.as_of == datetime(2024, 4, 30, 14, 0, tzinfo=UTC)


def test_the_stamp_is_on_the_pods_own_items() -> None:
    ev = _evidence()
    assert ev["event:AAPL"].as_of == STAMP and ev["pod:pnl"].as_of == STAMP


# --- the checks -------------------------------------------------------------------------------


def _problems(*decisions: Any, rationale: str = "Why [E:pod:pnl].") -> list[str]:
    return event_problems(draft(*decisions, rationale=rationale), SLATE, {"XOM": LIVE}, CFG)


def test_a_good_answer_has_no_problems() -> None:
    assert event_problems(_good(), SLATE, {"XOM": LIVE}, CFG) == []


@pytest.mark.parametrize(
    ("decisions", "needle"),
    [
        ((ed("MSFT", EventAction.SKIP),), "MSFT is not listed"),
        ((ed("CVX", EventAction.HOLD),), "CVX is not listed"),
        ((ed("AAPL", EventAction.SKIP), ed("AAPL", EventAction.SKIP)), "more than once"),
        ((ed("XOM", EventAction.OPEN, EventSide.LONG),), "XOM is a live trade"),
        ((ed("AAPL", EventAction.HOLD),), "AAPL is a candidate"),
        ((ed("BAC", EventAction.EXIT),), "BAC is a candidate"),
        ((ed("AAPL", EventAction.OPEN),), "needs a side"),
        ((ed("BAC", EventAction.OPEN, EventSide.LONG),), "PEAD direction (SHORT)"),
        ((ed("PFE", EventAction.OPEN, EventSide.SHORT),), "PFE cannot be held short"),
        ((ed("AAPL", EventAction.SKIP, cite="pod:pnl"),), "must cite its item, event:AAPL"),
        ((ed("AAPL", EventAction.SKIP),), "missing: BAC, PFE, XOM"),
    ],
)
def test_each_problem(decisions: tuple[Any, ...], needle: str) -> None:
    problems = _problems(*decisions)
    assert any(needle in p for p in problems), problems


def test_a_drift_open_without_a_side_takes_the_pead_direction() -> None:
    problems = _problems(
        ed("AAPL", EventAction.SKIP),
        ed("PFE", EventAction.SKIP),
        ed("BAC", EventAction.OPEN),
        ed("XOM", EventAction.EXIT),
    )
    assert problems == []


def test_a_long_rationale_is_a_problem() -> None:
    problems = _problems(
        ed("AAPL", EventAction.SKIP),
        ed("PFE", EventAction.SKIP),
        ed("BAC", EventAction.SKIP),
        ed("XOM", EventAction.HOLD),
        rationale="x" * (CFG.rationale_max_chars + 1),
    )
    assert problems == [f"The rationale is longer than {CFG.rationale_max_chars} characters."]


# --- the run ----------------------------------------------------------------------------------


def test_the_prompt_lists_every_name_and_the_rules(lake: Lake) -> None:
    fake = FakeLLM({AGENT: _good()})
    out = event_pm(fake).run(_ctx(lake))
    assert not out.low_quality and out.output == _good()
    user, system = user_text(fake.calls[0]), system_text(fake.calls[0])
    assert "- XOM (live trade):" in user
    assert "- AAPL (pre-event):" in user and "- PFE (pre-event):" in user
    assert "- BAC (post-event):" in user
    assert "- CVX: hard exit 2024-05-01 (pre-event)" in user
    for tag in ("[E:event:AAPL]", "[E:research:AAPL:quant_analyst]", "[E:news:BAC:2]"):
        assert tag in user
    for needle in ("0.50", "1.50%", "0.50%", "short", "hard exit", "EXIT"):
        assert needle in system, needle


def test_a_bad_answer_is_repaired_or_low_quality(lake: Lake) -> None:
    bad = draft(ed("AAPL", EventAction.OPEN, EventSide.LONG))
    fake = FakeLLM({AGENT: [bad, _good()]})
    out = event_pm(fake).run(_ctx(lake))
    assert not out.low_quality and len(fake.calls) == 2
    assert "missing: BAC, PFE, XOM" in fake.calls[1].messages[-1].content

    stuck = FakeLLM({AGENT: bad})
    assert event_pm(stuck).run(_ctx(lake)).low_quality


def test_memories_are_recalled(lake: Lake) -> None:
    from atlas.agents.memory import AgentMemory, HashEmbedder
    from atlas.core.config import AtlasConfig

    mem_cfg = AtlasConfig.model_validate(
        {"agents": {"memory": {"embedder": "hash", "min_similarity": 0.0}}}
    )
    memory = AgentMemory(HashEmbedder(), config=mem_cfg)
    memory.add_lesson(AGENT, "An earnings lesson.", created_at=datetime(2024, 4, 1, tzinfo=UTC))
    fake = FakeLLM({AGENT: _good()})
    ctx = AgentContext(DataView(lake, DAY, CONFIG), memory=memory, inputs=_inputs())
    event_pm(fake).run(ctx)
    assert "An earnings lesson." in user_text(fake.calls[0])
    fake0 = FakeLLM({AGENT: _good()})
    quiet = _inputs(settings=CFG.model_copy(update={"memory_k": 0}))
    event_pm(fake0).run(AgentContext(DataView(lake, DAY, CONFIG), memory=memory, inputs=quiet))
    assert "An earnings lesson." not in user_text(fake0.calls[0])


def test_news_that_could_not_be_read_is_shown_as_unavailable() -> None:
    ev = _evidence(news={}, news_errors={"BAC": "news is empty: run ingest_news first"})
    assert "unavailable today: news is empty" in ev["news:BAC:unavailable"].text
    assert "news:BAC:1" not in ev


# --- the evidence's edge cases (Task 10, A3) ---------------------------------------------------


def test_the_audit_log_is_the_agents(tmp_path: Path) -> None:
    audit = AuditLog(tmp_path / "audit.jsonl")
    assert event_pm(FakeLLM(), audit=audit).audit is audit
    assert event_pm(FakeLLM()).audit is None


def test_a_short_that_cannot_outlive_today_is_stated() -> None:
    near = replace(PRE_AAPL, ahead=1, exit_short=None)
    text = _evidence(slate=replace(SLATE, pre=(near, PRE_PFE)))["event:AAPL"].text
    assert "a short cannot be held: the session before the reaction is not after today" in text


@pytest.mark.parametrize(
    ("reaction", "detail"),
    [
        ({"gap_return": math.nan, "oc_return": -0.01, "car": -0.04}, " (open-to-close -1.0%)"),
        ({"gap_return": -0.02, "oc_return": math.nan, "car": -0.04}, " (gap -2.0%)"),
        ({"gap_return": math.nan, "oc_return": math.nan, "car": -0.04}, ""),
        ({}, ""),
        (None, ""),
    ],
)
def test_the_post_event_item_shows_only_the_known_parts_of_the_reaction(
    reaction: dict[str, float] | None, detail: str
) -> None:
    reactions = {} if reaction is None else {"BAC": reaction}
    text = _evidence(reactions=reactions)["event:BAC"].text
    assert f"CAR -4.0%{detail}, 5 sessions ago" in text


def test_a_pre_event_name_without_reports_has_no_research_items() -> None:
    ids = set(_evidence(research={"AAPL": _reports("AAPL")}))
    assert {f"research:AAPL:{n}" for n in ("news_analyst", "quant_analyst")} <= ids
    assert not any(i.startswith("research:PFE:") for i in ids)
