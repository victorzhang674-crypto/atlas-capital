"""The Stage 32 test world, known at 2024-06-03 08:00 New York (12:00 UTC).

Symbols: `AAA` (the stock under study, one article per session for 100 sessions), `BBB` (the
same pattern, but its articles stop 20 sessions before the as-of: no baseline today, an older
series), `CCC` (no news at all), and SPY (the benchmark, not a member). Bars for 110 sessions
to 2024-05-31 (the last bar known at the cutoff): a steady drift per symbol with a small
repeating wiggle (so no price is stale).

News: each session at 14:00 UTC (10:00 New York) one article per news symbol. The first
`TURN` sessions read positive ("posts strong gains": lexicon +1, every third one mixed, 0),
the later ones negative ("sees weak demand": -1, every third one neutral, 0), so the decayed
score falls from +1 towards -1 over the last weeks. Scores come from the Stage 12 excerpt of
the Loughran-McDonald lists (`tests/fixtures/sentiment/`).

Social posts: two StockTwits and one Reddit post about `AAA` in the last week, one older than
the 7-day window; `BBB` and `CCC` have none.

A dirty copy adds rows known only after the as-of: a later article of `AAA` and `BBB`, a
later bar, a later post. They must never show.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from atlas.core.calendar import TradingCalendar
from atlas.core.config import AtlasConfig
from atlas.core.pit import bar_available_at
from atlas.core.storage import DEFAULT_REGISTRY, Lake
from atlas.core.types.instruments import AssetClass, Instrument
from atlas.data.news import RAW_COLUMNS, normalize_news
from atlas.data.prices import PRICES_DAILY
from atlas.data.reference import instruments_frame
from atlas.data.sentiment import Lexicon, build_lm_lexicon, load_lexicon
from atlas.data.view import DataView

CAL = TradingCalendar()
AS_OF = date(2024, 6, 3)
"""The world's as-of (08:00 New York = 12:00 UTC: the last known bar is 2024-05-31)."""
LAST = date(2024, 5, 31)
BAR_SESSIONS = 110
NEWS_SESSIONS = 100
"""Sessions with news, the last one being the as-of's previous session."""
TURN = 75
"""News sessions that read positive; the later ones read negative."""
BBB_STOP = 20
"""`BBB`'s news stops this many sessions before the as-of."""
STOCK, QUIET, SILENT, BENCHMARK = "AAA", "BBB", "CCC", "SPY"
MEMBERS = (STOCK, QUIET, SILENT)

REPO_ROOT = Path(__file__).resolve().parents[4]
SAMPLE_MASTER = REPO_ROOT / "tests" / "fixtures" / "sentiment" / "lm_master_sample.csv"

CONFIG = AtlasConfig()
SOCIAL_CONFIG = AtlasConfig.model_validate({"data": {"sentiment": {"social": {"enabled": True}}}})

_DRIFT = {STOCK: 0.002, QUIET: -0.001, SILENT: 0.0, BENCHMARK: 0.0005}
"""Daily price drift per symbol (simple, before the wiggle)."""
_START_PRICE = {STOCK: 100.0, QUIET: 40.0, SILENT: 25.0, BENCHMARK: 500.0}

POSITIVE = "posts strong gains"
MIXED = "gains despite weak demand"
NEGATIVE = "sees weak demand"
NEUTRAL = "reports results"
_SCORES = {POSITIVE: 1.0, MIXED: 0.0, NEGATIVE: -1.0, NEUTRAL: 0.0}
"""Lexicon score of each pattern with the excerpt: STRONG, GAINS positive; WEAK negative."""
TOPICS = ("cloud unit", "chip line", "retail arm", "services group", "ad business")
"""Rotated through the headlines (no lexicon word), so the article of one session is never a
copy of the one before (Stage 11's fuzzy de-duplication)."""


def utc(y: int, m: int, d: int, h: int = 0, mi: int = 0) -> datetime:
    """An aware UTC instant."""
    return datetime(y, m, d, h, mi, tzinfo=UTC)


