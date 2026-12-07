"""News volume per name and day (Stage 37, plan D7): the articles `news_pit` would show,
counted in 24-hour buckets before the decision cutoff, for the screen's news-spike source."""

from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest
from news_helpers import article, articles_frame

from atlas.core.errors import DataError
from atlas.core.pit import AsOf
from atlas.core.storage import Lake
from atlas.data.news import NEWS, News, news_pit, news_volume

WORDS = (
    "contract", "merger", "lawsuit", "dividend", "recall", "upgrade", "buyback", "guidance",
    "strike", "patent", "probe", "listing", "spinoff", "layoffs", "outage", "tariff",
)  # fmt: skip
"""Headline words: fuzzy dedup (ratio 92) merges headlines that differ only in numbers or ids,
so test headlines differ in words."""

DAY = date(2024, 5, 1)  # a Wednesday; the cutoff is 08:00 New York = 12:00 UTC
AS_OF = AsOf.for_session(DAY)
CUTOFF = AS_OF.cutoff


def before(hours: float) -> datetime:
    """The instant `hours` before the cutoff (UTC)."""
    return (CUTOFF - timedelta(hours=hours)).astimezone(UTC)


def row(
    article_id: str, hours: float, symbols: list[str], headline: str | None = None, **kw: object
) -> dict[str, object]:
    return article(
        article_id=article_id,
        published_at=before(hours),
        headline=headline or _headline(article_id),
        symbols=symbols,
        **kw,
    )


def _headline(article_id: str) -> str:
    n = sum(ord(c) * 31**i for i, c in enumerate(article_id))
    a, b, c = WORDS[n % 16], WORDS[(n // 16) % 16], WORDS[(n // 256) % 16]
    return f"Company news {article_id}: {a} {b} {c} reported"


def volume(rows: list[dict[str, object]], symbols: list[str], days: int = 3) -> pd.DataFrame:
    return news_volume(articles_frame(rows), symbols, AS_OF, days=days)


def test_articles_are_counted_in_24_hour_buckets_before_the_cutoff() -> None:
    frame = volume(
        [
            row("a1", 0.5, ["AAA"]),
            row("a2", 23.99, ["AAA"]),
            row("a3", 24.0, ["AAA"]),  # exactly 24 h before: yesterday's bucket
            row("a4", 47.0, ["AAA"]),
            row("a5", 50.0, ["AAA"]),
            row("a6", 72.0, ["AAA"]),  # exactly `days` x 24 h before: outside every bucket
            row("b1", 5.0, ["BBB"]),
        ],
        ["AAA", "BBB", "CCC"],
    )
    assert list(frame.index) == ["AAA", "BBB", "CCC"]
    assert frame.index.name == "symbol"
    assert list(frame.columns) == [0, 1, 2]
    assert frame.loc["AAA"].tolist() == [2, 2, 1]
    assert frame.loc["BBB"].tolist() == [1, 0, 0]
    assert frame.loc["CCC"].tolist() == [0, 0, 0]  # untagged: zeros, not absent
    assert (frame.dtypes == "int64").all()


def test_an_article_at_or_after_the_cutoff_is_not_known() -> None:
    frame = volume([row("a1", 0.0, ["AAA"]), row("a2", -1.0, ["AAA"])], ["AAA"])
    assert frame.loc["AAA"].tolist() == [0, 0, 0]


def test_a_roundup_counts_only_where_its_headline_names_the_ticker() -> None:
    many = ["AAA", "BBB", *[f"Z{n:02d}" for n in range(10)]]  # 12 tags > 10: a roundup
    frame = volume(
        [row("r1", 2.0, many, headline="Movers: $AAA leads, others lag")], ["AAA", "BBB"]
    )
    assert frame.loc["AAA"].tolist() == [1, 0, 0]
    assert frame.loc["BBB"].tolist() == [0, 0, 0]


def test_a_republished_copy_is_counted_once() -> None:
    frame = volume(
        [
            row("c1", 30.0, ["AAA"], headline="AAA wins a large contract"),
            row("c2", 3.0, ["AAA"], headline="AAA wins a large contract", provider="yahoo"),
        ],
        ["AAA"],
    )
    assert frame.loc["AAA"].tolist() == [0, 1, 0]


def test_an_edited_article_is_counted_once_at_its_known_version() -> None:
    rows = [
        row("e1", 30.0, ["AAA"], headline="AAA beats estimates"),
        row("e1", 30.0, ["AAA"], headline="AAA beats estimates (updated)", updated_at=before(2.0)),
    ]
    frame = volume(rows, ["AAA"])
    assert int(frame.loc["AAA"].sum()) == 1


def test_counts_match_what_news_pit_shows_over_the_same_window() -> None:
    rows = [row(f"n{n}", 2.0 + 9.7 * n, ["AAA", "BBB"] if n % 2 else ["AAA"]) for n in range(12)]
    frame = articles_frame(rows)
    counts = news_volume(frame, ["AAA", "BBB"], AS_OF, days=5)
    for symbol in ("AAA", "BBB"):
        shown = news_pit(frame, symbol, AS_OF, lookback_days=5, limit=1000)
        # news_pit also keeps an article exactly 5 days old; none is in these rows
        assert int(counts.loc[symbol].sum()) == len(shown)


def test_symbols_are_normalised_and_repeats_collapse() -> None:
    frame = volume([row("a1", 1.0, ["BRK.B"])], ["brk-b", "BRK.B"])
    assert list(frame.index) == ["BRK.B"]
    assert frame.loc["BRK.B"].tolist() == [1, 0, 0]


def test_an_article_tagged_twice_with_the_ticker_is_counted_once() -> None:
    # Stage 37 audit A6: a vendor list that repeats a tag must not double the count.
    frame = volume([row("a1", 1.0, ["AAA", "AAA", "BBB"]), row("a2", 30.0, ["AAA"])], ["AAA"])
    assert frame.loc["AAA"].tolist() == [1, 1, 0]


@pytest.mark.parametrize("days", [0, -1, True, 1.5])
def test_days_must_be_a_positive_integer(days: object) -> None:
    with pytest.raises(ValueError, match="lookback_days must be a positive integer"):
        news_volume(articles_frame([]), ["AAA"], AS_OF, days=days)  # type: ignore[arg-type]


def test_no_symbols_gives_an_empty_frame() -> None:
    frame = volume([row("a1", 1.0, ["AAA"])], [])
    assert frame.empty
    assert list(frame.columns) == [0, 1, 2]


def test_the_reader_reads_the_window_and_a_missing_table_is_a_data_error(tmp_path: Path) -> None:
    lake = Lake(tmp_path / "lake")
    reader = News(lake)
    with pytest.raises(DataError, match="news is empty"):
        reader.volume(["AAA"], DAY, 3)
    lake.write_table(NEWS.name, articles_frame([row("a1", 1.0, ["AAA"]), row("a2", 40.0, ["AAA"])]))
    assert reader.volume(["AAA"], DAY, 3).loc["AAA"].tolist() == [1, 1, 0]
