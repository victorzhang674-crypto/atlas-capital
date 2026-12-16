"""Stage 40 Task 10 (mutation testing, part 8): the Event-Driven PM's texts pinned exactly. The
mutants of `event_driven.py` showed that substring checks let a changed word, separator or
default through: every evidence item (id, source, time and text) of a slate that takes each
branch of the item builders, every problem sentence of `event_problems` (including the decisions
after an unlisted or a repeated name), and the PM's whole prompt (golden file, with the lessons
it recalls)."""

import os
import re
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from event_world import AGENT, CONFIG, DAY, build_event_world, draft, ed, event_pm, light_report
from pm_helpers import system_text, user_text

from atlas.agents.context import AgentContext
from atlas.agents.memory import AgentMemory, HashEmbedder
from atlas.agents.pods.base import PodPnL
from atlas.agents.pods.event_driven import (
    EventAction,
    EventSide,
    EventSlate,
    EventTrade,
    PostCandidate,
    PreCandidate,
    TradeKind,
    UpcomingEvent,
    event_evidence,
    event_problems,
)
from atlas.agents.trace import TraceStore
from atlas.core.config import AtlasConfig, EventDrivenPodConfig
from atlas.core.storage import Lake
from atlas.core.types import AnalystReport, Evidence
from atlas.data.view import DataView
from atlas.llm import FakeLLM
from atlas.orchestration.research_graph import ResearchReports

GOLDEN = Path(__file__).resolve().parent / "golden" / "event_pm_prompt.txt"
UPDATE = os.environ.get("ATLAS_UPDATE_GOLDEN") == "1"

CFG = EventDrivenPodConfig()
STAMP = datetime(2024, 5, 1, 11, 59, tzinfo=UTC)
D = date

# AAA: no source, no reactions, no known earliest reaction, not shortable, no research.
PRE_AAA = PreCandidate(
    event=UpcomingEvent("AAA", D(2024, 5, 7), "unknown", ""),
    ahead=4,
    move=None,
    reactions=0,
    exit_long=D(2024, 5, 8),
    exit_short=D(2024, 5, 6),
    borrow_confirmed=False,
)
# BBB: an estimated date (the default margin), shortable, but a short cannot outlive today.
PRE_BBB = PreCandidate(
    event=UpcomingEvent("BBB", D(2024, 5, 2), "BMO", "estimated"),
    ahead=1,
    move=0.045,
    reactions=2,
    exit_long=D(2024, 5, 7),
    exit_short=None,
    borrow_confirmed=False,
    earliest=D(2024, 4, 29),
)
# CCC: a confirmed borrow; a move of None next to known CARs reads 0.0%.
PRE_CCC = PreCandidate(
    event=UpcomingEvent("CCC", D(2024, 5, 9), "AMC", "yahoo"),
    ahead=6,
    move=None,
    reactions=1,
    exit_long=D(2024, 5, 10),
    exit_short=D(2024, 5, 10),
    borrow_confirmed=True,
    earliest=D(2024, 5, 10),
)
# DDD: shortable by default (left out of `shortable`), borrow not confirmed.
PRE_DDD = PreCandidate(
    event=UpcomingEvent("DDD", D(2024, 5, 8), "AMC", "yahoo"),
    ahead=6,
    move=0.02,
    reactions=1,
    exit_long=D(2024, 5, 9),
    exit_short=D(2024, 5, 8),
    borrow_confirmed=False,
    earliest=D(2024, 5, 9),
)
POST_JPM = PostCandidate(
    symbol="JPM",
    window_end=D(2024, 4, 26),
    car=0.06,
    age=2,
    confidence=0.9667,
    exit_by=D(2024, 5, 31),
    borrow_confirmed=False,
)
POST_BAC = PostCandidate(
    symbol="BAC",
    window_end=D(2024, 4, 23),
    car=-0.04,
    age=5,
    confidence=0.7333,
    exit_by=D(2024, 5, 14),
    borrow_confirmed=False,
)
LIVE_XOM = EventTrade(
    symbol="XOM",
    kind=TradeKind.POST,
    weight=0.012,
    opened=D(2024, 4, 25),
    exit_by=D(2024, 5, 24),
    key="XOM|2024-04-22",
    conviction=0.8,
)
LIVE_KO = EventTrade(
    symbol="KO",
    kind=TradeKind.PRE,
    weight=-0.004,
    opened=D(2024, 4, 30),
    exit_by=D(2024, 5, 3),
    key="KO|pre|2024-05-06",
    conviction=0.8,
)
SLATE = EventSlate(
    day=DAY,
    pre=(PRE_AAA, PRE_BBB, PRE_CCC, PRE_DDD),
    post=(POST_JPM, POST_BAC),
    forced_exits={"CVX": "hard exit 2024-05-01 (pre-event)", "ABT": "the name left the universe"},
)
LIVE = {"XOM": LIVE_XOM, "KO": LIVE_KO}
LISTED = ("XOM", "KO", "AAA", "BBB", "CCC", "DDD", "JPM", "BAC")


