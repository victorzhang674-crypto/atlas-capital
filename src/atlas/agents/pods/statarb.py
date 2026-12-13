"""The Stat-Arb pod (Stage 39, spec §8): the Stage 23 pairs engine as live target weights.

**The pair book** (plan R6, D5). Stage 23's pair state machine is path dependent (entries,
stops, locks, parameters kept while a position is open, breakdown re-tests counted from the
formation), so the pod keeps it as an explicit, frozen, serialisable `PairBook`: the last
session advanced (`day`), the last formation (`formed`), the sessions since it
(`since_formation`, the formation session is 0) and per pair (`LivePair`) the parameters in
use, the state, the breakdown p-value in use and the parameters waiting for a flat moment.

`advance(book, day, log_prices, ...)` runs one session `day`, exactly as Stage 23
`pairs_backtest` runs it, from the rows of `log_prices` dated before `day` (closes through the
previous session: what the view of `day` knows):

1. **Formation** on the first session advanced and on each session whose month differs from
   the book's `day`: with at least `formation` rows before the session, `select_pairs` on the
   last `formation` rows over the session's `members` (fewer rows: no pair). An open pair not
   reselected closes (`deselected`); a flat one is dropped. A reselected open pair keeps its
   state and parameters and stores the new ones in `params_next`; a reselected flat or locked
   pair, and a new one, start fresh (flat, unlocked). Every selected pair's p-value resets.
2. **Pod rules** (R9), per pair in id order, before the state machine: a leg that is not a
   member on the session (`left_universe`) or has no data (`no_data`: no column, or a
   non-finite log price in the pair's z-score window) closes an open pair and locks it until
   the next formation; a flat pair with such a leg is locked without an event.
3. **Breakdown re-test** when `since_formation % breakdown_every == 0`: the order-free
   Engle-Granger p-value on the `formation` rows before the session (a NaN test keeps the
   last finite value of this formation; NaN before any finite test, which is no breakdown).
4. **Each pair**: z from the closes before the session with the parameters in use
   (`latest_zscore`, lookback `zscore_lookback(half_life)`), `step` of the Stage 23 state
   machine (`broken` = a finite p-value above `breakdown_pvalue`), then a flat pair swaps in
   `params_next`, and an open one yields its `PairSignal` (`to_signal`).

`replay` advances a book over consecutive sessions; the equivalence test proves a replay
gives `pairs_backtest`'s open pairs, events and targets session by session (R7).

**The pod** (`StatArbPod`, plan D6, R6, R8). A draft on day D replays the pair book to D
from one read of the view: from the session after the book's day, or, with no book or one
dated before the first session of the month `warmup_months` before D's month, from that
session (a cold start). It reads `formation` + (replayed sessions - 1) sessions of returns
of every name that is a member on a replayed session (all-NaN columns dropped) and the
members of each session (`DataView.members_on`). The proposal is target weights only: each
open pair `+pair_gross/2` on its long leg and `-pair_gross/2` on its short leg, summed over
pairs (a name netting to exactly 0 is left out), so each pair is dollar-neutral; held names
without a weight are exits. A re-draft of the latest drafted day starts again from the book
before it. The pod refuses a mandate that could clip one leg of a pair (both sides allowed,
`max_names >= 2 x max_pairs`, `pair_gross x max_pairs <= max_gross`), so the mandate never
breaks pair neutrality.

Units: log prices are log total-return indices (`log_price_panel`); z-scores are spread
standard deviations; `PairSignal.exp_return` is an annualised fraction of the pair's gross
notional; target weights are fractions of NAV.
"""

import hashlib
import json
import math
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from enum import StrEnum
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd

from atlas.agents.pods.base import Pod, PodContext, ProposalReport, proposal_id_for
from atlas.agents.pods.mandate import GROSS_TOLERANCE
from atlas.core.audit import AuditLog
from atlas.core.calendar import TradingCalendar
from atlas.core.config import AtlasConfig, PodConfig, StatArbConfig, StatArbPodConfig
from atlas.core.errors import ConfigError
from atlas.core.logging import get_logger
from atlas.core.pit import guard_not_label
from atlas.core.types import PodProposal
from atlas.core.types.base import FrozenDict
from atlas.data.view import DataView
from atlas.quant.alpha.multifactor import member_sectors
from atlas.quant.statarb.selection import Pair, coint_pvalue, log_price_panel, select_pairs
from atlas.quant.statarb.signals import (
    Event,
    PairSignal,
    PairState,
    SpreadState,
    latest_zscore,
    step,
    target_weights,
    to_signal,
    zscore_lookback,
)

