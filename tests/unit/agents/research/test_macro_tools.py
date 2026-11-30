"""Stage 33 Tasks 5-6: the macro economist's tools on the macro test world. Expected numbers
are computed here independently of the tools (plain pandas on the world's rows)."""

import math
import re
from datetime import date, timedelta
from typing import Any

import pandas as pd
import pytest
from macro_world import (
    AS_OF,
    CONFIG,
    CUTOFF,
    MISSING_SERIES,
    REVISED,
    REVISION_DAY,
    REVISION_STEP,
    MacroWorld,
    fred_rows,
)

from atlas.agents.tools import macro_tools as mt
from atlas.agents.tools.technical_tools import regime_item
from atlas.core.config import AtlasConfig
from atlas.core.errors import ConfigError, DataError
from atlas.core.types.research import Evidence
from atlas.data.macro.transforms import annualized_3m_pct, months_ago, yoy_pct
from atlas.quant.regime import RegimeState

DAY = AS_OF.isoformat()


def regime(day: date = AS_OF, stress: bool = True) -> RegimeState:
    return RegimeState(
        as_of=day,
        data_date=min(date(2020, 3, 13), day - timedelta(days=1)),
        vol_regime="CRISIS",
        trend_regime="DOWN",
        hmm_probs=None,
        hmm_labels=(),
        macro_quadrant=None,
        stress_flag=stress,
        risk_scalar=0.25,
    )


def by_id(items: list[Evidence]) -> dict[str, Evidence]:
    return {e.id: e for e in items}


# --- independent expectations ------------------------------------------------------------------


def known_series(series_id: str) -> pd.Series:
    """The latest value known at the cutoff of each observation of `series_id`."""
    rows = fred_rows(future=False)
    rows = rows[(rows["series_id"] == series_id) & (rows["available_at"] < pd.Timestamp(CUTOFF))]
    rows = rows.sort_values(["obs_date", "realtime_start"]).drop_duplicates("obs_date", keep="last")
    return pd.Series(rows["value"].to_numpy(), index=pd.DatetimeIndex(rows["obs_date"]))


def before(series: pd.Series, at: pd.Timestamp, months: int) -> float:
    target = at - pd.DateOffset(months=months)
    earlier = series[series.index <= target]
    if earlier.empty or (target - earlier.index[-1]).days > 7:
        return math.nan
    return float(earlier.iloc[-1])


def z_last(series: pd.Series) -> float:
    series = series.dropna()
    t = series.index[-1]
    window = series[series.index > t - pd.Timedelta(days=round(365.25 * 10))]
    return (float(series.iloc[-1]) - window.mean()) / window.std(ddof=1)


def yoy(series: pd.Series) -> pd.Series:
    out = [100 * (v / before(series, t, 12) - 1) for t, v in series.items()]
    return pd.Series(out, index=series.index)


def number_after(text: str, label: str) -> float:
    """The first number after `label` in `text` (signs kept)."""
    found = re.search(re.escape(label) + r"\s*([+-]?[\d,]+(?:\.\d+)?)", text)
    assert found, f"{label!r} not in {text!r}"
    return float(found.group(1).replace(",", ""))


# --- get_regime_state --------------------------------------------------------------------------


def test_the_regime_item_is_stage_30s(mworld: MacroWorld) -> None:
    view = mworld.view()
    items = mt.regime_evidence(view, regime())
    assert items == [regime_item(view, regime())]
    assert items[0].id == f"regime:{DAY}:market"


def test_a_regime_of_another_day_is_refused(mworld: MacroWorld) -> None:
    with pytest.raises(ConfigError, match="cannot inform"):
        mt.regime_evidence(mworld.view(), regime(date(2020, 3, 13)))


