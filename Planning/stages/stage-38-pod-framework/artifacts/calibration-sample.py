"""Stage 38 task 1: calibration sample for the Fundamental L/S pod's open threshold.

Completes the Phase 4 checkpoint's pre-registered live sample (Stage 36 worklog, 2026-12-10:
18 names picked by rule on 2026-11-24, `stage-36-research-director/artifacts/
phase4-checkpoint-tier3-sample/sample.json`). Four names finished there (ADI, CL, EVRG, EXC);
the other 14 failed on HTTP 402 (no credit) and are run here with the same code, settings and
team. The rule that turns the sample into the threshold is pre-registered in this stage's
`plan.md` (task 1) and `worklog.md` before any call of this script.

Run from a `git archive` extract of the commit that carries the pre-registration (so that
editing `src/` during the run cannot change it), with the main lake read only:

    ATLAS__DATA__LAKE_PATH=~/Projects/atlas-capital/data \\
    ATLAS__DATA__SENTIMENT__LEXICON_FILE=~/Projects/atlas-capital/data/reference/lm_lexicon.csv \\
    PYTHONPATH=<extract>/src <worktree>/.venv/bin/python \\
        <extract>/Planning/stages/stage-38-pod-framework/artifacts/calibration-sample.py STEP

- `run`     the team live on each of the 14 unfinished names, sorted by symbol, one graph
            invocation per name with one shared team, the LLM cache and cost ledger in memory,
            `llm.budgets.daily_usd` = `HARD_STOP_USD` (the gateway refuses a call that could
            pass it). No name starts once this run's spend reaches `STOP_USD`. A name that
            fails is recorded, never retried. Writes one JSON per name and a gzipped cache
            export into `calibration-sample/`.
- `derive`  no LLM: merges the Stage 36 rows of the 4 finished names with this run's rows,
            applies the pre-registered rule and writes `summary.json`, `summary.md`.
"""

import gzip
import json
import math
import os
import statistics
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[4]
OUT = Path(__file__).resolve().parent / "calibration-sample"
STAGE36 = ROOT / "Planning/stages/stage-36-research-director/artifacts/phase4-checkpoint-tier3-sample"
DAY = date(2026, 11, 24)
STOP_USD = 1.5  # no new name once this run's spend reaches it (owner, 2026-12-11)
HARD_STOP_USD = 2.0  # the gateway's daily budget for this run (owner, 2026-12-11)
STEP = 0.05  # the threshold is rounded UP to this grid
MIN_NONFLAT = 8  # fewer non-FLAT theses than this: no value is derived
REFERENCE = 0.55  # the brief's uncalibrated value, reported for comparison only
ANALYSTS = (
    "fundamental_analyst",
    "technical_analyst",
    "news_analyst",
    "sentiment_analyst",
    "quant_analyst",
)


def _config() -> Any:
    from atlas.core.config import load_config

    lake = os.environ["ATLAS__DATA__LAKE_PATH"]
    return load_config(
        "dev",
        overrides={
            "data": {"lake_path": lake},
            "llm": {"cache": {"mode": "read_write"}, "budgets": {"daily_usd": HARD_STOP_USD}},
        },
        config_dir=ROOT / "config",
    )


def _stage36_rows() -> dict[str, dict[str, Any]]:
    sample = json.loads((STAGE36 / "sample.json").read_text())
    rows = {}
    for entry in sample["names"]:
        rows[entry["symbol"]] = json.loads((STAGE36 / f"{entry['symbol'].lower()}.json").read_text())
    return rows