if TYPE_CHECKING:
    from atlas.agents.pods.registry import PodFactory

_log = get_logger(__name__)

_LOCKED = PairState(locked=True)


class PairEventKind(StrEnum):
    """What happened to a pair in a session: the Stage 23 events and the two pod rules."""

    ENTER_LONG = Event.ENTER_LONG.value
    ENTER_SHORT = Event.ENTER_SHORT.value
    EXIT = Event.EXIT.value
    STOP_LOSS = Event.STOP_LOSS.value
    BREAKDOWN = Event.BREAKDOWN.value
    TIME_STOP = Event.TIME_STOP.value
    DESELECTED = Event.DESELECTED.value
    LEFT_UNIVERSE = "left_universe"  # a leg is not a member on the session (R9)
    NO_DATA = "no_data"  # a leg has no column or a gap in the z window (R9)


@dataclass(frozen=True)
class PairEvent:
    """One event of a session: the pair, the `kind`, whether it `closed` an open position,
    and the z-score it happened at (`None` when there is none)."""

    pair_id: str
    kind: PairEventKind
    closed: bool
    z: float | None = None

    def as_dict(self) -> dict[str, Any]:
        """Plain JSON values."""
        return {
            "pair_id": self.pair_id,
            "kind": self.kind.value,
            "closed": self.closed,
            "z": self.z,
        }


def _check_pvalue(value: float) -> None:
    if not (math.isnan(value) or 0.0 <= value <= 1.0):
        raise ValueError(f"pvalue must be in [0, 1] or NaN, got {value}")


@dataclass(frozen=True)
class LivePair:
    """A pair in the book: the parameters in use (`params`), its `state`, the breakdown
    `pvalue` in use (NaN before a finite test of this formation) and the parameters of a
    reselection made while it was open (`params_next`, used once it is flat; only on an open
    pair, for the same pair id)."""

    params: Pair
    state: PairState = field(default_factory=PairState)
    pvalue: float = math.nan
    params_next: Pair | None = None

    def __post_init__(self) -> None:
        _check_pvalue(float(self.pvalue))
        if self.params_next is not None:
            if self.params_next.pair_id != self.params.pair_id:
                raise ValueError(
                    f"params_next is pair {self.params_next.pair_id}, not {self.params.pair_id}"
                )
            if self.state.state is SpreadState.FLAT:
                raise ValueError("params_next waits only on an open pair")

    @property
    def is_open(self) -> bool:
        """Whether the pair holds a position."""
        return self.state.state is not SpreadState.FLAT


