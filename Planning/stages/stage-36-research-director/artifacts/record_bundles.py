"""Build the JPM and XOM replay bundles (Stage 36 part 7, brief Task 5) from the part-3 live runs.

Run from the worktree root (the main lake is read only; set `ATLAS__DATA__LAKE_PATH` to it):

    uv run python Planning/stages/stage-36-research-director/artifacts/record_bundles.py STEP T

No step calls an LLM: every cache is opened `replay_only`, so a prompt that differs from the
recorded request is a `CacheMiss`, never a live call.

- `probe T`  the whole team on the main lake (as part 3 ran it) with the part-3 team cache of
             `T` loaded `replay_only`: does every call hit, and is the thesis the recorded one?
- `build T`  the bundle `tests/fixtures/recorded/stage-36-research-<t>-2024-05-01/`: one folder
             per analyst (`lake/` slice by the recipe of its own Stage 29-34 recorder, for `T`),
             `technical/regime.json` and `quant/quant/` (the day inputs the team computed), the
             team cache split by agent (entries copied unchanged), the Director's `lake/`,
             `bundle.json`, `expected_thesis.json`, `run.json`, `thesis.txt`.
- `replay T` the bundle replayed offline (`replay_team`, no main lake): every call a cache hit,
             cost 0, the thesis equal to `expected_thesis.json` and to part 3's.
"""

import json
import os
import shutil
import sys
import time
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[4]
WORK = Path(os.environ["TMPDIR"]) / "s36p7"
RECORDED = ROOT / "tests" / "fixtures" / "recorded"
ARTIFACTS = Path(__file__).resolve().parent
DAY = date(2024, 5, 1)
BENCHMARK = "SPY"
LEXICON_SAMPLE = "../sentiment/lm_master_sample.csv"

# The recipes of the upstream recorders (Stage 29 `record_fixture.py`, 30, 31, 32, Stage 34
# `record_quant.py`, Stage 36 `record_director.py`), read from those scripts.
FUNDAMENTAL = ("2017-01-01", "corporate_actions,fundamentals_facts,index_membership,instruments,prices_daily")
TECHNICAL = ("2021-10-01", "corporate_actions,index_membership,instruments,prices_daily")
NEWS_PARTS = (
    ("news", "2024-04-01", ("news",)),
    ("events", "2022-01-01", ("events", "macro_events", "earnings_reactions")),
    ("prices", "2024-03-01", ("prices_daily",)),
    ("actions", "2023-01-01", ("corporate_actions",)),
    ("static", None, ("instruments", "index_membership")),
)
QUANT = ("2023-01-01", "corporate_actions,earnings_reactions,index_membership,instruments,prices_daily")
DIRECTOR = (
    "2019-01-01",
    "corporate_actions,earnings_reactions,events,macro_events,fundamentals_facts,"
    "index_membership,instruments,prices_daily",
)
FOLDERS = {
    "fundamental_analyst": "fundamental",
    "technical_analyst": "technical",
    "news_analyst": "news",
    "sentiment_analyst": "sentiment",
    "quant_analyst": "quant",
    "debate": "debate",
}
SYSTEM_PREFIX = {
    "You are the fundamental analyst": "fundamental_analyst",
    "You are the technical analyst": "technical_analyst",
    "You are the news and event analyst": "news_analyst",
    "You are the sentiment analyst": "sentiment_analyst",
    "You are the quant analyst": "quant_analyst",
    "You are the bull": "debate",
    "You are the bear": "debate",
    "You are the red team": "debate",
    "You are the Research Director": "director",
}


def _main_lake() -> Path:
    return Path(os.environ["ATLAS__DATA__LAKE_PATH"])


def _config(lake: Path, **llm: object):  # noqa: ANN202
    """The settings part 3 ran with (`record_director._config`)."""
    from atlas.core.config import load_config

    overrides: dict[str, object] = {"data": {"lake_path": str(lake)}}
    if llm:
        overrides["llm"] = llm
    return load_config("dev", overrides=overrides, config_dir=ROOT / "config")


def _team_dir(ticker: str) -> Path:
    return ARTIFACTS / f"team-{ticker.lower()}"


def _bundle(ticker: str) -> Path:
    from atlas.orchestration.replay import bundle_name

    return RECORDED / bundle_name(ticker, DAY)


