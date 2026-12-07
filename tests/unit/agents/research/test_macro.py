"""Stage 33: the macro economist end to end with FakeLLM (golden prompt, tools, the regime
computed once, the outlook checks and repairs, the stress consistency validator and its
enforcement, the low-quality caps, the evidence list), the per-as-of cache, and the recorded
live 2020-03-16 run replayed offline.

The brief's Verify command runs this file. Its acceptance criteria: a valid outlook offline;
the validator works (`stress_problems` in `check_output`: a repair turn, then `low_quality`;
enforced by `finalize`: every outlook that leaves the agent obeys it); the 2020-03-16 recorded
fixture shows low risk appetite (pre-registered: `risk_appetite <= 0.3`).
"""

import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from macro_world import AS_OF, CONFIG, SECTORS, MacroWorld

from atlas.agents.context import AgentContext
from atlas.agents.research import MacroEconomist, macro_registry
from atlas.agents.research.macro import (
    MEMORY_QUERY,
    NARRATIVES,
    RISK_SLACK,
    MacroOutlookCache,
    is_stressed,
    stress_problems,
)
from atlas.agents.tools import macro_tools as mt
from atlas.agents.trace import TraceStore
from atlas.core.config import AtlasConfig
from atlas.core.errors import ConfigError, DataError, LLMError
from atlas.core.types.research import AssetView, Direction, MacroOutlook, StressOverride
from atlas.llm import FakeLLM, LLMGateway
from atlas.llm.providers.fake import FakeReply
from atlas.llm.schemas import ProviderRequest, ToolCall
from atlas.quant.regime import RegimeState

GOLDEN = Path(__file__).resolve().parent / "golden" / "macro_economist_prompt.txt"
UPDATE = os.environ.get("ATLAS_UPDATE_GOLDEN") == "1"

AGENT = "macro_economist"
STEP = (AGENT, "round-1")
REPAIR = (AGENT, "output_repair")
EVIDENCE_REPAIR = (AGENT, "evidence_repair")
DAY = AS_OF.isoformat()
REGIME = f"regime:{DAY}:market"
REGIME_GAP = f"gap:macro:{DAY}:get_regime_state"
HY = f"macro:BAMLH0A0HYM2:{DAY}"
CPI = f"macro:CPIAUCSL:{DAY}"
SPY = f"xasset:SPY:{DAY}"
TLT = f"xasset:TLT:{DAY}"
COVERAGE = f"xasset:{DAY}:coverage"
NEWS_COVERAGE = f"mnews:{DAY}:3d"
NONE_AHEAD = f"evt:macro:{DAY}:none:14d"
FED_CUT = "evt:macro:fomc-2020-03-15"
NEWS = "news:m1"
FAKE_ID = f"macro:NOSUCH:{DAY}"
CAP = 0.5


def regime(day: date = AS_OF, stress: bool = True) -> RegimeState:
    return RegimeState(
        as_of=day,
        data_date=min(date(2020, 3, 13), day - timedelta(days=1)),
        vol_regime="CRISIS",
        trend_regime="DOWN",
        hmm_probs=None,
        hmm_labels=(),
        macro_quadrant=None,
        stress_flag=stress,
        risk_scalar=0.25,
    )


def view_on(etf: str = "TLT", **kw: Any) -> AssetView:
    values: dict[str, Any] = {
        "etf": etf,
        "direction": Direction.LONG,
        "conviction": 0.6,
        "horizon_days": 21,
        "evidence_ids": (TLT,),
    }
    return AssetView(**{**values, **kw})


def outlook(**kw: Any) -> MacroOutlook:
    """A cited outlook that passes every check on a stressed day (risk appetite 0.2)."""
    values: dict[str, Any] = {
        "as_of": AS_OF,
        "regime_summary": (
            "The volatility regime is CRISIS and the trend regime DOWN, and the stress flag is "
            f"ON [E:{REGIME}]."
        ),
        "growth": f"Equities fell hard in a few weeks [E:{SPY}].",
        "inflation": f"Consumer inflation is close to the Fed's goal [E:{CPI}].",
        "policy": f"The Fed cut rates to zero on Sunday [E:{FED_CUT}] [E:{NEWS}].",
        "credit": f"High-yield spreads widened sharply [E:{HY}].",
        "risks": (f"A deeper recession would widen spreads further [E:{HY}].",),
        "asset_views": (view_on(),),
        "sector_tilts": {"Utilities": 0.3, "Energy": -0.4},
        "risk_appetite": 0.2,
        "evidence": (REGIME,),
    }
    return MacroOutlook(**{**values, **kw})


def override(*ids: str, text: str = "The Fed's emergency cut caps the downside.") -> StressOverride:
    return StressOverride(explanation=text, evidence_ids=ids or (FED_CUT,))


def economist(fake: FakeLLM, config: AtlasConfig = CONFIG, **kw: Any) -> MacroEconomist:
    return MacroEconomist(LLMGateway(fake, config), config=config, traces=TraceStore(), **kw)


def ctx(mworld: MacroWorld, *, day: date = AS_OF, **inputs: Any) -> AgentContext:
    return AgentContext(mworld.view(day=day), inputs=inputs)


def stressed_ctx(mworld: MacroWorld) -> AgentContext:
    return ctx(mworld, regime=regime(stress=True))


def calm_ctx(mworld: MacroWorld) -> AgentContext:
    return ctx(mworld, regime=regime(stress=False))


def user_text(request: ProviderRequest) -> str:
    return request.messages[1].content


def system_text(request: ProviderRequest) -> str:
    return request.messages[0].content


def finished(output: MacroOutlook) -> MacroOutlook:
    """`output` as `finalize` returns it when nothing needs enforcing and every id is shown:
    the model's `evidence` followed by every other id it cites, in first-seen order."""
    from atlas.agents.evidence import check_citations

    ids = dict.fromkeys([*output.evidence, *check_citations(output, ()).cited])
    return output.model_copy(update={"evidence": tuple(ids)})


