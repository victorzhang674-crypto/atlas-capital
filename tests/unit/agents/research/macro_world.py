"""The Stage 33 test world, known at 2020-03-16 08:00 New York (12:00 UTC, a Monday): the
week of the COVID crash, the morning after the Fed's Sunday cut to zero.

FRED (`macro_observations`): every dashboard series except `BAMLC0A0CM` (absent, as the ICE
BofA indices are before 2023 on the real lake), from 2008, each value first published when its
release comes out (`available`): market series the next morning at 06:00 New York, monthly
releases in the following month at their release time, weekly ones a few days after the week.
Values are a seeded random walk around a level per series; the last weeks move as in March
2020 (yields and the dollar fall, VIX and spreads jump, claims rise). `CPIAUCSL`'s January 2020
value for February 2020 (first published 2020-03-11) is revised on 2020-03-13 (a second vintage
before the cutoff; a test world's liberty: FRED revises with the next release).

ETFs (`prices_daily`): the 30 `macro_etfs` from `BAR_START` to 2020-03-13 (the last bar known
at the cutoff): equities drift up, then fall about 2% a session over the last `CRASH`
sessions; Treasuries and the dollar rise in the crash; oil falls. `XLC` starts `XLC_SESSIONS`
sessions before the as-of (too short for the 3-month return); `FXY` has a nonpositive close
(a blocking quality issue: it never shows).

Market news: articles tagged `SPY`/`QQQ` or untagged, and one tagged only `AAA` (a stock, never
market news). Macro events: the unscheduled FOMC cut of Sunday 2020-03-15 17:00, the regular
2020-03-18 meeting withdrawn at that time, the CPI release of 2020-03-11, payrolls of 2020-03-06
(too old for the 7-day window), and the releases ahead (payrolls 2020-04-03, CPI 2020-04-10:
beyond the 14-day horizon). Instruments: the ETFs and 11 S&P 500 members, one per GICS sector.

A dirty copy adds rows known only after the cutoff: later FRED values and a later revision,
bars of 2020-03-16..20, an article of 08:30, an unscheduled FOMC meeting announced later.
They must never show.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

from atlas.core.calendar import TradingCalendar
from atlas.core.config import AtlasConfig
from atlas.core.pit import AsOf, bar_available_at
from atlas.core.storage import DEFAULT_REGISTRY, Lake
from atlas.core.types.instruments import AssetClass, Instrument
from atlas.data.events import MACRO_EVENT_COLUMNS, MACRO_EVENTS, normalize_macro_events
from atlas.data.macro import OBS_COLUMNS
from atlas.data.news import RAW_COLUMNS, normalize_news
from atlas.data.prices import PRICES_DAILY
from atlas.data.reference import instruments_frame
from atlas.data.view import DataView

CAL = TradingCalendar()
NY = ZoneInfo("America/New_York")
AS_OF = date(2020, 3, 16)
"""The world's as-of (08:00 New York = 12:00 UTC: the last known bar is 2020-03-13)."""
LAST = date(2020, 3, 13)
CUTOFF = AsOf.for_session(AS_OF).cutoff
FRED_START = date(2008, 1, 1)
BAR_START = date(2019, 6, 3)
FUTURE_END = date(2020, 3, 20)
"""The dirty lake's data run to this day."""
CRASH = 18
"""Sessions of the crash at the end of the bars."""
XLC_SESSIONS = 40
BLOCKED_ETF = "FXY"
MISSING_SERIES = "BAMLC0A0CM"
REVISED = ("CPIAUCSL", date(2020, 2, 1))
"""The observation revised on `REVISION_DAY` 08:30 New York."""
REVISION_DAY = date(2020, 3, 13)
REVISION_STEP = 0.35
"""How much the revision adds to the first value."""

CONFIG = AtlasConfig()