def _stamps(values: list[Any]) -> pd.Series:
    return pd.to_datetime(pd.Series(values, dtype="object"), utc=True).astype("datetime64[us, UTC]")


def world_lexicon(folder: Path) -> Lexicon:
    """The lexicon of the Stage 12 excerpt, written under `folder`."""
    path = folder / "lm_lexicon.csv"
    build_lm_lexicon(pd.read_csv(SAMPLE_MASTER)).to_csv(path, index=False)
    return load_lexicon(path)


# --- prices and reference -----------------------------------------------------------------------


def bar_days() -> list[date]:
    """The sessions with bars, oldest first (to `LAST`)."""
    return list(CAL.sessions(CAL.offset(LAST, -(BAR_SESSIONS - 1)), LAST))


def closes(symbol: str) -> np.ndarray:
    """The closes of `symbol` over `bar_days()`."""
    n = len(bar_days())
    wiggle = 1.0 + 0.003 * np.array([i % 4 for i in range(n)])
    return _START_PRICE[symbol] * (1.0 + _DRIFT[symbol]) ** np.arange(n) * wiggle


def world_bars(*, future: bool) -> pd.DataFrame:
    """Bars of every symbol (module docstring); `future=True` adds the as-of day's bar."""
    days = bar_days()
    frames = []
    for symbol in (*MEMBERS, BENCHMARK):
        close = closes(symbol)
        sessions = list(days)
        if future:
            sessions.append(AS_OF)
            close = np.append(close, close[-1] * 0.85)  # a drop nobody may see yet
        frames.append(
            pd.DataFrame(
                {
                    "symbol": symbol,
                    "date": sessions,
                    "open": close,
                    "high": close * 1.001,
                    "low": close * 0.999,
                    "close": close,
                    "adj_close": close,
                    "volume": np.full(len(sessions), 1_000_000, dtype="int64"),
                    "vendor": "yfinance",
                    "available_at": _stamps([bar_available_at(d, CAL) for d in sessions]),
                }
            )
        )
    return pd.concat(frames, ignore_index=True)[list(PRICES_DAILY.column_names)]


def _instruments() -> pd.DataFrame:
    rows = [
        Instrument(symbol=s, asset_class=AssetClass.EQUITY, name=f"{s} Inc", sector="Industrials")
        for s in MEMBERS
    ]
    rows.append(Instrument(symbol=BENCHMARK, asset_class=AssetClass.ETF, name="SPDR S&P 500"))
    return instruments_frame(rows)


def _membership() -> pd.DataFrame:
    return pd.DataFrame(
        {"index_id": "SP500", "symbol": list(MEMBERS), "start_date": date(2010, 1, 4),
         "end_date": None}
    )  # fmt: skip


# --- news ---------------------------------------------------------------------------------------


def news_days() -> list[date]:
    """The sessions with an article, oldest first (the last is the session before `AS_OF`)."""
    last = CAL.prev_session(AS_OF)
    return list(CAL.sessions(CAL.offset(last, -(NEWS_SESSIONS - 1)), last))


def headline(i: int) -> str:
    """The pattern of the `i`-th news session (module docstring)."""
    if i < TURN:
        return MIXED if i % 3 == 2 else POSITIVE
    return NEUTRAL if i % 3 == 2 else NEGATIVE


def headline_score(i: int) -> float:
    """The lexicon score of the `i`-th news session's article."""
    return _SCORES[headline(i)]


def title(symbol: str, i: int) -> str:
    """The headline of `symbol`'s article of the `i`-th news session."""
    return f"{symbol} {TOPICS[i % len(TOPICS)]} {headline(i)}"


def _article(article_id: str, published: datetime, text: str, symbols: list[str]) -> dict[str, Any]:
    return {
        "article_id": article_id,
        "published_at": published,
        "updated_at": None,
        "provider": "alpaca",
        "source": "benzinga",
        "headline": text,
        "summary": "",
        "url": f"https://news.example/{article_id}",
        "symbols": symbols,
    }


