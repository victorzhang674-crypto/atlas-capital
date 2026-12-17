"""Stage 41 Task 8 evidence: Black-Litterman on the real lake (read only), in-sample only.

    ATLAS__DATA__LAKE_PATH=~/Projects/atlas-capital/data MPLCONFIGDIR=$TMPDIR/mpl \
    LOKY_MAX_CPU_COUNT=4 UV_NO_SYNC=1 uv run python -u \
        Planning/stages/stage-41-black-litterman/artifacts/smoke_run.py <data lake> <out dir>

Two in-sample days (2021-06-07 and 2020-03-23), both prior modes. Inputs per day:
the stored risk-model snapshot, the market caps (`style_inputs`), the real Systematic pod
(deterministic, no LLM; IC seed = the Stage 22 research history), the recorded Global Macro
proposal (Stage 40 `smoke-final/summary.json`), and a **SYNTHETIC** Fundamental L/S `total`
view set (30 stocks chosen deterministically; not a forecast of anything). The lake is only
read: a fingerprint of its files before and after is recorded. Nothing is tuned; every setting
is the shipped config's. It is in-sample and not a performance claim.

Pre-registered checks (plan Task 8; any failure means STOP and ask the orchestrator):
  T1  stocks without any view: |mean of the fundamental_ls contribution| <= 0.005 and
      |corr(contribution, beta)| <= 0.3
  T2  |w_mkt' (fundamental_ls + systematic contributions)| <= 0.01
  T3  every mu finite and |mu| <= 0.5; contributions sum to mu within 1e-9; sigma_bl symmetric
      with min eigenvalue >= -1e-12 trace; (run 1 wording: the sector-relative rows sum to 0)
      RESTATED for run 2 (plan v2.1, D10): the sector part s_i = p_i + b_i w_mkt of each
      sector_relative row sums to 0 (<= 1e-12), and every total and sector_relative row has
      |w' Sigma p| <= 1e-12 (w' Sigma w).

Added after run 1 (D10), pre-registered before run 2:
  S1  (exact) stock pods only (fundamental_ls + systematic, no macro), and each of them alone:
      |w' (mu_BL - pi)| <= 1e-10, both days, both modes
  S2  fundamental_ls only: |corr(mu_BL - pi, beta)| over the stocks without a fundamental view
      <= 0.3
  S3  (report only) the market move w' (mu_BL - pi) with macro alone, with all pods, and the
      difference; for fundamental_ls alone the equal-weighted and cap-weighted no-view means
      and the zero-sum identity sum_viewed w dmu = - sum_noview w dmu

Judgement (plan v2.1): only T1's mean failing (T1 corr, T2, T3, S1, S2 all passing on every
run) = T1 "FAILED as pre-registered (plan error; D10)", not blocking; any other failure = stop.
"""

import hashlib
import json
import os
import sys
import time
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from atlas.agents.pods import PodContext, systematic_factory
from atlas.agents.pods.base import proposal_id_for
from atlas.core.calendar import TradingCalendar
from atlas.core.config import AtlasConfig, load_config
from atlas.core.logging import configure_logging
from atlas.core.storage import Lake
from atlas.core.types import PodProposal, View
from atlas.data.view import DataView
from atlas.portfolio import BLResult, expected_returns, market_weights, sectors_of
from atlas.quant.risk_model.etf_mapping import extend_model  # noqa: F401  (only if an ETF is missing)
from atlas.quant.risk_model.loader import style_inputs
from atlas.quant.risk_model.store import RiskModelStore

REPO = Path(__file__).resolve().parents[4]
MACRO = REPO / "Planning/stages/stage-40-macro-event-pods/artifacts/smoke-final/summary.json"
SEED = REPO / "Planning/stages/stage-22-systematic-alpha/artifacts/research-respec/ic_history_h21.csv"
DAYS = (date(2021, 6, 7), date(2020, 3, 23))
T1_MEAN, T1_CORR, T2_MOVE, T3_MU, T3_SUM = 0.005, 0.3, 0.01, 0.5, 1e-9
T3_ROW, S1_MOVE, S2_CORR = 1e-12, 1e-10, 0.3  # T3 rows (D10), S1 and S2 (added after run 1)


def fingerprint(root: Path) -> str:
    """A digest of every file's relative path, size and mtime under `root`."""
    h = hashlib.sha256()
    count = 0
    for dirpath, dirnames, files in os.walk(root):
        dirnames.sort()
        for f in sorted(files):
            p = Path(dirpath) / f
            st = p.stat()
            h.update(f"{p.relative_to(root)}|{st.st_size}|{st.st_mtime_ns}\n".encode())
            count += 1
    return f"{h.hexdigest()[:16]} ({count} files)"


