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
