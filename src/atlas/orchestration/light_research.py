"""The lightweight research path (Stage 40, plan R7 and D6): news, quant and technical, no debate.

The Event-Driven pod researches a name before its earnings on a budget (spec §3 principle 4: a
cheap screen before LLM spend). This is a reduced copy of the Stage 28 research graph:

**Subgraph** (one symbol, `LightSymbolState`): the analysts of a `LightTeam` run in parallel from
`START`; `join` waits for all of them; then `publish` hands the symbol's reports and their
low-quality flags to the run state, unless an analyst failed, in which case the symbol is dropped
with nothing half-written. There is no debate and no Director: the pod's PM reads the reports
itself.

**Fan-out** (`LightState`): `prepare` checks the decision day and de-duplicates the symbols, one
LangGraph `Send` per symbol starts a subgraph, `collect` joins them (an empty list goes straight
to `collect`).

**Shared with Stage 28.** The analyst slots (`AnalystFn`: a task → a report or an
`AnalystResult`), the checks of each report (type, ticker, decision day, analyst name: a wrong one
is a `DataError`), the error policy (`guarded`: a failing analyst becomes a `NodeError` and drops
only its symbol; a `LookAheadError` or `CacheMiss` is marked `integrity`) and the concurrency
bound (at most `max_concurrency` agent calls at once across the whole run, held by a semaphore
around each call, and at most that many symbols in flight). The run is never traced to LangSmith
(`invoke_untraced`).

**The real team** (`light_research_team`): the news, quant and technical analysts (Stages 31, 34,
30; all quick tier) on the Stage 35 slots, with the day's regime for the technical analyst and the
day's `QuantInputs` for the quant analyst from a shared `DayInputs`.
"""

import re
import threading
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from types import MappingProxyType
from typing import Annotated, Any, TypedDict, cast

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Send
from pydantic import TypeAdapter, ValidationError

from atlas.agents.memory.retrieval import AgentMemory
from atlas.agents.prompting import PromptRegistry
from atlas.agents.research import NewsAnalyst, QuantAnalyst, TechnicalAnalyst
from atlas.agents.trace import TraceStore
from atlas.core.audit import AuditLog
from atlas.core.clock import Clock
from atlas.core.config import AtlasConfig
from atlas.core.errors import OrchestrationError
from atlas.core.logging import get_logger
from atlas.core.storage import Lake
from atlas.core.types import AnalystReport, Symbol
from atlas.llm.gateway import LLMGateway
from atlas.orchestration.errors import NodeError, NodeFn, failed_symbols, guarded, integrity_errors
from atlas.orchestration.research_graph import (
    AnalystFn,
    ResearchReports,
    _analyst_work,
    _in_roster_order,
    invoke_untraced,
)
from atlas.orchestration.state import Errors, FundState, Reports, merge_keyed
from atlas.orchestration.team import DayInputs, analyst_slot

_log = get_logger(__name__)
_SYMBOL: TypeAdapter[str] = TypeAdapter(Symbol)
_NAME = re.compile(r"[a-z][a-z0-9_]*")

LIGHT_ANALYST_CLASSES = (NewsAnalyst, QuantAnalyst, TechnicalAnalyst)
"""The analysts of the lightweight path (the brief: news + quant + technical), in graph order."""

LIGHT_ANALYSTS: tuple[str, ...] = tuple(cls.name for cls in LIGHT_ANALYST_CLASSES)
"""The real light team's roster: each analyst's own `name`."""

LIGHT_RESERVED_NODES = frozenset({"prepare", "research", "collect", "join", "publish"})
"""Node names of the light graphs; an analyst may not use one."""


def merge_flags(
    left: Mapping[str, Mapping[str, bool]] | None, right: Mapping[str, Mapping[str, bool]] | None
) -> dict[str, dict[str, bool]]:
    """Merge two `symbol → analyst → low_quality` maps into a new one (a conflicting flag
    raises `OrchestrationError`, as `merge_keyed`)."""
    merged = {symbol: dict(flags) for symbol, flags in (left or {}).items()}
    for symbol, flags in (right or {}).items():
        merged[symbol] = merge_keyed(merged.get(symbol), flags)
    return merged


Flags = Annotated[dict[Symbol, dict[str, bool]], merge_flags]
"""symbol → analyst → whether its report is of low quality, merged across parallel writers."""


class LightState(TypedDict, total=False):
    """The run state: decision day `as_of`, the `symbols` to research, and what the
    subgraphs hand back (`reports`, `flags`, `errors`)."""

    as_of: date
    symbols: list[Symbol]
    reports: Reports
    flags: Flags
    errors: Errors


class LightInput(TypedDict):
    """What the fan-out sends to one subgraph."""

    symbol: Symbol
    as_of: date


class LightOutput(TypedDict, total=False):
    """What one subgraph hands back."""

    reports: Reports
    flags: Flags
    errors: Errors