def cfg_for(lake_path: Path, prior: str) -> AtlasConfig:
    return load_config(
        "dev",
        overrides={
            "data": {"lake_path": str(lake_path)},
            "portfolio": {"black_litterman": {"prior": prior}},
        },
    )


def macro_proposal(day: date) -> PodProposal:
    rec = json.loads(MACRO.read_text())["macro"][day.isoformat()]
    views = tuple(
        View(
            ticker=v["ticker"],
            exp_return=v["exp_return"],
            confidence=v["confidence"],
            horizon_days=v["horizon_days"],
        )
        for v in rec["views"]
    )
    return PodProposal(
        id=proposal_id_for("global_macro", day),
        pod="global_macro",
        as_of=day,
        views=views,
        rationale="recorded Stage 40 smoke proposal",
    )


def synthetic_fundamental(model: Any, market: Any, day: date) -> PodProposal:
    """SYNTHETIC: 30 stocks (the 3 largest per-listing caps in each of 10 sectors, sectors in
    name order among those with >= 3 stocks); 20 long (+15%..+45%) and 10 short (-10%..-35%)."""
    sectors = sectors_of(model, [s for s in model.symbols if s not in set(model.etfs)])
    classes = market.classes.reindex(sectors.index).fillna(1).clip(lower=1)
    cap = (market.caps.reindex(sectors.index) / classes).dropna()
    cap = cap[cap > 0]
    picked: list[str] = []
    by_sector = {sec: cap[sectors.reindex(cap.index) == sec] for sec in sorted(set(sectors.dropna()))}
    for sec, caps in by_sector.items():
        if len(picked) >= 30:
            break
        if len(caps) >= 3:
            picked.extend(caps.sort_values(ascending=False, kind="stable").index[:3])
    picked = picked[:30]
    assert len(picked) == 30, f"only {len(picked)} names picked"
    longs, shorts = picked[:20], picked[20:]
    q = list(np.linspace(0.15, 0.45, 20)) + list(np.linspace(-0.10, -0.35, 10))
    c = list(np.linspace(0.4, 0.8, 20)) + list(np.linspace(0.4, 0.8, 10))
    views = tuple(
        View(ticker=t, exp_return=float(qq), confidence=float(cc), horizon_days=63)
        for t, qq, cc in zip(longs + shorts, q, c, strict=True)
    )
    return PodProposal(
        id=proposal_id_for("fundamental_ls", day),
        pod="fundamental_ls",
        as_of=day,
        views=views,
        rationale="SYNTHETIC total-basis view set for the Stage 41 smoke run (not a forecast)",
    )


def systematic_proposal(lake: Lake, config: AtlasConfig, day: date) -> tuple[PodProposal, dict]:
    seed = pd.read_csv(SEED, index_col="date", parse_dates=["date"])
    seed.index.name = None
    pod = systematic_factory(ic_seed=seed)("systematic", config.pods["systematic"], config)
    view = DataView(lake, day, config)
    report = pod.propose_report(PodContext(view, run_id=f"stage41-smoke-{day}"))
    diag = pod.diagnostics()
    ic = diag.get("ic", {})
    info = {
        "longs": len(diag.get("longs", [])),
        "shorts": len(diag.get("shorts", [])),
        "ic_source": ic.get("source"),
        "ic_reliability": ic.get("reliability"),
        "ic_used": ic.get("used"),
        "clips": len(report.clips),
    }
    return report.proposal, info


