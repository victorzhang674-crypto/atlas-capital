"""Stage 36 Task 11: the replay package (plan D12): a recorded bundle is found, checked and
replayed offline (no key, no provider, no main lake) into the real research team."""

import json
import os
import shutil
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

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
from atlas.agents.thesis.registry import ThesisRegistry  # noqa: E402
from atlas.agents.trace import TraceStore  # noqa: E402
from atlas.core.errors import CacheMiss  # noqa: E402
from atlas.core.storage import Lake, get_database  # noqa: E402
from atlas.core.types import Catalyst, Direction, InvestmentThesis, ReturnDistribution  # noqa: E402
from atlas.data.view import DataView  # noqa: E402
from atlas.llm import FakeLLM, LLMCache, LLMGateway, build_gateway  # noqa: E402
from atlas.llm.cache import write_export  # noqa: E402
from atlas.orchestration import build_research_graph, integrity_errors  # noqa: E402
from atlas.orchestration.replay import (  # noqa: E402
    BUNDLE_FILE,
    FIXTURES,
    ReplayError,
    bundle_name,
    load_bundle,
    replay_config,
    replay_team,
)
from atlas.orchestration.team import ANALYST_CLASSES  # noqa: E402

DEBATE = "stage-35-debate-aapl-2024-05-01"
NAME = bundle_name(SYMBOL, AS_OF)


def test_bundle_names() -> None:
    assert NAME == "stage-36-research-aapl-2024-05-01"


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


@pytest.fixture(scope="module")
def fixtures(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return make_fixtures(tmp_path_factory.mktemp("bundle"))


def test_load_bundle(fixtures: Path) -> None:
    bundle = load_bundle(fixtures, SYMBOL, AS_OF)
    assert (bundle.symbol, bundle.as_of) == (SYMBOL, AS_OF)
    assert bundle.directory == fixtures / NAME
    assert tuple(bundle.analysts) == tuple(cls.name for cls in ANALYST_CLASSES)
    assert bundle.debate == fixtures / DEBATE
    assert bundle.lexicon_sample == fixtures / "../sentiment/lm_master_sample.csv"


def test_a_missing_bundle_says_how_to_research_live(fixtures: Path) -> None:
    with pytest.raises(ReplayError, match="no recorded bundle for MSFT on 2024-05-01"):
        load_bundle(fixtures, "MSFT", AS_OF)
    with pytest.raises(ReplayError, match="without --replay"):
        load_bundle(fixtures, SYMBOL, date(2024, 5, 2))


@pytest.mark.parametrize(
    ("manifest", "match"),
    [
        ("not json", "cannot be read"),
        ({"symbol": SYMBOL}, "cannot be read"),
        ({"symbol": "MSFT", "as_of": "2024-05-01", "upstream": {}}, "recorded for MSFT"),
        ({"symbol": SYMBOL, "as_of": "2024-05-02", "upstream": {}}, "recorded for AAPL on"),
        ({"symbol": SYMBOL, "as_of": "2024-05-01", "upstream": {}}, "missing"),
        ({"symbol": SYMBOL, "as_of": "2024-05-01", "upstream": [1]}, "cannot be read"),
    ],
)
def test_a_malformed_bundle_is_refused(tmp_path: Path, manifest: object, match: str) -> None:
    fixtures = make_fixtures(tmp_path, cache=False)
    path = fixtures / NAME / BUNDLE_FILE
    path.write_text(manifest if isinstance(manifest, str) else json.dumps(manifest), "utf-8")
    with pytest.raises(ReplayError, match=match):
        load_bundle(fixtures, SYMBOL, AS_OF)


def test_an_unknown_upstream_key_and_a_missing_cache_are_refused(tmp_path: Path) -> None:
    fixtures = make_fixtures(tmp_path, cache=False)
    path = fixtures / NAME / BUNDLE_FILE
    body = json.loads(path.read_text("utf-8"))
    body["upstream"]["astrologer"] = DEBATE
    path.write_text(json.dumps(body), "utf-8")
    with pytest.raises(ReplayError, match="unknown"):
        load_bundle(fixtures, SYMBOL, AS_OF)
    del body["upstream"]["astrologer"]
    body["upstream"]["news_analyst"] = "nowhere"
    path.write_text(json.dumps(body), "utf-8")
    with pytest.raises(ReplayError, match=r"no llm_cache\.jsonl"):
        load_bundle(fixtures, SYMBOL, AS_OF)
    body["upstream"]["news_analyst"] = SOURCES["news_analyst"].name
    path.write_text(json.dumps(body), "utf-8")
    with pytest.raises(ReplayError, match=r"no llm_cache\.jsonl"):  # the Director's own cache
        load_bundle(fixtures, SYMBOL, AS_OF)


def test_the_team_replays_the_recorded_run_offline(
    fixtures: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("DEEPSEEK_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    traces = TraceStore()
    registry = ThesisRegistry()
    team = replay_team(
        load_bundle(fixtures, SYMBOL, AS_OF), tmp_path / "work", registry=registry, traces=traces
    )

    state = build_research_graph(team, max_concurrency=4).invoke(
        {"as_of": AS_OF, "research_queue": [SYMBOL]}
    )

    assert not state.get("errors")
    assert state["reports"][SYMBOL] == recorded_reports()
    assert state["debates"][SYMBOL] == expected_transcript()
    thesis = state["theses"][SYMBOL]
    assert isinstance(thesis, InvestmentThesis)
    assert (thesis.ticker, thesis.as_of, thesis.direction) == (SYMBOL, AS_OF, Direction.LONG)
    stored = registry.for_day(SYMBOL, AS_OF)
    assert stored is not None
    assert stored.thesis == thesis
    assert stored.note
    runs = traces.traces()
    assert len(runs) == len(ANALYST_CLASSES) + len(state["debates"][SYMBOL].entries) + 1
    assert all(run.cost_usd == 0.0 and run.cache_hits == run.llm_calls for run in runs)


def test_a_bundle_without_the_director_recording_fails_on_a_cache_miss(
    tmp_path: Path,
) -> None:
    fixtures = make_fixtures(tmp_path / "f", cache=False)
    (fixtures / NAME / "llm_cache.jsonl").write_text("", encoding="utf-8")
    team = replay_team(load_bundle(fixtures, SYMBOL, AS_OF), tmp_path / "work")
    state = build_research_graph(team, max_concurrency=4).invoke(
        {"as_of": AS_OF, "research_queue": [SYMBOL]}
    )
    assert SYMBOL not in state.get("theses", {})
    assert any(e.kind == CacheMiss.__name__ for e in integrity_errors(state["errors"]))


def test_the_scratch_folder_must_be_new(fixtures: Path, tmp_path: Path) -> None:
    with pytest.raises(ReplayError, match="already exists"):
        replay_team(load_bundle(fixtures, SYMBOL, AS_OF), tmp_path)


def test_the_default_fixtures_folder_is_the_repositorys() -> None:
    assert (FIXTURES / DEBATE).is_dir()
