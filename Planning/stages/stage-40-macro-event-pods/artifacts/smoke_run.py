"""Stage 40 Task 9 evidence: both new pods on the real lake (read only), in-sample only.

    set -a; DEEPSEEK_API_KEY=...; set +a   # exported from the main checkout's .env, never printed
    ATLAS__DATA__LAKE_PATH=~/Projects/atlas-capital/data \\
    ATLAS__DATA__SENTIMENT__LEXICON_FILE=~/Projects/atlas-capital/data/reference/lm_lexicon.csv \\
    MPLCONFIGDIR=$TMPDIR/mpl LOKY_MAX_CPU_COUNT=4 UV_NO_SYNC=1 uv run python -u \\
        Planning/stages/stage-40-macro-event-pods/artifacts/smoke_run.py STEP <out dir>

Steps:

- `probe` (no LLM, no key): the Event-Driven pod's `triggers` on the event day and the cost of
  its reads (`view.events` over the members, the `latest_reaction` reads) and the Global Macro
  pod's deterministic slate on its days (TSMOM trends, vols, hedge correlations), its PM on a
  scripted FakeLLM that answers NONE for every ETF. Writes `probe.json`.
- `live`: DeepSeek through the gateway (cache and cost ledger in memory, exported to
  `llm_cache.jsonl.gz`; `llm.budgets.daily_usd` = `HARD_STOP_USD`, the gateway refuses past it):
  1. **Global Macro** on `MACRO_DAYS`: the macro economist's outlook (deep), then the pod's PM
     (deep). Checks: no clip but `pod_rule`, `mandate_violations` empty, every view's horizon
     in the mandate, and the trend-conflict rule on every view (a view against a trend with
     |b| >= `strong_trend` has conviction >= `against_trend_min_conviction`; conviction =
     confidence / trust); hedge notes listed.
  2. **Event-Driven** on `EVENT_DAY`: the light research path (news, quant, technical analysts,
     quick tier) on the pre-event names and the PM (deep). Checks: target weights only, every
     |w| <= 1.5%, `mandate_violations` empty, every live trade's `exit_by` after the day.
  3. **Hard exits on the real lake**: the pod's book is filled at the proposal's weights, then
     the pod is advanced session by session (`triggers` and a draft each session) with a
     scripted PM (HOLD every live trade, SKIP every candidate: no model call) and no light path,
     until every trade opened on `EVENT_DAY` is closed or `FOLLOW_SESSIONS` sessions pass.
     Checks each session: a trade is live before its `exit_by` and gone at its `exit_by`
     decision; the proposal is inside the mandate.
  Writes `summary.json`, `report.txt` and the cache export under <out dir>.

Nothing is tuned: every setting is the shipped config's. Every day is before
`backtest.in_sample_end` (asserted).
"""

import gzip
import json
import os
import re
import sys
import time
from collections.abc import Mapping
from datetime import date
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
MACRO_DAYS = (date(2020, 3, 23), date(2021, 6, 7))
"""A stress week (Covid crash, strong trends everywhere) and a calm one."""
EVENT_DAY = date(2021, 4, 26)
"""The heart of the Q1 2021 earnings season: many pre-event and post-event names."""
FOLLOW_SESSIONS = 25
HARD_STOP_USD = 1.0
TOL = 1e-12


def _config(**llm: Any) -> Any:
    from atlas.core.config import load_config

    overrides: dict[str, Any] = {"data": {"lake_path": os.environ["ATLAS__DATA__LAKE_PATH"]}}
    if llm:
        overrides["llm"] = llm
    config = load_config("dev", overrides=overrides, config_dir=ROOT / "config")
    end = config.backtest.in_sample_end
    assert all(d <= end for d in (*MACRO_DAYS, EVENT_DAY)), "out-of-sample day"
    return config


def _session(cal: Any, day: date) -> date:
    return day if cal.is_session(day) else cal.next_session(day)


