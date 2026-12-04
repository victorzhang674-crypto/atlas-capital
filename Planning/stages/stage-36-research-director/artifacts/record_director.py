"""Record the Stage 36 live runs (plan D12, D13; criterion pre-registered in worklog.md).

Run from the worktree root, one step at a time (the main lake is read only; set
`ATLAS__DATA__LAKE_PATH` to it and load the API key with `set -a; . ~/Projects/atlas-capital/.env`):

    python Planning/stages/stage-36-research-director/artifacts/record_director.py STEP [TICKER]

- `slice`    build the AAPL Director's lake slice into the bundle (`atlas data slice`).
- `live`     the AAPL Director live (DeepSeek deep tier) on the recorded reports and debate, on
             a scratch copy of the slice, through `director_slot` into an in-memory registry;
             writes the bundle's `run.json`, `expected_thesis.json`, `thesis.txt`.
- `export`   the live run's cache into the bundle (`atlas llm cache export`, own process).
- `bundle`   write `bundle.json`.
- `walk`     the thesis' kill criteria on the decision day and the next 20 sessions (main lake).
- `team T`   the whole team live on `T` (JPM, XOM) on the main lake with an in-memory cache;
             evidence into `artifacts/team-<T>/`.
"""

import json
import os
import shutil
import subprocess
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[4]
WORK = Path(os.environ["TMPDIR"]) / "s36"
RUN_LAKE = WORK / "run-lake"
RECORDED = ROOT / "tests" / "fixtures" / "recorded"
ARTIFACTS = Path(__file__).resolve().parent
DAY = date(2024, 5, 1)
SYMBOL = "AAPL"
BUNDLE = RECORDED / f"stage-36-research-{SYMBOL.lower()}-{DAY.isoformat()}"
UPSTREAM = {
    "fundamental_analyst": "stage-29-fundamental-aapl-2024-05-01",
    "technical_analyst": "stage-30-technical-aapl-2024-05-01",
    "news_analyst": "stage-31-news-aapl-2024-05-01",
    "sentiment_analyst": "stage-32-sentiment-aapl-2024-05-01",
    "quant_analyst": "stage-34-quant-aapl-2024-05-01",
    "debate": "stage-35-debate-aapl-2024-05-01",
}
SLICE_TABLES = (
    "corporate_actions,earnings_reactions,events,macro_events,fundamentals_facts,"
    "index_membership,instruments,prices_daily"
)


def _config(lake: Path, **llm: object):  # noqa: ANN202
    from atlas.core.config import load_config

    overrides: dict[str, object] = {"data": {"lake_path": str(lake)}}
    if llm:
        overrides["llm"] = llm
    return load_config("dev", overrides=overrides, config_dir=ROOT / "config")


def _cli(*args: str, lake: Path) -> None:
    env = dict(os.environ, ATLAS__DATA__LAKE_PATH=str(lake), COLUMNS="160", NO_COLOR="1")
    out = subprocess.run(
        [sys.executable, "-c", "from atlas.cli.app import app; app()", *args], env=env, cwd=ROOT, capture_output=True, text=True)
    print(out.stdout + out.stderr)
    if out.returncode != 0:
        sys.exit(out.returncode)


def _main_lake() -> Path:
    return Path(os.environ["ATLAS__DATA__LAKE_PATH"])


def slice_() -> None:
    BUNDLE.mkdir(parents=True, exist_ok=True)
    _cli(
        "data", "slice", "--symbols", f"{SYMBOL},SPY", "--as-of", DAY.isoformat(),
        "--since", "2019-01-01", "--tables", SLICE_TABLES, "--out", str(BUNDLE / "lake"),
        lake=_main_lake(),
    )  # fmt: skip


def _reports_and_debate() -> tuple[dict[str, Any], Any]:
    from atlas.core.types import DebateTranscript
    from atlas.orchestration.team import ANALYST_CLASSES

    reports = {
        cls.name: cls.output_schema.model_validate_json(
            (RECORDED / UPSTREAM[cls.name] / "expected_report.json").read_text(encoding="utf-8")
        )
        for cls in ANALYST_CLASSES
    }
    debate = DebateTranscript.model_validate_json(
        (RECORDED / UPSTREAM["debate"] / "expected_transcript.json").read_text(encoding="utf-8")
    )
    return reports, debate