def run() -> None:
    from atlas.agents.thesis.registry import ThesisRegistry
    from atlas.agents.trace import TraceStore
    from atlas.core.storage import Lake
    from atlas.llm import build_gateway
    from atlas.llm.cache import write_export
    from atlas.orchestration import build_research_graph, integrity_errors
    from atlas.orchestration.team import research_team

    lexicon = os.environ.get("ATLAS__DATA__SENTIMENT__LEXICON_FILE")
    if not lexicon or not Path(lexicon).is_file():
        raise SystemExit("set ATLAS__DATA__SENTIMENT__LEXICON_FILE to the full lexicon")
    todo = [r for _, r in sorted(_stage36_rows().items()) if r["status"] != "thesis"]
    print(f"names to run: {[r['symbol'] for r in todo]}", flush=True)
    config = _config()
    lake = Lake(Path(config.data.lake_path))
    gateway = build_gateway(config)  # no lake: cache and ledger in memory, the main lake untouched
    registry = ThesisRegistry()
    traces = TraceStore()
    runner = research_team(lake, gateway, config=config, registry=registry, traces=traces)
    graph = build_research_graph(runner, max_concurrency=4)
    OUT.mkdir(exist_ok=True)
    spent = 0.0
    for old in todo:
        symbol = old["symbol"]
        row: dict[str, Any] = {k: old[k] for k in ("symbol", "bucket", "rank", "score")}
        if spent >= STOP_USD:
            row["status"] = "not_run"
            row["reason"] = f"spend USD {spent:.4f} reached the stop at {STOP_USD}"
            (OUT / f"{symbol.lower()}.json").write_text(json.dumps(row, indent=2) + "\n")
            print(json.dumps({"symbol": symbol, "status": "not_run"}), flush=True)
            continue
        before = len(traces.traces())
        keys_before = {e.key for e in gateway.cache.entries()} if gateway.cache else set()
        started = time.monotonic()
        try:
            state = graph.invoke({"as_of": DAY, "research_queue": [symbol]})
        except Exception as exc:  # recorded, never retried (pre-registered stop rule)
            state = {"errors": ()}
            row["exception"] = f"{type(exc).__name__}: {exc}"
        row["seconds"] = round(time.monotonic() - started, 1)
        mine = list(traces.traces())[before:]
        row["agents"] = [
            {"agent": t.agent, "status": str(t.status), "llm_calls": t.llm_calls,
             "cache_hits": t.cache_hits, "cost_usd": t.cost_usd}
            for t in mine
        ]  # fmt: skip
        row["cost_usd"] = sum(t.cost_usd for t in mine)
        spent += row["cost_usd"]
        row["errors"] = [e.model_dump(mode="json") for e in state.get("errors", ())]
        row["integrity_errors"] = len(integrity_errors(state.get("errors", ())))
        record = registry.for_day(symbol, DAY)
        transcript = state.get("debates", {}).get(symbol)
        row["debate_balance"] = None if transcript is None else transcript.balance
        row["discounted_inputs"] = [] if transcript is None else list(transcript.discounted_inputs)
        if record is None:
            row["status"] = "no_thesis"
        else:
            thesis = record.thesis
            row.update(
                status="thesis",
                direction=thesis.direction.value,
                conviction=thesis.conviction,
                p10=thesis.exp_return.p10,
                p50=thesis.exp_return.p50,
                p90=thesis.exp_return.p90,
                band=thesis.exp_return.p90 - thesis.exp_return.p10,
                horizon_days=thesis.horizon_days,
                kill_criteria=len(thesis.kill_criteria),
                entry_price=record.entry_price,
                rationale=record.note,
                thesis=json.loads(thesis.model_dump_json()),
            )
        new = [e for e in (gateway.cache.entries() if gateway.cache else ()) if e.key not in keys_before]
        cache_file = OUT / f"{symbol.lower()}-llm_cache.jsonl"
        write_export(new, cache_file)
        with cache_file.open("rb") as raw, gzip.open(f"{cache_file}.gz", "wb", compresslevel=9) as packed:
            packed.write(raw.read())
        cache_file.unlink()
        (OUT / f"{symbol.lower()}.json").write_text(json.dumps(row, indent=2, default=str) + "\n")
        print(json.dumps({k: row.get(k) for k in ("symbol", "bucket", "status", "direction",
              "conviction", "debate_balance", "cost_usd", "seconds")}), flush=True)  # fmt: skip
    print(json.dumps({"spent_usd": spent}), flush=True)


def threshold_from(nonflat: list[float]) -> float | None:
    """The pre-registered rule: the median conviction of the non-FLAT theses, rounded up to
    the next `STEP`; None when there are fewer than `MIN_NONFLAT` of them."""
    if len(nonflat) < MIN_NONFLAT:
        return None
    median = statistics.median(nonflat)
    return round(math.ceil(median / STEP - 1e-9) * STEP, 2)