_LINE = re.compile(r"^- ([A-Z][A-Z0-9.]*) \((live trade|pre-event|post-event)\)", re.M)
_ETF = re.compile(r"\[E:trend:([A-Z][A-Z0-9.]*)\]")


def _hold_and_skip(request: Any) -> Any:
    """Scripted Event PM: HOLD every live trade, SKIP every candidate (no model call)."""
    from atlas.agents.pods.event_driven import EventAction, EventDecision, EventDraft

    decisions = []
    for symbol, kind in _LINE.findall(request.messages[1].content):
        action = EventAction.HOLD if kind == "live trade" else EventAction.SKIP
        decisions.append(
            EventDecision(
                ticker=symbol,
                action=action,
                conviction=0.0,
                reason="Scripted follow-through: no new trade.",
                evidence_ids=(f"event:{symbol}",),
            )
        )
    return EventDraft(decisions=tuple(decisions), rationale="Scripted [E:pod:pnl].")


def _checks(pod: Any, report: Any, view: Any) -> list[str]:
    from atlas.agents.pods.base import PodContext
    from atlas.agents.pods.mandate import MandateRule, mandate_violations

    problems = [
        f"clip {c.rule.value} {c.ticker}: {c.detail}"
        for c in report.clips
        if c.rule is not MandateRule.POD_RULE
    ]
    problems += list(
        mandate_violations(
            report.proposal,
            pod.mandate,
            universe=pod.universe_members(PodContext(view)),
            book=pod.book_on(view.day),
        )
    )
    return problems


def _trend_rule(pod: Any, report: Any) -> list[str]:
    """The trend-conflict rule on every view of a Global Macro proposal."""
    cfg = pod.settings
    items = report.details["items"]
    trust = report.details["trust"]
    problems = []
    for v in report.proposal.views:
        blend = items.get(v.ticker, {}).get("blend")
        side = 1 if v.exp_return > 0 else -1
        conviction = v.confidence / trust
        if blend is not None and abs(blend) >= cfg.strong_trend - TOL and side * blend < 0:
            if conviction < cfg.against_trend_min_conviction - 1e-9:
                problems.append(f"{v.ticker}: conviction {conviction:.3f} against b={blend:+.2f}")
        m = pod.mandate
        if not m.min_horizon_days <= v.horizon_days <= m.max_horizon_days:
            problems.append(f"{v.ticker}: horizon {v.horizon_days}")
    return problems


def _macro_summary(report: Any) -> dict[str, Any]:
    p = report.proposal
    return {
        "pm_status": report.details["pm_status"],
        "pm_error": report.details["pm_error"],
        "regime": report.details["regime"],
        "eligible": len(report.details["items"]),
        "ineligible": report.details["ineligible"],
        "strong_trends": sorted(
            t for t, i in report.details["items"].items()
            if i["blend"] is not None and abs(i["blend"]) >= 0.5
        ),
        "views": [
            {"ticker": v.ticker, "exp_return": round(v.exp_return, 4),
             "confidence": round(v.confidence, 3), "horizon_days": v.horizon_days}
            for v in p.views
        ],
        "exits": list(p.exits),
        "hedges": report.details.get("hedges", {}),
        "against_trend": report.details.get("against_trend", {}),
        "clips": [f"{c.rule.value} {c.ticker}: {c.detail}" for c in report.clips],
        "rationale": p.rationale,
    }  # fmt: skip


def _macro_pod(gateway: Any, config: Any, traces: Any) -> Any:
    from atlas.agents.pods import global_macro_factory

    return global_macro_factory(gateway, traces=traces)("global_macro", config.pods["global_macro"], config)


