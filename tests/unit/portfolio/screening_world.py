"""A small lake for the screen's data sources (Stage 37): 30 stocks `S00`..`S29` (the `sp500`
members) and SPY with 150 sessions of seeded bars to 2024-04-30, earnings dates, and news.

What the world holds, as of 2024-05-01 (08:00 New York):

- **moves**: daily returns N(0, 1%) plus a common market factor; on the last session
  (2024-04-30) `S07` jumps by +12% beyond the market and `S08` falls by 9%; the `shock`
  lake instead drops every name by 8% that day (a market move: nothing is unusual);
- **earnings**: `S03` on 05-03 (2 days), `S04` on 05-11 (10 days, the window's edge), `S05` on
  05-12 (11 days: outside), `S06` an ex-dividend on 05-02 (not earnings), `S09` on 05-01 at
  16:30 New York (after the cutoff: 0 days);
- **news**: `S11` one article a day for 19 days, then 9 in the last 24 hours (a spike);
  `S12` 4 in the last 24 hours (below `news_min_articles`); `S13` 6 a day throughout (busy,
  not a spike);
- the **dirty** lake adds what is known only after the cutoff: the 2024-05-01 bar (`S20` +40%),
  an earnings date for `S21` published at 13:00 UTC on 05-01, and 12 articles on `S12` after the
  cutoff.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from itertools import combinations
from pathlib import Path

import numpy as np
import pandas as pd

from atlas.core.calendar import TradingCalendar
from atlas.core.config import AtlasConfig
from atlas.core.pit import AsOf
from atlas.core.storage import DEFAULT_REGISTRY, Lake
from atlas.data.events import EVENT_COLUMNS, MACRO_EVENT_COLUMNS
from atlas.data.news import normalize_news
from atlas.data.view import DataView
from tiny_universe import bars_from_returns

AS_OF = date(2024, 5, 1)
LAST = date(2024, 4, 30)
N_SESSIONS = 150
STOCKS = tuple(f"S{n:02d}" for n in range(30))
CUTOFF = AsOf.for_session(AS_OF).cutoff


def utc(y: int, m: int, d: int, h: int = 0, mi: int = 0) -> datetime:
    return datetime(y, m, d, h, mi, tzinfo=UTC)


def _returns(shock: bool) -> pd.DataFrame:
    rng = np.random.default_rng(37)
    market = rng.normal(0.0003, 0.008, N_SESSIONS - 1)
    out = {s: market + rng.normal(0.0, 0.01, N_SESSIONS - 1) for s in STOCKS}
    if shock:
        for s in STOCKS:
            out[s][-1] = -0.08 + rng.normal(0.0, 0.002)
    else:
        out["S07"][-1] = market[-1] + 0.12
        out["S08"][-1] = market[-1] - 0.09
    out["SPY"] = market
    return pd.DataFrame(out)


def _bars(calendar: TradingCalendar, *, shock: bool, future: bool) -> pd.DataFrame:
    days = list(calendar.sessions(calendar.offset(LAST, -(N_SESSIONS - 1)), LAST))
    rets = _returns(shock)
    rng = np.random.default_rng(38)
    frames = []
    for s in (*STOCKS, "SPY"):
        r = rets[s].to_numpy()
        grid = days
        if future:  # the decision day's own bar, known only after its close
            r = np.append(r, 0.40 if s == "S20" else 0.0)
            grid = [*days, AS_OF]
        frames.append(bars_from_returns(s, r, grid, rng=rng, calendar=calendar))
    return pd.concat(frames, ignore_index=True)


def _event(symbol: str, kind: str, day: date, at: datetime | None, known: datetime) -> dict:
    return {
        "event_id": f"{symbol}-{kind}-{day.isoformat()}",
        "symbol": symbol,
        "event_type": kind,
        "event_date": day,
        "event_time": at,
        "time_of_day": "unknown" if at is None else "AMC",
        "source": "yahoo",
        "available_at": known,
    }


def _stamps(frame: pd.DataFrame, columns: tuple[str, ...]) -> pd.DataFrame:
    for col in columns:
        frame[col] = pd.to_datetime(pd.Series(list(frame[col]), dtype="object"), utc=True).astype(
            "datetime64[us, UTC]"
        )
    return frame


def _events(future: bool) -> pd.DataFrame:
    known = utc(2024, 4, 1, 12)
    rows = [
        _event("S03", "earnings", date(2024, 5, 3), None, known),
        _event("S04", "earnings", date(2024, 5, 11), None, known),
        _event("S05", "earnings", date(2024, 5, 12), None, known),
        _event("S06", "ex_dividend", date(2024, 5, 2), None, known),
        _event("S09", "earnings", AS_OF, utc(2024, 5, 1, 20, 30), known),
    ]
    if future:
        rows.append(_event("S21", "earnings", date(2024, 5, 6), None, utc(2024, 5, 1, 13)))
    return _stamps(pd.DataFrame(rows, columns=list(EVENT_COLUMNS)), ("event_time", "available_at"))


def _macro_events() -> pd.DataFrame:
    frame = pd.DataFrame(
        [
            {
                "event_id": "cpi-2024-05-15",
                "event_type": "cpi",
                "event_date": date(2024, 5, 15),
                "event_time": utc(2024, 5, 15, 12, 30),
                "source": "fred_release",
                "available_at": utc(2024, 1, 1, 5),
                "withdrawn_at": None,
            }
        ],
        columns=list(MACRO_EVENT_COLUMNS),
    )
    return _stamps(frame, ("event_time", "available_at", "withdrawn_at"))


WORDS = (
    "contract", "merger", "lawsuit", "dividend", "recall", "upgrade", "buyback", "guidance",
    "strike", "patent", "probe", "listing", "spinoff", "layoffs", "outage", "tariff", "rally",
    "slump", "audit", "pricing", "supply", "demand", "hiring", "expansion",
)  # fmt: skip
"""Headline words: fuzzy dedup (ratio 92) merges headlines that differ only in numbers, so
each article's headline is its own set of four words (one of the 10,626 sets, shuffled)."""

