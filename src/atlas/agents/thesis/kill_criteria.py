"""The kill-criteria DSL (Stage 36, plan D1): a small, deterministic language for the conditions
that prove an investment thesis wrong, and the code that checks them every day.

A criterion is one call, `name(arg, ...)`, in lower case, with no nesting and no operators:

- `price_below(x)` / `price_above(x)`: the last close known at the evaluation day is below /
  above `x` (price units, `x` > 0);
- `drawdown_from_entry(pct)`: the adverse move since the entry close reaches `pct`, a fraction
  in (0, 1) (0.15 = 15%); adverse is a fall for a LONG thesis and a rise for a SHORT one, and a
  FLAT thesis has nothing to fall from;
- `metric_below(name, x)` / `metric_above(name, x)`: the point-in-time metric `name` (lower
  snake case) is below / above `x`;
- `date_passed(d)`: the evaluation day is strictly after the ISO date `d`;
- `event_occurred(type)`: an event of `type` (`earnings`, `fomc`, ...) for the ticker, or a
  macro event, dated after the entry day has happened before the evaluation cutoff.

Thresholds are strict: a close equal to `x` does not hit `price_below(x)`. Parsing is
`parse_criterion(text)`: it returns a frozen criterion whose `text` is the canonical form
(numbers without trailing zeros or exponent, one space after each comma), so equal criteria
compare equal and `parse_criterion(c.text) == c`. Anything else raises `ThesisError`: unknown
predicate, wrong arity, a number that is not a plain decimal (no NaN, infinity, exponent,
sign on a price, thousands separator, percent sign), a date that does not exist, trailing
text, nesting, more than `MAX_LENGTH` characters.

Evaluation is `evaluate(criterion, context)`: the `KillContext` hands over the facts (the
day, the thesis direction, the entry price and day, and three lookups that read the data
only when the criterion needs them), so this module never touches storage. A criterion whose
data is missing is not hit and is reported `unknown` with the reason: a gap must neither kill
a thesis nor pass for health (Stage 36 plan D1).
"""

import math
import re
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from typing import ClassVar, Final

from atlas.core.errors import ThesisError
from atlas.core.types import Direction

MAX_LENGTH: Final = 200
"""The longest criterion text parsed, in characters."""

_MAX_MAGNITUDE: Final = Decimal(10) ** 12
_REACH_TOLERANCE: Final = 1e-9
"""A drawdown "reaches" its fraction within this tolerance, so a fall of exactly 10% hits
`drawdown_from_entry(0.1)` although `90 / 100 - 1` is -0.09999999999999998 in floating point."""
_CALL = re.compile(r"([a-z_]+)\(([^()]*)\)")
_NUMBER = re.compile(r"-?[0-9]+(?:\.[0-9]+)?")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_NAME = re.compile(r"[a-z][a-z0-9_]{0,63}")


def _number_text(value: Decimal) -> str:
    """`value` as plain decimal text without trailing zeros (zero is `0`, never `-0`)."""
    if value == 0:
        return "0"
    return format(value.normalize(), "f")


@dataclass(frozen=True)
class Criterion:
    """A parsed kill criterion; subclasses are the predicates of the table above."""

    name: ClassVar[str]

    @property
    def text(self) -> str:
        """The canonical text (`parse_criterion(text)` gives the criterion back)."""
        return f"{self.name}({', '.join(self._args())})"

    def _args(self) -> tuple[str, ...]:
        raise NotImplementedError

    def describe(self) -> str:
        """The criterion in plain language, for reports."""
        raise NotImplementedError


@dataclass(frozen=True)
class PriceBelow(Criterion):
    """Hit when the last close is below `level`."""

    name: ClassVar[str] = "price_below"
    level: Decimal

    def _args(self) -> tuple[str, ...]:
        return (_number_text(self.level),)

    def describe(self) -> str:
        return f"the last close is below {_number_text(self.level)}"


@dataclass(frozen=True)
class PriceAbove(Criterion):
    """Hit when the last close is above `level`."""

    name: ClassVar[str] = "price_above"
    level: Decimal

    def _args(self) -> tuple[str, ...]:
        return (_number_text(self.level),)

    def describe(self) -> str:
        return f"the last close is above {_number_text(self.level)}"


@dataclass(frozen=True)
class DrawdownFromEntry(Criterion):
    """Hit when the adverse move since the entry close reaches `fraction`."""

    name: ClassVar[str] = "drawdown_from_entry"
    fraction: Decimal

    def _args(self) -> tuple[str, ...]:
        return (_number_text(self.fraction),)

    def describe(self) -> str:
        percent = _number_text(self.fraction * 100)
        return f"the price has moved {percent}% against the entry price"


@dataclass(frozen=True)
class MetricBelow(Criterion):
    """Hit when the metric `metric` is below `level`."""

    name: ClassVar[str] = "metric_below"
    metric: str
    level: Decimal

    def _args(self) -> tuple[str, ...]:
        return (self.metric, _number_text(self.level))

    def describe(self) -> str:
        return f"{self.metric} is below {_number_text(self.level)}"


