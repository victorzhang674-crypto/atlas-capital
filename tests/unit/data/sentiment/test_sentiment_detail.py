"""Stage 32 D6: the articles behind a symbol's sentiment (`Sentiment.detail`): the rows the
aggregate is computed from, each with its lexicon score and decay weight."""

import math
import random
from datetime import date
from pathlib import Path

import pandas as pd
import pytest
from sentiment_helpers import article, articles, sample_lexicon, utc

from atlas.core.errors import DataError, LookAheadError
from atlas.core.pit import AsOf
from atlas.core.storage import DEFAULT_REGISTRY, Lake
from atlas.data.news import NEWS
from atlas.data.news.dedup import content_hash
from atlas.data.sentiment import Lexicon
from atlas.data.sentiment.aggregate import DETAIL_SCORE_COLUMNS, Sentiment

AS_OF = AsOf.for_session(date(2024, 3, 8))  # Friday 08:00 EST = 13:00 UTC


@pytest.fixture
def lexicon(tmp_path: Path) -> Lexicon:
    return sample_lexicon(tmp_path)


def _seed(lake: Lake) -> None:
    rows = [
        article(article_id="alpaca-1", published_at=utc(2024, 3, 7, 13), headline="Strong gains"),
        article(article_id="alpaca-2", published_at=utc(2024, 3, 4, 13),
                headline="Weak demand and a decline"),
        article(article_id="alpaca-3", published_at=utc(2024, 3, 1, 13),
                headline="Apple results", symbols=["AAPL", "MSFT"]),
        article(article_id="alpaca-4", published_at=utc(2024, 3, 8, 13, 30),
                headline="Bankruptcy"),  # after the cutoff
        article(article_id="alpaca-5", published_at=utc(2024, 2, 1, 13), headline="Loss"),  # old
    ]  # fmt: skip
    lake.write_table(NEWS.name, articles(rows), mode="upsert")


def test_detail_rows_are_the_aggregates_articles(tmp_lake: Lake, lexicon: Lexicon) -> None:
    _seed(tmp_lake)
    reader = Sentiment(tmp_lake, lexicon=lexicon)
    rows = reader.detail("AAPL", AS_OF)
    agg = reader.at("AAPL", AS_OF)
    assert list(rows.columns) == list(DETAIL_SCORE_COLUMNS)
    assert set(rows["article_id"]) == {"alpaca-1", "alpaca-2", "alpaca-3"}
    assert len(rows) == agg.articles
    assert math.fsum(rows["weight"]) == pytest.approx(agg.weight, abs=1e-12)
    weighted = math.fsum(w * s for w, s in zip(rows["weight"], rows["score"], strict=True))
    assert weighted / math.fsum(rows["weight"]) == pytest.approx(agg.score, abs=1e-12)


def test_detail_scores_and_weights_known_answer(tmp_lake: Lake, lexicon: Lexicon) -> None:
    _seed(tmp_lake)
    rows = Sentiment(tmp_lake, lexicon=lexicon).detail("AAPL", AS_OF).set_index("article_id")
    assert rows.loc["alpaca-1", "score"] == 1.0  # STRONG, GAINS
    assert rows.loc["alpaca-2", "score"] == -1.0  # WEAK, DECLINE
    assert rows.loc["alpaca-3", "score"] == 0.0  # no list word
    half_life = 3.0  # data.sentiment.half_life_days
    # alpaca-1: one day before the cutoff, relevance as Stage 11 scores it
    relevance = rows.loc["alpaca-1", "relevance"]
    assert rows.loc["alpaca-1", "weight"] == pytest.approx(relevance * 0.5 ** (1 / half_life))
    age_2 = 4.0  # 2024-03-04 13:00 to 2024-03-08 13:00
    assert rows.loc["alpaca-2", "weight"] == pytest.approx(
        rows.loc["alpaca-2", "relevance"] * 0.5 ** (age_2 / half_life)
    )


