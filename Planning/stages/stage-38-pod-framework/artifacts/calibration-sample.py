"""Stage 38 Task 1 (plan D11): the calibration sample of the Fundamental L/S open threshold.

It completes the Phase 4 checkpoint's pre-registered live sample of 2026-11-24 (Stage 36
worklog, 2026-12-10): the 14 names that failed there on DeepSeek HTTP 402 are run again with
the same script, settings and code, and pooled with the 4 names completed then. The rule and
the amended stop rules are pre-registered in this stage's `worklog.md` (2026-12-12) before any
live call. Run from the worktree root with the main lake read only:

    ATLAS__DATA__LAKE_PATH=~/Projects/atlas-capital/data \\
    ATLAS__DATA__SENTIMENT__LEXICON_FILE=~/Projects/atlas-capital/data/reference/lm_lexicon.csv \\
    uv run python Planning/stages/stage-38-pod-framework/artifacts/calibration-sample.py STEP

- `check` offline, no key, no lake: the names to run and the stop settings.
- `run`   the Stage 36 script's `run` step on the 14 names only, with `OUT` set to
          `artifacts/calibration-sample/` and the amended stops (no new name after USD 1.6,
          hard stop USD 2.0). One JSON per name, `summary.json` / `summary.md` of the 14.
- `pool`  no LLM: the 4 rows of 2026-12-10 and the 14 of this run, the rule's inputs and its
          result (`pooled.json`, `pooled.md`).
"""

import importlib.util
import json
import math
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
STAGE36 = ROOT / "Planning/stages/stage-36-research-director/artifacts"
SOURCE = STAGE36 / "phase4-checkpoint-tier3-sample.py"
EARLIER = STAGE36 / "phase4-checkpoint-tier3-sample"
OUT = HERE / "calibration-sample"
STOP_USD = 1.6
HARD_STOP_USD = 2.0
COMPLETED = ("ADI", "CL", "EVRG", "EXC")
"""The names completed on 2026-12-10 (pooled, not re-run)."""
THRESHOLD = 0.55
BAND = (0.20, 0.80)
MIN_NONFLAT = 8
GRID = 0.05
TOLERANCE = 1e-9
CAP_TOLERANCE = 0.005
CONVICTION_FLOOR = 0.35
CONVICTION_SLOPE = 0.60
"""`config/fund.yaml` `agents.director` as of the run (checked in `pool`)."""


