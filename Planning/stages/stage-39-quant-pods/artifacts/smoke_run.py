"""Stage 39 Task 9 evidence: both quant pods on the real lake (read only), in-sample only.

    ATLAS__DATA__LAKE_PATH=~/Projects/atlas-capital/data MPLCONFIGDIR=$TMPDIR/mpl \
    LOKY_MAX_CPU_COUNT=4 UV_NO_SYNC=1 uv run python -u \
        Planning/stages/stage-39-quant-pods/artifacts/smoke_run.py <data lake> <out dir> [start end]

1. **Stat-Arb** at 2021-06-01: a cold draft (no pair book: replays from the first session of
   the month `warmup_months` back), then a warm draft on the next session (one session
   replayed). Checks: the proposal is inside the mandate (no clip, `mandate_violations` empty),
   every open pair is dollar-neutral (+g/2, -g/2), the gross is at most `max_gross`.
2. **Systematic Factor** on every weekly decision (`Pod.is_due`) from `start` to `end`
   (default 2020-01-01 .. 2021-12-31, all inside `backtest.in_sample_end`), two pods side by
   side on the same views: the shipped `hold_band` (0.5) and `hold_band` 0 (no buffer). Each
   pod's book is set to its own selection after each decision (a fill at equal weights,
   +-max_gross / (n_long + n_short)), so the hold band acts on the names the pod holds. The IC
   seed is the Stage 22 research run under the shipped weights (`research-respec/
   ic_history_h21.csv`), itself in-sample (2016-01 .. 2021-10). Reported: per decision the names
   traded, the signal state and IC source; overall the mean weekly name turnover with and
   without the band. Checks per decision: no clip, `mandate_violations` empty, views'
   horizons inside the mandate.

Writes `summary.json`, `systematic_weekly.csv`, `statarb_pairs.csv` and `report.txt` under
<out dir>. Nothing is tuned: every setting is the shipped config's.
"""

import json
import sys
import time
from datetime import date
from pathlib import Path

import pandas as pd

from atlas.agents.pods import (
    PodBook,
    PodContext,
    StatArbPod,
    SystematicFactorPod,
    statarb_factory,
    systematic_factory,
)
from atlas.agents.pods.mandate import mandate_violations
from atlas.core.calendar import TradingCalendar
from atlas.core.config import load_config
from atlas.core.logging import configure_logging
from atlas.core.storage import Lake
from atlas.data.view import DataView

STATARB_DAY = date(2021, 6, 1)
SEED = Path(__file__).resolve().parents[2] / (
    "stage-22-systematic-alpha/artifacts/research-respec/ic_history_h21.csv"
)
TOL = 1e-12


def _seed() -> pd.DataFrame:
    seed = pd.read_csv(SEED, index_col="date", parse_dates=["date"])
    seed.index.name = None
    return seed


def _check(pod, report, view) -> list[str]:  # type: ignore[no-untyped-def]
    problems = [f"clip {c.rule.value} {c.ticker}: {c.detail}" for c in report.clips]
    problems += list(
        mandate_violations(
            report.proposal,
            pod.mandate,
            universe=pod.universe_members(PodContext(view)),
            book=pod.book_on(view.day),
        )
    )
    return problems


