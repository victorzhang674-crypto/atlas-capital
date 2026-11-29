"""Stage 32 Task 4: the sentiment test world builds, and `DataView` reads what the tools will."""

import math
from datetime import date

import pytest
from sentiment_world import (
    AS_OF,
    BENCHMARK,
    LAST,
    NEWS_SESSIONS,
    QUIET,
    SILENT,
    STOCK,
    TURN,
    SentimentWorld,
    headline_score,
    news_days,
)


def test_the_view_reads_every_article_of_the_stock(sworld: SentimentWorld) -> None:
    ids = [e.id for e in sworld.view().news(STOCK, 200, 500)]
    # one article per news session, none dropped as a copy of the day before
    assert len(ids) == NEWS_SESSIONS == len(set(ids))
    assert len(news_days()) == NEWS_SESSIONS and news_days()[-1] == date(2024, 5, 31)


def test_the_baseline_is_the_last_two_weeks_turned_negative(sworld: SentimentWorld) -> None:
    view = sworld.view()
    detail = view.sentiment_detail(STOCK)
    # 2024-05-20 .. 2024-05-31 (Memorial Day 05-27 has no session): 9 articles
    assert len(detail) == 9
    days = news_days()
    expected = {f"alpaca-a{i:03d}": headline_score(i) for i in range(NEWS_SESSIONS - 9, 100)}
    assert dict(zip(detail["article_id"], detail["score"], strict=True)) == expected
    assert all(i >= TURN for i in range(NEWS_SESSIONS - 9, 100))  # all after the turn
    agg = view.sentiment(STOCK)
    assert agg.articles == 9 and -1.0 < agg.score < 0.0
    weighted = math.fsum(w * s for w, s in zip(detail["weight"], detail["score"], strict=True))
    assert agg.score == pytest.approx(weighted / math.fsum(detail["weight"]))
    assert days[0] < date(2024, 1, 15)  # the history reaches back past the 90-session window


def test_the_quiet_stock_has_older_news_but_no_baseline(sworld: SentimentWorld) -> None:
    view = sworld.view()
    assert view.news(QUIET, 14, 50) == []
    assert len(view.news(QUIET, 60, 50)) > 0
    assert math.isnan(view.sentiment(QUIET).score) and view.sentiment(QUIET).articles == 0
    daily = view.sentiment_daily(QUIET, 90)
    assert daily["score"].notna().sum() > 40  # an older series to compare with


def test_the_silent_stock_has_no_news_at_all(sworld: SentimentWorld) -> None:
    view = sworld.view()
    assert view.news(SILENT, 400, 500) == []
    assert view.sentiment_daily(SILENT, 90)["score"].isna().all()


def test_the_view_reads_the_stocks_recent_posts(sworld: SentimentWorld) -> None:
    posts = sworld.view().social(STOCK, 7, 20)
    # newest first; the post of 2024-05-20 is older than the 7-day window
    assert [e.id for e in posts] == ["social:st-1", "social:st-2", "social:rd-1"]
    assert sworld.view().social(QUIET, 7, 20) == []


def test_prices_reach_the_last_session_before_the_as_of(sworld: SentimentWorld) -> None:
    view = sworld.view()
    bars = view.prices([STOCK, BENCHMARK], 110)
    assert bars["date"].max() == LAST and set(bars["symbol"]) == {STOCK, BENCHMARK}
    assert view.day == AS_OF
    assert STOCK in view.universe("sp500") and BENCHMARK not in view.universe("sp500")


def test_the_dirty_lake_adds_nothing_visible(sworld: SentimentWorld) -> None:
    clean, dirty = sworld.view("clean"), sworld.view("dirty")
    for symbol in (STOCK, QUIET, SILENT):
        assert dirty.news(symbol, 200, 500) == clean.news(symbol, 200, 500)
        assert dirty.sentiment_daily(symbol, 90).equals(clean.sentiment_daily(symbol, 90))
        assert dirty.sentiment_detail(symbol).equals(clean.sentiment_detail(symbol))
        assert dirty.social(symbol, 7, 20) == clean.social(symbol, 7, 20)
    assert dirty.prices([STOCK, BENCHMARK], 110).equals(clean.prices([STOCK, BENCHMARK], 110))


def test_the_dirty_lake_really_holds_later_rows(sworld: SentimentWorld) -> None:
    for table, extra in (("news", 2), ("social_posts", 1), ("prices_daily", 4)):
        clean = sworld.clean.read_table(table)
        dirty = sworld.dirty.read_table(table)
        assert len(dirty) == len(clean) + extra
        assert dirty["available_at"].max() > clean["available_at"].max()