def test_without_a_regime_it_is_computed_and_its_error_passes(
    mworld: MacroWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    view = mworld.view()
    calls: list[date] = []

    def fake(v: Any) -> RegimeState:
        calls.append(v.day)
        return regime()

    monkeypatch.setattr(mt, "regime_at", fake)
    assert mt.regime_evidence(view) == [regime_item(view, regime())]
    assert calls == [AS_OF]

    def broken(v: Any) -> RegimeState:
        raise DataError("too little history for the regime")

    monkeypatch.setattr(mt, "regime_at", broken)
    with pytest.raises(DataError, match="too little history"):
        mt.regime_evidence(view)


# --- get_macro_dashboard -----------------------------------------------------------------------


def test_the_dashboard_has_one_item_per_series_in_order_then_the_real_rate(
    mworld: MacroWorld,
) -> None:
    view = mworld.view()
    items = mt.macro_dashboard(view)
    series = list(view.config.agents.macro.dashboard)
    assert [e.id for e in items] == [
        *(f"macro:{s}:{DAY}" for s in series),
        f"macro:real_rate_10y:{DAY}",
    ]
    for item in items:
        assert item.source == "atlas"
        assert item.as_of == CUTOFF - timedelta(microseconds=1)


def test_a_level_series_states_value_changes_and_z_score(mworld: MacroWorld) -> None:
    text = by_id(mt.macro_dashboard(mworld.view()))[f"macro:DGS10:{DAY}"].text
    series = known_series("DGS10")
    last_obs = series.index[-1]
    assert text.startswith(
        f"DGS10 (10-year Treasury constant maturity yield, percent (H.15)): "
        f"{series.iloc[-1]:.2f} for {last_obs.date().isoformat()}"
    )
    assert f"first published {(last_obs + pd.Timedelta(days=1)).date().isoformat()}" in text
    for months in (1, 3, 12):
        noun = "month" if months == 1 else "months"
        old = before(series, last_obs, months)
        label = f"since {months} {noun} earlier"
        assert number_after(text, label) == pytest.approx(series.iloc[-1] - old, abs=0.006)
        assert f"(from {old:.2f})" in text
    z = number_after(text, "Z-score of the level against the trailing 10 years:")
    assert z == pytest.approx(z_last(series), abs=0.006)


def test_a_growth_series_states_yoy_3m_and_the_z_score_of_the_yoy(mworld: MacroWorld) -> None:
    text = by_id(mt.macro_dashboard(mworld.view()))[f"macro:CPILFESL:{DAY}"].text
    series = known_series("CPILFESL")
    last_obs = series.index[-1]
    assert last_obs.date() == date(2020, 2, 1)  # the February CPI came out 2020-03-11
    growth = yoy(series)
    assert number_after(text, "YoY") == pytest.approx(growth.iloc[-1], abs=0.006)
    three = 100 * ((series.iloc[-1] / before(series, last_obs, 3)) ** 4 - 1)
    assert number_after(text, "3-month annualised") == pytest.approx(three, abs=0.006)
    assert number_after(text, "YoY 12 months earlier") == pytest.approx(
        before(growth.dropna(), last_obs, 12), abs=0.006
    )
    assert number_after(text, "z-score of the YoY against the trailing 10 years:") == (
        pytest.approx(z_last(growth), abs=0.006)
    )
    assert "%" in text


def test_a_change_series_states_the_period_change_its_mean_and_z(mworld: MacroWorld) -> None:
    text = by_id(mt.macro_dashboard(mworld.view()))[f"macro:PAYEMS:{DAY}"].text
    series = known_series("PAYEMS")
    diffs = series.diff()
    assert number_after(text, "change from the previous observation") == pytest.approx(
        diffs.iloc[-1], abs=0.6
    )
    assert number_after(text, "mean change over the last 3 observations") == pytest.approx(
        diffs.iloc[-3:].mean(), abs=0.6
    )
    assert number_after(text, "z-score of the change against the trailing 10 years:") == (
        pytest.approx(z_last(diffs), abs=0.006)
    )


def test_the_revised_value_and_both_publication_dates(mworld: MacroWorld) -> None:
    series_id, obs = REVISED
    revised = by_id(mt.macro_dashboard(mworld.view(), [series_id]))[f"macro:{series_id}:{DAY}"]
    value = known_series(series_id)[pd.Timestamp(obs)]
    assert (
        f"{value:.1f} for {obs.isoformat()} (first published 2020-03-11, revised "
        f"{REVISION_DAY.isoformat()})" in revised.text
    )
    day = date(2020, 3, 12)  # after the first release, before the revision
    first = by_id(mt.macro_dashboard(mworld.view(day=day), [series_id]))
    text = first[f"macro:{series_id}:{day.isoformat()}"].text
    assert (
        f"{value - REVISION_STEP:.1f} for {obs.isoformat()} (first published 2020-03-11)." in text
    )


def test_a_series_without_observations_says_so(mworld: MacroWorld) -> None:
    text = by_id(mt.macro_dashboard(mworld.view()))[f"macro:{MISSING_SERIES}:{DAY}"].text
    assert text.startswith(f"{MISSING_SERIES} (ICE BofA US Corporate index")
    assert text.endswith("no value known for observations dated since 2009-02-13.")


def test_the_real_rate_is_dgs10_minus_core_pce_yoy(mworld: MacroWorld) -> None:
    text = by_id(mt.macro_dashboard(mworld.view()))[f"macro:real_rate_10y:{DAY}"].text
    nominal = known_series("DGS10")
    pce = yoy(known_series("PCEPILFE")).dropna()
    expected = nominal.iloc[-1] - pce.iloc[-1]
    assert number_after(text, "inflation YoY):") == pytest.approx(expected, abs=0.006)
    assert f"DGS10 {nominal.iloc[-1]:.2f}" in text
    assert f"core PCE inflation YoY {pce.iloc[-1]:+.2f}%" in text


def test_series_by_argument_and_their_limits(mworld: MacroWorld) -> None:
    view = mworld.view()
    items = mt.macro_dashboard(view, ["vixcls", "DGS2", "VIXCLS"])
    assert [e.id for e in items] == [f"macro:VIXCLS:{DAY}", f"macro:DGS2:{DAY}"]
    with pytest.raises(DataError, match="not in the macro series catalog: \\['ZZZ'\\]"):
        mt.macro_dashboard(view, ["DGS2", "ZZZ"])
    with pytest.raises(DataError, match="at most 10"):
        mt.macro_dashboard(view, list(view.config.agents.macro.dashboard)[:11])
    with pytest.raises(DataError, match="at least one"):
        mt.macro_dashboard(view, [])


def test_a_series_outside_the_dashboard_is_shown_as_a_level(mworld: MacroWorld) -> None:
    config = AtlasConfig.model_validate({"agents": {"macro": {"dashboard": {"DGS10": "level"}}}})
    view = mworld.view(config=config)
    assert [e.id for e in mt.macro_dashboard(view)] == [f"macro:DGS10:{DAY}"]  # no real rate
    text = mt.macro_dashboard(view, ["CPIAUCSL"])[0].text
    assert "Z-score of the level" in text and "YoY" not in text


def test_a_dashboard_series_outside_the_catalog_is_a_config_error(mworld: MacroWorld) -> None:
    config = AtlasConfig.model_validate({"agents": {"macro": {"dashboard": {"ZZZ": "level"}}}})
    with pytest.raises(ConfigError, match="ZZZ"):
        mt.macro_dashboard(mworld.view(config=config))


# --- get_market_news ---------------------------------------------------------------------------


def test_market_news_newest_first_with_a_coverage_item(mworld: MacroWorld) -> None:
    items = mt.market_news(mworld.view())
    assert [e.id for e in items] == [f"mnews:{DAY}:3d", "news:m2", "news:m1", "news:m3"]
    coverage = items[0].text
    assert "3 articles" in coverage and "last 3 calendar days" in coverage
    assert "SPY, QQQ" in coverage and "more exist" not in coverage
    assert items[1] == mworld.view().market_news(3, 40)[0]  # Stage 11's evidence, unchanged


def test_market_news_lookback_and_limit(mworld: MacroWorld) -> None:
    view = mworld.view()
    assert [e.id for e in mt.market_news(view, 7)][1:] == [
        "news:m2",
        "news:m1",
        "news:m3",
        "news:m4",
    ]
    config = AtlasConfig.model_validate({"agents": {"macro": {"news_limit": 2}}})
    items = mt.market_news(mworld.view(config=config))
    assert [e.id for e in items][1:] == ["news:m2", "news:m1"]
    assert "the newest 2 shown, more exist" in items[0].text
    for bad in (0, 15):
        with pytest.raises(DataError, match="lookback_days"):
            mt.market_news(view, bad)


def test_no_market_news_says_so(mworld: MacroWorld) -> None:
    items = mt.market_news(mworld.view(day=date(2020, 1, 6)))
    assert [e.id for e in items] == ["mnews:2020-01-06:3d"]
    assert "no market-wide article" in items[0].text


# --- get_cross_asset_moves ---------------------------------------------------------------------


def closes(world: MacroWorld, symbol: str) -> pd.Series:
    bars = world.view().prices([symbol], 300)
    return pd.Series(bars["adj_close"].to_numpy(), index=bars["date"])


def test_etf_returns_and_vol_are_hand_computed(mworld: MacroWorld) -> None:
    items = by_id(mt.cross_asset_moves(mworld.view()))
    text = items[f"xasset:SPY:{DAY}"].text
    spy = closes(mworld, "SPY")
    for k in (5, 21, 63):
        expected = 100 * (spy.iloc[-1] / spy.iloc[-1 - k] - 1)
        assert number_after(text, f"{k} sessions") == pytest.approx(expected, abs=0.006)
    daily = spy.pct_change().iloc[-21:]
    vol = 100 * daily.std(ddof=1) * math.sqrt(252)
    assert number_after(text, "21-session realised volatility") == pytest.approx(vol, abs=0.006)
    assert "to its bar of 2020-03-13" in text
    assert number_after(text, "21 sessions") < -20  # the crash
    assert number_after(items[f"xasset:TLT:{DAY}"].text, "21 sessions") > 0


def test_a_late_starting_etf_has_no_3_month_return(mworld: MacroWorld) -> None:
    text = by_id(mt.cross_asset_moves(mworld.view()))[f"xasset:XLC:{DAY}"].text
    assert "63 sessions n/a" in text
    assert number_after(text, "21 sessions") == pytest.approx(
        100 * (closes(mworld, "XLC").iloc[-1] / closes(mworld, "XLC").iloc[-22] - 1), abs=0.006
    )


def test_the_blocked_etf_is_named_in_the_coverage_item(mworld: MacroWorld) -> None:
    items = mt.cross_asset_moves(mworld.view())
    ids = [e.id for e in items]
    assert ids[0] == f"xasset:{DAY}:coverage"
    assert f"xasset:FXY:{DAY}" not in ids
    assert len(ids) == 30  # 29 ETFs and the coverage item
    assert "29 of 30" in items[0].text and "FXY (blocked by a data-quality issue)" in items[0].text


def test_symbols_by_argument(mworld: MacroWorld) -> None:
    view = mworld.view()
    items = mt.cross_asset_moves(view, ["gld", "E01", "GLD"])
    assert [e.id for e in items] == [f"xasset:{DAY}:coverage", f"xasset:GLD:{DAY}"]
    assert "E01 (no bars)" in items[0].text
    with pytest.raises(DataError, match="ZZZ"):
        mt.cross_asset_moves(view, ["ZZZ"])
    with pytest.raises(DataError, match="at most 10"):
        mt.cross_asset_moves(view, [f"S{i}" for i in range(11)])
    with pytest.raises(DataError, match="at least one"):
        mt.cross_asset_moves(view, [])


# --- get_event_calendar ------------------------------------------------------------------------


def test_events_just_past_then_a_none_item_for_the_horizon(mworld: MacroWorld) -> None:
    items = mt.event_calendar(mworld.view())
    assert [e.id for e in items] == [
        "evt:macro:fomc-2020-03-15",
        "evt:macro:cpi-2020-03-11",
        f"evt:macro:{DAY}:none:14d",
    ]
    fomc = items[0].text
    assert "FOMC policy decision" in fomc and "2020-03-15 at 17:00 New York" in fomc
    assert "already happened" in fomc and "first known 2020-03-15 17:00 New York" in fomc
    assert "No FOMC decision, CPI or payrolls release is known for the next 14 calendar days" in (
        items[2].text
    )
    assert "2020-03-30" in items[2].text


def test_events_ahead_within_a_longer_horizon(mworld: MacroWorld) -> None:
    items = mt.event_calendar(mworld.view(), 30)
    assert [e.id for e in items][2:] == ["evt:macro:nfp-2020-04-03", "evt:macro:cpi-2020-04-10"]
    assert "in 18 calendar days" in items[2].text and "08:30 New York" in items[2].text
    for bad in (0, 61):
        with pytest.raises(DataError, match="horizon_days"):
            mt.event_calendar(mworld.view(), bad)


# --- missing data and fail-safe paths (audit A5) ----------------------------------------------


def critical_age(**ages: int) -> AtlasConfig:
    """A config whose macro-gap check is critical, with the given `macro_max_age_days`: a series
    whose last observation is older than its limit is blocked for the day (Stage 13)."""
    limits = {"daily": 10, "weekly": 21, "monthly": 100, "quarterly": 230, "annual": 550}
    return AtlasConfig.model_validate(
        {
            "data": {
                "quality": {
                    "severity": {"macro_gap": "critical"},
                    "macro_max_age_days": limits | ages,
                }
            }
        }
    )


def test_a_blocked_series_is_left_out_and_the_real_rate_says_its_input_is_blocked(
    mworld: MacroWorld,
) -> None:
    view = mworld.view(config=critical_age(daily=1))  # Friday's yields are 3 days old on Monday
    assert {"DGS10", "VIXCLS"} <= view.blocked and "PCEPILFE" not in view.blocked
    items = by_id(mt.macro_dashboard(view))
    assert items[f"macro:DGS10:{DAY}"].text == (
        "DGS10 (10-year Treasury constant maturity yield, percent (H.15)): left out, a critical "
        "data-quality issue blocks it today."
    )
    assert "PCEPILFE" in items[f"macro:PCEPILFE:{DAY}"].text and "left out" not in (
        items[f"macro:PCEPILFE:{DAY}"].text
    )
    assert items[f"macro:real_rate_10y:{DAY}"].text == (
        "10-year real rate (DGS10 minus core PCE inflation YoY): n/a, an input is blocked today."
    )
    # The other input blocked instead gives the same text.
    monthly = by_id(mt.macro_dashboard(mworld.view(config=critical_age(monthly=1))))
    assert "an input is blocked today" in monthly[f"macro:real_rate_10y:{DAY}"].text
    assert "left out" in monthly[f"macro:PCEPILFE:{DAY}"].text


def test_too_short_a_history_gives_n_a_never_a_guess(mworld: MacroWorld) -> None:
    early = date(2008, 6, 2)  # five months after the world's first FRED observation
    items = by_id(mt.macro_dashboard(mworld.view(day=early)))
    dgs10 = items["macro:DGS10:2008-06-02"].text
    assert "since 1 month earlier -0.14 (from 2.54)" in dgs10
    assert "since 12 months earlier n/a" in dgs10
    assert "Z-score of the level against the trailing 10 years: n/a" in dgs10
    assert "YoY n/a" in items["macro:PCEPILFE:2008-06-02"].text
    # Core PCE has no YoY yet, so the real rate has no value.
    assert items["macro:real_rate_10y:2008-06-02"].text == (
        "10-year real rate (DGS10 minus core PCE inflation YoY): n/a, an input has no value."
    )


def test_an_etf_with_fewer_sessions_than_a_window_has_n_a_for_it(mworld: MacroWorld) -> None:
    day = date(2020, 2, 3)  # XLC has 11 sessions then: shorter than 21
    text = by_id(mt.cross_asset_moves(mworld.view(day=day)))["xasset:XLC:2020-02-03"].text
    assert "21 sessions n/a, 63 sessions n/a" in text
    assert "21-session realised volatility n/a annualised" in text
    xlc = mworld.view(day=day).prices(["XLC"], 300)["adj_close"].to_numpy()
    assert number_after(text, "5 sessions") == pytest.approx(
        100 * (xlc[-1] / xlc[-6] - 1), abs=0.006
    )


def test_a_missing_bar_in_a_window_gives_n_a(mworld: MacroWorld) -> None:
    grid = list(mworld.view().sessions(30))
    full = pd.Series([100.0 + i for i in range(len(grid))], index=grid)
    position = len(grid) - 1
    assert mt._vol(full, grid, position, 21, 252) is not None
    assert mt._window_return(full, grid, position, 21) == pytest.approx(
        100 * (full.iloc[-1] / full.iloc[-22] - 1)
    )
    # One bar missing inside the vol window: no volatility (a gap is never bridged).
    holed = full.drop(grid[position - 3])
    assert mt._vol(holed, grid, position, 21, 252) is None
    # The bar a return starts from missing: no return, while the other windows keep theirs.
    assert mt._window_return(full.drop(grid[position - 21]), grid, position, 21) is None
    assert mt._window_return(full.drop(grid[position - 21]), grid, position, 5) is not None
    # A window longer than the grid: none.
    assert mt._vol(full, grid, 10, 21, 252) is None
    assert mt._window_return(full, grid, 10, 21) is None


@pytest.mark.parametrize("value", [None, math.nan, math.inf, -math.inf])
def test_a_value_that_is_not_finite_is_written_n_a(value: float | None) -> None:
    assert mt.fmt_value(value) == "n/a"
    assert mt.fmt_value(value, sign=True) == "n/a"
    assert mt.fmt_pct(value) == "n/a"
    assert mt.fmt_z(value) == "n/a"


@pytest.mark.parametrize("stamp", [None, pd.NaT])
def test_an_event_without_a_time_says_the_time_is_not_known(
    mworld: MacroWorld, stamp: object
) -> None:
    view = mworld.view()
    row = {
        "event_id": "cpi-2020-04-10",
        "event_type": "cpi",
        "event_date": date(2020, 4, 10),
        "event_time": stamp,
        "available_at": pd.Timestamp("2019-12-01 14:00", tz="UTC"),
    }
    ahead = mt._event_item(view, row, past=False)
    assert ahead.id == "evt:macro:cpi-2020-04-10"
    assert ahead.text.startswith("CPI release (BLS) on 2020-04-10 at time not known")
    assert "on 2020-04-10 at time not known: ahead (in 25 calendar days)" in ahead.text
    past = mt._event_item(view, row | {"event_date": date(2020, 3, 11)}, past=True)
    assert "on 2020-03-11 at time not known: already happened (5 calendar days ago)" in past.text


def test_an_etf_universe_without_tickers_is_a_config_error(mworld: MacroWorld) -> None:
    # `AtlasConfig` refuses such a config when it loads (audit A6); a config built without
    # validation still fails safe here, in the tools and in the agent.
    assert mt.macro_etfs(mworld.view())[:2] == ("SPY", "QQQ")
    macro = CONFIG.agents.macro.model_copy(update={"etf_universe": "sp500"})
    config = CONFIG.model_copy(update={"agents": CONFIG.agents.model_copy(update={"macro": macro})})
    view = mworld.view(config=config)
    with pytest.raises(ConfigError, match="'sp500' lists no ETFs"):
        mt.macro_etfs(view)
    with pytest.raises(ConfigError, match="lists no ETFs"):
        mt.cross_asset_moves(view)
    assert len(mt.cross_asset_moves(view, ["TLT"])) == 2  # symbols by argument need no universe


# --- mutation-testing gaps (part 6) -------------------------------------------------------------


def test_the_macro_settings_reach_the_transforms(mworld: MacroWorld) -> None:
    # `data.macro` (Stage 10): the z-score window and the lag tolerance of "months ago" values.
    day = date(
        2020, 3, 10
    )  # DGS10's last value is for Monday 2020-03-09: a month earlier is a Sunday
    config = AtlasConfig.model_validate(
        {
            "data": {
                "macro": {
                    "zscore_window_years": 3,
                    "zscore_min_years": 1,
                    "transform_lag_tolerance_days": 0,
                }
            },
            "agents": {"macro": {"dashboard": {"DGS10": "level", "DTWEXBGS": "growth"}}},
        }
    )
    default = by_id(mt.macro_dashboard(mworld.view(day=day), ["DGS10", "DTWEXBGS"]))
    custom = by_id(mt.macro_dashboard(mworld.view(day=day, config=config)))
    dgs10, dgs10_custom = (x["macro:DGS10:2020-03-10"].text for x in (default, custom))
    assert "since 1 month earlier -0.69 (from 2.02)" in dgs10
    assert "since 1 month earlier n/a" in dgs10_custom  # no value on the day itself
    assert "against the trailing 10 years: -2.86" in dgs10
    known = known_series("DGS10")
    known = known[known.index <= pd.Timestamp("2020-03-09")]
    window = known[known.index > known.index[-1] - pd.Timedelta(days=round(365.25 * 3))]
    z3 = (known.iloc[-1] - window.mean()) / window.std(ddof=1)
    assert number_after(dgs10_custom, "against the trailing 3 years:") == pytest.approx(
        z3, abs=0.006
    )
    # A daily series read as `growth`: with no lag tolerance its YoY and 3-month values need an
    # observation exactly a year / three months earlier.
    dollar = custom["macro:DTWEXBGS:2020-03-10"].text
    assert "YoY" in dollar and "z-score of the YoY against the trailing 3 years" in dollar
    tolerant = AtlasConfig.model_validate(
        {
            "data": {"macro": {"zscore_window_years": 3, "zscore_min_years": 1}},
            "agents": {"macro": {"dashboard": {"DGS10": "level", "DTWEXBGS": "growth"}}},
        }
    )
    tolerant_text = by_id(mt.macro_dashboard(mworld.view(day=day, config=tolerant)))[
        "macro:DTWEXBGS:2020-03-10"
    ].text
    assert dollar != tolerant_text


def monthly(start: str, periods: int, drop: tuple[str, ...] = ()) -> pd.Series:
    index = pd.date_range(start, periods=periods, freq="MS")
    series = pd.Series([100.0 + i for i in range(periods)], index=index)
    return series.drop(pd.DatetimeIndex(list(drop))) if drop else series


def test_the_latest_value_is_never_replaced_by_an_older_one(mworld: MacroWorld) -> None:
    view = mworld.view()
    window = "the trailing 10 years"
    # No observation within the tolerance a month before the last one, while the one before
    # it has its own: the change is n/a, not the previous observation's change.
    level = pd.Series(
        [1.0, 2.0, 3.0],
        index=pd.DatetimeIndex(["2019-01-15", "2019-02-15", "2019-03-25"]),
    )
    assert mt._level_text(level, view, window).startswith(
        "Change since 1 month earlier n/a; since 3 months earlier n/a"
    )
    # The observation a year before the last is missing: its YoY is n/a (the month before
    # has one, which must not stand in for it).
    growth = monthly("2018-12-01", 15, drop=("2019-02-01",))
    text = mt._growth_text(growth, view, window)
    assert text.startswith("YoY n/a; 3-month annualised ")
    # A z-score whose window holds a single observation is n/a, not the previous one's.
    lone = pd.concat([monthly("2000-01-01", 132), pd.Series([500.0], [pd.Timestamp("2025-06-01")])])
    assert mt._z(lone, view) == "n/a"
    assert mt._z(lone.iloc[:-1], view) != "n/a"


def test_growth_text_components_use_the_macro_settings(mworld: MacroWorld) -> None:
    # A business-day series read as `growth` with no lag tolerance: each of YoY, its value a
    # year earlier and the 3-month rate needs an observation exactly that far back. Expected
    # values come from Stage 10's transforms with the same settings; an end date is chosen
    # where each component differs from the default tolerance's, and where the latest value is
    # missing while the one before is not, so a stale value would show.
    strict = AtlasConfig.model_validate({"data": {"macro": {"transform_lag_tolerance_days": 0}}})
    view = mworld.view(config=strict)
    days = pd.bdate_range("2015-01-01", "2019-12-31")
    full = pd.Series([100.0 * 1.0002**i for i in range(len(days))], index=days)
    tight, loose = strict.data.macro, CONFIG.data.macro

    def parts(values: pd.Series, config: Any) -> tuple[float, float, float]:
        growth = yoy_pct(values, config)
        known = growth.dropna()
        earlier = months_ago(known, 12, config)
        return (
            growth.iloc[-1],
            earlier.iloc[-1] if len(earlier) else math.nan,
            annualized_3m_pct(values, config).iloc[-1],
        )

    shown_re = re.compile(r"^YoY (\S+); 3-month annualised (\S+); YoY 12 months earlier (\S+);")
    stale = [0, 0, 0]  # per component: days where only the default tolerance has a value
    for end in days[-200:]:
        values = full[full.index <= end]
        strict_parts, loose_parts = parts(values, tight), parts(values, loose)
        match = shown_re.match(mt._growth_text(values, view, "w"))
        assert match is not None
        yoy, three, earlier = match.groups()
        for i, (shown, value, other) in enumerate(
            zip((yoy, earlier, three), strict_parts, loose_parts, strict=True)
        ):
            assert shown == mt.fmt_pct(None if math.isnan(value) else value)
            stale[i] += math.isnan(value) and not math.isnan(other)
    assert all(stale), stale


def test_a_change_series_with_fewer_than_three_changes_has_no_mean(mworld: MacroWorld) -> None:
    values = monthly("2019-01-01", 3)  # two changes only
    text = mt._change_text(values, mworld.view(), "w")
    assert text.startswith(
        "Its change from the previous observation +1.00; mean change over the last 3 "
        "observations n/a;"
    )
    assert "observations +1.00;" in mt._change_text(monthly("2019-01-01", 4), mworld.view(), "w")


def test_the_real_rate_has_its_sign_and_both_inputs(mworld: MacroWorld) -> None:
    view = mworld.view()
    pce = monthly("2019-01-01", 13)  # YoY on 2020-01-01: 112 / 100 - 1 = 12%
    nominal = pd.Series([14.5], index=pd.DatetimeIndex(["2020-03-13"]))
    wide = pd.DataFrame({"DGS10": nominal, "PCEPILFE": pce}).sort_index()
    text = mt._real_rate_item(view, wide).text
    assert text == (
        "10-year real rate (DGS10 minus core PCE inflation YoY): +2.50 percentage points for "
        "2020-03-13 (DGS10 14.50 minus core PCE inflation YoY +12.00% for 2020-01-01)."
    )


def test_a_dashboard_of_exactly_the_real_rate_inputs_has_the_real_rate(mworld: MacroWorld) -> None:
    config = AtlasConfig.model_validate(
        {"agents": {"macro": {"dashboard": {"DGS10": "level", "PCEPILFE": "growth"}}}}
    )
    items = mt.macro_dashboard(mworld.view(config=config))
    assert [e.id for e in items][-1] == f"macro:real_rate_10y:{DAY}"
    assert "percentage points for 2020-03-13" in items[-1].text


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (1000.0, "1,000"),
        (999.96, "1000.0"),
        (100.0, "100.0"),
        (99.996, "100.00"),
        (-1000.0, "-1,000"),
    ],
)
def test_value_formats_switch_at_100_and_1000(value: float, text: str) -> None:
    assert mt.fmt_value(value) == text