@dataclass(frozen=True)
class MetricAbove(Criterion):
    """Hit when the metric `metric` is above `level`."""

    name: ClassVar[str] = "metric_above"
    metric: str
    level: Decimal

    def _args(self) -> tuple[str, ...]:
        return (self.metric, _number_text(self.level))

    def describe(self) -> str:
        return f"{self.metric} is above {_number_text(self.level)}"


@dataclass(frozen=True)
class DateIsPast(Criterion):
    """Hit when the evaluation day is after `day`."""

    name: ClassVar[str] = "date_passed"
    day: date

    def _args(self) -> tuple[str, ...]:
        return (self.day.isoformat(),)

    def describe(self) -> str:
        return f"the date {self.day.isoformat()} has passed"


@dataclass(frozen=True)
class EventOccurred(Criterion):
    """Hit when an event of `event_type` dated after the entry day has happened."""

    name: ClassVar[str] = "event_occurred"
    event_type: str

    def _args(self) -> tuple[str, ...]:
        return (self.event_type,)

    def describe(self) -> str:
        return f"an event of type {self.event_type} has happened since the entry"


PREDICATES: Final = (
    "price_below",
    "price_above",
    "drawdown_from_entry",
    "metric_below",
    "metric_above",
    "date_passed",
    "event_occurred",
)
"""The predicate names, in the order of the module table."""


def _fail(text: object, why: str) -> ThesisError:
    shown = text if isinstance(text, str) else repr(text)
    if len(shown) > 80:
        shown = f"{shown[:77]}..."
    return ThesisError(f"kill criterion {shown!r}: {why}")


def _arguments(text: str, raw: str, count: int) -> list[str]:
    parts = [part.strip() for part in raw.split(",")] if raw.strip() else []
    if len(parts) != count:
        raise _fail(text, f"expects {count} argument(s), got {len(parts)}")
    return parts


def _decimal(text: str, arg: str, *, what: str) -> Decimal:
    if not _NUMBER.fullmatch(arg):
        raise _fail(text, f"{what} {arg!r} is not a plain decimal number")
    value = Decimal(arg)
    if abs(value) >= _MAX_MAGNITUDE:
        raise _fail(text, f"{what} {arg!r} is out of range")
    return value


def _name(text: str, arg: str, *, what: str) -> str:
    if not _NAME.fullmatch(arg):
        raise _fail(text, f"{what} {arg!r} must be lower case letters, digits and underscores")
    return arg


def parse_criterion(text: str) -> Criterion:
    """The `Criterion` written as `text`; `ThesisError` when it is not exactly one valid call
    of the DSL (see the module docstring)."""
    if not isinstance(text, str):
        raise _fail(text, "is not text")
    if len(text) > MAX_LENGTH:
        raise _fail(text, f"is longer than {MAX_LENGTH} characters")
    call = _CALL.fullmatch(text.strip())
    if call is None:
        raise _fail(text, "is not one call of the form name(argument, ...)")
    name, raw = call.group(1), call.group(2)
    if name not in PREDICATES:
        raise _fail(text, f"unknown predicate {name!r}; known: {', '.join(PREDICATES)}")
    if name in ("price_below", "price_above"):
        (arg,) = _arguments(text, raw, 1)
        level = _decimal(text, arg, what="price")
        if level <= 0:
            raise _fail(text, "the price must be positive")
        return PriceBelow(level) if name == "price_below" else PriceAbove(level)
    if name == "drawdown_from_entry":
        (arg,) = _arguments(text, raw, 1)
        fraction = _decimal(text, arg, what="drawdown")
        if not 0 < fraction < 1:
            raise _fail(text, "the drawdown is a fraction strictly between 0 and 1 (0.15 = 15%)")
        return DrawdownFromEntry(fraction)
    if name in ("metric_below", "metric_above"):
        metric_arg, level_arg = _arguments(text, raw, 2)
        metric = _name(text, metric_arg, what="metric name")
        level = _decimal(text, level_arg, what="threshold")
        return MetricBelow(metric, level) if name == "metric_below" else MetricAbove(metric, level)
    if name == "date_passed":
        (arg,) = _arguments(text, raw, 1)
        if not _DATE.fullmatch(arg):
            raise _fail(text, f"date {arg!r} is not YYYY-MM-DD")
        try:
            return DateIsPast(date.fromisoformat(arg))
        except ValueError:
            raise _fail(text, f"date {arg!r} does not exist") from None
    (arg,) = _arguments(text, raw, 1)
    return EventOccurred(_name(text, arg, what="event type"))


def check_for_direction(criterion: Criterion, direction: Direction) -> None:
    """`ThesisError` when `criterion` makes no sense for a thesis in `direction`: a drawdown
    needs a side to be adverse for, so it is refused for FLAT."""
    if isinstance(criterion, DrawdownFromEntry) and direction is Direction.FLAT:
        raise ThesisError(
            f"kill criterion {criterion.text!r}: a FLAT thesis has no adverse move "
            "(use price_below / price_above)"
        )


