"""The sentiment analyst's tools (Stage 32): `get_sentiment_series`, `get_social_posts` and
`get_short_interest_proxy` (`SENTIMENT_TOOLS`), `prefetch`, `baseline` and `justifiers`. The
analyst interprets what these return; every number comes through the context's `DataView`
(point in time), and every statistic is computed here, never by the model.

The numeric baseline is Stage 12's lexicon sentiment at the decision cutoff
(`DataView.sentiment`): the relevance- and age-weighted mean of the Loughran-McDonald scores of
the stock's articles of the last `data.sentiment.lookback_days` calendar days (half-life
`data.sentiment.half_life_days`), in [-1, 1], none without an article. Scores are written with
two decimals and a sign.

Evidence, with stable ids:

- `sent:<SYM>:<day>:level`: the baseline (score, articles, total weight) and its place in the
  stock's own daily history of `series_days` sessions (percentile, mean, standard deviation;
  "extreme" at or beyond `extreme_percentile` either way);
- `sent:<SYM>:<day>:trend`: the score `trend_short` and `trend_long` sessions ago and the
  changes since, the high and the low of the history with their dates, the sessions with
  articles;
- `sent:<SYM>:<day>:series`: every `series_step`-th session of the history, oldest first;
- `sent:<SYM>:<day>:price`: the stock's and the benchmark's (`fund.benchmark`) simple return
  over `trend_short`, `trend_long` and `series_days - 1` sessions (to the last known bar)
  beside the change of the sentiment over as many sessions;
- `lexs:<SYM>:<day>`: the articles behind the baseline: how many, and the `articles_shown`
  with the most weight, each with its lexicon score and its share of the total weight;
- `news:<article_id>`: those articles (Stage 11's `to_evidence`: the same id and text as in
  every other tool);
- `soc:<SYM>:<day>:coverage`: the stock's social posts: off in the settings, or how many there
  were in the last `social_lookback_days`, from which sources; `social:<post_id>`: a post;
- `si:<SYM>:<day>:unavailable`: short interest (a stub: no source is connected);
- `gap:<SYM>:<day>:<tool>`: what `prefetch` could not gather, and why.

Computed items are timed one microsecond before the decision cutoff (Stage 29's convention);
articles and posts carry their own publish time. Dates in texts are New York dates. Settings:
`agents.sentiment` (`config/fund.yaml`).
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Annotated, Literal

import pandas as pd
from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from atlas.agents.tools.fundamental_tools import fmt_pct, gap_item
from atlas.agents.tools.registry import Tool
from atlas.core.calendar import market_date
from atlas.core.config import SentimentAnalystConfig
from atlas.core.errors import DataError
from atlas.core.logging import get_logger
from atlas.core.types.instruments import normalize_symbol
from atlas.core.types.research import Evidence
from atlas.data.news import to_evidence
from atlas.data.view import DataView

_log = get_logger(__name__)

EPSILON = timedelta(microseconds=1)
"""Computed items are timed this long before the decision cutoff."""

JUSTIFIER_PREFIXES = ("news:", "social:")
"""The evidence that may justify a score away from the baseline: the stock's own articles
and social posts."""


class SentimentArgs(BaseModel):
    """Arguments of the sentiment tools: one ticker (normalised; a malformed one fails
    validation, so the model gets an error text). The windows are settings, not arguments."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    symbol: Annotated[
        str,
        Field(min_length=1, max_length=20, description="Ticker symbol, for example AAPL"),
        AfterValidator(normalize_symbol),
    ]


# --- helpers ----------------------------------------------------------------------------------


def _settings(view: DataView) -> SentimentAnalystConfig:
    return view.config.agents.sentiment


def _computed(view: DataView, evidence_id: str, text: str) -> Evidence:
    return Evidence(id=evidence_id, source="atlas", as_of=view.as_of.cutoff - EPSILON, text=text)


def _require(view: DataView, symbol: str) -> None:
    if symbol in view.blocked:
        raise DataError(
            f"{symbol} is blocked on {view.day.isoformat()} by critical data-quality issues"
        )


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}" if n == 1 else f"{n} {noun}s"


def fmt_score(x: float) -> str:
    """A sentiment score with a sign and two decimals (`+0.25`); `n/a` when not finite."""
    return f"{x:+.2f}" if math.isfinite(x) else "n/a"


def percentile(value: float, history: Sequence[float]) -> float:
    """The mid-rank percentile of `value` among `history` (which holds it): (values below +
    half of the values equal) / count, in (0, 1]."""
    below = sum(1 for h in history if h < value)
    equal = sum(1 for h in history if h == value)
    return (below + 0.5 * equal) / len(history)


