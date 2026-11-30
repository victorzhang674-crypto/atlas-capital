"""Build the Stage 33 recorded fixture: the macro economist's run as of 2020-03-16.

2020-03-16 is the Monday after the Fed's Sunday cut to zero (2020-03-15, 17:00 New York) in the
COVID crash. Pre-registered in plan.md D15 before anything was recorded: "low risk appetite"
means `risk_appetite <= 0.3`.

Run from the worktree root with the worktree's venv, one step at a time:

    uv run python Planning/stages/stage-33-macro-economist/artifacts/record_fixture.py STEP

Steps (each prints what it did; the main lake is only read):

- `regime`  `regime_at` on the main lake for the day -> the fixture's `regime.json` (its
            inputs, every member's prices since 2015 for breadth and the FRED vintages, are far
            too large for a fixture; the replay passes it as `inputs["regime"]`, as the fund
            graph does).
- `fixture` the rows the economist reads, known at the cutoff, into the fixture's `lake/`:
            `macro_observations` of the dashboard series observed since `MACRO_SINCE`
            (the 10-year z-scores, the YoY a year before them and the 12-month changes);
            `macro_series`, `macro_events` whole; `prices_daily` and `corporate_actions` of the
            macro ETFs since `PRICES_SINCE` (63-session returns, 21-session vol and the quality
            checks' windows); market-wide `news` (untagged, or tagged with a `data.news` market
            ETF) since `NEWS_SINCE` (the tool's longest lookback, 14 days, plus the 48 h
            de-duplication context); `instruments` and `index_membership` whole (the sectors of
            the S&P 500 members). `slice_lake` keeps only tagged news, so the news rows are
            chosen here with the reader's own rule.
- `compare` the prefetch on the main lake and on the fixture lake with the same regime, item
            by item, and the prompt's ETF and sector lists: they must be equal.
- `live`    the live run (DeepSeek, deep tier) on a scratch copy of the fixture lake with the
            cache in `read_write`; writes `run.json`, `expected_report.json`. Needs
            `DEEPSEEK_API_KEY` in the environment (never printed).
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

import pandas as pd

ROOT = Path(__file__).resolve().parents[4]
MAIN_LAKE = Path.home() / "Projects" / "atlas-capital" / "data"
WORK = Path(os.environ["TMPDIR"]) / "s33"
RUN_LAKE = WORK / "run-lake"
FIXTURE = ROOT / "tests" / "fixtures" / "recorded" / "stage-33-macro-2020-03-16"
DAY = date(2020, 3, 16)
MACRO_SINCE = date(2008, 1, 1)
"""Observations from here: the z-score window (10 years) plus the year a YoY needs, a month of
slack (`dashboard_span`: from 2009-02-13) and the 12-month change before the first of them."""
PRICES_SINCE = date(2019, 6, 1)
"""ETF bars from here: 64 sessions of returns and 22 of vol need about 3 months; the Stage 13
quality checks read further back (the `compare` step proves the window is enough)."""
NEWS_SINCE = date(2020, 2, 29)
"""Articles known from here: 14 days (`max_news_lookback_days`) plus 48 h of
de-duplication context before 2020-03-16 08:00 New York."""


def _config(lake: Path, **llm: object):  # noqa: ANN202
    from atlas.core.config import load_config

    overrides: dict[str, object] = {"data": {"lake_path": str(lake)}}
    if llm:
        overrides["llm"] = llm
    return load_config("dev", overrides=overrides, config_dir=ROOT / "config")


def _regime():  # noqa: ANN202
    from atlas.quant.regime import RegimeState

    return RegimeState.model_validate_json((FIXTURE / "regime.json").read_text())


def _etfs(config) -> list[str]:  # noqa: ANN001
    return list(config.data.universes[config.agents.macro.etf_universe].tickers)


def _cli(*args: str, lake: Path) -> None:
    env = dict(os.environ, ATLAS__DATA__LAKE_PATH=str(lake), COLUMNS="160", NO_COLOR="1")
    out = subprocess.run(["atlas", *args], env=env, cwd=ROOT, capture_output=True, text=True)
    print(out.stdout + out.stderr)
    if out.returncode != 0:
        sys.exit(out.returncode)


def regime() -> None:
    from atlas.core.storage import Lake
    from atlas.data.view import DataView
    from atlas.quant.regime import regime_at

    config = _config(MAIN_LAKE)
    started = time.monotonic()
    state = regime_at(DataView(Lake(MAIN_LAKE), DAY, config))
    FIXTURE.mkdir(parents=True, exist_ok=True)
    (FIXTURE / "regime.json").write_text(state.model_dump_json(indent=2) + "\n")
    print(f"regime_at in {time.monotonic() - started:.1f} s:")
    print(state.model_dump_json(indent=2))


def fixture() -> None:
    import atlas.data.universe  # noqa: F401
    import atlas.data.view  # noqa: F401  (importing the readers registers every table schema)
    from atlas.core.pit import AsOf
    from atlas.core.storage import Lake
    from atlas.data.slice import slice_lake
    from atlas.core.pit import pit_filter
    from atlas.core.storage import AVAILABLE_AT

    target = FIXTURE / "lake"
    if target.exists():
        shutil.rmtree(target)
    scratch = WORK / "parts"
    if scratch.exists():
        shutil.rmtree(scratch)
    config = _config(MAIN_LAKE)
    source = Lake(MAIN_LAKE)
    as_of = AsOf.for_session(DAY, config=config.calendar)
    cutoff = pd.Timestamp(as_of.cutoff)
    final = Lake(target, registry=source.registry)
    etfs = _etfs(config)
    series = sorted(config.agents.macro.dashboard)
    rows: dict[str, int] = {}
    since: dict[str, str | None] = {}
    parts = (
        ("macro", MACRO_SINCE, ("macro_observations",)),
        ("macro_static", None, ("macro_series", "macro_events")),
        ("prices", PRICES_SINCE, ("prices_daily", "corporate_actions")),
    )
    for name, start, tables in parts:
        started = time.monotonic()
        report = slice_lake(source, scratch / name, etfs, as_of, since=start, tables=list(tables))
        part = Lake(scratch / name, registry=source.registry)
        for table, n in report.rows.items():
            if not n:
                rows[table] = 0
                continue
            frame = part.read_table(table)
            if table == "macro_observations":
                frame = frame.loc[frame["series_id"].isin(series)].reset_index(drop=True)
            final.write_table(table, frame, mode="overwrite")
            rows[table] = len(frame)
            since[table] = start.isoformat() if start else None
        print(f"{name}: {report.rows} in {time.monotonic() - started:.1f} s")
    # `slice_lake` keeps only the given symbols' reference rows; the sector list needs every
    # S&P 500 member's instrument row and the membership history, so these two go in whole.
    for table in ("instruments", "index_membership"):
        frame = source.read_table(table)
        if AVAILABLE_AT in frame.columns:
            frame = pit_filter(frame, as_of).reset_index(drop=True)
        final.write_table(table, frame, mode="overwrite")
        rows[table] = len(frame)
        since[table] = None
    news = source.read_table(
        "news",
        filters=[
            ("available_at", ">=", pd.Timestamp(NEWS_SINCE, tz="UTC")),
            ("available_at", "<", cutoff),
        ],
    )
    market = set(config.data.news.market_symbols)
    wide = news["symbols"].map(lambda tags: not len(tags) or bool(market & set(tags)))
    news = news.loc[wide.astype(bool)].reset_index(drop=True)
    final.write_table("news", news, mode="overwrite")
    rows["news"] = len(news)
    since["news"] = NEWS_SINCE.isoformat()
    manifest = {
        "as_of": DAY.isoformat(),
        "cutoff": as_of.cutoff.isoformat(),
        "etfs": etfs,
        "dashboard_series": series,
        "since": since,
        "tables": rows,
        "news": "market-wide articles only (untagged, or tagged with a data.news market ETF)",
    }
    (target / "slice.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    for empty in ("raw", "cache", "runs"):
        sub = target / empty
        if sub.exists() and not any(sub.iterdir()):
            sub.rmdir()
    size = sum(p.stat().st_size for p in target.rglob("*") if p.is_file())
    print(f"fixture lake: {size / 1e6:.2f} MB; rows {rows}")


def compare() -> None:
    from atlas.agents.context import AgentContext
    from atlas.agents.research import MacroEconomist
    from atlas.agents.tools.macro_tools import prefetch
    from atlas.core.storage import Lake
    from atlas.data.view import DataView
    from atlas.llm import FakeLLM, LLMGateway

    state = _regime()
    sides, lists = {}, {}
    for name, root in (("main", MAIN_LAKE), ("fixture", FIXTURE / "lake")):
        config = _config(root)
        started = time.monotonic()
        view = DataView(Lake(root), DAY, config)
        sides[name] = {e.id: e for e in prefetch(view, state)}
        agent = MacroEconomist(LLMGateway(FakeLLM({}), config), config=config)
        inputs = agent.prompt_inputs(AgentContext(view, inputs={"regime": state}))
        lists[name] = {k: inputs[k] for k in ("etfs", "sectors", "stress_cap")}
        print(f"{name}: {len(sides[name])} items in {time.monotonic() - started:.1f} s; "
              f"blocked {sorted(view.blocked)}")  # fmt: skip
    main, fix = sides["main"], sides["fixture"]
    same = [i for i in main if i in fix and main[i] == fix[i]]
    print(f"equal items: {len(same)} of {len(set(main) | set(fix))}")
    print(f"prompt lists equal: {lists['main'] == lists['fixture']} {lists['fixture']}")
    for i in sorted(set(main) | set(fix)):
        if i in same:
            continue
        print(f"--- {i}")
        print(f"  main:    {main[i].text if i in main else '(absent)'}")
        print(f"  fixture: {fix[i].text if i in fix else '(absent)'}")
    for item in fix.values():
        print(f"\n[{item.id}] {item.as_of:%Y-%m-%d %H:%M}Z {item.text}")


def live() -> None:
    from atlas.agents.context import AgentContext
    from atlas.agents.research import MacroEconomist
    from atlas.agents.trace import TraceStore
    from atlas.core.storage import Lake
    from atlas.data.view import DataView
    from atlas.llm import build_gateway

    if RUN_LAKE.exists():
        shutil.rmtree(RUN_LAKE)
    shutil.copytree(FIXTURE / "lake", RUN_LAKE)
    config = _config(RUN_LAKE, cache={"mode": "read_write"})
    lake = Lake(RUN_LAKE)
    agent = MacroEconomist(build_gateway(config, lake=lake), config=config, traces=TraceStore())
    view = DataView(lake, DAY, config)
    started = time.monotonic()
    out = agent.run(AgentContext(view, inputs={"regime": _regime()}))
    trace = out.trace
    run = {
        "as_of": DAY.isoformat(),
        "recorded_on": date.today().isoformat(),
        "provider": config.llm.provider,
        "model": config.llm.tiers.deep,
        "prompt_version": agent.prompt_version,
        "status": trace.status,
        "llm_calls": trace.llm_calls,
        "tool_calls": [c.name for c in trace.tool_calls],
        "evidence_items": len(trace.evidence_ids),
        "cited": list(trace.cited_ids),
        "problems": list(out.problems),
        "risk_appetite": out.output.risk_appetite,
        "pre_registered": "low risk appetite means risk_appetite <= 0.3 (plan.md D15)",
        "usage": trace.usage.model_dump(mode="json"),
        "cost_usd": trace.cost_usd,
        "seconds": round(time.monotonic() - started, 1),
    }
    (FIXTURE / "run.json").write_text(json.dumps(run, indent=2) + "\n")
    (FIXTURE / "expected_report.json").write_text(out.output.model_dump_json(indent=2) + "\n")
    print(json.dumps(run, indent=2))
    print(out.output.model_dump_json(indent=2))


def export() -> None:
    """A separate process: the live run's process holds the run lake's DuckDB lock."""
    _cli("llm", "cache", "export", str(FIXTURE / "llm_cache.jsonl"), "--force", lake=RUN_LAKE)


STEPS = {"regime": regime, "fixture": fixture, "compare": compare, "live": live, "export": export}

if __name__ == "__main__":
    STEPS[sys.argv[1]]()
