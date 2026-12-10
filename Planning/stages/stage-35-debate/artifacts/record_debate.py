"""Build the Stage 35 recorded fixture: the debate on AAPL as of 2024-05-01.

Run from the worktree root with the worktree's venv, one step at a time:

    uv run python Planning/stages/stage-35-debate/artifacts/record_debate.py STEP

The debate's evidence is the five recorded analyst reports of Stages 29, 30, 31, 32 and 34
(`expected_report.json`, parsed with each analyst's output class, in the research graph's
roster order), so the run reads no market data: its lake is an empty scratch lake that holds
only the LLM cache (no macro outlook, so `view.instrument` is never read; no memory).

Steps (each prints what it did):

- `live`    the live debate (DeepSeek, quick tier, default `agents.debate`) with the cache in
            `read_write`; writes `run.json`, `expected_transcript.json` and `transcript.md`
            (`render_transcript`) into the fixture and prints the pre-registered criterion
            (worklog, Task 11) part by part. Needs `DEEPSEEK_API_KEY`.
- `export`  `atlas llm cache export` of the run lake's cache into the fixture (a separate
            process: the live run holds the lake's DuckDB lock until it exits).
"""

import json
import os
import shutil
import subprocess
import sys
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
WORK = Path(os.environ["TMPDIR"]) / "s35"
RUN_LAKE = WORK / "run-lake"
RECORDED = ROOT / "tests" / "fixtures" / "recorded"
FIXTURE = RECORDED / "stage-35-debate-aapl-2024-05-01"
SYMBOL, DAY = "AAPL", date(2024, 5, 1)
SOURCES = {
    "fundamental_analyst": "stage-29-fundamental-aapl-2024-05-01",
    "technical_analyst": "stage-30-technical-aapl-2024-05-01",
    "news_analyst": "stage-31-news-aapl-2024-05-01",
    "sentiment_analyst": "stage-32-sentiment-aapl-2024-05-01",
    "quant_analyst": "stage-34-quant-aapl-2024-05-01",
}


def _config(lake: Path, **llm: object):  # noqa: ANN202
    from atlas.core.config import load_config

    overrides: dict[str, object] = {"data": {"lake_path": str(lake)}}
    if llm:
        overrides["llm"] = llm
    return load_config("dev", overrides=overrides, config_dir=ROOT / "config")


def _cli(*args: str, lake: Path) -> None:
    env = dict(os.environ, ATLAS__DATA__LAKE_PATH=str(lake), COLUMNS="160", NO_COLOR="1")
    out = subprocess.run(["atlas", *args], env=env, cwd=ROOT, capture_output=True, text=True)
    print(out.stdout + out.stderr)
    if out.returncode != 0:
        sys.exit(out.returncode)


def reports():  # noqa: ANN202
    """The five recorded reports, roster order, each parsed with its analyst's class."""
    from atlas.orchestration.team import ANALYST_CLASSES

    out = {}
    for cls in ANALYST_CLASSES:
        path = RECORDED / SOURCES[cls.name] / "expected_report.json"
        out[cls.name] = cls.output_schema.model_validate_json(path.read_text(encoding="utf-8"))
    return out


