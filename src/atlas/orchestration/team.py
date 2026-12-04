"""The real research team (Stage 35): the five Stage 29-34 analysts and the debate in the slots
of the Stage 28 research graph (`ResearchTeam`); the director stays the stub until Stage 36.

**Slots.** `analyst_slot(agent, view_for, ...)` turns an agent into an `AnalystFn`: for a task
(symbol, decision day) it runs `agent.run(AgentContext(view_for(day), memory=..., inputs=...))`
and returns the report. The inputs are the symbol and, when the slot is given their providers,
the day's `RegimeState` (`inputs["regime"]`, read by the technical analyst) and `QuantInputs`
(`inputs["quant"]`, read by the quant analyst). `debate_slot(protocol, view_for, ...)` runs the
debate protocol on the reports (and the day's `MacroOutlook`, when given an outlook provider) and
returns its transcript. Slots compose: the acceptance test builds a team whose analysts each
read their own recorded fixture.

**The day's inputs** (`DayInputs`, plan D9) are computed once per decision day for every symbol
of the fan-out: the day's `DataView` (shared, so its read caches serve every symbol), regime
(`regime_at`) and `QuantInputs` (`load_quant_inputs`). Each is a `DayCache`: thread-safe (a
per-day lock makes parallel branches wait for the one computation), bounded (least recently used
day dropped first, `agents.debate.day_inputs_cache_days`), a failure cached for the day and
re-raised to each consumer with its own traceback. Kept outside the checkpointed graph state: a
resumed run recomputes them (deterministic for the same lake and day).

**Failures.** A `QuantInputs` failure fails the quant analyst (the graph then drops the symbol:
fail safe). A regime `DataError` (no benchmark history) is logged and the analyst runs without a
regime: it computes the regime itself and turns the same error into a `gap:` item (Stage 30's
documented path); any other regime failure (`LookAheadError`, a bug) fails the analyst. A macro
outlook failure fails the debate.
"""

import threading
from collections import OrderedDict
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import date
from types import TracebackType
from typing import Any, Protocol

from atlas.agents.context import AgentContext
from atlas.agents.debate import DebateProtocol
from atlas.agents.debate.store import DebateStore
from atlas.agents.memory.retrieval import AgentMemory
from atlas.agents.prompting import PromptRegistry
from atlas.agents.research import (
    FundamentalAnalyst,
    MacroOutlookCache,
    NewsAnalyst,
    QuantAnalyst,
    SentimentAnalyst,
    TechnicalAnalyst,
)
from atlas.agents.trace import TraceStore
from atlas.core.audit import AuditLog
from atlas.core.clock import Clock
from atlas.core.config import AtlasConfig
from atlas.core.errors import ConfigError, DataError
from atlas.core.logging import get_logger
from atlas.core.storage import Lake
from atlas.core.types import AnalystReport, DebateTranscript, MacroOutlook
from atlas.data.view import DataView
from atlas.llm.gateway import LLMGateway
from atlas.orchestration.research_graph import AnalystFn, DebateFn, ResearchTask, ResearchTeam
from atlas.orchestration.stubs import stub_director
from atlas.quant.agent_inputs import QuantInputs, load_quant_inputs
from atlas.quant.regime.loader import regime_at
from atlas.quant.regime.state import RegimeState

_log = get_logger(__name__)

ANALYST_CLASSES = (
    FundamentalAnalyst,
    TechnicalAnalyst,
    NewsAnalyst,
    SentimentAnalyst,
    QuantAnalyst,
)
"""The research analysts of spec §6 (Stages 29-32, 34), in graph order."""

RESEARCH_ANALYSTS: tuple[str, ...] = tuple(cls.name for cls in ANALYST_CLASSES)
"""The real team's roster: each analyst's own `name`, which its report states (the graph
checks `report.analyst` against the roster name)."""

ViewFn = Callable[[date], DataView]
"""The `DataView` of a decision day."""
RegimeFn = Callable[[date], RegimeState]
"""The `RegimeState` of a decision day."""
QuantFn = Callable[[date], QuantInputs]
"""The `QuantInputs` of a decision day."""
OutlookFn = Callable[[DataView], MacroOutlook]
"""The `MacroOutlook` of a view's decision."""


class AgentResult(Protocol):
    """What an analyst run returns (`AgentOutput`): its `output`, the report."""

    @property
    def output(self) -> AnalystReport: ...


