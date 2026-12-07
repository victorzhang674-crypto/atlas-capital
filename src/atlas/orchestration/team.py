"""The real research team (Stages 35-36): the five Stage 29-34 analysts, the debate and the
Research Director in the slots of the Stage 28 research graph (`ResearchTeam`).

**Slots.** `analyst_slot(agent, view_for, ...)` turns an agent into an `AnalystFn`: for a task
(symbol, decision day) it runs `agent.run(AgentContext(view_for(day), memory=..., inputs=...))` and
returns the report with its review status (`AnalystResult`: `low_quality` when the report still
failed its checks after the repair turn; Phase 4 checkpoint, Codex audit A8). The inputs are the
symbol and, when the slot is given their providers, the day's `RegimeState` (`inputs["regime"]`,
read by the technical analyst) and `QuantInputs` (`inputs["quant"]`, read by the quant analyst).
`debate_slot(protocol, view_for, ...)` runs the debate protocol on the reports (and the day's
`MacroOutlook`, when given an outlook provider) and returns its transcript; the flagged reports
(`ResearchReports.low_quality`) and a low-quality outlook (`macro`) are discounted in the debate.
`director_slot(director, view_for, registry, ...)` runs the Research Director on the reports and the
transcript and publishes its thesis (below). Slots compose: the acceptance test builds a team whose
analysts each read their own recorded fixture.

**The Director slot** (Stage 36, plan D7, D10). For a task it (1) returns the thesis already
published for that symbol and day (a graph resumed after a kill writes nothing twice); (2) reviews
the symbol's ACTIVE thesis by code, as the daily evaluation does: a kill criterion hit or an
expired horizon finishes it (INVALIDATED / EXPIRED) and the Director starts afresh, otherwise it
shows the Director the prior thesis and its review so that it revises; (3) runs the agent
(`ResearchDirector`) with the day's macro outlook when `outlook` is given; (4) **refuses a draft
that still fails its checks after the repair turn** (`ThesisError`: the graph drops the symbol,
nothing is published: failing safe means no new risk; the agent itself returns such a draft as
`low_quality` with its conviction capped); (5) publishes it in the registry (a revision keeps the
thesis id and entry), emits the `Prediction` into the registry's prediction table, and (6) records
one memory episode (the debate digest and the decision, timed at the decision cutoff), last, so a
failed publish leaves no episode.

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
from atlas.agents.debate.evidence import MACRO
from atlas.agents.debate.store import DebateStore
from atlas.agents.director import (
    ResearchDirector,
    build_thesis,
    debate_digest,
    episode_id_for,
    publication_note,
)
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
from atlas.agents.thesis.context import kill_context, latest_close, next_earnings
from atlas.agents.thesis.prediction import thesis_prediction
from atlas.agents.thesis.registry import ThesisRecord, ThesisRegistry
from atlas.agents.thesis.review import ReviewAction, ReviewReport, initial_review_due, review
from atlas.agents.trace import TraceStore
from atlas.core.audit import AuditLog
from atlas.core.calendar import TradingCalendar
from atlas.core.clock import Clock
from atlas.core.config import AtlasConfig
from atlas.core.errors import ConfigError, DataError, ThesisError
from atlas.core.logging import get_logger
from atlas.core.run_context import current_run_context
from atlas.core.storage import Lake
from atlas.core.types import (
    AnalystReport,
    DebateTranscript,
    InvestmentThesis,
    MacroOutlook,
    ThesisStatus,
)
from atlas.data.view import DataView
from atlas.llm.gateway import LLMGateway
from atlas.orchestration.research_graph import (
    AnalystFn,
    AnalystResult,
    DebateFn,
    DirectorFn,
    ResearchReports,
    ResearchTask,
    ResearchTeam,
)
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


class AgentResult(Protocol):
    """What an analyst run returns (`AgentOutput`): its `output`, the report, and whether it is
    `low_quality`."""

    @property
    def output(self) -> AnalystReport: ...

    @property
    def low_quality(self) -> bool: ...


class OutlookResult(Protocol):
    """What the macro outlook cache returns (`AgentOutput`): the outlook and its review status."""

    @property
    def output(self) -> MacroOutlook: ...

    @property
    def low_quality(self) -> bool: ...


OutlookFn = Callable[[DataView], MacroOutlook | OutlookResult]
"""The `MacroOutlook` of a view's decision, bare (it passed) or with its review status."""