def test_ny_dates_are_new_york_dates() -> None:
    # 22:30 New York on 2020-03-15 is already 2020-03-16 in UTC.
    assert mt._ny_date(pd.Timestamp("2020-03-16 02:30", tz="UTC")) == "2020-03-15"


def test_exactly_the_item_limit_is_allowed_and_the_errors_say_what_to_do(
    mworld: MacroWorld,
) -> None:
    view = mworld.view()
    ten = list(view.config.agents.macro.dashboard)[:10]
    assert len(mt.macro_dashboard(view, ten)) == 10
    assert len(mt.cross_asset_moves(view, list(mt.macro_etfs(view))[:10])) == 11
    with pytest.raises(DataError, match=r"^ask for at least one series$"):
        mt.macro_dashboard(view, [])
    with pytest.raises(DataError, match=r"^ask for at least one symbol$"):
        mt.cross_asset_moves(view, [])
    with pytest.raises(DataError, match=r"^lookback_days must be between 1 and 14, got 0$"):
        mt.market_news(view, 0)
    with pytest.raises(DataError, match=r"^horizon_days must be between 1 and 60, got 0$"):
        mt.event_calendar(view, 0)
    # The lowest allowed value, 1, is allowed.
    assert mt.market_news(view, 1)[0].id == f"mnews:{DAY}:1d"
    assert mt.event_calendar(view, 1)[-1].id == f"evt:macro:{DAY}:none:1d"


