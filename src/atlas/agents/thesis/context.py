"""The kill-criteria context of a thesis, read point in time from a `DataView` (Stage 36, plan
D1 and D2).

`kill_context(view, symbol, direction=..., entry_price=..., entry_day=...)` builds the
`KillContext` that `evaluate` checks criteria against on `view.day`. The three lookups read
the view only when a criterion needs them, so everything is known at the view's cutoff.

**Prices are in the entry's share basis.** A thesis states its price levels, and stores its
entry price, in the prices of the day it was written. A split since then would make a raw
close look like a crash (or a rally), so `last_close()` is the last raw close divided by the
split factor of the entry bar (`DataView.split_factors`): after a 2:1 split a stock that has
not moved reads the same close as at entry. Dividends are not adjusted (a kill price is a
price level).

**Events** count when they happened after the entry decision: an event with a known time at
or after the entry day's cutoff (so not known to the decision, `AsOf.knows`), or a date-only
event dated after the entry day. Company events come from `DataView.past_events`, macro events
(FOMC, CPI, ...) from `DataView.past_macro_events`; both show only what has happened before the
view's cutoff.

**Metrics** are the entries of `DataView.fundamentals(symbol)` (ratios as fractions) and
`sentiment_score` (the lexicon sentiment, in [-1, 1]); a value that is NaN is unknown, and so is
the sentiment of a lake whose news was never ingested (a gap, not a failure: the criterion is
reported `unknown`).
"""

import math
from datetime import date

import pandas as pd

from atlas.agents.thesis.kill_criteria import KillContext
from atlas.core.errors import DataError
from atlas.core.pit import AsOf
from atlas.core.types import Direction
from atlas.data.view import DataView

SENTIMENT_METRIC = "sentiment_score"
"""The metric name of the symbol's lexicon news sentiment."""

_WINDOW_SLACK = 12
"""Sessions read before the entry day (the entry bar and a margin), on top of the calendar days
since it: sessions never outnumber calendar days."""
_EVENTS_READ = 64
"""The most past company events read (a thesis lives for months, not for 64 events)."""


def _finite(value: float) -> float | None:
    return value if math.isfinite(value) else None


def metric_value(view: DataView, symbol: str, name: str) -> float | None:
    """The metric `name` of `symbol` at the view's cutoff, `None` when it is unknown (NaN, or
    not a metric)."""
    if name == SENTIMENT_METRIC:
        try:
            return _finite(float(view.sentiment(symbol).score))
        except DataError:
            view.instrument(symbol)  # a blocked or unknown symbol still raises
            return None  # the news was never ingested: the sentiment is unknown, not an error
    series = view.fundamentals(symbol)
    if name not in series.index:
        return None
    return _finite(float(series[name]))


def metric_catalog(view: DataView, symbol: str) -> tuple[str, ...]:
    """The metrics a `metric_*` criterion on `symbol` may name today (finite ones, sorted):
    the fundamentals and `sentiment_score`."""
    names = {
        str(name)
        for name, value in view.fundamentals(symbol).items()
        if math.isfinite(float(value))
    }
    if metric_value(view, symbol, SENTIMENT_METRIC) is not None:
        names.add(SENTIMENT_METRIC)
    return tuple(sorted(names))


def latest_close(view: DataView, symbol: str) -> float:
    """The last raw close of `symbol` known at the view's cutoff (a thesis' first price
    context; for a thesis already running read `kill_context(...).last_close()`, which is in
    the entry's share basis). `DataError` when no bar is known."""
    bars = view.prices([symbol], _WINDOW_SLACK)
    own = bars[bars["symbol"] == symbol]
    if own.empty:
        raise DataError(f"{symbol}: no close known on {view.day.isoformat()}")
    return float(own["close"].iloc[-1])


def next_earnings(view: DataView, symbol: str) -> date | None:
    """The date of the next earnings report of `symbol` known at the view's cutoff (scheduled
    or estimated, as `DataView.events` shows upcoming events), or `None` when none is known
    or no events were ever ingested (a gap: the first review then falls at the horizon)."""
    try:
        upcoming = view.events([symbol])
    except DataError:
        return None
    own = upcoming[(upcoming["symbol"] == symbol) & (upcoming["event_type"] == "earnings")]
    days = [d for d in own["event_date"] if d >= view.day]
    return min(days) if days else None


def _after_entry(frame: pd.DataFrame, entry_day: date, entry_cutoff: pd.Timestamp) -> set[str]:
    # An instant is known at a cutoff only when it is strictly earlier (`AsOf.knows`): an event
    # stamped at the entry cutoff itself was not known to the entry decision, so it counts.
    timed = frame["event_time"].notna() & (frame["event_time"] >= entry_cutoff)
    dated = frame["event_time"].isna() & frame["event_date"].map(lambda d: d > entry_day)
    keep = (timed | dated.astype(bool)).astype(bool)
    return {str(t) for t in frame.loc[keep, "event_type"]}


def event_types(view: DataView, symbol: str, entry_day: date) -> frozenset[str]:
    """The types of the events of `symbol` and the macro events that happened after the
    decision of `entry_day` and before the view's cutoff."""
    entry_cutoff = pd.Timestamp(AsOf.for_session(entry_day, config=view.config.calendar).cutoff)
    types = _after_entry(view.past_events(symbol, _EVENTS_READ), entry_day, entry_cutoff)
    days = (view.day - entry_day).days + 1
    types |= _after_entry(view.past_macro_events(days), entry_day, entry_cutoff)
    return frozenset(types)


def _entry_basis(view: DataView, symbol: str, entry_day: date, window: int) -> float:
    """The split factor of the entry bar: the last session before `entry_day` (a bar that was
    known at its decision), in `DataView.split_factors`' convention."""
    factors = view.split_factors([symbol], window)[symbol]
    before = factors[factors.index < pd.Timestamp(entry_day)]
    if before.empty:
        raise DataError(f"{symbol}: no session before {entry_day} in the last {window} sessions")
    return float(before.iloc[-1])


def kill_context(
    view: DataView,
    symbol: str,
    *,
    direction: Direction,
    entry_price: float,
    entry_day: date,
) -> KillContext:
    """The `KillContext` of a thesis on `symbol` entered at `entry_price` on `entry_day`
    (see the module docstring), to be evaluated at `view.day`."""
    window = (view.day - entry_day).days + _WINDOW_SLACK

    def last_close() -> float | None:
        bars = view.prices([symbol], window)
        own = bars[bars["symbol"] == symbol]
        if own.empty:
            return None
        return float(own["close"].iloc[-1]) / _entry_basis(view, symbol, entry_day, window)

    return KillContext(
        day=view.day,
        direction=direction,
        entry_price=entry_price,
        entry_day=entry_day,
        last_close=last_close,
        metric=lambda name: metric_value(view, symbol, name),
        events_since=lambda since: event_types(view, symbol, since),
    )


__all__ = [
    "SENTIMENT_METRIC",
    "event_types",
    "kill_context",
    "latest_close",
    "metric_catalog",
    "metric_value",
    "next_earnings",
]
