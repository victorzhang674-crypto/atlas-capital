"""Phase 4 checkpoint, Tier 2 item 2 (Codex audit A1, data half): legacy news rows stored before
the first-fetch rule are re-timed to the vendor's update, and their sentiment scores move with
them."""

from datetime import date
from pathlib import Path

import pandas as pd
import pytest
from news_helpers import FIXTURES, article, articles_frame, utc

from atlas.core.errors import DataError
from atlas.core.pit import AsOf
from atlas.core.storage import Lake
from atlas.data.news import NEWS, News
from atlas.data.news.retime import RetimeReport, retime_lake, retime_news, retime_sentiment
from atlas.data.sentiment.lexicon import (
    NEWS_SENTIMENT,
    Lexicon,
    build_lm_lexicon,
    load_lexicon,
    score_articles,
)
from atlas.data.view import DataView

PUBLISHED = utc(2024, 3, 1, 15)
UPDATED = utc(2024, 3, 1, 18)


def _lexicon(folder: Path) -> Lexicon:
    master = FIXTURES.parent / "sentiment" / "lm_master_sample.csv"
    path = folder / "lm_lexicon.csv"
    build_lm_lexicon(pd.read_csv(master)).to_csv(path, index=False)
    return load_lexicon(path)


def _legacy() -> pd.DataFrame:
    """Three stored rows as a pre-fix ingest wrote them: `available_at = published_at` even
    for the edited article `alpaca-1`; `alpaca-2` was never edited; `alpaca-3` was edited
    before it was published (vendor clock skew)."""
    frame = articles_frame(
        [
            article(
                article_id="alpaca-1",
                headline="Apple posts strong gains",
                published_at=PUBLISHED,
                updated_at=UPDATED,
            ),
            article(article_id="alpaca-2", headline="Apple holds steady", published_at=PUBLISHED),
            article(
                article_id="alpaca-3",
                headline="Apple opens a store",
                published_at=PUBLISHED,
                updated_at=utc(2024, 3, 1, 14),
            ),
        ]
    )
    assert list(frame["available_at"]) == [pd.Timestamp(PUBLISHED)] * 3
    return frame


def test_an_edited_row_is_retimed_to_its_update_and_others_stay() -> None:
    frame = _legacy()
    out, mapping = retime_news(frame)
    by_id = dict(zip(out["article_id"], out["available_at"], strict=True))
    assert by_id["alpaca-1"] == pd.Timestamp(UPDATED)
    assert by_id["alpaca-2"] == pd.Timestamp(PUBLISHED)  # no vendor update
    assert by_id["alpaca-3"] == pd.Timestamp(PUBLISHED)  # update before the stored stamp
    assert list(mapping["article_id"]) == ["alpaca-1"]
    assert list(mapping["old_available_at"]) == [pd.Timestamp(PUBLISHED)]
    assert list(mapping["available_at"]) == [pd.Timestamp(UPDATED)]
    # nothing else in the rows changes, and the input is not modified
    pd.testing.assert_frame_equal(
        out.drop(columns="available_at"), frame.drop(columns="available_at")
    )
    assert frame["available_at"].iloc[0] == pd.Timestamp(PUBLISHED)
    assert str(out["available_at"].dtype) == str(frame["available_at"].dtype)


def test_retiming_twice_changes_nothing() -> None:
    once, _ = retime_news(_legacy())
    twice, mapping = retime_news(once)
    assert mapping.empty
    pd.testing.assert_frame_equal(once, twice)


def test_a_later_version_keeps_its_stamp_and_the_order_holds() -> None:
    first = articles_frame([article(article_id="alpaca-1", updated_at=UPDATED)])
    second = articles_frame(
        [article(article_id="alpaca-1", headline="Apple jumps 4%", updated_at=utc(2024, 3, 2, 9))]
    )
    second["available_at"] = pd.to_datetime([utc(2024, 3, 2, 9)], utc=True).as_unit("us")
    out, mapping = retime_news(pd.concat([second, first], ignore_index=True))
    ordered = out.sort_values("available_at")
    assert list(ordered["headline"]) == ["Apple shares rise", "Apple jumps 4%"]
    assert list(ordered["available_at"]) == [
        pd.Timestamp(UPDATED),
        pd.Timestamp(utc(2024, 3, 2, 9)),
    ]
    assert len(mapping) == 1


def test_a_retime_that_would_reorder_or_merge_versions_raises() -> None:
    first = articles_frame([article(article_id="alpaca-1", updated_at=utc(2024, 3, 2, 12))])
    second = articles_frame([article(article_id="alpaca-1", headline="Apple jumps 4%")])
    second["available_at"] = pd.to_datetime([utc(2024, 3, 2, 9)], utc=True).as_unit("us")
    with pytest.raises(DataError, match="alpaca-1"):
        retime_news(pd.concat([first, second], ignore_index=True))
    second["available_at"] = pd.to_datetime([utc(2024, 3, 2, 12)], utc=True).as_unit("us")
    with pytest.raises(DataError, match="alpaca-1"):
        retime_news(pd.concat([first, second], ignore_index=True))