def test_no_market_news_text_in_full(mworld: MacroWorld) -> None:
    assert mt.market_news(mworld.view(day=date(2020, 1, 6)))[0].text == (
        "Market-wide news (untagged, or tagged SPY, QQQ) known today from the last 3 calendar "
        "days: no market-wide article."
    )


def test_symbols_left_out_are_listed_and_the_rest_still_shown(mworld: MacroWorld) -> None:
    # A blocked symbol asked for by argument is a `DataError`; in the universe it is left out.
    universes = {name: u.model_dump() for name, u in CONFIG.data.universes.items()}
    universes["few"] = {"description": "three", "tickers": ["E01", "FXY", "GLD"]}
    config = AtlasConfig.model_validate(
        {"data": {"universes": universes}, "agents": {"macro": {"etf_universe": "few"}}}
    )
    items = mt.cross_asset_moves(mworld.view(config=config))
    assert [e.id for e in items] == [f"xasset:{DAY}:coverage", f"xasset:GLD:{DAY}"]
    assert items[0].text.endswith(
        "; left out: E01 (no bars), FXY (blocked by a data-quality issue)."
    )
    early = mt.cross_asset_moves(mworld.view(day=date(2020, 1, 2)))
    assert len(early) == 30  # XLC has no bar yet: the 29 others are all shown
    assert "xasset:BIL:2020-01-02" in {e.id for e in early}
    assert early[0].text.endswith("; left out: XLC (no bars).")