ALLOWED = frozenset({HY, CPI, SPY, TLT, FED_CUT, NEWS})


# --- the validator ----------------------------------------------------------------------------


def test_not_stressed_any_risk_appetite_is_fine() -> None:
    assert stress_problems(outlook(risk_appetite=0.95), False, CAP, ALLOWED) == []


@pytest.mark.parametrize("appetite", [0.0, 0.3, CAP, CAP + RISK_SLACK / 2])
def test_stressed_at_or_below_the_cap_is_fine(appetite: float) -> None:
    assert stress_problems(outlook(risk_appetite=appetite), True, CAP, ALLOWED) == []


@pytest.mark.parametrize("appetite", [CAP + 2 * RISK_SLACK, 0.51, 0.9, 1.0])
def test_stressed_above_the_cap_is_a_problem(appetite: float) -> None:
    (problem,) = stress_problems(outlook(risk_appetite=appetite), True, CAP, ALLOWED)
    assert f"risk_appetite {appetite:g}" in problem
    assert "at most 0.5" in problem and "stress_override" in problem


def test_a_justified_override_keeps_a_higher_risk_appetite() -> None:
    for justifier in sorted(ALLOWED):
        out = outlook(risk_appetite=0.8, stress_override=override(justifier))
        assert stress_problems(out, True, CAP, ALLOWED) == [], justifier


@pytest.mark.parametrize("ids", [(REGIME,), (REGIME_GAP,), (COVERAGE,), (FAKE_ID,)])
def test_an_override_citing_no_justifier_does_not_count(ids: tuple[str, ...]) -> None:
    out = outlook(risk_appetite=0.8, stress_override=override(*ids))
    problems = stress_problems(out, True, CAP, ALLOWED)
    assert len(problems) == 2
    assert problems[0].startswith("stress_override:") and "include none" in problems[0]
    assert "risk_appetite 0.8" in problems[1]


def test_one_justifier_among_the_ids_is_enough() -> None:
    out = outlook(risk_appetite=0.8, stress_override=override(REGIME, HY))
    assert stress_problems(out, True, CAP, ALLOWED) == []


def test_an_override_while_not_stressed_is_needless() -> None:
    out = outlook(risk_appetite=0.8, stress_override=override(HY))
    (problem,) = stress_problems(out, False, CAP, ALLOWED)
    assert problem.startswith("stress_override:") and "null" in problem


def test_an_unknown_regime_counts_as_stressed() -> None:
    assert is_stressed(None)
    assert is_stressed(regime(stress=True))
    assert not is_stressed(regime(stress=False))


# --- the prompt -------------------------------------------------------------------------------


def test_the_prompt_matches_the_golden_file(mworld: MacroWorld) -> None:
    fake = FakeLLM({STEP: outlook()})
    economist(fake).run(stressed_ctx(mworld))
    request = fake.calls[0]
    text = f"=== system ===\n{system_text(request)}\n=== user ===\n{user_text(request)}\n"
    if UPDATE:
        GOLDEN.parent.mkdir(exist_ok=True)
        GOLDEN.write_text(text, encoding="utf-8")
    assert text == GOLDEN.read_text(encoding="utf-8")


def test_the_prompt_holds_every_prefetched_item_the_rules_and_the_tools(
    mworld: MacroWorld,
) -> None:
    fake = FakeLLM({STEP: outlook()})
    out = economist(fake).run(stressed_ctx(mworld))
    request = fake.calls[0]
    user, system = user_text(request), system_text(request)
    assert out.trace.evidence_ids == tuple(e.id for e in mt.prefetch(mworld.view(), regime()))
    for evidence_id in out.trace.evidence_ids:
        assert f"[E:{evidence_id}]" in user
    assert {i.split(":")[0] for i in out.trace.evidence_ids} == {
        "regime",
        "macro",
        "mnews",
        "news",
        "xasset",
        "evt",
    }
    assert "risk_appetite must be at most 0.5" in system
    assert "from 5 to 126" in system
    assert "Today is 2020-03-16." in system
    for etf in ("SPY", "TLT", "HYG", "GLD", "BIL"):
        assert etf in system
    for sector in SECTORS.values():
        assert sector in system
    assert f"[E:{REGIME}]" in system and f"[E:{REGIME_GAP}]" in system
    assert 'as_of "2020-03-16"' in user
    assert request.schema is MacroOutlook
    assert [t.name for t in request.tools or ()] == [t.name for t in mt.MACRO_TOOLS]
    assert {t.name for t in macro_registry().tools} >= {t.name for t in mt.MACRO_TOOLS}


def test_the_prompt_says_how_to_write_dates(mworld: MacroWorld) -> None:
    """Part 4: the first live recording (prompt v1) was `low_quality` only because the model
    wrote "on March 15" and "on March 11": the shared grounding check strips ISO dates and reads
    a day written in words as a number no item states. The prompt now says so (v2)."""
    from atlas.agents.research.checks import ungrounded_numbers

    fake = FakeLLM({STEP: outlook()})
    agent = economist(fake)
    agent.run(stressed_ctx(mworld))
    system = system_text(fake.calls[0])
    assert "Write every date as YYYY-MM-DD (for example 2020-03-16)" in system
    assert 'never in words ("March 15")' in system
    assert agent.prompt_version.startswith("macro_economist.j2@v2|")
    item = {"news:a": "Fed Slashes Target Range for Benchmark Rate to Zero to 0.25%"}
    iso = "The Fed cut its target range to zero to 0.25% on 2020-03-15 [E:news:a]."
    words = "The Fed cut its target range to zero to 0.25% on March 15 [E:news:a]."
    assert ungrounded_numbers(iso, item) == []
    assert ungrounded_numbers(words, item) == [words]


