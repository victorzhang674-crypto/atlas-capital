"""The pod base (Stage 38, plan D6, D7): `Pod`, its `PodBook`, the `PodContext` it proposes
in, and the P&L hooks (`PodPnL`, `PodPnLTracker`, `PnLSource`).

A pod has a mandate, a risk budget, a rebalance schedule, a sub-book of the positions
attributed to it and a PM (spec §8). `Pod.propose` is a template: the subclass's `_propose`
writes the proposal, then the mandate clip (`clip_proposal`) bounds it, so a proposal that
leaves `propose` always satisfies the mandate.

Units: book weights and `target_weights` are fractions of fund NAV (shorts negative); returns
are simple daily returns of the pod's capital; drawdown is a positive fraction below the
high-water mark of the pod's cumulative index (index starts at 1.0).

**P&L until Stage 52.** Accounting fills the pod's daily returns through a `PnLSource` (Stage
52). A pod built without one records nothing and reports flat P&L (no return, no drawdown):
the drawdown-based pod stops (spec §9) can only act once accounting supplies returns.
"""

import math
from abc import ABC, abstractmethod
from collections.abc import Callable, Collection, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import Protocol

from atlas.agents.pods.mandate import Clip, clip_proposal
from atlas.agents.thesis.registry import ThesisRegistry
from atlas.core.config import PodConfig, PodMandate
from atlas.core.errors import PodError
from atlas.core.types import MacroOutlook, PodProposal


class PodBook(Mapping[str, float]):
    """The positions attributed to a pod: `{symbol: weight}`, fractions of fund NAV, shorts
    negative. A zero weight is no position and is dropped. Read-only."""

    def __init__(self, weights: Mapping[str, float] | None = None) -> None:
        clean: dict[str, float] = {}
        for ticker, weight in (weights or {}).items():
            if not math.isfinite(weight):
                raise PodError(f"book weight of {ticker} is not finite: {weight}")
            if weight != 0.0:
                clean[ticker] = float(weight)
        self._weights = dict(sorted(clean.items()))

    def __getitem__(self, ticker: str) -> float:
        return self._weights[ticker]

    def __iter__(self) -> Iterator[str]:
        return iter(self._weights)

    def __len__(self) -> int:
        return len(self._weights)

    def __repr__(self) -> str:
        return f"PodBook({self._weights!r})"

    @property
    def names(self) -> tuple[str, ...]:
        """The symbols held, sorted."""
        return tuple(self._weights)

    @property
    def gross(self) -> float:
        """Sum of |weights| (fraction of NAV)."""
        return math.fsum(abs(w) for w in self._weights.values())

    @property
    def net(self) -> float:
        """Sum of weights (fraction of NAV)."""
        return math.fsum(self._weights.values())

    def side(self, ticker: str) -> int:
        """+1 long, -1 short, 0 not held."""
        weight = self._weights.get(ticker, 0.0)
        return (weight > 0) - (weight < 0)


@dataclass(frozen=True)
class PodPnL:
    """A pod's P&L on `as_of` (the last day with a return; None before any): the day's
    simple return, the cumulative simple return, the high-water mark of the cumulative index
    (starts at 1.0) and the drawdown below it (a positive fraction)."""

    as_of: date | None
    daily_return: float
    cumulative_return: float
    high_water_mark: float
    drawdown: float


class PnLSource(Protocol):
    """Where a pod's daily returns come from (accounting, Stage 52): the simple return of the
    pod's capital on `day`, or None when there is none that day."""

    def daily_return(self, pod_id: str, day: date) -> float | None: ...