def _source() -> ModuleType:
    spec = importlib.util.spec_from_file_location("tier3_sample", SOURCE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _names() -> dict[str, Any]:
    sample = json.loads((EARLIER / "sample.json").read_text())
    todo = [n for n in sample["names"] if n["symbol"] not in COMPLETED]
    failed = {
        n["symbol"]
        for n in todo
        if json.loads((EARLIER / f"{n['symbol'].lower()}.json").read_text())["status"] == "no_thesis"
    }
    if {n["symbol"] for n in todo} != failed or len(todo) != 14:
        raise SystemExit(f"expected the 14 failed names, got {sorted(n['symbol'] for n in todo)}")
    return {**sample, "names": todo}


def check() -> None:
    names = _names()
    print(json.dumps({"day": names["day"], "names": [n["symbol"] for n in names["names"]],
                      "stop_usd": STOP_USD, "hard_stop_usd": HARD_STOP_USD}, indent=2))  # fmt: skip


def run() -> None:
    module = _source()
    module.OUT = OUT
    module.STOP_USD = STOP_USD
    module.HARD_STOP_USD = HARD_STOP_USD
    OUT.mkdir(exist_ok=True)
    (OUT / "sample.json").write_text(json.dumps(_names(), indent=2) + "\n")
    module.run()


def _median(values: list[float]) -> float:
    ordered = sorted(values)
    mid = len(ordered) // 2
    return ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2


def _to_grid(value: float) -> float:
    return round(math.floor(value / GRID + 0.5 + TOLERANCE) * GRID, 2)


def pool() -> None:
    from atlas.core.config import load_config

    director = load_config("dev", config_dir=ROOT / "config").agents.director
    if (director.conviction_floor, director.conviction_slope) != (CONVICTION_FLOOR, CONVICTION_SLOPE):
        raise SystemExit("the Director's conviction cap changed since the run")
    rows = [json.loads((EARLIER / f"{s.lower()}.json").read_text()) for s in COMPLETED]
    rows += [json.loads(p.read_text()) for p in sorted(OUT.glob("*.json"))
             if p.name not in ("sample.json", "summary.json", "pooled.json")]  # fmt: skip
    rows.sort(key=lambda r: r["symbol"])
    if len(rows) != 18 or len({r["symbol"] for r in rows}) != 18:
        raise SystemExit(f"expected 18 rows, got {len(rows)}")
    theses = [r for r in rows if r["status"] == "thesis"]
    nonflat = [r for r in theses if r["direction"] != "FLAT"]
    reach = [r for r in nonflat if r["conviction"] >= THRESHOLD - TOLERANCE]
    share = len(reach) / len(nonflat) if nonflat else None
    at_cap = []
    above_cap = []
    for r in theses:
        cap = min(1.0, CONVICTION_FLOOR + CONVICTION_SLOPE * abs(r["debate_balance"]))
        if r["conviction"] > cap + CAP_TOLERANCE:
            above_cap.append(r["symbol"])
        elif r["conviction"] >= cap - CAP_TOLERANCE:
            at_cap.append(r["symbol"])
    if len(nonflat) < MIN_NONFLAT:
        outcome, value = "ask_owner", None
        why = f"{len(nonflat)} non-FLAT theses, fewer than the {MIN_NONFLAT} the rule needs"
    elif share is not None and BAND[0] - TOLERANCE <= share <= BAND[1] + TOLERANCE:
        outcome, value = "keep", THRESHOLD
        why = f"{len(reach)} of {len(nonflat)} non-FLAT theses reach {THRESHOLD} ({share:.0%}), inside 20-80%"
    else:
        med = _median([r["conviction"] for r in nonflat])
        outcome, value = "median", _to_grid(med)
        why = (f"{len(reach)} of {len(nonflat)} non-FLAT theses reach {THRESHOLD} ({share:.0%}), "
               f"outside 20-80%: median {med:.4f} -> {value:.2f}")  # fmt: skip
    directions: dict[str, int] = {}
    for r in theses:
        directions[r["direction"]] = directions.get(r["direction"], 0) + 1
    body = {
        "day": "2026-11-24",
        "names": len(rows),
        "theses": len(theses),
        "failed": [r["symbol"] for r in rows if r["status"] != "thesis"],
        "direction_mix": directions,
        "convictions_all": sorted(r["conviction"] for r in theses),
        "convictions_nonflat": sorted(r["conviction"] for r in nonflat),
        "nonflat": len(nonflat),
        "nonflat_reaching_threshold": len(reach),
        "share": share,
        "all_reaching_threshold": sum(1 for r in theses if r["conviction"] >= THRESHOLD - TOLERANCE),
        "at_conviction_cap": at_cap,
        "above_conviction_cap": above_cap,
        "outcome": outcome,
        "threshold": value,
        "why": why,
        "cost_usd_this_run": sum(r.get("cost_usd", 0.0) for r in rows if r["symbol"] not in COMPLETED),
    }
    (OUT / "pooled.json").write_text(json.dumps(body, indent=2) + "\n")
    lines = [
        "# Calibration sample 2026-11-24, pooled (Stage 38 Task 1, plan D11)",
        "",
        "| Symbol | Bucket (rank) | Status | Direction | Conviction | Balance | Cap | Run |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        run_on = "2026-12-10" if r["symbol"] in COMPLETED else "Stage 38"
        if r["status"] != "thesis":
            lines.append(f"| {r['symbol']} | {r['bucket']} ({r['rank']}) | {r['status']} | | | | | {run_on} |")
            continue
        cap = min(1.0, CONVICTION_FLOOR + CONVICTION_SLOPE * abs(r["debate_balance"]))
        lines.append(f"| {r['symbol']} | {r['bucket']} ({r['rank']}) | thesis | {r['direction']} | "
                     f"{r['conviction']:.2f} | {r['debate_balance']:+.2f} | {cap:.2f} | {run_on} |")  # fmt: skip
    lines += ["", f"**Outcome:** {outcome}: {why}.", "", "```json", json.dumps(body, indent=2), "```", ""]
    (OUT / "pooled.md").write_text("\n".join(lines))
    print(json.dumps(body, indent=2))


if __name__ == "__main__":
    {"check": check, "run": run, "pool": pool}[sys.argv[1]]()