def _criteria_a_c(
    traces: Any, view: Any, config: Any, balance: float, symbol: str
) -> dict[str, Any]:
    """(a) not low quality, at most 2 calls; (c) the final draft passes `director_problems`."""
    from atlas.agents.thesis.checks import director_problems
    from atlas.agents.thesis.context import latest_close, metric_catalog
    from atlas.agents.thesis.draft import DirectorDraft

    trace = next(t for t in traces.traces() if t.agent == "research_director")
    draft = DirectorDraft.model_validate_json(trace.output_json)
    problems = director_problems(
        draft,
        config=config.agents.director,
        balance=balance,
        last_close=latest_close(view, symbol),
        as_of=view.day,
        metrics=metric_catalog(view, symbol),
        has_prior=False,
    )
    return {
        "a_llm_calls": trace.llm_calls,
        "a_status": trace.status,
        "a_ok": trace.llm_calls <= 2 and str(trace.status) == "ok",
        "c_problems": list(problems),
        "c_ok": not problems,
        "cost_usd": trace.cost_usd,
        "prompt_version": trace.prompt_version,
        "tokens": trace.usage.model_dump(mode="json"),
    }


def live() -> None:
    from atlas.agents.director import ResearchDirector
    from atlas.agents.thesis.render import render_text
    from atlas.agents.thesis.registry import ThesisRegistry
    from atlas.agents.trace import TraceStore
    from atlas.core.storage import Lake
    from atlas.data.view import DataView
    from atlas.llm import build_gateway
    from atlas.orchestration.research_graph import ResearchTask
    from atlas.orchestration.team import director_slot

    if RUN_LAKE.exists():
        shutil.rmtree(RUN_LAKE)
    shutil.copytree(BUNDLE / "lake", RUN_LAKE)
    config = _config(RUN_LAKE, cache={"mode": "read_write"})
    lake = Lake(RUN_LAKE)
    traces, registry = TraceStore(), ThesisRegistry()
    director = ResearchDirector(build_gateway(config, lake=lake), config=config, traces=traces)
    reports, debate = _reports_and_debate()
    slot = director_slot(
        director, lambda day: DataView(lake, day, config), registry, config=config
    )
    started = time.monotonic()
    thesis = slot(ResearchTask(SYMBOL, DAY), reports, debate)
    record = registry.for_day(SYMBOL, DAY)
    assert record is not None
    view = DataView(lake, DAY, config)
    checks = _criteria_a_c(traces, view, config, debate.balance, SYMBOL)
    run = {
        "symbol": SYMBOL,
        "as_of": DAY.isoformat(),
        "recorded_on": date.today().isoformat(),
        "provider": config.llm.provider,
        "model": config.llm.tiers.deep,
        "settings": config.agents.director.model_dump(mode="json"),
        "debate_balance": debate.balance,
        "seconds": round(time.monotonic() - started, 1),
        "criteria": checks,
        "entry_price": record.entry_price,
        "review_due": None if record.review_due is None else record.review_due.isoformat(),
    }
    (BUNDLE / "run.json").write_text(json.dumps(run, indent=2) + "\n")
    (BUNDLE / "expected_thesis.json").write_text(thesis.model_dump_json(indent=2) + "\n")
    (BUNDLE / "thesis.txt").write_text(render_text(record, None, None))
    print(json.dumps(run, indent=2))
    print(render_text(record, None, None))


def export() -> None:
    _cli("llm", "cache", "export", str(BUNDLE / "llm_cache.jsonl"), "--force", lake=RUN_LAKE)


def bundle() -> None:
    body = {
        "symbol": SYMBOL,
        "as_of": DAY.isoformat(),
        "upstream": UPSTREAM,
        "lexicon_sample": "../sentiment/lm_master_sample.csv",
    }
    (BUNDLE / "bundle.json").write_text(json.dumps(body, indent=2) + "\n")


def _walk(thesis_json: Path, symbol: str, lake_path: Path) -> dict[str, Any]:
    """(b): every kill criterion on the decision day and the next 20 sessions, main lake."""
    from atlas.agents.thesis.context import kill_context
    from atlas.agents.thesis.kill_criteria import evaluate_all, parse_criterion
    from atlas.core.calendar import TradingCalendar
    from atlas.core.storage import Lake
    from atlas.core.types import InvestmentThesis
    from atlas.data.view import DataView

    body = json.loads(thesis_json.read_text(encoding="utf-8"))
    thesis = InvestmentThesis.model_validate(body["thesis"])
    entry_price = float(body["entry_price"])
    config = _config(lake_path)
    lake = Lake(lake_path)
    calendar = TradingCalendar(config=config.calendar)
    days = [thesis.as_of]
    while len(days) < 21:
        days.append(calendar.offset(days[-1], 1))
    criteria = [parse_criterion(text) for text in thesis.kill_criteria]
    rows, view = [], None
    for day in days:
        view = DataView(lake, day, config) if view is None else view.advance(day)
        ctx = kill_context(
            view, symbol, direction=thesis.direction, entry_price=entry_price,
            entry_day=thesis.as_of,
        )  # fmt: skip
        results = evaluate_all(criteria, ctx)
        rows.append(
            {
                "day": day.isoformat(),
                "results": [
                    {"criterion": r.criterion.text, "status": r.status.value, "observed": r.observed}
                    for r in results
                ],
            }
        )
        print(day, [(r.criterion.text, r.status.value) for r in results], flush=True)
    unknown = [r for row in rows for r in row["results"] if r["status"] == "unknown"]
    return {"days": len(days), "unknown": len(unknown), "b_ok": not unknown, "rows": rows}