def analyse(res: BLResult, model: Any, prior: str) -> dict[str, Any]:
    stocks = [s for s in res.symbols if s not in set(model.etfs)]
    viewed = {v.ticker for v in res.views}
    no_view = [s for s in stocks if s not in viewed]
    contrib = res.expected.source_contributions
    mu = res.expected.mu
    pods = sorted({k for c in contrib.values() for k in c} - {"prior", "momentum", "clip"})

    def term(source: str) -> pd.Series:
        return pd.Series({s: contrib[s].get(source, 0.0) for s in res.symbols})

    w = res.w_mkt
    beta = res.beta
    out: dict[str, Any] = {
        "prior": prior,
        "names": len(res.symbols),
        "stocks": len(stocks),
        "views_placed": len(res.views),
        "dropped": pd.Series([d.reason for d in res.dropped]).value_counts().to_dict()
        if res.dropped
        else {},
        "capped": len(res.capped),
        "clipped_views": len(res.clipped_views),
        "clipped_names": len(res.clipped_names),
        "delta": res.delta,
        "premium": res.premium,
        "no_view_stocks": len(no_view),
        "prior_only": res.prior_only,
        "counts": {p: dict(c) for p, c in res.counts.items()},
    }
    # share of sum |mu - prior| by pod
    dev = {p: float(term(p).abs().sum()) for p in pods}
    total = sum(dev.values()) or 1.0
    out["share_of_abs_deviation"] = {p: v / total for p, v in dev.items()}
    # realised fraction by pod
    frac: dict[str, list[float]] = {}
    for j, x in enumerate(res.views):
        p = res.pick.iloc[j].to_numpy()
        denom = x.q_effective - x.prior_value
        if abs(denom) > 1e-12:
            frac.setdefault(x.pod, []).append(
                float((p @ (res.mu_bl.to_numpy() - res.prior.to_numpy())) / denom)
            )
    out["realised_fraction"] = {
        p: {k: float(v) for k, v in pd.Series(f).describe().items()} for p, f in frac.items()
    }
    # macro implied market move, tilt implied market return
    if w is not None:
        wv = w.to_numpy()
        out["macro_implied_market_move"] = float(wv @ term("global_macro").reindex(res.symbols).to_numpy())
        out["tilt_implied_market_return"] = float(wv @ res.tilt.to_numpy())
        out["market_move_all_views"] = float(wv @ (res.mu_bl - res.prior).to_numpy())
    # sector-relative: per-sector sum of Q vs realised P mu
    sysrows = [j for j, x in enumerate(res.views) if x.pod == "systematic"]
    if sysrows:
        sec = sectors_of(model, [s for s in res.symbols if s not in set(model.etfs)])
        per: dict[str, dict[str, float]] = {}
        agree = 0
        n_pair = 0
        for sector in sorted(set(sec.dropna())):
            js = [j for j in sysrows if sec.get(res.views[j].ticker) == sector]
            if not js:
                continue
            qs = [res.views[j].q_placed for j in js]
            pmu = [float(res.pick.iloc[j].to_numpy() @ res.mu_bl.to_numpy()) for j in js]
            per[sector] = {"n": len(js), "sum_q": float(sum(qs)), "sum_p_mu": float(sum(pmu))}
            q_a, m_a = np.array(qs), np.array(pmu)
            if len(js) >= 2 and np.std(q_a) > 0 and np.std(m_a) > 0:
                n_pair += 1
                agree += int(np.sign(np.corrcoef(q_a, m_a)[0, 1]) > 0)
        out["systematic_by_sector"] = per
        out["systematic_sectors_with_positive_rank_agreement"] = f"{agree}/{n_pair}"
        sums = np.abs(res.pick.iloc[sysrows].sum(axis=1).to_numpy())
        out["systematic_full_row_sum_max"] = float(sums.max())  # = |b|, not 0 since D10
        assert w is not None
        parts = [
            res.pick.iloc[j].to_numpy() + res.views[j].beta * w.to_numpy() for j in sysrows
        ]  # the sector part s_i
        out["systematic_row_sum_max"] = float(max(abs(x.sum()) for x in parts))
    # T3 (D10): |w' Sigma p| <= 1e-12 (w' Sigma w) for every total and sector_relative row
    if w is not None:
        sigma_pure = res.sigma_bl.to_numpy() - res.cov_mean.to_numpy()
        wv = w.to_numpy()
        denom = float(wv @ sigma_pure @ wv)
        rel = [
            abs(float(wv @ sigma_pure @ res.pick.iloc[j].to_numpy())) / denom
            for j, x in enumerate(res.views)
            if x.basis.value in ("total", "sector_relative")
        ]
        out["hedged_rows"] = len(rel)
        out["hedged_rows_w_sigma_p_rel_max"] = float(max(rel)) if rel else 0.0
    # spillover distribution for no-view stocks
    spill = pd.Series({s: mu[s] for s in no_view})
    out["spillover_no_view"] = {k: float(v) for k, v in spill.describe().items()} if len(spill) else {}
    # T1
    fl = term("fundamental_ls").reindex(no_view)
    t1_mean = float(fl.mean()) if len(fl) else 0.0
    t1_corr = float(np.corrcoef(fl, beta.reindex(no_view))[0, 1]) if beta is not None and len(fl) > 2 else float("nan")
    out["T1"] = {
        "mean": t1_mean,
        "corr_beta": t1_corr,
        "mean_ok": bool(abs(t1_mean) <= T1_MEAN),
        "corr_ok": bool(np.isnan(t1_corr) or abs(t1_corr) <= T1_CORR),
    }
    out["T1"]["ok"] = bool(out["T1"]["mean_ok"] and out["T1"]["corr_ok"])
    # T2
    move = float(w.to_numpy() @ (term("fundamental_ls") + term("systematic")).to_numpy()) if w is not None else float("nan")
    out["T2"] = {"move": move, "ok": bool(abs(move) <= T2_MOVE)}
    # T3
    sum_err = max(abs(float(np.sum(list(contrib[s].values()))) - mu[s]) for s in res.symbols)
    sig = res.sigma_bl.to_numpy()
    out["T3"] = {
        "all_finite": bool(np.isfinite(list(mu.values())).all()),
        "max_abs_mu": float(max(abs(m) for m in mu.values())),
        "max_sum_error": float(sum_err),
        "sigma_bl_symmetric": bool(np.array_equal(sig, sig.T)),
        "min_eig_over_trace": float(np.linalg.eigvalsh(sig).min() / np.trace(sig)),
        "sector_rows_sum_max": out.get("systematic_row_sum_max", 0.0),
        "hedged_rows_w_sigma_p_rel_max": out.get("hedged_rows_w_sigma_p_rel_max", 0.0),
    }
    t3 = out["T3"]
    t3["ok"] = bool(
        t3["all_finite"]
        and t3["max_abs_mu"] <= T3_MU + 1e-15
        and t3["max_sum_error"] <= T3_SUM
        and t3["sigma_bl_symmetric"]
        and t3["min_eig_over_trace"] >= -1e-12
        and t3["sector_rows_sum_max"] <= T3_ROW
        and t3["hedged_rows_w_sigma_p_rel_max"] <= T3_ROW
    )
    return out