class PodPnLTracker:
    """Cumulative return, high-water mark and drawdown from a series of daily returns."""

    def __init__(self) -> None:
        self._day: date | None = None
        self._last = 0.0
        self._index = 1.0
        self._high = 1.0

    def record(self, day: date, daily_return: float) -> PodPnL:
        """Add the simple return of `day` (after the last recorded day; > -1, finite)."""
        if not math.isfinite(daily_return) or daily_return <= -1.0:
            raise PodError(f"impossible daily return {daily_return} on {day}")
        if self._day is not None and day <= self._day:
            raise PodError(f"P&L day {day} must be after the last recorded day {self._day}")
        self._day, self._last = day, daily_return
        self._index *= 1.0 + daily_return
        self._high = max(self._high, self._index)
        return self.snapshot()

    def snapshot(self) -> PodPnL:
        """The P&L as of the last recorded day."""
        return PodPnL(
            as_of=self._day,
            daily_return=self._last,
            cumulative_return=self._index - 1.0,
            high_water_mark=self._high,
            drawdown=max(0.0, 1.0 - self._index / self._high),
        )


def _no_sector(_symbol: str) -> str | None:
    return None


@dataclass(frozen=True)
class PodContext:
    """What a pod proposes from on `as_of`: `members(universe)` gives a universe's members
    on that day (point in time), `sector(symbol)` a name's sector; thesis-driven pods also
    read the thesis `theses` registry and the day's macro `outlook`."""

    as_of: date
    members: Callable[[str], Collection[str]]
    sector: Callable[[str], str | None] = field(default=_no_sector)
    theses: ThesisRegistry | None = None
    outlook: MacroOutlook | None = None


class Pod(ABC):
    """A strategy pod (spec §8): subclasses implement `_propose`. `fund_max_gross` is the
    fund's `limits.max_gross`, applied by the mandate clip with the pod's own `max_gross`."""

    def __init__(
        self,
        pod_id: str,
        config: PodConfig,
        *,
        fund_max_gross: float,
        pnl_source: PnLSource | None = None,
    ) -> None:
        self._pod_id = pod_id
        self._config = config
        self._fund_max_gross = fund_max_gross
        self._pnl_source = pnl_source
        self._tracker = PodPnLTracker()
        self._book = PodBook()
        self._last_clips: tuple[Clip, ...] = ()

    @property
    def pod_id(self) -> str:
        """The pod's id: its config file's name."""
        return self._pod_id

    @property
    def config(self) -> PodConfig:
        """The pod's configuration."""
        return self._config

    @property
    def name(self) -> str:
        """Display name."""
        return self._config.name

    @property
    def mandate(self) -> PodMandate:
        """What the pod may propose."""
        return self._config.mandate

    @property
    def risk_budget(self) -> float:
        """Fraction of the fund risk budget."""
        return self._config.risk_budget

    @property
    def rebalance(self) -> str:
        """Rebalance schedule: daily, weekly or event."""
        return self._config.rebalance

    @property
    def book(self) -> PodBook:
        """The positions attributed to the pod."""
        return self._book

    def set_book(self, book: PodBook) -> None:
        """Replace the pod's book (from accounting / the execution layer)."""
        self._book = book

    @property
    def last_clips(self) -> tuple[Clip, ...]:
        """The mandate clips of the last `propose`."""
        return self._last_clips

    def pnl(self) -> PodPnL:
        """The pod's P&L so far (flat without a `PnLSource`)."""
        return self._tracker.snapshot()

    def update_pnl(self, day: date) -> PodPnL:
        """Pull `day`'s return from the `PnLSource`, if any, and record it."""
        if self._pnl_source is not None:
            value = self._pnl_source.daily_return(self._pod_id, day)
            if value is not None:
                return self._tracker.record(day, value)
        return self._tracker.snapshot()

    def propose(self, ctx: PodContext) -> PodProposal:
        """The pod's proposal for `ctx.as_of`, clipped to the mandate."""
        raw = self._propose(ctx)
        if raw.pod != self._pod_id:
            raise PodError(f"pod {self._pod_id} returned a proposal for pod {raw.pod}")
        if raw.as_of != ctx.as_of:
            raise PodError(f"pod {self._pod_id}: proposal as_of {raw.as_of} is not {ctx.as_of}")
        clipped, clips = clip_proposal(
            raw,
            self.mandate,
            members=ctx.members(self._config.universe),
            max_gross=self._fund_max_gross,
        )
        self._last_clips = clips
        return clipped

    @abstractmethod
    def _propose(self, ctx: PodContext) -> PodProposal:
        """The pod's own proposal, before the mandate clip."""