class Status(StrEnum):
    """The outcome of checking one criterion: `HIT` (the thesis is wrong), `CLEAR`, or
    `UNKNOWN` (the data needed is missing: not a hit, and never a pass)."""

    HIT = "hit"
    CLEAR = "clear"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class CriterionResult:
    """What checking `criterion` found: its `status`, what was `observed` (for the report)
    and `reason` (why the status, in a sentence)."""

    criterion: Criterion
    status: Status
    observed: str
    reason: str

    @property
    def hit(self) -> bool:
        """True when the criterion is hit."""
        return self.status is Status.HIT


@dataclass(frozen=True)
class KillContext:
    """The facts a kill criterion is checked against, for one thesis on one day.

    `day` is the evaluation day (on or after `entry_day`), `direction` the thesis direction,
    `entry_price` the close it was entered at (positive, finite). The three lookups read the
    data only when a criterion needs it, all point in time at `day`'s cutoff: `last_close()`
    is the last close known (`None` when there is none), `metric(name)` the value of a named
    metric (`None` when unknown) and `events_since(entry_day)` the types of the events dated
    after `entry_day` that have happened (`None` when the events are unavailable).
    """

    day: date
    direction: Direction
    entry_price: float
    entry_day: date
    last_close: Callable[[], float | None]
    metric: Callable[[str], float | None]
    events_since: Callable[[date], Collection[str] | None]

    def __post_init__(self) -> None:
        if not math.isfinite(self.entry_price) or self.entry_price <= 0:
            raise ThesisError(f"entry price must be positive and finite, got {self.entry_price}")
        if self.day < self.entry_day:
            raise ThesisError(f"evaluation day {self.day} is before the entry day {self.entry_day}")


def _finite(value: float | None) -> float | None:
    return value if value is not None and math.isfinite(value) else None


def evaluate(criterion: Criterion, context: KillContext) -> CriterionResult:
    """Check `criterion` against `context` (see the module docstring). `ThesisError` for a
    drawdown on a FLAT thesis; an exception raised by a lookup propagates (no silent pass)."""
    check_for_direction(criterion, context.direction)

    def result(status: Status, observed: str, reason: str) -> CriterionResult:
        return CriterionResult(criterion, status, observed, reason)

    if isinstance(criterion, PriceBelow | PriceAbove | DrawdownFromEntry):
        close = _finite(context.last_close())
        if close is None:
            return result(Status.UNKNOWN, "no close", "no close is known at the evaluation day")
        observed = f"last close {close:.2f}"
        if isinstance(criterion, PriceBelow):
            hit = close < float(criterion.level)
            return result(
                Status.HIT if hit else Status.CLEAR, observed, criterion.describe() + f": {hit}"
            )
        if isinstance(criterion, PriceAbove):
            hit = close > float(criterion.level)
            return result(
                Status.HIT if hit else Status.CLEAR, observed, criterion.describe() + f": {hit}"
            )
        sign = context.direction.sign
        adverse = -sign * (close / context.entry_price - 1)
        hit = adverse >= float(criterion.fraction) - _REACH_TOLERANCE
        return result(
            Status.HIT if hit else Status.CLEAR,
            f"{observed}, adverse move {adverse:.1%} from the entry {context.entry_price:.2f}",
            criterion.describe() + f": {hit}",
        )
    if isinstance(criterion, MetricBelow | MetricAbove):
        value = _finite(context.metric(criterion.metric))
        if value is None:
            return result(
                Status.UNKNOWN,
                f"{criterion.metric} unknown",
                f"the metric {criterion.metric} is not known at the evaluation day",
            )
        hit = (
            value < float(criterion.level)
            if isinstance(criterion, MetricBelow)
            else value > float(criterion.level)
        )
        return result(
            Status.HIT if hit else Status.CLEAR,
            f"{criterion.metric} = {value:.4g}",
            criterion.describe() + f": {hit}",
        )
    if isinstance(criterion, DateIsPast):
        hit = context.day > criterion.day
        return result(
            Status.HIT if hit else Status.CLEAR,
            f"evaluation day {context.day.isoformat()}",
            criterion.describe() + f": {hit}",
        )
    assert isinstance(criterion, EventOccurred)
    types = context.events_since(context.entry_day)
    if types is None:
        return result(Status.UNKNOWN, "events unavailable", "no event data at the evaluation day")
    hit = criterion.event_type in types
    seen = ", ".join(sorted(types)) or "none"
    return result(
        Status.HIT if hit else Status.CLEAR,
        f"events since the entry: {seen}",
        criterion.describe() + f": {hit}",
    )


def evaluate_all(
    criteria: Iterable[Criterion], context: KillContext
) -> tuple[CriterionResult, ...]:
    """`evaluate` each criterion, in order."""
    return tuple(evaluate(criterion, context) for criterion in criteria)


__all__ = [
    "MAX_LENGTH",
    "PREDICATES",
    "Criterion",
    "CriterionResult",
    "DateIsPast",
    "DrawdownFromEntry",
    "EventOccurred",
    "KillContext",
    "MetricAbove",
    "MetricBelow",
    "PriceAbove",
    "PriceBelow",
    "Status",
    "check_for_direction",
    "evaluate",
    "evaluate_all",
    "parse_criterion",
]