def _bare(symbol: str, analyst: str) -> AnalystReport:
    """A report with no signals and no risks."""
    return light_report(symbol, analyst, DAY).model_copy(update={"signals": (), "risks": ()})


RESEARCH: dict[str, Any] = {
    # BBB: the light path's own type, one report low quality, one with no signals or risks.
    "BBB": ResearchReports(
        {
            "news_analyst": light_report("BBB", "news_analyst", DAY),
            "quant_analyst": _bare("BBB", "quant_analyst"),
        },
        low_quality=frozenset({"news_analyst"}),
    ),
    # CCC: a plain mapping (no `low_quality`): nothing is marked.
    "CCC": {"technical_analyst": light_report("CCC", "technical_analyst", DAY)},
}
NEWS = {
    "BAC": [
        Evidence(
            id="news:alpaca-b1",
            source="benzinga",
            as_of=datetime(2024, 4, 30, 14, 5, tzinfo=UTC),
            text="BAC trims its outlook",
        ),
        Evidence(
            id="news:alpaca-b2",
            source="reuters",
            as_of=datetime(2024, 4, 30, 15, 0, tzinfo=UTC),
            text="BAC shares slide",
        ),
    ]
}
PNL = PodPnL(
    as_of=D(2024, 4, 30),
    nav=Decimal("1012345"),
    pnl=Decimal("12345.6"),
    high_water_mark=Decimal("1020000"),
    drawdown=-0.0075,
)


def _inputs(**overrides: Any) -> dict[str, Any]:
    inputs: dict[str, Any] = {
        "slate": SLATE,
        "live": LIVE,
        "settings": CFG,
        "research": RESEARCH,
        "history": {"BBB": (0.05, -0.04), "CCC": (0.02,), "DDD": (-0.02,)},
        "reactions": {"JPM": {"gap_return": 0.03, "oc_return": 0.015, "car": 0.06}},
        "news": NEWS,
        "news_errors": {"JPM": "news table unreadable"},
        "shortable": {"AAA": False, "BBB": True, "CCC": True},
        "pnl": PNL,
    }
    inputs.update(overrides)
    return inputs


def _items(**overrides: Any) -> list[tuple[str, str, str, str]]:
    """`event_evidence` on `_inputs` (the margin left at its default) as (id, source, time,
    text)."""
    i = _inputs(**overrides)
    items = event_evidence(
        i["slate"],
        i["live"],
        research=i["research"],
        history=i["history"],
        reactions=i["reactions"],
        news=i["news"],
        news_errors=i["news_errors"],
        shortable=i["shortable"],
        pnl=i["pnl"],
        stamp=STAMP,
    )
    return [(e.id, e.source, e.as_of.isoformat(), e.text) for e in items]


# --- the evidence -----------------------------------------------------------------------------

