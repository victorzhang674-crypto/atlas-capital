"""Stage 32 Tasks 5-6: the sentiment analyst's tools on the sentiment world (`sentiment_world`).

Expected values are computed here from their definitions (plan D4/D8), from the world's own
closes and from Stage 12's daily series (`DataView.sentiment_daily`, tested in Stage 12): at
2024-06-03 AAA's baseline is the decayed mean of 9 articles after the turn, at percentile 8 of
its last 90 sessions (an extreme low); BBB has older news but none in the last 14 days; CCC has
none at all."""

import math
from datetime import date
from pathlib import Path

import pandas as pd
import pytest
from sentiment_world import (
    AS_OF,
    BENCHMARK,
    CAL,
    CONFIG,
    QUIET,
    SILENT,
    SOCIAL_CONFIG,
    STOCK,
    SentimentWorld,
    bar_days,
    closes,
    news_days,
    write_world,
)

from atlas.agents.context import AgentContext
from atlas.agents.tools import sentiment_tools as st
from atlas.core.config import AtlasConfig
from atlas.core.errors import DataError
from atlas.core.storage import DEFAULT_REGISTRY, Lake
from atlas.core.types.research import Evidence
from atlas.data.view import DataView

DAY = AS_OF.isoformat()
TABLES = ("prices_daily", "instruments", "index_membership", "news", "social_posts")


def ids(items: list[Evidence]) -> list[str]:
    return [e.id for e in items]


def by_id(items: list[Evidence]) -> dict[str, Evidence]:
    return {e.id: e for e in items}


def configured(social: bool = False, **sentiment: object) -> AtlasConfig:
    data = {"sentiment": {"social": {"enabled": True}}} if social else {}
    return AtlasConfig.model_validate({"agents": {"sentiment": sentiment}, "data": data})


def lake_without(root: Path, *skip: str) -> Lake:
    """The clean world with the tables `skip` never written."""
    full = Lake(root / "full", registry=DEFAULT_REGISTRY.copy())
    write_world(full, future=False)
    lake = Lake(root / "part", registry=DEFAULT_REGISTRY.copy())
    for name in TABLES:
        if name not in skip:
            lake.write_table(name, full.read_table(name), mode="upsert")
    return lake


def blocked_lake(root: Path) -> Lake:
    """The world with AAA's price frozen: a stale-price issue blocks it."""
    lake = Lake(root, registry=DEFAULT_REGISTRY.copy())
    write_world(lake, future=False)
    bars = lake.read_table("prices_daily")
    mine = bars["symbol"] == STOCK
    for col in ("open", "high", "low", "close", "adj_close"):
        bars.loc[mine, col] = 100.0
    lake.write_table("prices_daily", bars, mode="upsert")
    return lake


def history(view: DataView, symbol: str) -> list[tuple[date, float, int]]:
    """The 90 sessions of Stage 12's daily series to the as-of (a session: its last row is the
    baseline)."""
    frame = view.sentiment_daily(symbol, 90)
    rows = list(zip(frame["date"], frame["score"], frame["articles"], strict=True))
    assert rows[-1][0] == view.day
    return [(d, float(s), int(n)) for d, s, n in rows]


def ref_percentile(value: float, scores: list[float]) -> float:
    scored = [s for s in scores if math.isfinite(s)]
    below = sum(1 for s in scored if s < value)
    equal = sum(1 for s in scored if s == value)
    return (below + 0.5 * equal) / len(scored)


def sign2(x: float) -> str:
    return f"{x:+.2f}"


def next_after(k: int) -> date:
    """The session after the `k`-th news session."""
    return CAL.next_session(news_days()[k])


# --- helpers ----------------------------------------------------------------------------------


def test_fmt_score_and_percentile_follow_their_definitions() -> None:
    assert st.fmt_score(0.254) == "+0.25" and st.fmt_score(-1.0) == "-1.00"
    assert st.fmt_score(0.0) == "+0.00" and st.fmt_score(math.nan) == "n/a"
    assert st.percentile(0.5, [0.1, 0.5, 0.9, 0.5]) == 0.5  # (1 below + 2 equal / 2) / 4
    assert st.percentile(0.9, [0.1, 0.5, 0.9]) == pytest.approx(2.5 / 3)
    assert st.percentile(0.1, [0.1]) == 0.5


# --- get_sentiment_series: level --------------------------------------------------------------