def _outlook_of(result: MacroOutlook | OutlookResult) -> tuple[MacroOutlook, bool]:
    """The outlook and whether it is of low quality."""
    if isinstance(result, MacroOutlook):
        return result, False
    return result.output, bool(result.low_quality)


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

    def run(task: ResearchTask) -> AnalystResult:
        inputs: dict[str, Any] = {"symbol": task.symbol}
        if regime is not None:
            state = _regime_or_none(regime, task.as_of, agent.name)
            if state is not None:
                inputs["regime"] = state
        if quant is not None:
            inputs["quant"] = quant(task.as_of)
        ctx = AgentContext(view_for(task.as_of), memory=memory, inputs=inputs)
        result = agent.run(ctx)
        return AnalystResult(report=result.output, low_quality=result.low_quality)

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
        low = set(reports.low_quality) if isinstance(reports, ResearchReports) else set()
        day_outlook = None
        if outlook is not None:
            day_outlook, outlook_low = _outlook_of(outlook(view))
            if outlook_low:
                low.add(MACRO)
        result = protocol.run(
            view,
            task.symbol,
            reports,
            outlook=day_outlook,
            memory=memory,
            low_quality=frozenset(low),
        )
        return result.transcript

    run.__name__ = "debate"
    return run


def _prior_and_review(
    registry: ThesisRegistry,
    view: DataView,
    symbol: str,
    *,
    config: AtlasConfig,
    calendar: TradingCalendar,
) -> tuple[ThesisRecord | None, ReviewReport | None]:
    """The symbol's ACTIVE thesis and today's review of it, after applying the review's
    verdict: a thesis that a kill criterion hit or whose horizon passed is finished
    (INVALIDATED / EXPIRED) and the Director then starts a new one (no prior)."""
    current = registry.current(symbol)
    if current is None or current.status is not ThesisStatus.ACTIVE:
        return None, None
    if current.thesis.as_of > view.day:
        raise ThesisError(
            f"{symbol}: a thesis of {current.thesis.as_of} is newer than the day {view.day}"
        )
    context = kill_context(
        view,
        symbol,
        direction=current.thesis.direction,
        entry_price=current.entry_price,
        entry_day=current.entry_day,
    )
    report = review(current, context, config=config.agents.director, calendar=calendar)
    if report.action is ReviewAction.INVALIDATE:
        registry.transition(
            current.thesis.id, ThesisStatus.INVALIDATED, day=view.day, reason=report.detail
        )
        return None, None
    if report.action is ReviewAction.EXPIRE:
        registry.transition(
            current.thesis.id, ThesisStatus.EXPIRED, day=view.day, reason=report.detail
        )
        return None, None
    return current, report