def derive() -> None:
    from atlas.core.config import load_config

    director = load_config("dev", config_dir=ROOT / "config").agents.director
    floor, slope = director.conviction_floor, director.conviction_slope
    old = _stage36_rows()
    rows = []
    for symbol, row in sorted(old.items()):
        if row["status"] == "thesis":
            rows.append({**row, "source": "stage-36 run 2026-12-10"})
        else:
            new = json.loads((OUT / f"{symbol.lower()}.json").read_text())
            rows.append({**new, "source": "stage-38 run"})
    theses = [r for r in rows if r["status"] == "thesis"]
    for r in theses:
        cap = floor + slope * abs(r["debate_balance"])
        r["cap"] = round(cap, 4)
        r["at_cap"] = abs(r["conviction"] - cap) <= 1e-9
        r["above_cap"] = r["conviction"] > cap + 1e-12  # only with a citing divergence note
    nonflat = [r for r in theses if r["direction"] != "FLAT"]
    convictions = sorted(r["conviction"] for r in nonflat)
    value = threshold_from(convictions)
    opens = None if value is None else sum(1 for c in convictions if c >= value - 1e-12)
    directions: dict[str, int] = {}
    for r in theses:
        directions[r["direction"]] = directions.get(r["direction"], 0) + 1
    by_bucket = {
        b: {d: sum(1 for r in theses if r["bucket"] == b and r["direction"] == d)
            for d in ("LONG", "SHORT", "FLAT")}
        for b in ("bottom", "middle", "top")
    }  # fmt: skip
    status_counts: dict[str, dict[str, int]] = {a: {} for a in ANALYSTS}
    for r in rows:
        for a in r.get("agents", ()):
            if a["agent"] in status_counts:
                counts = status_counts[a["agent"]]
                counts[a["status"]] = counts.get(a["status"], 0) + 1
    new_rows = [r for r in rows if r["source"] == "stage-38 run" and r["status"] != "not_run"]
    summary = {
        "day": DAY.isoformat(),
        "names_picked": len(rows),
        "theses": len(theses),
        "failed": [r["symbol"] for r in rows if r["status"] != "thesis"],
        "direction_mix": directions,
        "direction_by_bucket": by_bucket,
        "nonflat": len(nonflat),
        "nonflat_convictions": convictions,
        "all_convictions": sorted(r["conviction"] for r in theses),
        "rule": f"median of non-FLAT convictions rounded up to {STEP}; >= {MIN_NONFLAT} needed",
        "median_nonflat": statistics.median(convictions) if convictions else None,
        "threshold": value,
        "nonflat_opening_at_threshold": opens,
        "nonflat_at_or_above_reference_0_55": sum(1 for c in convictions if c >= REFERENCE - 1e-12),
        "theses_at_cap": sum(1 for r in theses if r["at_cap"]),
        "theses_above_cap": sum(1 for r in theses if r["above_cap"]),
        "nonflat_at_cap": sum(1 for r in nonflat if r["at_cap"]),
        "min_abs_balance_for_threshold": (
            None if value is None else round(max(0.0, (value - floor) / slope), 4)
        ),
        "analyst_statuses": status_counts,
        "cost_usd_this_run": sum(r.get("cost_usd", 0.0) for r in new_rows),
        "cost_usd_per_name_this_run": [r.get("cost_usd", 0.0) for r in new_rows],
        "seconds_per_name_this_run": [r.get("seconds") for r in new_rows],
        "integrity_errors": sum(r.get("integrity_errors", 0) for r in rows),
    }
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    lines = [
        f"# Calibration sample {DAY}: {len(theses)} theses of {len(rows)} names",
        "",
        "| Symbol | Source | Bucket (rank, score) | Direction | Conviction | Cap | p10 / p50 / p90 | "
        "Horizon | Balance | Low-quality inputs | Cost USD | Seconds |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        head = f"| {r['symbol']} | {r['source']} | {r['bucket']} ({r['rank']}, {r['score']:+.2f}) |"
        if r["status"] != "thesis":
            lines.append(f"{head} {r['status']} | | | | | | | {r.get('cost_usd', 0):.4f} | "
                         f"{r.get('seconds', '')} |")  # fmt: skip
            continue
        mark = " (at cap)" if r["at_cap"] else (" (above cap)" if r["above_cap"] else "")
        lines.append(
            f"{head} {r['direction']} | {r['conviction']:.2f} | {r['cap']:.2f}{mark} | "
            f"{r['p10']:+.0%} / {r['p50']:+.0%} / {r['p90']:+.0%} | {r['horizon_days']} | "
            f"{r['debate_balance']:+.2f} | "
            f"{', '.join(x.replace('_analyst', '') for x in r['discounted_inputs']) or '-'} | "
            f"{r['cost_usd']:.4f} | {r['seconds']} |"
        )
    lines += ["", "```json", json.dumps(summary, indent=2), "```", ""]
    (OUT / "summary.md").write_text("\n".join(lines))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    {"run": run, "derive": derive}[sys.argv[1]]()