def test_the_level_item_states_the_baseline_and_its_percentile(sworld: SentimentWorld) -> None:
    view = sworld.view()
    item = by_id(st.sentiment_series(view, STOCK))[f"sent:{STOCK}:{DAY}:level"]
    agg = view.sentiment(STOCK)
    scores = [s for _, s, _ in history(view, STOCK)]
    p = ref_percentile(agg.score, scores)
    mean = sum(scores) / 90
    std = math.sqrt(sum((s - mean) ** 2 for s in scores) / 89)
    assert round(p * 100) == 8
    assert item.text == (
        f"{STOCK} news sentiment on {DAY} (the numeric lexicon baseline): {sign2(agg.score)} "
        f"from 9 articles of the last 14 calendar days (decay half-life 3 days), total weight "
        f"{agg.weight:.2f}; percentile 8 of its last 90 sessions (90 with articles; mean "
        f"{sign2(mean)}, standard deviation {std:.2f}): an extreme low (at or below percentile 10)"
    )
    assert item.source == "atlas" and item.as_of == view.as_of.cutoff - st.EPSILON


def test_an_extreme_high_and_a_reading_that_is_not_extreme(sworld: SentimentWorld) -> None:
    high_day = next_after(70)  # 2024-04-22: percentile 81
    view = sworld.view(day=high_day, config=configured(extreme_percentile=0.8))
    level = st.sentiment_series(view, STOCK)[0].text
    assert "percentile 81 of its last 90 sessions (71 with articles" in level
    assert level.endswith(": an extreme high (at or above percentile 80)")
    plain = st.sentiment_series(sworld.view(day=next_after(60)), STOCK)[0].text
    assert "percentile 39 of its last 90 sessions" in plain and plain.endswith(": not extreme")


def test_no_percentile_below_the_minimum_history(sworld: SentimentWorld) -> None:
    view = sworld.view(day=next_after(15))  # 16 sessions with a score
    level = st.sentiment_series(view, STOCK)[0].text
    assert level.endswith(
        "; percentile n/a: only 16 of its last 90 sessions had articles (at least 20 needed)"
    )
    assert "standard deviation" not in level


def test_no_article_in_the_window_means_no_baseline(sworld: SentimentWorld) -> None:
    view = sworld.view()
    items = by_id(st.sentiment_series(view, QUIET))
    assert items[f"sent:{QUIET}:{DAY}:level"].text == (
        f"{QUIET} news sentiment on {DAY} (the numeric lexicon baseline): none: no article in "
        "the last 14 calendar days (decay half-life 3 days), so there is no baseline today"
    )
    assert items[f"lexs:{QUIET}:{DAY}"].text == (
        f"{QUIET} articles behind the news sentiment baseline on {DAY}: 0 articles in the last "
        "14 calendar days: nothing to score"
    )
    assert not any(i.startswith("news:") for i in items)
    assert st.baseline(view, QUIET) is None
    assert st.baseline(view, STOCK) == view.sentiment(STOCK).score


# --- trend and series -------------------------------------------------------------------------


def test_the_trend_item_compares_with_five_and_twenty_sessions_ago(sworld: SentimentWorld) -> None:
    view = sworld.view()
    rows = history(view, STOCK)
    now = rows[-1][1]
    d5, s5, _ = rows[-6]
    d20, s20, _ = rows[-21]
    assert (d5, d20) == (date(2024, 5, 24), date(2024, 5, 3))
    scored = [(d, s) for d, s, _ in rows]
    high = max(scored, key=lambda r: r[1])
    low = min(scored, key=lambda r: r[1])
    text = by_id(st.sentiment_series(view, STOCK))[f"sent:{STOCK}:{DAY}:trend"].text
    assert text == (
        f"{STOCK} news sentiment trend on {DAY}: now {sign2(now)}; 5 sessions ago (2024-05-24) "
        f"{sign2(s5)}, change since {sign2(now - s5)}; 20 sessions ago (2024-05-03) "
        f"{sign2(s20)}, change since {sign2(now - s20)}; over the last 90 sessions the high was "
        f"{sign2(high[1])} ({high[0].isoformat()}) and the low {sign2(low[1])} "
        f"({low[0].isoformat()}); 90 of 90 sessions had articles"
    )
    assert low[0] == date(2024, 5, 30)


def test_a_trend_without_an_earlier_score_says_n_a(sworld: SentimentWorld) -> None:
    view = sworld.view(day=next_after(15))
    rows = history(view, STOCK)
    assert math.isnan(rows[-21][1]) and math.isfinite(rows[-6][1])
    text = st.sentiment_series(view, STOCK)[1].text
    assert f"20 sessions ago ({rows[-21][0].isoformat()}) n/a, change since n/a" in text
    assert text.endswith("; 16 of 90 sessions had articles")


