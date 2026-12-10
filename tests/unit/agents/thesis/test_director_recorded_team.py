"""Stage 36 Task 5 (brief: "Live recorded run for 3 tickers (fixtures)"): the whole-team live
recordings of JPM (financials) and XOM (energy) as of 2024-05-01 replay offline, in the research
graph and through `atlas research <T> --date 2024-05-01 --replay`: no main lake, no key, no
provider call. AAPL's bundle is tested in `test_director_recorded.py`.

Each bundle is self-contained: `bundle.json` names an analyst folder per analyst and a debate
folder inside the bundle (lake slice by the recipe of that analyst's Stage 29-34 recorder, the
regime and `QuantInputs` the team computed, and that agent's share of the team's cache, entries
copied unchanged) next to the Director's own lake and cache. Both were recorded live in part 7
on the main lake with the sentiment lexicon (part 3's runs lacked it), as pre-registered in the
stage worklog; each analyst's first request on the bundle equals the one on the main lake
(`record_bundles.py compare`). The criterion pre-registered in the worklog (D13 (a)-(d)) is
checked on each recording."""

import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from typer.testing import CliRunner

from atlas.agents.thesis.kill_criteria import parse_criterion
from atlas.agents.thesis.registry import ThesisRegistry
from atlas.agents.trace import TraceStore
from atlas.cli.app import app
from atlas.core.config import AtlasConfig
from atlas.core.types import DebateTranscript, Direction, InvestmentThesis
from atlas.llm.cache import read_export
from atlas.orchestration import build_research_graph
from atlas.orchestration.replay import FIXTURES, bundle_name, load_bundle, replay_team
from atlas.orchestration.team import ANALYST_CLASSES

DAY = date(2024, 5, 1)
TICKERS = ("JPM", "XOM")


def bundle_dir(symbol: str) -> Path:
    return FIXTURES / bundle_name(symbol, DAY)


def recorded_thesis(symbol: str) -> InvestmentThesis:
    return InvestmentThesis.model_validate_json(
        (bundle_dir(symbol) / "expected_thesis.json").read_text(encoding="utf-8")
    )


def recorded_run(symbol: str) -> dict[str, Any]:
    return dict(json.loads((bundle_dir(symbol) / "run.json").read_text(encoding="utf-8")))


