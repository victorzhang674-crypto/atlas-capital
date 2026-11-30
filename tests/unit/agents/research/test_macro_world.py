"""Stage 33 Task 4: the macro test world builds and `DataView` reads what the tools need."""

from datetime import date

import pandas as pd
from macro_world import (
    AS_OF,
    BLOCKED_ETF,
    CUTOFF,
    ETFS,
    LAST,
    MISSING_SERIES,
    REVISED,
    XLC_SESSIONS,
    MacroWorld,
)

from atlas.core.config import MacroEconomistConfig


def test_the_clean_view_sees_the_dashboard_series_up_to_the_cutoff(mworld: MacroWorld) -> None:
    view = mworld.view()
    series = list(MacroEconomistConfig().dashboard)
    wide = view.macro(series, 400)
    present = [s for s in series if s != MISSING_SERIES]
    assert wide[present].notna().any().all()
    assert wide[MISSING_SERIES].isna().all()
    vintages = view.macro_vintages(series, 400)
    assert (vintages["available_at"] < pd.Timestamp(CUTOFF)).all()
    series_id, obs = REVISED
    rows = vintages[(vintages["series_id"] == series_id) & (vintages["obs_date"] == obs)]
    assert len(rows) == 2  # the first release and the revision


def test_the_etfs_have_bars_but_the_blocked_one(mworld: MacroWorld) -> None:
    view = mworld.view()
    assert BLOCKED_ETF in view.blocked
    assert set(view.universe("macro_etfs")) == set(ETFS) - {BLOCKED_ETF}
    prices = view.prices(list(set(ETFS) - {BLOCKED_ETF}), 300)
    assert prices["date"].max() == LAST
    assert (prices["symbol"] == "XLC").sum() == XLC_SESSIONS


def test_market_news_events_and_sectors(mworld: MacroWorld) -> None:
    view = mworld.view()
    assert [e.id for e in view.market_news(3, 40)] == ["news:m2", "news:m1", "news:m3"]
    assert view.past_macro_events(7)["event_id"].tolist() == ["fomc-2020-03-15", "cpi-2020-03-11"]
    assert view.events(horizon_days=14)["event_id"].tolist() == []
    assert view.events(horizon_days=30)["event_id"].tolist() == ["nfp-2020-04-03", "cpi-2020-04-10"]
    sectors = {view.instrument(s).sector for s in view.universe()}
    assert len(sectors) == 11


def test_the_dirty_lake_holds_later_rows(mworld: MacroWorld) -> None:
    later = mworld.view("dirty", date(2020, 3, 23))
    assert later.prices(["SPY"], 5)["date"].max() == date(2020, 3, 20)
    assert "news:m5" in {e.id for e in later.market_news(14, 40)}
    assert mworld.view("dirty").prices(["SPY"], 5)["date"].max() == LAST
    assert date(2020, 3, 16) == AS_OF
