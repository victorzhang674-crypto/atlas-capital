"""Builders for the replay and CLI tests (Stage 36): a fixtures folder linking the real upstream
fixtures of AAPL 2024-05-01 with a Stage 36 bundle whose Director cache was recorded from a
scripted FakeLLM on the recorded reports and debate (the offline twin of the live recording)."""

import json
import os
import shutil
import sys
from datetime import timedelta
from pathlib import Path

_UNIT = Path(__file__).resolve().parents[1]
for _path in (_UNIT / "agents" / "research", _UNIT / "agents" / "debate"):
    if str(_path) not in sys.path:
        sys.path.append(str(_path))

from recorded_debate import (  # noqa: E402
    AS_OF,
    SOURCES,
    SYMBOL,
    expected_transcript,
    recorded_reports,
)

from atlas.agents.context import AgentContext  # noqa: E402
from atlas.agents.director import ResearchDirector  # noqa: E402
from atlas.agents.thesis.draft import DirectorDraft  # noqa: E402
from atlas.agents.trace import TraceStore  # noqa: E402
from atlas.core.storage import Lake, get_database  # noqa: E402
from atlas.core.types import Catalyst, Direction, ReturnDistribution  # noqa: E402
from atlas.data.view import DataView  # noqa: E402
from atlas.llm import FakeLLM, LLMCache, LLMGateway, build_gateway  # noqa: E402
from atlas.llm.cache import write_export  # noqa: E402
from atlas.orchestration.replay import BUNDLE_FILE, FIXTURES, bundle_name, replay_config  # noqa: E402

DEBATE = "stage-35-debate-aapl-2024-05-01"
NAME = bundle_name(SYMBOL, AS_OF)


def upstream() -> dict[str, str]:
    out = {name: folder.name for name, folder in SOURCES.items()}
    out["debate"] = DEBATE
    return out


def make_fixtures(root: Path, *, manifest: object | None = None, cache: bool = True) -> Path:
    """A fixtures folder of `root` linking the real upstream fixtures, with a stage 36 bundle
    for AAPL whose Director cache was recorded from a scripted FakeLLM on the recorded
    reports and transcript (the offline twin of the live recording)."""
    fixtures = root / "recorded"
    fixtures.mkdir(parents=True)
    for folder in [*SOURCES.values(), FIXTURES / DEBATE]:
        os.symlink(folder, fixtures / folder.name)
    os.symlink(FIXTURES.parent / "sentiment", root / "sentiment")
    bundle = fixtures / NAME
    technical = SOURCES["fundamental_analyst"]
    shutil.copytree(technical / "lake", bundle / "lake")
    if cache:
        record_director(root / "record", technical / "lake", bundle / "llm_cache.jsonl")
    body = manifest or {
        "symbol": SYMBOL,
        "as_of": AS_OF.isoformat(),
        "upstream": upstream(),
        "lexicon_sample": "../sentiment/lm_master_sample.csv",
    }
    (bundle / BUNDLE_FILE).write_text(json.dumps(body), encoding="utf-8")
    return fixtures


def record_director(work: Path, source_lake: Path, out: Path) -> None:
    lake_dir = work / "lake"
    shutil.copytree(source_lake, lake_dir)
    lake = Lake(lake_dir)
    config = replay_config(lake_dir, "record")
    draft = DirectorDraft(
        direction=Direction.LONG,
        exp_return=ReturnDistribution(p10=-0.05, p50=0.04, p90=0.12),
        horizon_days=40,
        conviction=0.5,
        catalysts=(Catalyst(description="Q3 results", expected_date=AS_OF + timedelta(days=90)),),
        kill_criteria=("drawdown_from_entry(0.12)",),
        evidence=tuple(
            f"rpt:{name}:summary"
            for name in ("fundamental_analyst", "technical_analyst", "news_analyst")
        ),
        rationale="Services growth supports the long [E:rpt:fundamental_analyst:summary].",
    )
    cache = LLMCache(get_database(lake))
    fake = FakeLLM({"research_director": draft})
    # the cache key names the provider and its endpoint: record under the replay's own
    stand_in = build_gateway(replay_config(lake_dir)).provider
    fake.name, fake.endpoint = stand_in.name, stand_in.endpoint  # type: ignore[misc, attr-defined]
    gateway = LLMGateway(fake, config, cache=cache)
    ResearchDirector(gateway, config=config, traces=TraceStore()).run(
        AgentContext(
            DataView(lake, AS_OF, config),
            inputs={
                "symbol": SYMBOL,
                "reports": recorded_reports(),
                "debate": expected_transcript(),
            },
        )
    )
    write_export(cache.entries(), out)