def test_the_economist_is_deep_tier_and_asks_its_memory(mworld: MacroWorld) -> None:
    class Memory:
        def __init__(self) -> None:
            self.queries: list[tuple[str, str, str | None]] = []

        def recall(self, agent: str, query: str, as_of: Any, k: Any, symbol: Any, **_: Any) -> list:
            self.queries.append((agent, query, symbol))
            return []

    memory = Memory()
    fake = FakeLLM({STEP: outlook()})
    view = mworld.view()
    economist(fake).run(AgentContext(view, memory=memory, inputs={"regime": regime()}))  # type: ignore[arg-type]
    assert memory.queries == [(AGENT, MEMORY_QUERY, None)]
    assert MacroEconomist.tier == "deep"
    assert fake.calls[0].tier == "deep"


# --- the regime -------------------------------------------------------------------------------


def counting_regime(monkeypatch: pytest.MonkeyPatch, result: RegimeState | Exception) -> list[date]:
    calls: list[date] = []

    def fake(view: Any) -> RegimeState:
        calls.append(view.day)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(mt, "regime_at", fake)
    return calls


def test_without_a_regime_it_is_computed_once_per_run(
    mworld: MacroWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = counting_regime(monkeypatch, regime(stress=True))
    high = outlook(risk_appetite=0.8)
    call = ToolCall(id="t1", name="get_regime_state", arguments={})
    fake = FakeLLM({STEP: FakeReply(tool_calls=(call,)), (AGENT, "round-2"): high, REPAIR: high})
    out = economist(fake).run(ctx(mworld))
    assert calls == [AS_OF]  # prefetch, the tool call, the checks and finalize share it
    assert f"[E:{REGIME}]" in user_text(fake.calls[0])
    assert out.low_quality and out.output.risk_appetite == pytest.approx(CAP)


def test_a_regime_that_cannot_be_computed_is_a_gap_and_the_run_is_stressed(
    mworld: MacroWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = counting_regime(monkeypatch, DataError("too little history for the regime"))
    summary = (
        "The regime could not be computed today, so the market is treated as stressed "
        f"[E:{REGIME_GAP}]."
    )
    high = outlook(regime_summary=summary, risk_appetite=0.8, evidence=(REGIME_GAP,))
    call = ToolCall(id="t1", name="get_regime_state", arguments={})
    fake = FakeLLM({STEP: FakeReply(tool_calls=(call,)), (AGENT, "round-2"): high, REPAIR: high})
    out = economist(fake).run(ctx(mworld))
    assert calls == [AS_OF]  # the tool reports the earlier error, it does not try again
    user = user_text(fake.calls[0])
    assert f"[E:{REGIME_GAP}]" in user and "too little history" in user
    assert "too little history" in fake.calls[1].messages[-1].content  # the tool's error text
    assert out.low_quality
    assert any("risk_appetite 0.8" in p for p in out.problems)
    assert out.output.risk_appetite == pytest.approx(CAP)


def test_the_small_world_cannot_compute_the_regime_so_it_fails_safe(mworld: MacroWorld) -> None:
    summary = f"The regime could not be computed today [E:{REGIME_GAP}]."
    high = outlook(regime_summary=summary, risk_appetite=0.9, evidence=(REGIME_GAP,))
    fake = FakeLLM({STEP: high, REPAIR: high})
    out = economist(fake).run(ctx(mworld))
    assert f"[E:{REGIME_GAP}]" in user_text(fake.calls[0])
    assert out.output.risk_appetite == pytest.approx(CAP)


def test_a_regime_of_another_day_or_type_fails_the_run(mworld: MacroWorld) -> None:
    fake = FakeLLM({STEP: outlook()})
    agent = economist(fake)
    with pytest.raises(ConfigError, match="cannot inform"):
        agent.run(ctx(mworld, regime=regime(date(2020, 3, 13))))
    with pytest.raises(ConfigError, match="must be a RegimeState"):
        agent.run(ctx(mworld, regime="CRISIS"))
    assert fake.calls == []
    assert [t.status for t in agent.traces.traces(AGENT)] == ["failed", "failed"]


# --- a good outlook ---------------------------------------------------------------------------


def test_a_cited_consistent_outlook_is_ok(mworld: MacroWorld) -> None:
    fake = FakeLLM({STEP: outlook()})
    out = economist(fake).run(stressed_ctx(mworld))
    assert out.trace.status == "ok" and not out.low_quality and out.problems == ()
    assert out.output == finished(outlook())
    assert len(fake.calls) == 1
    assert out.trace.agent == AGENT and out.trace.tier == "deep"


def test_a_calm_day_allows_a_high_risk_appetite(mworld: MacroWorld) -> None:
    calm = outlook(
        regime_summary=f"The volatility regime is CRISIS and the trend regime DOWN [E:{REGIME}].",
        risk_appetite=0.9,
    )
    out = economist(FakeLLM({STEP: calm})).run(calm_ctx(mworld))
    assert out.trace.status == "ok"
    assert out.output.risk_appetite == pytest.approx(0.9)


# --- the validator in the run -----------------------------------------------------------------


def test_stressed_above_the_cap_gets_a_repair_turn_and_the_repaired_answer_passes(
    mworld: MacroWorld,
) -> None:
    fake = FakeLLM({STEP: outlook(risk_appetite=0.8), REPAIR: outlook(risk_appetite=0.3)})
    out = economist(fake).run(stressed_ctx(mworld))
    assert len(fake.calls) == 2
    repair = fake.calls[1].messages[-1].content
    assert "risk_appetite 0.8" in repair and "at most 0.5" in repair
    assert out.trace.status == "ok"
    assert out.output.risk_appetite == pytest.approx(0.3)


def test_an_unrepaired_answer_is_low_quality_and_lowered_to_the_cap(mworld: MacroWorld) -> None:
    high = outlook(risk_appetite=0.8)
    out = economist(FakeLLM({STEP: high, REPAIR: high})).run(stressed_ctx(mworld))
    assert out.low_quality and out.trace.status == "low_quality"
    assert any("risk_appetite 0.8" in p for p in out.problems)
    assert out.output.risk_appetite == pytest.approx(CAP)


def test_a_justified_override_keeps_its_value(mworld: MacroWorld) -> None:
    high = outlook(risk_appetite=0.8, stress_override=override(FED_CUT, NEWS))
    out = economist(FakeLLM({STEP: high})).run(stressed_ctx(mworld))
    assert out.trace.status == "ok"
    assert out.output.risk_appetite == pytest.approx(0.8)
    assert out.output.stress_override == high.stress_override


def test_an_override_citing_the_regime_item_is_dropped_and_the_appetite_lowered(
    mworld: MacroWorld,
) -> None:
    high = outlook(risk_appetite=0.8, stress_override=override(REGIME))
    fake = FakeLLM({STEP: high, REPAIR: high})
    out = economist(fake).run(stressed_ctx(mworld))
    assert "include none" in fake.calls[1].messages[-1].content
    assert out.low_quality
    assert out.output.stress_override is None
    assert out.output.risk_appetite == pytest.approx(CAP)


def test_a_needless_override_on_a_calm_day_is_dropped(mworld: MacroWorld) -> None:
    calm = outlook(
        regime_summary=f"The volatility regime is CRISIS and the trend regime DOWN [E:{REGIME}].",
        risk_appetite=0.8,
        stress_override=override(HY),
    )
    # The low-quality cap on the risk appetite is set to 1 so only the stress rule could act.
    config = AtlasConfig.model_validate({"agents": {"macro": {"low_quality_risk_appetite_cap": 1}}})
    fake = FakeLLM({STEP: calm, REPAIR: calm})
    context = AgentContext(mworld.view(config=config), inputs={"regime": regime(stress=False)})
    out = economist(fake, config).run(context)
    assert out.low_quality
    assert out.output.stress_override is None
    assert out.output.risk_appetite == pytest.approx(0.8)  # stress cap: stress only


@pytest.mark.parametrize("justify", [None, (REGIME,)])
def test_the_stress_rule_alone_lowers_an_unjustified_risk_appetite(
    mworld: MacroWorld, justify: tuple[str, ...] | None
) -> None:
    # Audit A4: with the low-quality cap at 1 the low-quality hook leaves 0.9 alone, so the
    # enforcement in `finalize_with_evidence` is the only guard: it must lower 0.9 to the
    # stress cap and drop an override that cites no justifier.
    high = outlook(risk_appetite=0.9, stress_override=override(*justify) if justify else None)
    config = AtlasConfig.model_validate({"agents": {"macro": {"low_quality_risk_appetite_cap": 1}}})
    context = AgentContext(mworld.view(config=config), inputs={"regime": regime(stress=True)})
    out = economist(FakeLLM({STEP: high, REPAIR: high}), config).run(context)
    assert out.low_quality
    assert out.output.stress_override is None
    assert out.output.risk_appetite == pytest.approx(CAP)


@pytest.mark.parametrize("appetite", [0.0, 0.25, 0.5, 0.51, 0.7, 1.0])
@pytest.mark.parametrize("justify", [None, (REGIME,), (HY,)])
@pytest.mark.parametrize("stress", [True, False])
def test_every_outlook_that_leaves_the_agent_obeys_the_rule(
    mworld: MacroWorld, appetite: float, justify: tuple[str, ...] | None, stress: bool
) -> None:
    out_in = outlook(
        risk_appetite=appetite, stress_override=override(*justify) if justify else None
    )
    out = economist(FakeLLM({STEP: out_in, REPAIR: out_in})).run(
        ctx(mworld, regime=regime(stress=stress))
    )
    result = out.output
    assert stress_problems(result, stress, CAP, ALLOWED) == []
    if result.stress_override is None and stress:
        assert result.risk_appetite <= CAP + RISK_SLACK


# --- the other checks -------------------------------------------------------------------------


def problems_of(
    mworld: MacroWorld, out: MacroOutlook, regime_state: RegimeState | None = None
) -> list[str]:
    agent = economist(FakeLLM({}))
    context = ctx(mworld, regime=regime_state or regime())
    return list(agent.check_output(context, out))


def test_the_good_outlook_has_no_problem(mworld: MacroWorld) -> None:
    assert problems_of(mworld, outlook()) == []


def test_as_of_must_be_the_decision_day(mworld: MacroWorld) -> None:
    (problem,) = problems_of(mworld, outlook(as_of=date(2020, 3, 13)))
    assert problem == "as_of must be 2020-03-16, not 2020-03-13"


@pytest.mark.parametrize("field", NARRATIVES[1:])
def test_each_narrative_must_cite_an_item_inline(mworld: MacroWorld, field: str) -> None:
    (problem,) = problems_of(mworld, outlook(**{field: "Nothing much to say here."}))
    assert problem.startswith(field) and "[E:<id>]" in problem


def test_the_regime_summary_cites_the_regime_item_and_names_its_labels(mworld: MacroWorld) -> None:
    problems = problems_of(mworld, outlook(regime_summary=f"Markets are falling [E:{SPY}]."))
    assert any(f"[E:{REGIME}]" in p for p in problems)
    assert any("CRISIS" in p and "DOWN" in p for p in problems)
    assert any("stress flag" in p for p in problems)
    lower = "volatility regime crisis, trend regime down, stress flag on"
    assert problems_of(mworld, outlook(regime_summary=f"The {lower} [E:{REGIME}].")) == []


@pytest.mark.parametrize(
    ("vol", "trend", "summary"),
    [
        ("HIGH", "UP", "Volatility is higher and stocks may update their highs"),
        ("CRISIS", "DOWN", "A crisis-like downturn"),
        ("LOW", "NEUTRAL", "Volatility is lower and the trend neutralised"),
    ],
)
def test_a_label_counts_only_as_a_whole_word(
    mworld: MacroWorld, vol: str, trend: str, summary: str
) -> None:
    """Audit A2: "higher" does not name the HIGH regime, nor "downturn" DOWN (the labels were
    matched as word starts). "crisis-like" names CRISIS (a hyphen ends a word)."""
    state = regime().model_copy(update={"vol_regime": vol, "trend_regime": trend})
    text = f"{summary}, stress flag on [E:{REGIME}]."
    problems = problems_of(mworld, outlook(regime_summary=text), state)
    assert any("must name today's volatility regime" in p for p in problems)
    named = f"The volatility regime is {vol}, the trend regime {trend}, stress on [E:{REGIME}]."
    assert problems_of(mworld, outlook(regime_summary=named), state) == []


def test_the_stress_flag_need_not_be_named_on_a_calm_day(mworld: MacroWorld) -> None:
    summary = f"The volatility regime is CRISIS and the trend regime DOWN [E:{REGIME}]."
    assert problems_of(mworld, outlook(regime_summary=summary), regime(stress=False)) == []


def test_without_a_regime_the_summary_cites_the_gap_item(mworld: MacroWorld) -> None:
    agent = economist(FakeLLM({}))
    context = ctx(mworld, **{mt.REGIME_ERROR: "too little history"})
    problems = list(agent.check_output(context, outlook()))
    assert any(f"[E:{REGIME_GAP}]" in p for p in problems)
    gap = outlook(regime_summary=f"The regime could not be computed [E:{REGIME_GAP}].")
    assert list(agent.check_output(context, gap)) == []


def test_numbers_need_tags_everywhere(mworld: MacroWorld) -> None:
    out = outlook(
        inflation=f"Consumer inflation is near the goal [E:{CPI}]. It ran at 2.72% a year.",
        risks=("Spreads could double.", "Payrolls could fall by 500,000."),
        risk_appetite=0.8,
        stress_override=override(HY, text="Spreads are only 6.52 points."),
    )
    (problem,) = [p for p in problems_of(mworld, out) if "needs an [E:<id>] tag" in p]
    assert "It ran at 2.72% a year." in problem
    assert "Payrolls could fall by 500,000." in problem
    assert "Spreads could double." not in problem
    assert "6.52" not in problem  # the override's ids are its tags


def test_asset_views_name_macro_etfs_once_with_a_horizon_in_range(mworld: MacroWorld) -> None:
    views = (
        view_on("AAPL"),
        view_on("TLT"),
        view_on("tlt"),
        view_on("GLD", horizon_days=4),
        view_on("SPY", horizon_days=127),
        view_on("IEF", horizon_days=5),
        view_on("SHY", horizon_days=126),
    )
    problems = problems_of(mworld, outlook(asset_views=views))
    assert len(problems) == 4
    assert "asset_views[0]: AAPL is not one of the macro ETFs" in problems[0]
    assert "asset_views[2]: TLT is named twice" in problems[1]
    assert "asset_views[3]: horizon_days 4" in problems[2] and "5 to 126" in problems[2]
    assert "asset_views[4]: horizon_days 127" in problems[3]


def test_sector_tilts_name_sectors_of_the_universe_ignoring_case(mworld: MacroWorld) -> None:
    good = {"utilities": 0.2, "INFORMATION TECHNOLOGY": -0.1, "Real Estate": 0.0}
    assert problems_of(mworld, outlook(sector_tilts=good)) == []
    (problem,) = problems_of(mworld, outlook(sector_tilts={"Crypto": 0.5, "Energy": 0.1}))
    assert problem.startswith("sector_tilts: Crypto is not a sector")
    assert "Utilities" in problem and "Energy" in problem


def test_every_number_must_be_stated_by_the_item_it_cites(mworld: MacroWorld) -> None:
    grounded = outlook(growth=f"SPY fell 31.30% over 21 sessions [E:{SPY}].")
    fake = FakeLLM({STEP: grounded})
    assert economist(fake).run(stressed_ctx(mworld)).trace.status == "ok"
    wrong = outlook(
        growth=f"SPY fell 40% over 21 sessions [E:{SPY}].",
        risk_appetite=0.8,
        stress_override=override(HY, text=f"Spreads are only 9.99 points [E:{HY}]."),
    )
    fake = FakeLLM({STEP: wrong, REPAIR: wrong})
    out = economist(fake).run(stressed_ctx(mworld))
    repair = fake.calls[1].messages[-1].content
    assert "growth[0]: SPY fell 40%" in repair
    assert "stress_override[0]: Spreads are only 9.99" in repair
    assert out.low_quality


# --- low quality and the evidence list --------------------------------------------------------


def test_a_low_quality_outlook_caps_convictions_and_risk_appetite(mworld: MacroWorld) -> None:
    bad = outlook(
        regime_summary=f"The volatility regime is CRISIS and the trend regime DOWN [E:{REGIME}].",
        asset_views=(view_on(conviction=0.9), view_on("GLD", conviction=0.2)),
        risk_appetite=0.9,
        evidence=(REGIME, FAKE_ID),
    )
    fake = FakeLLM({STEP: bad, EVIDENCE_REPAIR: bad})
    out = economist(fake).run(calm_ctx(mworld))
    assert out.low_quality and FAKE_ID in out.citations.unknown
    assert [v.conviction for v in out.output.asset_views] == [pytest.approx(0.3), 0.2]
    assert out.output.risk_appetite == pytest.approx(0.5)  # low_quality_risk_appetite_cap
    assert FAKE_ID not in out.output.evidence


def test_the_low_quality_caps_come_from_the_config(mworld: MacroWorld) -> None:
    config = AtlasConfig.model_validate(
        {
            "agents": {
                "low_quality_confidence_cap": 0.1,
                "macro": {"low_quality_risk_appetite_cap": 0.2},
            }
        }
    )
    agent = economist(FakeLLM({}), config)
    context = AgentContext(mworld.view(config=config), inputs={"regime": regime(stress=False)})
    capped = agent.cap_low_quality(context, outlook(risk_appetite=0.9), 0.1)
    assert capped.asset_views[0].conviction == pytest.approx(0.1)
    assert capped.risk_appetite == pytest.approx(0.2)
    low = outlook(risk_appetite=0.1)
    assert agent.cap_low_quality(context, low, 0.9) is low


def test_the_evidence_list_holds_every_cited_id_once_in_first_seen_order(
    mworld: MacroWorld,
) -> None:
    out = economist(FakeLLM({STEP: outlook(evidence=(HY, REGIME))})).run(stressed_ctx(mworld))
    assert out.output.evidence == (HY, REGIME, SPY, CPI, FED_CUT, NEWS, TLT)
    with_override = outlook(
        risk_appetite=0.8, evidence=(), stress_override=override(NONE_AHEAD, HY)
    )
    out = economist(FakeLLM({STEP: with_override})).run(stressed_ctx(mworld))
    assert out.output.evidence == (REGIME, SPY, CPI, FED_CUT, NEWS, HY, TLT, NONE_AHEAD)


def test_a_dropped_override_leaves_its_ids_out_of_the_evidence_list(mworld: MacroWorld) -> None:
    high = outlook(risk_appetite=0.8, stress_override=override(REGIME, NEWS_COVERAGE))
    out = economist(FakeLLM({STEP: high, REPAIR: high})).run(stressed_ctx(mworld))
    assert out.output.stress_override is None
    assert NEWS_COVERAGE not in out.output.evidence


# --- the cache (Task 8) -----------------------------------------------------------------------


FRIDAY = date(2020, 3, 13)
THURSDAY = date(2020, 3, 12)


def runs(agent: MacroEconomist) -> int:
    return len(agent.traces.traces(AGENT))


def dated(request: ProviderRequest) -> MacroOutlook:
    """The good outlook written for the request's own decision day (any step)."""
    found = re.search(r'as_of "(\d{4}-\d{2}-\d{2})"', user_text(request))
    assert found
    return MacroOutlook.model_validate_json(outlook().model_dump_json().replace(DAY, found[1]))


ANY_STEP = (AGENT, None)


def test_one_run_per_as_of_for_every_consumer(mworld: MacroWorld) -> None:
    agent = economist(FakeLLM({STEP: outlook()}))
    cache = MacroOutlookCache(agent)
    first = cache.get(mworld.view(), regime=regime())
    again = [cache.get(mworld.view(), regime=regime()) for _ in range(3)]
    assert all(out is first for out in again)
    assert runs(agent) == 1
    assert first.output == finished(outlook())
    assert AS_OF in cache and len(cache) == 1


def test_parallel_consumers_of_one_day_share_one_run(mworld: MacroWorld) -> None:
    started = threading.Event()

    def slow(request: ProviderRequest) -> MacroOutlook:
        started.set()
        time.sleep(0.2)  # every other thread asks while this run is in flight
        return outlook()

    fake = FakeLLM({STEP: slow})
    agent = economist(fake)
    cache = MacroOutlookCache(agent)
    view = mworld.view()
    barrier = threading.Barrier(8)

    def consume() -> object:
        barrier.wait()
        return cache.get(view, regime=regime())

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: consume(), range(8)))
    assert started.is_set()
    assert len({id(r) for r in results}) == 1
    assert runs(agent) == 1 and len(fake.calls) == 1