def world_news(*, future: bool) -> pd.DataFrame:
    """The articles (module docstring); `future=True` adds those known only after the as-of."""
    days = news_days()
    rows = []
    for i, day in enumerate(days):
        at = utc(day.year, day.month, day.day, 14)
        rows.append(_article(f"alpaca-a{i:03d}", at, title(STOCK, i), [STOCK]))
        if i < len(days) - BBB_STOP:
            rows.append(_article(f"alpaca-b{i:03d}", at, title(QUIET, i), [QUIET]))
    if future:
        rows += [
            _article("alpaca-a900", utc(2024, 6, 3, 12, 30), f"{STOCK} faces bankruptcy", [STOCK]),
            _article("alpaca-b900", utc(2024, 6, 3, 15), f"{QUIET} posts strong gains", [QUIET]),
        ]
    return normalize_news(pd.DataFrame(rows, columns=list(RAW_COLUMNS)))


# --- social posts -------------------------------------------------------------------------------


def _post(post_id: str, at: datetime, source: str, text: str) -> dict[str, Any]:
    return {
        "post_id": post_id,
        "symbol": STOCK,
        "created_at": at,
        "available_at": at,
        "source": source,
        "text": text,
        "url": None,
    }


def world_posts(*, future: bool) -> pd.DataFrame:
    """`AAA`'s posts (module docstring)."""
    rows = [
        _post("st-1", utc(2024, 6, 2, 18), "stocktwits", "AAA to the moon, loading calls"),
        _post("st-2", utc(2024, 5, 31, 15), "stocktwits", "AAA demand looks weak, trimming"),
        _post("rd-1", utc(2024, 5, 30, 20), "reddit", "Is anyone still holding AAA?"),
        _post("st-0", utc(2024, 5, 20, 15), "stocktwits", "AAA breakout coming"),  # too old
    ]
    if future:
        rows.append(_post("st-9", utc(2024, 6, 3, 13), "stocktwits", "AAA is going bankrupt"))
    out = pd.DataFrame(rows)
    for col in ("created_at", "available_at"):
        out[col] = _stamps(list(out[col]))
    return out


# --- the world ----------------------------------------------------------------------------------


def write_world(lake: Lake, *, future: bool) -> None:
    """Write the world's tables; `future=True` adds the rows known only after the as-of."""
    tables = {
        "prices_daily": world_bars(future=future),
        "instruments": _instruments(),
        "index_membership": _membership(),
        "news": world_news(future=future),
        "social_posts": world_posts(future=future),
    }
    for name, frame in tables.items():
        lake.write_table(name, frame, mode="upsert")


@dataclass(frozen=True)
class SentimentWorld:
    clean: Lake
    dirty: Lake
    lexicon: Lexicon

    def view(
        self, which: str = "clean", day: date = AS_OF, config: AtlasConfig = CONFIG
    ) -> DataView:
        lake = self.clean if which == "clean" else self.dirty
        return DataView(lake, day, config, lexicon=self.lexicon)


def build_sentiment_world(root: Path) -> SentimentWorld:
    """The clean and the dirty lake under `root`, and the excerpt lexicon."""
    import atlas.data.sentiment  # noqa: F401  (registers `news_sentiment` and `social_posts`)

    lexicon = world_lexicon(root)
    clean = Lake(root / "clean", registry=DEFAULT_REGISTRY.copy())
    write_world(clean, future=False)
    dirty = Lake(root / "dirty", registry=DEFAULT_REGISTRY.copy())
    write_world(dirty, future=True)
    return SentimentWorld(clean=clean, dirty=dirty, lexicon=lexicon)


def at_cutoff(day: date = AS_OF) -> datetime:
    """The decision cutoff of `day` (08:00 New York)."""
    from atlas.core.pit import AsOf

    return AsOf.for_session(day).cutoff