def no_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("DEEPSEEK_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(name, raising=False)


@pytest.mark.parametrize("symbol", TICKERS)
def test_the_bundle_is_self_contained(symbol: str) -> None:
    bundle = load_bundle(FIXTURES, symbol, DAY)
    folders = [*bundle.analysts.values(), bundle.debate]
    assert all(folder.parent == bundle.directory for folder in folders)
    assert (bundle.analysts["technical_analyst"] / "regime.json").is_file()
    assert (bundle.analysts["quant_analyst"] / "quant" / "meta.json").is_file()
    assert bundle.lexicon_sample is not None and bundle.lexicon_sample.is_file()
    for folder in bundle.analysts.values():
        assert (folder / "lake" / "slice.json").is_file()
        assert (folder / "expected_report.json").is_file()
    assert (bundle.debate / "expected_transcript.json").is_file()


@pytest.mark.parametrize("symbol", TICKERS)
def test_the_recorded_run_meets_the_pre_registered_criterion(symbol: str) -> None:
    run = recorded_run(symbol)
    crit = run["criteria"]
    assert crit["a_ok"] and crit["a_llm_calls"] <= 2 and crit["a_status"] == "ok"
    assert crit["c_ok"] and crit["c_problems"] == []
    assert crit["b_ok"] and crit["b_unknown"] == 0 and crit["b_days"] == 21
    budget = AtlasConfig().llm.budgets.daily_usd
    assert 0 < crit["cost_usd"] <= run["team"]["cost_usd"] < budget
    assert run["team"]["integrity_errors"] == 0
    assert run["provider"] == "openai_compatible" and run["model"]
    assert (run["symbol"], run["as_of"]) == (symbol, DAY.isoformat())


@pytest.mark.parametrize(("symbol", "failed"), [("JPM", ()), ("XOM", ())])
def test_the_recorded_debate_names_the_inputs_that_failed_their_checks(
    symbol: str, failed: tuple[str, ...]
) -> None:
    """Phase 4 checkpoint (Codex audit A8): the debate was told which reports ended
    `low_quality` in the recorded run. Since the Tier 3 re-recording (2026-12-10, Codex A4/A5)
    no recorded analyst ends `low_quality` (XOM's fundamental analyst did before), so both
    debates discount nothing; the flagged path is covered by the debate's own unit tests."""
    analysts = {cls.name for cls in ANALYST_CLASSES}
    statuses = {a["agent"]: a["status"] for a in recorded_run(symbol)["team"]["agents"]}
    assert {a for a in analysts if statuses[a] == "low_quality"} == set(failed)
    transcript = DebateTranscript.model_validate_json(
        (load_bundle(FIXTURES, symbol, DAY).debate / "expected_transcript.json").read_text(
            encoding="utf-8"
        )
    )
    assert transcript.discounted_inputs == failed


@pytest.mark.parametrize("symbol", TICKERS)
def test_the_recorded_thesis_obeys_the_brief(symbol: str) -> None:
    thesis = recorded_thesis(symbol)
    settings = AtlasConfig().agents.director
    assert (thesis.ticker, thesis.as_of) == (symbol, DAY)
    assert thesis.exp_return.p10 < thesis.exp_return.p50 < thesis.exp_return.p90
    p50, edge = thesis.exp_return.p50, settings.edge_band
    if thesis.direction is Direction.LONG:
        assert p50 >= edge
    elif thesis.direction is Direction.SHORT:
        assert p50 <= -edge
    else:
        assert abs(p50) <= edge
    assert 0.0 <= thesis.conviction <= 1.0
    assert thesis.kill_criteria and all(parse_criterion(c) for c in thesis.kill_criteria)
    assert len(thesis.evidence) >= settings.min_evidence


@pytest.mark.parametrize("symbol", TICKERS)
def test_the_graph_replays_the_recorded_team_offline(
    symbol: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    no_keys(monkeypatch)
    bundle = load_bundle(FIXTURES, symbol, DAY)
    traces, registry = TraceStore(), ThesisRegistry()
    team = replay_team(bundle, tmp_path / "work", registry=registry, traces=traces)
    state = build_research_graph(team, max_concurrency=4).invoke(
        {"as_of": DAY, "research_queue": [symbol]}
    )
    assert not state.get("errors")
    for cls in ANALYST_CLASSES:
        expected = cls.output_schema.model_validate_json(
            (bundle.analysts[cls.name] / "expected_report.json").read_text(encoding="utf-8")
        )
        assert state["reports"][symbol][cls.name] == expected
    assert state["debates"][symbol] == DebateTranscript.model_validate_json(
        (bundle.debate / "expected_transcript.json").read_text(encoding="utf-8")
    )
    assert state["theses"][symbol] == recorded_thesis(symbol)
    record = registry.for_day(symbol, DAY)
    assert record is not None and record.entry_price == recorded_run(symbol)["entry_price"]
    assert all(t.cost_usd == 0.0 and t.cache_hits == t.llm_calls for t in traces.traces())
    # every recorded entry is used: the split cache holds exactly the team's calls
    folders = [*bundle.analysts.values(), bundle.debate, bundle.directory]
    entries = sum(len(read_export(folder / "llm_cache.jsonl")) for folder in folders)
    assert entries == sum(t.llm_calls for t in traces.traces())


@pytest.mark.parametrize("symbol", TICKERS)
def test_the_brief_command_replays_the_recorded_thesis(symbol: str, tmp_path: Path) -> None:
    out = tmp_path / "out"
    env = {
        "ATLAS__DATA__LAKE_PATH": str(tmp_path / "no-lake"),
        "DEEPSEEK_API_KEY": "",
        "COLUMNS": "200",
    }
    result = CliRunner().invoke(
        app, ["research", symbol, "--date", DAY.isoformat(), "--replay", "--out", str(out)], env=env
    )
    assert result.exit_code == 0, result.output
    body = json.loads((out / "thesis.json").read_text(encoding="utf-8"))
    assert InvestmentThesis.model_validate(body["thesis"]) == recorded_thesis(symbol)
    assert body["rationale"] and body["review"]["action"] == "none"
    statuses = [c["status"] for c in body["review"]["criteria"]]
    assert len(statuses) == len(recorded_thesis(symbol).kill_criteria)
    assert set(statuses) <= {"clear", "hit"} and "hit" not in statuses
    assert (out / "thesis.html").read_text(encoding="utf-8").startswith("<!DOCTYPE html>")
    assert not (tmp_path / "no-lake").exists()