S = STAMP.isoformat()
EXPECTED_ITEMS = [
    (
        "event:XOM",
        "event_book",
        S,
        "XOM: live post-event trade, long 1.20% of NAV since 2024-04-25, hard exit at the close "
        "of 2024-05-24.",
    ),
    (
        "event:KO",
        "event_book",
        S,
        "KO: live pre-event trade, short 0.40% of NAV since 2024-04-30, hard exit at the close "
        "of 2024-05-03.",
    ),
    (
        "event:AAA",
        "earnings_calendar",
        S,
        "AAA: earnings 2024-05-07 unknown (unknown source); earliest reaction unknown (4 sessions "
        "ahead). No past reactions known. A long would exit at the close of 2024-05-08; a short "
        "is not allowed (not shortable).",
    ),
    (
        "event:BBB",
        "earnings_calendar",
        S,
        "BBB: earnings 2024-05-02 BMO (estimated, an estimate: ±3 sessions); earliest reaction "
        "2024-04-29 (1 sessions ahead). Past reactions: CARs +5.0%, -4.0% (mean |CAR| 4.5%). A "
        "long would exit at the close of 2024-05-07; a short cannot be held: the session before "
        "the reaction is not after today.",
    ),
    (
        "event:CCC",
        "earnings_calendar",
        S,
        "CCC: earnings 2024-05-09 AMC (yahoo); earliest reaction 2024-05-10 (6 sessions ahead). "
        "Past reactions: CARs +2.0% (mean |CAR| 0.0%). A long would exit at the close of "
        "2024-05-10; a short (borrow confirmed) would exit at the close of 2024-05-10.",
    ),
    (
        "event:DDD",
        "earnings_calendar",
        S,
        "DDD: earnings 2024-05-08 AMC (yahoo); earliest reaction 2024-05-09 (6 sessions ahead). "
        "Past reactions: CARs -2.0% (mean |CAR| 2.0%). A long would exit at the close of "
        "2024-05-09; a short would exit at the close of 2024-05-08, before the reaction (borrow "
        "not confirmed).",
    ),
    (
        "event:JPM",
        "earnings_reaction",
        S,
        "JPM: earnings reaction over the window ending 2024-04-26: CAR +6.0% (gap +3.0%, "
        "open-to-close +1.5%), 2 sessions ago; PEAD signal long with confidence 0.97. A drift "
        "trade must be LONG and would exit at the close of 2024-05-31.",
    ),
    (
        "event:BAC",
        "earnings_reaction",
        S,
        "BAC: earnings reaction over the window ending 2024-04-23: CAR -4.0%, 5 sessions ago; PEAD "
        "signal short with confidence 0.73. A drift trade must be SHORT and would exit at the "
        "close of 2024-05-14.",
    ),
    (
        "research:BBB:news_analyst",
        "light_research",
        S,
        "news_analyst on BBB (confidence 0.60, LOW QUALITY: it failed its checks): news_analyst "
        "sees BBB beating estimates Signals: setup LONG 0.60. Risks: BBB guidance risk.",
    ),
    (
        "research:BBB:quant_analyst",
        "light_research",
        S,
        "quant_analyst on BBB (confidence 0.60): quant_analyst sees BBB beating estimates "
        "Signals: none. Risks: none.",
    ),
    (
        "research:CCC:technical_analyst",
        "light_research",
        S,
        "technical_analyst on CCC (confidence 0.60): technical_analyst sees CCC beating estimates "
        "Signals: setup LONG 0.60. Risks: CCC guidance risk.",
    ),
    (
        "news:JPM:unavailable",
        "news",
        S,
        "News on JPM is unavailable today: news table unreadable",
    ),
    ("news:BAC:1", "benzinga", "2024-04-30T14:05:00+00:00", "BAC trims its outlook"),
    ("news:BAC:2", "reuters", "2024-04-30T15:00:00+00:00", "BAC shares slide"),
    (
        "pod:pnl",
        "pod_pnl",
        S,
        "Pod P&L since inception 12,346; drawdown from its high-water mark -0.8%.",
    ),
]