def criterion(transcript) -> dict[str, object]:  # noqa: ANN001
    """The pre-registered criterion (worklog, Task 11), part by part."""
    from atlas.agents.debate.scoring import entry_labels, references, score_entries
    from atlas.core.config import DebateConfig
    from atlas.core.types import DebatePhase, DebateRole

    entries = transcript.entries
    shape = [(e.round, e.phase.value, e.turn.speaker.value) for e in entries]
    expected = [
        (1, "OPENING", "BULL"), (1, "OPENING", "BEAR"), (2, "REBUTTAL", "BULL"),
        (2, "REBUTTAL", "BEAR"), (3, "CRITIQUE", "RED_TEAM"), (3, "FINAL", "BULL"),
        (3, "FINAL", "BEAR"),
    ]  # fmt: skip
    score = score_entries(
        entries, DebateConfig().uncited_weight, red_team_target=transcript.red_team_target
    )
    complete = (
        shape == expected
        and (score.bull_points, score.bear_points, score.balance)
        == (transcript.bull_points, transcript.bear_points, transcript.balance)
    )
    bound = all(not e.low_quality and not e.dropped_ids for e in entries)

    def cited_refs(entry) -> set[str]:  # noqa: ANN001
        return {
            ref for c in entry.turn.claims if c.evidence_ids for ref in references(c.text)
        }

    opening = {e.turn.speaker: set(entry_labels(e)) for e in entries if e.round == 1}
    rebuttal = {e.turn.speaker: e for e in entries if e.phase is DebatePhase.REBUTTAL}
    bull_contests = bool(cited_refs(rebuttal[DebateRole.BULL]) & opening[DebateRole.BEAR])
    bear_contests = bool(cited_refs(rebuttal[DebateRole.BEAR]) & opening[DebateRole.BULL])
    critique = next(e for e in entries if e.phase is DebatePhase.CRITIQUE)
    targets = (
        (DebateRole.BULL, DebateRole.BEAR)
        if transcript.red_team_target is None
        else (transcript.red_team_target,)
    )
    target_labels = {
        label
        for e in entries
        if e.phase is not DebatePhase.FINAL and e.turn.speaker in targets
        for label in entry_labels(e)
    }
    red_contests = bool(cited_refs(critique) & target_labels)
    return {
        "a_complete": complete,
        "b_evidence_bound": bound,
        "c_bull_contests_bear_opening": bull_contests,
        "c_bear_contests_bull_opening": bear_contests,
        "c_red_team_contests_its_target": red_contests,
        "met": complete and bound and bull_contests and bear_contests and red_contests,
    }


def live() -> None:
    from atlas.agents.debate import DebateProtocol
    from atlas.agents.debate.render import render_transcript
    from atlas.agents.trace import TraceStore
    from atlas.core.storage import Lake
    from atlas.data.view import DataView
    from atlas.llm import build_gateway

    if RUN_LAKE.exists():
        shutil.rmtree(RUN_LAKE)
    RUN_LAKE.mkdir(parents=True)
    FIXTURE.mkdir(parents=True, exist_ok=True)
    config = _config(RUN_LAKE, cache={"mode": "read_write"})
    lake = Lake(RUN_LAKE)
    traces = TraceStore()
    protocol = DebateProtocol(build_gateway(config, lake=lake), config=config, traces=traces)
    given = reports()
    started = time.monotonic()
    result = protocol.run(DataView(lake, DAY, config), SYMBOL, given)
    t = result.transcript
    turns = [
        {
            "round": e.round,
            "phase": e.phase.value,
            "speaker": e.turn.speaker.value,
            "status": out.trace.status,
            "llm_calls": out.trace.llm_calls,
            "claims": len(e.turn.claims),
            "concessions": len(e.turn.concessions),
            "low_quality": e.low_quality,
            "dropped_ids": list(e.dropped_ids),
            "problems": list(out.problems),
        }
        for e, out in zip(t.entries, result.outputs, strict=True)
    ]
    usage: dict[str, int] = {}
    for out in result.outputs:
        for key, value in out.usage.model_dump(mode="json").items():
            usage[key] = usage.get(key, 0) + int(value)
    run = {
        "symbol": SYMBOL,
        "as_of": DAY.isoformat(),
        "recorded_on": date.today().isoformat(),
        "provider": config.llm.provider,
        "model": config.llm.tiers.quick,
        "settings": config.agents.debate.model_dump(mode="json"),
        "reports": {name: f"{SOURCES[name]}/expected_report.json" for name in given},
        "prompt_versions": {
            d.name: d.prompt_version for d in (protocol.bull, protocol.bear, protocol.red_team)
        },
        "turns": turns,
        "llm_calls": sum(out.trace.llm_calls for out in result.outputs),
        "evidence_items": len(t.evidence),
        "red_team_target": None if t.red_team_target is None else t.red_team_target.value,
        "early_stop_round": t.early_stop_round,
        "bull_points": t.bull_points,
        "bear_points": t.bear_points,
        "balance": t.balance,
        "usage": usage,
        "cost_usd": result.cost_usd,
        "seconds": round(time.monotonic() - started, 1),
    }
    run["criterion"] = criterion(t)
    (FIXTURE / "run.json").write_text(json.dumps(run, indent=2) + "\n")
    (FIXTURE / "expected_transcript.json").write_text(t.model_dump_json(indent=2) + "\n")
    (FIXTURE / "transcript.md").write_text(render_transcript(t) + "\n")
    print(json.dumps(run, indent=2))
    print(render_transcript(t))