def _recorded_thesis(ticker: str) -> dict[str, Any]:
    return json.loads((_team_dir(ticker) / "thesis.json").read_text(encoding="utf-8"))


def _traces_summary(traces: Any) -> dict[str, Any]:
    rows = [
        {"agent": t.agent, "status": str(t.status), "llm_calls": t.llm_calls,
         "cache_hits": t.cache_hits, "cost_usd": t.cost_usd}
        for t in traces.traces()
    ]  # fmt: skip
    return {
        "agents": rows,
        "llm_calls": sum(r["llm_calls"] for r in rows),
        "cache_hits": sum(r["cache_hits"] for r in rows),
        "cost_usd": sum(r["cost_usd"] for r in rows),
    }


def probe(ticker: str) -> None:
    from atlas.agents.thesis.registry import ThesisRegistry
    from atlas.agents.trace import TraceStore
    from atlas.core.storage import Lake
    from atlas.llm import build_gateway
    from atlas.llm.cache import read_export
    from atlas.orchestration import build_research_graph
    from atlas.orchestration.team import research_team

    config = _config(_main_lake(), cache={"mode": "replay_only"})
    lake = Lake(_main_lake())
    gateway = build_gateway(config)  # no lake: cache and ledger in memory, main lake untouched
    assert gateway.cache is not None
    loaded = gateway.cache.load(read_export(_team_dir(ticker) / "llm_cache.jsonl"))
    traces, registry = TraceStore(), ThesisRegistry()
    runner = research_team(lake, gateway, config=config, registry=registry, traces=traces)
    started = time.monotonic()
    state = build_research_graph(runner, max_concurrency=4).invoke(
        {"as_of": DAY, "research_queue": [ticker]}
    )
    record = registry.for_day(ticker, DAY)
    recorded = _recorded_thesis(ticker)
    same = record is not None and json.loads(record.thesis.model_dump_json()) == recorded["thesis"]
    out = {
        "symbol": ticker,
        "loaded_entries": loaded,
        "seconds": round(time.monotonic() - started, 1),
        "errors": [e.model_dump(mode="json") for e in state.get("errors", ())],
        **_traces_summary(traces),
        "thesis_published": record is not None,
        "thesis_equals_part3": same,
        "entry_price": None if record is None else record.entry_price,
        "entry_price_part3": recorded["entry_price"],
    }
    print(json.dumps(out, indent=2))


FULL_LEXICON = Path.home() / "Projects" / "atlas-capital" / "data" / "reference" / "lm_lexicon.csv"
"""The licensed Loughran-McDonald word list of the main checkout (gitignored, never committed).
`data.sentiment.lexicon_file` is relative to the repo root, and a worktree has no `data/`: part
3's runs and part 7's first JPM run had no lexicon (`ATLAS__DATA__SENTIMENT__LEXICON_FILE`)."""


def _need_lexicon() -> None:
    got = os.environ.get("ATLAS__DATA__SENTIMENT__LEXICON_FILE")
    if got is None or Path(got) != FULL_LEXICON or not FULL_LEXICON.is_file():
        raise SystemExit(f"set ATLAS__DATA__SENTIMENT__LEXICON_FILE={FULL_LEXICON} (it must exist)")


def live(ticker: str, label: str = "p7") -> None:
    """A pre-registered live recording (worklog part 7): part 3's `team` step unchanged
    (`record_director.team`: main lake read only, cache and ledger in memory, D13 (a)-(d)),
    with its evidence in `artifacts/team-<t>-<label>/` so earlier runs stay as they were.
    Label `p7` was the first JPM run (no lexicon); `p7-lexicon` runs need the lexicon."""
    dst = ARTIFACTS / f"team-{ticker.lower()}-{label}"
    if dst.exists():
        raise SystemExit(f"{dst} exists: the live run is recorded once (no re-roll)")
    if label != "p7":
        _need_lexicon()
    sys.path.insert(0, str(ARTIFACTS))
    import record_director

    record_director.ARTIFACTS = ARTIFACTS / "_p7"
    record_director.ARTIFACTS.mkdir(exist_ok=True)
    record_director.team(ticker)
    shutil.move(record_director.ARTIFACTS / f"team-{ticker.lower()}", dst)
    record_director.ARTIFACTS.rmdir()


def _source(ticker: str) -> Path:
    """The live run a bundle is built from: part 7's recording with the lexicon (worklog)."""
    return ARTIFACTS / f"team-{ticker.lower()}-p7-lexicon"