def test_every_evidence_item_is_pinned() -> None:
    assert _items() == EXPECTED_ITEMS


def test_without_a_pnl_the_item_says_so() -> None:
    assert _items(pnl=None)[-1] == ("pod:pnl", "pod_pnl", S, "The pod has no P&L history yet.")


def test_two_reports_of_signals_and_risks_are_joined() -> None:
    report = light_report("BBB", "quant_analyst", DAY)
    report = report.model_copy(
        update={
            "signals": (*report.signals, report.signals[0].model_copy(update={"name": "drift"})),
            "risks": ("one", "two"),
        }
    )
    research = {"BBB": {"quant_analyst": report}}
    (item,) = (i for i in _items(research=research) if i[0] == "research:BBB:quant_analyst")
    assert item[3] == (
        "quant_analyst on BBB (confidence 0.60): quant_analyst sees BBB beating estimates "
        "Signals: setup LONG 0.60; drift LONG 0.60. Risks: one; two."
    )


# --- the problems -----------------------------------------------------------------------------


def _good(*skip: str) -> list[Any]:
    """A valid decision for every listed name but `skip`."""
    out = []
    for t in LISTED:
        if t in skip:
            continue
        action = EventAction.HOLD if t in LIVE else EventAction.SKIP
        out.append(ed(t, action, conviction=0.0))
    return out


def _problems(*decisions: Any, rationale: str = "Fine [E:pod:pnl].") -> list[str]:
    return event_problems(draft(*decisions, rationale=rationale), SLATE, LIVE, CFG)


@pytest.mark.parametrize(
    ("decisions", "expected"),
    [
        # an unlisted name, then the rest still checked (a live trade answered OPEN)
        (
            (ed("MSFT", EventAction.SKIP), ed("XOM", EventAction.OPEN, EventSide.LONG)),
            [
                "MSFT is not listed; decide only the listed names.",
                "XOM is a live trade: answer HOLD or EXIT.",
                "Decide every listed name; missing: AAA, BAC, BBB, CCC, DDD, JPM, KO.",
            ],
        ),
        # a repeated name, then the rest still checked (a candidate answered HOLD)
        (
            (
                ed("KO", EventAction.HOLD),
                ed("KO", EventAction.EXIT),
                ed("AAA", EventAction.HOLD),
            ),
            [
                "KO is decided more than once; give one decision per name.",
                "AAA is a candidate: answer OPEN or SKIP.",
                "Decide every listed name; missing: BAC, BBB, CCC, DDD, JPM, XOM.",
            ],
        ),
        (
            (ed("CCC", EventAction.OPEN),),
            [
                "The OPEN of CCC needs a side, LONG or SHORT.",
                "Decide every listed name; missing: AAA, BAC, BBB, DDD, JPM, KO, XOM.",
            ],
        ),
        (
            (ed("BBB", EventAction.OPEN, EventSide.SHORT),),
            [
                "BBB cannot be held short before its earnings; OPEN LONG or SKIP.",
                "Decide every listed name; missing: AAA, BAC, CCC, DDD, JPM, KO, XOM.",
            ],
        ),
        (
            (
                ed("JPM", EventAction.OPEN, EventSide.SHORT),
                ed("BAC", EventAction.OPEN, EventSide.LONG),
            ),
            [
                "A drift trade on JPM must follow the PEAD direction (LONG).",
                "A drift trade on BAC must follow the PEAD direction (SHORT).",
                "Decide every listed name; missing: AAA, BBB, CCC, DDD, KO, XOM.",
            ],
        ),
        (
            (ed("XOM", EventAction.HOLD, cite="pod:pnl"),),
            [
                "The decision on XOM must cite its item, event:XOM.",
                "Decide every listed name; missing: AAA, BAC, BBB, CCC, DDD, JPM, KO.",
            ],
        ),
    ],
)
def test_each_problem_is_exact(decisions: tuple[Any, ...], expected: list[str]) -> None:
    assert _problems(*decisions) == expected