def director_slot(
    director: ResearchDirector,
    view_for: ViewFn,
    registry: ThesisRegistry,
    *,
    outlook: OutlookFn | None = None,
    memory: AgentMemory | None = None,
    config: AtlasConfig | None = None,
    calendar: TradingCalendar | None = None,
) -> DirectorFn:
    """The Research Director as the research graph's director (module docstring)."""
    cfg = config if config is not None else AtlasConfig()
    cal = calendar if calendar is not None else TradingCalendar(config=cfg.calendar)

    def complete(
        record: ThesisRecord, view: DataView, debate: DebateTranscript, *, run_id: str | None
    ) -> None:
        """Emit the prediction of the published `record` and record its one memory episode,
        each only when not stored yet: a run killed after publishing is completed on resume
        (audit A1), never written twice."""
        registry.add_prediction(  # idempotent: False when the prediction id is stored
            record.thesis.id,
            record.version,
            thesis_prediction(
                record.thesis,
                view.as_of.cutoff,
                version=record.version,
                edge_band=cfg.agents.director.edge_band,
            ),
        )
        if memory is None:
            return
        episode_id = episode_id_for(record.thesis.id, record.version)
        if memory.store.episode(episode_id) is not None:
            return
        memory.record_episode(
            director.name,
            debate_digest(debate),
            {
                "direction": record.thesis.direction.value,
                "conviction": record.thesis.conviction,
                "horizon_days": record.thesis.horizon_days,
                "thesis_id": record.thesis.id,
                "version": record.version,
            },
            created_at=view.as_of.cutoff,
            symbol=record.thesis.ticker,
            run_id=run_id,
            episode_id=episode_id,
        )

    def run(
        task: ResearchTask, reports: Mapping[str, AnalystReport], debate: DebateTranscript
    ) -> InvestmentThesis:
        existing = registry.for_day(task.symbol, task.as_of)
        if existing is not None:
            _log.info("team.thesis_resumed", symbol=task.symbol, day=task.as_of.isoformat())
            run = current_run_context()
            complete(
                existing,
                view_for(task.as_of),
                debate,
                run_id=run.run_id if run is not None else None,
            )
            return existing.thesis
        view = view_for(task.as_of)
        prior, prior_review = _prior_and_review(
            registry, view, task.symbol, config=cfg, calendar=cal
        )
        inputs: dict[str, Any] = {"symbol": task.symbol, "reports": reports, "debate": debate}
        if outlook is not None:
            inputs["outlook"] = _outlook_of(outlook(view))[0]
        if prior is not None:
            inputs["prior"], inputs["review"] = prior, prior_review
        ctx = AgentContext(view, memory=memory, inputs=inputs)
        result = director.run(ctx)
        if result.low_quality:
            problems = "; ".join((*result.problems, *result.citations.describe().splitlines()))
            raise ThesisError(
                f"{task.symbol}: the Director's draft still fails its checks after the repair "
                f"turn, nothing published: {problems}"
            )
        draft = result.output
        thesis = build_thesis(draft, symbol=task.symbol, as_of=task.as_of)
        record = registry.publish(
            thesis,
            entry_price=latest_close(view, task.symbol),
            entry_day=task.as_of,
            review_due=initial_review_due(
                task.as_of, thesis.horizon_days, next_earnings(view, task.symbol), cal
            ),
            run_id=ctx.run_id,
            note=publication_note(draft),
        )
        complete(record, view, debate, run_id=ctx.run_id)
        return record.thesis

    run.__name__ = "director"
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
    registry: ThesisRegistry | None = None,
) -> ResearchTeam:
    """The real research team on `lake` (module docstring): the five analysts (roster
    `RESEARCH_ANALYSTS`), the debate (`DebateProtocol`, saving transcripts to `store` when
    given, with the day's outlook from `macro` when given) and the Research Director (publishing
    to `registry`, default a new in-memory `ThesisRegistry`). The keyword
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

        def outlook(view: DataView) -> OutlookResult:
            state = _regime_or_none(day.regime, view.day, "macro_economist")
            return cache.get(view, regime=state, memory=memory)

    protocol = DebateProtocol(gateway, store=store, **common)
    director = ResearchDirector(gateway, **common)
    return ResearchTeam(
        analysts=analysts,
        debate=debate_slot(protocol, day.views, outlook=outlook, memory=memory),
        director=director_slot(
            director,
            day.views,
            registry if registry is not None else ThesisRegistry(clock=clock),
            outlook=outlook,
            memory=memory,
            config=cfg,
        ),
    )


__all__ = [
    "ANALYST_CLASSES",
    "RESEARCH_ANALYSTS",
    "AgentResult",
    "DayCache",
    "DayInputs",
    "OutlookFn",
    "OutlookResult",
    "QuantFn",
    "RegimeFn",
    "ResearchAgent",
    "ViewFn",
    "analyst_slot",
    "debate_slot",
    "director_slot",
    "research_team",
]
