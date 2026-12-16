"""The Event-Driven pod (Stage 40, plan R1-R8, R15, R16, D7-D8): earnings trades with dated exits.

Code decides every size and every date; the PM model (deep tier) only judges (spec §3
principle 1): OPEN or SKIP with a side and a conviction for each candidate, HOLD or EXIT for each
live trade. The pod sends **target weights** (plan R1), each at most `post_event_max_weight`
(1.5% of NAV), and the mandate's per-name cap `max_weight` clips anything above it (a second
line). Sessions are trading days; decisions are at 08:00 New York, before the open.

**Reaction sessions** (R4, R5). An earnings event on New York date D reacts at the open of D
when it is before the open (`BMO`), at the next session when after the close (`AMC`); a time
`unknown` may react on D (during the session) or the next session. So the *earliest* plausible
reaction is D (`BMO`, `unknown`; the first session on or after D) or the next session (`AMC`),
the *latest* is D (`BMO`) or the next session (`AMC`, `unknown`). An estimated date (Stage 12,
`source` `estimated`: a past report plus 52 weeks) is a few days off either way: its earliest
reaction moves `estimate_margin_sessions` sessions earlier and its latest as many later.

**Candidates** (R6). *Pre-event*: a member of the pod universe without a live trade, not a
post-event candidate of the same decision (its drift trade comes first), whose earliest
reaction is 1 to `pre_event_sessions` sessions ahead and that was not pre-event decided in the
last `pre_event_sessions + 2 x estimate_margin_sessions` sessions (each event once);
ranked by the mean |CAR| of its last `reaction_history` reactions (biggest movers first; no
history last), then the nearer event, then ticker; at most `max_pre_event_names`. *Post-event*:
a member without a live trade whose latest reaction (Stage 22 `latest_reaction`) gives a live
PEAD signal (decay > 0) with confidence at least `min_pead_confidence` (confidence = decay x
min(|CAR| / `car_full`, 1), as `PEADModel`), not decided for that reaction yet; ranked by
confidence, then ticker; at most `max_post_event_names`.

**Hard exits** (R5; `exit_by`: the trade closes at the decision of that session, filled at its
close):

- a pre-event long, or a pre-event short whose borrow is confirmed: the latest reaction session
  (it holds through the announcement);
- a pre-event short whose borrow is not confirmed: the session before the earliest reaction (R3:
  no short is held through earnings when shortability is uncertain; none when that session is
  not after the decision day);
- a drift trade (post-event, side = the PEAD direction): `drift_horizon_sessions` after entry,
  never later than `post_event_sessions` after the reaction window; a drift short whose borrow
  is not confirmed also exits before the next known earnings reaction.

An open needs its `exit_by` after the decision day. Every decision, a live trade exits
whatever the PM says (`forced_exits`) when its `exit_by` has come (or passed: skipped days),
when it is a short of a name no longer shortable, or a short whose borrow is not confirmed with
an earnings reaction from the next session on. A name with `is_shortable` false is never shorted
(R3); the borrow check is a callable (symbol -> confirmed?) whose default says "not confirmed"
until a borrow source exists (Backlog, Stage 60).

**Sizing** (R16): `w = side x pre_event_max_weight x conviction` (pre-event) or
`side x post_event_max_weight x conviction` (drift); an open needs a conviction of at least
`min_conviction_open`. The pod opens in its PM's order of candidates (drift trades first) only
while the book stays inside the mandate's `max_names` and `max_gross` (`room`), so the mandate
never trims a trade the event book holds.

**The event book** (R15). Live trades and decided events, frozen and serialisable
(`to_dict` / `from_dict`), made under the settings of its `fingerprint`. A decision on day D
starts from the book of the last day before D (a re-draft of D starts again from that book; a
day before the book's day is refused, and so is the day of a restored book, whose book before
that day is not known). Decided events older than they can matter are trimmed.

Units: weights are signed fractions of NAV; CAR and PEAD numbers are simple-return fractions;
horizons and margins are sessions.
"""

import hashlib
import json
import math
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING, Any, ClassVar, Literal

import pandas as pd

from atlas.agents.base import BaseAgent
from atlas.agents.context import AgentContext
from atlas.agents.memory.retrieval import MemoryKind
from atlas.agents.pods.base import Pod, PodContext, PodPnL, ProposalReport, proposal_id_for
from atlas.agents.pods.mandate import GROSS_TOLERANCE, Clip, MandateRule
from atlas.core.audit import AuditLog
from atlas.core.calendar import TradingCalendar
from atlas.core.config import (
    AlphaPEADConfig,
    AtlasConfig,
    EventDrivenPodConfig,
    PodConfig,
    PodMandate,
)
from atlas.core.errors import ConfigError, DataError, LLMError, OrchestrationError
from atlas.core.logging import get_logger
from atlas.core.types import AnalystReport, Evidence, PodProposal
from atlas.core.types.base import AtlasModel, FrozenDict, NonEmptyStr, UnitInterval
from atlas.core.types.instruments import Symbol
from atlas.data.view import DataView
from atlas.llm import LLMGateway
from atlas.quant.alpha import pead as pead_alpha
from atlas.quant.alpha.pead import LatestReaction, pead_decay

if TYPE_CHECKING:
    from atlas.agents.pods.registry import PodFactory
    from atlas.orchestration.light_research import LightResearchGraph

_log = get_logger(__name__)

TOLERANCE = 1e-9
"""Slack on the conviction and confidence thresholds for float rounding (a value of exactly the
threshold reaches it)."""

ESTIMATED_SOURCE = "estimated"
"""`source` of a Stage 12 estimated earnings date."""

TIMES_OF_DAY = ("BMO", "AMC", "unknown")

EventStatus = Literal["ok", "low_quality", "failed", "skipped"]
"""The PM's outcome: an answer that passed its checks, one that still failed them after the
repair turn, no answer, or no call (nothing to decide)."""


# --- earnings events and reaction sessions --------------------------------------------------------


@dataclass(frozen=True)
class UpcomingEvent:
    """A name's next earnings event known at the decision: its New York `event_date`,
    `time_of_day` (`BMO`, `AMC` or `unknown`) and `source` (`estimated` for a Stage 12 estimate)."""

    symbol: str
    event_date: date
    time_of_day: str = "unknown"
    source: str = ""

    def __post_init__(self) -> None:
        if self.time_of_day not in TIMES_OF_DAY:
            raise ValueError(f"time_of_day must be one of {TIMES_OF_DAY}, got {self.time_of_day!r}")

    @property
    def estimated(self) -> bool:
        """Whether the date is an estimate (it gets the margin)."""
        return self.source == ESTIMATED_SOURCE


def _day(value: object) -> date:
    return pd.Timestamp(value).date()  # type: ignore[arg-type]


def upcoming_earnings(
    frame: pd.DataFrame, *, symbols: Collection[str] | None = None
) -> dict[str, UpcomingEvent]:
    """The first earnings event of each symbol in `frame` (`DataView.events` columns; macro rows
    and other event types left out), only of `symbols` when given; sorted by symbol."""
    out: dict[str, UpcomingEvent] = {}
    if frame.empty:
        return out
    rows = frame.loc[(frame["event_type"] == "earnings") & frame["symbol"].notna()]
    for row in rows.itertuples(index=False):
        symbol = str(row.symbol)
        if symbols is not None and symbol not in symbols:
            continue
        tod = row.time_of_day if isinstance(row.time_of_day, str) else "unknown"
        event = UpcomingEvent(symbol, _day(row.event_date), tod, str(row.source))
        if symbol not in out or event.event_date < out[symbol].event_date:
            out[symbol] = event
    return dict(sorted(out.items()))