class ResearchAgent(Protocol):
    """What an analyst slot runs: an agent with a `name` and `run` (`BaseAgent`)."""

    @property
    def name(self) -> str: ...

    def run(self, ctx: AgentContext) -> AgentResult: ...


# --- the day's inputs -------------------------------------------------------------------------


@dataclass
class _Entry[T]:
    """One day of a `DayCache`: its lock (one computation at a time) and its value or the
    exception that stopped the computation."""

    lock: threading.Lock = field(default_factory=threading.Lock)
    done: bool = False
    value: T | None = None
    error: BaseException | None = None
    traceback: TracebackType | None = None


class DayCache[T]:
    """`compute(day)` once per decision day for all its consumers (module docstring).

    The first caller of a day computes it; every later or concurrent caller of that day gets the
    same object. A computation that fails is cached as its exception and re-raised to every
    consumer of the day (from the computation's own traceback); `invalidate(day)` forgets a day.
    At most `size` days are kept, the least recently used dropped first. `name` labels the logs.
    Thread-safe. Calling the cache is `get`.
    """

    def __init__(self, compute: Callable[[date], T], *, size: int, name: str) -> None:
        if isinstance(size, bool) or not isinstance(size, int) or size < 1:
            raise ConfigError(f"DayCache size must be a positive integer, got {size!r}")
        self._compute = compute
        self._size = size
        self._name = name
        self._lock = threading.Lock()
        self._entries: OrderedDict[date, _Entry[T]] = OrderedDict()

    @property
    def size(self) -> int:
        """The most decision days kept."""
        return self._size

    @property
    def name(self) -> str:
        """The input's name (in the logs)."""
        return self._name

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)

    def __contains__(self, day: object) -> bool:
        with self._lock:
            return day in self._entries

    def days(self) -> tuple[date, ...]:
        """The decision days kept, least recently used first."""
        with self._lock:
            return tuple(self._entries)

    def _entry(self, day: date) -> _Entry[T]:
        with self._lock:
            entry = self._entries.get(day)
            if entry is None:
                entry = _Entry()
                self._entries[day] = entry
                while len(self._entries) > self._size:
                    self._entries.popitem(last=False)
            else:
                self._entries.move_to_end(day)
            return entry

    def get(self, day: date) -> T:
        """The input of `day` (see the class docstring)."""
        entry = self._entry(day)
        with entry.lock:
            if not entry.done:
                try:
                    entry.value = self._compute(day)
                except Exception as exc:  # cached for every consumer of the day, re-raised
                    entry.error, entry.traceback = exc, exc.__traceback__
                entry.done = True
                _log.info(
                    "team.day_input_computed",
                    input=self._name,
                    day=day.isoformat(),
                    failed=entry.error is not None,
                )
            if entry.error is not None:
                # From the computation's own traceback each time: re-raising the one object
                # would otherwise add every consumer's frames to it.
                raise entry.error.with_traceback(entry.traceback)
            return entry.value  # type: ignore[return-value]

    __call__ = get

    def invalidate(self, day: date) -> bool:
        """Forget `day`; whether it was kept."""
        with self._lock:
            return self._entries.pop(day, None) is not None


@dataclass(frozen=True)
class DayInputs:
    """The day's shared inputs of a research run on one lake (module docstring): `views`,
    `regime` and `quant`, each a `DayCache` keyed by the decision day."""

    views: DayCache[DataView]
    regime: DayCache[RegimeState]
    quant: DayCache[QuantInputs]

    @classmethod
    def from_lake(cls, lake: Lake, config: AtlasConfig, *, size: int | None = None) -> "DayInputs":
        """The inputs read from `lake` with `config` (views at `config`'s decision time);
        `size` defaults to `agents.debate.day_inputs_cache_days`."""
        days = config.agents.debate.day_inputs_cache_days if size is None else size
        views: DayCache[DataView] = DayCache(
            lambda day: DataView(lake, day, config), size=days, name="view"
        )
        return cls(
            views=views,
            regime=DayCache(lambda day: regime_at(views(day)), size=days, name="regime"),
            quant=DayCache(
                lambda day: load_quant_inputs(lake, views(day)), size=days, name="quant"
            ),
        )


# --- slots ------------------------------------------------------------------------------------


