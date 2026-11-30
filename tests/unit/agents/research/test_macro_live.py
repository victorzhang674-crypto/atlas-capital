"""Live run of the macro economist on DeepSeek's deep tier (Stage 33).

Marked `llm`: deselected by default; needs `DEEPSEEK_API_KEY` and costs a few US cents (a
reasoning model: tens of thousands of output tokens at worst). It runs 2020-03-16 (the Monday
after the Fed's Sunday cut to zero) on a copy of the recorded fixture's lake slice, with the
day's recorded regime and the cache off, so the model really answers: the outlook must
validate, cite only shown evidence, tag every number (when `ok`) and obey the stress
validator. The recording itself is made by the stage's `artifacts/record_fixture.py`.
"""

import shutil
from pathlib import Path

import pytest
from recorded_macro import AS_OF, FIXTURE, LOW_RISK_APPETITE, recorded_regime

from atlas.agents.context import AgentContext
from atlas.agents.research import MacroEconomist
from atlas.agents.research.checks import uncited_numbers
from atlas.agents.research.macro import NARRATIVES, is_stressed, stress_problems
from atlas.agents.tools import macro_tools as mt
from atlas.agents.trace import TraceStore
from atlas.core.config import load_config
from atlas.core.storage import Lake
from atlas.data.view import DataView
from atlas.llm import build_gateway

pytestmark = pytest.mark.llm

REPO_ROOT = Path(__file__).resolve().parents[4]


def test_a_real_model_writes_a_consistent_outlook_for_2020_03_16(tmp_path: Path) -> None:
    shutil.copytree(FIXTURE / "lake", tmp_path / "lake")
    config = load_config(
        "dev",
        overrides={
            "data": {"lake_path": str(tmp_path / "lake")},
            "llm": {"cache": {"mode": "off"}},
        },
        config_dir=REPO_ROOT / "config",
    )
    if config.secrets.deepseek_api_key is None:
        pytest.skip("DEEPSEEK_API_KEY is not set")
    lake = Lake(tmp_path / "lake")
    agent = MacroEconomist(build_gateway(config, lake=lake), config=config, traces=TraceStore())
    view = DataView(lake, AS_OF, config)
    state = recorded_regime()
    out = agent.run(AgentContext(view, inputs={"regime": state}))
    trace = out.trace
    outlook = out.output
    print(  # shown with -s; recorded in the stage artifacts
        f"\nLIVE macro: status={trace.status} llm_calls={trace.llm_calls} "
        f"tools={[c.name for c in trace.tool_calls]} cited={len(trace.cited_ids)} "
        f"problems={list(out.problems)} tokens={trace.usage.input_tokens}+"
        f"{trace.usage.output_tokens} (reasoning {trace.usage.reasoning_tokens}) "
        f"cost_usd={trace.cost_usd:.6f} risk_appetite={outlook.risk_appetite} "
        f"override={outlook.stress_override is not None} "
        f"views={[(v.etf, v.direction.value, v.conviction) for v in outlook.asset_views]} "
        f"tilts={dict(outlook.sector_tilts)}"
    )
    for name in NARRATIVES:  # the full texts, so a flagged sentence can be classified
        print(f"{name}: {getattr(outlook, name)}")
    for risk in outlook.risks:
        print(f"risk: {risk}")
    assert trace.status in {"ok", "low_quality"}
    assert outlook.as_of == AS_OF
    assert set(trace.cited_ids) - set(trace.unknown_ids) <= set(trace.evidence_ids)
    allowed = mt.justifiers(mt.prefetch(view, state))
    cap = config.agents.macro.stress_risk_appetite_cap
    # enforced by `finalize`, whatever the model wrote
    assert stress_problems(outlook, is_stressed(state), cap, allowed) == []
    if trace.status == "ok":
        for name in NARRATIVES:
            assert uncited_numbers(getattr(outlook, name)) == [], name
    print(
        f"low risk appetite (<= {LOW_RISK_APPETITE}): {outlook.risk_appetite <= LOW_RISK_APPETITE}"
    )
    assert 0 < trace.cost_usd < 0.5
