"""Stage 36 Task 14 (final mutation run): the edges of the kill-criteria context that the
Stage 29 and news test lakes do not hold (date-only events, an event at the exact entry cutoff,
a decision time other than 08:00, an earnings report on the view's own day, splits right
around the entry). A small stand-in view hands `context` exactly the frames `DataView` would."""

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from types import SimpleNamespace
from typing import Any, cast
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from atlas.agents.thesis.context import event_types, kill_context, next_earnings
from atlas.agents.thesis.kill_criteria import Status, evaluate, parse_criterion
from atlas.core.config import CalendarConfig
from atlas.core.errors import DataError
from atlas.core.types import Direction
from atlas.data.view import DataView

NY = ZoneInfo("America/New_York")
ENTRY = date(2024, 5, 1)
DAY = date(2024, 5, 6)


def _events(rows: list[tuple[datetime | None, date, str]]) -> pd.DataFrame:
    """A past-events frame: `event_time` (aware, UTC; NaT for a date-only event), `event_date`
    and `event_type`, as `DataView.past_events` returns it."""
    times = [pd.NaT if t is None else pd.Timestamp(t).tz_convert("UTC") for t, _, _ in rows]
    return pd.DataFrame(
        {
            "symbol": ["AAA"] * len(rows),
            "event_time": pd.Series(times, dtype="datetime64[ns, UTC]"),
            "event_date": [d for _, d, _ in rows],
            "event_type": [k for _, _, k in rows],
        }
    )


@dataclass
class StandIn:
    """The `DataView` methods `context` reads, with fixed answers."""

    day: date = DAY
    calendar: CalendarConfig = field(default_factory=CalendarConfig)
    company: pd.DataFrame = field(default_factory=lambda: _events([]))
    upcoming: pd.DataFrame = field(default_factory=lambda: _events([]))
    factors: list[float] = field(default_factory=list)
    sessions: list[date] = field(default_factory=list)
    close: float = 100.0

    @property
    def config(self) -> Any:
        return SimpleNamespace(calendar=self.calendar)

    def past_events(self, symbol: str, n: int | None = None) -> pd.DataFrame:
        return self.company[self.company["symbol"] == symbol].head(n)

    def past_macro_events(self, days: int) -> pd.DataFrame:
        return _events([])

    def events(self, symbols: list[str] | None = None) -> pd.DataFrame:
        return self.upcoming

    def split_factors(self, symbols: list[str], lookback: int) -> pd.DataFrame:
        index = pd.DatetimeIndex(pd.to_datetime(self.sessions), name="date")
        return pd.DataFrame({symbols[0]: self.factors}, index=index)

    def prices(self, symbols: list[str], lookback: int) -> pd.DataFrame:
        return pd.DataFrame({"symbol": [symbols[0]], "close": [self.close]})


def view(stand_in: StandIn) -> DataView:
    return cast(DataView, stand_in)


def cutoff(day: date, at: time = time(8, 0)) -> datetime:
    return datetime.combine(day, at, tzinfo=NY)


def test_an_event_at_the_exact_entry_cutoff_happened_after_the_entry() -> None:
    # Audit A8: `AsOf.knows` counts an instant as known only strictly before the cutoff, so an
    # event stamped exactly at the entry cutoff was not known to the entry decision: it is news
    # since the entry, not part of what the thesis was written on.
    stand_in = StandIn(company=_events([(cutoff(ENTRY), ENTRY, "guidance")]))
    assert event_types(view(stand_in), "AAA", ENTRY) == frozenset({"guidance"})


def test_an_event_just_before_the_entry_cutoff_was_known_at_the_entry() -> None:
    early = cutoff(ENTRY) - timedelta(microseconds=1)
    stand_in = StandIn(company=_events([(early, ENTRY, "guidance")]))
    assert event_types(view(stand_in), "AAA", ENTRY) == frozenset()


def test_the_entry_cutoff_follows_the_configured_decision_time() -> None:
    # Decisions at 09:30: a 09:00 report on the entry day was known when the thesis was written.
    report = cutoff(ENTRY, time(9, 0))
    stand_in = StandIn(company=_events([(report, ENTRY, "earnings")]))
    assert event_types(view(stand_in), "AAA", ENTRY) == frozenset({"earnings"})  # 08:00 default
    stand_in.calendar = CalendarConfig(decision_time=time(9, 30))
    assert event_types(view(stand_in), "AAA", ENTRY) == frozenset()


