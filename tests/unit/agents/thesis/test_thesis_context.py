"""Stage 36 Task 4: the kill-criteria context read from a `DataView` (plan D1, D2)."""

import math
from datetime import date

import pandas as pd
import pytest
from fundamental_world import FundamentalWorld
from news_world import NewsWorld

from atlas.agents.thesis.context import (
    event_types,
    kill_context,
    metric_catalog,
    metric_value,
    next_earnings,
)
from atlas.agents.thesis.kill_criteria import Status, evaluate, parse_criterion
from atlas.core.errors import DataError
from atlas.core.types import Direction
from atlas.data.sentiment import SentimentAggregate
from atlas.data.view import DataView

AS_OF = date(2024, 3, 1)  # both worlds: decision at 08:00, the last known bar is 2024-02-29


def last_raw_close(view: DataView, symbol: str) -> float:
    bars = view.prices([symbol], 5)
    return float(bars[bars["symbol"] == symbol]["close"].iloc[-1])


def test_last_close_is_the_last_bar_known_at_the_cutoff(fworld: FundamentalWorld) -> None:
    view = fworld.view("clean", AS_OF)
    ctx = kill_context(view, "BBB", direction=Direction.LONG, entry_price=50.0, entry_day=AS_OF)
    assert ctx.last_close() == pytest.approx(last_raw_close(view, "BBB"))
    assert ctx.day == AS_OF


def test_bars_after_the_cutoff_never_show(fworld: FundamentalWorld) -> None:
    clean = fworld.view("clean", AS_OF)
    dirty = fworld.view("dirty", AS_OF)  # holds bars to 2024-03-15 known only later
    a = kill_context(clean, "BBB", direction=Direction.LONG, entry_price=50.0, entry_day=AS_OF)
    b = kill_context(dirty, "BBB", direction=Direction.LONG, entry_price=50.0, entry_day=AS_OF)
    assert a.last_close() == b.last_close()


def test_the_decision_day_s_own_bar_is_never_read(fworld: FundamentalWorld) -> None:
    # Stage 36 audit (PIT): the dirty lake holds BBB's 2024-03-01 bar (known after that day's
    # close); a kill criterion checked on 2024-03-01 at 08:00 reads the 2024-02-29 close.
    later = fworld.view("dirty", date(2024, 3, 5)).prices(["BBB"], 5)
    close = dict(zip(pd.to_datetime(later["date"]).dt.date, later["close"], strict=True))
    assert AS_OF in close
    view = fworld.view("dirty", AS_OF)
    ctx = kill_context(view, "BBB", direction=Direction.LONG, entry_price=50.0, entry_day=AS_OF)
    assert ctx.last_close() == pytest.approx(close[date(2024, 2, 29)])
    assert ctx.last_close() != pytest.approx(close[AS_OF])


def test_a_symbol_without_bars_has_no_close(fworld: FundamentalWorld) -> None:
    view = fworld.view("clean", AS_OF)
    ctx = kill_context(view, "NNN", direction=Direction.LONG, entry_price=10.0, entry_day=AS_OF)
    close = ctx.last_close()
    assert close is None or math.isfinite(close)


def test_the_price_basis_is_the_entry_s_across_a_split(fworld: FundamentalWorld) -> None:
    # CCC splits 2:1 on 2024-02-12. A long entered on 2024-02-05 at the pre-split close must not
    # look 50% down after the split: the close is read in the entry's share basis.
    view = fworld.view("clean", AS_OF)
    entry_day = date(2024, 2, 5)
    earlier = fworld.view("clean", entry_day)
    entry_price = last_raw_close(earlier, "CCC")
    ctx = kill_context(
        view, "CCC", direction=Direction.LONG, entry_price=entry_price, entry_day=entry_day
    )
    raw_now = last_raw_close(view, "CCC")
    assert raw_now < 0.75 * entry_price  # the raw close really did halve
    assert ctx.last_close() == pytest.approx(2 * raw_now)  # 2:1 split: entry basis = 2 x raw
    drawdown = evaluate(parse_criterion("drawdown_from_entry(0.25)"), ctx)
    assert drawdown.status is Status.CLEAR


def test_no_split_leaves_the_close_unchanged(fworld: FundamentalWorld) -> None:
    view = fworld.view("clean", AS_OF)
    ctx = kill_context(
        view, "BBB", direction=Direction.SHORT, entry_price=50.0, entry_day=date(2024, 2, 5)
    )
    assert ctx.last_close() == pytest.approx(last_raw_close(view, "BBB"))


def test_an_unknown_symbol_has_no_close_and_no_metric(fworld: FundamentalWorld) -> None:
    # `DataView.prices` leaves out symbols it has no (or blocked) bars for: no close, so the
    # price criteria are `unknown`, never a pass; a symbol without facts has no metrics.
    view = fworld.view("clean", AS_OF)
    ctx = kill_context(view, "NOPE", direction=Direction.LONG, entry_price=1.0, entry_day=AS_OF)
    assert ctx.last_close() is None
    assert evaluate(parse_criterion("price_below(1)"), ctx).status is Status.UNKNOWN
    assert ctx.metric("gross_margin") is None
    assert evaluate(parse_criterion("metric_below(gross_margin, 1)"), ctx).status is Status.UNKNOWN