def _size(folder: Path) -> float:
    return sum(p.stat().st_size for p in folder.rglob("*") if p.is_file()) / 1e6


def _tidy(lake: Path) -> None:
    """Drop the empty working folders a `Lake` creates (`raw`, `cache`, `runs`)."""
    for sub in sorted(lake.rglob("*"), reverse=True):
        if sub.is_dir() and not any(sub.iterdir()):
            sub.rmdir()


def _slice(target: Path, symbols: list[str], since: str | None, tables: tuple[str, ...]) -> dict:
    """One `slice_lake` of the main lake into `target` (a new folder)."""
    import atlas.data.universe  # noqa: F401  (importing the readers registers every schema)
    import atlas.data.view  # noqa: F401
    from atlas.core.pit import AsOf
    from atlas.core.storage import Lake
    from atlas.data.slice import slice_lake

    config = _config(_main_lake())
    as_of = AsOf.for_session(DAY, config=config.calendar)
    start = None if since is None else date.fromisoformat(since)
    report = slice_lake(Lake(_main_lake()), target, symbols, as_of, since=start, tables=list(tables))
    _tidy(target)
    return dict(report.rows)


def _parts(target: Path, symbols: list[str], parts: Any) -> dict[str, Any]:
    """A slice in parts (Stage 31 / 32 recorders): each part's tables with its own symbols and
    `since`, merged into one lake at `target` with one `slice.json`."""
    import atlas.data.universe  # noqa: F401
    import atlas.data.view  # noqa: F401
    from atlas.core.pit import AsOf
    from atlas.core.storage import Lake

    config = _config(_main_lake())
    source = Lake(_main_lake())
    as_of = AsOf.for_session(DAY, config=config.calendar)
    scratch = WORK / "parts" / target.parent.name / target.parent.parent.name
    if scratch.exists():
        shutil.rmtree(scratch)
    final = Lake(target, registry=source.registry)
    rows: dict[str, int] = {}
    since: dict[str, str | None] = {}
    used: dict[str, list[str]] = {}
    for name, part_symbols, start, tables in parts:
        got = _slice(scratch / name, part_symbols, start, tables)
        part = Lake(scratch / name, registry=source.registry)
        for table, n in got.items():
            if n:
                final.write_table(table, part.read_table(table), mode="overwrite")
            rows[table], since[table], used[table] = n, start, list(part_symbols)
    return {"final": final, "source": source, "as_of": as_of, "rows": rows, "since": since,
            "symbols": used}  # fmt: skip


def _manifest(target: Path, body: dict[str, Any]) -> None:
    (target / "slice.json").write_text(json.dumps(body, indent=2, sort_keys=True) + "\n")


def _split_cache(source: Path) -> dict[str, list[str]]:
    """The team cache's lines (unchanged) by the agent whose system prompt opens the request."""
    lines: dict[str, list[str]] = {}
    for line in source.read_text(encoding="utf-8").splitlines():
        messages = json.loads(line)["request"]["messages"]
        system = next(m["content"] for m in messages if m["role"] == "system")
        owners = [agent for prefix, agent in SYSTEM_PREFIX.items() if system.startswith(prefix)]
        if len(owners) != 1:
            raise SystemExit(f"cannot place a cache entry: {system[:60]!r} -> {owners}")
        lines.setdefault(owners[0], []).append(line)
    return lines