class LightSymbolState(TypedDict, total=False):
    """One symbol's subgraph state: the input, the analysts' work (`analyst_reports`,
    `low_quality`: analyst → flag) and the output fields."""

    symbol: Symbol
    as_of: date
    analyst_reports: Annotated[dict[str, AnalystReport], merge_keyed]
    low_quality: Annotated[dict[str, bool], merge_keyed]
    reports: Reports
    flags: Flags
    errors: Errors


@dataclass(frozen=True)
class LightTeam:
    """The analysts of the lightweight path (name → analyst, run in parallel, in this order).
    Names are node names: `[a-z][a-z0-9_]*`, not one of `LIGHT_RESERVED_NODES`. Read-only."""

    analysts: Mapping[str, AnalystFn]

    def __post_init__(self) -> None:
        if not self.analysts:
            raise ValueError("a light research team needs at least one analyst")
        for name in self.analysts:
            if not _NAME.fullmatch(name) or name in LIGHT_RESERVED_NODES:
                raise ValueError(
                    f"analyst name {name!r} must match [a-z][a-z0-9_]* and not be one of "
                    f"{sorted(LIGHT_RESERVED_NODES)}"
                )
        object.__setattr__(self, "analysts", MappingProxyType(dict(self.analysts)))


@dataclass(frozen=True)
class LightResearch:
    """The result of one run on decision day `day`: `reports` (symbol → its reports in roster
    order with their low-quality flags, symbols in the order given), `failed` (symbol → its
    errors; a failed symbol has no reports) and every `errors` record. Read-only."""

    day: date
    reports: Mapping[str, ResearchReports]
    failed: Mapping[str, tuple[NodeError, ...]]
    errors: tuple[NodeError, ...] = field(default=())

    def __post_init__(self) -> None:
        object.__setattr__(self, "reports", MappingProxyType(dict(self.reports)))
        object.__setattr__(self, "failed", MappingProxyType(dict(self.failed)))

    @property
    def integrity_errors(self) -> tuple[NodeError, ...]:
        """The errors that make the run untrustworthy (`LookAheadError`, `CacheMiss`)."""
        return integrity_errors(self.errors)


# --- the subgraph -----------------------------------------------------------------------------


def _join(state: LightSymbolState) -> dict[str, Any]:
    """Wait for every analyst (the node has an edge from each)."""
    return {}


def _publisher(roster: tuple[str, ...]) -> NodeFn[LightSymbolState]:
    def publish(state: LightSymbolState) -> dict[str, Any]:
        """Hand the symbol's reports and flags (roster order) to the run state."""
        symbol = state["symbol"]
        flags = state.get("low_quality") or {}
        reports = _in_roster_order(state["analyst_reports"], roster)
        return {
            "reports": {symbol: reports},
            "flags": {symbol: {name: bool(flags.get(name, False)) for name in reports}},
        }

    return publish


def _publish_unless_failed(state: LightSymbolState) -> str:
    return END if state.get("errors") else "publish"


def build_light_subgraph(
    team: LightTeam, *, limiter: threading.Semaphore | None = None
) -> CompiledStateGraph[LightSymbolState, None, LightInput, LightOutput]:
    """The compiled subgraph of `team` for one symbol; `limiter` bounds the agent calls
    running at once."""
    graph = StateGraph(LightSymbolState, input_schema=LightInput, output_schema=LightOutput)
    for name, run in team.analysts.items():
        graph.add_node(name, guarded(name, _analyst_work(name, run), limiter=limiter))
        graph.add_edge(START, name)
    graph.add_node("join", _join)
    graph.add_edge(list(team.analysts), "join")
    graph.add_node("publish", _publisher(tuple(team.analysts)))
    graph.add_conditional_edges("join", _publish_unless_failed, ["publish", END])
    graph.add_edge("publish", END)
    return graph.compile()


# --- the fan-out ------------------------------------------------------------------------------


def _symbols(raw: Iterable[object] | None) -> list[str]:
    """The symbols, validated, each once (first occurrence kept)."""
    out: list[str] = []
    for item in raw or ():
        try:
            symbol = _SYMBOL.validate_python(item)
        except ValidationError as exc:
            raise OrchestrationError(f"light research: invalid symbol {item!r}") from exc
        if symbol not in out:
            out.append(symbol)
    return out


def _check_day(day: object) -> date:
    if not isinstance(day, date) or isinstance(day, datetime):
        raise OrchestrationError(f"as_of must be a date (the decision day), got {day!r}")
    return day


def _prepare(state: LightState) -> dict[str, Any]:
    """Check the decision day and de-duplicate the symbols."""
    _check_day(state.get("as_of"))
    return {"symbols": _symbols(state.get("symbols"))}


def _fan_out(state: LightState) -> list[Send] | str:
    sends = [
        Send("research", {"symbol": symbol, "as_of": state["as_of"]}) for symbol in state["symbols"]
    ]
    return sends or "collect"


