"""Stage 40 Task 4 (plan D5, R9, R12, R13): the Global Macro PM agent with FakeLLM: its
evidence, its prompt and its output checks."""

from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from etf_world import AGENT, CONFIG, DAY, ETFS, all_decided, macro_pm, md, regime
from pm_helpers import system_text, user_text

from atlas.agents.context import AgentContext
from atlas.agents.memory import AgentMemory, HashEmbedder
from atlas.agents.pods.base import PodBook
from atlas.agents.pods.global_macro import (
    MEMORY_QUERY,
    GlobalMacroPM,
    MacroAction,
    MacroDraft,
    MacroItem,
    MacroSlate,
    TrendRow,
    macro_evidence,
    macro_problems,
)
from atlas.core.audit import AuditLog
from atlas.core.config import AtlasConfig, GlobalMacroPodConfig
from atlas.core.errors import ConfigError
from atlas.core.storage import Lake
from atlas.core.types import AssetView, Direction, MacroOutlook
from atlas.data.view import DataView
from atlas.llm import FakeLLM

CFG = GlobalMacroPodConfig()
STAMP = datetime(2024, 5, 1, 11, 59, tzinfo=UTC)


@pytest.fixture(scope="module")
def lake(tmp_path_factory: pytest.TempPathFactory) -> Lake:
    from etf_world import build_macro_world

    return build_macro_world(tmp_path_factory.mktemp("macro-pm"))


def _items() -> tuple[MacroItem, ...]:
    out = []
    for t in ETFS:
        trend = TrendRow(blend=-1.0 if t in ("TLT", "EEM") else 1.0, exp_return=0.03)
        out.append(
            MacroItem(
                ticker=t,
                vol=0.12,
                trend=None if t == "GLD" else trend,
                held=0.05 if t == "SPY" else 0.0,
                hedge=t in CFG.hedges,
                hedge_corr={"TLT": -0.95, "GLD": 0.02, "UUP": 0.97}.get(t),
                hedge_allowed=t == "TLT",
                economist=AssetView(
                    etf="TLT", direction=Direction.SHORT, conviction=0.7, horizon_days=63
                )
                if t == "TLT"
                else None,
            )
        )
    return tuple(out)


SLATE = MacroSlate(
    items=_items(),
    ineligible={"SHY": "no volatility: cannot be sized"},
    hedge_corr_window=126,
    hedge_max_corr=0.0,
)
BOOK = PodBook("global_macro", DAY, {"SPY": 0.05})


def _outlook() -> MacroOutlook:
    return MacroOutlook(
        as_of=DAY,
        regime_summary="Late cycle; growth slowing.",
        growth="slowing",
        inflation="sticky",
        policy="on hold",
        credit="tight",
        risks=("recession",),
        asset_views=(),
        sector_tilts={"Energy": -0.4},
        risk_appetite=0.35,
        evidence=("macro:1",),
    )


class _Result:
    def __init__(self, output: MacroOutlook, low_quality: bool) -> None:
        self.output, self.low_quality = output, low_quality


def _ctx(lake: Lake, memory: AgentMemory | None = None, **overrides: Any) -> AgentContext:
    inputs: dict[str, Any] = {
        "slate": SLATE,
        "book": BOOK,
        "settings": CFG,
        "regime": regime(),
        "pnl": None,
        "outlook": _outlook(),
    }
    inputs.update(overrides)
    return AgentContext(DataView(lake, DAY, CONFIG), memory=memory, inputs=inputs)


def _good() -> MacroDraft:
    return all_decided(
        md("SPY", MacroAction.LONG, 0.6),
        md("TLT", MacroAction.LONG, 0.75, hedge=True),
        md("EEM", MacroAction.SHORT, 0.5),
    )


def test_the_pm_agent() -> None:
    assert (GlobalMacroPM.name, GlobalMacroPM.tier, GlobalMacroPM.tools) == (AGENT, "deep", ())
    assert GlobalMacroPM.output_schema is MacroDraft
    assert macro_pm(FakeLLM()).prompt_version == "pod_global_macro.j2@v1|"