def book_fingerprint(config: StatArbConfig) -> str:
    """A digest of the `quant.statarb` settings a pair book's state depends on."""
    raw = json.dumps(config.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
    return hashlib.blake2b(raw.encode(), digest_size=16).hexdigest()


def _float_or_none(value: float) -> float | None:
    return None if math.isnan(value) else float(value)


def _pair_to_dict(pair: Pair) -> dict[str, Any]:
    return {
        "pair_id": pair.pair_id,
        "y": pair.y,
        "x": pair.x,
        "sector": pair.sector,
        "hedge_ratio": _float_or_none(pair.hedge_ratio),
        "intercept": _float_or_none(pair.intercept),
        "half_life": _float_or_none(pair.half_life),
        "hurst": _float_or_none(pair.hurst),
        "pvalue": _float_or_none(pair.pvalue),
        "corr": _float_or_none(pair.corr),
        "formed": None if pair.formed is None else pair.formed.isoformat(),
    }


def _nan(value: Any) -> float:
    return math.nan if value is None else float(value)


def _pair_from_dict(data: Mapping[str, Any]) -> Pair:
    return Pair(
        pair_id=str(data["pair_id"]),
        y=str(data["y"]),
        x=str(data["x"]),
        sector=str(data["sector"]),
        hedge_ratio=_nan(data["hedge_ratio"]),
        intercept=_nan(data["intercept"]),
        half_life=_nan(data["half_life"]),
        hurst=_nan(data["hurst"]),
        pvalue=_nan(data["pvalue"]),
        corr=_nan(data["corr"]),
        formed=None if data["formed"] is None else date.fromisoformat(data["formed"]),
    )


@dataclass(frozen=True, eq=False)
class PairBook:
    """The pod's pair state (module docstring): `fingerprint` (`book_fingerprint` of the
    settings it was made under), the last session advanced (`day`, `None` when new), the
    last formation (`formed`), the sessions since it (`since_formation`) and the `pairs`
    (pair id -> `LivePair`, read only). Equal books have equal `to_dict()`."""

    fingerprint: str
    day: date | None = None
    formed: date | None = None
    since_formation: int = 0
    pairs: Mapping[str, LivePair] = field(default_factory=lambda: FrozenDict({}))

    def __post_init__(self) -> None:
        if self.since_formation < 0:
            raise ValueError(f"since_formation must be >= 0, got {self.since_formation}")
        for pid, live in self.pairs.items():
            if pid != live.params.pair_id:
                raise ValueError(f"pair {live.params.pair_id} filed under {pid}")
        object.__setattr__(self, "pairs", FrozenDict(dict(sorted(self.pairs.items()))))

    @classmethod
    def empty(cls, fingerprint: str) -> "PairBook":
        """A book with no session advanced."""
        return cls(fingerprint)

    def require(self, fingerprint: str) -> None:
        """`ConfigError` unless the book was made under the settings of `fingerprint`."""
        if fingerprint != self.fingerprint:
            raise ConfigError(
                f"the pair book was made under other settings ({self.fingerprint}, now "
                f"{fingerprint}): start a new book rather than mixing them"
            )

    @property
    def open_pairs(self) -> tuple[str, ...]:
        """The ids of the pairs holding a position."""
        return tuple(pid for pid, live in self.pairs.items() if live.is_open)

    def to_dict(self) -> dict[str, Any]:
        """Plain JSON values (NaN as `None`)."""
        return {
            "fingerprint": self.fingerprint,
            "day": None if self.day is None else self.day.isoformat(),
            "formed": None if self.formed is None else self.formed.isoformat(),
            "since_formation": self.since_formation,
            "pairs": {
                pid: {
                    "params": _pair_to_dict(live.params),
                    "state": live.state.state.value,
                    "held": live.state.held,
                    "locked": live.state.locked,
                    "pvalue": _float_or_none(live.pvalue),
                    "params_next": (
                        None if live.params_next is None else _pair_to_dict(live.params_next)
                    ),
                }
                for pid, live in self.pairs.items()
            },
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "PairBook":
        """The book of `to_dict`."""
        pairs = {
            pid: LivePair(
                params=_pair_from_dict(row["params"]),
                state=PairState(SpreadState(row["state"]), int(row["held"]), bool(row["locked"])),
                pvalue=_nan(row["pvalue"]),
                params_next=(
                    None if row["params_next"] is None else _pair_from_dict(row["params_next"])
                ),
            )
            for pid, row in data["pairs"].items()
        }
        return cls(
            fingerprint=str(data["fingerprint"]),
            day=None if data["day"] is None else date.fromisoformat(data["day"]),
            formed=None if data["formed"] is None else date.fromisoformat(data["formed"]),
            since_formation=int(data["since_formation"]),
            pairs=pairs,
        )

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, PairBook):
            return NotImplemented
        return self.to_dict() == other.to_dict()

    def __hash__(self) -> int:
        return hash(json.dumps(self.to_dict(), sort_keys=True))


@dataclass(frozen=True)
class Advance:
    """One session advanced: the session `day`, the new `book`, the open pairs' `signals`
    (id order), the session's `events`, whether it was a formation (`formed`) and the pair
    ids then `selected`."""

    day: date
    book: PairBook
    signals: tuple[PairSignal, ...]
    events: tuple[PairEvent, ...]
    formed: bool
    selected: tuple[str, ...] = ()


@dataclass(frozen=True, eq=False)
class _Panel:
    """A log price panel as arrays: the frame, its values, the column of each symbol."""

    frame: pd.DataFrame
    values: np.ndarray
    col: Mapping[str, int]

    @classmethod
    def of(cls, log_prices: pd.DataFrame) -> "_Panel":
        guard_not_label(log_prices, "log prices")
        if not log_prices.index.is_monotonic_increasing or not log_prices.index.is_unique:
            raise ValueError("log prices must have unique, ascending session dates")
        return cls(
            frame=log_prices,
            values=log_prices.to_numpy(dtype="float64"),
            col={str(s): i for i, s in enumerate(log_prices.columns)},
        )

    def rows_before(self, day: date) -> int:
        """The number of rows dated before `day`."""
        return int(pd.DatetimeIndex(self.frame.index).searchsorted(pd.Timestamp(day), "left"))


def _test_pvalue(panel: _Panel, pair: Pair, k: int, formation: int) -> float:
    """The order-free p-value on the `formation` rows before row `k` (NaN when a value is
    missing or the test cannot run)."""
    cy, cx = panel.col.get(pair.y), panel.col.get(pair.x)
    if cy is None or cx is None or k < formation:
        return math.nan
    wy = panel.values[k - formation : k, cy]
    wx = panel.values[k - formation : k, cx]
    if not (np.isfinite(wy).all() and np.isfinite(wx).all()):
        return math.nan
    return float(coint_pvalue(wy, wx))


def _no_data(panel: _Panel, pair: Pair, k: int, n: int) -> bool:
    """A leg has no column, or a non-finite log price in the pair's z window (rows k-n..k-1)."""
    lo = max(k - n, 0)
    for leg in (pair.y, pair.x):
        c = panel.col.get(leg)
        if c is None or k == 0 or not np.isfinite(panel.values[lo:k, c]).all():
            return True
    return False


def _advance(
    book: PairBook,
    day: date,
    panel: _Panel,
    *,
    members: Collection[str],
    sectors: pd.Series,
    config: StatArbConfig,
    periods: int,
) -> Advance:
    cfg = config
    book.require(book_fingerprint(cfg))
    if book.day is not None and day <= book.day:
        raise ValueError(f"session {day} is not after the book's day {book.day}")
    k = panel.rows_before(day)
    member_set = frozenset(members)
    pairs: dict[str, LivePair] = dict(book.pairs)
    events: list[PairEvent] = []
    formed = book.day is None or (day.year, day.month) != (book.day.year, book.day.month)
    selected: tuple[str, ...] = ()
    since = 0 if formed else book.since_formation + 1
    formed_on = day if formed else book.formed
    if formed:
        new: list[Pair] = []
        if k >= cfg.formation:
            names = [s for s in panel.frame.columns if s in member_set]
            window = panel.frame.iloc[k - cfg.formation : k][names]
            new = select_pairs(window, sectors, config=cfg, formed=day)
        fresh = {p.pair_id: p for p in new}
        selected = tuple(sorted(fresh))
        for pid in list(pairs):
            if pid not in fresh:
                if pairs[pid].is_open:
                    events.append(PairEvent(pid, PairEventKind.DESELECTED, True))
                del pairs[pid]
        for pid, pair in fresh.items():
            held = pairs.get(pid)
            if held is not None and held.is_open:
                pairs[pid] = LivePair(held.params, held.state, math.nan, params_next=pair)
            else:
                pairs[pid] = LivePair(pair)
    signals: list[PairSignal] = []
    for pid in sorted(pairs):
        live = pairs[pid]
        p = live.params
        n = zscore_lookback(p.half_life, cfg)
        rule: PairEventKind | None = None
        if p.y not in member_set or p.x not in member_set:
            rule = PairEventKind.LEFT_UNIVERSE
        elif _no_data(panel, p, k, n):
            rule = PairEventKind.NO_DATA
        if rule is not None:
            if live.is_open:
                events.append(PairEvent(pid, rule, True))
            params = live.params_next if live.params_next is not None else live.params
            pairs[pid] = LivePair(params, _LOCKED, live.pvalue)
            continue
        pvalue = live.pvalue
        if since % cfg.breakdown_every == 0:
            tested = _test_pvalue(panel, p, k, cfg.formation)
            if math.isfinite(tested):
                pvalue = tested
        cy, cx = panel.col[p.y], panel.col[p.x]
        lo = max(k - n, 0)
        spread = panel.values[lo:k, cy] - p.hedge_ratio * panel.values[lo:k, cx]
        z, sigma = latest_zscore(spread, n)
        broken = math.isfinite(pvalue) and pvalue > cfg.breakdown_pvalue
        before = live.state.state
        state, event = step(live.state, z, broken=broken, half_life=p.half_life, config=cfg)
        if event is not None:
            closed = event not in (Event.ENTER_LONG, Event.ENTER_SHORT) and (
                before is not SpreadState.FLAT
            )
            events.append(PairEvent(pid, PairEventKind(event.value), closed, _float_or_none(z)))
        params, params_next = p, live.params_next
        if state.state is SpreadState.FLAT and params_next is not None:
            params, params_next = params_next, None
        pairs[pid] = LivePair(params, state, pvalue, params_next)
        sig = to_signal(
            p, state.state, z=z, sigma=sigma, pvalue=pvalue, config=cfg, periods=periods
        )
        if sig is not None:
            signals.append(sig)
    new_book = PairBook(
        fingerprint=book.fingerprint,
        day=day,
        formed=formed_on,
        since_formation=since,
        pairs=pairs,
    )
    return Advance(
        day=day,
        book=new_book,
        signals=tuple(signals),
        events=tuple(events),
        formed=formed,
        selected=selected,
    )


def advance(
    book: PairBook,
    day: date,
    log_prices: pd.DataFrame,
    *,
    members: Collection[str],
    sectors: pd.Series,
    config: StatArbConfig,
    periods: int,
) -> Advance:
    """Session `day` of the pair book (module docstring) from the rows of `log_prices`
    (sessions x symbols, log total-return indices, ascending) dated before `day`; `members`
    the universe's members on `day`, `sectors` symbol -> GICS sector, `periods` sessions a
    year. A book made under other settings raises `ConfigError`; a `day` on or before the
    book's day `ValueError`; a forward-return label `LookAheadError`."""
    return _advance(
        book,
        day,
        _Panel.of(log_prices),
        members=members,
        sectors=sectors,
        config=config,
        periods=periods,
    )


def replay(
    book: PairBook,
    days: Sequence[date],
    log_prices: pd.DataFrame,
    *,
    members_on: Callable[[date], Collection[str]],
    sectors: pd.Series,
    config: StatArbConfig,
    periods: int,
) -> tuple[Advance, ...]:
    """`advance` over the consecutive sessions `days` (ascending), each from the rows of
    `log_prices` dated before it and the members `members_on(day)`; one `Advance` per day."""
    panel = _Panel.of(log_prices)
    out: list[Advance] = []
    current = book
    for day in days:
        adv = _advance(
            current,
            day,
            panel,
            members=members_on(day),
            sectors=sectors,
            config=config,
            periods=periods,
        )
        out.append(adv)
        current = adv.book
    return tuple(out)


# --- the pod (D6) ---------------------------------------------------------------------------------


def _month_start(day: date, months_back: int) -> date:
    """The first day of the month `months_back` months before `day`'s month."""
    index = day.year * 12 + (day.month - 1) - months_back
    return date(index // 12, index % 12 + 1, 1)


class StatArbPod(Pod):
    """The Stat-Arb pod (module docstring; spec §8): deterministic, no LLM, target weights.

    `atlas`: the settings the pod trades with (`quant.statarb`, `quant.features.
    sessions_per_year`, the calendar); a view made under other `quant.statarb` settings is
    refused (`ConfigError`), so the pair book never mixes settings (R10). `pair_book`
    (optional): a book to continue (same settings)."""

    def __init__(
        self,
        pod_id: str,
        config: PodConfig,
        *,
        atlas: AtlasConfig,
        pair_book: PairBook | None = None,
        **kwargs: Any,
    ) -> None:
        if config.statarb is None:
            raise ConfigError(f"pod {pod_id!r} needs a `statarb` section")
        quant = atlas.quant.statarb
        if config.universe != quant.universe:
            raise ConfigError(
                f"pod {pod_id!r}: universe {config.universe!r} differs from the pairs "
                f"universe {quant.universe!r} (quant.statarb.universe)"
            )
        m = config.mandate
        if not (m.long_allowed and m.short_allowed):
            raise ConfigError(f"pod {pod_id!r}: a pair needs both sides in the mandate")
        if m.max_names < 2 * quant.max_pairs:
            raise ConfigError(
                f"pod {pod_id!r}: mandate max_names {m.max_names} < 2 x quant.statarb."
                f"max_pairs ({quant.max_pairs}): the mandate could drop one leg of a pair"
            )
        if config.statarb.pair_gross * quant.max_pairs > m.max_gross + GROSS_TOLERANCE:
            raise ConfigError(
                f"pod {pod_id!r}: pair_gross {config.statarb.pair_gross} x max_pairs "
                f"{quant.max_pairs} exceeds the mandate max_gross {m.max_gross}"
            )
        super().__init__(pod_id, config, **kwargs)
        self._settings = config.statarb
        self._atlas = atlas
        self._fingerprint = book_fingerprint(quant)
        if pair_book is not None:
            pair_book.require(self._fingerprint)
        self._state: PairBook | None = pair_book
        self._previous: PairBook | None = None
        self._diagnostics: Mapping[str, Any] = FrozenDict({})

    @property
    def settings(self) -> StatArbPodConfig:
        """The pod's sizing and warm-up."""
        return self._settings

    @property
    def pair_book(self) -> PairBook | None:
        """The pair book after the latest draft (`None` before one)."""
        return self._state

    def set_pair_book(self, book: PairBook) -> None:
        """Continue from `book` (e.g. restored with `PairBook.from_dict`); one made under
        other settings raises `ConfigError`."""
        book.require(self._fingerprint)
        self._state = book
        self._previous = None

    def diagnostics(self) -> Mapping[str, Any]:
        """The latest draft's pair statistics (the report's details; empty before one): a
        copy, so a reader cannot change the pod's."""
        return FrozenDict(json.loads(json.dumps(dict(self._diagnostics))))

    def _start(self, day: date) -> PairBook | None:
        """The book a draft on `day` starts from (`None`: cold start)."""
        state = self._state
        if state is None or state.day is None:
            return state
        if state.day > day:
            raise ValueError(f"{self.pod_id}: the pair book of {state.day} is after {day}")
        if state.day == day:
            return self._previous
        return state

    def draft(self, ctx: PodContext) -> ProposalReport:
        """The pod's target weights and exits for `ctx.day` (module docstring); advances the
        pair book to the day."""
        view, day = ctx.view, ctx.day
        if book_fingerprint(view.config.quant.statarb) != self._fingerprint:
            raise ConfigError(
                f"{self.pod_id}: the view's quant.statarb settings differ from the pod's: "
                "build the pod with the settings it trades with"
            )
        held = self.book_on(day)
        start = self._start(day)
        calendar = TradingCalendar(config=view.config.calendar)
        cold_from = calendar.sessions(_month_start(day, self._settings.warmup_months), day)[0]
        cold = start is None or start.day is None or start.day < cold_from
        if cold:
            if start is not None and start.day is not None:
                _log.info("statarb.cold_start", pod=self.pod_id, book_day=str(start.day))
            begin = PairBook.empty(self._fingerprint)
            sessions = list(calendar.sessions(cold_from, day))
        else:
            assert start is not None and start.day is not None
            begin = start
            sessions = list(calendar.sessions(calendar.next_session(start.day), day))
        advances = self._replay(view, begin, sessions)
        last = advances[-1]
        weights = target_weights(last.signals, pair_gross=self._settings.pair_gross)
        kept = {str(s): float(w) for s, w in weights.items() if w != 0}
        exits = tuple(sorted(held.held - set(kept)))
        details = self._details(last, kept, sessions, cold)
        proposal = PodProposal(
            id=proposal_id_for(self.pod_id, day),
            pod=self.pod_id,
            as_of=day,
            target_weights=kept,
            exits=exits,
            rationale=self._rationale(last, kept, exits, len(sessions), cold),
        )
        self._previous = start
        self._state = last.book
        frozen = FrozenDict(details)
        self._diagnostics = frozen
        return ProposalReport(proposal=proposal, details=frozen)

    def _replay(self, view: DataView, book: PairBook, sessions: list[date]) -> tuple[Advance, ...]:
        cfg = self._atlas.quant.statarb
        universe = cfg.universe
        names = sorted({m for s in sessions for m in view.members_on(s, universe)})
        rows = cfg.formation + len(sessions) - 1
        if names:
            returns = view.returns(names, rows)
            returns = returns.loc[:, returns.notna().any()]
        else:
            returns = pd.DataFrame(index=pd.DatetimeIndex([], name="date"), dtype="float64")
        sectors = (
            member_sectors(view, list(returns.columns))
            if len(returns.columns)
            else pd.Series(dtype="object")
        )
        return replay(
            book,
            sessions,
            log_price_panel(returns),
            members_on=lambda s: view.members_on(s, universe),
            sectors=sectors,
            config=cfg,
            periods=self._atlas.quant.features.sessions_per_year,
        )

    def _details(
        self, last: Advance, weights: Mapping[str, float], sessions: list[date], cold: bool
    ) -> dict[str, Any]:
        half = self._settings.pair_gross / 2.0
        pairs = []
        for sig in last.signals:
            live = last.book.pairs[sig.pair_id]
            pairs.append(
                {
                    "pair_id": sig.pair_id,
                    "sector": live.params.sector,
                    "long": sig.long,
                    "short": sig.short,
                    "state": live.state.state.value,
                    "held": live.state.held,
                    "z": float(sig.z),
                    "exp_return": float(sig.exp_return),
                    "confidence": float(sig.confidence),
                    "pvalue": _float_or_none(live.pvalue),
                    "hedge_ratio": float(live.params.hedge_ratio),
                    "half_life": float(live.params.half_life),
                    "weight_long": half,
                    "weight_short": -half,
                }
            )
        book = last.book
        return {
            "day": last.day.isoformat(),
            "formed": None if book.formed is None else book.formed.isoformat(),
            "formation_today": last.formed,
            "since_formation": book.since_formation,
            "selected": len(book.pairs),
            "pairs": pairs,
            "events": [e.as_dict() for e in last.events],
            "weights": dict(sorted(weights.items())),
            "names": len(weights),
            "gross": math.fsum(abs(w) for w in weights.values()),
            "net": math.fsum(weights.values()),
            "pair_gross": self._settings.pair_gross,
            "start": sessions[0].isoformat(),
            "replayed": len(sessions),
            "cold_start": cold,
        }

    @staticmethod
    def _rationale(
        last: Advance,
        weights: Mapping[str, float],
        exits: tuple[str, ...],
        replayed: int,
        cold: bool,
    ) -> str:
        start = "cold start" if cold else "warm book"
        return (
            f"Stat-arb: {len(last.signals)} open pairs of {len(last.book.pairs)} selected, "
            f"{len(weights)} names, dollar-neutral per pair; {len(last.events)} pair events "
            f"today; {len(exits)} exits; {replayed} sessions replayed ({start})."
        )


def statarb_factory(
    *, pair_book: PairBook | None = None, audit: AuditLog | None = None
) -> "PodFactory":
    """A `PodFactory` for the Stat-Arb pod (no gateway: the pod is deterministic), built with
    the whole `AtlasConfig` as its pair settings; `pair_book` and `audit` are passed to
    `StatArbPod`."""

    def build(pod_id: str, config: PodConfig, atlas: AtlasConfig) -> Pod:
        return StatArbPod(pod_id, config, atlas=atlas, pair_book=pair_book, audit=audit)

    return build


__all__ = [
    "Advance",
    "LivePair",
    "PairBook",
    "PairEvent",
    "PairEventKind",
    "StatArbPod",
    "advance",
    "book_fingerprint",
    "replay",
    "statarb_factory",
]
