"""Stage 33 (plan D9): macro events that already happened (`past_macro_events`,
`Events.past_macro`): the macro economist reads the decisions and releases of the last days
next to the calendar ahead (an unscheduled FOMC cut the evening before matters)."""

from datetime import date
from typing import Any

import pandas as pd
import pytest
from events_helpers import REPO_ROOT, event_row, frame, macro_row, utc

from atlas.core.pit import AsOf
from atlas.core.storage import Lake
from atlas.data.events import (
    EVENT_COLUMNS,
    EVENTS,
    MACRO_EVENT_COLUMNS,
    MACRO_EVENTS,
    normalize_events,
    normalize_macro_events,
)
from atlas.data.events.macro_calendar import fomc_events, load_macro_calendar
from atlas.data.events.pit import Events, past_macro_events


def _macro(*rows: dict[str, Any]) -> pd.DataFrame:
    return normalize_macro_events(frame(list(rows), MACRO_EVENT_COLUMNS))


def _reader(lake: Lake, macro: pd.DataFrame, events: pd.DataFrame | None = None) -> Events:
    lake.write_table(MACRO_EVENTS.name, macro, mode="overwrite")
    if events is not None:
        lake.write_table(EVENTS.name, events, mode="upsert")
    return Events(lake)


def _cpi(day: int, hour: int = 13, minute: int = 30) -> dict[str, Any]:
    return macro_row(
        event_id=f"cpi-2024-01-{day:02d}",
        event_date=date(2024, 1, day),
        event_time=utc(2024, 1, day, hour, minute),
    )


def test_events_that_happened_within_the_window_newest_first(tmp_lake: Lake) -> None:
    reader = _reader(tmp_lake, _macro(_cpi(2), _cpi(5), _cpi(9), _cpi(11), _cpi(12)))
    out = reader.past_macro(date(2024, 1, 11), days=7)
    # The 11th's 08:30 ET release is after the cutoff, the 12th ahead; the 2nd is more than
    # 7 calendar days back.
    assert out["event_id"].tolist() == ["cpi-2024-01-09", "cpi-2024-01-05"]
    assert list(out.columns) == list(EVENT_COLUMNS)
    assert out["symbol"].isna().all()


def test_an_event_earlier_on_the_decision_day_is_past(tmp_lake: Lake) -> None:
    early = macro_row(
        event_id="early", event_date=date(2024, 1, 11), event_time=utc(2024, 1, 11, 12)
    )
    reader = _reader(tmp_lake, _macro(early, _cpi(9)))
    assert reader.past_macro(date(2024, 1, 11), days=7)["event_id"].tolist() == [
        "early",
        "cpi-2024-01-09",
    ]


def test_the_window_edge_is_inclusive_in_calendar_days(tmp_lake: Lake) -> None:
    reader = _reader(tmp_lake, _macro(_cpi(3), _cpi(4), _cpi(5)))
    # Like `upcoming_events` (day .. day + horizon), the window is day - days .. day.
    assert reader.past_macro(date(2024, 1, 11), days=7)["event_id"].tolist() == [
        "cpi-2024-01-05",
        "cpi-2024-01-04",
    ]
    assert reader.past_macro(date(2024, 1, 11), days=6)["event_id"].tolist() == ["cpi-2024-01-05"]


def test_an_event_at_or_after_the_cutoff_is_not_past(tmp_lake: Lake) -> None:
    point = AsOf.for_session(date(2024, 1, 11))
    cutoff = pd.Timestamp(point.cutoff)
    at_cutoff = macro_row(event_id="cpi-at", event_time=cutoff.to_pydatetime())
    reader = _reader(tmp_lake, _macro(at_cutoff))
    assert reader.past_macro(point, days=7).empty


def test_an_untimed_event_is_past_only_from_the_next_day(tmp_lake: Lake) -> None:
    rows = [
        macro_row(event_id="nfp-today", event_date=date(2024, 1, 11), event_time=None),
        macro_row(event_id="nfp-yday", event_date=date(2024, 1, 10), event_time=None),
    ]
    reader = _reader(tmp_lake, _macro(*rows))
    assert reader.past_macro(date(2024, 1, 11), days=7)["event_id"].tolist() == ["nfp-yday"]


def test_an_event_not_yet_known_never_shows(tmp_lake: Lake) -> None:
    late = macro_row(event_id="cpi-late", available_at=utc(2024, 1, 12))
    reader = _reader(tmp_lake, _macro(late))
    assert reader.past_macro(date(2024, 1, 11), days=7).empty
    assert reader.past_macro(date(2024, 1, 16), days=7)["event_id"].tolist() == ["cpi-late"]


def test_a_withdrawn_meeting_never_shows_but_the_unscheduled_cut_does(tmp_lake: Lake) -> None:
    calendar = fomc_events(load_macro_calendar(REPO_ROOT / "config" / "macro_calendar.yaml"))
    reader = _reader(tmp_lake, calendar)
    assert reader.past_macro(date(2020, 3, 16), days=7)["event_id"].tolist() == ["fomc-2020-03-15"]
    assert reader.past_macro(date(2020, 3, 19), days=7)["event_id"].tolist() == [
        "fomc-2020-03-15"  # the withdrawn 2020-03-18 meeting never happened
    ]
    assert reader.past_macro(date(2020, 3, 13), days=7).empty


def test_company_events_never_show(tmp_lake: Lake) -> None:
    company = normalize_events(frame([event_row()], EVENT_COLUMNS))
    reader = _reader(tmp_lake, _macro(_cpi(5)), events=company)
    out = reader.past_macro(date(2023, 8, 8), days=10)
    assert out.empty
    assert reader.past_macro(date(2024, 1, 8), days=7)["event_id"].tolist() == ["cpi-2024-01-05"]


def test_bad_arguments(tmp_lake: Lake) -> None:
    reader = _reader(tmp_lake, _macro(_cpi(5)))
    for bad in (0, -1):
        with pytest.raises(ValueError, match="days"):
            reader.past_macro(date(2024, 1, 8), days=bad)
    with pytest.raises(ValueError, match="days"):
        past_macro_events(reader.view(), AsOf.for_session(date(2024, 1, 8)), 0)


def test_an_empty_lake_reads_as_no_events(tmp_lake: Lake) -> None:
    assert Events(tmp_lake).past_macro(date(2024, 1, 8), days=7).empty