def test_trend_and_series_of_a_stock_without_any_news(sworld: SentimentWorld) -> None:
    items = by_id(st.sentiment_series(sworld.view(), SILENT))
    trend = items[f"sent:{SILENT}:{DAY}:trend"].text
    assert trend.startswith(f"{SILENT} news sentiment trend on {DAY}: now n/a; 5 sessions ago")
    assert trend.endswith("; no article in any of the last 90 sessions")
    series = items[f"sent:{SILENT}:{DAY}:series"].text
    assert series.count("n/a (0 articles)") == 18


def test_the_series_item_shows_every_fifth_session_oldest_first(sworld: SentimentWorld) -> None:
    view = sworld.view()
    rows = history(view, STOCK)
    picked = rows[4::5]  # ends with the as-of day
    assert picked[-1][0] == AS_OF and len(picked) == 18
    readings = "; ".join(f"{d.isoformat()} {sign2(s)} ({n} articles)" for d, s, n in picked)
    text = by_id(st.sentiment_series(view, STOCK))[f"sent:{STOCK}:{DAY}:series"].text
    assert text == (
        f"{STOCK} daily news sentiment, one session in every 5 of the last 90, oldest first: "
        f"{readings}"
    )
    step1 = st.sentiment_series(sworld.view(config=configured(series_step=30)), STOCK)[2].text
    assert step1.count("articles)") == 3


# --- price ------------------------------------------------------------------------------------


def _ret(symbol: str, k: int) -> float:
    c = closes(symbol)
    return float(c[-1] / c[-1 - k] - 1.0)


def test_the_price_item_sets_returns_beside_the_sentiment_change(sworld: SentimentWorld) -> None:
    view = sworld.view()
    rows = history(view, STOCK)
    now = rows[-1][1]
    parts = [
        f"over {k} sessions the stock returned {_ret(STOCK, k) * 100:+.1f}% ({BENCHMARK} "
        f"{_ret(BENCHMARK, k) * 100:+.1f}%) while its news sentiment changed "
        f"{sign2(now - rows[-1 - k][1])}"
        for k in (5, 20, 89)
    ]
    text = by_id(st.sentiment_series(view, STOCK))[f"sent:{STOCK}:{DAY}:price"].text
    assert text == (
        f"{STOCK} price against news sentiment on {DAY} (returns to the last bar, 2024-05-31): "
        + "; ".join(parts)
    )


def test_the_price_item_names_the_stocks_own_last_bar(sworld: SentimentWorld, tmp_path: Path):
    """Audit A1: "the last bar" is the stock's last known return, not the last session."""
    lake = Lake(tmp_path, registry=DEFAULT_REGISTRY.copy())
    write_world(lake, future=False)
    bars = lake.read_table("prices_daily")
    gone = (bars["symbol"] == STOCK) & (bars["date"] > date(2024, 5, 28))
    lake.write_table("prices_daily", bars[~gone], mode="overwrite")
    view = DataView(lake, AS_OF, CONFIG, lexicon=sworld.lexicon)
    text = by_id(st.sentiment_series(view, STOCK))[f"sent:{STOCK}:{DAY}:price"].text
    assert f"(returns to its last bar, 2024-05-28; {BENCHMARK} to 2024-05-31)" in text
    assert "over 5 sessions the stock returned n/m" in text


def test_the_price_item_says_when_no_return_is_known(sworld: SentimentWorld) -> None:
    """Audit A1: before the first bar is known (the main lake's prices start 2015-01-02) the
    item says no return is known instead of naming a bar that does not exist."""
    first = bar_days()[0]
    text = by_id(st.sentiment_series(sworld.view(day=first), STOCK))[
        f"sent:{STOCK}:{first.isoformat()}:price"
    ].text
    assert f"(no daily return of {STOCK} is known in the window)" in text
    assert "last bar" not in text
    assert "over 5 sessions the stock returned n/m" in text


def test_a_benchmark_without_prices_says_so(sworld: SentimentWorld) -> None:
    config = AtlasConfig.model_validate({"fund": {"benchmark": "QQQ"}})
    text = st.sentiment_series(sworld.view(config=config), STOCK)[3].text
    assert "(QQQ n/m)" in text and f"{_ret(STOCK, 5) * 100:+.1f}%" in text


