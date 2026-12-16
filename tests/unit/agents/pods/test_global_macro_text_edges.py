"""Stage 40 Task 10 (mutation testing, part 9): the exact texts the Global Macro PM is shown and
told, pinned so that the mutants of the text builders of `global_macro.py` die: every evidence
item (id, source, stamp, text) on a slate that takes each branch (a held short, a trend exactly
at the tolerance-shifted strong bound and one exactly at it, a weak and a flat trend, no trend,
a hedge whose flag may stand, one whose flag cannot, one with no correlation, the economist's
views, ineligible ETFs, the outlook ok, failed or absent, the regime with no quadrant and the
stress flag on, the regime missing with and without a reason, the P&L), each `macro_problems`
sentence (including the decisions after an unlisted and a repeated ETF, a hedge flag with no
listed hedge, the rationale at exactly the limit), and the PM's whole prompt (golden file, with
the lessons it recalls)."""

import os
import re
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from etf_world import (
    AGENT,
    CONFIG,
    DAY,
    all_decided,
    build_macro_world,
    macro_pm,
    md,
    regime,
)
from pm_helpers import system_text, user_text

from atlas.agents.context import AgentContext
from atlas.agents.memory import AgentMemory, HashEmbedder
from atlas.agents.pods.base import PodPnL
from atlas.agents.pods.global_macro import (
    NO_VOL,
    TOLERANCE,
    MacroAction,
    MacroDraft,
    MacroItem,
    MacroSlate,
    TrendRow,
    macro_evidence,
    macro_problems,
)
from atlas.agents.trace import TraceStore
from atlas.core.config import AtlasConfig, GlobalMacroPodConfig
from atlas.core.storage import Lake
from atlas.core.types import AssetView, Direction, MacroOutlook
from atlas.data.view import DataView
from atlas.llm import FakeLLM

GOLDEN = Path(__file__).resolve().parent / "golden" / "global_macro_pm_prompt.txt"
UPDATE = os.environ.get("ATLAS_UPDATE_GOLDEN") == "1"

CFG = GlobalMacroPodConfig(hedge_corr_window=63, hedge_max_corr=0.1)
STAMP = datetime(2024, 5, 1, 11, 59, tzinfo=UTC)
SPY_VIEW = AssetView(etf="SPY", direction=Direction.LONG, conviction=0.6, horizon_days=63)
TLT_VIEW = AssetView(etf="TLT", direction=Direction.SHORT, conviction=0.7, horizon_days=21)

ITEMS = (
    # a strong down trend, held short
    MacroItem("EEM", 0.2, TrendRow(-1.0, -0.04), held=-0.03),
    # strong by the tolerance (|b| = 0.5 - 1e-9); a hedge with no correlation
    MacroItem("GLD", 0.15, TrendRow(0.5 - TOLERANCE, 0.02), hedge=True),
    # exactly at the strong bound, held long, with the economist's view
    MacroItem("SPY", 0.16, TrendRow(0.5, 0.03), economist=SPY_VIEW, held=0.05),
    # a weak down trend; a hedge whose flag may stand
    MacroItem(
        "TLT",
        0.12,
        TrendRow(-0.25, -0.01),
        economist=TLT_VIEW,
        hedge=True,
        hedge_corr=-0.4,
        hedge_allowed=True,
    ),
    # no trend; a hedge whose flag cannot stand
    MacroItem("UUP", 0.08, None, hedge=True, hedge_corr=0.35),
    # a flat trend
    MacroItem("XLE", 0.25, TrendRow(0.0, 0.0)),
)
SLATE = MacroSlate(
    items=ITEMS,
    ineligible={"SHY": NO_VOL, "BIL": "delisted"},
    hedge_corr_window=63,
    hedge_max_corr=0.1,
)
PNL = PodPnL(DAY, Decimal("1012345.6"), Decimal("12345.6"), Decimal("1020000"), -0.012)


def _outlook() -> MacroOutlook:
    return MacroOutlook(
        as_of=DAY,
        regime_summary="Late cycle.",
        growth="slowing",
        inflation="sticky",
        policy="on hold",
        credit="tight",
        risks=("recession",),
        asset_views=(SPY_VIEW, TLT_VIEW),
        sector_tilts={},
        risk_appetite=0.35,
        evidence=("macro:1",),
    )