def test_different_days_run_separately(mworld: MacroWorld) -> None:
    agent = economist(FakeLLM({ANY_STEP: dated}))
    cache = MacroOutlookCache(agent)
    monday = cache.get(mworld.view(), regime=regime())
    friday = cache.get(mworld.view(day=FRIDAY), regime=regime(FRIDAY))
    assert monday is not friday
    assert (monday.output.as_of, friday.output.as_of) == (AS_OF, FRIDAY)
    assert runs(agent) == 2
    assert set(cache.days()) == {AS_OF, FRIDAY}


def test_a_failed_run_is_cached_and_raised_to_every_consumer(mworld: MacroWorld) -> None:
    fake = FakeLLM({STEP: LLMError("provider down")})
    agent = economist(fake)
    cache = MacroOutlookCache(agent)
    for _ in range(3):
        with pytest.raises(LLMError, match="provider down"):
            cache.get(mworld.view(), regime=regime())
    assert len(fake.calls) == 1  # no repeated spend on a failed day
    (trace,) = agent.traces.traces(AGENT)
    assert trace.status == "failed"


def test_each_consumer_of_a_failed_day_gets_the_original_traceback(mworld: MacroWorld) -> None:
    """Audit A3: re-raising the one cached exception object appended every consumer's frames
    to its traceback (it grew with each raise); each raise now starts from the run's own."""
    import traceback

    cache = MacroOutlookCache(economist(FakeLLM({STEP: LLMError("provider down")})))
    depths = []
    for _ in range(4):
        with pytest.raises(LLMError) as excinfo:
            cache.get(mworld.view(), regime=regime())
        depths.append(len(traceback.extract_tb(excinfo.value.__traceback__)))
    assert len(set(depths)) == 1, depths