def test_a_drift_open_in_the_pead_direction_and_a_skip_with_a_side_are_fine() -> None:
    decisions = _good("JPM", "BAC")
    decisions += [
        ed("JPM", EventAction.OPEN, EventSide.LONG),
        ed("BAC", EventAction.SKIP, EventSide.LONG, conviction=0.0),
    ]
    assert _problems(*decisions) == []


def test_a_rationale_of_exactly_the_limit_is_fine() -> None:
    limit = CFG.rationale_max_chars
    assert _problems(*_good(), rationale="x" * limit) == []
    assert _problems(*_good(), rationale="x" * (limit + 1)) == [
        f"The rationale is longer than {limit} characters."
    ]


# --- the prompt -------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def lake(tmp_path_factory: pytest.TempPathFactory) -> Lake:
    return build_event_world(tmp_path_factory.mktemp("event-text"))


def test_the_prompt_matches_the_golden_file(lake: Lake) -> None:
    """Every input reaches the prompt (history, reactions, research, news, P&L, the closing
    names), the rows drop the item's own `SYM: ` prefix, and the PM recalls `memory_k` of its own
    lessons by its query (another agent's lesson is not shown); the run id reaches its trace."""
    mem_cfg = AtlasConfig.model_validate(
        {"agents": {"memory": {"embedder": "hash", "min_similarity": 0.0}}}
    )
    memory = AgentMemory(HashEmbedder(), config=mem_cfg)
    for k, text in enumerate(("Drift shorts into results lost money.", "Estimated dates slip.")):
        memory.add_lesson(AGENT, text, created_at=datetime(2024, 4, 1 + k, tzinfo=UTC))
    memory.add_lesson(
        "global_macro_pm", "A macro lesson.", created_at=datetime(2024, 4, 3, tzinfo=UTC)
    )
    settings = CFG.model_copy(update={"memory_k": 1})
    fake = FakeLLM({AGENT: draft(*_good())})
    traces = TraceStore()
    ctx = AgentContext(
        DataView(lake, DAY, CONFIG),
        run_id="run-40",
        memory=memory,
        inputs=_inputs(settings=settings),
    )
    out = event_pm(fake, traces=traces).run(ctx)
    assert not out.low_quality
    text = (
        f"=== system ===\n{system_text(fake.calls[0])}\n=== user ===\n{user_text(fake.calls[0])}\n"
    )
    text = re.sub(r"\bles_[0-9A-Z]{26}\b", "les_<id>", text)  # ids are random
    if UPDATE:
        GOLDEN.parent.mkdir(exist_ok=True)
        GOLDEN.write_text(text, encoding="utf-8")
    assert text == GOLDEN.read_text(encoding="utf-8")
    (trace,) = traces.traces(AGENT)
    assert trace.run_id == "run-40"
    # the pod's own items are stamped one microsecond before the view's cutoff
    stamp = datetime(2024, 5, 1, 11, 59, 59, 999999, tzinfo=UTC)
    assert out.evidence and {e.as_of for e in out.evidence} == {stamp}


def test_the_pm_shows_the_pods_estimate_margin(lake: Lake) -> None:
    # An estimated date is shown with the pod's `estimate_margin_sessions`, not
    # `event_evidence`'s default 3 (mutation run 2: `EventPM.prepare` m29).
    fake = FakeLLM({AGENT: draft(*_good())})
    settings = CFG.model_copy(update={"estimate_margin_sessions": 5})
    ctx = AgentContext(DataView(lake, DAY, CONFIG), inputs=_inputs(settings=settings))
    event_pm(fake).run(ctx)
    user = user_text(fake.calls[0])
    assert "(estimated, an estimate: ±5 sessions)" in user
    assert "±3 sessions" not in user