class _Result:
    def __init__(self, output: MacroOutlook, low_quality: bool) -> None:
        self.output, self.low_quality = output, low_quality


TREND_ITEMS = [
    (
        "trend:EEM",
        "tsmom",
        "EEM: TSMOM trend blend -1.00 (down, strong); trend expected return -4.00% a year; "
        "annualised vol 20.0%; held short at 3.00% of NAV.",
    ),
    (
        "trend:GLD",
        "tsmom",
        "GLD: TSMOM trend blend +0.50 (up, strong); trend expected return +2.00% a year; "
        "annualised vol 15.0%; not held. Listed hedge: correlation to the benchmark unknown "
        "(the hedge flag cannot stand).",
    ),
    (
        "trend:SPY",
        "tsmom",
        "SPY: TSMOM trend blend +0.50 (up, strong); trend expected return +3.00% a year; "
        "annualised vol 16.0%; held long at 5.00% of NAV.",
    ),
    (
        "trend:TLT",
        "tsmom",
        "TLT: TSMOM trend blend -0.25 (down, weak); trend expected return -1.00% a year; "
        "annualised vol 12.0%; not held. Listed hedge: correlation of daily returns to the "
        "benchmark over 63 sessions -0.40 (the hedge flag may stand).",
    ),
    (
        "trend:UUP",
        "tsmom",
        "UUP: no TSMOM trend (too short a history); annualised vol 8.0%; not held. Listed "
        "hedge: correlation of daily returns to the benchmark over 63 sessions +0.35 (above "
        "0.10: the hedge flag cannot stand).",
    ),
    (
        "trend:XLE",
        "tsmom",
        "XLE: TSMOM trend blend +0.00 (flat); trend expected return +0.00% a year; annualised "
        "vol 25.0%; not held.",
    ),
    (
        "macro:view:SPY",
        "macro_outlook",
        "The macro economist's view on SPY: LONG, conviction 0.60, horizon 63 sessions.",
    ),
    (
        "macro:view:TLT",
        "macro_outlook",
        "The macro economist's view on TLT: SHORT, conviction 0.70, horizon 21 sessions.",
    ),
    ("ineligible:BIL", "pod_slate", "BIL cannot be decided today: delisted."),
    ("ineligible:SHY", "pod_slate", "SHY cannot be decided today: no volatility: cannot be sized."),
]
REGIME_ITEM = (
    "regime",
    "regime",
    "Regime on 2024-05-01 (data to 2024-04-30): volatility NORMAL, trend UP, macro quadrant "
    "unknown, stress flag on, risk scalar 0.90.",
)
PNL_ITEM = (
    "pod:pnl",
    "pod_pnl",
    "Pod P&L since inception 12,346; drawdown from its high-water mark -1.2%.",
)


def _items(**overrides: Any) -> tuple[list[tuple[str, str, str]], bool]:
    kwargs: dict[str, Any] = {
        "outlook": _outlook(),
        "regime": regime(macro_quadrant=None, stress_flag=True),
        "regime_error": None,
        "pnl": PNL,
        "stamp": STAMP,
        "strong_trend": CFG.strong_trend,
    }
    kwargs.update(overrides)
    evidence, low_quality = macro_evidence(SLATE, **kwargs)
    assert {e.as_of for e in evidence} == {STAMP}
    return [(e.id, e.source, e.text) for e in evidence], low_quality


def test_every_evidence_item_is_pinned() -> None:
    items, low_quality = _items()
    outlook = ("macro:outlook", "macro_outlook", "Macro outlook: Late cycle. Risk appetite 0.35.")
    assert items == [*TREND_ITEMS, outlook, REGIME_ITEM, PNL_ITEM]
    assert low_quality is False


def test_a_failed_outlook_is_flagged_and_a_missing_one_has_no_item() -> None:
    items, low_quality = _items(outlook=_Result(_outlook(), True))
    assert low_quality is True
    assert items[len(TREND_ITEMS)] == (
        "macro:outlook",
        "macro_outlook",
        "The macro outlook of the day failed its checks: its asset views are withheld. Its "
        "regime summary, unreliable: Late cycle.",
    )
    items, low_quality = _items(outlook=_Result(_outlook(), False))
    assert low_quality is False and items[len(TREND_ITEMS)][2].startswith("Macro outlook:")
    items, low_quality = _items(outlook=None)
    assert items == [*TREND_ITEMS, REGIME_ITEM, PNL_ITEM] and low_quality is False