def test_invalidate_forgets_one_day(mworld: MacroWorld) -> None:
    agent = economist(FakeLLM({ANY_STEP: dated}))
    cache = MacroOutlookCache(agent)
    first = cache.get(mworld.view(), regime=regime())
    cache.get(mworld.view(day=FRIDAY), regime=regime(FRIDAY))
    before = runs(agent)
    assert cache.invalidate(AS_OF) is True
    assert cache.invalidate(AS_OF) is False
    assert AS_OF not in cache and FRIDAY in cache
    second = cache.get(mworld.view(), regime=regime())
    assert second is not first and runs(agent) == before + 1
    assert cache.invalidate(mworld.view().as_of) is True  # by the view's AsOf too


def test_the_cache_keeps_the_newest_days_up_to_its_size(mworld: MacroWorld) -> None:
    agent = economist(FakeLLM({ANY_STEP: dated}))
    cache = MacroOutlookCache(agent, size=2)
    cache.get(mworld.view(day=THURSDAY), regime=regime(THURSDAY))
    cache.get(mworld.view(day=FRIDAY), regime=regime(FRIDAY))
    cache.get(mworld.view(day=THURSDAY), regime=regime(THURSDAY))  # used again: kept
    cache.get(mworld.view(), regime=regime())
    assert set(cache.days()) == {THURSDAY, AS_OF}
    before = runs(agent)
    cache.get(mworld.view(day=FRIDAY), regime=regime(FRIDAY))  # forgotten: runs again
    assert runs(agent) == before + 1