def test_missing_inputs_are_a_config_error(lake: Lake) -> None:
    ctx = _ctx(lake)
    inputs = {k: v for k, v in ctx.inputs.items() if k != "slate"}
    with pytest.raises(ConfigError, match="slate"):
        macro_pm(FakeLLM({AGENT: _good()})).run(AgentContext(ctx.view, inputs=inputs))


def test_a_good_answer_passes(lake: Lake) -> None:
    out = macro_pm(FakeLLM({AGENT: _good()})).run(_ctx(lake))
    assert out.low_quality is False and out.output == _good()


def test_the_evidence() -> None:
    items, low_quality = macro_evidence(
        SLATE, BOOK, outlook=_outlook(), regime=regime(), regime_error=None, pnl=None, stamp=STAMP
    )
    by_id = {e.id: e.text for e in items}
    assert low_quality is False
    assert by_id["trend:SPY"] == (
        "SPY: TSMOM trend blend +1.00 (up, strong); trend expected return +3.00% a year; "
        "annualised vol 12.0%; held long at 5.00% of NAV."
    )
    assert by_id["trend:GLD"] == (
        "GLD: no TSMOM trend (too short a history); annualised vol 12.0%; not held. Listed "
        "hedge: correlation of daily returns to the benchmark over 126 sessions +0.02 "
        "(above 0.00: the hedge flag cannot stand)."
    )
    assert (
        "Listed hedge: correlation of daily returns to the benchmark over 126 sessions -0.95 "
        "(the hedge flag may stand)." in by_id["trend:TLT"]
    )
    assert by_id["macro:view:TLT"] == (
        "The macro economist's view on TLT: SHORT, conviction 0.70, horizon 63 sessions."
    )
    assert (
        by_id["macro:outlook"] == "Macro outlook: Late cycle; growth slowing. Risk appetite 0.35."
    )
    assert by_id["regime"] == (
        "Regime on 2024-05-01 (data to 2024-04-30): volatility NORMAL, trend UP, macro "
        "quadrant Goldilocks, stress flag off, risk scalar 0.90."
    )
    assert by_id["ineligible:SHY"] == "SHY cannot be decided today: no volatility: cannot be sized."
    assert by_id["pod:pnl"] == "The pod has no P&L history yet."
    assert all(e.as_of == STAMP for e in items)


def test_a_failed_outlook_withholds_the_views_and_a_missing_regime_says_so() -> None:
    items, low_quality = macro_evidence(
        SLATE,
        BOOK,
        outlook=_Result(_outlook(), True),
        regime=None,
        regime_error="no benchmark bars",
        pnl=None,
        stamp=STAMP,
    )
    by_id = {e.id: e.text for e in items}
    assert low_quality is True
    assert by_id["macro:outlook"].startswith("The macro outlook of the day failed its checks")
    assert by_id["regime"] == "The regime is unavailable today: no benchmark bars."
    none, _ = macro_evidence(
        SLATE, BOOK, outlook=None, regime=None, regime_error=None, pnl=None, stamp=STAMP
    )
    assert "macro:outlook" not in {e.id for e in none}


def test_the_prompt_states_the_rules(lake: Lake) -> None:
    fake = FakeLLM({AGENT: _good()})
    macro_pm(fake).run(_ctx(lake))
    system, user = system_text(fake.calls[0]), user_text(fake.calls[0])
    assert "Global Macro pod" in system
    assert "conviction of at least 0.70" in system  # the trend-conflict rule
    assert "|blend| >= 0.50" in system
    assert "TLT, GLD, UUP" in system  # the hedges
    assert "Decide the Global Macro book as of 2024-05-01" in user
    assert "- SPY: trend +1.00 (strong up), vol 12.0%, held long [E:trend:SPY]" in user
    assert (
        "- TLT: trend -1.00 (strong down), vol 12.0%, not held, listed hedge (flag may stand), "
        "economist SHORT 0.70 [E:trend:TLT]" in user
    )
    assert (
        "- GLD: no trend, vol 12.0%, not held, listed hedge (flag cannot stand) [E:trend:GLD]"
        in user
    )
    assert "SHY: no volatility: cannot be sized" in user
    assert "[E:regime]" in user


def test_the_prompt_says_when_the_outlook_failed(lake: Lake) -> None:
    fake = FakeLLM({AGENT: _good()})
    macro_pm(fake).run(_ctx(lake, outlook=_Result(_outlook(), True)))
    assert "withheld today" in system_text(fake.calls[0])


