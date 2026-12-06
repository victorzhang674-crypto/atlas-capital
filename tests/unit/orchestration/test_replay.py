"""Stage 36 Task 11: the replay package (plan D12): a recorded bundle is found, checked and
replayed offline (no key, no provider, no main lake) into the real research team."""

import dataclasses
import json
import shutil
from datetime import date
from pathlib import Path

import pytest
from replay_world import (
    AS_OF,
    DEBATE,
    NAME,
    SOURCES,
    SYMBOL,
    expected_transcript,
    make_fixtures,
    recorded_reports,
)

from atlas.agents.thesis.registry import ThesisRegistry
from atlas.agents.trace import TraceStore
from atlas.core.errors import CacheMiss
from atlas.core.types import Direction, InvestmentThesis
from atlas.orchestration import build_research_graph, integrity_errors
from atlas.orchestration.replay import (
    BUNDLE_FILE,
    FIXTURES,
    ReplayError,
    load_bundle,
    replay_lexicon,
    replay_team,
)
from atlas.orchestration.team import ANALYST_CLASSES


def test_bundle_names() -> None:
    assert NAME == "stage-36-research-aapl-2024-05-01"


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


def test_a_missing_lexicon_sample_is_refused(tmp_path: Path) -> None:
    fixtures = make_fixtures(tmp_path, cache=False)
    (fixtures / NAME / "llm_cache.jsonl").write_text("", encoding="utf-8")
    path = fixtures / NAME / BUNDLE_FILE
    body = json.loads(path.read_text("utf-8"))
    body["lexicon_sample"] = "../sentiment/absent.csv"
    path.write_text(json.dumps(body), "utf-8")
    with pytest.raises(ReplayError, match="is not a file"):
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


def test_a_bundle_without_a_lexicon_excerpt_has_no_lexicon(fixtures: Path, tmp_path: Path) -> None:
    # Stage 36 Task 14 (coverage): a bundle recorded without a sentiment lexicon excerpt
    # replays without a lexicon; nothing is written.
    bundle = dataclasses.replace(load_bundle(fixtures, SYMBOL, AS_OF), lexicon_sample=None)
    assert replay_lexicon(bundle, tmp_path) is None
    assert list(tmp_path.iterdir()) == []


def test_the_directors_replay_view_reads_sentiment_with_the_bundles_lexicon(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Stage 36 part 7: the Director's metric catalog lists `sentiment_score` when its view can
    # score the stock's news, and a `sentiment_score` kill criterion is evaluated on
    # `replay_view`; scoring always loads a lexicon (stored scores then override it), so the
    # replay must give the Director's views the bundle's excerpt, not the repo-relative
    # dictionary path (absent in CI and in a worktree).
    from atlas.agents.thesis.context import SENTIMENT_METRIC, metric_value
    from atlas.orchestration.replay import replay_view

    fixtures = make_fixtures(tmp_path / "f")
    director_lake = fixtures / NAME / "lake"
    shutil.rmtree(director_lake)
    shutil.copytree(SOURCES["sentiment_analyst"] / "lake", director_lake)
    monkeypatch.chdir(tmp_path)  # no data/reference/lm_lexicon.csv here
    work = tmp_path / "work"
    replay_team(load_bundle(fixtures, SYMBOL, AS_OF), work)
    view = replay_view(work, AS_OF)
    score = metric_value(view, SYMBOL, SENTIMENT_METRIC)
    assert score is not None and -1.0 <= score <= 1.0  # `metric_catalog` lists it then