def _on_or_after(day: date, calendar: TradingCalendar) -> date:
    return day if calendar.is_session(day) else calendar.next_session(day)


def earliest_reaction(event: UpcomingEvent, calendar: TradingCalendar, *, margin: int) -> date:
    """The first session the event may move the price (module docstring); `margin` sessions
    earlier for an estimated date."""
    if event.time_of_day == "AMC":
        base = calendar.next_session(event.event_date)
    else:
        base = _on_or_after(event.event_date, calendar)
    return calendar.offset(base, -margin) if event.estimated and margin else base


def latest_reaction(event: UpcomingEvent, calendar: TradingCalendar, *, margin: int) -> date:
    """The last session the event's announcement may first move the price (module docstring);
    `margin` sessions later for an estimated date."""
    if event.time_of_day == "BMO":
        base = _on_or_after(event.event_date, calendar)
    else:
        base = calendar.next_session(event.event_date)
    return calendar.offset(base, margin) if event.estimated and margin else base


def last_session_before_reaction(
    event: UpcomingEvent, calendar: TradingCalendar, *, margin: int
) -> date:
    """The session before the earliest reaction: a short with uncertain borrow is out at its
    close."""
    return calendar.prev_session(earliest_reaction(event, calendar, margin=margin))


def sessions_ahead(calendar: TradingCalendar, day: date, target: date) -> int:
    """The sessions after `day` up to and including `target` (0 when `target` is not after
    `day`)."""
    if target <= day:
        return 0
    return len(calendar.sessions(calendar.next_session(day), target))


# --- the event book -------------------------------------------------------------------------------


class TradeKind(StrEnum):
    """A pre-event trade (held into the announcement) or a post-event drift trade."""

    PRE = "pre"
    POST = "post"


