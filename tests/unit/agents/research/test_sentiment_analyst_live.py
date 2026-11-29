"""Live run of the sentiment analyst on DeepSeek's quick tier (Stage 32).

Marked `llm`: deselected by default; needs `DEEPSEEK_API_KEY` and costs about 0.3 US cents.
It runs AAPL as of 2024-05-01 on a copy of the recorded fixture's lake slice with the cache
off, so the model really answers: the report must validate, cite only shown evidence, tag every
number (when `ok`) and leave the agent anchored on the exact baseline. The recording itself is
made by the stage's `artifacts/record_fixture.py`.
"""

import shutil
from pathlib import Path

import pytest
from recorded_sentiment import AS_OF, FIXTURE, SYMBOL, replay_lexicon

from atlas.agents.context import AgentContext
from atlas.agents.research import SentimentAnalyst
from atlas.agents.research.checks import uncited_numbers
from atlas.agents.research.sentiment import SCORE_SLACK, SIGNALS
from atlas.agents.tools import sentiment_tools as st
from atlas.agents.trace import TraceStore
from atlas.core.config import load_config
from atlas.core.storage import Lake
from atlas.data.view import DataView
from atlas.llm import build_gateway

pytestmark = pytest.mark.llm

REPO_ROOT = Path(__file__).resolve().parents[4]


def test_a_real_model_writes_an_anchored_aapl_sentiment_report(tmp_path: Path) -> None:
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
    agent = SentimentAnalyst(build_gateway(config, lake=lake), config=config, traces=TraceStore())
    view = DataView(lake, AS_OF, config, lexicon=replay_lexicon(tmp_path))
    out = agent.run(AgentContext(view, inputs={"symbol": SYMBOL}))
    trace = out.trace
    report = out.output
    print(  # shown with -s; recorded in the stage artifacts
        f"\nLIVE sentiment: status={trace.status} llm_calls={trace.llm_calls} "
        f"tools={[c.name for c in trace.tool_calls]} cited={len(trace.cited_ids)} "
        f"problems={list(out.problems)} tokens={trace.usage.input_tokens}+"
        f"{trace.usage.output_tokens} cost_usd={trace.cost_usd:.6f} "
        f"score={report.sentiment_score} baseline={report.baseline_score} "
        f"divergence={report.divergence} "
        f"signals={[(s.name, s.direction.value) for s in report.signals]}"
    )
    assert trace.status in {"ok", "low_quality"}
    assert (report.ticker, report.as_of) == (SYMBOL, AS_OF)
    assert sorted(s.name for s in report.signals) == sorted(SIGNALS)
    assert set(trace.cited_ids) - set(trace.unknown_ids) <= set(trace.evidence_ids)
    baseline = view.sentiment(SYMBOL).score
    assert report.baseline_score == baseline and report.sentiment_score is not None
    allowed = st.justifiers(st.prefetch(view, SYMBOL))
    justified = report.divergence is not None and bool(
        set(report.divergence.evidence_ids) & allowed
    )
    band = config.agents.sentiment.anchor_band
    assert justified or abs(report.sentiment_score - baseline) <= band + SCORE_SLACK
    if trace.status == "ok":
        assert uncited_numbers(report.summary) == []
    assert 0 < trace.cost_usd < 0.05