def _collect(state: LightState) -> dict[str, Any]:
    """Join the subgraphs; log what was researched and what was dropped."""
    _log.info(
        "light_research_done",
        as_of=str(state["as_of"]),
        queued=len(state["symbols"]),
        researched=len(state.get("reports") or {}),
        dropped=list(failed_symbols(state.get("errors"))),
    )
    return {}


@dataclass(frozen=True)
class LightResearchGraph:
    """The lightweight research run: `builder` (uncompiled) and its `max_concurrency`. The
    agent-call semaphore belongs to the built graph: concurrent runs share its limit."""

    builder: StateGraph[LightState]
    max_concurrency: int

    def compile(self) -> CompiledStateGraph:
        """The compiled graph."""
        return self.builder.compile()

    def mermaid(self) -> str:
        """The graph as a mermaid flowchart, subgraph expanded."""
        return self.compile().get_graph(xray=1).draw_mermaid()

    def run(self, symbols: Iterable[str], day: date) -> LightResearch:
        """Research `symbols` (de-duplicated, in the order given) on decision day `day`;
        `OrchestrationError` for a bad day or symbol, before any agent runs."""
        queue = _symbols(symbols)
        _check_day(day)
        inputs: dict[str, Any] = {"as_of": day, "symbols": queue}
        out = cast(
            Mapping[str, Any],
            invoke_untraced(
                self.compile(),
                cast(FundState, inputs),  # the helper is typed for the fund graph's state
                {"max_concurrency": self.max_concurrency},
            ),
        )
        found: Mapping[str, Mapping[str, AnalystReport]] = out.get("reports") or {}
        flags: Mapping[str, Mapping[str, bool]] = out.get("flags") or {}
        errors = tuple(out.get("errors") or ())
        reports = {
            symbol: ResearchReports(
                found[symbol],
                low_quality=frozenset(n for n, low in flags.get(symbol, {}).items() if low),
            )
            for symbol in queue
            if symbol in found
        }
        failed = {
            symbol: tuple(e for e in errors if e.symbol == symbol)
            for symbol in failed_symbols(errors)
        }
        return LightResearch(day=day, reports=reports, failed=failed, errors=errors)


def build_light_research_graph(team: LightTeam, *, max_concurrency: int) -> LightResearchGraph:
    """The lightweight research run of `team`: `prepare` → one subgraph per symbol (`Send`) →
    `collect`; at most `max_concurrency` agent calls at once and symbols in flight."""
    if max_concurrency < 1:
        raise ValueError(f"max_concurrency must be at least 1, got {max_concurrency}")
    limiter = threading.BoundedSemaphore(max_concurrency)
    graph = StateGraph(LightState)
    graph.add_node("prepare", _prepare)
    graph.add_node("research", build_light_subgraph(team, limiter=limiter))
    graph.add_node("collect", _collect)
    graph.add_edge(START, "prepare")
    graph.add_conditional_edges("prepare", _fan_out, ["research", "collect"])
    graph.add_edge("research", "collect")
    graph.add_edge("collect", END)
    return LightResearchGraph(builder=graph, max_concurrency=max_concurrency)


def light_research_team(
    lake: Lake,
    gateway: LLMGateway,
    *,
    config: AtlasConfig | None = None,
    prompts: PromptRegistry | None = None,
    memory: AgentMemory | None = None,
    traces: TraceStore | None = None,
    audit: AuditLog | None = None,
    clock: Clock | None = None,
    inputs: DayInputs | None = None,
) -> LightTeam:
    """The real light team on `lake`: the news, quant and technical analysts (roster
    `LIGHT_ANALYSTS`) on the Stage 35 slots; the technical analyst gets the day's regime and the
    quant analyst the day's `QuantInputs` from `inputs` (default `DayInputs.from_lake`). The
    keyword arguments go to every agent; `memory` is recalled by every agent."""
    cfg = config if config is not None else AtlasConfig()
    day = inputs if inputs is not None else DayInputs.from_lake(lake, cfg)
    analysts: dict[str, AnalystFn] = {}
    for cls in LIGHT_ANALYST_CLASSES:
        agent = cls(gateway, config=cfg, prompts=prompts, traces=traces, audit=audit, clock=clock)
        analysts[cls.name] = analyst_slot(
            agent,
            day.views,
            regime=day.regime if cls is TechnicalAnalyst else None,
            quant=day.quant if cls is QuantAnalyst else None,
            memory=memory,
        )
    return LightTeam(analysts=analysts)


__all__ = [
    "LIGHT_ANALYSTS",
    "LIGHT_ANALYST_CLASSES",
    "LIGHT_RESERVED_NODES",
    "LightInput",
    "LightOutput",
    "LightResearch",
    "LightResearchGraph",
    "LightState",
    "LightSymbolState",
    "LightTeam",
    "build_light_research_graph",
    "build_light_subgraph",
    "light_research_team",
    "merge_flags",
]