def test_the_size_comes_from_the_config_and_must_be_positive(mworld: MacroWorld) -> None:
    config = AtlasConfig.model_validate({"agents": {"macro": {"cache_size": 3}}})
    assert MacroOutlookCache(economist(FakeLLM({}), config)).size == 3
    assert MacroOutlookCache(economist(FakeLLM({}))).size == 8
    for bad in (0, -1):
        with pytest.raises(ConfigError, match="size"):
            MacroOutlookCache(economist(FakeLLM({})), size=bad)


def test_a_view_with_another_config_is_refused(mworld: MacroWorld) -> None:
    agent = economist(FakeLLM({STEP: outlook()}))
    cache = MacroOutlookCache(agent)
    cache.get(mworld.view(), regime=regime())
    other = AtlasConfig.model_validate({"agents": {"macro": {"stress_risk_appetite_cap": 0.4}}})
    with pytest.raises(ConfigError, match="another config"):
        cache.get(mworld.view(config=other), regime=regime())
    assert runs(agent) == 1


def test_a_view_of_another_lake_is_refused(mworld: MacroWorld) -> None:
    """Phase 4 checkpoint (finding 3, Codex A9): keyed by the cutoff alone, a view of another
    lake with the same config and cutoff got the first lake's outlook."""
    agent = economist(FakeLLM({ANY_STEP: dated}))
    cache = MacroOutlookCache(agent)
    clean = cache.get(mworld.view(), regime=regime())
    with pytest.raises(
        ConfigError,
        match=re.escape(
            f"the macro outlook of {DAY} was made from another lake than this view's; "
            "invalidate the day first"
        ),
    ):
        cache.get(mworld.view("dirty"), regime=regime())
    assert runs(agent) == 1
    assert cache.get(mworld.view(), regime=regime()) is clean  # its own lake still served
    assert cache.invalidate(AS_OF) is True
    cache.get(mworld.view("dirty"), regime=regime())  # after invalidating: runs on the new lake
    assert runs(agent) == 2


