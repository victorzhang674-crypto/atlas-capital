"""Stage 36 Task 12 (brief acceptance on a real answer): the recorded live Director run on AAPL as
of 2024-05-01 (DeepSeek deep tier, the six recorded upstream fixtures) replays offline, in the
research graph and through `atlas research AAPL --date 2024-05-01 --replay`: no main lake, no
key, no provider call. The criterion pre-registered in the stage worklog is checked on the
recording (a: validated in one call, no low quality; b: kill criteria known on the decision day
and the next 20 sessions on the main lake; c: D5.3 against the debate; d: cost)."""

import json
from datetime import date
from pathlib import Path

import pytest
from recorded_debate import expected_transcript, recorded_reports
from typer.testing import CliRunner

from atlas.agents.thesis.kill_criteria import parse_criterion
from atlas.agents.thesis.registry import ThesisRegistry
from atlas.agents.trace import TraceStore
from atlas.cli.app import app
from atlas.core.config import AtlasConfig
from atlas.core.storage import db as db_module
from atlas.core.types import Direction, InvestmentThesis
from atlas.orchestration import build_research_graph
from atlas.orchestration.replay import FIXTURES, bundle_name, load_bundle, replay_team

DAY = date(2024, 5, 1)
SYMBOL = "AAPL"
BUNDLE = FIXTURES / bundle_name(SYMBOL, DAY)


def recorded_thesis() -> InvestmentThesis:
    return InvestmentThesis.model_validate_json(
        (BUNDLE / "expected_thesis.json").read_text(encoding="utf-8")
    )


def recorded_run() -> dict:  # type: ignore[type-arg]
    return json.loads((BUNDLE / "run.json").read_text(encoding="utf-8"))


def test_the_recorded_run_meets_the_pre_registered_criterion() -> None:
    run = recorded_run()
    crit = run["criteria"]
    assert crit["a_ok"] and crit["a_llm_calls"] <= 2 and crit["a_status"] == "ok"
    assert crit["c_ok"] and crit["c_problems"] == []
    assert crit["b_ok"] and crit["b_unknown"] == 0 and crit["b_days"] == 21
    assert 0 < crit["cost_usd"] < AtlasConfig().llm.budgets.daily_usd
    assert run["provider"] == "openai_compatible" and run["model"]


def test_the_recorded_thesis_obeys_the_brief() -> None:
    thesis = recorded_thesis()
    assert (thesis.ticker, thesis.as_of) == (SYMBOL, DAY)
    assert thesis.direction is Direction.LONG  # the debate balance is +0.78
    assert thesis.exp_return.p10 < thesis.exp_return.p50 < thesis.exp_return.p90
    assert 0.0 <= thesis.conviction <= 1.0
    assert thesis.kill_criteria and all(parse_criterion(c) for c in thesis.kill_criteria)
    assert len(thesis.evidence) >= AtlasConfig().agents.director.min_evidence


def test_the_graph_replays_the_recorded_run_offline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("DEEPSEEK_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    traces, registry = TraceStore(), ThesisRegistry()
    team = replay_team(
        load_bundle(FIXTURES, SYMBOL, DAY), tmp_path / "work", registry=registry, traces=traces
    )
    state = build_research_graph(team, max_concurrency=4).invoke(
        {"as_of": DAY, "research_queue": [SYMBOL]}
    )
    assert not state.get("errors")
    assert state["reports"][SYMBOL] == recorded_reports()
    assert state["debates"][SYMBOL] == expected_transcript()
    assert state["theses"][SYMBOL] == recorded_thesis()
    director = next(t for t in traces.traces() if t.agent == "research_director")
    assert director.llm_calls == director.cache_hits == recorded_run()["criteria"]["a_llm_calls"]
    assert director.cost_usd == 0.0
    assert all(t.cost_usd == 0.0 and t.cache_hits == t.llm_calls for t in traces.traces())


def test_the_brief_command_replays_the_recorded_thesis(tmp_path: Path) -> None:
    out = tmp_path / "out"
    env = {
        "ATLAS__DATA__LAKE_PATH": str(tmp_path / "no-lake"),
        "DEEPSEEK_API_KEY": "",
        "COLUMNS": "200",
    }
    result = CliRunner().invoke(
        app, ["research", SYMBOL, "--date", DAY.isoformat(), "--replay", "--out", str(out)], env=env
    )
    assert result.exit_code == 0, result.output
    body = json.loads((out / "thesis.json").read_text(encoding="utf-8"))
    assert InvestmentThesis.model_validate(body["thesis"]) == recorded_thesis()
    assert body["rationale"] and body["review"]["action"] == "none"
    assert {c["status"] for c in body["review"]["criteria"]} == {"clear"}
    assert (out / "thesis.html").read_text(encoding="utf-8").startswith("<!DOCTYPE html>")
    assert not (tmp_path / "no-lake").exists()
    # the replay's lakes lived in a scratch folder the command removed: their process-wide
    # databases (about 50 native threads each) were closed first, none is left open
    assert all(key.exists() for key in db_module._OPEN)
