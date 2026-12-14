"""The pod framework (Stage 38, plan D3): what every strategy pod is and has.

A pod is a mandate (`PodMandate`: sides, max names, max gross, view horizons) on a universe, a
risk budget, a rebalance schedule, its own sub-book (`PodBook`) and a P&L track (`PodPnLTracker`),
and a `propose(ctx)` that returns a `PodProposal` inside its mandate.

`Pod.propose_report` is a template method: the subclass drafts (`draft`), the base applies the
mandate (`atlas.agents.pods.mandate.apply_mandate`), logs every clip, records one `PROPOSAL` audit
event when it has an `AuditLog`, and returns the proposal with its clips. A proposal's id is a
digest of the pod id and the day, so a replay writes the same id.

Units: book weights are signed fractions of NAV (0.05 = 5% long, -0.03 = 3% short); NAV marks
and P&L are `Decimal` in the base currency; drawdown is a fraction (-0.08 = 8% below the
high-water mark). Before Stage 52 (accounting) the caller supplies the book and the marks:
`PodBook.from_positions` and `PodPnLTracker.mark` are the hooks it fills.
"""

import hashlib
import math
from abc import ABC, abstractmethod
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Protocol, runtime_checkable

from ulid import ULID

from atlas.agents.memory.retrieval import AgentMemory
from atlas.agents.pods.mandate import Clip, apply_mandate
from atlas.agents.thesis.registry import ThesisRegistry
from atlas.core.audit import AuditLog, EventType
from atlas.core.calendar import TradingCalendar
from atlas.core.config import PodConfig, PodMandate
from atlas.core.errors import AtlasError, DataError
from atlas.core.logging import get_logger
from atlas.core.run_context import current_run_context
from atlas.core.types import IdPrefix, MacroOutlook, PodProposal, Position
from atlas.core.types.base import FrozenDict
from atlas.core.types.instruments import normalize_symbol
from atlas.data.view import DataView
from atlas.quant.regime.state import RegimeState

_log = get_logger(__name__)


@dataclass(frozen=True)
class PodBook:
    """The positions attributed to pod `pod` on `as_of`: `weights` maps a symbol to its signed
    weight (fraction of NAV; shorts negative). Weights are finite and non-zero (a flat name is
    simply absent); symbols are normalised."""

    pod: str
    as_of: date
    weights: Mapping[str, float] = field(default_factory=lambda: FrozenDict({}))

    def __post_init__(self) -> None:
        clean: dict[str, float] = {}
        for raw, weight in self.weights.items():
            symbol = normalize_symbol(raw)
            if isinstance(weight, bool) or not isinstance(weight, (int, float)):
                raise ValueError(f"{self.pod}: weight of {symbol} must be a number, got {weight!r}")
            if not math.isfinite(weight) or weight == 0:
                raise ValueError(f"{self.pod}: weight of {symbol} must be finite and non-zero")
            if symbol in clean:
                raise ValueError(f"{self.pod}: {symbol} appears twice in the book")
            clean[symbol] = float(weight)
        object.__setattr__(self, "weights", FrozenDict(dict(sorted(clean.items()))))

    @classmethod
    def empty(cls, pod: str, as_of: date) -> "PodBook":
        """A book with no positions."""
        return cls(pod, as_of, {})

    @classmethod
    def from_positions(
        cls,
        pod: str,
        as_of: date,
        positions: Iterable[Position],
        *,
        prices: Mapping[str, Decimal],
        nav: Decimal,
    ) -> "PodBook":
        """The book of `pod` from fund `positions` (only those tagged with `pod`; flat ones are
        left out): weight = quantity x price / `nav`. The hook Stage 52's ledger calls. A held
        symbol with no price raises `DataError`; `nav` must be positive."""
        if not (nav.is_finite() and nav > 0):
            raise ValueError(f"{pod}: NAV must be positive and finite, got {nav}")
        weights: dict[str, float] = {}
        for position in positions:
            if position.pod != pod or position.quantity == 0:
                continue
            price = prices.get(position.symbol)
            if price is None:
                raise DataError(f"{pod}: no price for held {position.symbol} on {as_of}")
            value = position.quantity * price / nav
            weights[position.symbol] = weights.get(position.symbol, 0.0) + float(value)
        return cls(pod, as_of, {s: w for s, w in weights.items() if w != 0})

    @property
    def held(self) -> frozenset[str]:
        """The symbols held."""
        return frozenset(self.weights)

    def side(self, symbol: str) -> int:
        """+1 when `symbol` is held long, -1 short, 0 when it is not held."""
        weight = self.weights.get(normalize_symbol(symbol), 0.0)
        return (weight > 0) - (weight < 0)

    @property
    def gross(self) -> float:
        """Sum of |weight| (fraction of NAV)."""
        return math.fsum(abs(w) for w in self.weights.values())

    @property
    def net(self) -> float:
        """Sum of weights (fraction of NAV)."""
        return math.fsum(self.weights.values())