def test_detail_is_sorted_by_weight_then_newest(tmp_lake: Lake, lexicon: Lexicon) -> None:
    _seed(tmp_lake)
    rows = Sentiment(tmp_lake, lexicon=lexicon).detail("AAPL", AS_OF)
    weights = list(rows["weight"])
    assert weights == sorted(weights, reverse=True)
    assert rows["article_id"].iloc[0] == "alpaca-1"


def test_detail_ties_are_newest_first_then_by_id(tmp_lake: Lake, lexicon: Lexicon) -> None:
    rows = [
        article(article_id="alpaca-b", published_at=utc(2024, 3, 7, 13), headline="Gain"),
        article(article_id="alpaca-a", published_at=utc(2024, 3, 7, 13), headline="Weak"),
    ]
    tmp_lake.write_table(NEWS.name, articles(rows), mode="upsert")
    got = Sentiment(tmp_lake, lexicon=lexicon).detail("AAPL", AS_OF)
    assert got["article_id"].tolist() == ["alpaca-a", "alpaca-b"]


@pytest.mark.parametrize("seed", [0, 1, 2])
def test_detail_does_not_depend_on_the_row_order(
    tmp_path: Path, lexicon: Lexicon, seed: int
) -> None:
    """Re-audit R3 (plan Task 2 "row order independent"): the same articles written in another
    order give the same rows, in the same order, and the same aggregate."""
    rows = [
        article(article_id="alpaca-1", published_at=utc(2024, 3, 7, 13), headline="Strong gains"),
        article(article_id="alpaca-2", published_at=utc(2024, 3, 4, 13), headline="Weak demand"),
        article(article_id="alpaca-3", published_at=utc(2024, 3, 6, 13), headline="Apple results",
                symbols=["AAPL", "MSFT"]),
        article(article_id="alpaca-4", published_at=utc(2024, 3, 6, 13), headline="Gain"),
        article(article_id="alpaca-5", published_at=utc(2024, 3, 6, 13), headline="Decline"),
    ]  # fmt: skip
    base = Lake(tmp_path / "base", registry=DEFAULT_REGISTRY.copy())
    base.write_table(NEWS.name, articles(rows), mode="upsert")
    order = list(range(len(rows)))
    random.Random(seed).shuffle(order)
    other = Lake(tmp_path / "other", registry=DEFAULT_REGISTRY.copy())
    other.write_table(NEWS.name, articles([rows[i] for i in order]), mode="upsert")
    want = Sentiment(base, lexicon=lexicon)
    got = Sentiment(other, lexicon=lexicon)
    pd.testing.assert_frame_equal(got.detail("AAPL", AS_OF), want.detail("AAPL", AS_OF))
    assert got.at("AAPL", AS_OF) == want.at("AAPL", AS_OF)


def test_detail_without_articles_is_empty(tmp_lake: Lake, lexicon: Lexicon) -> None:
    _seed(tmp_lake)
    rows = Sentiment(tmp_lake, lexicon=lexicon).detail("MSFT", date(2024, 2, 1))
    assert rows.empty and list(rows.columns) == list(DETAIL_SCORE_COLUMNS)
    assert (rows["score"].dtype, rows["weight"].dtype) == ("float64", "float64")


def test_equal_weights_list_the_newest_first(tmp_lake: Lake, lexicon: Lexicon) -> None:
    """A headline article six days old and a tagged one three days old weigh the same
    (1.0 x 0.25 = 0.5 x 0.5): the newer one comes first."""
    rows = [
        article(article_id="alpaca-a", published_at=utc(2024, 3, 2, 13), headline="AAPL gains"),
        article(article_id="alpaca-b", published_at=utc(2024, 3, 5, 13), headline="Gains"),
    ]
    tmp_lake.write_table(NEWS.name, articles(rows), mode="upsert")
    got = Sentiment(tmp_lake, lexicon=lexicon).detail("AAPL", AS_OF)
    assert got["relevance"].tolist() == [0.5, 1.0]
    assert got["weight"].tolist() == [0.25, 0.25]
    assert got["article_id"].tolist() == ["alpaca-b", "alpaca-a"]


