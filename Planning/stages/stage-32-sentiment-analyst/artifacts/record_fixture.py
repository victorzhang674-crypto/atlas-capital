"""Build the Stage 32 recorded fixture: AAPL's sentiment analyst run as of 2024-05-01.

Run from the worktree root with the worktree's venv, one step at a time:

    uv run python Planning/stages/stage-32-sentiment-analyst/artifacts/record_fixture.py STEP

Steps (each prints what it did; the main lake is only read):

- `fixture` `slice_lake` of the main lake in parts (each with the symbols and the `since` it
            needs), merged into the fixture's `lake/`:
            news of AAPL since 2023-11-01 (the 90-session history starts 2023-12-20; its first
            session needs 14 days of articles and 48 h of de-duplication context),
            prices_daily and corporate_actions of AAPL and SPY since 2023-01-01 (the 90-session
            returns and the quality checks' windows), instruments and index_membership whole;
            then the `news_sentiment` rows of exactly the sliced articles (the table has no
            symbol column, so `slice_lake` would copy every stock's scores).
- `compare` AAPL's prefetch on the main lake (the full Loughran-McDonald dictionary) and on the
            fixture lake (the committed test excerpt `tests/fixtures/sentiment/
            lm_master_sample.csv`; the stored scores override it), item by item: equal.
- `live`    the live run (DeepSeek, quick tier) on a scratch copy of the fixture lake with the
            cache in `read_write` and the excerpt lexicon (as the replay); writes `run.json`,
            `expected_report.json`. Needs `DEEPSEEK_API_KEY` in the environment (never
            printed).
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
WORK = Path(os.environ["TMPDIR"]) / "s32"
RUN_LAKE = WORK / "run-lake"
FIXTURE = ROOT / "tests" / "fixtures" / "recorded" / "stage-32-sentiment-aapl-2024-05-01"
SAMPLE = ROOT / "tests" / "fixtures" / "sentiment" / "lm_master_sample.csv"
FULL_LEXICON = MAIN_LAKE / "reference" / "lm_lexicon.csv"
"""The licensed Loughran-McDonald dictionary of the main checkout (read only, never copied)."""
SYMBOL, BENCHMARK, DAY = "AAPL", "SPY", date(2024, 5, 1)

PARTS = (
    ("news", (SYMBOL,), date(2023, 11, 1), ("news",)),
    ("prices", (SYMBOL, BENCHMARK), date(2023, 1, 1), ("prices_daily", "corporate_actions")),
    ("static", (SYMBOL, BENCHMARK), None, ("instruments", "index_membership")),
)
"""(name, symbols, `since`, tables): what each table needs (see the module docstring)."""


def _config(lake: Path, **llm: object):  # noqa: ANN202
    from atlas.core.config import load_config

    overrides: dict[str, object] = {"data": {"lake_path": str(lake)}}
    if llm:
        overrides["llm"] = llm
    return load_config("dev", overrides=overrides, config_dir=ROOT / "config")


def excerpt_lexicon():  # noqa: ANN201
    """The lexicon of the committed excerpt (what the replay test uses)."""
    from atlas.data.sentiment import build_lm_lexicon, load_lexicon

    WORK.mkdir(parents=True, exist_ok=True)
    path = WORK / "lm_lexicon_sample.csv"
    build_lm_lexicon(pd.read_csv(SAMPLE)).to_csv(path, index=False)
    return load_lexicon(path)


def _cli(*args: str, lake: Path) -> None:
    env = dict(os.environ, ATLAS__DATA__LAKE_PATH=str(lake), COLUMNS="160", NO_COLOR="1")
    out = subprocess.run(["atlas", *args], env=env, cwd=ROOT, capture_output=True, text=True)
    print(out.stdout + out.stderr)
    if out.returncode != 0:
        sys.exit(out.returncode)


def fixture() -> None:
    import atlas.data.sentiment  # noqa: F401  (registers news_sentiment and social_posts)
    import atlas.data.universe  # noqa: F401
    import atlas.data.view  # noqa: F401  (importing the readers registers every table schema)
    from atlas.core.pit import AsOf
    from atlas.core.storage import Lake
    from atlas.data.slice import slice_lake

    target = FIXTURE / "lake"
    if target.exists():
        shutil.rmtree(target)
    scratch = WORK / "parts"
    if scratch.exists():
        shutil.rmtree(scratch)
    config = _config(MAIN_LAKE)
    source = Lake(MAIN_LAKE)
    as_of = AsOf.for_session(DAY, config=config.calendar)
    final = Lake(target, registry=source.registry)
    rows: dict[str, int] = {}
    since: dict[str, str | None] = {}
    symbols: dict[str, list[str]] = {}
    for name, part_symbols, start, tables in PARTS:
        started = time.monotonic()
        report = slice_lake(
            source, scratch / name, list(part_symbols), as_of, since=start, tables=list(tables)
        )
        part = Lake(scratch / name, registry=source.registry)
        for table, n in report.rows.items():
            if n:
                final.write_table(table, part.read_table(table), mode="overwrite")
            rows[table] = n
            since[table] = start.isoformat() if start else None
            symbols[table] = list(part_symbols)
        print(f"{name}: {report.rows} in {time.monotonic() - started:.1f} s")
    ids = sorted(set(final.read_table("news")["article_id"]))
    scores = source.read_table("news_sentiment", filters=[("article_id", "in", ids)])
    scores = scores.loc[scores["available_at"] < pd.Timestamp(as_of.cutoff)]
    final.write_table("news_sentiment", scores, mode="overwrite")
    rows["news_sentiment"] = len(scores)
    since["news_sentiment"] = since["news"]
    symbols["news_sentiment"] = [SYMBOL]
    manifest = {
        "as_of": DAY.isoformat(),
        "cutoff": as_of.cutoff.isoformat(),
        "symbols": symbols,
        "since": since,
        "tables": rows,
        "news_sentiment": "the stored scores of exactly the sliced articles",
    }
    (target / "slice.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    size = sum(p.stat().st_size for p in target.rglob("*") if p.is_file())
    print(f"fixture lake: {size / 1e6:.2f} MB; rows {rows}")
    print(f"articles {len(ids)}, scored versions {len(scores)}")


def compare() -> None:
    from atlas.agents.tools.sentiment_tools import prefetch
    from atlas.core.storage import Lake
    from atlas.data.view import DataView

    sides = {}
    for name, root in (("main", MAIN_LAKE), ("fixture", FIXTURE / "lake")):
        config = _config(root)
        if name == "main":
            config = config.model_copy(
                update={
                    "data": config.data.model_copy(
                        update={
                            "sentiment": config.data.sentiment.model_copy(
                                update={"lexicon_file": FULL_LEXICON}
                            )
                        }
                    )
                }
            )
        lexicon = None if name == "main" else excerpt_lexicon()
        started = time.monotonic()
        view = DataView(Lake(root), DAY, config, lexicon=lexicon)
        sides[name] = {e.id: e for e in prefetch(view, SYMBOL)}
        print(f"{name}: {len(sides[name])} items in {time.monotonic() - started:.1f} s; "
              f"blocked {sorted(view.blocked)}; baseline {view.sentiment(SYMBOL)}")  # fmt: skip
    main, fix = sides["main"], sides["fixture"]
    same = [i for i in main if i in fix and main[i] == fix[i]]
    print(f"equal items: {len(same)} of {len(set(main) | set(fix))}")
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
    from atlas.agents.research import SentimentAnalyst
    from atlas.agents.trace import TraceStore
    from atlas.core.storage import Lake
    from atlas.data.view import DataView
    from atlas.llm import build_gateway

    if RUN_LAKE.exists():
        shutil.rmtree(RUN_LAKE)
    shutil.copytree(FIXTURE / "lake", RUN_LAKE)
    config = _config(RUN_LAKE, cache={"mode": "read_write"})
    lake = Lake(RUN_LAKE)
    agent = SentimentAnalyst(build_gateway(config, lake=lake), config=config, traces=TraceStore())
    view = DataView(lake, DAY, config, lexicon=excerpt_lexicon())
    started = time.monotonic()
    out = agent.run(AgentContext(view, inputs={"symbol": SYMBOL}))
    trace = out.trace
    run = {
        "symbol": SYMBOL,
        "as_of": DAY.isoformat(),
        "recorded_on": date.today().isoformat(),
        "provider": config.llm.provider,
        "model": config.llm.tiers.quick,
        "prompt_version": agent.prompt_version,
        "status": trace.status,
        "llm_calls": trace.llm_calls,
        "tool_calls": [c.name for c in trace.tool_calls],
        "evidence_items": len(trace.evidence_ids),
        "cited": list(trace.cited_ids),
        "problems": list(out.problems),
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


STEPS = {"fixture": fixture, "compare": compare, "live": live, "export": export}

if __name__ == "__main__":
    STEPS[sys.argv[1]]()