def test_vol_at_the_exact_window_and_away_from_the_last_session(mworld: MacroWorld) -> None:
    grid = list(mworld.view().sessions(40))
    closes_ = pd.Series([100.0 * 1.01 ** (i % 7) for i in range(len(grid))], index=grid)

    def manual(end: int) -> float:
        days = grid[end - 21 : end + 1]
        return 100 * float(closes_[days].pct_change().dropna().std(ddof=1)) * math.sqrt(252)

    assert mt._vol(closes_, grid, 21, 21, 252) == pytest.approx(manual(21))  # 22 bars: enough
    end = len(grid) - 6  # an ETF whose last bar is five sessions before the grid's end
    assert mt._vol(closes_, grid, end, 21, 252) == pytest.approx(manual(end))


def event_row(event_type: str, day: date) -> dict[str, Any]:
    return {
        "event_id": f"{event_type}-{day.isoformat()}",
        "event_type": event_type,
        "event_date": day,
        "event_time": pd.Timestamp("2020-03-16 12:30", tz="UTC"),
        "available_at": pd.Timestamp("2020-01-02 15:00", tz="UTC"),
    }


def test_event_texts_today_tomorrow_and_an_unlabelled_type(mworld: MacroWorld) -> None:
    view = mworld.view()
    today = event_row("cpi", AS_OF)
    assert (
        ": ahead (today); scheduled since 2020-01-02."
        in mt._event_item(view, today, past=False).text
    )
    assert ": already happened (today); first known" in mt._event_item(view, today, past=True).text
    tomorrow = event_row("nfp", AS_OF + timedelta(days=1))
    assert ": ahead (in 1 calendar day);" in mt._event_item(view, tomorrow, past=False).text
    other = mt._event_item(view, event_row("gdp", AS_OF), past=False).text
    assert other.startswith("gdp on 2020-03-16 at 08:30 New York: ahead (today)")


