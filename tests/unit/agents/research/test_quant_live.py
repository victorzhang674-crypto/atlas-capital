"""Live run of the quant analyst on DeepSeek's quick tier (Stage 34).

Marked `llm`: deselected by default; needs `DEEPSEEK_API_KEY` and costs 0.1 to 0.3 US cents.
It runs AAPL as of 2024-05-01 on a copy of the recorded fixture's lake slice, with the
fixture's `QuantInputs` and the cache off, so the model really answers. Whatever the model
writes, the report that leaves the agent states only the tools' numbers (the brief's criterion,
enforced in `finalize_with_evidence`): no misstated number in the summary or the risks, and the
deterministic signals. The recording itself is made by the stage's `artifacts/record_quant.py`.
"""

import shutil
from pathlib import Path

import pytest
from recorded_quant import AS_OF, FIXTURE, SYMBOL, recorded_inputs

from atlas.agents.context import AgentContext
from atlas.agents.research import QuantAnalyst
from atlas.agents.research.quant import misstated_numbers
from atlas.agents.tools import quant_tools as qt
from atlas.agents.trace import TraceStore
from atlas.core.config import load_config
from atlas.core.storage import Lake
from atlas.data.view import DataView
from atlas.llm import build_gateway

pytestmark = pytest.mark.llm

REPO_ROOT = Path(__file__).resolve().parents[4]


def test_a_real_model_states_only_the_tools_numbers_for_aapl(tmp_path: Path) -> None:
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
    agent = QuantAnalyst(build_gateway(config, lake=lake), config=config, traces=TraceStore())
    given = recorded_inputs()
    view = DataView(lake, AS_OF, config)
    out = agent.run(AgentContext(view, inputs={"symbol": SYMBOL, "quant": given}))
    trace = out.trace
    evidence = {e.id: e.text for e in out.evidence}
    print(  # shown with -s; recorded in the stage artifacts
        f"\nLIVE quant: status={trace.status} llm_calls={trace.llm_calls} "
        f"tools={[c.name for c in trace.tool_calls]} cited={len(trace.cited_ids)} "
        f"problems={list(out.problems)} tokens={trace.usage.input_tokens}+"
        f"{trace.usage.output_tokens} cost_usd={trace.cost_usd:.6f}"
    )
    assert trace.status in {"ok", "low_quality"}
    assert (out.output.ticker, out.output.as_of) == (SYMBOL, AS_OF)
    assert out.output.signals == qt.quant_summary(view, given, SYMBOL).signals
    assert misstated_numbers(out.output.summary, evidence) == []
    assert all(misstated_numbers(risk, evidence) == [] for risk in out.output.risks)
    assert set(trace.cited_ids) - set(trace.unknown_ids) <= set(trace.evidence_ids)
    assert 0 < trace.cost_usd < 0.05
