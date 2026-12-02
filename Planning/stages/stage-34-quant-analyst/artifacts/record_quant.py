"""Build the Stage 34 recorded fixture: AAPL's quant analyst run as of 2024-05-01.

Run from the worktree root with the worktree's venv, one step at a time:

    uv run python Planning/stages/stage-34-quant-analyst/artifacts/record_quant.py STEP

Steps (each prints what it did; the main lake is only read):

- `inputs`  `load_quant_inputs` on the main lake for the day (the Stage 22 multi-factor alpha,
            the stored Stage 19 risk model and factor returns, the Stage 23 pairs snapshot) ->
            the fixture's `quant/` (`QuantInputs.save`). The fund graph builds this once per
            day and passes it as `inputs["quant"]`; the replay reads it back.
- `fixture` `atlas data slice` of AAPL and SPY from the main lake into the fixture's `lake/`:
            what the prefetch reads through the view when the inputs are given (instrument,
            membership, earnings reactions for PEAD) and the rows the Stage 13 quality report
            behind `view.blocked` reads (prices, corporate actions).
- `compare` AAPL's prefetch on the main lake and on the fixture lake, item by item (the same
            `QuantInputs`): they must be equal.
- `live`    the live run (DeepSeek, quick tier) on a scratch copy of the fixture lake with the
            cache in `read_write`; writes `run.json`, `expected_report.json`. Needs
            `DEEPSEEK_API_KEY`.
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

ROOT = Path(__file__).resolve().parents[4]
MAIN_LAKE = Path.home() / "Projects" / "atlas-capital" / "data"
WORK = Path(os.environ["TMPDIR"]) / "s34"
RUN_LAKE = WORK / "run-lake"
FIXTURE = ROOT / "tests" / "fixtures" / "recorded" / "stage-34-quant-aapl-2024-05-01"
SYMBOL, DAY = "AAPL", date(2024, 5, 1)
SINCE = "2023-01-01"
TABLES = "corporate_actions,earnings_reactions,index_membership,instruments,prices_daily"


def _config(lake: Path, **llm: object):  # noqa: ANN202
    from atlas.core.config import load_config

    overrides: dict[str, object] = {"data": {"lake_path": str(lake)}}
    if llm:
        overrides["llm"] = llm
    return load_config("dev", overrides=overrides, config_dir=ROOT / "config")


def _inputs():  # noqa: ANN202
    from atlas.quant.agent_inputs import QuantInputs

    return QuantInputs.read(FIXTURE / "quant")


def _cli(*args: str, lake: Path) -> None:
    env = dict(os.environ, ATLAS__DATA__LAKE_PATH=str(lake), COLUMNS="160", NO_COLOR="1")
    out = subprocess.run(["atlas", *args], env=env, cwd=ROOT, capture_output=True, text=True)
    print(out.stdout + out.stderr)
    if out.returncode != 0:
        sys.exit(out.returncode)


def _size(folder: Path) -> str:
    return f"{sum(p.stat().st_size for p in folder.rglob('*') if p.is_file()) / 1e6:.2f} MB"


def inputs() -> None:
    from atlas.core.storage import Lake
    from atlas.data.view import DataView
    from atlas.quant.agent_inputs import load_quant_inputs

    config = _config(MAIN_LAKE)
    started = time.monotonic()
    view = DataView(Lake(MAIN_LAKE), DAY, config)
    built = load_quant_inputs(Lake(MAIN_LAKE), view)
    print(f"load_quant_inputs in {time.monotonic() - started:.1f} s; blocked {sorted(view.blocked)}")
    rm = built.risk_model
    print(f"multifactor: {len(built.multifactor)} scored, weights {dict(built.weights)} "
          f"({built.weight_source}), horizon {built.horizon}, universe {built.universe}")  # fmt: skip
    print(f"risk model: {None if rm is None else (rm.as_of, len(rm.symbols), len(rm.factors))}")
    fr = built.factor_returns
    print(f"factor returns: {None if fr is None else (fr.shape, fr.index.min(), fr.index.max())}")
    print(f"pairs: {None if built.pairs is None else len(built.pairs)}; missing {dict(built.missing)}")
    target = FIXTURE / "quant"
    if target.exists():
        shutil.rmtree(target)
    built.save(target)
    back = type(built).read(target)
    print(f"saved {target.relative_to(ROOT)} ({_size(target)}); read back: as_of {back.as_of}")


def fixture() -> None:
    target = FIXTURE / "lake"
    if target.exists():
        shutil.rmtree(target)
    _cli("data", "slice", "--symbols", f"{SYMBOL},SPY", "--as-of", DAY.isoformat(),
         "--out", str(target), "--since", SINCE, "--tables", TABLES, lake=MAIN_LAKE)  # fmt: skip
    for empty in ("raw", "cache", "runs"):
        sub = target / empty
        if sub.exists() and not any(sub.iterdir()):
            sub.rmdir()
    print(f"fixture lake: {_size(target)}")


def compare() -> None:
    from atlas.agents.tools.quant_tools import prefetch
    from atlas.core.storage import Lake
    from atlas.data.view import DataView

    given = _inputs()
    sides = {}
    for name, root in (("main", MAIN_LAKE), ("fixture", FIXTURE / "lake")):
        config = _config(root)
        started = time.monotonic()
        view = DataView(Lake(root), DAY, config)
        sides[name] = {e.id: e for e in prefetch(view, given, SYMBOL)}
        print(f"{name}: {len(sides[name])} items in {time.monotonic() - started:.1f} s; "
              f"blocked {sorted(view.blocked)}")  # fmt: skip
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
        print(f"\n[{item.id}] {item.text}")


def live() -> None:
    from atlas.agents.context import AgentContext
    from atlas.agents.research import QuantAnalyst
    from atlas.agents.research.quant import fallback_summary, misstated_numbers
    from atlas.agents.tools.quant_tools import prefetch
    from atlas.agents.trace import TraceStore
    from atlas.core.storage import Lake
    from atlas.data.view import DataView
    from atlas.llm import build_gateway

    if RUN_LAKE.exists():
        shutil.rmtree(RUN_LAKE)
    shutil.copytree(FIXTURE / "lake", RUN_LAKE)
    config = _config(RUN_LAKE, cache={"mode": "read_write"})
    lake = Lake(RUN_LAKE)
    agent = QuantAnalyst(build_gateway(config, lake=lake), config=config, traces=TraceStore())
    started = time.monotonic()
    ctx = AgentContext(DataView(lake, DAY, config), inputs={"symbol": SYMBOL, "quant": _inputs()})
    out = agent.run(ctx)
    trace = out.trace
    evidence = {e.id: e.text for e in out.evidence}
    shown = trace.evidence_ids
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
        "evidence_items": len(shown),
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
    # The pre-registered criterion, as the run left it (evidence: the items it cites).
    print("\nmisstated (summary):", misstated_numbers(out.output.summary, evidence))
    for i, risk in enumerate(out.output.risks):
        print(f"misstated (risks[{i}]):", misstated_numbers(risk, evidence))
    fallback = fallback_summary(prefetch(ctx.view, ctx.inputs["quant"], SYMBOL))
    print("fallback summary used:", out.output.summary == fallback)


def export() -> None:
    """A separate process: the live run's process holds the run lake's DuckDB lock."""
    _cli("llm", "cache", "export", str(FIXTURE / "llm_cache.jsonl"), "--force", lake=RUN_LAKE)


STEPS = {"inputs": inputs, "fixture": fixture, "compare": compare, "live": live,
         "export": export}  # fmt: skip

if __name__ == "__main__":
    STEPS[sys.argv[1]]()