@pytest.mark.parametrize(
    ("tool", "function"),
    [
        ("get_macro_dashboard", "macro_dashboard"),
        ("get_market_news", "market_news"),
        ("get_cross_asset_moves", "cross_asset_moves"),
        ("get_event_calendar", "event_calendar"),
    ],
)
def test_each_failing_tool_is_a_gap_item_naming_its_error(
    mworld: MacroWorld, monkeypatch: pytest.MonkeyPatch, tool: str, function: str
) -> None:
    def broken(*a: Any, **k: Any) -> list[Evidence]:
        raise DataError("table unreadable")

    monkeypatch.setattr(mt, function, broken)
    gaps = [e for e in mt.prefetch(mworld.view(), regime()) if e.id.startswith("gap:")]
    assert [(e.id, e.text) for e in gaps] == [
        (f"gap:macro:{DAY}:{tool}", f"{tool} could not gather its data: table unreadable")
    ]


# --- prefetch, justifiers, the tools -----------------------------------------------------------


def test_prefetch_runs_the_five_tools_in_order(mworld: MacroWorld) -> None:
    view = mworld.view()
    items = mt.prefetch(view, regime())
    expected = [
        *mt.regime_evidence(view, regime()),
        *mt.macro_dashboard(view),
        *mt.market_news(view),
        *mt.cross_asset_moves(view),
        *mt.event_calendar(view),
    ]
    assert items == expected