def test_the_cache_passes_the_regime_and_the_memory(mworld: MacroWorld) -> None:
    class Memory:
        def __init__(self) -> None:
            self.asked = 0

        def recall(self, *args: Any, **kwargs: Any) -> list:
            self.asked += 1
            return []

    memory = Memory()
    fake = FakeLLM({STEP: outlook()})
    MacroOutlookCache(economist(fake)).get(mworld.view(), regime=regime(), memory=memory)  # type: ignore[arg-type]
    assert f"[E:{REGIME}]" in user_text(fake.calls[0]) and "stress flag ON" in user_text(
        fake.calls[0]
    )
    assert memory.asked == 1


# --- mutation-testing gaps (part 6) -------------------------------------------------------------


def test_the_stress_messages_say_exactly_what_to_do() -> None:
    needless = stress_problems(outlook(stress_override=override(HY)), False, CAP, ALLOWED)
    assert needless == [
        "stress_override: the regime's stress flag is off today, so no override is needed: "
        "set stress_override to null"
    ]
    unjustified = stress_problems(
        outlook(risk_appetite=0.3, stress_override=override(REGIME, REGIME_GAP)), True, CAP, ALLOWED
    )
    assert len(unjustified) == 1
    assert unjustified[0].startswith(f"stress_override: its evidence_ids ({REGIME}, {REGIME_GAP}) ")
    assert unjustified[0].endswith(
        ": the regime item, a gap: item or a coverage item cannot justify it"
    )


@pytest.mark.parametrize("over", [RISK_SLACK, RISK_SLACK / 2])
def test_a_risk_appetite_within_the_slack_of_the_cap_is_kept(
    mworld: MacroWorld, over: float
) -> None:
    appetite = CAP + over
    assert stress_problems(outlook(risk_appetite=appetite), True, CAP, ALLOWED) == []
    config = AtlasConfig.model_validate({"agents": {"macro": {"low_quality_risk_appetite_cap": 1}}})
    context = AgentContext(mworld.view(config=config), inputs={"regime": regime(stress=True)})
    out = economist(FakeLLM({STEP: outlook(risk_appetite=appetite)}), config).run(context)
    assert out.trace.status == "ok"
    assert out.output.risk_appetite == appetite  # not lowered to the cap