def test_sentiment_rows_follow_the_mapping(tmp_path: Path) -> None:
    frame = _legacy()
    scores = score_articles(frame, _lexicon(tmp_path))
    _, mapping = retime_news(frame)
    moved = retime_sentiment(scores, mapping)
    by_id = dict(zip(moved["article_id"], moved["available_at"], strict=True))
    assert by_id == {
        "alpaca-1": pd.Timestamp(UPDATED),
        "alpaca-2": pd.Timestamp(PUBLISHED),
        "alpaca-3": pd.Timestamp(PUBLISHED),
    }
    pd.testing.assert_frame_equal(
        moved.drop(columns="available_at"), scores.drop(columns="available_at")
    )
    # a second pass with an empty mapping changes nothing
    pd.testing.assert_frame_equal(retime_sentiment(moved, mapping.iloc[0:0]), moved)


def test_a_sentiment_row_landing_on_a_stored_key_raises(tmp_path: Path) -> None:
    frame = _legacy()
    scores = score_articles(frame, _lexicon(tmp_path))
    clash = scores.iloc[[0]].copy()
    clash["available_at"] = pd.to_datetime([UPDATED], utc=True).as_unit("us")
    _, mapping = retime_news(frame)
    with pytest.raises(DataError, match="alpaca-1"):
        retime_sentiment(pd.concat([scores, clash], ignore_index=True), mapping)


def _lake_with_legacy_rows(lake: Lake, lexicon: Lexicon) -> None:
    frame = _legacy()
    lake.write_table(NEWS.name, frame, mode="upsert")
    scores = score_articles(frame, lexicon)
    # a stored score that differs from a fresh one shows which the reader used
    scores.loc[scores["article_id"] == "alpaca-1", "score"] = 0.25
    lake.write_table(NEWS_SENTIMENT.name, scores, mode="upsert")


def test_retime_lake_moves_both_tables_and_is_idempotent(tmp_lake: Lake, tmp_path: Path) -> None:
    lexicon = _lexicon(tmp_path)
    _lake_with_legacy_rows(tmp_lake, lexicon)
    report = retime_lake(tmp_lake)
    assert report == RetimeReport(
        news_rows=3,
        news_retimed=1,
        sentiment_rows=3,
        sentiment_retimed=1,
        sentiment_unmatched=0,
    )
    news = tmp_lake.read_table(NEWS.name).set_index("article_id")
    scores = tmp_lake.read_table(NEWS_SENTIMENT.name).set_index("article_id")
    assert news.loc["alpaca-1", "available_at"] == pd.Timestamp(UPDATED)
    assert scores.loc["alpaca-1", "available_at"] == pd.Timestamp(UPDATED)
    assert scores.loc["alpaca-1", "score"] == 0.25
    generation = tmp_lake.generation
    again = retime_lake(tmp_lake)
    assert again.news_retimed == 0 and again.sentiment_retimed == 0
    assert tmp_lake.generation == generation  # nothing written the second time


def test_a_retimed_article_is_unseen_until_its_update_in_the_view(
    tmp_lake: Lake, tmp_path: Path
) -> None:
    lexicon = _lexicon(tmp_path)
    _lake_with_legacy_rows(tmp_lake, lexicon)
    between = AsOf(day=date(2024, 3, 1), cutoff=utc(2024, 3, 1, 16))
    after = AsOf(day=date(2024, 3, 1), cutoff=utc(2024, 3, 1, 20))
    before_ids = {e.id for e in DataView(tmp_lake, between, lexicon=lexicon).news("AAPL")}
    assert "news:alpaca-1" in before_ids  # the backdated row: visible before its update

    retime_lake(tmp_lake)
    early = DataView(tmp_lake, between, lexicon=lexicon)
    late = DataView(tmp_lake, after, lexicon=lexicon)
    assert {e.id for e in early.news("AAPL")} == {"news:alpaca-2", "news:alpaca-3"}
    assert "alpaca-1" not in set(early.sentiment_detail("AAPL")["article_id"])
    assert "news:alpaca-1" in {e.id for e in late.news("AAPL")}
    detail = late.sentiment_detail("AAPL").set_index("article_id")
    assert detail.loc["alpaca-1", "score"] == 0.25  # the stored score, found at its new key
    assert detail.loc["alpaca-1", "available_at"] == pd.Timestamp(UPDATED)
    assert News(tmp_lake).articles(utc(2024, 3, 1), utc(2024, 3, 2))["available_at"].max() == (
        pd.Timestamp(UPDATED)
    )


def test_retime_lake_without_a_sentiment_table(tmp_lake: Lake) -> None:
    tmp_lake.write_table(NEWS.name, _legacy(), mode="upsert")
    report = retime_lake(tmp_lake)
    assert report.news_retimed == 1 and report.sentiment_rows == 0
    assert not tmp_lake.has_table(NEWS_SENTIMENT.name)


def test_retime_lake_without_news_raises(tmp_lake: Lake) -> None:
    with pytest.raises(DataError, match="news"):
        retime_lake(tmp_lake)