def _history(view: DataView, symbol: str, base: float) -> list[tuple[date, float, int]]:
    """The stock's daily sentiment of the last `series_days` sessions before the as-of day,
    then the as-of day itself with the baseline: `(day, score or NaN, articles)`, oldest
    first."""
    settings = _settings(view)
    frame = view.sentiment_daily(symbol, settings.series_days)
    rows = [
        (d, float(s), int(n))
        for d, s, n in zip(frame["date"], frame["score"], frame["articles"], strict=True)
        if d < view.day
    ]
    articles = view.sentiment(symbol).articles
    return [*rows[-(settings.series_days - 1) :], (view.day, base, articles)]


# --- get_sentiment_series ---------------------------------------------------------------------


def baseline(view: DataView, symbol: str) -> float | None:
    """The numeric baseline of `symbol` (`DataView.sentiment`'s score), `None` without an
    article in the window or when it cannot be computed (no news table, no lexicon: logged).
    A blocked symbol raises `DataError`."""
    _require(view, symbol)
    try:
        score = view.sentiment(symbol).score
    except DataError as exc:  # the `gap:` item of the prefetch says the same; logged here too
        _log.warning("sentiment.baseline_unavailable", symbol=symbol, reason=str(exc))
        return None
    return score if math.isfinite(score) else None


@dataclass(frozen=True)
class SentimentReading:
    """The numbers behind the level item: the baseline `score` (`None` without one), its
    `articles` and total `weight`; the `sessions` of the history and the `scored` ones (with
    articles); the baseline's `percentile` in (0, 1] among them, its `mean` and sample `std`
    (`None` without a baseline or below `min_history` scored sessions); `extreme` "high" or
    "low" at or beyond `extreme_percentile`, else `None`; `shown`, the percentile as the texts
    write it (`fmt_percentile`), `None` without one."""

    score: float | None
    articles: int
    weight: float
    sessions: int
    scored: int
    percentile: float | None
    mean: float | None
    std: float | None
    extreme: Literal["high", "low"] | None
    shown: str | None


def extreme_side(p: float, threshold: float) -> Literal["high", "low"] | None:
    """ "high" when the percentile `p` is at or above `threshold`, "low" when it is at or below
    one minus it (compared as `1 - p >= threshold`, so 0.1 is low for 0.9), else `None`."""
    if p >= threshold:
        return "high"
    if 1.0 - p >= threshold:
        return "low"
    return None


def percentile_bounds(threshold: float) -> tuple[str, str]:
    """The extreme bounds of `threshold` (`extreme_percentile`) as the texts write them, in
    percent: a percentile at or above the first is an extreme high, at or below the second an
    extreme low (0.9 gives "90" and "10", 0.925 gives "92.5" and "7.5")."""
    return f"{round(threshold * 100, 6):g}", f"{round((1 - threshold) * 100, 6):g}"


def fmt_percentile(p: float, threshold: float) -> str:
    """The percentile `p` (a fraction) in percent as the texts write it: a whole number, unless
    that number would sit on the other side of `percentile_bounds(threshold)` than `p` itself
    (`extreme_side`); then with as many decimals as it takes (0.8951 is "89.5", never "90",
    when 90 is the bound). So a reader comparing the written numbers gets the tool's own
    classification."""
    side = extreme_side(p, threshold)
    high, low = (float(b) for b in percentile_bounds(threshold))
    for places in range(7):
        shown = round(p * 100, places)
        read = "high" if shown >= high else "low" if shown <= low else None
        if read == side:
            return f"{shown:.{places}f}"
    return f"{p * 100:.12g}"  # within a millionth of a point of the bound


def _reading(
    view: DataView, symbol: str, history: list[tuple[date, float, int]]
) -> SentimentReading:
    settings = _settings(view)
    agg = view.sentiment(symbol)
    scored = [s for _, s, _ in history if math.isfinite(s)]
    finite = math.isfinite(agg.score)
    p = mean = std = None
    side: Literal["high", "low"] | None = None
    shown = None
    if finite and len(scored) >= settings.min_history:
        p = percentile(agg.score, scored)
        mean = math.fsum(scored) / len(scored)
        std = math.sqrt(math.fsum((s - mean) ** 2 for s in scored) / (len(scored) - 1))
        side = extreme_side(p, settings.extreme_percentile)
        shown = fmt_percentile(p, settings.extreme_percentile)
    return SentimentReading(
        score=agg.score if finite else None,
        articles=agg.articles,
        weight=agg.weight,
        sessions=len(history),
        scored=len(scored),
        percentile=p,
        mean=mean,
        std=std,
        extreme=side,
        shown=shown,
    )