def test_a_date_only_event_counts_from_the_day_after_the_entry() -> None:
    # Without a time, an event dated on the entry day may have come before the 08:00 decision:
    # it does not count; one dated a later day does.
    on_entry = StandIn(company=_events([(None, ENTRY, "dividend")]))
    assert event_types(view(on_entry), "AAA", ENTRY) == frozenset()
    later = StandIn(company=_events([(None, date(2024, 5, 2), "dividend")]))
    assert event_types(view(later), "AAA", ENTRY) == frozenset({"dividend"})


def test_timed_and_date_only_events_mix() -> None:
    rows = [
        (cutoff(date(2024, 5, 3), time(16, 30)), date(2024, 5, 3), "earnings"),
        (None, date(2024, 5, 2), "dividend"),
        (None, ENTRY, "split"),
        (cutoff(date(2024, 4, 30), time(16, 30)), date(2024, 4, 30), "guidance"),
    ]
    stand_in = StandIn(company=_events(rows))
    assert event_types(view(stand_in), "AAA", ENTRY) == frozenset({"earnings", "dividend"})


def test_the_kill_context_reads_events_since_the_entry() -> None:
    stand_in = StandIn(company=_events([(None, date(2024, 5, 2), "earnings")]))
    ctx = kill_context(
        view(stand_in), "AAA", direction=Direction.LONG, entry_price=100.0, entry_day=ENTRY
    )
    assert ctx.events_since(ENTRY) == frozenset({"earnings"})
    assert evaluate(parse_criterion("event_occurred(earnings)"), ctx).status is Status.HIT
    assert evaluate(parse_criterion("event_occurred(guidance)"), ctx).status is Status.CLEAR


def test_the_next_earnings_skips_other_event_types() -> None:
    upcoming = _events([(None, date(2024, 5, 7), "dividend"), (None, date(2024, 5, 9), "earnings")])
    assert next_earnings(view(StandIn(upcoming=upcoming)), "AAA") == date(2024, 5, 9)


def test_an_earnings_report_on_the_view_s_own_day_is_the_next_one() -> None:
    # A report after today's close is still upcoming at 08:00: the review is due today.
    upcoming = _events([(None, DAY, "earnings"), (None, date(2024, 8, 1), "earnings")])
    assert next_earnings(view(StandIn(upcoming=upcoming)), "AAA") == DAY


SESSIONS = [date(2024, 4, 26), date(2024, 4, 29), date(2024, 4, 30), ENTRY, date(2024, 5, 2)]


def test_the_entry_basis_is_the_factor_of_the_last_session_before_the_entry() -> None:
    # The factors differ on every session so the one used shows: the entry price is the close
    # known at the decision, the last bar before the entry day (2024-04-30 here).
    stand_in = StandIn(sessions=SESSIONS, factors=[0.125, 0.25, 0.5, 4.0, 8.0], close=100.0)
    ctx = kill_context(
        view(stand_in), "AAA", direction=Direction.LONG, entry_price=200.0, entry_day=ENTRY
    )
    assert ctx.last_close() == pytest.approx(100.0 / 0.5)


def test_no_session_before_the_entry_is_a_data_error_naming_the_window() -> None:
    stand_in = StandIn(sessions=SESSIONS[3:], factors=[1.0, 1.0])
    ctx = kill_context(
        view(stand_in), "AAA", direction=Direction.LONG, entry_price=200.0, entry_day=ENTRY
    )
    with pytest.raises(DataError) as caught:
        ctx.last_close()
    assert str(caught.value) == "AAA: no session before 2024-05-01 in the last 17 sessions"


class NoEvents(StandIn):
    def events(self, symbols: list[str] | None = None) -> pd.DataFrame:
        raise DataError("events were never ingested")


def test_the_next_earnings_is_unknown_when_the_events_cannot_be_read() -> None:
    # A gap (no events ingested) is no failure: the first review then falls at the horizon.
    assert next_earnings(view(NoEvents()), "AAA") is None
