"""`atlas research TICKER --date DAY`: one symbol through the research team (Stage 36, plan D11).

The functions here hold the logic of the command; `atlas.cli.research_cmd` holds the Typer
glue. A run opens a `run_context` (stage `research.thesis`), runs the research graph for the
one symbol (the five analysts, the debate, the Research Director) and prints the thesis with
its kill criteria evaluated by code for the decision day. It writes `thesis.json` and
`thesis.html` (and `research.log`) to `<lake>/runs/<run_id>/research/<TICKER>-<day>/` or `--out`.

- **Live** (the default) reads the data lake, calls the configured provider (a key is needed
  unless every answer is in the LLM cache) and keeps the thesis registry and the debate
  transcripts in the lake's database.
- **`--replay`** runs the recorded bundle of the pair (`atlas.orchestration.replay`): the LLM
  cache is replay-only, the data comes from the bundle's slices, so no key and no lake are
  needed. A pair without a bundle is refused.
- **`--evaluate`** does not research: it evaluates the stored ACTIVE thesis of the symbol for
  the day (kill criteria and review triggers), applies the transitions it calls for (an
  invalidation or an expiry, a review flag) and prints the result. Reads the lake, writes
  status rows to the registry.

Exit codes: 0 ok, 1 the run failed (an agent error, no thesis, no lake), 2 bad arguments (a
bad ticker or date, a pair without a recorded bundle, `--replay` with `--evaluate`).
"""

import json
import re
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Any

import typer
from rich.console import Console

from atlas.agents.debate.evidence import debate_evidence
from atlas.agents.thesis.context import kill_context
from atlas.agents.thesis.registry import ThesisRecord, ThesisRegistry
from atlas.agents.thesis.render import render_html, render_text
from atlas.agents.thesis.review import ReviewReport, evaluate_daily, review
from atlas.core.calendar import TradingCalendar
from atlas.core.config import AtlasConfig
from atlas.core.errors import AtlasError, ConfigError
from atlas.core.logging import configure_logging, reset_logging
from atlas.core.run_context import run_context
from atlas.core.storage import Lake, close_databases, get_database
from atlas.core.types import Evidence
from atlas.data.view import DataView
from atlas.llm import build_gateway
from atlas.orchestration import build_research_graph, integrity_errors
from atlas.orchestration.replay import (
    FIXTURES,
    ReplayError,
    load_bundle,
    replay_team,
    replay_view,
)
from atlas.orchestration.state import FundState
from atlas.orchestration.team import research_team

_TICKER = re.compile(r"[A-Z][A-Z0-9.\-]{0,9}")
THESIS_JSON = "thesis.json"
THESIS_HTML = "thesis.html"
LOG_FILE = "research.log"


@contextmanager
def _scratch() -> Iterator[Path]:
    """A temporary folder for a replay's lakes, removed on exit after their process-wide
    databases are closed (an open DuckDB database keeps its connection and worker threads)."""
    with tempfile.TemporaryDirectory(prefix="atlas-replay-") as folder:
        try:
            yield Path(folder)
        finally:
            close_databases(Path(folder))


def parse_ticker(text: str) -> str:
    """`text` as a ticker (upper case, letters, digits, `.` and `-`, at most 10);
    `typer.BadParameter` otherwise."""
    value = text.strip().upper()
    if not _TICKER.fullmatch(value):
        raise typer.BadParameter(f"{text!r} is not a ticker (for example AAPL or BRK.B)")
    return value


def parse_day(text: str) -> date:
    """`YYYY-MM-DD` as a date; `typer.BadParameter` otherwise."""
    try:
        return date.fromisoformat(text.strip())
    except ValueError:
        raise typer.BadParameter(
            f"{text!r} is not a date (YYYY-MM-DD)", param_hint="--date"
        ) from None


def _review_json(report: ReviewReport | None) -> dict[str, Any] | None:
    if report is None:
        return None
    return {
        "action": report.action.value,
        "reasons": list(report.reasons),
        "detail": report.detail,
        "age_days": report.age_days,
        "move": report.move,
        "sigma": report.sigma,
        "criteria": [
            {
                "criterion": r.criterion.text,
                "status": r.status.value,
                "observed": r.observed,
                "reason": r.reason,
            }
            for r in report.results
        ],
    }


def thesis_json(
    record: ThesisRecord, report: ReviewReport | None, *, run_id: str, mode: str, balance: float
) -> str:
    """The `thesis.json` text: the thesis, its registry facts, the rationale, the debate
    balance it was written against and the day's review."""
    body = {
        "run_id": run_id,
        "mode": mode,
        "thesis": record.thesis.model_dump(mode="json"),
        "version": record.version,
        "entry_day": record.entry_day.isoformat(),
        "entry_price": record.entry_price,
        "review_due": None if record.review_due is None else record.review_due.isoformat(),
        "rationale": record.note,
        "debate_balance": balance,
        "review": _review_json(report),
    }
    return json.dumps(body, indent=2, sort_keys=True) + "\n"