def build(ticker: str) -> None:
    import pandas as pd

    from atlas.core.storage import Lake
    from atlas.data.view import DataView
    from atlas.quant.agent_inputs import load_quant_inputs
    from atlas.quant.regime import regime_at

    bundle = _bundle(ticker)
    if bundle.exists():
        shutil.rmtree(bundle)
    bundle.mkdir(parents=True)
    config = _config(_main_lake())
    lake = Lake(_main_lake())
    view = DataView(lake, DAY, config)
    started = time.monotonic()
    sector = view.instrument(ticker).sector
    factors = view.universe(config.quant.factors.universe)
    peers = sorted({s for s in factors if view.instrument(s).sector == sector} | {ticker})
    members = sorted({*view.universe(config.quant.features.snapshot.universe), ticker, BENCHMARK})
    log: dict[str, Any] = {"symbol": ticker, "sector": sector, "peers": len(peers),
                           "members": len(members), "blocked": sorted(view.blocked)}  # fmt: skip
    folders = {key: bundle / name for key, name in FOLDERS.items()}

    # Stage 29: the sector peers' filings (the peer medians): every fact (the debt series runs
    # back past 2017), prices and actions since 2017, and the stock's MD&A text (Stage 29
    # follow-up 2, the going-concern red flag) of the filings filed since 2023 (`view.mda`
    # reads the latest known filing with text; the table has no date key, so it is cut here).
    fund_lake = folders["fundamental_analyst"] / "lake"
    since, tables = FUNDAMENTAL
    parts = [
        ("facts", peers, None, ("fundamentals_facts",)),
        ("rest", peers, since, tuple(t for t in tables.split(",") if t != "fundamentals_facts")),
        ("text", [ticker], None, ("filing_text",)),
    ]
    got = _parts(fund_lake, peers, parts)
    texts = got["final"].read_table("filing_text")
    texts = texts.loc[texts["filed"] >= pd.Timestamp("2023-01-01").date()]
    got["final"].write_table("filing_text", texts, mode="overwrite")
    got["rows"]["filing_text"], got["since"]["filing_text"] = len(texts), "2023-01-01 (filed)"
    _manifest(fund_lake, {"as_of": DAY.isoformat(), "cutoff": got["as_of"].cutoff.isoformat(),
              "symbols": got["symbols"], "since": got["since"], "tables": got["rows"]})  # fmt: skip
    _tidy(fund_lake)
    log["fundamental"] = got["rows"]
    # Stage 30: every member (breadth, relative strength) and the benchmark, since 2021-10-01,
    # and the day's regime as the team computed it (`DayInputs.regime` = `regime_at`).
    since, tables = TECHNICAL
    log["technical"] = _slice(folders["technical_analyst"] / "lake", members, since, tuple(tables.split(",")))
    (folders["technical_analyst"] / "regime.json").write_text(regime_at(view).model_dump_json(indent=2) + "\n")
    # Stage 31: the sector's news, events and prices in parts, with the benchmark.
    news_symbols = sorted({*peers, BENCHMARK})
    got = _parts(folders["news_analyst"] / "lake", news_symbols,
                 [(n, news_symbols, s, t) for n, s, t in NEWS_PARTS])  # fmt: skip
    _manifest(folders["news_analyst"] / "lake", {"as_of": DAY.isoformat(),
              "cutoff": got["as_of"].cutoff.isoformat(), "symbols": news_symbols,
              "since": got["since"], "tables": got["rows"]})  # fmt: skip
    _tidy(folders["news_analyst"] / "lake")
    log["news"] = got["rows"]
    # Stage 32: the stock's news and stored scores of exactly those articles.
    parts = [
        ("news", [ticker], "2023-11-01", ("news",)),
        ("prices", [ticker, BENCHMARK], "2023-01-01", ("prices_daily", "corporate_actions")),
        ("static", [ticker, BENCHMARK], None, ("instruments", "index_membership")),
    ]
    got = _parts(folders["sentiment_analyst"] / "lake", [ticker], parts)
    final, as_of = got["final"], got["as_of"]
    ids = sorted(set(final.read_table("news")["article_id"]))
    scores = got["source"].read_table("news_sentiment", filters=[("article_id", "in", ids)])
    scores = scores.loc[scores["available_at"] < pd.Timestamp(as_of.cutoff)]
    final.write_table("news_sentiment", scores, mode="overwrite")
    got["rows"]["news_sentiment"] = len(scores)
    got["since"]["news_sentiment"], got["symbols"]["news_sentiment"] = "2023-11-01", [ticker]
    _manifest(folders["sentiment_analyst"] / "lake", {"as_of": DAY.isoformat(),
              "cutoff": as_of.cutoff.isoformat(), "symbols": got["symbols"],
              "since": got["since"], "tables": got["rows"],
              "news_sentiment": "the stored scores of exactly the sliced articles"})  # fmt: skip
    _tidy(folders["sentiment_analyst"] / "lake")
    log["sentiment"] = got["rows"]
    # Stage 34: the stock and the benchmark, and the day's `QuantInputs` as the team built them.
    since, tables = QUANT
    log["quant"] = _slice(folders["quant_analyst"] / "lake", [ticker, BENCHMARK], since, tuple(tables.split(",")))
    load_quant_inputs(lake, view).save(folders["quant_analyst"] / "quant")
    # Stage 36: the Director's own slice (stock and SPY since 2019), plus (part 7) the stock's
    # news since 2023-11-01 and their stored scores, as for the sentiment analyst: on the main
    # lake the Director's metric catalog lists `sentiment_score` (`metric_value` scores the news).
    since, tables = DIRECTOR
    parts = [
        ("director", [ticker, BENCHMARK], since, tuple(tables.split(","))),
        ("news", [ticker], "2023-11-01", ("news",)),
    ]
    got = _parts(bundle / "lake", [ticker, BENCHMARK], parts)
    final, as_of = got["final"], got["as_of"]
    ids = sorted(set(final.read_table("news")["article_id"]))
    scores = got["source"].read_table("news_sentiment", filters=[("article_id", "in", ids)])
    scores = scores.loc[scores["available_at"] < pd.Timestamp(as_of.cutoff)]
    final.write_table("news_sentiment", scores, mode="overwrite")
    got["rows"]["news_sentiment"] = len(scores)
    got["since"]["news_sentiment"], got["symbols"]["news_sentiment"] = "2023-11-01", [ticker]
    _manifest(bundle / "lake", {"as_of": DAY.isoformat(), "cutoff": as_of.cutoff.isoformat(),
              "symbols": got["symbols"], "since": got["since"], "tables": got["rows"],
              "news_sentiment": "the stored scores of exactly the sliced articles"})  # fmt: skip
    _tidy(bundle / "lake")
    log["director"] = got["rows"]
    # Empty caches: the `record` step fills them (`load_bundle` needs each file).
    for folder in (*folders.values(), bundle):
        folder.mkdir(exist_ok=True)
        (folder / "llm_cache.jsonl").write_text("", encoding="utf-8")
    body = {
        "symbol": ticker,
        "as_of": DAY.isoformat(),
        "upstream": {key: f"{bundle.name}/{name}" for key, name in FOLDERS.items()},
        "lexicon_sample": LEXICON_SAMPLE,
    }
    (bundle / "bundle.json").write_text(json.dumps(body, indent=2) + "\n")
    log["seconds"] = round(time.monotonic() - started, 1)
    log["mb"] = {p.name: round(_size(p), 2) for p in bundle.iterdir() if p.is_dir()}
    log["mb_total"] = round(_size(bundle), 2)
    print(json.dumps(log, indent=2))