def _regime_or_none(regime: RegimeFn, day: date, who: str) -> RegimeState | None:
    """The day's regime, or `None` (logged) when it cannot be computed for want of data: the
    agent then computes it itself and records the gap (module docstring)."""
    try:
        return regime(day)
    except DataError as exc:
        _log.warning("team.regime_unavailable", analyst=who, day=day.isoformat(), error=str(exc))
        return None


def analyst_slot(
    agent: ResearchAgent,
    view_for: ViewFn,
    *,
    regime: RegimeFn | None = None,
    quant: QuantFn | None = None,
    memory: AgentMemory | None = None,
) -> AnalystFn:
    """`agent` as a research-graph analyst (module docstring): the task's symbol, plus the
    day's regime and `QuantInputs` when their providers are given, on `view_for(day)`."""

    def run(task: ResearchTask) -> AnalystReport:
        inputs: dict[str, Any] = {"symbol": task.symbol}
        if regime is not None:
            state = _regime_or_none(regime, task.as_of, agent.name)
            if state is not None:
                inputs["regime"] = state
        if quant is not None:
            inputs["quant"] = quant(task.as_of)
        ctx = AgentContext(view_for(task.as_of), memory=memory, inputs=inputs)
        return agent.run(ctx).output

    run.__name__ = agent.name
    return run


def debate_slot(
    protocol: DebateProtocol,
    view_for: ViewFn,
    *,
    outlook: OutlookFn | None = None,
    memory: AgentMemory | None = None,
) -> DebateFn:
    """The debate `protocol` as the research graph's debate: the reports (roster order) and
    the day's outlook (when `outlook` is given) → the scored transcript."""

    def run(task: ResearchTask, reports: Mapping[str, AnalystReport]) -> DebateTranscript:
        view = view_for(task.as_of)
        day_outlook = None if outlook is None else outlook(view)
        result = protocol.run(view, task.symbol, reports, outlook=day_outlook, memory=memory)
        return result.transcript

    run.__name__ = "debate"
    return run


def research_team(
    lake: Lake,
    gateway: LLMGateway,
    *,
    config: AtlasConfig | None = None,
    prompts: PromptRegistry | None = None,
    memory: AgentMemory | None = None,
    traces: TraceStore | None = None,
    audit: AuditLog | None = None,
    clock: Clock | None = None,
    macro: MacroOutlookCache | None = None,
    store: DebateStore | None = None,
    inputs: DayInputs | None = None,
) -> ResearchTeam:
    """The real research team on `lake` (module docstring): the five analysts (roster
    `RESEARCH_ANALYSTS`), the debate (`DebateProtocol`, saving transcripts to `store` when
    given, with the day's outlook from `macro` when given) and the stub director. The keyword
    arguments `config`, `prompts`, `traces`, `audit` and `clock` go to every agent; `memory` is
    recalled by every agent; `inputs` (default `DayInputs.from_lake(lake, config)`) holds the
    day's views, regime and `QuantInputs`."""
    cfg = config if config is not None else AtlasConfig()
    day = inputs if inputs is not None else DayInputs.from_lake(lake, cfg)
    common: dict[str, Any] = {
        "config": cfg,
        "prompts": prompts,
        "traces": traces,
        "audit": audit,
        "clock": clock,
    }
    analysts: dict[str, AnalystFn] = {}
    for cls in ANALYST_CLASSES:
        agent = cls(gateway, **common)
        analysts[cls.name] = analyst_slot(
            agent,
            day.views,
            regime=day.regime if cls is TechnicalAnalyst else None,
            quant=day.quant if cls is QuantAnalyst else None,
            memory=memory,
        )
    outlook: OutlookFn | None = None
    if macro is not None:
        cache = macro

        def outlook(view: DataView) -> MacroOutlook:
            state = _regime_or_none(day.regime, view.day, "macro_economist")
            return cache.get(view, regime=state, memory=memory).output

    protocol = DebateProtocol(gateway, store=store, **common)
    return ResearchTeam(
        analysts=analysts,
        debate=debate_slot(protocol, day.views, outlook=outlook, memory=memory),
        director=stub_director,
    )


__all__ = [
    "ANALYST_CLASSES",
    "RESEARCH_ANALYSTS",
    "AgentResult",
    "DayCache",
    "DayInputs",
    "OutlookFn",
    "QuantFn",
    "RegimeFn",
    "ResearchAgent",
    "ViewFn",
    "analyst_slot",
    "debate_slot",
    "research_team",
]