def test_detail_follows_the_funds_news_settings(tmp_lake: Lake, lexicon: Lexicon) -> None:
    from atlas.core.config import AtlasConfig

    _seed(tmp_lake)
    config = AtlasConfig.model_validate({"data": {"news": {"symbols_relevance": 0.25}}})
    rows = Sentiment(tmp_lake, config, lexicon=lexicon).detail("AAPL", AS_OF)
    default = Sentiment(tmp_lake, lexicon=lexicon).detail("AAPL", AS_OF)
    tagged = default.loc[default["relevance"] < 1.0, "article_id"].tolist()
    assert tagged and set(rows.loc[rows["relevance"] == 0.25, "article_id"]) == set(tagged)


def test_detail_never_shows_a_later_article(tmp_lake: Lake, lexicon: Lexicon) -> None:
    _seed(tmp_lake)
    rows = Sentiment(tmp_lake, lexicon=lexicon).detail("AAPL", AS_OF)
    assert "alpaca-4" not in set(rows["article_id"])
    assert (rows["available_at"] < pd.Timestamp(AS_OF.cutoff)).all()


def test_detail_without_news_raises(tmp_lake: Lake, lexicon: Lexicon) -> None:
    with pytest.raises(DataError, match="ingest_news"):
        Sentiment(tmp_lake, lexicon=lexicon).detail("AAPL", AS_OF)


def test_detail_guard_raises_if_filter_bypassed(
    tmp_lake: Lake, lexicon: Lexicon, monkeypatch: pytest.MonkeyPatch
) -> None:
    _seed(tmp_lake)
    monkeypatch.setattr("atlas.data.news.pit.pit_filter", lambda df, as_of, *a: df.copy())
    monkeypatch.setattr(
        "atlas.data.news.pit.News.articles",
        lambda self, start, end: self._lake.read_table(NEWS.name),
    )
    with pytest.raises(LookAheadError):
        Sentiment(tmp_lake, lexicon=lexicon).detail("AAPL", AS_OF)


def test_a_stored_score_wins_in_the_detail_too(tmp_lake: Lake, lexicon: Lexicon) -> None:
    from atlas.data.sentiment.lexicon import NEWS_SENTIMENT, score_articles

    _seed(tmp_lake)
    stored = score_articles(tmp_lake.read_table(NEWS.name), lexicon)
    stored.loc[stored["article_id"] == "alpaca-3", "score"] = 0.5
    tmp_lake.write_table(NEWS_SENTIMENT.name, stored, mode="upsert")
    reader = Sentiment(tmp_lake, lexicon=lexicon)
    rows = reader.detail("AAPL", AS_OF).set_index("article_id")
    assert rows.loc["alpaca-3", "score"] == 0.5
    weighted = math.fsum(rows["weight"] * rows["score"]) / math.fsum(rows["weight"])
    assert reader.at("AAPL", AS_OF).score == pytest.approx(weighted, abs=1e-12)


def test_an_edit_shows_only_once_it_is_known(tmp_lake: Lake, lexicon: Lexicon) -> None:
    """Re-audit: an article edited after the cutoff shows its original text and score (the
    rows behind the analyst's `lexs:` and `news:` items); once the edit is known, only the edit."""
    original = articles(
        [article(headline="Apple posts strong gains", published_at=utc(2024, 3, 7, 15))]
    )
    revision = original.copy()
    revision["headline"] = "Apple posts weak decline"
    revision["content_hash"] = content_hash("Apple posts weak decline", "")
    revision["available_at"] = pd.to_datetime([utc(2024, 3, 8, 14)], utc=True).as_unit("us")
    tmp_lake.write_table(
        NEWS.name, pd.concat([original, revision], ignore_index=True), mode="upsert"
    )
    reader = Sentiment(tmp_lake, lexicon=lexicon)
    before = reader.detail("AAPL", AS_OF)  # cutoff 2024-03-08 13:00 UTC, before the edit
    assert before[["headline", "score"]].values.tolist() == [["Apple posts strong gains", 1.0]]
    after = reader.detail("AAPL", AsOf(day=date(2024, 3, 8), cutoff=utc(2024, 3, 8, 15)))
    assert after[["headline", "score"]].values.tolist() == [["Apple posts weak decline", -1.0]]