ETFS = (
    "SPY",
    "QQQ",
    "IWM",
    "EFA",
    "EEM",
    "XLB",
    "XLC",
    "XLE",
    "XLF",
    "XLI",
    "XLK",
    "XLP",
    "XLRE",
    "XLU",
    "XLV",
    "XLY",
    "TLT",
    "IEF",
    "SHY",
    "LQD",
    "HYG",
    "GLD",
    "SLV",
    "USO",
    "DBC",
    "UUP",
    "FXE",
    "FXY",
    "VNQ",
    "BIL",
)
EQUITY_ETFS = (
    "SPY",
    "QQQ",
    "IWM",
    "EFA",
    "EEM",
    "XLB",
    "XLC",
    "XLE",
    "XLF",
    "XLI",
    "XLK",
    "XLP",
    "XLRE",
    "XLU",
    "XLV",
    "XLY",
    "VNQ",
    "HYG",
    "DBC",
    "SLV",
)
"""ETFs that fall in the crash."""
RISING = ("TLT", "IEF", "SHY", "UUP", "GLD")
"""ETFs that rise in the crash."""

SECTORS = {
    "E01": "Information Technology",
    "E02": "Health Care",
    "E03": "Financials",
    "E04": "Consumer Discretionary",
    "E05": "Communication Services",
    "E06": "Industrials",
    "E07": "Consumer Staples",
    "E08": "Energy",
    "E09": "Utilities",
    "E10": "Real Estate",
    "E11": "Materials",
}
"""The S&P 500 members of the world and their GICS sectors."""


def utc(y: int, m: int, d: int, h: int = 0, mi: int = 0) -> datetime:
    return datetime(y, m, d, h, mi, tzinfo=UTC)


def ny(day: date, clock: time) -> datetime:
    """`day` at `clock` New York, as UTC."""
    return datetime.combine(day, clock, tzinfo=NY).astimezone(UTC)


# --- FRED -------------------------------------------------------------------------------------

DAILY = ("DGS3MO", "DGS2", "DGS10", "T10Y2Y", "T10Y3M", "BAMLH0A0HYM2", "VIXCLS", "DTWEXBGS")
MONTHLY = (
    "FEDFUNDS",
    "CPIAUCSL",
    "CPILFESL",
    "PCEPILFE",
    "UNRATE",
    "PAYEMS",
    "INDPRO",
    "RSAFS",
    "UMCSENT",
    "M2SL",
)
WEEKLY = {"ICSA": 5, "NFCI": 4, "WALCL": 2}
"""Weekly series and the weekday of their observation date (Saturday, Friday, Wednesday)."""

LEVELS = {
    "DGS3MO": 1.5,
    "DGS2": 1.6,
    "DGS10": 2.2,
    "T10Y2Y": 0.6,
    "T10Y3M": 0.7,
    "BAMLH0A0HYM2": 4.5,
    "VIXCLS": 17.0,
    "DTWEXBGS": 110.0,
    "FEDFUNDS": 1.2,
    "UNRATE": 5.5,
    "UMCSENT": 90.0,
    "NFCI": -0.5,
    "ICSA": 250_000.0,
}
"""Mean levels of the `level` series."""
GROWTH = {
    "CPIAUCSL": (210.0, 0.020),
    "CPILFESL": (215.0, 0.019),
    "PCEPILFE": (95.0, 0.017),
    "INDPRO": (95.0, 0.010),
    "RSAFS": (350_000.0, 0.040),
    "M2SL": (7_500.0, 0.060),
    "WALCL": (2_000_000.0, 0.080),
    "PAYEMS": (137_000.0, 0.012),
}
"""Start value and annual growth of the indices and stocks."""
CRASH_MOVE = {
    "DGS3MO": -1.2,
    "DGS2": -1.1,
    "DGS10": -1.2,
    "T10Y2Y": 0.2,
    "T10Y3M": 0.3,
    "BAMLH0A0HYM2": 3.5,
    "VIXCLS": 45.0,
    "DTWEXBGS": 4.0,
}
"""How far each daily series moves over the last `CRASH` sessions."""
RELEASE = {
    "FEDFUNDS": (1, time(17, 0)),
    "CPIAUCSL": (11, time(8, 30)),
    "CPILFESL": (11, time(8, 30)),
    "PCEPILFE": (27, time(10, 0)),
    "UNRATE": (6, time(8, 30)),
    "PAYEMS": (6, time(8, 30)),
    "INDPRO": (16, time(9, 15)),
    "RSAFS": (14, time(8, 30)),
    "UMCSENT": (27, time(10, 0)),
    "M2SL": (24, time(13, 0)),
}
"""Day of the following month and New York time of each monthly release."""