def test_a_blocked_benchmark_says_so(
    sworld: SentimentWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Re-audit (coverage): a benchmark blocked by data quality has no column in
    `DataView.returns`; the item says its returns are unknown and keeps the stock's own."""
    monkeypatch.setattr(DataView, "blocked", property(lambda self: frozenset({BENCHMARK})))
    text = st.sentiment_series(sworld.view(), STOCK)[3].text
    assert f"(returns to its last bar, 2024-05-31; no {BENCHMARK} return is known)" in text
    assert f"({BENCHMARK} n/m)" in text and f"{_ret(STOCK, 5) * 100:+.1f}%" in text


def test_the_benchmarks_own_item_names_its_last_bar(sworld: SentimentWorld, tmp_path: Path) -> None:
    """Re-audit (coverage): the benchmark's own price item, its last bars missing."""
    lake = Lake(tmp_path, registry=DEFAULT_REGISTRY.copy())
    write_world(lake, future=False)
    bars = lake.read_table("prices_daily")
    gone = (bars["symbol"] == BENCHMARK) & (bars["date"] > date(2024, 5, 28))
    lake.write_table("prices_daily", bars[~gone], mode="overwrite")
    view = DataView(lake, AS_OF, CONFIG, lexicon=sworld.lexicon)
    text = st.sentiment_series(view, BENCHMARK)[3].text
    assert "(returns to its last bar, 2024-05-28):" in text
    assert f"; {BENCHMARK} to" not in text


def test_the_benchmark_itself_has_no_comparison(sworld: SentimentWorld) -> None:
    text = st.sentiment_series(sworld.view(), BENCHMARK)[3].text
    assert f"over 5 sessions the stock returned {_ret(BENCHMARK, 5) * 100:+.1f}% while" in text
    assert f"({BENCHMARK}" not in text


# --- the articles behind the baseline ---------------------------------------------------------


def test_the_articles_behind_the_baseline_most_weight_first(sworld: SentimentWorld) -> None:
    view = sworld.view()
    detail = view.sentiment_detail(STOCK)
    total = float(detail["weight"].sum())
    items = st.sentiment_series(view, STOCK)
    assert ids(items)[:5] == [
        f"sent:{STOCK}:{DAY}:level",
        f"sent:{STOCK}:{DAY}:trend",
        f"sent:{STOCK}:{DAY}:series",
        f"sent:{STOCK}:{DAY}:price",
        f"lexs:{STOCK}:{DAY}",
    ]
    listed = "; ".join(
        f"news:{a} lexicon {sign2(s)} (weight share {w / total:.0%})"
        for a, s, w in zip(detail["article_id"], detail["score"], detail["weight"], strict=True)
    )
    assert items[4].text == (
        f"{STOCK} articles behind the news sentiment baseline on {DAY}: 9 articles in the last "
        f"14 calendar days; the 9 articles with the most weight: {listed}"
    )
    assert ids(items)[5:] == [f"news:{a}" for a in detail["article_id"]]
    assert ids(items)[5] == "news:alpaca-a099"  # the newest has the most weight
    # the same id, source, time and text as everywhere else (DataView.news)
    news = by_id(view.news(STOCK, 14, 50))
    for item in items[5:]:
        assert item == news[item.id]


def test_only_the_configured_number_of_articles_is_shown(sworld: SentimentWorld) -> None:
    items = st.sentiment_series(sworld.view(config=configured(articles_shown=3)), STOCK)
    assert len(items) == 5 + 3
    assert "9 articles in the last 14 calendar days; the 3 articles with the most weight:" in (
        items[4].text
    )


# --- failures ---------------------------------------------------------------------------------


def test_a_lake_without_news_raises_data_error(tmp_path: Path) -> None:
    view = DataView(lake_without(tmp_path, "news"), AS_OF, CONFIG, lexicon=None)
    with pytest.raises(DataError):
        st.sentiment_series(view, STOCK)


def test_a_missing_lexicon_raises_data_error(sworld: SentimentWorld, tmp_path: Path) -> None:
    config = AtlasConfig.model_validate(
        {"data": {"sentiment": {"lexicon_file": str(tmp_path / "missing.csv")}}}
    )
    view = DataView(sworld.clean, AS_OF, config)
    with pytest.raises(DataError, match="lexicon not found"):
        st.sentiment_series(view, STOCK)
    assert st.baseline(view, STOCK) is None  # logged, no baseline


@pytest.mark.parametrize("build", ["sentiment_series", "social_posts", "short_interest"])
def test_every_tool_refuses_a_blocked_symbol(sworld: SentimentWorld, tmp_path: Path, build: str):
    view = DataView(blocked_lake(tmp_path / "blk"), AS_OF, SOCIAL_CONFIG, lexicon=sworld.lexicon)
    assert STOCK in view.blocked
    with pytest.raises(DataError, match="blocked"):
        getattr(st, build)(view, STOCK)
    with pytest.raises(DataError, match="blocked"):
        st.baseline(view, STOCK)
    with pytest.raises(DataError, match="blocked"):
        st.prefetch(view, STOCK)


# --- get_social_posts -------------------------------------------------------------------------


def test_social_posts_off_give_one_item_saying_so(sworld: SentimentWorld) -> None:
    items = st.social_posts(sworld.view(), STOCK)
    assert ids(items) == [f"soc:{STOCK}:{DAY}:coverage"]
    assert items[0].text == (
        "Social posts are turned off in the fund's settings (data.sentiment.social is not "
        f"enabled): no StockTwits or Reddit post about {STOCK} was read, so the crowd's mood is "
        "known only through the news"
    )


def test_social_posts_on_newest_first_with_their_sources(sworld: SentimentWorld) -> None:
    view = sworld.view(config=SOCIAL_CONFIG)
    items = st.social_posts(view, STOCK)
    assert ids(items) == [
        f"soc:{STOCK}:{DAY}:coverage",
        "social:st-1",
        "social:st-2",
        "social:rd-1",
    ]
    assert items[0].text == (
        f"{STOCK} social posts on {DAY}: 3 posts in the 7 calendar days to {DAY} (reddit 1, "
        "stocktwits 2), newest 2024-06-02; posts are unverified crowd opinion"
    )
    assert items[1:] == view.social(STOCK, 7, 20)


def test_social_posts_are_capped_and_say_so(sworld: SentimentWorld) -> None:
    items = st.social_posts(sworld.view(config=configured(social=True, social_limit=2)), STOCK)
    assert ids(items)[1:] == ["social:st-1", "social:st-2"]
    assert items[0].text.endswith(
        "(stocktwits 2), newest 2024-06-02; posts are unverified crowd opinion; more posts "
        "exist than the 2 shown (the oldest left out)"
    )


def test_social_lookback_is_a_setting(sworld: SentimentWorld) -> None:
    items = st.social_posts(
        sworld.view(config=configured(social=True, social_lookback_days=20)), STOCK
    )
    assert ids(items)[1:] == ["social:st-1", "social:st-2", "social:rd-1", "social:st-0"]


def test_no_posts_give_a_count_of_zero(sworld: SentimentWorld) -> None:
    items = st.social_posts(sworld.view(config=SOCIAL_CONFIG), QUIET)
    assert [i.text for i in items] == [
        f"{QUIET} social posts on {DAY}: 0 posts in the 7 calendar days to {DAY}"
    ]


def test_a_lake_without_posts_gives_a_count_of_zero(sworld: SentimentWorld, tmp_path: Path):
    view = DataView(lake_without(tmp_path, "social_posts"), AS_OF, SOCIAL_CONFIG)
    assert ids(st.social_posts(view, STOCK)) == [f"soc:{STOCK}:{DAY}:coverage"]
    assert "0 posts" in st.social_posts(view, STOCK)[0].text


# --- get_short_interest_proxy -----------------------------------------------------------------


def test_short_interest_is_the_unavailable_stub(sworld: SentimentWorld) -> None:
    view = sworld.view()
    items = st.short_interest(view, STOCK)
    assert ids(items) == [f"si:{STOCK}:{DAY}:unavailable"]
    assert items[0].text.startswith(f"Short interest of {STOCK} is unavailable: no ")
    assert items[0].as_of == view.as_of.cutoff - st.EPSILON


# --- prefetch, justifiers and the tools -------------------------------------------------------


def test_prefetch_is_the_three_tools_in_order(sworld: SentimentWorld) -> None:
    view = sworld.view(config=SOCIAL_CONFIG)
    items = st.prefetch(view, "aaa")  # normalised
    assert items == (
        st.sentiment_series(view, STOCK)
        + st.social_posts(view, STOCK)
        + st.short_interest(view, STOCK)
    )
    assert st.justifiers(items) == frozenset(
        [f"news:alpaca-a{i:03d}" for i in range(91, 100)]
        + ["social:st-1", "social:st-2", "social:rd-1"]
    )
    assert st.justifiers(st.prefetch(sworld.view(), QUIET)) == frozenset()


def test_a_tool_that_fails_becomes_a_gap_item(tmp_path: Path) -> None:
    view = DataView(lake_without(tmp_path, "news"), AS_OF, CONFIG)
    items = st.prefetch(view, STOCK)
    assert ids(items) == [
        f"gap:{STOCK}:{DAY}:get_sentiment_series",
        f"soc:{STOCK}:{DAY}:coverage",
        f"si:{STOCK}:{DAY}:unavailable",
    ]
    assert items[0].text.startswith(f"get_sentiment_series could not be computed for {STOCK}: ")


def test_the_tools(sworld: SentimentWorld) -> None:
    assert [t.name for t in st.SENTIMENT_TOOLS] == [
        "get_sentiment_series",
        "get_social_posts",
        "get_short_interest_proxy",
    ]
    assert all(t.version == 1 and t.args is st.SentimentArgs for t in st.SENTIMENT_TOOLS)
    assert all(t.description.strip() for t in st.SENTIMENT_TOOLS)
    view = sworld.view()
    ctx = AgentContext(view, inputs={"symbol": STOCK})
    args = st.SentimentArgs(symbol=" aaa ")
    assert args.symbol == STOCK
    series, social, short = (list(t.fn(ctx, args)) for t in st.SENTIMENT_TOOLS)
    assert series == st.sentiment_series(view, STOCK)
    assert social == st.social_posts(view, STOCK)
    assert short == st.short_interest(view, STOCK)


@pytest.mark.parametrize("bad", ["", "x" * 21])
def test_malformed_arguments_are_refused(bad: str) -> None:
    with pytest.raises(ValueError):
        st.SentimentArgs(symbol=bad)
    with pytest.raises(ValueError):
        st.SentimentArgs.model_validate({"symbol": "AAA", "days": 5})


def test_the_detail_frame_and_the_baseline_agree(sworld: SentimentWorld) -> None:
    view = sworld.view()
    detail = view.sentiment_detail(STOCK)
    weights = detail["weight"].to_numpy()
    assert float((detail["score"] * weights).sum() / weights.sum()) == pytest.approx(
        view.sentiment(STOCK).score
    )
    assert isinstance(detail, pd.DataFrame)


# --- reading: the numbers behind the level item, for the analyst's checks ----------------------


def test_reading_holds_the_level_items_numbers(sworld: SentimentWorld) -> None:
    view = sworld.view()
    r = st.reading(view, STOCK)
    scores = [s for _, s, _ in history(view, STOCK)]
    assert r.score == view.sentiment(STOCK).score and r.articles == 9
    assert r.percentile == pytest.approx(ref_percentile(r.score, scores))
    assert (r.scored, r.sessions, r.extreme) == (90, 90, "low")
    high = st.reading(
        sworld.view(day=next_after(70), config=configured(extreme_percentile=0.8)), STOCK
    )
    assert high.extreme == "high" and high.percentile == pytest.approx(0.8098591549295775)
    plain = st.reading(sworld.view(day=next_after(60)), STOCK)
    assert plain.extreme is None and plain.percentile is not None
    short = st.reading(sworld.view(day=next_after(15)), STOCK)
    assert short.percentile is None and short.extreme is None and short.scored == 16
    quiet = st.reading(view, QUIET)
    assert quiet.score is None and quiet.percentile is None and quiet.extreme is None
    assert quiet.articles == 0


@pytest.mark.parametrize(
    ("p", "expected"), [(0.9, "high"), (0.95, "high"), (0.1, "low"), (0.05, "low"), (0.5, None),
                        (0.89, None), (0.11, None)]
)  # fmt: skip
def test_extremes_are_at_or_beyond_the_threshold(p: float, expected: str | None) -> None:
    assert st.extreme_side(p, 0.9) == expected


@pytest.mark.parametrize(
    ("p", "threshold", "shown"),
    [
        (0.976, 0.9, "98"),
        (0.9, 0.9, "90"),
        (0.1, 0.9, "10"),
        (0.5, 0.9, "50"),
        (145 / 162, 0.9, "89.5"),  # 89.506: as a whole number "90", which reads as extreme
        (17 / 162, 0.9, "10.5"),  # 10.494: as a whole number "10", which reads as extreme
        (0.925, 0.925, "92.5"),  # round(92.5) is 92 (half to even), below the threshold
        (0.075, 0.925, "7.5"),  # round(7.5) is 8, above the low bound
        (0.92, 0.925, "92"),
        (57.5 / 71, 0.81, "80.99"),  # 80.986: "81" and "81.0" both read as extreme
        (0.8999999999, 0.9, "89.99999999"),  # six decimals still read 90: the full number
        (0.8999999964, 0.9, "89.99999964"),  # beyond six decimals: the full number, not 7
    ],
)
def test_a_shown_percentile_never_reads_across_the_threshold(
    p: float, threshold: float, shown: str
) -> None:
    """Re-audit R1: a percentile is written as a whole number unless that number would sit on
    the other side of the extreme threshold than the percentile itself; then with as many
    decimals as it takes. A reader comparing the written percentile with the written bounds
    gets the tool's own classification."""
    assert st.fmt_percentile(p, threshold) == shown
    high, low = (float(b) for b in st.percentile_bounds(threshold))
    read = "high" if float(shown) >= high else "low" if float(shown) <= low else None
    assert read == st.extreme_side(p, threshold)


def test_the_percentile_bounds_are_written_exactly() -> None:
    assert st.percentile_bounds(0.9) == ("90", "10")
    assert st.percentile_bounds(0.925) == ("92.5", "7.5")
    assert st.percentile_bounds(0.8) == ("80", "20")


def test_the_level_item_never_contradicts_its_extreme_label(sworld: SentimentWorld) -> None:
    """Re-audit R1 on the world: AAA's percentile 80.986 on 2024-04-22 is below a threshold of
    0.81, so it is not extreme; written as "81" it would read as one."""
    view = sworld.view(day=next_after(70), config=configured(extreme_percentile=0.81))
    r = st.reading(view, STOCK)
    assert r.extreme is None and r.shown == "80.99"
    level = st.sentiment_series(view, STOCK)[0].text
    assert "percentile 80.99 of its last 90 sessions" in level and level.endswith(": not extreme")
    extreme = sworld.view(day=next_after(70), config=configured(extreme_percentile=0.8))
    assert st.reading(extreme, STOCK).shown == "81"
    # AAA's 8.3 on the as-of day sits above a low bound of 8: as a whole number "8" it would
    # read as an extreme low
    odd = st.sentiment_series(sworld.view(config=configured(extreme_percentile=0.92)), STOCK)
    assert "percentile 8.3 of its last 90 sessions" in odd[0].text
    assert odd[0].text.endswith(": not extreme")
    low = st.sentiment_series(sworld.view(config=configured(extreme_percentile=0.9)), STOCK)
    assert low[0].text.endswith(": an extreme low (at or below percentile 10)")


# --- edges found by mutation testing (part 5) --------------------------------------------------


def test_counts_are_singular_only_for_one() -> None:
    assert [st._count(n, "article") for n in (0, 1, 2)] == ["0 articles", "1 article", "2 articles"]


def test_the_history_is_the_configured_window_whatever_the_daily_default(
    sworld: SentimentWorld,
) -> None:
    """`series_days` sets the history, not `data.sentiment.daily_days` (Stage 12's default)."""
    config = AtlasConfig.model_validate({"data": {"sentiment": {"daily_days": 30}}})
    level = st.sentiment_series(sworld.view(config=config), STOCK)[0].text
    assert "of its last 90 sessions (90 with articles;" in level


@pytest.mark.parametrize("day", [AS_OF, date(2024, 6, 4)])
def test_every_session_of_the_history_is_that_days_baseline(
    sworld: SentimentWorld, day: date
) -> None:
    """The series the percentile, trend and series items read is the baseline each session had,
    the oldest sessions included (their 14-day windows reach back before the series). Part 6
    (mutant `Sentiment.daily` 46): on 2024-06-04 the oldest session is a Friday, so its window
    starts a weekend before the next session's and holds an article (Friday 2024-01-12) that a
    news read sized for the second session would miss."""
    rows = history(sworld.view(day=day), STOCK)
    for d, score, n in (*rows[:3], rows[-1]):
        agg = sworld.view(day=d).sentiment(STOCK)
        assert (n, math.isnan(score)) == (agg.articles, math.isnan(agg.score)), d
        assert math.isnan(score) or score == agg.score, d
    assert rows[0][2] > 0  # the oldest session has articles in its window
    if day != AS_OF:
        assert (rows[0][0].isoformat(), rows[0][0].weekday(), rows[1][0].isoformat()) == (
            "2024-01-26",
            4,
            "2024-01-29",
        )


def test_the_baseline_logs_why_it_is_unavailable(sworld: SentimentWorld, tmp_path: Path) -> None:
    from structlog.testing import capture_logs

    config = AtlasConfig.model_validate(
        {"data": {"sentiment": {"lexicon_file": str(tmp_path / "missing.csv")}}}
    )
    view = DataView(sworld.clean, AS_OF, config)
    with pytest.raises(DataError) as err:
        view.sentiment(STOCK)
    with capture_logs() as logs:
        assert st.baseline(view, STOCK) is None
    assert [(e["event"], e["log_level"], e["symbol"], e["reason"]) for e in logs] == [
        ("sentiment.baseline_unavailable", "warning", STOCK, str(err.value))
    ]


def test_the_reading_below_the_minimum_history_shows_nothing(sworld: SentimentWorld) -> None:
    short = st.reading(sworld.view(day=next_after(15)), STOCK)  # 16 sessions with a score
    assert (short.percentile, short.mean, short.std, short.shown) == (None, None, None, None)
    assert st.reading(sworld.view(), QUIET).shown is None


def test_the_minimum_history_is_inclusive(sworld: SentimentWorld) -> None:
    day = next_after(15)  # 16 sessions with a score
    at = st.reading(sworld.view(day=day, config=configured(min_history=16)), STOCK)
    assert at.scored == 16 and at.percentile is not None and at.shown is not None
    above = st.reading(sworld.view(day=day, config=configured(min_history=17)), STOCK)
    assert above.percentile is None


def test_the_reading_has_the_sample_mean_and_standard_deviation(sworld: SentimentWorld) -> None:
    import statistics

    view = sworld.view()
    scores = [s for _, s, _ in history(view, STOCK)]
    r = st.reading(view, STOCK)
    assert r.mean == pytest.approx(statistics.fmean(scores), abs=1e-12)
    assert r.std == pytest.approx(statistics.stdev(scores), abs=1e-12)


def test_a_level_without_a_percentile_still_states_the_baseline(sworld: SentimentWorld) -> None:
    day = next_after(15)
    view = sworld.view(day=day)
    agg = view.sentiment(STOCK)
    level = st.sentiment_series(view, STOCK)[0].text
    assert level == (
        f"{STOCK} news sentiment on {day.isoformat()} (the numeric lexicon baseline): "
        f"{sign2(agg.score)} from {agg.articles} articles of the last 14 calendar days (decay "
        f"half-life 3 days), total weight {agg.weight:.2f}; percentile n/a: only 16 of its last "
        "90 sessions had articles (at least 20 needed)"
    )


def test_ties_for_the_high_and_the_low_name_the_latest_session(sworld: SentimentWorld) -> None:
    view = sworld.view()
    days = [d for d, _, _ in history(view, STOCK)][-25:]
    scores = [0.0] * 25
    scores[3] = scores[10] = 0.5  # two highs
    scores[5] = scores[12] = -0.5  # two lows
    rows = [(d, s, 1) for d, s in zip(days, scores, strict=True)]
    text = st._trend(view, STOCK, rows).text
    assert f"the high was +0.50 ({days[10].isoformat()})" in text
    assert f"the low -0.50 ({days[12].isoformat()})" in text


def test_a_return_over_more_sessions_than_known_is_unknown() -> None:
    returns = pd.DataFrame({"X": [0.01, 0.02]})
    assert math.isnan(st._compound(returns, "X", 5))
    assert st._compound(returns, "X", 2) == pytest.approx(1.01 * 1.02 - 1)


def test_social_posts_refuse_a_blocked_symbol_when_they_are_off(
    sworld: SentimentWorld, tmp_path: Path
) -> None:
    view = DataView(blocked_lake(tmp_path / "blk"), AS_OF, CONFIG, lexicon=sworld.lexicon)
    with pytest.raises(DataError, match=f"{STOCK} is blocked on {DAY} by critical data-quality"):
        st.social_posts(view, STOCK)


def test_exactly_the_limit_of_posts_is_not_more(sworld: SentimentWorld) -> None:
    items = st.social_posts(sworld.view(config=configured(social=True, social_limit=3)), STOCK)
    assert len(items) == 4 and not items[0].text.endswith("(the oldest left out)")


def test_the_post_limit_reaches_the_store(sworld: SentimentWorld, tmp_path: Path) -> None:
    """With more posts than the store's own default (`data.sentiment.social.limit`, 50) and a
    limit at that default, the coverage item still sees that more exist."""
    from sentiment_world import _post, utc

    lake = Lake(tmp_path / "many", registry=DEFAULT_REGISTRY.copy())
    write_world(lake, future=False)
    extra = pd.DataFrame(
        [_post(f"st-x{i:02d}", utc(2024, 6, 1, 12, i), "stocktwits", "AAA") for i in range(55)]
    )
    for col in ("created_at", "available_at"):
        extra[col] = pd.to_datetime(extra[col], utc=True)
    lake.write_table("social_posts", extra, mode="upsert")
    view = DataView(lake, AS_OF, configured(social=True, social_limit=50), lexicon=sworld.lexicon)
    items = st.social_posts(view, STOCK)
    assert len(items) == 51
    assert items[0].text.endswith("more posts exist than the 50 shown (the oldest left out)")


def test_a_gap_item_says_why(tmp_path: Path) -> None:
    view = DataView(lake_without(tmp_path, "news"), AS_OF, CONFIG)
    with pytest.raises(DataError) as err:
        st.sentiment_series(view, STOCK)
    gap = st.prefetch(view, STOCK)[0]
    assert gap.text == f"get_sentiment_series could not be computed for {STOCK}: {err.value}"