def _day_report(record: ThesisRecord, view: DataView, config: AtlasConfig) -> ReviewReport:
    thesis = record.thesis
    context = kill_context(
        view,
        thesis.ticker,
        direction=thesis.direction,
        entry_price=record.entry_price,
        entry_day=record.entry_day,
    )
    return review(
        record,
        context,
        config=config.agents.director,
        calendar=TradingCalendar(config=config.calendar),
    )


def _print_errors(console: Console, state: FundState) -> None:
    for error in state.get("errors", ()):
        flag = " (integrity)" if error.integrity else ""
        console.print(f"[red]{error.node}{flag}:[/red] {error.kind}: {error.message}")


def _require_lake(config: AtlasConfig, console: Console) -> Lake:
    root = Path(config.data.lake_path)
    if not root.is_dir():
        console.print(f"[red]No data lake at {root}[/red] (set data.lake_path, or use --replay)")
        raise typer.Exit(1)
    return Lake(root)


def run_thesis(
    config: AtlasConfig,
    console: Console,
    symbol: str,
    day: date,
    *,
    replay: bool,
    fixtures: Path | None,
    out: Path | None,
    write_html: bool,
) -> None:
    """Research `symbol` on `day` and print and write its thesis (module docstring)."""
    bundle = None
    if replay:
        try:
            bundle = load_bundle(fixtures if fixtures is not None else FIXTURES, symbol, day)
        except ReplayError as exc:
            console.print(f"[red]Replay refused:[/red] {exc}")
            raise typer.Exit(2) from None
    lake = None if replay else _require_lake(config, console)
    registry = ThesisRegistry() if lake is None else ThesisRegistry(get_database(lake))
    try:
        with run_context(config=config, as_of=day, stage="research.thesis") as run:
            target = (
                out
                if out is not None
                else Path(config.data.lake_path)
                / "runs"
                / run.run_id
                / "research"
                / f"{symbol}-{day.isoformat()}"
            )
            target.mkdir(parents=True, exist_ok=True)
            configure_logging(level="INFO", log_file=target / LOG_FILE, console_level="WARNING")
            with _scratch() as scratch:
                work = scratch / "replay"
                if bundle is not None:
                    team = replay_team(bundle, work, registry=registry)
                    view = replay_view(work, day)
                else:
                    assert lake is not None
                    team = research_team(
                        lake, build_gateway(config, lake=lake), config=config, registry=registry
                    )
                    view = DataView(lake, day, config)
                state = build_research_graph(
                    team, max_concurrency=config.orchestration.max_concurrency
                ).invoke({"as_of": day, "research_queue": [symbol]})
                record = registry.for_day(symbol, day)
                if state.get("errors") or record is None or symbol not in state.get("theses", {}):
                    _print_errors(console, state)
                    if integrity_errors(state.get("errors", ())):
                        console.print("[red]An integrity error: nothing was published.[/red]")
                    console.print(f"[red]No thesis for {symbol} on {day}.[/red]")
                    raise typer.Exit(1)
                report = _day_report(record, view, config)
                items: dict[str, Evidence] = {
                    e.id: e
                    for e in debate_evidence(state["reports"][symbol], view.as_of, symbol=symbol)
                }
                balance = state["debates"][symbol].balance
    except ConfigError as exc:
        console.print(f"[red]Configuration error:[/red] {exc}")
        raise typer.Exit(1) from None
    except AtlasError as exc:
        console.print(f"[red]Research failed:[/red] {type(exc).__name__}: {exc}")
        raise typer.Exit(1) from None
    finally:
        reset_logging()
    mode = "replay" if replay else "live"
    (target / THESIS_JSON).write_text(
        thesis_json(record, report, run_id=run.run_id, mode=mode, balance=balance), "utf-8"
    )
    if write_html:
        (target / THESIS_HTML).write_text(render_html(record, report, items), "utf-8")
    console.print(render_text(record, report, items), markup=False, highlight=False)
    console.print(f"Run {run.run_id} ({mode}). Wrote {target}")


def evaluate_thesis(config: AtlasConfig, console: Console, symbol: str, day: date) -> None:
    """Evaluate the stored ACTIVE thesis of `symbol` for `day` and apply the result (module
    docstring)."""
    lake = _require_lake(config, console)
    registry = ThesisRegistry(get_database(lake))
    try:
        with run_context(config=config, as_of=day, stage="research.thesis.evaluate"):
            view = DataView(lake, day, config)
            reports = evaluate_daily(
                registry,
                day=day,
                context_for=lambda rec: kill_context(
                    view,
                    rec.thesis.ticker,
                    direction=rec.thesis.direction,
                    entry_price=rec.entry_price,
                    entry_day=rec.entry_day,
                ),
                config=config.agents.director,
                calendar=TradingCalendar(config=config.calendar),
                ticker=symbol,
            )
    except ConfigError as exc:
        console.print(f"[red]Configuration error:[/red] {exc}")
        raise typer.Exit(1) from None
    except AtlasError as exc:
        console.print(f"[red]Evaluation failed:[/red] {type(exc).__name__}: {exc}")
        raise typer.Exit(1) from None
    if not reports:
        console.print(f"[red]No ACTIVE thesis on {symbol} in the registry.[/red]")
        raise typer.Exit(1)
    current = registry.get(reports[0].thesis_id)
    assert current is not None
    console.print(render_text(current, reports[0], None), markup=False, highlight=False)