def released(series_id: str, obs: date) -> datetime:
    """When the first value of `series_id` for `obs` is published (module docstring)."""
    if series_id in DAILY:
        lag = 7 if series_id == "DTWEXBGS" else 1
        clock = time(16, 15) if series_id == "DTWEXBGS" else time(6, 0)
        return ny(obs + timedelta(days=lag), clock)
    if series_id in WEEKLY:
        lag, clock = {
            "ICSA": (5, time(8, 30)),
            "NFCI": (5, time(8, 30)),
            "WALCL": (1, time(16, 30)),
        }[series_id]
        return ny(obs + timedelta(days=lag), clock)
    day, clock = RELEASE[series_id]
    following = (pd.Timestamp(obs) + pd.offsets.MonthBegin(1)).date()
    return ny(following.replace(day=day), clock)


def _dates(series_id: str, end: date) -> list[date]:
    if series_id in DAILY:
        return [d.date() for d in pd.bdate_range(FRED_START, end)]
    if series_id in WEEKLY:
        weekday = WEEKLY[series_id]
        start = FRED_START + timedelta(days=(weekday - FRED_START.weekday()) % 7)
        return [d.date() for d in pd.date_range(start, end, freq="7D")]
    return [d.date() for d in pd.date_range(FRED_START, end, freq="MS")]


def _values(series_id: str, days: list[date], rng: np.random.Generator) -> np.ndarray:
    n = len(days)
    if series_id in GROWTH:
        start, growth = GROWTH[series_id]
        years = np.array([(d - FRED_START).days / 365.25 for d in days])
        noise = np.cumsum(rng.normal(0, 0.001, n))
        out = start * np.exp(growth * years + noise)
        if series_id == "PAYEMS":
            out = np.round(out)
        return out
    level = LEVELS[series_id]
    scale = abs(level) * 0.15 + 0.1
    walk = level + scale * np.sin(np.arange(n) / 40.0) + rng.normal(0, scale * 0.05, n)
    move = CRASH_MOVE.get(series_id)
    if move is not None:
        walk[-CRASH:] = walk[-CRASH - 1] + np.linspace(move / CRASH, move, CRASH)
    if series_id == "ICSA":
        walk[-2:] = [281_000.0, 282_000.0]
    return np.round(walk, 2)


def _frame(series_id: str, days: list[date], values: np.ndarray) -> pd.DataFrame:
    stamps = [released(series_id, d) for d in days]
    return pd.DataFrame(
        {
            "series_id": series_id,
            "obs_date": days,
            "value": values.astype("float64"),
            "realtime_start": [t.astimezone(NY).date() for t in stamps],
            "available_at": stamps,
        }
    )


def fred_rows(*, future: bool) -> pd.DataFrame:
    """Every vintage of the world's FRED series (module docstring)."""
    rng = np.random.default_rng(33)
    frames = []
    for series_id in (*DAILY, *MONTHLY, *WEEKLY):  # the clean lake is a prefix of the dirty one
        days = _dates(series_id, FUTURE_END)
        frame = _frame(series_id, days, _values(series_id, days, rng))
        if not future:
            frame = frame[frame["available_at"] < CUTOFF]
        frames.append(frame)
    series_id, obs = REVISED
    first = frames[DAILY.__len__() + MONTHLY.index(series_id)]
    value = float(first.loc[first["obs_date"] == obs, "value"].iloc[0])
    revision = pd.DataFrame(
        {
            "series_id": [series_id],
            "obs_date": [obs],
            "value": [round(value + REVISION_STEP, 3)],
            "realtime_start": [REVISION_DAY],
            "available_at": [ny(REVISION_DAY, time(8, 30))],
        }
    )
    frames.append(revision)
    if future:
        late = pd.DataFrame(
            {
                "series_id": [series_id],
                "obs_date": [obs],
                "value": [999.0],
                "realtime_start": [date(2020, 4, 10)],
                "available_at": [ny(date(2020, 4, 10), time(8, 30))],
            }
        )
        frames.append(late)
    out = pd.concat(frames, ignore_index=True)
    out["available_at"] = pd.to_datetime(out["available_at"], utc=True).astype(
        "datetime64[us, UTC]"
    )
    return out[list(OBS_COLUMNS)].reset_index(drop=True)