@dataclass(frozen=True)
class EventTrade:
    """A live trade: `symbol`, `kind`, signed `weight` (fraction of NAV), the decision day it
    `opened`, its hard exit `exit_by` (a session after `opened`), the event `key`, the PM's
    `conviction` and whether the short's borrow was confirmed at the open."""

    symbol: str
    kind: TradeKind
    weight: float
    opened: date
    exit_by: date
    key: str
    conviction: float
    borrow_confirmed: bool = False

    def __post_init__(self) -> None:
        if not self.symbol or not self.key:
            raise ValueError("an event trade needs a symbol and an event key")
        object.__setattr__(self, "kind", TradeKind(self.kind))
        weight = self.weight
        if isinstance(weight, bool) or not isinstance(weight, (int, float)):
            raise ValueError(f"{self.symbol}: weight must be a number, got {weight!r}")
        if not (math.isfinite(weight) and 0 < abs(weight) <= 1):
            raise ValueError(f"{self.symbol}: weight must be finite, non-zero and within ±1")
        if not 0 <= self.conviction <= 1:
            raise ValueError(f"{self.symbol}: conviction must be in [0, 1], got {self.conviction}")
        if self.exit_by <= self.opened:
            raise ValueError(f"{self.symbol}: exit_by {self.exit_by} is not after {self.opened}")

    @property
    def side(self) -> int:
        """+1 long, -1 short."""
        return 1 if self.weight > 0 else -1

    def to_dict(self) -> dict[str, Any]:
        """Plain JSON values."""
        return {
            "symbol": self.symbol,
            "kind": self.kind.value,
            "weight": self.weight,
            "opened": self.opened.isoformat(),
            "exit_by": self.exit_by.isoformat(),
            "key": self.key,
            "conviction": self.conviction,
            "borrow_confirmed": self.borrow_confirmed,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "EventTrade":
        """The trade of `to_dict`."""
        return cls(
            symbol=str(data["symbol"]),
            kind=TradeKind(data["kind"]),
            weight=float(data["weight"]),
            opened=date.fromisoformat(data["opened"]),
            exit_by=date.fromisoformat(data["exit_by"]),
            key=str(data["key"]),
            conviction=float(data["conviction"]),
            borrow_confirmed=bool(data["borrow_confirmed"]),
        )


def post_key(symbol: str, window_end: date) -> str:
    """The key of a post-event decision: the name and its reaction window's last session."""
    return f"{symbol}|{window_end.isoformat()}"


def event_book_fingerprint(settings: EventDrivenPodConfig, pead: AlphaPEADConfig) -> str:
    """A digest of the settings an event book's state depends on: the pod's `event_driven`
    rules and the PEAD settings (`quant.alpha.pead`)."""
    raw = json.dumps(
        {"event_driven": settings.model_dump(mode="json"), "pead": pead.model_dump(mode="json")},
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.blake2b(raw.encode(), digest_size=16).hexdigest()


def _dates(values: Mapping[str, date]) -> FrozenDict[str, date]:
    return FrozenDict(dict(sorted(values.items())))


@dataclass(frozen=True)
class EventBook:
    """The pod's state (module docstring): `fingerprint` of its settings, the last decision
    `day` (`None` before one), the live `trades` (symbol -> trade, one per name),
    `pre_decided` (symbol -> the day of its last pre-event decision) and `post_decided`
    (`post_key` -> the reaction window's last session). Read only."""

    fingerprint: str
    day: date | None = None
    trades: Mapping[str, EventTrade] = field(default_factory=lambda: FrozenDict({}))
    pre_decided: Mapping[str, date] = field(default_factory=lambda: FrozenDict({}))
    post_decided: Mapping[str, date] = field(default_factory=lambda: FrozenDict({}))

    def __post_init__(self) -> None:
        for symbol, trade in self.trades.items():
            if trade.symbol != symbol:
                raise ValueError(f"the trade on {trade.symbol} is keyed {symbol!r}")
        object.__setattr__(self, "trades", FrozenDict(dict(sorted(self.trades.items()))))
        object.__setattr__(self, "pre_decided", _dates(self.pre_decided))
        object.__setattr__(self, "post_decided", _dates(self.post_decided))

    @classmethod
    def empty(cls, fingerprint: str) -> "EventBook":
        """A book with no trades and no decisions."""
        return cls(fingerprint)

    def require(self, fingerprint: str) -> None:
        """`ConfigError` unless the book was made under the settings of `fingerprint`."""
        if fingerprint != self.fingerprint:
            raise ConfigError(
                f"the event book was made under other settings ({self.fingerprint}, now "
                f"{fingerprint}): start a new book rather than mixing them"
            )

    @property
    def gross(self) -> float:
        """Sum of the live trades' |weight|."""
        return math.fsum(abs(t.weight) for t in self.trades.values())

    def to_dict(self) -> dict[str, Any]:
        """Plain JSON values."""
        return {
            "fingerprint": self.fingerprint,
            "day": None if self.day is None else self.day.isoformat(),
            "trades": [t.to_dict() for t in self.trades.values()],
            "pre_decided": {s: d.isoformat() for s, d in self.pre_decided.items()},
            "post_decided": {k: d.isoformat() for k, d in self.post_decided.items()},
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "EventBook":
        """The book of `to_dict`."""
        trades = [EventTrade.from_dict(row) for row in data["trades"]]
        return cls(
            fingerprint=str(data["fingerprint"]),
            day=None if data["day"] is None else date.fromisoformat(data["day"]),
            trades={t.symbol: t for t in trades},
            pre_decided={s: date.fromisoformat(d) for s, d in data["pre_decided"].items()},
            post_decided={k: date.fromisoformat(d) for k, d in data["post_decided"].items()},
        )


# --- candidates -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class PreCandidate:
    """A pre-event name: its `event`, the sessions `ahead` to its earliest reaction, `move` (the
    mean |CAR| of its last `reactions` finite reactions; `None` without any), the hard exit of a
    long (`exit_long`) and of a short (`exit_short`; `None`: it may not be shorted), and whether
    its borrow is confirmed, and its `earliest` plausible reaction session."""

    event: UpcomingEvent
    ahead: int
    move: float | None
    reactions: int
    exit_long: date
    exit_short: date | None
    borrow_confirmed: bool
    earliest: date | None = None

    @property
    def symbol(self) -> str:
        """The name."""
        return self.event.symbol

    @property
    def key(self) -> str:
        """The event's key in the book."""
        return f"{self.symbol}|pre|{self.event.event_date.isoformat()}"

    def exit_for(self, side: int) -> date | None:
        """The hard exit of a trade on `side` (`None`: no such trade)."""
        return self.exit_long if side > 0 else self.exit_short


@dataclass(frozen=True)
class PostCandidate:
    """A post-event name: its latest reaction (`window_end`, `car`, `age` in sessions), the PEAD
    `confidence`, the drift trade's hard exit `exit_by` and whether its borrow is confirmed. Its
    side is the sign of `car`."""

    symbol: str
    window_end: date
    car: float
    age: int
    confidence: float
    exit_by: date
    borrow_confirmed: bool

    @property
    def side(self) -> int:
        """+1 (a positive surprise drifts up) or -1."""
        return 1 if self.car > 0 else -1

    @property
    def key(self) -> str:
        """The reaction's key in the book."""
        return post_key(self.symbol, self.window_end)


def _pre_span(cfg: EventDrivenPodConfig) -> int:
    """Sessions a pre-event decision covers its name (the window and the margin both ways)."""
    return cfg.pre_event_sessions + 2 * cfg.estimate_margin_sessions


def pre_event_candidates(
    day: date,
    events: Mapping[str, UpcomingEvent],
    *,
    members: Collection[str],
    book: EventBook,
    cars_of: Callable[[str], Sequence[float]],
    shortable_of: Callable[[str], bool],
    borrow_of: Callable[[str], bool],
    calendar: TradingCalendar,
    cfg: EventDrivenPodConfig,
    exclude: Collection[str] = frozenset(),
) -> tuple[PreCandidate, ...]:
    """The pre-event candidates of decision day `day` (module docstring), ranked and capped.
    `cars_of(symbol)` gives the CARs of its last reactions (read only for names in the window),
    `shortable_of` the static shortable flag, `borrow_of` whether a borrow is confirmed;
    `exclude` holds the day's post-event candidates (a name is listed once a decision, and its
    drift trade comes first)."""
    margin, span = cfg.estimate_margin_sessions, _pre_span(cfg)
    found: list[PreCandidate] = []
    for symbol, event in events.items():
        if symbol not in members or symbol in book.trades or symbol in exclude:
            continue
        decided = book.pre_decided.get(symbol)
        if decided is not None and calendar.offset(decided, span) >= day:
            continue
        earliest = earliest_reaction(event, calendar, margin=margin)
        ahead = sessions_ahead(calendar, day, earliest)
        if not 1 <= ahead <= cfg.pre_event_sessions:
            continue
        latest = latest_reaction(event, calendar, margin=margin)
        shortable = shortable_of(symbol)
        confirmed = shortable and borrow_of(symbol)
        exit_short: date | None
        if not shortable:
            exit_short = None
        elif confirmed:
            exit_short = latest
        else:
            before = calendar.prev_session(earliest)
            exit_short = before if before > day else None
        cars = [abs(float(c)) for c in cars_of(symbol) if math.isfinite(float(c))]
        move = math.fsum(cars) / len(cars) if cars else None
        found.append(
            PreCandidate(
                event, ahead, move, len(cars), latest, exit_short, bool(confirmed), earliest
            )
        )
    found.sort(key=lambda c: (c.move is None, -(c.move or 0.0), c.ahead, c.symbol))
    return tuple(found[: cfg.max_pre_event_names])


def drift_exit_by(
    day: date,
    window_end: date,
    side: int,
    confirmed: bool,
    next_event: UpcomingEvent | None,
    calendar: TradingCalendar,
    cfg: EventDrivenPodConfig,
) -> date:
    """The hard exit of a drift trade opened on `day` (module docstring)."""
    exit_by = min(
        calendar.offset(day, cfg.drift_horizon_sessions),
        calendar.offset(window_end, cfg.post_event_sessions),
    )
    if side < 0 and not confirmed and next_event is not None:
        before = last_session_before_reaction(
            next_event, calendar, margin=cfg.estimate_margin_sessions
        )
        exit_by = min(exit_by, before)
    return exit_by


def post_event_candidates(
    day: date,
    members: Collection[str],
    *,
    book: EventBook,
    reaction_of: Callable[[str], LatestReaction | None],
    events: Mapping[str, UpcomingEvent],
    shortable_of: Callable[[str], bool],
    borrow_of: Callable[[str], bool],
    calendar: TradingCalendar,
    cfg: EventDrivenPodConfig,
    pead: AlphaPEADConfig,
) -> tuple[PostCandidate, ...]:
    """The post-event candidates of decision day `day` (module docstring), ranked and capped.
    `reaction_of(symbol)` is the name's latest known reaction (`None`: none), `events` the names'
    next earnings events."""
    found: list[PostCandidate] = []
    for symbol in sorted(members):
        if symbol in book.trades:
            continue
        reaction = reaction_of(symbol)
        if reaction is None or not math.isfinite(reaction.car) or reaction.car == 0:
            continue
        if post_key(symbol, reaction.window_end) in book.post_decided:
            continue
        decay = pead_decay(reaction.age, pead.decay_sessions)
        confidence = decay * min(abs(reaction.car) / pead.car_full, 1.0)
        if decay <= 0 or confidence < cfg.min_pead_confidence - TOLERANCE:
            continue
        side = 1 if reaction.car > 0 else -1
        shortable = shortable_of(symbol)
        if side < 0 and not shortable:
            continue
        confirmed = bool(shortable and borrow_of(symbol))
        exit_by = drift_exit_by(
            day, reaction.window_end, side, confirmed, events.get(symbol), calendar, cfg
        )
        if exit_by <= day:
            continue
        found.append(
            PostCandidate(
                symbol,
                reaction.window_end,
                float(reaction.car),
                reaction.age,
                confidence,
                exit_by,
                confirmed,
            )
        )
    found.sort(key=lambda c: (-c.confidence, c.symbol))
    return tuple(found[: cfg.max_post_event_names])


def forced_exits(
    book: EventBook,
    day: date,
    events: Mapping[str, UpcomingEvent],
    *,
    shortable_of: Callable[[str], bool],
    borrow_of: Callable[[str], bool],
    calendar: TradingCalendar,
    cfg: EventDrivenPodConfig,
) -> dict[str, str]:
    """The live trades that exit on `day` whatever the PM says (module docstring): symbol ->
    reason."""
    out: dict[str, str] = {}
    for symbol, trade in book.trades.items():
        if trade.exit_by < day:
            out[symbol] = f"overdue: hard exit was {trade.exit_by.isoformat()}"
        elif trade.exit_by == day:
            out[symbol] = f"hard exit {trade.exit_by.isoformat()} ({trade.kind.value}-event)"
        elif trade.side < 0 and not shortable_of(symbol):
            out[symbol] = "short of a name no longer shortable"
        elif trade.side < 0 and not borrow_of(symbol) and symbol in events:
            event = events[symbol]
            before = last_session_before_reaction(
                event, calendar, margin=cfg.estimate_margin_sessions
            )
            if before <= day:
                out[symbol] = (
                    f"short with unconfirmed borrow: earnings reaction from "
                    f"{calendar.next_session(before).isoformat()}"
                )
    return out


def size_of(kind: TradeKind, side: int, conviction: float, cfg: EventDrivenPodConfig) -> float:
    """The target weight of a new trade (plan R16)."""
    if side not in (1, -1):
        raise ValueError(f"side must be +1 or -1, got {side}")
    cap = cfg.pre_event_max_weight if kind is TradeKind.PRE else cfg.post_event_max_weight
    return side * cap * conviction


# --- the PM's answer and the decision ------------------------------------------------------------


class EventAction(StrEnum):
    """OPEN or SKIP a candidate; HOLD or EXIT a live trade."""

    OPEN = "OPEN"
    SKIP = "SKIP"
    HOLD = "HOLD"
    EXIT = "EXIT"


class EventSide(StrEnum):
    """The side of an open."""

    LONG = "LONG"
    SHORT = "SHORT"

    @property
    def sign(self) -> int:
        """+1 or -1."""
        return 1 if self is EventSide.LONG else -1


class EventDecision(AtlasModel):
    """One choice on one listed name: the action, the side of an OPEN (a drift trade's side is
    the PEAD direction; `None` takes it), a conviction in [0, 1], a reason and the evidence ids."""

    ticker: Symbol
    action: EventAction
    side: EventSide | None = None
    conviction: UnitInterval = 0.0
    reason: NonEmptyStr
    evidence_ids: tuple[NonEmptyStr, ...]


class EventDraft(AtlasModel):
    """The PM's answer: one decision per listed name and the book-level rationale. It carries no
    size or date: code computes them (plan R5, R16)."""

    decisions: tuple[EventDecision, ...] = ()
    rationale: NonEmptyStr


@dataclass(frozen=True)
class EventSlate:
    """What the PM decides on `day`: the researched `pre` candidates, the `post` candidates, the
    live trades' `forced_exits` (symbol -> reason) and the pre-event names whose research failed
    (`research_failed`: symbol -> reason; never opened)."""

    day: date
    pre: tuple[PreCandidate, ...] = ()
    post: tuple[PostCandidate, ...] = ()
    forced_exits: Mapping[str, str] = field(default_factory=lambda: FrozenDict({}))
    research_failed: Mapping[str, str] = field(default_factory=lambda: FrozenDict({}))

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "forced_exits", FrozenDict(dict(sorted(self.forced_exits.items())))
        )
        object.__setattr__(
            self, "research_failed", FrozenDict(dict(sorted(self.research_failed.items())))
        )

    def with_research_failures(self, failed: Mapping[str, str]) -> "EventSlate":
        """The slate without the pre-event names whose research failed, which it records."""
        return replace(
            self,
            pre=tuple(c for c in self.pre if c.symbol not in failed),
            research_failed={**self.research_failed, **failed},
        )


@dataclass(frozen=True)
class EventOutcome:
    """A decision: the `proposal` (target weights and exits), the pod-rule `clips`, the
    `details` to report and the event `book` after the day."""

    proposal: PodProposal
    clips: tuple[Clip, ...]
    details: Mapping[str, Any]
    book: EventBook


def _clip_text(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _trim(
    book_pre: Mapping[str, date],
    book_post: Mapping[str, date],
    day: date,
    calendar: TradingCalendar,
    cfg: EventDrivenPodConfig,
) -> tuple[dict[str, date], dict[str, date]]:
    span = _pre_span(cfg)
    pre = {s: d for s, d in book_pre.items() if calendar.offset(d, span) >= day}
    post = {
        k: end
        for k, end in book_post.items()
        if calendar.offset(end, cfg.post_event_sessions) >= day
    }
    return pre, post


def decide_events(
    pod_id: str,
    slate: EventSlate,
    book: EventBook,
    draft: EventDraft | None,
    *,
    status: EventStatus | str,
    cfg: EventDrivenPodConfig,
    mandate: PodMandate,
    calendar: TradingCalendar,
    held: Collection[str] = frozenset(),
) -> EventOutcome:
    """The decision of `slate.day` from `book` (the book before the day) and the PM's `draft`
    (module docstring). Forced exits always close; the PM's EXITs close whatever its status
    (exits add no risk); opens need an `ok` answer. A candidate the PM answered (`ok` or
    `low_quality`) is decided and never comes back; with no answer (`failed`) nothing is
    decided, except the names whose research failed. `held` holds the pod's current positions:
    the proposal's exits name every held name left without a weight. The first decision on a
    name counts; one on a name not listed changes nothing."""
    day = slate.day
    if book.day is not None and book.day >= day:
        raise ValueError(f"{pod_id}: the event book of {book.day} is not before {day}")
    decisions: dict[str, EventDecision] = {}
    for decision in draft.decisions if draft is not None else ():
        decisions.setdefault(decision.ticker, decision)
    trades = dict(book.trades)
    closed: dict[str, str] = {}
    for symbol, reason in slate.forced_exits.items():
        if trades.pop(symbol, None) is not None:
            closed[symbol] = reason
    for symbol in list(trades):
        choice = decisions.get(symbol)
        if choice is not None and choice.action is EventAction.EXIT:
            del trades[symbol]
            closed[symbol] = f"PM: {choice.reason}"
    clips: list[Clip] = []
    opened: list[str] = []
    answered = status in ("ok", "low_quality")
    pre_decided = dict(book.pre_decided)
    post_decided = dict(book.post_decided)
    for symbol in slate.research_failed:
        pre_decided[symbol] = day
    if answered:
        for pre_c in slate.pre:
            pre_decided[pre_c.symbol] = day
        for post_c in slate.post:
            post_decided[post_c.key] = post_c.window_end

    def room(weight: float) -> bool:
        names = len(trades) + 1 <= mandate.max_names
        gross = book_gross() + abs(weight) <= mandate.max_gross + GROSS_TOLERANCE
        return names and gross

    def book_gross() -> float:
        return math.fsum(abs(t.weight) for t in trades.values())

    def try_open(
        symbol: str,
        kind: TradeKind,
        side: int,
        choice: EventDecision,
        exit_by: date | None,
        key: str,
        confirmed: bool,
    ) -> None:
        if choice.conviction < cfg.min_conviction_open - TOLERANCE:
            clips.append(
                Clip(
                    symbol,
                    MandateRule.POD_RULE,
                    f"conviction {choice.conviction:.2f} below {cfg.min_conviction_open:.2f}: "
                    "not opened",
                )
            )
            return
        if exit_by is None or exit_by <= day:
            clips.append(
                Clip(
                    symbol,
                    MandateRule.POD_RULE,
                    "no short through earnings with unconfirmed borrow (or not shortable): "
                    "not opened",
                )
            )
            return
        weight = size_of(kind, side, choice.conviction, cfg)
        if not room(weight):
            clips.append(
                Clip(
                    symbol,
                    MandateRule.POD_RULE,
                    f"no room in the mandate ({mandate.max_names} names, gross "
                    f"{mandate.max_gross:.3f}): not opened",
                )
            )
            return
        trades[symbol] = EventTrade(
            symbol=symbol,
            kind=kind,
            weight=weight,
            opened=day,
            exit_by=exit_by,
            key=key,
            conviction=float(choice.conviction),
            borrow_confirmed=confirmed if side < 0 else False,
        )
        opened.append(symbol)

    if status == "ok":
        for post_c in slate.post:
            choice = decisions.get(post_c.symbol)
            if choice is None or choice.action is not EventAction.OPEN or post_c.symbol in trades:
                continue
            if choice.side is not None and choice.side.sign != post_c.side:
                clips.append(
                    Clip(
                        post_c.symbol,
                        MandateRule.POD_RULE,
                        f"drift trade against the PEAD direction "
                        f"({'long' if post_c.side > 0 else 'short'}): not opened",
                    )
                )
                continue
            try_open(
                post_c.symbol,
                TradeKind.POST,
                post_c.side,
                choice,
                post_c.exit_by,
                post_c.key,
                post_c.borrow_confirmed,
            )
        for pre_c in slate.pre:
            choice = decisions.get(pre_c.symbol)
            if choice is None or choice.action is not EventAction.OPEN or pre_c.symbol in trades:
                continue
            if choice.side is None:
                clips.append(
                    Clip(
                        pre_c.symbol,
                        MandateRule.POD_RULE,
                        "a pre-event open needs a side: not opened",
                    )
                )
                continue
            side = choice.side.sign
            try_open(
                pre_c.symbol,
                TradeKind.PRE,
                side,
                choice,
                pre_c.exit_for(side),
                pre_c.key,
                pre_c.borrow_confirmed,
            )
    pre_kept, post_kept = _trim(pre_decided, post_decided, day, calendar, cfg)
    new_book = EventBook(book.fingerprint, day, trades, pre_kept, post_kept)
    weights = {s: t.weight for s, t in new_book.trades.items()}
    exits = tuple(sorted(set(held) - set(weights)))
    parts: list[str] = []
    if draft is not None:
        parts.append(_clip_text(draft.rationale.strip(), cfg.rationale_max_chars))
    if status in ("low_quality", "failed"):
        parts.append(f"PM {status}: nothing opens; live trades run to their hard exits.")
    if opened:
        parts.append(
            "Opened: "
            + "; ".join(
                f"{s} {new_book.trades[s].kind.value} {new_book.trades[s].weight:+.4f} "
                f"until {new_book.trades[s].exit_by.isoformat()}"
                for s in sorted(opened)
            )
        )
    if closed:
        parts.append("Closed: " + "; ".join(f"{s} ({r})" for s, r in sorted(closed.items())))
    if slate.research_failed:
        parts.append("Research failed: " + ", ".join(slate.research_failed))
    proposal = PodProposal(
        id=proposal_id_for(pod_id, day),
        pod=pod_id,
        as_of=day,
        target_weights=weights,
        exits=exits,
        rationale="\n".join(parts) or "No event trades.",
    )
    details: dict[str, Any] = {
        "status": str(status),
        "opened": sorted(opened),
        "closed": dict(sorted(closed.items())),
        "live": [t.to_dict() for t in new_book.trades.values()],
        "pre_candidates": [c.symbol for c in slate.pre],
        "post_candidates": [c.symbol for c in slate.post],
        "research_failed": dict(slate.research_failed),
        "gross": new_book.gross,
    }
    return EventOutcome(proposal, tuple(clips), details, new_book)


# --- the PM agent --------------------------------------------------------------------------------


EVENT_MEMORY_QUERY = "event-driven pod decisions: earnings setups, reactions and drift trades"
"""What the PM recalls lessons and its own episodes by."""

RECALLED: tuple[MemoryKind, ...] = ("lesson", "episode")
REQUIRED_INPUTS = ("slate", "live", "settings")


def event_evidence_id(ticker: str) -> str:
    """The evidence id of a listed name's own item: `event:<TICKER>`."""
    return f"event:{ticker}"


def _pct(value: float) -> str:
    return f"{value:+.1%}"


def _pre_text(c: PreCandidate, cars: Sequence[float], margin: int, shortable: bool) -> str:
    e = c.event
    source = e.source or "unknown source"
    estimate = f", an estimate: ±{margin} sessions" if e.estimated else ""
    if cars:
        past = (
            "Past reactions: CARs "
            + ", ".join(_pct(x) for x in cars)
            + f" (mean |CAR| {c.move or 0.0:.1%})."
        )
    else:
        past = "No past reactions known."
    earliest = "unknown" if c.earliest is None else c.earliest.isoformat()
    if not shortable:
        short = "a short is not allowed (not shortable)"
    elif c.exit_short is None:
        short = "a short cannot be held: the session before the reaction is not after today"
    elif c.borrow_confirmed:
        short = f"a short (borrow confirmed) would exit at the close of {c.exit_short.isoformat()}"
    else:
        short = (
            f"a short would exit at the close of {c.exit_short.isoformat()}, before the "
            "reaction (borrow not confirmed)"
        )
    return (
        f"{c.symbol}: earnings {e.event_date.isoformat()} {e.time_of_day} ({source}{estimate}); "
        f"earliest reaction {earliest} ({c.ahead} sessions ahead). {past} A long would "
        f"exit at the close of {c.exit_long.isoformat()}; {short}."
    )


def _post_text(c: PostCandidate, reaction: Mapping[str, float] | None) -> str:
    detail = ""
    if reaction is not None:
        parts = []
        if _finite(reaction.get("gap_return")):
            parts.append(f"gap {_pct(float(reaction['gap_return']))}")
        if _finite(reaction.get("oc_return")):
            parts.append(f"open-to-close {_pct(float(reaction['oc_return']))}")
        if parts:
            detail = f" ({', '.join(parts)})"
    side = "LONG" if c.side > 0 else "SHORT"
    return (
        f"{c.symbol}: earnings reaction over the window ending {c.window_end.isoformat()}: CAR "
        f"{_pct(c.car)}{detail}, {c.age} sessions ago; PEAD signal {side.lower()} with "
        f"confidence {c.confidence:.2f}. A drift trade must be {side} and would exit at the "
        f"close of {c.exit_by.isoformat()}."
    )


def _finite(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _live_text(t: EventTrade) -> str:
    side = "long" if t.side > 0 else "short"
    return (
        f"{t.symbol}: live {t.kind.value}-event trade, {side} {abs(t.weight):.2%} of NAV since "
        f"{t.opened.isoformat()}, hard exit at the close of {t.exit_by.isoformat()}."
    )


def _report_text(symbol: str, name: str, report: AnalystReport, low: bool) -> str:
    flag = ", LOW QUALITY: it failed its checks" if low else ""
    signals = (
        "; ".join(f"{s.name} {s.direction.value} {s.strength:.2f}" for s in report.signals)
        or "none"
    )
    risks = "; ".join(report.risks) or "none"
    return (
        f"{name} on {symbol} (confidence {report.confidence:.2f}{flag}): {report.summary} "
        f"Signals: {signals}. Risks: {risks}."
    )


def event_evidence(
    slate: EventSlate,
    live: Mapping[str, EventTrade],
    *,
    research: Mapping[str, Mapping[str, AnalystReport]] | None = None,
    history: Mapping[str, Sequence[float]] | None = None,
    reactions: Mapping[str, Mapping[str, float]] | None = None,
    news: Mapping[str, Sequence[Evidence]] | None = None,
    news_errors: Mapping[str, str] | None = None,
    shortable: Mapping[str, bool] | None = None,
    pnl: PodPnL | None = None,
    stamp: datetime,
    margin: int = 3,
) -> list[Evidence]:
    """The evidence the PM is shown (plan R8): `event:<SYM>` for each listed name (live trades,
    then pre-event, then post-event candidates), `research:<SYM>:<analyst>` for each light
    report (a low-quality one marked), `news:<SYM>:<n>` for each post-event name's news (its own
    time and text; `news:<SYM>:unavailable` when it could not be read, `news_errors`) and
    `pod:pnl`. The pod's own items are stamped `stamp`. The trades closing today whatever the
    PM says are not evidence: the prompt lists them from `slate.forced_exits`."""
    research, history = research or {}, history or {}
    reactions, news, shortable = reactions or {}, news or {}, shortable or {}
    news_errors = news_errors or {}

    def ev(eid: str, source: str, text: str) -> Evidence:
        return Evidence(id=eid, source=source, as_of=stamp, text=text)

    items = [ev(event_evidence_id(s), "event_book", _live_text(t)) for s, t in live.items()]
    for c in slate.pre:
        items.append(
            ev(
                event_evidence_id(c.symbol),
                "earnings_calendar",
                _pre_text(c, history.get(c.symbol, ()), margin, shortable.get(c.symbol, True)),
            )
        )
    for p in slate.post:
        items.append(
            ev(
                event_evidence_id(p.symbol),
                "earnings_reaction",
                _post_text(p, reactions.get(p.symbol)),
            )
        )
    for c in slate.pre:
        reports = research.get(c.symbol)
        if reports is None:
            continue
        low: frozenset[str] = frozenset(getattr(reports, "low_quality", frozenset()))
        for name, report in reports.items():
            items.append(
                ev(
                    f"research:{c.symbol}:{name}",
                    "light_research",
                    _report_text(c.symbol, name, report, name in low),
                )
            )
    for p in slate.post:
        if p.symbol in news_errors:
            items.append(
                ev(
                    f"news:{p.symbol}:unavailable",
                    "news",
                    f"News on {p.symbol} is unavailable today: {news_errors[p.symbol]}",
                )
            )
        for n, item in enumerate(news.get(p.symbol, ()), start=1):
            items.append(
                Evidence(
                    id=f"news:{p.symbol}:{n}", source=item.source, as_of=item.as_of, text=item.text
                )
            )
    pnl_text = (
        "The pod has no P&L history yet."
        if pnl is None
        else (
            f"Pod P&L since inception {pnl.pnl:,.0f}; drawdown from its high-water mark "
            f"{pnl.drawdown:.1%}."
        )
    )
    items.append(ev("pod:pnl", "pod_pnl", pnl_text))
    return items


def event_problems(
    output: EventDraft,
    slate: EventSlate,
    live: Mapping[str, EventTrade],
    settings: EventDrivenPodConfig,
) -> list[str]:
    """What is wrong with the PM's answer (each a sentence the model can act on): a name not
    listed, one decided twice, OPEN/SKIP on a live trade or HOLD/EXIT on a candidate, a
    pre-event OPEN without a side or short where a short cannot be held, a drift OPEN against
    the PEAD direction, a decision that does not cite its own item, a listed name left out, a
    rationale over the limit."""
    pre = {c.symbol: c for c in slate.pre}
    post = {c.symbol: c for c in slate.post}
    listed = set(live) | set(pre) | set(post)
    problems: list[str] = []
    seen: set[str] = set()
    for d in output.decisions:
        t = d.ticker
        if t not in listed:
            problems.append(f"{t} is not listed; decide only the listed names.")
            continue
        if t in seen:
            problems.append(f"{t} is decided more than once; give one decision per name.")
            continue
        seen.add(t)
        if t in live and d.action in (EventAction.OPEN, EventAction.SKIP):
            problems.append(f"{t} is a live trade: answer HOLD or EXIT.")
        elif t not in live and d.action in (EventAction.HOLD, EventAction.EXIT):
            problems.append(f"{t} is a candidate: answer OPEN or SKIP.")
        elif d.action is EventAction.OPEN and t in pre:
            if d.side is None:
                problems.append(f"The OPEN of {t} needs a side, LONG or SHORT.")
            elif d.side is EventSide.SHORT and pre[t].exit_short is None:
                problems.append(f"{t} cannot be held short before its earnings; OPEN LONG or SKIP.")
        elif d.action is EventAction.OPEN and t in post:
            want = EventSide.LONG if post[t].side > 0 else EventSide.SHORT
            if d.side is not None and d.side is not want:
                problems.append(
                    f"A drift trade on {t} must follow the PEAD direction ({want.value})."
                )
        own = event_evidence_id(t)
        if own not in d.evidence_ids:
            problems.append(f"The decision on {t} must cite its item, {own}.")
    missing = sorted(listed - seen)
    if missing:
        problems.append("Decide every listed name; missing: " + ", ".join(missing) + ".")
    if len(output.rationale) > settings.rationale_max_chars:
        problems.append(f"The rationale is longer than {settings.rationale_max_chars} characters.")
    return problems


class EventPM(BaseAgent[EventDraft]):
    """The Event-Driven PM (deep tier, no tools, prompt `pod_event_driven.j2`): OPEN or SKIP
    with a side and a conviction for each candidate, HOLD or EXIT for each live trade (plan D8).

    Inputs: `slate` (`EventSlate`), `live` (symbol -> `EventTrade`: the live trades to decide),
    `settings` (`EventDrivenPodConfig`; the trades closing today are listed from the slate's
    `forced_exits`), and optionally `research` (symbol -> its light reports), `history`
    (symbol -> past CARs), `reactions` (symbol -> its latest reaction's `gap_return`,
    `oc_return`, `car`), `news` (symbol -> `Evidence`), `news_errors` (symbol -> why its news
    could not be read), `shortable` (symbol -> the static flag) and `pnl` (`PodPnL`)."""

    name = "event_driven_pm"
    tier = "deep"
    output_schema = EventDraft
    prompt_template = "pod_event_driven.j2"
    tools: ClassVar[tuple[str, ...]] = ()

    @property
    def audit(self) -> AuditLog | None:
        """Where the agent's `AGENT_REPORT` events go (None: not recorded)."""
        return self._audit

    def prepare(self, ctx: AgentContext) -> AgentContext:
        missing = [key for key in REQUIRED_INPUTS if key not in ctx.inputs]
        if missing:
            raise ConfigError(f"{self.name} needs inputs {missing}")
        settings: EventDrivenPodConfig = ctx.inputs["settings"]
        evidence = event_evidence(
            ctx.inputs["slate"],
            ctx.inputs["live"],
            research=ctx.inputs.get("research"),
            history=ctx.inputs.get("history"),
            reactions=ctx.inputs.get("reactions"),
            news=ctx.inputs.get("news"),
            news_errors=ctx.inputs.get("news_errors"),
            shortable=ctx.inputs.get("shortable"),
            pnl=ctx.inputs.get("pnl"),
            stamp=ctx.as_of.cutoff - timedelta(microseconds=1),
            margin=settings.estimate_margin_sessions,
        )
        return AgentContext(
            ctx.view,
            run_id=ctx.run_id,
            memory=ctx.memory,
            inputs={**ctx.inputs, "evidence": evidence},
        )

    def gather(self, ctx: AgentContext) -> Sequence[Evidence]:
        return tuple(ctx.inputs["evidence"])

    def prompt_inputs(self, ctx: AgentContext) -> Mapping[str, Any]:
        settings: EventDrivenPodConfig = ctx.inputs["settings"]
        slate: EventSlate = ctx.inputs["slate"]
        live: Mapping[str, EventTrade] = ctx.inputs["live"]
        texts = {e.id: e.text for e in ctx.inputs["evidence"]}

        def row(symbol: str) -> dict[str, str]:
            text = texts[event_evidence_id(symbol)]
            return {"ticker": symbol, "text": text.removeprefix(f"{symbol}: ")}

        memories = (
            ctx.recall(self.name, EVENT_MEMORY_QUERY, settings.memory_k, kinds=RECALLED)
            if settings.memory_k
            else []
        )
        return {
            "live": [row(s) for s in live],
            "pre": [row(c.symbol) for c in slate.pre],
            "post": [row(c.symbol) for c in slate.post],
            "closing": sorted(slate.forced_exits.items()),
            "pre_weight": f"{settings.pre_event_max_weight:.2%}",
            "post_weight": f"{settings.post_event_max_weight:.2%}",
            "min_conviction": f"{settings.min_conviction_open:.2f}",
            "drift_horizon": settings.drift_horizon_sessions,
            "rationale_max_chars": settings.rationale_max_chars,
            "memories": memories,
        }

    def check_output(self, ctx: AgentContext, output: EventDraft) -> Sequence[str]:
        return event_problems(
            output, ctx.inputs["slate"], ctx.inputs["live"], ctx.inputs["settings"]
        )


# --- the pod -------------------------------------------------------------------------------------


def never_confirmed(symbol: str) -> bool:
    """The default borrow check: no borrow source yet (plan R3, Backlog Stage 60)."""
    del symbol
    return False


class EventDrivenPod(Pod):
    """The Event-Driven pod (module docstring; plan D8): earnings trades with dated hard exits,
    sent as target weights.

    `pm`: its PM agent. `pead`: the PEAD settings it trades with (`quant.alpha.pead`; a view
    made under others is refused, so the event book never mixes settings). `light`: the
    lightweight research path (Stage 40 `LightResearchGraph`) that researches the pre-event
    names; without one no pre-event name is listed (nothing to judge them by). `shortability`:
    symbol -> borrow confirmed? (default: never). `event_book`: a book to continue.

    A failed PM run (`LLMError`) opens nothing and decides nothing; the trades run to their
    hard exits. A pre-event name whose research failed is never opened. An integrity error of
    the research run (`LookAheadError`, `CacheMiss`) raises `OrchestrationError`: the day cannot
    be trusted."""

    def __init__(
        self,
        pod_id: str,
        config: PodConfig,
        pm: EventPM,
        *,
        pead: AlphaPEADConfig | None = None,
        light: "LightResearchGraph | None" = None,
        shortability: Callable[[str], bool] | None = None,
        event_book: EventBook | None = None,
        **kwargs: Any,
    ) -> None:
        settings = config.event_driven
        if settings is None:
            raise ConfigError(
                f"pod {pod_id!r} needs an `event_driven` section (EventDrivenPodConfig)"
            )
        m = config.mandate
        if not (m.long_allowed and m.short_allowed):
            raise ConfigError(
                f"pod {pod_id!r}: the event rules trade both sides; the mandate must allow both"
            )
        if m.max_weight is not None and settings.post_event_max_weight > m.max_weight:
            raise ConfigError(
                f"pod {pod_id!r}: post_event_max_weight {settings.post_event_max_weight} exceeds "
                f"the mandate max_weight {m.max_weight}"
            )
        super().__init__(pod_id, config, **kwargs)
        self._pm = pm
        self._settings = settings
        self._pead = pead if pead is not None else AlphaPEADConfig()
        self._light = light
        self._borrow = shortability if shortability is not None else never_confirmed
        self._fingerprint = event_book_fingerprint(settings, self._pead)
        if event_book is not None:
            event_book.require(self._fingerprint)
        self._state: EventBook | None = event_book
        self._previous: EventBook | None = None
        self._previous_known = event_book is None or event_book.day is None

    @property
    def settings(self) -> EventDrivenPodConfig:
        """The pod's rules (`pods.<id>.event_driven`)."""
        return self._settings

    @property
    def pm(self) -> EventPM:
        """The pod's PM agent."""
        return self._pm

    @property
    def event_book(self) -> EventBook | None:
        """The event book after the latest draft (`None` before one)."""
        return self._state

    def set_event_book(self, book: EventBook) -> None:
        """Continue from `book` (e.g. restored with `EventBook.from_dict`); one made under other
        settings raises `ConfigError`. Its own day cannot be re-drafted (the book before it is
        not known): the next decision is on a later day."""
        book.require(self._fingerprint)
        self._state = book
        self._previous = None
        self._previous_known = book.day is None

    def _start(self, day: date) -> EventBook | None:
        """The book a draft on `day` starts from (`None`: an empty book)."""
        state = self._state
        if state is None or state.day is None:
            return state
        if state.day > day:
            raise ValueError(f"{self.pod_id}: the event book of {state.day} is after {day}")
        if state.day == day:
            if not self._previous_known:
                raise ValueError(
                    f"{self.pod_id}: the event book is already at {day} and the book before it "
                    "is unknown: restore the book of the previous decision to re-draft the day"
                )
            return self._previous
        return state

    def _require_settings(self, view: DataView) -> None:
        if view.config.quant.alpha.pead != self._pead:
            raise ConfigError(
                f"{self.pod_id}: the view's PEAD settings (quant.alpha.pead) differ from the "
                "pod's: build the pod with the settings it trades with"
            )

    def _world(self, view: DataView, book: EventBook, members: frozenset[str]) -> "_World":
        """What the rules read on the view's day (point in time)."""
        cfg, day = self._settings, view.day
        calendar = TradingCalendar(config=view.config.calendar)
        names = sorted(members | set(book.trades))
        # The events that can matter (A10): a pre-event name's earliest reaction within
        # `pre_event_sessions`, and a drift short's next earliest reaction within
        # `drift_horizon_sessions`; an estimated date reacts up to `estimate_margin_sessions`
        # earlier. One more session covers a date on a non-session day.
        span = (
            max(cfg.pre_event_sessions, cfg.drift_horizon_sessions) + cfg.estimate_margin_sessions
        )
        horizon = (calendar.offset(day, span + 1) - day).days
        frame = view.events(names, horizon) if names else pd.DataFrame()
        events = upcoming_earnings(frame, symbols=set(names))
        return _World(view, calendar, events, cfg)

    def _slate(
        self, world: "_World", book: EventBook, members: frozenset[str]
    ) -> tuple[EventSlate, dict[str, str]]:
        cfg, day, calendar = self._settings, world.view.day, world.calendar
        forced = forced_exits(
            book,
            day,
            world.events,
            shortable_of=world.shortable,
            borrow_of=self._borrow,
            calendar=calendar,
            cfg=cfg,
        )
        for symbol in book.trades:
            if symbol not in members and symbol not in forced:
                forced[symbol] = "the name left the universe"
        post = post_event_candidates(
            day,
            members,
            book=book,
            reaction_of=world.reaction,
            events=world.events,
            shortable_of=world.shortable,
            borrow_of=self._borrow,
            calendar=calendar,
            cfg=cfg,
            pead=self._pead,
        )
        pre: tuple[PreCandidate, ...] = ()
        if self._light is not None:
            pre = pre_event_candidates(
                day,
                world.events,
                members=members,
                book=book,
                cars_of=world.cars,
                shortable_of=world.shortable,
                borrow_of=self._borrow,
                calendar=calendar,
                cfg=cfg,
                exclude={c.symbol for c in post},
            )
        return EventSlate(day=day, pre=pre, post=post, forced_exits=forced), forced

    def triggers(self, view: DataView) -> tuple[str, ...]:
        """Why a decision is due on the view's day (plan R15; empty: none): a hard exit today
        (or overdue), pre-event names, fresh reactions. Reads data only; never calls an LLM and
        never changes the pod."""
        self._require_settings(view)
        book = self._start(view.day) or EventBook.empty(self._fingerprint)
        members = frozenset(view.universe(self.universe))
        world = self._world(view, book, members)
        slate, forced = self._slate(world, book, members)
        reasons = [f"hard exit: {s} ({r})" for s, r in sorted(forced.items())]
        if slate.pre:
            reasons.append("pre-event names: " + ", ".join(c.symbol for c in slate.pre))
        if slate.post:
            reasons.append("fresh earnings reactions: " + ", ".join(c.symbol for c in slate.post))
        return tuple(reasons)

    def draft(self, ctx: PodContext) -> ProposalReport:
        """The pod's target weights and exits for `ctx.day` (module docstring); advances the
        event book to the day."""
        cfg, view, day = self._settings, ctx.view, ctx.day
        self._require_settings(view)
        start = self._start(day)
        book = start if start is not None else EventBook.empty(self._fingerprint)
        members = self.universe_members(ctx)
        world = self._world(view, book, members)
        slate, forced = self._slate(world, book, members)
        research: dict[str, Any] = {}
        if slate.pre:
            assert self._light is not None
            found = self._light.run([c.symbol for c in slate.pre], day)
            if found.integrity_errors:
                detail = "; ".join(
                    f"{e.symbol}/{e.node}: {e.kind}: {e.message}" for e in found.integrity_errors
                )
                raise OrchestrationError(
                    f"{self.pod_id}: an integrity error in the light research on {day}: {detail}"
                )
            failed = {
                s: "; ".join(f"{e.node}: {e.kind}: {e.message}" for e in errs) or "failed"
                for s, errs in found.failed.items()
            }
            for c in slate.pre:
                if c.symbol not in found.reports and c.symbol not in failed:
                    failed[c.symbol] = "no reports"
            slate = slate.with_research_failures(failed)
            research = {s: r for s, r in found.reports.items() if s not in failed}
        live = {s: t for s, t in book.trades.items() if s not in forced}
        news, news_errors = world.news([c.symbol for c in slate.post])
        status: EventStatus = "skipped"
        answer: EventDraft | None = None
        error: str | None = None
        if slate.pre or slate.post or live:
            inputs = {
                "slate": slate,
                "live": live,
                "settings": cfg,
                "research": research,
                "history": {c.symbol: world.cars(c.symbol) for c in slate.pre},
                "reactions": {c.symbol: world.reaction_row(c.symbol) for c in slate.post},
                "news": news,
                "news_errors": news_errors,
                "shortable": {c.symbol: world.shortable(c.symbol) for c in slate.pre},
                "pnl": self.pnl(),
            }
            agent_ctx = AgentContext(view, run_id=ctx.run_id, memory=ctx.memory, inputs=inputs)
            try:
                out = self._pm.run(agent_ctx)
            except LLMError as exc:  # fail safe (R13): no new risk
                status, error = "failed", str(exc)
                _log.error("pod.pm_failed", pod=self.pod_id, as_of=day.isoformat(), error=error)
            else:
                answer = out.output
                status = "low_quality" if out.low_quality else "ok"
        outcome = decide_events(
            self.pod_id,
            slate,
            book,
            answer,
            status=status,
            cfg=cfg,
            mandate=self.mandate,
            calendar=world.calendar,
            held=self.book_on(day).held,
        )
        self._previous, self._previous_known = start, True
        self._state = outcome.book
        details = {
            "pm_status": status,
            "pm_error": error,
            **outcome.details,
            "pre_event_research": "light" if self._light is not None else "unavailable",
            "research": {
                s: {"analysts": list(r), "low_quality": sorted(getattr(r, "low_quality", ()))}
                for s, r in research.items()
            },
        }
        return ProposalReport(proposal=outcome.proposal, clips=outcome.clips, details=details)


@dataclass
class _World:
    """The day's reads behind the rules' callables (each name read once)."""

    view: DataView
    calendar: TradingCalendar
    events: Mapping[str, UpcomingEvent]
    cfg: EventDrivenPodConfig
    _shortable: dict[str, bool] = field(default_factory=dict)

    def shortable(self, symbol: str) -> bool:
        """The static `is_shortable` flag; an unknown instrument is not shortable (fail safe)."""
        if symbol not in self._shortable:
            try:
                self._shortable[symbol] = bool(self.view.instrument(symbol).is_shortable)
            except DataError:
                self._shortable[symbol] = False
        return self._shortable[symbol]

    def cars(self, symbol: str) -> tuple[float, ...]:
        """The finite CARs of the name's last `reaction_history` reactions, newest first."""
        frame = self.view.earnings_reactions(symbol, self.cfg.reaction_history)
        values = [float(x) for x in frame["car"]] if not frame.empty else []
        return tuple(x for x in values if math.isfinite(x))

    def reaction(self, symbol: str) -> LatestReaction | None:
        """The name's latest known reaction (Stage 22 `latest_reaction`)."""
        return pead_alpha.latest_reaction(self.view, symbol, self.calendar)

    def news(self, symbols: Sequence[str]) -> tuple[dict[str, list[Evidence]], dict[str, str]]:
        """The recent news of `symbols` (`news_lookback_days`, at most `news_limit` items) and,
        for a name whose news cannot be read (`DataError`), why: shown to the PM as unavailable,
        never a crash (the reaction itself is still evidence)."""
        found: dict[str, list[Evidence]] = {}
        errors: dict[str, str] = {}
        for symbol in symbols:
            try:
                found[symbol] = self.view.news(
                    symbol, self.cfg.news_lookback_days, self.cfg.news_limit
                )
            except DataError as exc:
                errors[symbol] = str(exc)
                _log.warning("event_pod.news_unavailable", symbol=symbol, error=str(exc))
        return found, errors

    def reaction_row(self, symbol: str) -> dict[str, float]:
        """The latest reaction's gap, open-to-close and CAR (fractions; NaN when missing)."""
        frame = self.view.earnings_reactions(symbol, 1)
        if frame.empty:
            return {}
        row = frame.iloc[0]
        return {k: float(row[k]) for k in ("gap_return", "oc_return", "car")}


def event_driven_factory(
    gateway: LLMGateway,
    *,
    light: "LightResearchGraph | None" = None,
    shortability: Callable[[str], bool] | None = None,
    **agent_kwargs: Any,
) -> "PodFactory":
    """A `PodFactory` for the Event-Driven pod: its PM on `gateway` with `agent_kwargs` (traces,
    audit, clock, prompts), the PEAD settings of the config, the research path `light` (the
    orchestration builds it on its lake: `light_research_team`) and the borrow check
    `shortability`; the pod records its proposals in the same `audit`. A fresh event book (the
    orchestration restores a saved one, Stage 55)."""

    def build(pod_id: str, config: PodConfig, atlas: AtlasConfig) -> Pod:
        pm = EventPM(gateway, config=atlas, **agent_kwargs)
        return EventDrivenPod(
            pod_id,
            config,
            pm,
            pead=atlas.quant.alpha.pead,
            light=light,
            shortability=shortability,
            audit=agent_kwargs.get("audit"),
        )

    return build


__all__ = [
    "ESTIMATED_SOURCE",
    "EVENT_MEMORY_QUERY",
    "TIMES_OF_DAY",
    "EventAction",
    "EventBook",
    "EventDecision",
    "EventDraft",
    "EventDrivenPod",
    "EventOutcome",
    "EventPM",
    "EventSide",
    "EventSlate",
    "EventStatus",
    "EventTrade",
    "PostCandidate",
    "PreCandidate",
    "TradeKind",
    "UpcomingEvent",
    "decide_events",
    "drift_exit_by",
    "earliest_reaction",
    "event_book_fingerprint",
    "event_driven_factory",
    "event_evidence",
    "event_evidence_id",
    "event_problems",
    "forced_exits",
    "last_session_before_reaction",
    "latest_reaction",
    "never_confirmed",
    "post_event_candidates",
    "post_key",
    "pre_event_candidates",
    "sessions_ahead",
    "size_of",
    "upcoming_earnings",
]