def test_a_failing_tool_becomes_a_gap_item(
    mworld: MacroWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    view = mworld.view()

    def broken(v: Any) -> RegimeState:
        raise DataError("too little history for the regime")

    monkeypatch.setattr(mt, "regime_at", broken)
    items = mt.prefetch(view)
    assert items[0].id == f"gap:macro:{DAY}:get_regime_state"
    assert "too little history" in items[0].text
    assert mt.prefetch(view, error="regime failed earlier")[0].text.endswith(
        "regime failed earlier"
    )

    def no_news(*a: Any, **k: Any) -> list[Evidence]:
        raise DataError("news table unreadable")

    monkeypatch.setattr(mt, "market_news", no_news)
    ids = [e.id for e in mt.prefetch(view, regime())]
    assert f"gap:macro:{DAY}:get_market_news" in ids
    with pytest.raises(ConfigError):
        mt.prefetch(view, regime(date(2020, 3, 13)))


def test_justifiers_exclude_the_regime_gaps_and_coverage(mworld: MacroWorld) -> None:
    items = mt.prefetch(mworld.view(), regime())
    ids = mt.justifiers(items)
    assert f"regime:{DAY}:market" not in ids
    assert f"xasset:{DAY}:coverage" not in ids and f"mnews:{DAY}:3d" not in ids
    assert f"evt:macro:{DAY}:none:14d" not in ids
    assert {
        "news:m1",
        f"macro:DGS10:{DAY}",
        f"xasset:SPY:{DAY}",
        "evt:macro:fomc-2020-03-15",
    } <= ids
    assert f"macro:real_rate_10y:{DAY}" in ids
    gap = mt.gap_item(mworld.view(), "get_market_news", DataError("x"))
    assert gap.id not in mt.justifiers([gap])


def test_the_five_tools(mworld: MacroWorld) -> None:
    assert [t.name for t in mt.MACRO_TOOLS] == [
        "get_regime_state",
        "get_macro_dashboard",
        "get_market_news",
        "get_cross_asset_moves",
        "get_event_calendar",
    ]
    assert all(t.version == 1 for t in mt.MACRO_TOOLS)
    assert mt.RegimeArgs.model_validate({}) == mt.RegimeArgs()
    assert mt.DashboardArgs.model_validate({"series": ["DGS2"]}).series == ("DGS2",)
    assert mt.NewsArgs().lookback_days is None
    assert mt.CrossAssetArgs.model_validate({"symbols": ["spy"]}).symbols == ("spy",)
    assert mt.CalendarArgs.model_validate({"horizon_days": 30}).horizon_days == 30
    for model, bad in (
        (mt.RegimeArgs, {"x": 1}),
        (mt.NewsArgs, {"lookback_days": 0}),
        (mt.CalendarArgs, {"horizon_days": 0}),
        (mt.DashboardArgs, {"series": "DGS2"}),
    ):
        with pytest.raises(ValueError):
            model.model_validate(bad)
