"""Per-symbol news sentiment: a relevance- and age-weighted mean of article scores.

At a cutoff `c`, article *i* (known, about the symbol, not a copy of an earlier story, not a
roundup: Stage 11's `news_pit_detail`) has weight `relevance_i * 0.5 ** (age_i /
half_life_days)`, `age_i = c - available_at_i` in days. The score is the weighted mean of the
article scores (`score_text`, in [-1, 1]); with no article it is NaN (unknown, never 0). Sums
use `math.fsum`, so the result does not depend on row order. The daily series evaluates this
at each session's decision cutoff. `Sentiment.detail` returns the rows behind one aggregate
(each article with its score and weight, Stage 32), computed by the same code, so the two never
disagree.
"""

import math
from dataclasses import dataclass
from datetime import date, datetime, timedelta

import pandas as pd

from atlas.core.calendar import TradingCalendar
from atlas.core.config import AtlasConfig
from atlas.core.pit import AsOf, assert_no_lookahead
from atlas.core.storage import AVAILABLE_AT, Lake
from atlas.data.news import News, news_pit_detail
from atlas.data.news.pit import DETAIL_COLUMNS
from atlas.data.sentiment.lexicon import (
    NEWS_SENTIMENT,
    Lexicon,
    load_lexicon,
    score_articles,
)

_DAY_SECONDS = 86_400.0

DETAIL_SCORE_COLUMNS = (*DETAIL_COLUMNS, "score", "weight")
"""Columns of `Sentiment.detail`: Stage 11's article detail (`news_pit_detail`) plus the
article's lexicon `score` and its decay `weight` (`relevance * 0.5 ** (age / half-life)`)."""


@dataclass(frozen=True)
class SentimentAggregate:
    """A symbol's sentiment at one cutoff: `score` in [-1, 1] (NaN when no article), the
    number of `articles` used and their total `weight`."""

    score: float
    articles: int
    weight: float


def decay_weights(detail: pd.DataFrame, as_of: AsOf, *, half_life_days: float) -> list[float]:
    """The weight of each row of `detail` (columns `available_at`, `relevance`) at `as_of`, in
    row order: `relevance * 0.5 ** (age / half_life_days)`, the age in days before the cutoff.
    A row not known at `as_of` raises `LookAheadError`."""
    assert_no_lookahead(detail, as_of)
    cutoff = pd.Timestamp(as_of.cutoff)
    ages = [(cutoff - t).total_seconds() / _DAY_SECONDS for t in detail["available_at"]]
    return [
        float(r) * 0.5 ** (age / half_life_days)
        for r, age in zip(detail["relevance"], ages, strict=True)
    ]


def decayed_sentiment(
    detail: pd.DataFrame, as_of: AsOf, *, half_life_days: float
) -> SentimentAggregate:
    """The weighted mean score of `detail` (columns `available_at`, `relevance`, `score`)
    at `as_of` (see the module docstring); `half_life_days` in days. A row not known at
    `as_of` raises `LookAheadError`."""
    weights = decay_weights(detail, as_of, half_life_days=half_life_days)
    if not weights:
        return SentimentAggregate(float("nan"), 0, 0.0)
    total = math.fsum(weights)
    weighted = math.fsum(w * float(s) for w, s in zip(weights, detail["score"], strict=True))
    return SentimentAggregate(weighted / total, len(detail), total)