def probe(out: Path) -> None:
    from atlas.agents.pods import PodContext
    from atlas.agents.pods.event_driven import EventDrivenPod, EventPM
    from atlas.agents.pods.global_macro import MacroAction, MacroDecision, MacroDraft
    from atlas.agents.trace import TraceStore
    from atlas.core.calendar import TradingCalendar
    from atlas.core.storage import Lake
    from atlas.data.view import DataView
    from atlas.llm import FakeLLM, LLMGateway
    from atlas.quant.alpha.pead import latest_reaction

    config = _config(cache={"mode": "off"})
    lake = Lake(Path(config.data.lake_path))
    cal = TradingCalendar(config=config.calendar)
    result: dict[str, Any] = {}

    def none_for_all(request: Any) -> MacroDraft:
        tickers = _ETF.findall(request.messages[1].content)
        return MacroDraft(
            decisions=tuple(
                MacroDecision(etf=t, action=MacroAction.NONE, conviction=0.0, hedge=False,
                              reason="Probe.", evidence_ids=(f"trend:{t}",))
                for t in dict.fromkeys(tickers)
            ),
            rationale="Probe [E:pod:pnl].",
        )  # fmt: skip

    for d in MACRO_DAYS:
        day = _session(cal, d)
        t0 = time.time()
        view = DataView(lake, day, config)
        fake = FakeLLM({"global_macro_pm": none_for_all})
        pod = _macro_pod(LLMGateway(fake, config), config, TraceStore())
        report = pod.propose_report(PodContext(view, run_id="stage40-probe"))
        result[f"macro {day}"] = {"seconds": round(time.time() - t0, 1), **_macro_summary(report)}
        print(f"[probe macro {day}] {time.time() - t0:.0f}s {result[f'macro {day}']['pm_status']}", flush=True)

    day = _session(cal, EVENT_DAY)
    view = DataView(lake, day, config)
    pod = EventDrivenPod(
        "event_driven", config.pods["event_driven"],
        EventPM(LLMGateway(FakeLLM({"event_driven_pm": _hold_and_skip}), config), config=config),
        pead=config.quant.alpha.pead,
    )  # fmt: skip
    members = sorted(view.universe(pod.universe))
    t0 = time.time()
    events = view.events(members, 40)
    t_events = time.time() - t0
    t0 = time.time()
    for s in members:
        try:
            latest_reaction(view, s)
        except Exception:  # noqa: BLE001 - timing only
            pass
    t_reactions = time.time() - t0
    t0 = time.time()
    triggers = pod.triggers(view)
    t_triggers = time.time() - t0
    t0 = time.time()
    report = pod.propose_report(PodContext(view, run_id="stage40-probe"))
    t_draft = time.time() - t0
    result[f"event {day}"] = {
        "members": len(members),
        "events_rows": len(events),
        "events_s": round(t_events, 1),
        "latest_reaction_reads_s": round(t_reactions, 1),
        "triggers_s": round(t_triggers, 1),
        "draft_s": round(t_draft, 1),
        "triggers": list(triggers),
        "post_candidates": report.details["post_candidates"],
        "pre_candidates": report.details["pre_candidates"],
        "problems": _checks(pod, report, view),
    }
    print(json.dumps(result[f"event {day}"], indent=2), flush=True)
    out.mkdir(parents=True, exist_ok=True)
    (out / "probe.json").write_text(json.dumps(result, indent=2, default=str) + "\n")