def replay(ticker: str) -> None:
    """Replay the bundle offline (`replay_team`, no main lake, no key) and write its expected
    outputs: each analyst's `expected_report.json`, the debate's `expected_transcript.json`, the
    bundle's `expected_thesis.json`, `thesis.txt` and `run.json`; check every call hit at cost 0
    and the thesis and entry price equal the live run's."""
    from atlas.agents.thesis.registry import ThesisRegistry
    from atlas.agents.thesis.render import render_text
    from atlas.agents.trace import TraceStore
    from atlas.orchestration import build_research_graph
    from atlas.orchestration.replay import FIXTURES, load_bundle, replay_team

    for name in ("DEEPSEEK_API_KEY", "ANTHROPIC_API_KEY"):
        os.environ.pop(name, None)
    os.environ["ATLAS__DATA__LAKE_PATH"] = str(WORK / "no-lake")
    work = WORK / f"replay-{ticker.lower()}"
    if work.exists():
        shutil.rmtree(work)
    bundle = load_bundle(FIXTURES, ticker, DAY)
    traces, registry = TraceStore(), ThesisRegistry()
    team = replay_team(bundle, work, registry=registry, traces=traces)
    state = build_research_graph(team, max_concurrency=4).invoke(
        {"as_of": DAY, "research_queue": [ticker]}
    )
    summary = _traces_summary(traces)
    errors = [e.model_dump(mode="json") for e in state.get("errors", ())]
    record = registry.for_day(ticker, DAY)
    source = _source(ticker)
    live_run = json.loads((source / "run.json").read_text(encoding="utf-8"))
    live_thesis = json.loads((source / "thesis.json").read_text(encoding="utf-8"))
    ok = (
        not errors
        and record is not None
        and summary["llm_calls"] == summary["cache_hits"] > 0
        and summary["cost_usd"] == 0.0
        and json.loads(record.thesis.model_dump_json()) == live_thesis["thesis"]
        and record.entry_price == live_thesis["entry_price"]
    )
    out = {"symbol": ticker, "errors": errors, **summary, "thesis_equals_live": ok,
           "no_lake_created": not (WORK / "no-lake").exists()}  # fmt: skip
    print(json.dumps(out, indent=2))
    if not ok:
        raise SystemExit(f"{ticker}: the bundle does not replay the live run")
    for key, folder in bundle.analysts.items():
        report = state["reports"][ticker][key]
        (folder / "expected_report.json").write_text(report.model_dump_json(indent=2) + "\n")
    transcript = state["debates"][ticker]
    (bundle.debate / "expected_transcript.json").write_text(transcript.model_dump_json(indent=2) + "\n")
    assert record is not None
    (bundle.directory / "expected_thesis.json").write_text(record.thesis.model_dump_json(indent=2) + "\n")
    (bundle.directory / "thesis.txt").write_text(render_text(record, None, None))
    crit = dict(live_run["criteria"])
    walk = live_run["walk"]
    crit.update(b_days=walk["days"], b_unknown=walk["unknown"], b_ok=walk["b_ok"],
                b_source="record_director.py team: the walk on the main lake, 2024-05-01 and "
                         "the next 20 sessions")  # fmt: skip
    config = _config(WORK / "no-lake")
    run = {
        "symbol": ticker,
        "as_of": DAY.isoformat(),
        "recorded_on": "2026-12-06",
        "recorded_by": str(source.relative_to(ROOT)),
        "provider": config.llm.provider,
        "model": config.llm.tiers.deep,
        "settings": config.agents.director.model_dump(mode="json"),
        "debate_balance": live_run["debate_balance"],
        "seconds": live_run["seconds"],
        "team": {"agents": live_run["agents"], "cost_usd": live_run["cost_usd"],
                 "integrity_errors": live_run["integrity_errors"]},  # fmt: skip
        "criteria": crit,
        "entry_price": record.entry_price,
        "review_due": None if record.review_due is None else record.review_due.isoformat(),
    }
    (bundle.directory / "run.json").write_text(json.dumps(run, indent=2) + "\n")
    _readme(bundle, run, record)