def statarb(lake: Lake, config, out: Path) -> dict:  # type: ignore[no-untyped-def]
    cal = TradingCalendar(config=config.calendar)
    day = STATARB_DAY if cal.is_session(STATARB_DAY) else cal.next_session(STATARB_DAY)
    pod = statarb_factory()("statarb", config.pods["statarb"], config)
    assert isinstance(pod, StatArbPod)
    result: dict = {"day": day.isoformat()}
    rows = []
    for label, d in (("cold", day), ("warm", cal.next_session(day))):
        t0 = time.time()
        view = DataView(lake, d, config)
        t_view = time.time() - t0
        report = pod.propose_report(PodContext(view, run_id=f"stage39-smoke-{label}"))
        t_draft = time.time() - t0 - t_view
        diag = pod.diagnostics()
        weights = dict(report.proposal.target_weights or {})
        g = pod.settings.pair_gross
        neutral = all(
            abs(p["weight_long"] - g / 2) < TOL and abs(p["weight_short"] + g / 2) < TOL
            for p in diag["pairs"]
        )
        gross = sum(abs(w) for w in weights.values())
        net = sum(weights.values())
        problems = _check(pod, report, view)
        result[label] = {
            "day": d.isoformat(),
            "view_s": round(t_view, 1),
            "draft_s": round(t_draft, 1),
            "replayed": diag["replayed"],
            "cold_start": diag["cold_start"],
            "formed": diag["formed"],
            "pairs_selected": diag.get("selected", None),
            "pairs_open": len(diag["pairs"]),
            "names": len(weights),
            "gross": gross,
            "net": net,
            "max_gross": pod.mandate.max_gross,
            "every_pair_dollar_neutral": neutral,
            "events_today": [e["kind"] for e in diag["events"]],
            "exits": len(report.proposal.exits),
            "views": len(report.proposal.views),
            "problems": problems,
            "rationale": report.proposal.rationale,
        }
        for p in diag["pairs"]:
            rows.append({"draft": label, "day": d.isoformat(), **p})
        print(f"[statarb {label} {d}] view {t_view:.0f}s draft {t_draft:.0f}s: "
              f"{report.proposal.rationale} problems={problems}", flush=True)
        # the warm draft starts from the cold draft's book: the pod's book is its weights
        pod.set_book(PodBook("statarb", d, weights))
    pd.DataFrame(rows).to_csv(out / "statarb_pairs.csv", index=False)
    return result


def systematic(lake: Lake, config, out: Path, start: date, end: date) -> dict:  # type: ignore[no-untyped-def]
    cal = TradingCalendar(config=config.calendar)
    base = config.pods["systematic"]
    seed = _seed()
    pods: dict[str, SystematicFactorPod] = {}
    for name, band in (("band", base.systematic.hold_band), ("no_band", 0.0)):
        cfg = base.model_copy(
            update={"systematic": base.systematic.model_copy(update={"hold_band": band})}
        )
        pod = systematic_factory(ic_seed=seed)("systematic", cfg, config)
        assert isinstance(pod, SystematicFactorPod)
        pods[name] = pod
    n = base.systematic.n_long + base.systematic.n_short
    w = base.mandate.max_gross / n
    days = [d for d in cal.sessions(start, end) if pods["band"].is_due(d, cal)]
    rows = []
    t_all = time.time()
    for i, day in enumerate(days):
        t0 = time.time()
        view = DataView(lake, day, config)
        t_view = time.time() - t0
        row: dict = {"day": day.isoformat(), "view_s": round(t_view, 1)}
        for name, pod in pods.items():
            before = set(pod.book_on(day).weights)
            t1 = time.time()
            report = pod.propose_report(PodContext(view, run_id=f"stage39-smoke-{name}"))
            row[f"{name}_draft_s"] = round(time.time() - t1, 1)
            d = pod.diagnostics()
            longs, shorts = list(d["longs"]), list(d["shorts"])
            after = set(longs) | set(shorts)
            book = {s: w for s in longs} | {s: -w for s in shorts}
            changed = len(before ^ after) + sum(
                1 for s in before & after if (s in longs) != (pod.book_on(day).weights[s] > 0)
            )
            problems = _check(pod, report, view)
            m = pod.mandate
            problems += [
                f"horizon {v.horizon_days} of {v.ticker}"
                for v in report.proposal.views
                if not m.min_horizon_days <= v.horizon_days <= m.max_horizon_days
            ]
            row |= {
                f"{name}_signal": d["signal"],
                f"{name}_scored": d["scored"],
                f"{name}_ic_source": d["ic"]["source"],
                f"{name}_ic_used": d["ic"]["used"],
                f"{name}_ic_reliability": d["ic"]["reliability"],
                f"{name}_ic_n_obs": d["ic"]["n_obs"],
                f"{name}_journal_obs": d["ic"]["journal_obs"],
                f"{name}_longs": len(longs),
                f"{name}_shorts": len(shorts),
                f"{name}_kept": len(d["kept"]),
                f"{name}_entered": len(d["entered"]),
                f"{name}_exits": len(d["exits"]),
                f"{name}_names_changed": changed,
                f"{name}_problems": "; ".join(problems),
            }
            pod.set_book(PodBook("systematic", day, book))
        rows.append(row)
        print(
            f"[{i + 1}/{len(days)} {day}] view {t_view:.0f}s "
            f"band: {row['band_signal']} {row['band_ic_source']} IC {row['band_ic_used']:.4f} "
            f"rel {row['band_ic_reliability']:.2f} {row['band_longs']}L/{row['band_shorts']}S "
            f"changed {row['band_names_changed']} | no band changed "
            f"{row['no_band_names_changed']} | {time.time() - t_all:.0f}s",
            flush=True,
        )
    frame = pd.DataFrame(rows)
    frame.to_csv(out / "systematic_weekly.csv", index=False)
    later = frame.iloc[1:]  # the first decision builds the book from empty
    result: dict = {"start": days[0].isoformat(), "end": days[-1].isoformat(),
                    "decisions": len(days), "book_names": n}
    for name in pods:
        changed = later[f"{name}_names_changed"]
        result[name] = {
            "hold_band": pods[name].settings.hold_band,
            "mean_names_changed_per_week": float(changed.mean()),
            "median_names_changed_per_week": float(changed.median()),
            "mean_one_way_name_turnover": float((changed / (2 * n)).mean()),
            "annual_one_way_name_turnover": float((changed / (2 * n)).mean() * 52),
            "signal_off_decisions": int((frame[f"{name}_signal"] == "off").sum()),
            "ic_sources": frame[f"{name}_ic_source"].value_counts().to_dict(),
            "decisions_with_problems": int((frame[f"{name}_problems"] != "").sum()),
            "mean_draft_s": float(frame[f"{name}_draft_s"].mean()),
            "final_journal_days": len(pods[name].journal.days),
        }
    result["mean_view_s"] = float(frame["view_s"].mean())
    b, nb = result["band"], result["no_band"]
    result["turnover_saved"] = 1 - b["mean_names_changed_per_week"] / nb["mean_names_changed_per_week"]
    return result