def reading(view: DataView, symbol: str) -> SentimentReading:
    """The numbers behind `symbol`'s level item (see `SentimentReading`). `DataError` for a
    blocked symbol, a lake without news or a missing lexicon."""
    _require(view, symbol)
    return _reading(view, symbol, _history(view, symbol, view.sentiment(symbol).score))


def _level(view: DataView, symbol: str, history: list[tuple[date, float, int]]) -> Evidence:
    settings, data = _settings(view), view.config.data.sentiment
    day = view.day.isoformat()
    r = _reading(view, symbol, history)
    window = (
        f"the last {data.lookback_days} calendar days (decay half-life "
        f"{data.half_life_days:g} days)"
    )
    head = f"{symbol} news sentiment on {day} (the numeric lexicon baseline): "
    if r.score is None:
        text = head + f"none: no article in {window}, so there is no baseline today"
        return _computed(view, f"sent:{symbol}:{day}:level", text)
    text = head + (
        f"{fmt_score(r.score)} from {_count(r.articles, 'article')} of {window}, total weight "
        f"{r.weight:.2f}"
    )
    if r.shown is None or r.mean is None or r.std is None:
        text += (
            f"; percentile n/a: only {r.scored} of its last {r.sessions} sessions had articles "
            f"(at least {settings.min_history} needed)"
        )
        return _computed(view, f"sent:{symbol}:{day}:level", text)
    text += (
        f"; percentile {r.shown} of its last {r.sessions} sessions "
        f"({r.scored} with articles; mean {fmt_score(r.mean)}, standard deviation {r.std:.2f})"
    )
    high, low = percentile_bounds(settings.extreme_percentile)
    if r.extreme == "high":
        text += f": an extreme high (at or above percentile {high})"
    elif r.extreme == "low":
        text += f": an extreme low (at or below percentile {low})"
    else:
        text += ": not extreme"
    return _computed(view, f"sent:{symbol}:{day}:level", text)


def _ago(history: list[tuple[date, float, int]], k: int) -> tuple[date, float]:
    """The `(day, score)` `k` sessions before the last row of `history`. The history holds
    `series_days` rows (`_history`) and every window is shorter (`trend_short < trend_long <
    series_days`, `SentimentAnalystConfig`), so the row exists."""
    when, score, _ = history[-1 - k]
    return when, score


def _trend(view: DataView, symbol: str, history: list[tuple[date, float, int]]) -> Evidence:
    settings = _settings(view)
    day = view.day.isoformat()
    now = history[-1][1]
    parts = []
    for k in (settings.trend_short, settings.trend_long):
        when, then = _ago(history, k)
        change = now - then if math.isfinite(now) and math.isfinite(then) else math.nan
        parts.append(
            f"{k} sessions ago ({when.isoformat()}) {fmt_score(then)}, change since "
            f"{fmt_score(change)}"
        )
    scored = [(d, s) for d, s, _ in history if math.isfinite(s)]
    text = f"{symbol} news sentiment trend on {day}: now {fmt_score(now)}; " + "; ".join(parts)
    if scored:
        high = max(scored, key=lambda r: (r[1], r[0]))
        low = min(scored, key=lambda r: (r[1], -r[0].toordinal()))
        text += (
            f"; over the last {len(history)} sessions the high was {fmt_score(high[1])} "
            f"({high[0].isoformat()}) and the low {fmt_score(low[1])} ({low[0].isoformat()}); "
            f"{len(scored)} of {len(history)} sessions had articles"
        )
    else:
        text += f"; no article in any of the last {len(history)} sessions"
    return _computed(view, f"sent:{symbol}:{day}:trend", text)


def _series(view: DataView, symbol: str, history: list[tuple[date, float, int]]) -> Evidence:
    step = _settings(view).series_step
    day = view.day.isoformat()
    picked = history[::-1][::step][::-1]
    readings = "; ".join(
        f"{d.isoformat()} {fmt_score(s)} ({_count(n, 'article')})" for d, s, n in picked
    )
    text = (
        f"{symbol} daily news sentiment, one session in every {step} of the last "
        f"{len(history)}, oldest first: {readings}"
    )
    return _computed(view, f"sent:{symbol}:{day}:series", text)


def _compound(returns: pd.DataFrame, symbol: str, k: int) -> float:
    """The simple return of `symbol` over the last `k` daily `returns`; NaN when one is
    missing, there are fewer, or the symbol has no column (a blocked benchmark)."""
    if symbol not in returns.columns:
        return math.nan
    tail = returns[symbol].iloc[-k:]
    if len(tail) < k or tail.isna().any():
        return math.nan
    return math.prod(1.0 + float(r) for r in tail) - 1.0