def _readme(bundle: Any, run: dict[str, Any], record: Any) -> None:
    """The bundle's README: what each folder holds, how it was recorded and checked."""
    thesis = record.thesis
    folders = {
        "fundamental/": "fundamental analyst (Stage 29 recipe, part 7 fix): every `fundamentals_facts` row of the GICS sector's members, their prices and actions since 2017, the stock's `filing_text` filed since 2023",
        "technical/": "technical analyst (Stage 30 recipe): every member's prices since 2021-10-01 (byte-identical to Stage 30's AAPL slice), `regime.json` (`regime_at` on the main lake)",
        "news/": "news analyst (Stage 31 recipe): the sector's news, events, macro events and earnings reactions, prices, actions",
        "sentiment/": "sentiment analyst (Stage 32 recipe): the stock's news since 2023-11-01 and the stored lexicon scores of exactly those articles; replayed with the committed excerpt `../sentiment/lm_master_sample.csv` (the stored scores override it)",
        "quant/": "quant analyst (Stage 34 recipe): the stock and SPY since 2023, `quant/` the day's `QuantInputs` (`load_quant_inputs` on the main lake)",
        "debate/": "the debate (Stage 35): its cache only (it reads no market data)",
        "lake/": "the Director's slice (stock and SPY since 2019, Stage 36 recipe; part 7: the stock's news since 2023-11-01 and their stored scores, for `sentiment_score`)",
    }
    rows = "\n".join(f"| `{k}` | {v} |" for k, v in folders.items())
    crit = run["criteria"]
    team = run["team"]
    calls = sum(a["llm_calls"] for a in team["agents"])
    text = f"""# Recorded research run: {bundle.symbol}, {bundle.as_of.isoformat()} (Stage 36, part 7)

The whole research team (five analysts, the bull / bear / red-team debate, the Research Director)
recorded live on {bundle.symbol} as of {bundle.as_of.isoformat()}, kept so tests and CI replay it with no main
lake, no API key and no provider call (`tests/unit/agents/thesis/test_director_recorded_team.py`;
`atlas research {bundle.symbol} --date {bundle.as_of.isoformat()} --replay`). `bundle.json` names a folder per
analyst and the debate folder, all inside this bundle; each holds its lake slice (`lake/slice.json`
lists the rows), its share of the team's LLM cache (`llm_cache.jsonl`, entries copied unchanged from
the live run's export) and the report or transcript it returned.

| Path | What |
|---|---|
{rows}
| `llm_cache.jsonl` | the Director's cache entries |
| `expected_thesis.json`, `thesis.txt` | the thesis the run published, and its text rendering |
| `run.json` | what the run recorded: provider, model, settings, every agent's status, calls and cost, the criterion |

**Recorded** 2026-12-06 with `Planning/stages/stage-36-research-director/artifacts/record_bundles.py`
(steps `build`, `compare`, `live {bundle.symbol} p7-lexicon`, `caches`, `replay`) on the main lake read only,
with the Loughran-McDonald dictionary: {calls} LLM calls, USD {team["cost_usd"]:.4f}, {run["seconds"]} s; the
Director {crit["a_llm_calls"]} call(s), status `{crit["a_status"]}`.

**Faithful to the main lake.** Before recording, each analyst's first request on these slices was
byte-identical (same cache key) to the one on the main lake (`compare`); after it, the replay hits the
cache for every call at cost 0 and gives the live run's thesis and entry price (`replay`).

**Pre-registered criterion** (stage `worklog.md`, D13): (a) {crit["a_ok"]}, (b) {crit["b_ok"]} ({crit["b_days"]} days,
{crit["b_unknown"]} unknown), (c) {crit["c_ok"]}, (d) cost within `llm.budgets`. Thesis: {thesis.direction.value},
p10 {thesis.exp_return.p10:+.1%} / p50 {thesis.exp_return.p50:+.1%} / p90 {thesis.exp_return.p90:+.1%}, conviction
{thesis.conviction:.2f}, debate balance {run["debate_balance"]:+.2f}, {len(thesis.kill_criteria)} kill criteria.

**Re-recording** gives another answer (the models are not deterministic); any change to a prompt,
a tool or the evidence texts changes a request, so the replay fails with a `CacheMiss` until the
bundle is recorded again.
"""
    (bundle.directory / "README.md").write_text(text, encoding="utf-8")