def added_after_run1(
    props: dict[str, PodProposal], model: Any, market: Any, cfg: AtlasConfig, cal: Any, day: date
) -> dict[str, Any]:
    """S1, S2, S3 (added after run 1, D10), for one day and one prior mode."""

    def run_(names: list[str]) -> BLResult:
        return expected_returns(
            [props[n] for n in names],
            model,
            as_of=day,
            universe=list(model.symbols),
            market=market,
            config=cfg,
            calendar=cal,
        )

    out: dict[str, Any] = {}
    wm, _ = market_weights(market, list(model.symbols), model.etfs)  # the market, any mode
    s1: dict[str, float] = {}
    results: dict[str, BLResult] = {}
    for label, names in (
        ("stock_pods", ["fundamental_ls", "systematic"]),
        ("fundamental_ls", ["fundamental_ls"]),
        ("systematic", ["systematic"]),
        ("macro", ["global_macro"]),
        ("all_pods", ["fundamental_ls", "global_macro", "systematic"]),
    ):
        r = run_(names)
        results[label] = r
        assert list(r.symbols) == list(wm.index)
        s1[label] = float(wm.to_numpy() @ (r.mu_bl - r.prior).to_numpy())
    out["S1"] = {
        k: s1[k] for k in ("stock_pods", "fundamental_ls", "systematic")
    } | {"ok": bool(all(abs(s1[k]) <= S1_MOVE for k in ("stock_pods", "fundamental_ls", "systematic")))}
    # S2: fundamental_ls only, corr(mu - pi, beta) over the stocks without a fundamental view
    fl = results["fundamental_ls"]
    assert fl.beta is not None
    stocks = [x for x in fl.symbols if x not in set(model.etfs)]
    viewed = {x.ticker for x in fl.views}
    noview = [x for x in stocks if x not in viewed]
    d = fl.mu_bl - fl.prior
    corr = float(np.corrcoef(d[noview], fl.beta[noview])[0, 1])
    out["S2"] = {"corr_beta": corr, "n_noview": len(noview), "ok": bool(abs(corr) <= S2_CORR)}
    # S3: report only
    w = wm
    wd = (w * d).reindex(stocks)
    out["S3"] = {
        "market_move_macro_alone": s1["macro"],
        "market_move_all_pods": s1["all_pods"],
        "difference_all_minus_macro": s1["all_pods"] - s1["macro"],
        "fundamental_ls_noview_mean_equal_weighted": float(d[noview].mean()),
        "fundamental_ls_noview_mean_cap_weighted": float(wd[noview].sum() / w[noview].sum()),
        "fundamental_ls_viewed_sum_w_dmu": float(wd[sorted(viewed & set(stocks))].sum()),
        "fundamental_ls_noview_sum_w_dmu": float(wd[noview].sum()),
        "fundamental_ls_zero_sum_residual": float(wd.sum()),
        "fundamental_ls_viewed_cap_share": float(w[sorted(viewed & set(stocks))].sum()),
    }
    return out