def export() -> None:
    """A separate process: the live run's process holds the run lake's DuckDB lock."""
    _cli("llm", "cache", "export", str(FIXTURE / "llm_cache.jsonl"), "--force", lake=RUN_LAKE)


def rebuild() -> None:
    """(Phase 4 checkpoint 2026-12-10, Tier 3) The fixture's debate was recorded again live inside
    the AAPL team run (`record_bundles.py rerecord AAPL p4-a4a5`, Stage 36 worklog) and its cache
    and `expected_transcript.json` written by that tool's `caches` / `replay` steps. This step
    replays it offline from the fixture's cache (`replay_only`, no key) on the five reports and
    rewrites `run.json` and `transcript.md` as `live` writes them; tokens and cost are the
    recorded entries' own (a replay costs nothing)."""
    from atlas.agents.debate import DebateProtocol
    from atlas.agents.debate.render import render_transcript
    from atlas.agents.trace import TraceStore
    from atlas.data.view import DataView
    from atlas.llm import build_gateway
    from atlas.llm.cache import read_export
    from atlas.orchestration.replay import cache_only_lake

    if RUN_LAKE.exists():
        shutil.rmtree(RUN_LAKE)
    lake = cache_only_lake(RUN_LAKE, FIXTURE / "llm_cache.jsonl")
    config = _config(lake.root, cache={"mode": "replay_only"})
    protocol = DebateProtocol(build_gateway(config, lake=lake), config=config, traces=TraceStore())
    given = reports()
    result = protocol.run(DataView(lake, DAY, config), SYMBOL, given)
    t = result.transcript
    expected = (FIXTURE / "expected_transcript.json").read_text(encoding="utf-8")
    if t.model_dump_json(indent=2) + "\n" != expected:
        raise SystemExit("the replayed transcript differs from expected_transcript.json")
    entries = read_export(FIXTURE / "llm_cache.jsonl")
    usage: dict[str, int] = {}
    for entry in entries:
        for key, value in json.loads(entry.usage_json)["usage"].items():
            usage[key] = usage.get(key, 0) + int(value)
    turns = [
        {
            "round": e.round,
            "phase": e.phase.value,
            "speaker": e.turn.speaker.value,
            "status": out.trace.status,
            "llm_calls": out.trace.llm_calls,
            "claims": len(e.turn.claims),
            "concessions": len(e.turn.concessions),
            "low_quality": e.low_quality,
            "dropped_ids": list(e.dropped_ids),
            "problems": list(out.problems),
        }
        for e, out in zip(t.entries, result.outputs, strict=True)
    ]
    old = json.loads((FIXTURE / "run.json").read_text(encoding="utf-8"))
    run = {
        **old,
        "recorded_on": "2026-12-10",
        "recorded_by": "record_bundles.py rerecord AAPL p4-a4a5 (Phase 4 checkpoint Tier 3, "
        "Codex A4/A5: inside the AAPL team run, on the re-recorded technical and sentiment reports)",
        "settings": config.agents.debate.model_dump(mode="json"),
        "prompt_versions": {
            d.name: d.prompt_version for d in (protocol.bull, protocol.bear, protocol.red_team)
        },
        "turns": turns,
        "llm_calls": sum(out.trace.llm_calls for out in result.outputs),
        "evidence_items": len(t.evidence),
        "red_team_target": None if t.red_team_target is None else t.red_team_target.value,
        "early_stop_round": t.early_stop_round,
        "bull_points": t.bull_points,
        "bear_points": t.bear_points,
        "balance": t.balance,
        "usage": usage,
        "cost_usd": sum(json.loads(e.usage_json)["cost_usd"] for e in entries),
        "seconds": None,
    }
    run["criterion"] = criterion(t)
    (FIXTURE / "run.json").write_text(json.dumps(run, indent=2) + "\n")
    (FIXTURE / "transcript.md").write_text(render_transcript(t) + "\n")
    print(json.dumps({k: v for k, v in run.items() if k not in ("turns", "settings")}, indent=2))


STEPS = {"live": live, "export": export, "rebuild": rebuild}

if __name__ == "__main__":
    STEPS[sys.argv[1]]()