def main(lake_path: Path, out: Path, start: date, end: date) -> int:
    t0 = time.time()
    out.mkdir(parents=True, exist_ok=True)
    configure_logging(level="WARNING", log_file=out / "run.log", console_level="WARNING")
    config = load_config("dev")
    in_sample_end = config.backtest.in_sample_end
    assert end <= in_sample_end, f"{end} is after the in-sample end {in_sample_end}"
    lake = Lake(lake_path)
    summary = {"statarb": statarb(lake, config, out)}
    summary["systematic"] = systematic(lake, config, out, start, end)
    summary["in_sample_end"] = in_sample_end.isoformat()
    summary["seed"] = str(SEED.relative_to(SEED.parents[3]))
    summary["total_s"] = round(time.time() - t0, 1)
    (out / "summary.json").write_text(json.dumps(summary, indent=2, default=str))
    sa, sy = summary["statarb"], summary["systematic"]
    ok = (
        not sa["cold"]["problems"] and not sa["warm"]["problems"]
        and sa["cold"]["every_pair_dollar_neutral"] and sa["warm"]["every_pair_dollar_neutral"]
        and sa["cold"]["gross"] <= sa["cold"]["max_gross"] + 1e-9
        and sy["band"]["decisions_with_problems"] == 0
        and sy["no_band"]["decisions_with_problems"] == 0
    )
    text = json.dumps(summary, indent=2, default=str) + f"\nALL CHECKS {'OK' if ok else 'FAILED'}\n"
    (out / "report.txt").write_text(text)
    print(text, flush=True)
    return 0 if ok else 1


if __name__ == "__main__":
    args = sys.argv[1:]
    s = date.fromisoformat(args[2]) if len(args) > 2 else date(2020, 1, 1)
    e = date.fromisoformat(args[3]) if len(args) > 3 else date(2021, 12, 31)
    sys.exit(main(Path(args[0]).expanduser(), Path(args[1]), s, e))