def main(lake_path: Path, out: Path) -> int:
    t0 = time.time()
    out.mkdir(parents=True, exist_ok=True)
    configure_logging(level="WARNING", log_file=out / "run.log", console_level="WARNING")
    before = fingerprint(lake_path)
    summary: dict[str, Any] = {"lake_fingerprint_before": before, "days": {}}
    all_ok = True
    failures: list[str] = []
    for day in DAYS:
        cfg0 = cfg_for(lake_path, "zero_alpha")
        assert day <= cfg0.backtest.in_sample_end, "the smoke run is in-sample only"
        lake = Lake(lake_path)
        cal = TradingCalendar(config=cfg0.calendar)
        model = RiskModelStore(lake, cfg0).read_snapshot(day)
        assert model is not None, f"no risk-model snapshot for {day}"
        assert model.as_of < day
        view = DataView(lake, day, cfg0)
        market = style_inputs(view)
        rec: dict[str, Any] = {
            "model_as_of": model.as_of.isoformat(),
            "model_age_sessions": len(cal.sessions(model.as_of, day)) - 1,
            "model_symbols": len(model.symbols),
            "model_etfs": len(model.etfs),
            "market_data_date": market.data_date.isoformat(),
        }
        t1 = time.time()
        sysp, sys_info = systematic_proposal(lake, cfg0, day)
        rec["systematic"] = sys_info | {"views": len(sysp.views), "pod_s": round(time.time() - t1, 1)}
        macro = macro_proposal(day)
        fund = synthetic_fundamental(model, market, day)
        missing = sorted({v.ticker for v in macro.views if v.ticker not in set(model.symbols)})
        rec["macro_tickers_missing_from_model"] = missing
        rec["fundamental_synthetic_names"] = len(fund.views)
        proposals = [fund, macro, sysp]
        rec["modes"] = {}
        for prior in ("zero_alpha", "equilibrium"):
            cfg = cfg_for(lake_path, prior)
            t2 = time.time()
            res = expected_returns(
                proposals,
                model,
                as_of=day,
                universe=list(model.symbols),
                market=market,
                config=cfg,
                calendar=cal,
            )
            a = analyse(res, model, prior)
            a["seconds"] = round(time.time() - t2, 2)
            a["added_after_run1_D10"] = added_after_run1(
                {"fundamental_ls": fund, "global_macro": macro, "systematic": sysp},
                model,
                market,
                cfg,
                cal,
                day,
            )
            extra = a["added_after_run1_D10"]
            rec["modes"][prior] = a
            all_ok &= bool(a["T1"]["ok"] and a["T2"]["ok"] and a["T3"]["ok"])
            fails = {
                "T1_mean": not a["T1"]["mean_ok"],
                "T1_corr": not a["T1"]["corr_ok"],
                "T2": not a["T2"]["ok"],
                "T3": not a["T3"]["ok"],
                "S1": not extra["S1"]["ok"],
                "S2": not extra["S2"]["ok"],
            }
            for name, failed in fails.items():
                if failed:
                    failures.append(f"{day.isoformat()} {prior} {name}")
        summary["days"][day.isoformat()] = rec
    summary["lake_fingerprint_after"] = fingerprint(lake_path)
    summary["lake_unchanged"] = summary["lake_fingerprint_after"] == before
    summary["all_pre_registered_checks_ok"] = bool(all_ok and not failures)
    summary["failures"] = failures
    only_t1_mean = bool(failures) and all(f.endswith(" T1_mean") for f in failures)
    summary["judgement"] = (
        "all pass"
        if not failures
        else "ONLY T1 mean failed: record as FAILED as pre-registered (plan error; D10), not blocking"
        if only_t1_mean
        else "OTHER FAILURE: stop and report"
    )
    summary["total_s"] = round(time.time() - t0, 1)
    text = json.dumps(summary, indent=2, default=str)
    (out / "summary.json").write_text(text + "\n")
    (out / "report.txt").write_text(
        "Stage 41 Task 8: Black-Litterman on the real lake (read only, in-sample, NOT a performance claim).\n"
        "The Fundamental L/S view set is SYNTHETIC.\n\n"
        + text
        + f"\nALL PRE-REGISTERED CHECKS {'OK' if not failures and summary['lake_unchanged'] else 'FAILED'}\n"
    )
    print(text, flush=True)
    return 0 if not failures and summary["lake_unchanged"] else 1


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]).expanduser(), Path(sys.argv[2])))