@pytest.mark.parametrize(
    ("error", "text"),
    [
        ("no benchmark bars", "The regime is unavailable today: no benchmark bars."),
        (None, "The regime is unavailable today: not given."),
    ],
)
def test_a_missing_regime_says_why(error: str | None, text: str) -> None:
    items, _ = _items(regime=None, regime_error=error)
    assert items[-2] == ("regime", "regime", text)


def test_without_a_pnl_the_item_says_so() -> None:
    items, _ = _items(pnl=None)
    assert items[-1] == ("pod:pnl", "pod_pnl", "The pod has no P&L history yet.")


# --- the problems -------------------------------------------------------------------------------

TICKERS = [i.ticker for i in ITEMS]


def _draft(*decisions: Any, rationale: str = "Fine [E:pod:pnl].") -> MacroDraft:
    return MacroDraft(decisions=decisions, rationale=rationale)


def _rest(*skip: str) -> list[Any]:
    return [md(t, MacroAction.NONE, 0.0) for t in TICKERS if t not in skip]


@pytest.mark.parametrize(
    ("decisions", "settings", "expected"),
    [
        (
            # a decision after an unlisted ETF is still checked
            (md("QQQ"), md("SPY", hedge=True, cite="macro:view:SPY"), *_rest("SPY")),
            CFG,
            [
                "QQQ is not a listed ETF; decide only on listed ETFs.",
                "The decision on SPY must cite its trend item, trend:SPY.",
                "SPY is not a listed hedge; set hedge only on TLT, GLD, UUP.",
            ],
        ),
        (
            # a decision after a repeated ETF is still checked; one is missing
            (md("SPY"), md("SPY"), md("EEM", hedge=True), *_rest("SPY", "EEM", "XLE")),
            CFG,
            [
                "SPY is decided more than once; give one decision per ETF.",
                "EEM is not a listed hedge; set hedge only on TLT, GLD, UUP.",
                "Decide on every listed ETF; missing: XLE.",
            ],
        ),
        (
            # no listed hedge at all: the sentence says "none"
            (md("SPY", hedge=True), *_rest("SPY")),
            CFG.model_copy(update={"hedges": ("IEF",)}),
            ["SPY is not a listed hedge; set hedge only on none."],
        ),
        (
            (md("SPY"), *_rest("SPY")),
            CFG.model_copy(update={"rationale_max_chars": 100}),
            [],
        ),
    ],
)
def test_each_problem_is_exact(
    decisions: tuple[Any, ...], settings: GlobalMacroPodConfig, expected: list[str]
) -> None:
    assert macro_problems(_draft(*decisions), SLATE, settings) == expected


def test_a_rationale_of_exactly_the_limit_is_fine() -> None:
    settings = CFG.model_copy(update={"rationale_max_chars": 100})
    assert macro_problems(_draft(*_rest(), rationale="x" * 100), SLATE, settings) == []
    assert macro_problems(_draft(*_rest(), rationale="x" * 101), SLATE, settings) == [
        "The rationale is longer than 100 characters."
    ]


# --- the prompt -------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def lake(tmp_path_factory: pytest.TempPathFactory) -> Lake:
    return build_macro_world(tmp_path_factory.mktemp("macro-text"))


def _inputs(**overrides: Any) -> dict[str, Any]:
    inputs: dict[str, Any] = {
        "slate": SLATE,
        "settings": CFG,
        "regime": regime(macro_quadrant=None, stress_flag=True),
        "pnl": PNL,
        "outlook": _outlook(),
    }
    inputs.update(overrides)
    return inputs


def _good() -> MacroDraft:
    return all_decided(
        md("SPY", MacroAction.LONG, 0.6),
        md("TLT", MacroAction.LONG, 0.75, hedge=True),
        md("EEM", MacroAction.SHORT, 0.5),
    )