def live(out: Path) -> None:
    from atlas.agents.context import AgentContext
    from atlas.agents.pods import EventDrivenPod, EventPM, PodBook, PodContext, event_driven_factory
    from atlas.agents.research.macro import MacroEconomist
    from atlas.agents.trace import TraceStore
    from atlas.core.calendar import TradingCalendar
    from atlas.core.storage import Lake
    from atlas.data.view import DataView
    from atlas.llm import FakeLLM, LLMGateway, build_gateway
    from atlas.llm.cache import write_export
    from atlas.orchestration.light_research import build_light_research_graph, light_research_team
    from atlas.quant.regime.loader import regime_at

    lexicon = os.environ.get("ATLAS__DATA__SENTIMENT__LEXICON_FILE")
    if not lexicon or not Path(lexicon).is_file():
        raise SystemExit("set ATLAS__DATA__SENTIMENT__LEXICON_FILE to the full lexicon")
    config = _config(cache={"mode": "read_write"}, budgets={"daily_usd": HARD_STOP_USD})
    lake = Lake(Path(config.data.lake_path))
    cal = TradingCalendar(config=config.calendar)
    gateway = build_gateway(config)  # no lake: cache and ledger in memory, the main lake untouched
    traces = TraceStore()
    summary: dict[str, Any] = {"macro": {}, "event": {}, "problems": []}
    out.mkdir(parents=True, exist_ok=True)

    def spent(agent: str | None = None) -> float:
        return sum(t.cost_usd for t in traces.traces(agent))

    # 1. Global Macro
    macro_pod = _macro_pod(gateway, config, traces)
    economist = MacroEconomist(gateway, config=config, traces=traces)
    for d in MACRO_DAYS:
        day = _session(cal, d)
        t0 = time.time()
        view = DataView(lake, day, config)
        regime = regime_at(view)
        outlook = economist.run(AgentContext(view, run_id=f"stage40-smoke-{day}", inputs={"regime": regime}))
        t_outlook = time.time() - t0
        report = macro_pod.propose_report(
            PodContext(view, run_id=f"stage40-smoke-{day}", outlook=outlook, regime=regime)
        )
        problems = _checks(macro_pod, report, view) + _trend_rule(macro_pod, report)
        summary["problems"] += [f"macro {day}: {p}" for p in problems]
        summary["macro"][day.isoformat()] = {
            "outlook_low_quality": outlook.low_quality,
            "outlook_views": len(outlook.output.asset_views),
            "outlook_s": round(t_outlook, 1),
            "total_s": round(time.time() - t0, 1),
            **_macro_summary(report),
            "problems": problems,
        }
        print(f"[macro {day}] {time.time() - t0:.0f}s views {len(report.proposal.views)} "
              f"problems {problems} spend {spent():.4f}", flush=True)  # fmt: skip

    # 2. Event-Driven, live
    day = _session(cal, EVENT_DAY)
    team = light_research_team(lake, gateway, config=config, traces=traces)
    light = build_light_research_graph(team, max_concurrency=4)
    pod = event_driven_factory(gateway, light=light, traces=traces)(
        "event_driven", config.pods["event_driven"], config
    )
    assert isinstance(pod, EventDrivenPod)
    t0 = time.time()
    view = DataView(lake, day, config)
    triggers = pod.triggers(view)
    t_triggers = time.time() - t0
    report = pod.propose_report(PodContext(view, run_id=f"stage40-smoke-{day}"))
    t_draft = time.time() - t0 - t_triggers
    weights = dict(report.proposal.target_weights or {})
    problems = _checks(pod, report, view)
    problems += [f"{t}: |w| {w}" for t, w in weights.items() if abs(w) > 0.015 + TOL]
    problems += [f"views sent: {len(report.proposal.views)}"] if report.proposal.views else []
    live_trades = report.details["live"]
    problems += [f"{t['symbol']}: exit_by {t['exit_by']}" for t in live_trades if t["exit_by"] <= day.isoformat()]
    summary["problems"] += [f"event {day}: {p}" for p in problems]
    summary["event"]["decision"] = {
        "day": day.isoformat(),
        "triggers": list(triggers),
        "triggers_s": round(t_triggers, 1),
        "draft_s": round(t_draft, 1),
        "pm_status": report.details["pm_status"],
        "pm_error": report.details["pm_error"],
        "pre_candidates": report.details["pre_candidates"],
        "post_candidates": report.details["post_candidates"],
        "research_failed": report.details["research_failed"],
        "research": report.details["research"],
        "opened": report.details["opened"],
        "live": live_trades,
        "weights": weights,
        "gross": report.details["gross"],
        "clips": [f"{c.rule.value} {c.ticker}: {c.detail}" for c in report.clips],
        "rationale": report.proposal.rationale,
        "problems": problems,
    }
    print(f"[event {day}] triggers {t_triggers:.0f}s draft {t_draft:.0f}s opened {report.details['opened']} "
          f"problems {problems} spend {spent():.4f}", flush=True)  # fmt: skip
    cost = {"total_usd": spent(), "by_agent": {}}
    for t in traces.traces():
        cost["by_agent"].setdefault(t.agent, {"runs": 0, "usd": 0.0})
        cost["by_agent"][t.agent]["runs"] += 1
        cost["by_agent"][t.agent]["usd"] += t.cost_usd
    summary["cost"] = cost
    entries = list(gateway.cache.entries()) if gateway.cache else []
    cache_file = out / "llm_cache.jsonl"
    summary["cache_entries"] = write_export(entries, cache_file)
    with cache_file.open("rb") as raw, gzip.open(f"{cache_file}.gz", "wb", compresslevel=9) as packed:
        packed.write(raw.read())
    cache_file.unlink()

    # 3. Hard exits, session by session (scripted PM: no model call)
    scripted = EventDrivenPod(
        "event_driven", config.pods["event_driven"],
        EventPM(LLMGateway(FakeLLM({"event_driven_pm": _hold_and_skip}), config), config=config),
        pead=config.quant.alpha.pead, event_book=pod.event_book,
    )  # fmt: skip
    scripted.set_book(PodBook("event_driven", day, weights))
    exit_by = {t["symbol"]: date.fromisoformat(t["exit_by"]) for t in live_trades}
    sessions = []
    d = day
    for _ in range(FOLLOW_SESSIONS):
        if not exit_by or all(s not in (scripted.event_book.trades if scripted.event_book else {}) for s in exit_by):
            break
        d = cal.next_session(d)
        t0 = time.time()
        view = DataView(lake, d, config)
        trig = scripted.triggers(view)
        rep = scripted.propose_report(PodContext(view, run_id=f"stage40-smoke-follow-{d}"))
        held = set(scripted.event_book.trades) if scripted.event_book else set()
        probs = _checks(scripted, rep, view)
        for s, x in exit_by.items():
            if d < x and s not in held and s not in rep.details["closed"]:
                pass  # closed earlier on a forced exit: reported below
            if d < x and s in rep.details["closed"]:
                probs.append(f"{s} closed on {d} before its exit_by {x}: {rep.details['closed'][s]}")
            if d >= x and s in held:
                probs.append(f"{s} still live on {d}, exit_by {x}")
        w = dict(rep.proposal.target_weights or {})
        scripted.set_book(PodBook("event_driven", d, w))
        sessions.append({
            "day": d.isoformat(), "seconds": round(time.time() - t0, 1), "triggers": list(trig),
            "closed": rep.details["closed"], "live": sorted(held & set(exit_by)),
            "new_candidates": len(rep.details["pre_candidates"]) + len(rep.details["post_candidates"]),
            "gross": rep.details["gross"], "problems": probs,
        })  # fmt: skip
        summary["problems"] += [f"follow {d}: {p}" for p in probs]
        print(f"[follow {d}] {time.time() - t0:.0f}s closed {rep.details['closed']} problems {probs}", flush=True)
    summary["event"]["follow"] = sessions
    summary["event"]["exit_by"] = {s: x.isoformat() for s, x in exit_by.items()}
    summary["event"]["unclosed"] = sorted(
        s for s in exit_by if scripted.event_book and s in scripted.event_book.trades
    )
    summary["result"] = "ALL CHECKS OK" if not summary["problems"] and not summary["event"]["unclosed"] else "PROBLEMS"
    (out / "summary.json").write_text(json.dumps(summary, indent=2, default=str) + "\n")
    print(summary["result"], f"spend USD {spent():.4f}", flush=True)


def _main(argv: Mapping[int, str]) -> None:
    step, out = argv[1], Path(argv[2])
    {"probe": probe, "live": live}[step](out)


if __name__ == "__main__":
    _main(dict(enumerate(sys.argv)))