class Sentiment:
    """Point-in-time lexicon sentiment of a symbol, from the lake's news.

    `config` defaults to `AtlasConfig()` (its calendar sets the decision time of a plain
    `date` as-of; `data.sentiment` the half-life, lookback and limits; `data.news` the
    de-duplication). `lexicon` defaults to `load_lexicon(data.sentiment.lexicon_file)`, loaded
    on first use. A `news` table that was never written raises `DataError`.
    """

    def __init__(
        self, lake: Lake, config: AtlasConfig | None = None, lexicon: Lexicon | None = None
    ) -> None:
        self._lake = lake
        self._cfg = config if config is not None else AtlasConfig()
        self._settings = self._cfg.data.sentiment
        self._lexicon = lexicon

    @property
    def lexicon(self) -> Lexicon:
        """The lexicon used for scoring."""
        if self._lexicon is None:
            self._lexicon = load_lexicon(self._settings.lexicon_file)
        return self._lexicon

    def _as_of(self, as_of: date | AsOf) -> AsOf:
        if isinstance(as_of, AsOf):
            return as_of
        if isinstance(as_of, datetime):
            raise TypeError("pass a trading day (date) or an AsOf, not a datetime")
        return AsOf.for_session(as_of, config=self._cfg.calendar)

    def _scored(
        self, start: datetime, end: datetime
    ) -> tuple[pd.DataFrame, dict[tuple[str, pd.Timestamp], float]]:
        """News in `[start, end)` and the score of each `(article_id, available_at)`.

        A stored `news_sentiment` row wins over a freshly computed score for that same
        version, so an edit's score is not applied to the original text."""
        frame = News(self._lake, self._cfg).articles(start, end)
        live = score_articles(frame, self.lexicon, self._settings)
        scores = {
            (str(i), pd.Timestamp(t)): float(s)
            for i, t, s in zip(live["article_id"], live[AVAILABLE_AT], live["score"], strict=True)
        }
        if frame.empty or not self._lake.has_table(NEWS_SENTIMENT.name):
            return frame, scores
        ids = list(dict.fromkeys(str(i) for i in frame["article_id"]))
        stored = self._lake.read_table(
            NEWS_SENTIMENT.name,
            filters=[
                ("article_id", "in", ids),
                (AVAILABLE_AT, ">=", start),
                (AVAILABLE_AT, "<", end),
            ],
        )
        for row in stored.to_dict(orient="records"):
            scores[(str(row["article_id"]), pd.Timestamp(row[AVAILABLE_AT]))] = float(row["score"])
        return frame, scores

    def _chosen(
        self,
        frame: pd.DataFrame,
        scores: dict[tuple[str, pd.Timestamp], float],
        symbol: str,
        point: AsOf,
    ) -> pd.DataFrame:
        """The articles about `symbol` the aggregate at `point` uses, with their `score`."""
        chosen = news_pit_detail(
            frame,
            symbol,
            point,
            lookback_days=self._settings.lookback_days,
            limit=self._settings.max_articles,
            settings=self._cfg.data.news,
        )
        return chosen.assign(
            score=pd.Series(
                [
                    scores[(str(a), pd.Timestamp(t))]
                    for a, t in zip(chosen["article_id"], chosen["available_at"], strict=True)
                ],
                index=chosen.index,
                dtype="float64",
            )
        )

    def _aggregate(
        self,
        frame: pd.DataFrame,
        scores: dict[tuple[str, pd.Timestamp], float],
        symbol: str,
        point: AsOf,
    ) -> SentimentAggregate:
        chosen = self._chosen(frame, scores, symbol, point)
        return decayed_sentiment(chosen, point, half_life_days=self._settings.half_life_days)

    def _span(self) -> timedelta:
        return timedelta(
            days=self._settings.lookback_days, hours=self._cfg.data.news.dedup_window_hours
        )

    def at(self, symbol: str, as_of: date | AsOf) -> SentimentAggregate:
        """The sentiment of `symbol` at `as_of` (a `date` at the configured decision time, or
        an `AsOf`)."""
        point = self._as_of(as_of)
        frame, scores = self._scored(point.cutoff - self._span(), point.cutoff)
        return self._aggregate(frame, scores, symbol, point)

    def detail(self, symbol: str, as_of: date | AsOf) -> pd.DataFrame:
        """The articles behind `at(symbol, as_of)`: `DETAIL_SCORE_COLUMNS`, the most weight
        first (then the newest, then by `article_id`); empty without articles. Their weighted
        mean score is `at`'s score and their weights sum to its weight."""
        point = self._as_of(as_of)
        frame, scores = self._scored(point.cutoff - self._span(), point.cutoff)
        chosen = self._chosen(frame, scores, symbol, point)
        weights = decay_weights(chosen, point, half_life_days=self._settings.half_life_days)
        out = chosen.assign(weight=pd.Series(weights, index=chosen.index, dtype="float64"))
        out = out.sort_values(
            ["weight", "available_at", "article_id"], ascending=[False, False, True]
        )
        return out[list(DETAIL_SCORE_COLUMNS)].reset_index(drop=True)

    def daily(self, symbol: str, as_of: date | AsOf, days: int | None = None) -> pd.DataFrame:
        """The sentiment of `symbol` at the decision cutoff of each of the last `days` sessions
        up to `as_of` (default `data.sentiment.daily_days`; the last row uses `as_of` itself
        when it is a session): columns `date`, `score` (NaN without articles), `articles`.
        The news window is read once."""
        count = self._settings.daily_days if days is None else days
        if isinstance(count, bool) or not isinstance(count, int) or count < 1:
            raise ValueError(f"days must be a positive integer, got {count!r}")
        point = self._as_of(as_of)
        cal = TradingCalendar(config=self._cfg.calendar)
        last = point.day if cal.is_session(point.day) else cal.prev_session(point.day)
        sessions = cal.sessions(cal.offset(last, -(count - 1)), last)
        points = [
            point if d == point.day else AsOf.for_session(d, config=self._cfg.calendar)
            for d in sessions
        ]
        frame, scores = self._scored(points[0].cutoff - self._span(), points[-1].cutoff)
        values = [self._aggregate(frame, scores, symbol, p) for p in points]
        return pd.DataFrame(
            {
                "date": pd.Series(list(sessions), dtype="object"),
                "score": pd.Series([v.score for v in values], dtype="float64"),
                "articles": pd.Series([v.articles for v in values], dtype="int64"),
            }
        )