def _last_return(returns: pd.DataFrame, symbol: str) -> date | None:
    """The session of `symbol`'s last known (finite) daily return in `returns`, if any."""
    if symbol not in returns.columns:
        return None
    known = returns[symbol].dropna()
    return known.index[-1].date() if len(known.index) else None


def _price_span(returns: pd.DataFrame, symbol: str, bench: str) -> str:
    """What the returns run to: "the last bar" when the stock's (and the benchmark's) last
    known return is the window's last session, each one's own last bar otherwise, and a plain
    statement when the stock has none (a day before its first bar, say)."""
    mine = _last_return(returns, symbol)
    if mine is None:
        return f"no daily return of {symbol} is known in the window"
    session = returns.index[-1].date()
    theirs = None if symbol == bench else _last_return(returns, bench)
    if mine == session and (symbol == bench or theirs == session):
        return f"returns to the last bar, {session.isoformat()}"
    span = f"returns to its last bar, {mine.isoformat()}"
    if symbol == bench:
        return span
    if theirs is None:
        return span + f"; no {bench} return is known"
    return span + f"; {bench} to {theirs.isoformat()}"


def _price(view: DataView, symbol: str, history: list[tuple[date, float, int]]) -> Evidence:
    settings = _settings(view)
    day = view.day.isoformat()
    bench = view.config.fund.benchmark
    wanted = [symbol] if symbol == bench else [symbol, bench]
    windows = (settings.trend_short, settings.trend_long, settings.series_days - 1)
    returns = view.returns(wanted, settings.series_days)
    now = history[-1][1]
    parts = []
    for k in windows:
        stock = _compound(returns, symbol, k)
        then = _ago(history, k)[1]
        change = now - then if math.isfinite(now) and math.isfinite(then) else math.nan
        part = f"over {k} sessions the stock returned {fmt_pct(stock, signed=True)}"
        if symbol != bench:
            part += f" ({bench} {fmt_pct(_compound(returns, bench, k), signed=True)})"
        parts.append(part + f" while its news sentiment changed {fmt_score(change)}")
    text = (
        f"{symbol} price against news sentiment on {day} ({_price_span(returns, symbol, bench)}): "
        + "; ".join(parts)
    )
    return _computed(view, f"sent:{symbol}:{day}:price", text)


def _articles(view: DataView, symbol: str) -> list[Evidence]:
    settings, data = _settings(view), view.config.data.sentiment
    day = view.day.isoformat()
    rows = view.sentiment_detail(symbol)
    total = math.fsum(float(w) for w in rows["weight"])
    shown = rows.head(settings.articles_shown)
    head = (
        f"{symbol} articles behind the news sentiment baseline on {day}: "
        f"{_count(len(rows), 'article')} in the last {data.lookback_days} calendar days"
    )
    if shown.empty:
        return [_computed(view, f"lexs:{symbol}:{day}", head + ": nothing to score")]
    listed = "; ".join(
        f"news:{a} lexicon {fmt_score(float(s))} (weight share {float(w) / total:.0%})"
        for a, s, w in zip(shown["article_id"], shown["score"], shown["weight"], strict=True)
    )
    text = f"{head}; the {_count(len(shown), 'article')} with the most weight: {listed}"
    items = [to_evidence(row) for row in shown.to_dict("records")]
    return [_computed(view, f"lexs:{symbol}:{day}", text), *items]


def sentiment_series(view: DataView, symbol: str) -> list[Evidence]:
    """The level, trend, series and price items, the `lexs` item and the articles behind the
    baseline (see the module docstring). `DataError` for a blocked symbol, a lake without news
    or a missing lexicon."""
    _require(view, symbol)
    agg = view.sentiment(symbol)
    history = _history(view, symbol, agg.score)
    items = [
        _level(view, symbol, history),
        _trend(view, symbol, history),
        _series(view, symbol, history),
        _price(view, symbol, history),
    ]
    return items + _articles(view, symbol)


# --- get_social_posts -------------------------------------------------------------------------