@dataclass(frozen=True)
class PodPnL:
    """A pod's performance on `as_of`: its NAV-equivalent `nav`, `pnl` since the first mark,
    the `high_water_mark` and the `drawdown` from it (a fraction, <= 0)."""

    as_of: date
    nav: Decimal
    pnl: Decimal
    high_water_mark: Decimal
    drawdown: float


class PodPnLTracker:
    """Daily NAV-equivalent marks of one pod (the hook Stage 52's pod sub-ledgers fill). Each
    mark is positive and on a day after the previous one."""

    def __init__(self) -> None:
        self._history: list[PodPnL] = []

    def mark(self, day: date, nav: Decimal) -> PodPnL:
        """Record the pod's NAV-equivalent on `day` and return its `PodPnL`."""
        if not isinstance(nav, Decimal) or not nav.is_finite() or nav <= 0:
            raise ValueError(f"a pod mark must be a positive finite Decimal, got {nav!r}")
        last = self._history[-1] if self._history else None
        if last is not None and day <= last.as_of:
            raise ValueError(f"mark for {day} is not after the last mark ({last.as_of})")
        first = self._history[0].nav if self._history else nav
        hwm = max(nav, last.high_water_mark) if last is not None else nav
        snapshot = PodPnL(
            as_of=day,
            nav=nav,
            pnl=nav - first,
            high_water_mark=hwm,
            drawdown=float(nav / hwm - 1),
        )
        self._history.append(snapshot)
        return snapshot

    def latest(self) -> PodPnL | None:
        """The last mark, or `None` before the first one."""
        return self._history[-1] if self._history else None

    def history(self) -> tuple[PodPnL, ...]:
        """Every mark, oldest first."""
        return tuple(self._history)


@runtime_checkable
class OutlookLike(Protocol):
    """A macro outlook result (the orchestration's `OutlookResult`): the outlook in `output` and
    whether it still failed its checks after the repair turn (`low_quality`)."""

    @property
    def output(self) -> Any:
        """The `MacroOutlook`."""

    @property
    def low_quality(self) -> bool:
        """True when the outlook failed its checks."""


@dataclass(frozen=True)
class PodContext:
    """What a pod may use to propose on one decision: `view` (its only door to data, point in
    time), the run id, the agent memory (lessons), the thesis `registry`, the day's macro
    `outlook` (a `MacroOutlook`, or a result with `output` and `low_quality`; `None` when there
    is none), `trust` (agent name -> trust weight; Stage 54 fills it), `triggered` (an event
    calls for an off-schedule rebalance) and `regime` (the day's `RegimeState`, computed once a
    day by the orchestration; `None` when it has none: a pod that needs it computes it, Stage
    40)."""

    view: DataView
    run_id: str | None = None
    memory: AgentMemory | None = None
    registry: ThesisRegistry | None = None
    outlook: MacroOutlook | OutlookLike | None = None
    trust: Mapping[str, float] = field(default_factory=lambda: FrozenDict({}))
    triggered: bool = False
    regime: RegimeState | None = None

    def __post_init__(self) -> None:
        for agent, weight in self.trust.items():
            if isinstance(weight, bool) or not isinstance(weight, (int, float)):
                raise ValueError(f"trust of {agent} must be a number, got {weight!r}")
            if not (math.isfinite(weight) and weight > 0):
                raise ValueError(f"trust of {agent} must be finite and positive, got {weight}")
        object.__setattr__(self, "trust", FrozenDict(dict(self.trust)))

    @property
    def day(self) -> date:
        """The decision day (the view's)."""
        return self.view.day