def diff(ticker: str) -> None:
    """Why a bundle replay misses: replay it with every request captured, and for each request
    with no recorded answer print a unified diff of its messages against the recorded request
    of the same agent and step (the slice lacks or adds rows the live prompt did not have)."""
    import difflib

    import atlas.llm.gateway as gateway_module
    from atlas.llm.cache import request_json
    from atlas.orchestration import build_research_graph
    from atlas.orchestration.replay import FIXTURES, load_bundle, replay_team

    captured: list[tuple[str, dict[str, Any]]] = []
    original = gateway_module.cache_key

    def capture(request: Any, *, provider: str, endpoint: str = "") -> str:
        key = original(request, provider=provider, endpoint=endpoint)
        captured.append((key, json.loads(request_json(request, provider=provider, endpoint=endpoint))))
        return key

    gateway_module.cache_key = capture  # type: ignore[assignment]
    work = WORK / f"diff-{ticker.lower()}"
    if work.exists():
        shutil.rmtree(work)
    bundle = load_bundle(FIXTURES, ticker, DAY)
    build_research_graph(replay_team(bundle, work), max_concurrency=1).invoke(
        {"as_of": DAY, "research_queue": [ticker]}
    )
    recorded = {}
    for line in (_source(ticker) / "llm_cache.jsonl").read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        recorded[row["key"]] = row["request"]
    for key, request in captured:
        if key in recorded:
            continue
        system = next(m["content"] for m in request["messages"] if m["role"] == "system")
        same_agent = [r for r in recorded.values()
                      if next(m["content"] for m in r["messages"] if m["role"] == "system")[:40] == system[:40]]  # fmt: skip
        print(f"=== MISS {key[:12]} ({system[:50]!r}); {len(same_agent)} recorded of that agent")
        best = min(same_agent, key=lambda r: abs(len(json.dumps(r)) - len(json.dumps(request))))
        got, want = json.dumps(request, sort_keys=True), json.dumps(best, sort_keys=True)
        matcher = difflib.SequenceMatcher(None, want, got, autojunk=False)
        for tag, i1, i2, j1, j2 in [op for op in matcher.get_opcodes() if op[0] != "equal"][:12]:
            print(f"  {tag}: recorded ...{want[max(0, i1 - 160):i2 + 40]!r}")
            print(f"  {' ' * len(tag)}  slice    ...{got[max(0, j1 - 160):j2 + 40]!r}")