def social_posts(view: DataView, symbol: str) -> list[Evidence]:
    """The coverage item and the stock's stored posts of the last `social_lookback_days`
    (newest first, at most `social_limit`) when social posts are on; only the coverage item
    saying they are off otherwise. `DataError` for a blocked symbol."""
    _require(view, symbol)
    settings = _settings(view)
    day = view.day.isoformat()
    cover = f"soc:{symbol}:{day}:coverage"
    if not view.config.data.sentiment.social.enabled:
        return [
            _computed(
                view,
                cover,
                f"Social posts are turned off in the fund's settings (data.sentiment.social "
                f"is not enabled): no StockTwits or Reddit post about {symbol} was read, so the "
                "crowd's mood is known only through the news",
            )
        ]
    found = view.social(symbol, settings.social_lookback_days, settings.social_limit + 1)
    shown = found[: settings.social_limit]
    text = (
        f"{symbol} social posts on {day}: {_count(len(shown), 'post')} in the "
        f"{settings.social_lookback_days} calendar days to {day}"
    )
    if shown:
        sources: dict[str, int] = {}
        for item in shown:
            sources[item.source] = sources.get(item.source, 0) + 1
        by_source = ", ".join(f"{s} {n}" for s, n in sorted(sources.items()))
        newest = market_date(max(e.as_of for e in shown)).isoformat()
        text += f" ({by_source}), newest {newest}; posts are unverified crowd opinion"
    if len(found) > settings.social_limit:
        text += f"; more posts exist than the {settings.social_limit} shown (the oldest left out)"
    return [_computed(view, cover, text), *shown]


# --- get_short_interest_proxy -----------------------------------------------------------------


def short_interest(view: DataView, symbol: str) -> list[Evidence]:
    """The short-interest stub: one item saying it is unavailable (no source is connected).
    `DataError` for a blocked symbol."""
    _require(view, symbol)
    day = view.day.isoformat()
    return [
        _computed(
            view,
            f"si:{symbol}:{day}:unavailable",
            f"Short interest of {symbol} is unavailable: no short-interest source is connected "
            "(a paid data adapter is in the backlog), so crowding on the short side cannot be "
            "measured here",
        )
    ]


# --- prefetch and the tools -------------------------------------------------------------------


def prefetch(view: DataView, symbol: str) -> list[Evidence]:
    """All three tools' evidence for `symbol`: the sentiment series, the social posts and the
    short-interest stub. A blocked symbol raises `DataError` (no report, no new risk); another
    tool's `DataError` becomes a `gap:` item."""
    symbol = normalize_symbol(symbol)
    _require(view, symbol)
    items: list[Evidence] = []
    for tool, build in (
        ("get_sentiment_series", sentiment_series),
        ("get_social_posts", social_posts),
        ("get_short_interest_proxy", short_interest),
    ):
        try:
            items += build(view, symbol)
        except DataError as exc:
            items.append(gap_item(view, symbol, tool, exc))
    return items


def justifiers(items: Sequence[Evidence]) -> frozenset[str]:
    """The ids among `items` (a symbol's prefetch) that may justify a score away from the
    baseline: its articles and social posts (`JUSTIFIER_PREFIXES`)."""
    return frozenset(e.id for e in items if e.id.startswith(JUSTIFIER_PREFIXES))


GET_SENTIMENT_SERIES = Tool(
    name="get_sentiment_series",
    description=(
        "One stock's numeric news sentiment known today: the lexicon baseline, its percentile "
        "and trend over its recent daily history, the price move over the same windows and "
        "the articles behind the baseline with their scores."
    ),
    args=SentimentArgs,
    fn=lambda ctx, args: sentiment_series(ctx.view, args.symbol),
)
GET_SOCIAL_POSTS = Tool(
    name="get_social_posts",
    description=(
        "One stock's recent social-media posts (StockTwits, Reddit) known today, newest first, "
        "when social posts are enabled; otherwise a note that they are off."
    ),
    args=SentimentArgs,
    fn=lambda ctx, args: social_posts(ctx.view, args.symbol),
)
GET_SHORT_INTEREST_PROXY = Tool(
    name="get_short_interest_proxy",
    description="One stock's short interest (not available yet: says so).",
    args=SentimentArgs,
    fn=lambda ctx, args: short_interest(ctx.view, args.symbol),
)

SENTIMENT_TOOLS = (GET_SENTIMENT_SERIES, GET_SOCIAL_POSTS, GET_SHORT_INTEREST_PROXY)
"""The sentiment analyst's tools, in brief order."""


__all__ = [
    "EPSILON",
    "GET_SENTIMENT_SERIES",
    "GET_SHORT_INTEREST_PROXY",
    "GET_SOCIAL_POSTS",
    "JUSTIFIER_PREFIXES",
    "SENTIMENT_TOOLS",
    "SentimentArgs",
    "SentimentReading",
    "baseline",
    "extreme_side",
    "fmt_percentile",
    "fmt_score",
    "justifiers",
    "percentile",
    "percentile_bounds",
    "prefetch",
    "reading",
    "sentiment_series",
    "short_interest",
    "social_posts",
]