def test_memories_are_recalled(lake: Lake) -> None:
    mem_cfg = AtlasConfig.model_validate(
        {"agents": {"memory": {"embedder": "hash", "min_similarity": 0.0}}}
    )
    memory = AgentMemory(HashEmbedder(), config=mem_cfg)
    memory.add_lesson(AGENT, "A macro lesson.", created_at=datetime(2024, 4, 1, tzinfo=UTC))
    fake = FakeLLM({AGENT: _good()})
    macro_pm(fake).run(_ctx(lake, memory))
    assert "A macro lesson." in user_text(fake.calls[0])
    assert MEMORY_QUERY.startswith("global macro pod")
    fake0 = FakeLLM({AGENT: _good()})
    macro_pm(fake0).run(_ctx(lake, memory, settings=CFG.model_copy(update={"memory_k": 0})))
    assert "A macro lesson." not in user_text(fake0.calls[0])


@pytest.mark.parametrize(
    ("answer", "problem"),
    [
        (all_decided(md("QQQ")), "QQQ is not a listed ETF; decide only on listed ETFs."),
        (
            MacroDraft(decisions=(*_good().decisions, md("SPY")), rationale="r"),
            "SPY is decided more than once; give one decision per ETF.",
        ),
        (
            MacroDraft(decisions=(md("SPY"),), rationale="r"),
            "Decide on every listed ETF; missing: EEM, GLD, TLT, UUP, XLE.",
        ),
        (
            all_decided(md("SPY", cite="macro:outlook")),
            "The decision on SPY must cite its trend item, trend:SPY.",
        ),
        (
            all_decided(md("SPY", hedge=True)),
            "SPY is not a listed hedge; set hedge only on TLT, GLD, UUP.",
        ),
        (all_decided(rationale="x" * 1501), "The rationale is longer than 1500 characters."),
    ],
)
def test_each_problem_is_named(answer: MacroDraft, problem: str) -> None:
    assert problem in macro_problems(answer, SLATE, CFG)


def test_a_good_answer_has_no_problem() -> None:
    assert macro_problems(_good(), SLATE, CFG) == []


def test_a_bad_answer_gets_a_repair_turn_then_low_quality(lake: Lake) -> None:
    bad = all_decided(md("QQQ"))
    fake = FakeLLM({AGENT: [bad, bad]})
    out = macro_pm(fake).run(_ctx(lake))
    assert out.low_quality is True and len(fake.calls) == 2


# --- edge cases (Task 10, A3-A4) -----------------------------------------------------------------


def test_the_audit_log_is_the_agents(tmp_path: Path) -> None:
    audit = AuditLog(tmp_path / "audit.jsonl")
    assert macro_pm(FakeLLM(), audit=audit).audit is audit
    assert macro_pm(FakeLLM()).audit is None


def test_a_flat_trend_and_an_unknown_hedge_correlation_are_stated(lake: Lake) -> None:
    items = (
        MacroItem(ticker="SPY", vol=0.12, trend=TrendRow(blend=0.0, exp_return=0.0)),
        MacroItem(ticker="TLT", vol=0.12, trend=TrendRow(blend=0.25, exp_return=0.01), hedge=True),
    )
    slate = MacroSlate(items=items, hedge_corr_window=126)
    evidence, _ = macro_evidence(
        slate, BOOK, outlook=None, regime=None, regime_error="x", pnl=None, stamp=STAMP
    )
    by_id = {e.id: e.text for e in evidence}
    assert by_id["trend:SPY"].startswith("SPY: TSMOM trend blend +0.00 (flat); ")
    assert by_id["trend:TLT"].endswith(
        "Listed hedge: correlation to the benchmark unknown (the hedge flag cannot stand)."
    )
    answer = MacroDraft(
        decisions=(md("SPY", MacroAction.NONE, 0.0), md("TLT", MacroAction.NONE, 0.0)),
        rationale="Nothing [E:pod:pnl].",
    )
    fake = FakeLLM({AGENT: answer})
    macro_pm(fake).run(_ctx(lake, slate=slate))
    text = user_text(fake.calls[0])
    assert "trend +0.00 (flat)" in text and "trend +0.25 (weak up)" in text