def outlook_of(value: object) -> tuple[MacroOutlook | None, bool]:
    """The `MacroOutlook` in `value` (bare, or a result carrying `output` and `low_quality`) and
    whether it failed its checks (Codex A8: a failed outlook's directional content stays out).
    Anything else raises `TypeError`."""
    if value is None:
        return None, False
    if isinstance(value, MacroOutlook):
        return value, False
    output = getattr(value, "output", None)
    low_quality = getattr(value, "low_quality", None)
    if not isinstance(output, MacroOutlook) or not isinstance(low_quality, bool):
        raise TypeError(
            "outlook must be a MacroOutlook or carry one in `output` with a bool `low_quality`, "
            f"got {type(value).__name__}"
        )
    return output, low_quality


def proposal_id_for(pod: str, day: date) -> str:
    """The id of pod `pod`'s proposal for `day`: a digest, so a replay writes the same id."""
    raw = hashlib.blake2b(f"proposal|{pod}|{day.isoformat()}".encode(), digest_size=16).digest()
    return f"{IdPrefix.PROPOSAL}_{ULID.from_bytes(raw)}"


@dataclass(frozen=True)
class ProposalReport:
    """A pod's proposal after its mandate, the `clips` that made it so, and pod-specific
    `details` (the Fundamental L/S pod: the PM status and the slate)."""

    proposal: PodProposal
    clips: tuple[Clip, ...] = ()
    details: Mapping[str, Any] = field(default_factory=dict)