_WORD_SETS = list(combinations(WORDS, 4))
np.random.default_rng(39).shuffle(_WORD_SETS)


def _article(symbol: str, n: int, at: datetime) -> dict:
    words = " ".join(_WORD_SETS[(sum(map(ord, symbol)) * 1000 + n) % len(_WORD_SETS)])
    return {
        "article_id": f"{symbol}-{n}",
        "published_at": at,
        "updated_at": None,
        "provider": "alpaca",
        "source": "benzinga",
        "headline": f"{symbol} {words}",
        "summary": "",
        "url": None,
        "symbols": [symbol],
    }


def _news(future: bool) -> pd.DataFrame:
    rows = []
    for day in range(1, 20):  # S11: one a day for 19 days before the last 24 hours
        rows.append(_article("S11", day, CUTOFF - timedelta(hours=24 * day + 6)))
    for n in range(9):
        rows.append(_article("S11", 100 + n, CUTOFF - timedelta(hours=1 + 2 * n)))
    for n in range(4):
        rows.append(_article("S12", n, CUTOFF - timedelta(hours=2 + n)))
    for day in range(20):
        for n in range(6):
            at = CUTOFF - timedelta(hours=24 * day + 1 + 3 * n)
            rows.append(_article("S13", 10 * day + n, at))
    if future:
        for n in range(12):
            rows.append(_article("S12", 50 + n, CUTOFF + timedelta(minutes=10 + n)))
    return normalize_news(pd.DataFrame(rows))


def write_world(lake: Lake, *, shock: bool = False, future: bool = False) -> None:
    calendar = TradingCalendar()
    membership = pd.DataFrame(
        {
            "index_id": "SP500",
            "symbol": list(STOCKS),
            "start_date": date(2010, 1, 4),
            "end_date": None,
        }
    )
    tables = {
        "prices_daily": _bars(calendar, shock=shock, future=future),
        "index_membership": membership,
        "events": _events(future),
        "macro_events": _macro_events(),
        "news": _news(future),
    }
    for name, frame in tables.items():
        lake.write_table(name, frame, mode="upsert")


@dataclass(frozen=True)
class ScreeningWorld:
    clean: Lake
    dirty: Lake
    shock: Lake

    def view(self, which: str = "clean", config: AtlasConfig | None = None) -> DataView:
        return DataView(getattr(self, which), AS_OF, config)


def build_screening_world(root: Path) -> ScreeningWorld:
    lakes = {}
    for name, kw in (("clean", {}), ("dirty", {"future": True}), ("shock", {"shock": True})):
        lake = Lake(root / name, registry=DEFAULT_REGISTRY.copy())
        write_world(lake, **kw)
        lakes[name] = lake
    return ScreeningWorld(**lakes)