# --- ETFs -------------------------------------------------------------------------------------


def bar_days(*, future: bool) -> list[date]:
    return list(CAL.sessions(BAR_START, FUTURE_END if future else LAST))


def _drift(symbol: str, crash: bool) -> float:
    if not crash:
        return 0.0005
    if symbol in RISING:
        return 0.004
    if symbol == "USO":
        return -0.035
    if symbol in EQUITY_ETFS:
        return -0.02
    return -0.001


def etf_bars(*, future: bool) -> pd.DataFrame:
    """The ETFs' daily bars (module docstring); `future=True` adds 2020-03-16..20."""
    rng = np.random.default_rng(34)
    days = bar_days(future=True)  # the clean bars are a prefix of the dirty ones
    clean_n = len(bar_days(future=False))
    frames = []
    for i, symbol in enumerate(ETFS):
        steps = [_drift(symbol, clean_n - CRASH <= k < clean_n) for k in range(len(days))]
        closes = (40.0 + 3.0 * i) * np.exp(
            np.cumsum(np.array(steps) + rng.normal(0, 0.006, len(days)))
        )
        frame = pd.DataFrame(
            {
                "symbol": symbol,
                "date": days,
                "open": closes * 0.999,
                "high": closes * 1.006,
                "low": closes * 0.994,
                "close": closes,
                "adj_close": closes,
                "volume": rng.integers(2_000_000, 9_000_000, len(days)),
                "vendor": "yfinance",
            }
        )
        if symbol == "XLC":
            frame = frame.iloc[clean_n - XLC_SESSIONS :]
        if symbol == BLOCKED_ETF:
            frame.loc[frame.index[clean_n - 5], ["open", "high", "low", "close", "adj_close"]] = 0.0
        frames.append(frame)
    out = pd.concat(frames, ignore_index=True)
    if not future:
        out = out[out["date"] <= LAST].reset_index(drop=True)
    out["available_at"] = pd.Series(
        [bar_available_at(d, CAL) for d in out["date"]], dtype="object"
    ).astype("datetime64[us, UTC]")
    return out[list(PRICES_DAILY.column_names)]


# --- news, events, reference ------------------------------------------------------------------


def _article(article_id: str, at: datetime, headline: str, symbols: list[str]) -> dict[str, Any]:
    return {
        "article_id": article_id,
        "published_at": at,
        "updated_at": None,
        "provider": "alpaca",
        "source": "benzinga",
        "headline": headline,
        "summary": "",
        "symbols": symbols,
        "url": f"https://news.example/{article_id}",
    }


def world_news(*, future: bool) -> pd.DataFrame:
    rows = [
        _article(
            "m1",
            utc(2020, 3, 15, 21, 10),
            "Fed cuts rates to zero, launches $700 billion asset purchases",
            ["SPY"],
        ),
        _article(
            "m2", utc(2020, 3, 16, 3, 0), "Stock futures hit limit down after the Fed move", []
        ),
        _article(
            "m3",
            utc(2020, 3, 13, 20, 30),
            "Stocks rally 9% into the close on emergency declaration",
            ["SPY", "QQQ"],
        ),
        _article("m4", utc(2020, 3, 11, 15, 0), "WHO declares the outbreak a pandemic", ["SPY"]),
        _article("a1", utc(2020, 3, 15, 18, 0), "AAA suspends its dividend", ["AAA"]),
    ]
    if future:
        rows.append(_article("m5", utc(2020, 3, 16, 12, 30), "Circuit breaker halts trading", []))
    return normalize_news(pd.DataFrame(rows, columns=list(RAW_COLUMNS)))