def walk() -> None:
    out = _walk_bundle()
    (ARTIFACTS / "walk-aapl.json").write_text(json.dumps(out, indent=2) + "\n")
    print({k: v for k, v in out.items() if k != "rows"})


def _walk_bundle() -> dict[str, Any]:
    thesis = json.loads((BUNDLE / "expected_thesis.json").read_text(encoding="utf-8"))
    run = json.loads((BUNDLE / "run.json").read_text(encoding="utf-8"))
    tmp = ARTIFACTS / "_walk_input.json"
    tmp.write_text(json.dumps({"thesis": thesis, "entry_price": run["entry_price"]}))
    try:
        return _walk(tmp, SYMBOL, _main_lake())
    finally:
        tmp.unlink()


def team(ticker: str) -> None:
    from atlas.agents.thesis.registry import ThesisRegistry
    from atlas.agents.thesis.render import render_text
    from atlas.agents.trace import TraceStore
    from atlas.core.storage import Lake
    from atlas.data.view import DataView
    from atlas.llm import build_gateway
    from atlas.llm.cache import write_export
    from atlas.orchestration import build_research_graph, integrity_errors
    from atlas.orchestration.team import research_team

    out = ARTIFACTS / f"team-{ticker.lower()}"
    out.mkdir(exist_ok=True)
    config = _config(_main_lake(), cache={"mode": "read_write"})
    lake = Lake(_main_lake())
    gateway = build_gateway(config)  # no lake: the cache and the ledger stay in memory
    traces, registry = TraceStore(), ThesisRegistry()
    runner = research_team(lake, gateway, config=config, registry=registry, traces=traces)
    started = time.monotonic()
    state = build_research_graph(runner, max_concurrency=4).invoke(
        {"as_of": DAY, "research_queue": [ticker]}
    )
    errors = [e.model_dump(mode="json") for e in state.get("errors", ())]
    record = registry.for_day(ticker, DAY)
    result: dict[str, Any] = {
        "symbol": ticker,
        "as_of": DAY.isoformat(),
        "seconds": round(time.monotonic() - started, 1),
        "errors": errors,
        "integrity_errors": len(integrity_errors(state.get("errors", ()))),
        "agents": [
            {"agent": t.agent, "status": str(t.status), "llm_calls": t.llm_calls,
             "cost_usd": t.cost_usd}
            for t in traces.traces()
        ],
        "cost_usd": sum(t.cost_usd for t in traces.traces()),
    }  # fmt: skip
    if record is not None:
        balance = state["debates"][ticker].balance
        view = DataView(lake, DAY, config)
        result["criteria"] = _criteria_a_c(traces, view, config, balance, ticker)
        result["debate_balance"] = balance
        (out / "thesis.json").write_text(
            json.dumps({"thesis": json.loads(record.thesis.model_dump_json()),
                        "entry_price": record.entry_price, "rationale": record.note}, indent=2)
            + "\n"
        )  # fmt: skip
        (out / "thesis.txt").write_text(render_text(record, None, None))
        result["walk"] = {k: v for k, v in _walk(out / "thesis.json", ticker, _main_lake()).items()}
    write_export(gateway.cache.entries() if gateway.cache else (), out / "llm_cache.jsonl")
    (out / "run.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({k: v for k, v in result.items() if k != "walk"}, indent=2))
    print({k: v for k, v in result.get("walk", {}).items() if k != "rows"})


STEPS = {"slice": slice_, "live": live, "export": export, "bundle": bundle, "walk": walk}

if __name__ == "__main__":
    if sys.argv[1] == "team":
        team(sys.argv[2])
    else:
        STEPS[sys.argv[1]]()