def _capture() -> tuple[list[tuple[str, dict[str, Any]]], Any]:
    """Record every request the gateway keys (`cache_key`), for `compare`."""
    import atlas.llm.gateway as gateway_module
    from atlas.llm.cache import request_json

    captured: list[tuple[str, dict[str, Any]]] = []
    original = gateway_module.cache_key

    def capture(request: Any, *, provider: str, endpoint: str = "") -> str:
        key = original(request, provider=provider, endpoint=endpoint)
        body = json.loads(request_json(request, provider=provider, endpoint=endpoint))
        captured.append((key, body))
        return key

    gateway_module.cache_key = capture  # type: ignore[assignment]
    return captured, original


def _agent_of(request: dict[str, Any]) -> str:
    system = next(m["content"] for m in request["messages"] if m["role"] == "system")
    return next(agent for prefix, agent in SYSTEM_PREFIX.items() if system.startswith(prefix))


def compare(ticker: str) -> None:
    """Each analyst's first request on the main lake (as production reads it: full lexicon,
    the day's inputs built from the lake) and on the built bundle (slices, saved regime and
    `QuantInputs`, the committed lexicon excerpt with the stored article scores), both with an
    empty `replay_only` cache: the first call of every analyst misses, so no LLM is called and
    the requests are compared byte for byte (their cache keys)."""
    import difflib

    from atlas.core.storage import Lake
    from atlas.llm import build_gateway
    from atlas.orchestration import build_research_graph
    from atlas.orchestration.replay import FIXTURES, load_bundle, replay_team
    from atlas.orchestration.team import research_team

    _need_lexicon()
    main_lake = _main_lake()
    captured, original = _capture()
    config = _config(main_lake, cache={"mode": "replay_only"})
    gateway = build_gateway(config)
    team = research_team(Lake(main_lake), gateway, config=config)
    build_research_graph(team, max_concurrency=1).invoke({"as_of": DAY, "research_queue": [ticker]})
    main = {_agent_of(body): (key, body) for key, body in captured}
    captured.clear()
    work = WORK / f"compare-{ticker.lower()}"
    if work.exists():
        shutil.rmtree(work)
    bundle = load_bundle(FIXTURES, ticker, DAY)
    build_research_graph(replay_team(bundle, work), max_concurrency=1).invoke(
        {"as_of": DAY, "research_queue": [ticker]}
    )
    sliced = {_agent_of(body): (key, body) for key, body in captured}
    result = {}
    for agent in FOLDERS:
        if agent == "debate":
            continue
        (k1, b1), (k2, b2) = main[agent], sliced[agent]
        result[agent] = "equal" if k1 == k2 else "DIFFERENT"
        print(f"{agent}: main {k1[:12]} bundle {k2[:12]} -> {result[agent]}")
        if k1 != k2:
            want, got = json.dumps(b1, sort_keys=True), json.dumps(b2, sort_keys=True)
            matcher = difflib.SequenceMatcher(None, want, got, autojunk=False)
            for tag, i1, i2, j1, j2 in [op for op in matcher.get_opcodes() if op[0] != "equal"][:6]:
                print(f"  {tag}: main   ...{want[max(0, i1 - 160):i2 + 40]!r}")
                print(f"  {' ' * len(tag)}  bundle ...{got[max(0, j1 - 160):j2 + 40]!r}")
    print(json.dumps({"symbol": ticker, "compare": result}))


def caches(ticker: str) -> None:
    """The live run's team cache split into the bundle by agent (lines copied unchanged)."""
    bundle, source = _bundle(ticker), _source(ticker)
    split = _split_cache(source / "llm_cache.jsonl")
    for agent, lines in split.items():
        target = bundle if agent == "director" else bundle / FOLDERS[agent]
        (target / "llm_cache.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({"symbol": ticker, "source": str(source.relative_to(ROOT)),
                      "entries": {a: len(v) for a, v in split.items()}}))  # fmt: skip


STEPS = {"probe": probe, "compare": compare, "caches": caches, "live": live, "build": build, "replay": replay, "diff": diff}

if __name__ == "__main__":
    STEPS[sys.argv[1]](*sys.argv[2:])
