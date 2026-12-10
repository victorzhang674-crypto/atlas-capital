"""The Phase 4 checkpoint's live sample (Tier 3 item 1): the whole research team on one date,
names picked by rule. Pre-registered in the Stage 36 worklog (2026-12-10) before any step ran.

Run from the worktree root with the main lake read only:

    ATLAS__DATA__LAKE_PATH=~/Projects/atlas-capital/data \\
    ATLAS__DATA__SENTIMENT__LEXICON_FILE=~/Projects/atlas-capital/data/reference/lm_lexicon.csv \\
    uv run python Planning/stages/stage-36-research-director/artifacts/phase4-checkpoint-tier3-sample.py STEP

- `pick`  the names (no LLM): the multi-factor score of `DAY` (the screen's `alpha_extreme`
          model, `MultiFactorModel().predict`), ranked ascending; m = floor(n x `alpha_decile`);
          three buckets of m names by rank: bottom (1..m), middle (the m ranks centred on the
          median) and top (n-m+1..n); in each, `PER_BUCKET` names at the evenly spaced positions
          floor((i + 0.5) x m / PER_BUCKET), i = 0..PER_BUCKET-1. Writes `sample.json`.
- `run`   the team live on each picked name, sorted by symbol, one graph invocation per name
          with one shared team (the day's inputs built once), the cache and the cost ledger in
          memory, `llm.budgets.daily_usd` = `HARD_STOP_USD` (the gateway refuses past it). A
          name is not started once the spend reaches `STOP_USD`. A name that fails is recorded,
          never retried. Writes one JSON per name, `summary.json` and `summary.md`.
"""

import gzip
import json
import math
import os
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[4]
OUT = Path(__file__).resolve().parent / "phase4-checkpoint-tier3-sample"
DAY = date(2026, 11, 24)
PER_BUCKET = 6
STOP_USD = 0.95
HARD_STOP_USD = 1.5
THRESHOLD = 0.55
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


def pick() -> None:
    from atlas.core.storage import Lake
    from atlas.data.view import DataView
    from atlas.quant.alpha import MultiFactorModel, check_alpha_frame

    config = _config()
    view = DataView(Lake(Path(config.data.lake_path)), DAY, config)
    frame = check_alpha_frame(MultiFactorModel().predict(view))
    ranked = sorted(zip(frame["score"], frame.index, strict=True))
    n = len(ranked)
    m = math.floor(n * config.portfolio.screening.alpha_decile + 1e-12)
    middle = (n - m) // 2
    buckets = {"bottom": range(0, m), "middle": range(middle, middle + m), "top": range(n - m, n)}
    names = []
    for bucket, ranks in buckets.items():
        for i in range(PER_BUCKET):
            rank = ranks[math.floor((i + 0.5) * m / PER_BUCKET)]
            score, symbol = ranked[rank]
            names.append({"symbol": symbol, "bucket": bucket, "rank": rank + 1, "score": float(score)})
    OUT.mkdir(exist_ok=True)
    body = {"day": DAY.isoformat(), "n_scored": n, "decile_names": m, "per_bucket": PER_BUCKET,
            "names": sorted(names, key=lambda r: r["symbol"])}  # fmt: skip
    (OUT / "sample.json").write_text(json.dumps(body, indent=2) + "\n")
    print(json.dumps(body, indent=2))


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
    sample = json.loads((OUT / "sample.json").read_text())
    config = _config()
    lake = Lake(Path(config.data.lake_path))
    gateway = build_gateway(config)  # no lake: cache and ledger in memory, the main lake untouched
    registry = ThesisRegistry()
    traces = TraceStore()
    runner = research_team(lake, gateway, config=config, registry=registry, traces=traces)
    graph = build_research_graph(runner, max_concurrency=4)
    spent, rows = 0.0, []
    for entry in sample["names"]:
        symbol = entry["symbol"]
        row: dict[str, Any] = {**entry}
        if spent >= STOP_USD:
            row["status"] = "not_run"
            row["reason"] = f"spend USD {spent:.4f} reached the stop at {STOP_USD}"
            rows.append(row)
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
        rows.append(row)
        print(json.dumps({k: row.get(k) for k in ("symbol", "bucket", "status", "direction",
              "conviction", "cost_usd", "seconds")}), flush=True)  # fmt: skip
    _summarise(sample, rows, spent)


def _summarise(sample: dict[str, Any], rows: list[dict[str, Any]], spent: float) -> None:
    theses = [r for r in rows if r["status"] == "thesis"]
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
    ran = [r for r in rows if r["status"] != "not_run"]
    nonflat = [r for r in theses if r["direction"] != "FLAT"]
    summary = {
        "day": sample["day"],
        "names_picked": len(rows),
        "names_run": len(ran),
        "theses": len(theses),
        "direction_mix": directions,
        "direction_by_bucket": by_bucket,
        "convictions": sorted(r["conviction"] for r in theses),
        "at_or_above_threshold": sum(1 for r in theses if r["conviction"] >= THRESHOLD),
        "nonflat": len(nonflat),
        "nonflat_at_or_above_threshold": sum(1 for r in nonflat if r["conviction"] >= THRESHOLD),
        "bands": sorted(round(r["band"], 4) for r in theses),
        "analyst_statuses": status_counts,
        "analyst_low_quality_rate": {
            a: (c.get("low_quality", 0) / sum(c.values()) if c else None)
            for a, c in status_counts.items()
        },
        "cost_usd_total": spent,
        "cost_usd_per_name": [r["cost_usd"] for r in ran],
        "seconds_per_name": [r["seconds"] for r in ran],
        "integrity_errors": sum(r.get("integrity_errors", 0) for r in ran),
    }
    (OUT / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    lines = [
        f"# Live sample {sample['day']}: {len(ran)} names run of {len(rows)} picked",
        "",
        "| Symbol | Bucket (rank, score) | Direction | Conviction | p10 / p50 / p90 | Horizon | "
        "Balance | Low-quality inputs | Cost USD | Seconds |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        if r["status"] != "thesis":
            lines.append(f"| {r['symbol']} | {r['bucket']} ({r['rank']}, {r['score']:+.2f}) | "
                         f"{r['status']} | | | | | | {r.get('cost_usd', 0):.4f} | {r.get('seconds', '')} |")  # fmt: skip
            continue
        lines.append(
            f"| {r['symbol']} | {r['bucket']} ({r['rank']}, {r['score']:+.2f}) | {r['direction']} | "
            f"{r['conviction']:.2f} | {r['p10']:+.0%} / {r['p50']:+.0%} / {r['p90']:+.0%} | "
            f"{r['horizon_days']} | {r['debate_balance']:+.2f} | "
            f"{', '.join(x.replace('_analyst', '') for x in r['discounted_inputs']) or '-'} | "
            f"{r['cost_usd']:.4f} | {r['seconds']} |"
        )
    lines += ["", "```json", json.dumps(summary, indent=2), "```", ""]
    (OUT / "summary.md").write_text("\n".join(lines))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    {"pick": pick, "run": run}[sys.argv[1]]()