def test_the_prompt_matches_the_golden_file(lake: Lake) -> None:
    """Every input reaches the prompt (the slate rows with a held short, the hedges, the
    economist's views, the outlook, the regime, the P&L), and the PM recalls `memory_k` of its
    own lessons by its query (another agent's lesson is not shown); the run id reaches its
    trace; the evidence is stamped one microsecond before the view's cutoff."""
    mem_cfg = AtlasConfig.model_validate(
        {"agents": {"memory": {"embedder": "hash", "min_similarity": 0.0}}}
    )
    memory = AgentMemory(HashEmbedder(), config=mem_cfg)
    for k, text in enumerate(("Views against strong trends lost money.", "Hedges drifted.")):
        memory.add_lesson(AGENT, text, created_at=datetime(2024, 4, 1 + k, tzinfo=UTC))
    memory.add_lesson("event_pm", "An event lesson.", created_at=datetime(2024, 4, 3, tzinfo=UTC))
    settings = CFG.model_copy(update={"memory_k": 1})
    fake = FakeLLM({AGENT: _good()})
    traces = TraceStore()
    ctx = AgentContext(
        DataView(lake, DAY, CONFIG),
        run_id="run-40",
        memory=memory,
        inputs=_inputs(settings=settings),
    )
    out = macro_pm(fake, traces=traces).run(ctx)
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
    stamp = datetime(2024, 5, 1, 11, 59, 59, 999999, tzinfo=UTC)
    assert out.evidence and {e.as_of for e in out.evidence} == {stamp}


def test_the_pm_shows_a_missing_regime_with_its_reason(lake: Lake) -> None:
    fake = FakeLLM({AGENT: _good()})
    inputs = _inputs(regime=None, regime_error="no benchmark bars", pnl=None)
    macro_pm(fake).run(AgentContext(DataView(lake, DAY, CONFIG), inputs=inputs))
    user = user_text(fake.calls[0])
    assert "The regime is unavailable today: no benchmark bars." in user
    assert "The pod has no P&L history yet." in user


def test_with_no_hedges_the_prompt_says_none(lake: Lake) -> None:
    fake = FakeLLM({AGENT: all_decided()})
    settings = CFG.model_copy(update={"hedges": ()})
    macro_pm(fake).run(AgentContext(DataView(lake, DAY, CONFIG), inputs=_inputs(settings=settings)))
    assert "only the listed hedges (none) may carry the hedge flag" in system_text(fake.calls[0])


def test_with_memory_k_zero_no_lesson_is_shown(lake: Lake) -> None:
    mem_cfg = AtlasConfig.model_validate(
        {"agents": {"memory": {"embedder": "hash", "min_similarity": 0.0}}}
    )
    memory = AgentMemory(HashEmbedder(), config=mem_cfg)
    memory.add_lesson(AGENT, "A lesson.", created_at=datetime(2024, 4, 1, tzinfo=UTC))
    fake = FakeLLM({AGENT: _good()})
    settings = CFG.model_copy(update={"memory_k": 0})
    ctx = AgentContext(
        DataView(lake, DAY, CONFIG), memory=memory, inputs=_inputs(settings=settings)
    )
    macro_pm(fake).run(ctx)
    assert "A lesson." not in user_text(fake.calls[0])


def test_the_pm_labels_trends_by_the_pods_strong_trend(lake: Lake) -> None:
    """The PM's evidence labels a trend strong or weak by the pod's `strong_trend`, not by
    `macro_evidence`'s default (0.5): at 0.75 SPY's +0.50 and GLD's +0.50 are weak, EEM's -1.00
    is still strong (mutation run 2: `GlobalMacroPM.prepare` m21)."""
    fake = FakeLLM({AGENT: _good()})
    settings = CFG.model_copy(update={"strong_trend": 0.75})
    macro_pm(fake).run(AgentContext(DataView(lake, DAY, CONFIG), inputs=_inputs(settings=settings)))
    user = user_text(fake.calls[0])
    assert "SPY: TSMOM trend blend +0.50 (up, weak)" in user
    assert "GLD: TSMOM trend blend +0.50 (up, weak)" in user
    assert "EEM: TSMOM trend blend -1.00 (down, strong)" in user
    assert "(up, strong)" not in user