class Pod(ABC):
    """A strategy pod (see the module docstring). Subclasses implement `draft`."""

    def __init__(
        self,
        pod_id: str,
        config: PodConfig,
        *,
        book: PodBook | None = None,
        tracker: PodPnLTracker | None = None,
        audit: AuditLog | None = None,
    ) -> None:
        if not pod_id or pod_id != pod_id.strip():
            raise ValueError(f"pod id must be a non-empty name, got {pod_id!r}")
        self.pod_id = pod_id
        self.config = config
        self._book = book
        self._tracker = tracker if tracker is not None else PodPnLTracker()
        self._audit = audit
        if book is not None:
            self._check_book(book)

    # --- the pod's terms ------------------------------------------------------------------------

    @property
    def name(self) -> str:
        """The display name."""
        return self.config.name

    @property
    def mandate(self) -> PodMandate:
        """The mandate the pod's proposals are clipped to."""
        return self.config.mandate

    @property
    def risk_budget(self) -> float:
        """The initial share of the fund's risk budget (the CIO reallocates later)."""
        return self.config.risk_budget

    @property
    def rebalance(self) -> str:
        """`daily`, `weekly` or `event`."""
        return self.config.rebalance

    @property
    def universe(self) -> str:
        """The universe id (`data.universes`)."""
        return self.config.universe

    def is_due(self, day: date, calendar: TradingCalendar, *, triggered: bool = False) -> bool:
        """Whether the pod rebalances on session `day`: `daily` every session; `weekly` on the
        first session of each ISO week (a Monday holiday moves it to Tuesday), or when an event
        `triggered`; `event` only when `triggered`. A day that is not a session is never due."""
        if not calendar.is_session(day):
            return False
        if triggered or self.rebalance == "daily":
            return True
        if self.rebalance == "event":
            return False
        week = day.isocalendar()[:2]
        earlier = [d for d in calendar.sessions(date.fromisocalendar(*week, 1), day) if d < day]
        return not earlier

    # --- book and P&L ---------------------------------------------------------------------------

    @property
    def book(self) -> PodBook | None:
        """The pod's current book (`None` before one is set: treated as empty)."""
        return self._book

    def set_book(self, book: PodBook) -> None:
        """Replace the pod's book (Stage 52 attributes the fund's positions to pods)."""
        self._check_book(book)
        self._book = book

    def _check_book(self, book: PodBook) -> None:
        if book.pod != self.pod_id:
            raise ValueError(f"book of pod {book.pod!r} given to pod {self.pod_id!r}")

    def book_on(self, day: date) -> PodBook:
        """The book a proposal on `day` starts from (empty when none is set). A book dated
        after `day` raises `ValueError` (it would be a look ahead)."""
        if self._book is None:
            return PodBook.empty(self.pod_id, day)
        if self._book.as_of > day:
            raise ValueError(f"{self.pod_id}: the book of {self._book.as_of} is after {day}")
        return self._book

    @property
    def audit(self) -> AuditLog | None:
        """Where the pod's `PROPOSAL` events go (None: not recorded)."""
        return self._audit

    @property
    def tracker(self) -> PodPnLTracker:
        """Where the pod's NAV-equivalent marks go."""
        return self._tracker

    def pnl(self) -> PodPnL | None:
        """The pod's latest P&L and drawdown (`None` before the first mark)."""
        return self._tracker.latest()

    def diagnostics(self) -> Mapping[str, Any]:
        """The pod's signal statistics for reporting (Stage 39, plan D8): plain JSON values,
        read only. The base has none (an empty mapping); a pod that has them returns those of
        its latest draft."""
        return FrozenDict({})

    # --- proposing ------------------------------------------------------------------------------

    @abstractmethod
    def draft(self, ctx: PodContext) -> ProposalReport:
        """The pod's proposal before its mandate is applied (with any details to report)."""

    def universe_members(self, ctx: PodContext) -> frozenset[str]:
        """The pod universe's members on the decision day, point in time."""
        return frozenset(ctx.view.universe(self.universe))

    def propose_report(self, ctx: PodContext) -> ProposalReport:
        """`draft`, then the mandate (clips logged), then the `PROPOSAL` audit event. A pod
        with an `AuditLog` needs an active run context, checked before drafting (an LLM pod
        would otherwise spend on a proposal it cannot record)."""
        if self._audit is not None and current_run_context() is None:
            raise AtlasError(
                f"{self.pod_id}: proposing with an audit log needs an active run context"
            )
        drafted = self.draft(ctx)
        if drafted.proposal.pod != self.pod_id or drafted.proposal.as_of != ctx.day:
            raise ValueError(
                f"{self.pod_id}: the draft is pod {drafted.proposal.pod!r} on "
                f"{drafted.proposal.as_of}, not {self.pod_id!r} on {ctx.day}"
            )
        result = apply_mandate(
            drafted.proposal,
            self.mandate,
            universe=self.universe_members(ctx),
            book=self.book_on(ctx.day),
        )
        for clip in result.clips:
            _log.warning(
                "pod.mandate_clip",
                pod=self.pod_id,
                as_of=ctx.day.isoformat(),
                ticker=clip.ticker,
                rule=clip.rule.value,
                detail=clip.detail,
            )
        report = ProposalReport(
            proposal=result.proposal,
            clips=drafted.clips + result.clips,
            details=drafted.details,
        )
        if self._audit is not None:
            self._audit.record(
                EventType.PROPOSAL,
                self.pod_id,
                {
                    "proposal": report.proposal.model_dump(mode="json"),
                    "clips": [c.as_dict() for c in report.clips],
                    "details": dict(report.details),
                },
            )
        _log.info(
            "pod.proposal",
            pod=self.pod_id,
            as_of=ctx.day.isoformat(),
            views=len(report.proposal.views),
            exits=len(report.proposal.exits),
            clips=len(report.clips),
        )
        return report

    def propose(self, ctx: PodContext) -> PodProposal:
        """The pod's proposal for `ctx`, inside its mandate."""
        return self.propose_report(ctx).proposal


__all__ = [
    "OutlookLike",
    "Pod",
    "PodBook",
    "PodContext",
    "PodPnL",
    "PodPnLTracker",
    "ProposalReport",
    "outlook_of",
    "proposal_id_for",
]