def _event(
    event_id: str,
    kind: str,
    day: date,
    at: datetime,
    known: datetime,
    withdrawn: datetime | None = None,
) -> dict[str, Any]:
    return {
        "event_id": event_id,
        "event_type": kind,
        "event_date": day,
        "event_time": at,
        "source": "test",
        "available_at": known,
        "withdrawn_at": withdrawn,
    }


SCHEDULED = utc(2019, 12, 1)
"""When the scheduled releases and meetings became known."""
CUT = ny(date(2020, 3, 15), time(17, 0))
"""The Sunday cut: announced (and the 2020-03-18 meeting withdrawn) at 17:00 New York."""


def world_events(*, future: bool) -> pd.DataFrame:
    rows = [
        _event("fomc-2020-03-15", "fomc", date(2020, 3, 15), CUT, CUT),
        _event(
            "fomc-2020-03-18",
            "fomc",
            date(2020, 3, 18),
            ny(date(2020, 3, 18), time(14)),
            SCHEDULED,
            withdrawn=CUT,
        ),
        _event(
            "cpi-2020-03-11",
            "cpi",
            date(2020, 3, 11),
            ny(date(2020, 3, 11), time(8, 30)),
            SCHEDULED,
        ),
        _event(
            "nfp-2020-03-06", "nfp", date(2020, 3, 6), ny(date(2020, 3, 6), time(8, 30)), SCHEDULED
        ),
        _event(
            "nfp-2020-04-03", "nfp", date(2020, 4, 3), ny(date(2020, 4, 3), time(8, 30)), SCHEDULED
        ),
        _event(
            "cpi-2020-04-10",
            "cpi",
            date(2020, 4, 10),
            ny(date(2020, 4, 10), time(8, 30)),
            SCHEDULED,
        ),
    ]
    if future:
        rows.append(
            _event(
                "fomc-2020-03-23",
                "fomc",
                date(2020, 3, 23),
                ny(date(2020, 3, 23), time(8)),
                ny(date(2020, 3, 16), time(9)),
            )
        )
    frame = pd.DataFrame(rows, columns=list(MACRO_EVENT_COLUMNS))
    return normalize_macro_events(frame)


def _instruments() -> pd.DataFrame:
    items = [Instrument(symbol=s, asset_class=AssetClass.ETF, name=f"{s} ETF") for s in ETFS]
    items += [
        Instrument(symbol=s, asset_class=AssetClass.EQUITY, name=f"{s} Inc", sector=sector)
        for s, sector in SECTORS.items()
    ]
    return instruments_frame(items)


def _membership() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "index_id": "SP500",
            "symbol": list(SECTORS),
            "start_date": date(2010, 1, 4),
            "end_date": None,
        }
    )


def write_world(lake: Lake, *, future: bool) -> None:
    """Write the world's tables; `future=True` adds the rows known only after the as-of."""
    lake.write_table("macro_observations", fred_rows(future=future), mode="upsert")
    lake.write_table("prices_daily", etf_bars(future=future), mode="upsert")
    lake.write_table("news", world_news(future=future), mode="upsert")
    lake.write_table(MACRO_EVENTS.name, world_events(future=future), mode="overwrite")
    lake.write_table("instruments", _instruments(), mode="upsert")
    lake.write_table("index_membership", _membership(), mode="upsert")


@dataclass(frozen=True)
class MacroWorld:
    clean: Lake
    dirty: Lake

    def view(
        self, which: str = "clean", day: date = AS_OF, config: AtlasConfig = CONFIG
    ) -> DataView:
        return DataView(self.clean if which == "clean" else self.dirty, day, config)


def build_macro_world(root: Path) -> MacroWorld:
    """The clean and the dirty lake under `root`."""
    clean = Lake(root / "clean", registry=DEFAULT_REGISTRY.copy())
    write_world(clean, future=False)
    dirty = Lake(root / "dirty", registry=DEFAULT_REGISTRY.copy())
    write_world(dirty, future=True)
    return MacroWorld(clean=clean, dirty=dirty)