def test_metrics_are_the_point_in_time_fundamentals(fworld: FundamentalWorld) -> None:
    view = fworld.view("clean", AS_OF)
    series = view.fundamentals("AAA")
    ctx = kill_context(view, "AAA", direction=Direction.LONG, entry_price=100.0, entry_day=AS_OF)
    assert ctx.metric("gross_margin") == pytest.approx(float(series["gross_margin"]))
    assert ctx.metric("no_such_metric") is None


def test_the_dirty_lake_s_later_quarter_never_shows(fworld: FundamentalWorld) -> None:
    clean = metric_value(fworld.view("clean", AS_OF), "AAA", "gross_margin")
    dirty = metric_value(fworld.view("dirty", AS_OF), "AAA", "gross_margin")
    assert clean == dirty


def test_the_catalog_lists_finite_metrics_and_the_sentiment_score(
    fworld: FundamentalWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        DataView, "sentiment", lambda self, symbol: SentimentAggregate(0.25, 3, 1.5)
    )
    view = fworld.view("clean", AS_OF)
    catalog = metric_catalog(view, "AAA")
    series = view.fundamentals("AAA")
    finite = sorted(name for name, value in series.items() if math.isfinite(float(value)))
    assert catalog == tuple(sorted([*finite, "sentiment_score"]))
    assert metric_value(view, "AAA", "sentiment_score") == 0.25


def test_an_undefined_sentiment_is_not_a_metric(
    fworld: FundamentalWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        DataView, "sentiment", lambda self, symbol: SentimentAggregate(math.nan, 0, 0.0)
    )
    view = fworld.view("clean", AS_OF)
    assert "sentiment_score" not in metric_catalog(view, "AAA")
    assert metric_value(view, "AAA", "sentiment_score") is None


def test_events_since_the_entry_include_company_and_macro_events(nworld: NewsWorld) -> None:
    view = nworld.view("clean", AS_OF)
    # AAA reported on 2024-02-01 (after the close); a CPI release is scheduled for 03-12.
    assert event_types(view, "AAA", date(2024, 1, 15)) == frozenset({"earnings"})
    assert event_types(view, "AAA", date(2024, 2, 1)) == frozenset({"earnings"})  # after 08:00
    assert event_types(view, "AAA", date(2024, 2, 2)) == frozenset()


def test_an_event_before_the_entry_decision_does_not_count(nworld: NewsWorld) -> None:
    view = nworld.view("clean", AS_OF)
    # Entered on 2024-02-01 at 08:00 ET, a report out at 21:30 UTC (16:30 ET) the same day
    # happened after the entry: it counts. One a day later than the entry day does not exist
    # here, and one before the entry (the 2024-02-01 report for an entry on 02-02) does not.
    assert "earnings" in event_types(view, "AAA", date(2024, 2, 1))
    assert "earnings" not in event_types(view, "AAA", date(2024, 2, 2))


def test_later_events_never_show(nworld: NewsWorld) -> None:
    clean = event_types(nworld.view("clean", AS_OF), "AAA", date(2024, 2, 2))
    dirty = event_types(nworld.view("dirty", AS_OF), "AAA", date(2024, 2, 2))
    assert clean == dirty == frozenset()  # the 2024-03-04 report is known only later


def test_a_scheduled_event_has_not_happened(nworld: NewsWorld) -> None:
    view = nworld.view("clean", AS_OF)
    # 2024-03-07 earnings (scheduled) is in the future at 2024-03-01.
    assert event_types(view, "AAA", date(2024, 2, 2)) == frozenset()


def test_macro_events_count_once_they_happened(nworld: NewsWorld) -> None:
    after = nworld.view("clean", date(2024, 3, 13))
    assert "cpi" in event_types(after, "AAA", date(2024, 3, 1))
    before = nworld.view("clean", date(2024, 3, 12))  # 08:00 ET, the release is at 12:30 UTC
    assert "cpi" not in event_types(before, "AAA", date(2024, 3, 1))


def test_sentiment_is_unknown_when_the_news_was_never_ingested(fworld: FundamentalWorld) -> None:
    # The Stage 29 world has no news table: a gap is `unknown`, not a crash of the daily run.
    view = fworld.view("clean", AS_OF)
    assert metric_value(view, "BBB", "sentiment_score") is None
    assert "sentiment_score" not in metric_catalog(view, "BBB")
    with pytest.raises(DataError):
        metric_value(view, "ZZZ", "sentiment_score")  # an unknown symbol still raises


def test_the_next_earnings_date_is_the_first_scheduled_one(nworld: NewsWorld) -> None:
    view = nworld.view("clean", AS_OF)
    assert next_earnings(view, "AAA") == date(2024, 3, 7)  # scheduled, after the close
    assert next_earnings(view, "P01") == date(2024, 3, 5)
    # P02 has only last year's report (2023-03-09): the data layer's estimate counts
    assert next_earnings(view, "P02") == date(2024, 3, 7)


def test_the_next_earnings_date_is_unknown_without_events(fworld: FundamentalWorld) -> None:
    # the Stage 29 world has no events table: unknown (None), not a failure
    assert next_earnings(fworld.view("clean", AS_OF), "BBB") is None


def test_later_schedules_never_show(nworld: NewsWorld) -> None:
    assert next_earnings(nworld.view("dirty", AS_OF), "AAA") == date(2024, 3, 7)