def test_the_regime_messages_and_the_stress_word_in_any_case(mworld: MacroWorld) -> None:
    summary = f"The volatility regime is CRISIS and the trend regime DOWN [E:{REGIME}]."
    assert problems_of(mworld, outlook(regime_summary=summary)) == [
        "regime_summary must say that the regime's stress flag is ON"
    ]
    shouting = outlook(regime_summary=summary.replace("DOWN", "DOWN, STRESS flag on"))
    assert problems_of(mworld, shouting) == []
    agent = economist(FakeLLM({}))
    gap_ctx = ctx(mworld, **{mt.REGIME_ERROR: "too little history"})
    assert (
        f"regime_summary must cite [E:{REGIME_GAP}]: the regime could not be computed today, "
        "so say so (the market is treated as stressed)"
    ) in agent.check_output(gap_ctx, outlook())


def test_the_list_messages_are_comma_separated(mworld: MacroWorld) -> None:
    problems = problems_of(
        mworld,
        outlook(
            asset_views=(view_on("ZZZ"),),
            sector_tilts={"Nowhere": 0.5},
            growth=f"Payrolls rose by 273 thousand [E:{CPI}]. Output fell 4.5 percent.",
        ),
    )
    assert any("is not one of the macro ETFs (SPY, QQQ, IWM, " in p for p in problems)
    assert any(", ".join(sorted(set(SECTORS.values()))[:2]) in p for p in problems)
    assert any(
        p.startswith(
            "every sentence that states a number needs an [E:<id>] tag of its evidence; "
            "these have none: "
        )
        for p in problems
    )


def test_a_given_tool_registry_is_kept() -> None:
    registry = macro_registry()
    assert economist(FakeLLM({}), tool_registry=registry)._registry is registry


def test_a_regime_error_given_in_the_inputs_is_not_computed_again(
    mworld: MacroWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = counting_regime(monkeypatch, regime())
    agent = economist(FakeLLM({}))
    prepared = agent.prepare(ctx(mworld, **{mt.REGIME_ERROR: "too little history"}))
    assert calls == []
    assert prepared.inputs == {mt.REGIME_ERROR: "too little history"}


def test_the_cache_size_edges_and_the_config_message(mworld: MacroWorld) -> None:
    assert MacroOutlookCache(economist(FakeLLM({})), size=1).size == 1
    with pytest.raises(ConfigError, match="positive integer, got True"):
        MacroOutlookCache(economist(FakeLLM({})), size=True)
    cache = MacroOutlookCache(economist(FakeLLM({STEP: outlook()})))
    cache.get(mworld.view(), regime=regime())
    other = AtlasConfig.model_validate({"agents": {"macro": {"stress_risk_appetite_cap": 0.4}}})
    with pytest.raises(
        ConfigError,
        match=re.escape(
            f"the macro outlook of {DAY} was made with another config than this view's; "
            "invalidate the day first"
        ),
    ):
        cache.get(mworld.view(config=other), regime=regime())


def test_a_consumer_of_a_failed_day_sees_where_the_run_failed(mworld: MacroWorld) -> None:
    import traceback

    cache = MacroOutlookCache(economist(FakeLLM({STEP: LLMError("provider down")})))
    for _ in range(2):
        with pytest.raises(LLMError) as excinfo:
            cache.get(mworld.view(), regime=regime())
        frames = traceback.extract_tb(excinfo.value.__traceback__)
        # The run's own frames (down to the fake provider that raised) are kept.
        assert any("/llm/" in f.filename for f in frames), [f.filename for f in frames]


# --- the recorded live run --------------------------------------------------------------------


def test_the_recorded_2020_03_16_run_replays_offline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Brief acceptance, offline: the recorded outlook of the Monday after the Fed's Sunday cut
    to zero replays from the cache with no main lake, no key and no provider call; it validates,
    cites only shown evidence, tags every number, obeys the stress validator and shows low risk
    appetite (pre-registered in plan.md D15 before the recording: `risk_appetite <= 0.3`)."""
    from recorded import recorded_run, replay_config, replay_lake
    from recorded_macro import AS_OF as DAY
    from recorded_macro import FIXTURE, LOW_RISK_APPETITE, recorded_regime

    from atlas.agents.research.checks import uncited_numbers
    from atlas.core.storage import Lake as StoredLake
    from atlas.data.view import DataView
    from atlas.llm import build_gateway
    from atlas.llm.providers.offline import OfflineProvider

    for name in ("DEEPSEEK_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    lake: StoredLake = replay_lake(tmp_path, FIXTURE)
    config = replay_config(lake.root)
    gateway = build_gateway(config, lake=lake)
    assert isinstance(gateway.provider, OfflineProvider)
    agent = MacroEconomist(gateway, config=config, traces=TraceStore())
    view = DataView(lake, DAY, config)
    state = recorded_regime()
    assert state.as_of == DAY and state.stress_flag  # the day is stressed: the validator bites
    out = agent.run(AgentContext(view, inputs={"regime": state}))
    run = recorded_run(FIXTURE)
    expected = MacroOutlook.model_validate_json((FIXTURE / "expected_report.json").read_text())
    outlook = out.output
    assert outlook == expected
    assert agent.prompt_version == run["prompt_version"]
    assert out.trace.llm_calls == out.trace.cache_hits == run["llm_calls"]
    assert [c.name for c in out.trace.tool_calls] == run["tool_calls"]
    assert out.trace.cost_usd == 0.0
    assert out.trace.status == run["status"] == "ok"
    assert out.citations.ok and out.problems == ()
    assert set(out.citations.cited) <= set(out.trace.evidence_ids)
    for name in NARRATIVES:
        assert uncited_numbers(getattr(outlook, name)) == [], name
    assert all(uncited_numbers(risk) == [] for risk in outlook.risks)
    assert outlook.as_of == DAY
    allowed = mt.justifiers(mt.prefetch(view, state))
    cap = config.agents.macro.stress_risk_appetite_cap
    assert stress_problems(outlook, is_stressed(state), cap, allowed) == []
    # the brief's criterion, as pre-registered
    assert outlook.risk_appetite == run["risk_appetite"]
    assert outlook.risk_appetite <= LOW_RISK_APPETITE
