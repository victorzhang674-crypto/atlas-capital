"""The macro economist's tools (Stage 33): `get_regime_state`, `get_macro_dashboard`,
`get_market_news`, `get_cross_asset_moves` and `get_event_calendar` (`MACRO_TOOLS`, the
brief's order), `prefetch` and `justifiers`. The economist interprets what these return; every
number comes through the context's `DataView` (point in time) or the Stage 21 regime, and every
statistic is computed here, never by the model.

Evidence, with stable ids (`<day>` is the decision day):

- `regime:<day>:market`: the fund's market regime (Stage 21 `RegimeState`; Stage 30's
  `regime_item`, the same text in every agent), given by the caller (`inputs["regime"]`, the
  fund graph's `FundState.regime`) or computed with `regime_at` from the view;
- `macro:<SERIES>:<day>`: one series of the dashboard (`agents.macro.dashboard`), by kind:
  `level` (the latest value, its change since `change_months` earlier, the z-score of the
  level), `growth` (the index level, YoY %, 3-month annualised %, the YoY a year earlier, the
  z-score of the YoY), `change` (the latest period change, the mean of the last three, the
  z-score of the period change); each with its observation date and when that value was first
  published (and revised, if it was). Units are FRED's (the catalog's description says which);
  transforms and z-scores are Stage 10's (`data.macro`: `zscore_window_years`,
  `zscore_min_years`, `transform_lag_tolerance_days`). A series asked for by argument but not
  in the dashboard is shown as a level;
- `macro:real_rate_10y:<day>`: the 10-year Treasury yield minus core PCE inflation YoY (Stage
  10's `real_rate`), percentage points (with the default dashboard);
- `news:<article_id>`: a market-wide article (untagged, or tagged with a `data.news` market
  ETF; Stage 11's `to_evidence`, the same id and text everywhere) and `mnews:<day>:<N>d`: how
  many the last N calendar days hold and how many are shown;
- `xasset:<SYM>:<day>`: one ETF's simple total returns (adjusted closes) over
  `cross_asset_windows` sessions to its last known bar and its `vol_window`-session realised
  volatility, annualised; `xasset:<day>:coverage`: the symbols asked for that show nothing
  (blocked by a data-quality issue, or no bars);
- `evt:macro:<event_id>`: a macro event (FOMC decision, CPI or payrolls release) ahead within
  the horizon, or one that happened in the last `recent_event_days`;
  `evt:macro:<day>:none:<N>d` when none is ahead within N days;
- `gap:macro:<day>:<tool>`: what a tool could not gather, and why (`prefetch`).

Computed items are timed one microsecond before the decision cutoff (Stage 29's convention);
articles carry their own publish time. Dates in texts are New York dates; observation dates are
FRED's (a monthly value is dated the first of its month). A value that cannot be computed reads
"n/a", never a guess. Settings: `agents.macro` (`config/fund.yaml`).
"""

import math
from collections.abc import Sequence
from datetime import timedelta
from typing import Annotated, Final

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field

from atlas.agents.base import AgentContext
from atlas.agents.tools.registry import Tool
from atlas.agents.tools.technical_tools import given_regime, regime_item
from atlas.core.config import DashboardKind, MacroEconomistConfig
from atlas.core.errors import ConfigError, DataError
from atlas.core.types.instruments import normalize_symbol
from atlas.core.types.research import Evidence
from atlas.data.macro.transforms import (
    annualized_3m_pct,
    months_ago,
    real_rate,
    yoy_pct,
    zscore,
)
from atlas.data.view import DataView
from atlas.quant.regime import RegimeState, regime_at

EPSILON: Final = timedelta(microseconds=1)
"""Computed items are timed this long before the decision cutoff."""

NA: Final = "n/a"

SUBJECT: Final = "macro"
"""The subject of the `gap:` items (`gap:macro:<day>:<tool>`)."""

REAL_RATE: Final = "real_rate_10y"
"""The token of the real-rate item (`macro:real_rate_10y:<day>`)."""

REAL_RATE_INPUTS: Final = ("DGS10", "PCEPILFE")
"""The nominal 10-year yield and the core PCE price index behind the real rate."""

NEW_YORK: Final = "America/New_York"

REGIME_ERROR: Final = "regime_error"
"""`AgentContext.inputs` key of the reason the regime could not be computed earlier in the run
(the economist computes it once; `get_regime_state` then reports that error, never a second
15-second attempt)."""

JUSTIFIER_PREFIXES: Final = ("news:", "macro:", "xasset:", "evt:macro:")
"""The evidence that may justify a risk appetite above the stress cap (`justifiers`): market
news, the dashboard, cross-asset moves and macro events; never the regime item itself, a
`gap:` item or a coverage or none item."""

EVENT_LABELS: Final = {
    "fomc": "FOMC policy decision",
    "cpi": "CPI release (BLS)",
    "nfp": "Employment Situation release (BLS payrolls and unemployment)",
}
"""How each macro event type is named in the texts (another type is written as it is)."""


# --- formatting -------------------------------------------------------------------------------


def _finite(x: float | None) -> bool:
    return x is not None and math.isfinite(x)


def fmt_value(x: float | None, *, sign: bool = False) -> str:
    """A value in its series' own units: thousands separators and no decimals from 1,000 up,
    one decimal from 100, two below; `sign` writes a + on a positive number; `n/a` when not
    finite."""
    if x is None or not math.isfinite(x):
        return NA
    plus = "+" if sign else ""
    size = abs(x)
    if size >= 1000:
        return f"{x:{plus},.0f}"
    if size >= 100:
        return f"{x:{plus}.1f}"
    return f"{x:{plus}.2f}"


def fmt_pct(x: float | None) -> str:
    """A percent value (3.0 = 3%) with a sign and two decimals (`+3.00%`); `n/a` when not
    finite."""
    return f"{x:+.2f}%" if _finite(x) else NA


def fmt_z(x: float | None) -> str:
    """A z-score with a sign and two decimals; `n/a` when not finite."""
    return f"{x:+.2f}" if _finite(x) else NA


# --- helpers ----------------------------------------------------------------------------------


def _settings(view: DataView) -> MacroEconomistConfig:
    return view.config.agents.macro


def _computed(view: DataView, evidence_id: str, text: str) -> Evidence:
    return Evidence(id=evidence_id, source="atlas", as_of=view.as_of.cutoff - EPSILON, text=text)


def _last(series: pd.Series) -> float | None:
    """The last finite value of `series`, `None` without one."""
    values = series.to_numpy(dtype="float64")
    finite = values[np.isfinite(values)]
    return float(finite[-1]) if len(finite) else None


def _ny_date(stamp: pd.Timestamp) -> str:
    return pd.Timestamp(stamp).tz_convert(NEW_YORK).date().isoformat()


def gap_item(view: DataView, tool: str, error: Exception) -> Evidence:
    """The `gap:macro:<day>:<tool>` item: `tool` could not gather its evidence, and why."""
    return _computed(
        view,
        f"gap:{SUBJECT}:{view.day.isoformat()}:{tool}",
        f"{tool} could not gather its data: {error}",
    )


# --- get_regime_state -------------------------------------------------------------------------


def regime_evidence(view: DataView, regime: RegimeState | None = None) -> list[Evidence]:
    """The `regime:<day>:market` item of `regime` (Stage 30's `regime_item`; `ConfigError`
    for a regime of another day), computed with `regime_at(view)` when `None` (its
    `DataError` passes)."""
    state = regime if regime is not None else regime_at(view)
    return [regime_item(view, state)]


# --- get_macro_dashboard ----------------------------------------------------------------------


def dashboard_span(view: DataView) -> timedelta:
    """How far back the dashboard reads: the z-score window plus one year (a YoY needs the
    year before) and a month of slack, in calendar days."""
    years = view.config.data.macro.zscore_window_years + 1
    return timedelta(days=math.ceil(365.25 * years) + 31)


def _series_ids(view: DataView, series: Sequence[str] | None) -> list[str]:
    settings = _settings(view)
    catalog = view.macro_catalog()
    if series is None:
        ids = list(settings.dashboard)
        unknown = [s for s in ids if s not in catalog]
        if unknown:
            raise ConfigError(f"agents.macro.dashboard names series not in the catalog: {unknown}")
        return ids
    ids = list(dict.fromkeys(s.strip().upper() for s in series))
    if not ids:
        raise DataError("ask for at least one series")
    if len(ids) > settings.max_tool_items:
        raise DataError(f"ask for at most {settings.max_tool_items} series at once")
    unknown = [s for s in ids if s not in catalog]
    if unknown:
        raise DataError(f"not in the macro series catalog: {unknown}")
    return ids


def _published(vintages: pd.DataFrame, series_id: str, obs: pd.Timestamp) -> str:
    """When the value of `series_id` for `obs` was first published, and revised if its latest
    known vintage is a later one (New York dates; from the vintages known at the cutoff)."""
    rows = vintages.loc[
        (vintages["series_id"] == series_id) & (pd.to_datetime(vintages["obs_date"]) == obs)
    ]
    first = _ny_date(rows["available_at"].min())
    latest = _ny_date(rows["available_at"].max())
    return f"first published {first}" + (f", revised {latest}" if latest != first else "")


def _months(n: int) -> str:
    return f"{n} month" if n == 1 else f"{n} months"


def _z(series: pd.Series, view: DataView) -> str:
    clean = series.dropna()
    return fmt_z(_last(zscore(clean, view.config.data.macro).iloc[-1:]) if len(clean) else None)


def _level_text(values: pd.Series, view: DataView, window: str) -> str:
    macro = view.config.data.macro
    last = float(values.iloc[-1])
    parts = []
    for months in _settings(view).change_months:
        old = _last(months_ago(values, months, macro).iloc[-1:])
        if old is None:
            parts.append(f"since {_months(months)} earlier {NA}")
        else:
            parts.append(
                f"since {_months(months)} earlier {fmt_value(last - old, sign=True)} "
                f"(from {fmt_value(old)})"
            )
    return f"Change {'; '.join(parts)}. Z-score of the level against {window}: {_z(values, view)}."


def _growth_text(values: pd.Series, view: DataView, window: str) -> str:
    macro = view.config.data.macro
    growth = yoy_pct(values, macro)
    known = growth.dropna()
    earlier = _last(months_ago(known, 12, macro).iloc[-1:]) if len(known) else None
    three = _last(annualized_3m_pct(values, macro).iloc[-1:])
    return (
        f"YoY {fmt_pct(_last(growth.iloc[-1:]))}; 3-month annualised {fmt_pct(three)}; "
        f"YoY 12 months earlier {fmt_pct(earlier)}; z-score of the YoY against {window}: "
        f"{_z(growth, view)}."
    )


def _change_text(values: pd.Series, view: DataView, window: str) -> str:
    diffs = values.diff()
    recent = diffs.dropna().tail(3)
    mean = float(recent.mean()) if len(recent) == 3 else None
    return (
        f"Its change from the previous observation {fmt_value(_last(diffs.iloc[-1:]), sign=True)}; "
        f"mean change over the last 3 observations {fmt_value(mean, sign=True)}; z-score of the "
        f"change against {window}: {_z(diffs, view)}."
    )


_KIND_TEXT = {"level": _level_text, "growth": _growth_text, "change": _change_text}


def _series_item(
    view: DataView,
    series_id: str,
    kind: DashboardKind,
    wide: pd.DataFrame,
    vintages: pd.DataFrame,
) -> Evidence:
    description = view.macro_catalog().get(series_id).description
    evidence_id = f"macro:{series_id}:{view.day.isoformat()}"
    head = f"{series_id} ({description})"
    if series_id not in wide.columns:
        return _computed(
            view, evidence_id, f"{head}: left out, a critical data-quality issue blocks it today."
        )
    values = wide[series_id].dropna()
    if values.empty:
        since = (view.day - dashboard_span(view)).isoformat()
        return _computed(
            view, evidence_id, f"{head}: no value known for observations dated since {since}."
        )
    obs = values.index[-1]
    window = f"the trailing {view.config.data.macro.zscore_window_years} years"
    text = (
        f"{head}: {fmt_value(float(values.iloc[-1]))} for {obs.date().isoformat()} "
        f"({_published(vintages, series_id, obs)}). {_KIND_TEXT[kind](values, view, window)}"
    )
    return _computed(view, evidence_id, text)


def _real_rate_item(view: DataView, wide: pd.DataFrame) -> Evidence:
    evidence_id = f"macro:{REAL_RATE}:{view.day.isoformat()}"
    nominal_id, prices_id = REAL_RATE_INPUTS
    label = "10-year real rate (DGS10 minus core PCE inflation YoY)"
    if not set(REAL_RATE_INPUTS) <= set(wide.columns):
        return _computed(view, evidence_id, f"{label}: {NA}, an input is blocked today.")
    nominal = wide[nominal_id].dropna()
    inflation = yoy_pct(wide[prices_id].dropna(), view.config.data.macro).dropna()
    if nominal.empty or inflation.empty:
        return _computed(view, evidence_id, f"{label}: {NA}, an input has no value.")
    rate = real_rate(nominal, inflation)
    pce_obs = inflation.index[inflation.index <= nominal.index[-1]]
    text = (
        f"{label}: {fmt_value(_last(rate.iloc[-1:]), sign=True)} percentage points for "
        f"{nominal.index[-1].date().isoformat()} (DGS10 {fmt_value(float(nominal.iloc[-1]))} "
        f"minus core PCE inflation YoY {fmt_pct(float(inflation.loc[pce_obs[-1]]))} for "
        f"{pce_obs[-1].date().isoformat()})."
    )
    return _computed(view, evidence_id, text)


def macro_dashboard(view: DataView, series: Sequence[str] | None = None) -> list[Evidence]:
    """`macro:<SERIES>:<day>` items of `series` (default: `agents.macro.dashboard`, in its
    order, then the real-rate item); at most `max_tool_items` series by argument. A series not
    in the catalog, or too many, is a `DataError`; a default dashboard naming a series outside
    the catalog a `ConfigError`."""
    ids = _series_ids(view, series)
    span = dashboard_span(view)
    wide = view.macro(ids, span)
    vintages = view.macro_vintages(ids, span)
    kinds = _settings(view).dashboard
    items = [_series_item(view, s, kinds.get(s, "level"), wide, vintages) for s in ids]
    if series is None and set(REAL_RATE_INPUTS) <= set(ids):
        items.append(_real_rate_item(view, wide))
    return items


# --- get_market_news --------------------------------------------------------------------------


def _bounded(name: str, value: int | None, default: int, high: int) -> int:
    chosen = default if value is None else value
    if not 1 <= chosen <= high:
        raise DataError(f"{name} must be between 1 and {high}, got {chosen}")
    return chosen


def _plural(n: int, noun: str) -> str:
    return f"{n} {noun}" if n == 1 else f"{n} {noun}s"


def market_news(view: DataView, lookback_days: int | None = None) -> list[Evidence]:
    """The `mnews:<day>:<N>d` coverage item, then the market-wide articles of the last
    `lookback_days` calendar days (default `news_lookback_days`, at most
    `max_news_lookback_days`; else `DataError`), newest first, at most `news_limit`."""
    settings = _settings(view)
    days = _bounded(
        "lookback_days", lookback_days, settings.news_lookback_days, settings.max_news_lookback_days
    )
    found = view.market_news(days, settings.news_limit + 1)
    shown = found[: settings.news_limit]
    tags = ", ".join(view.config.data.news.market_symbols)
    if not shown:
        summary = "no market-wide article"
    elif len(found) > len(shown):
        summary = f"the newest {len(shown)} shown, more exist"
    else:
        summary = f"{_plural(len(shown), 'article')}, newest first"
    text = (
        f"Market-wide news (untagged, or tagged {tags}) known today from the last "
        f"{_plural(days, 'calendar day')}: {summary}."
    )
    coverage = _computed(view, f"mnews:{view.day.isoformat()}:{days}d", text)
    return [coverage, *shown]


# --- get_cross_asset_moves --------------------------------------------------------------------


def macro_etfs(view: DataView) -> tuple[str, ...]:
    """The ETFs of `agents.macro.etf_universe`, in config order. `AtlasConfig` checks the
    name when it loads (audit A6); a config built without validation that names an unknown or
    index universe is a `ConfigError` here."""
    name = _settings(view).etf_universe
    universe = view.config.data.universes.get(name)
    if universe is None or not universe.tickers:
        raise ConfigError(f"agents.macro.etf_universe {name!r} lists no ETFs")
    return universe.tickers


def _symbols(view: DataView, symbols: Sequence[str] | None) -> list[str]:
    settings = _settings(view)
    if symbols is None:
        return list(macro_etfs(view))
    wanted = list(dict.fromkeys(normalize_symbol(s) for s in symbols))
    if not wanted:
        raise DataError("ask for at least one symbol")
    if len(wanted) > settings.max_tool_items:
        raise DataError(f"ask for at most {settings.max_tool_items} symbols at once")
    for symbol in wanted:
        view.instrument(symbol)  # DataError for a symbol the reference data does not know
    return wanted


def _window_return(closes: pd.Series, grid: list, position: int, k: int) -> float | None:
    base = position - k
    if base < 0 or grid[base] not in closes.index:
        return None
    return 100.0 * (float(closes.iloc[-1]) / float(closes[grid[base]]) - 1.0)


def _vol(closes: pd.Series, grid: list, position: int, window: int, per_year: int) -> float | None:
    if position - window < 0:
        return None
    days = grid[position - window : position + 1]
    if any(d not in closes.index for d in days):
        return None
    daily = closes[days].pct_change().dropna()
    return 100.0 * float(daily.std(ddof=1)) * math.sqrt(per_year)


def _move_text(view: DataView, symbol: str, closes: pd.Series, grid: list) -> str:
    settings = _settings(view)
    last = closes.index[-1]
    position = grid.index(last)
    parts = [
        f"{k} sessions {fmt_pct(_window_return(closes, grid, position, k))}"
        for k in settings.cross_asset_windows
    ]
    vol = _vol(
        closes, grid, position, settings.vol_window, view.config.quant.features.sessions_per_year
    )
    vol_text = NA if vol is None else f"{vol:.2f}%"
    return (
        f"{symbol}: total return over {', '.join(parts)} to its bar of {last.isoformat()} "
        f"(adjusted close {fmt_value(float(closes.iloc[-1]))}); {settings.vol_window}-session "
        f"realised volatility {vol_text} annualised."
    )


def cross_asset_moves(view: DataView, symbols: Sequence[str] | None = None) -> list[Evidence]:
    """The `xasset:<day>:coverage` item, then one `xasset:<SYM>:<day>` item per symbol with
    bars (default: the `etf_universe` ETFs; at most `max_tool_items` by argument, each known to
    the reference data, else `DataError`)."""
    settings = _settings(view)
    wanted = _symbols(view, symbols)
    lookback = max(max(settings.cross_asset_windows), settings.vol_window) + 1
    grid = list(view.sessions(lookback))
    bars = view.prices(wanted, lookback)
    blocked = view.blocked
    day = view.day.isoformat()
    items, missing = [], []
    for symbol in wanted:
        if symbol in blocked:
            missing.append(f"{symbol} (blocked by a data-quality issue)")
            continue
        own = bars[bars["symbol"] == symbol]
        if own.empty:
            missing.append(f"{symbol} (no bars)")
            continue
        closes = pd.Series(own["adj_close"].to_numpy(dtype="float64"), index=list(own["date"]))
        items.append(
            _computed(view, f"xasset:{symbol}:{day}", _move_text(view, symbol, closes, grid))
        )
    left = f"; left out: {', '.join(missing)}" if missing else "; none left out"
    windows = ", ".join(map(str, settings.cross_asset_windows))
    text = (
        f"Cross-asset moves: {len(items)} of {_plural(len(wanted), 'symbol')} shown, simple "
        f"total returns from adjusted closes over {windows} sessions{left}."
    )
    return [_computed(view, f"xasset:{day}:coverage", text), *items]


# --- get_event_calendar -----------------------------------------------------------------------


def _clock(stamp: pd.Timestamp | None) -> str:
    if stamp is None or pd.isna(stamp):
        return "time not known"
    return f"{pd.Timestamp(stamp).tz_convert(NEW_YORK):%H:%M} New York"


def _event_item(view: DataView, row: dict, *, past: bool) -> Evidence:
    label = EVENT_LABELS.get(str(row["event_type"]), str(row["event_type"]))
    day = row["event_date"]
    when = f"{day.isoformat()} at {_clock(row['event_time'])}"
    distance = abs((day - view.day).days)
    known = pd.Timestamp(row["available_at"]).tz_convert(NEW_YORK)
    if past:
        status = "already happened"
        ago = "today" if distance == 0 else f"{_plural(distance, 'calendar day')} ago"
        text = f"{label} on {when}: {status} ({ago}); first known {known:%Y-%m-%d %H:%M} New York."
    else:
        ahead = "today" if distance == 0 else f"in {_plural(distance, 'calendar day')}"
        text = f"{label} on {when}: ahead ({ahead}); scheduled since {known:%Y-%m-%d}."
    return _computed(view, f"evt:macro:{row['event_id']}", text)


def event_calendar(view: DataView, horizon_days: int | None = None) -> list[Evidence]:
    """`evt:macro:<event_id>` items: the macro events of the last `recent_event_days` that
    already happened (newest first), then those ahead within `horizon_days` calendar days
    (default `events_horizon_days`, at most `max_events_horizon_days`; else `DataError`), or the
    `evt:macro:<day>:none:<N>d` item when none is ahead."""
    settings = _settings(view)
    days = _bounded(
        "horizon_days", horizon_days, settings.events_horizon_days, settings.max_events_horizon_days
    )
    past = view.past_macro_events(settings.recent_event_days)
    ahead = view.events([], days)
    ahead = ahead[ahead["symbol"].isna()]
    items = [_event_item(view, row, past=True) for row in past.to_dict("records")]
    items += [_event_item(view, row, past=False) for row in ahead.to_dict("records")]
    if ahead.empty:
        end = (view.day + timedelta(days=days)).isoformat()
        text = (
            f"No FOMC decision, CPI or payrolls release is known for the next "
            f"{_plural(days, 'calendar day')} (to {end})."
        )
        items.append(_computed(view, f"evt:macro:{view.day.isoformat()}:none:{days}d", text))
    return items


# --- prefetch and the tools -------------------------------------------------------------------


def prefetch(
    view: DataView, regime: RegimeState | None = None, error: str | None = None
) -> list[Evidence]:
    """All five tools' evidence at their defaults, in brief order. The regime is `regime`, else
    (without an `error` from an earlier attempt) computed; each tool's `DataError` (or the
    earlier `error`) becomes a `gap:` item, so a run always has evidence. A regime of another
    day is a `ConfigError` (the caller's mistake)."""
    items: list[Evidence] = []
    try:
        if regime is None and error is not None:
            raise DataError(error)
        items += regime_evidence(view, regime)
    except DataError as exc:
        items.append(gap_item(view, "get_regime_state", exc))
    for tool, build in (
        ("get_macro_dashboard", macro_dashboard),
        ("get_market_news", market_news),
        ("get_cross_asset_moves", cross_asset_moves),
        ("get_event_calendar", event_calendar),
    ):
        try:
            items += build(view)
        except DataError as exc:
            items.append(gap_item(view, tool, exc))
    return items


def _is_summary(evidence_id: str) -> bool:
    return evidence_id.endswith(":coverage") or ":none:" in evidence_id


def justifiers(items: Sequence[Evidence]) -> frozenset[str]:
    """The ids among `items` (a prefetch) that may justify a risk appetite above the stress cap:
    articles, dashboard series, ETF moves and macro events (`JUSTIFIER_PREFIXES`), without the
    coverage and none items."""
    return frozenset(
        e.id for e in items if e.id.startswith(JUSTIFIER_PREFIXES) and not _is_summary(e.id)
    )


_FROZEN = ConfigDict(extra="forbid", frozen=True)


class RegimeArgs(BaseModel):
    """`get_regime_state` takes no arguments."""

    model_config = _FROZEN


class DashboardArgs(BaseModel):
    """`get_macro_dashboard`: optional FRED series ids (default: the configured dashboard)."""

    model_config = _FROZEN

    series: (
        Annotated[
            tuple[Annotated[str, Field(min_length=1, max_length=40)], ...],
            Field(description="FRED series ids, for example DGS10; omit for the dashboard"),
        ]
        | None
    ) = None


class NewsArgs(BaseModel):
    """`get_market_news`: optional lookback in calendar days."""

    model_config = _FROZEN

    lookback_days: Annotated[int, Field(ge=1, description="Calendar days back")] | None = None


class CrossAssetArgs(BaseModel):
    """`get_cross_asset_moves`: optional ticker symbols (default: the macro ETFs)."""

    model_config = _FROZEN

    symbols: (
        Annotated[
            tuple[Annotated[str, Field(min_length=1, max_length=20)], ...],
            Field(description="Ticker symbols, for example TLT; omit for the macro ETFs"),
        ]
        | None
    ) = None


class CalendarArgs(BaseModel):
    """`get_event_calendar`: optional horizon in calendar days."""

    model_config = _FROZEN

    horizon_days: Annotated[int, Field(ge=1, description="Calendar days ahead")] | None = None


def _regime_tool(ctx: AgentContext, _args: RegimeArgs) -> list[Evidence]:
    regime = given_regime(ctx)
    error = ctx.inputs.get(REGIME_ERROR)
    if regime is None and error is not None:
        raise DataError(str(error))
    return regime_evidence(ctx.view, regime)


GET_REGIME_STATE = Tool(
    name="get_regime_state",
    description=(
        "The fund's market regime today: volatility and trend regimes, HMM state, macro "
        "quadrant, stress flag and risk scalar, with the components behind them."
    ),
    args=RegimeArgs,
    fn=_regime_tool,
)
GET_MACRO_DASHBOARD = Tool(
    name="get_macro_dashboard",
    description=(
        "Key FRED series known today (rates, curve, inflation, labour, activity, credit, "
        "volatility, dollar, liquidity) with their changes, growth rates and z-scores, and the "
        "10-year real rate; or the series asked for."
    ),
    args=DashboardArgs,
    fn=lambda ctx, args: macro_dashboard(ctx.view, args.series),
)
GET_MARKET_NEWS = Tool(
    name="get_market_news",
    description="Market-wide headlines known today, newest first, over the last few days.",
    args=NewsArgs,
    fn=lambda ctx, args: market_news(ctx.view, args.lookback_days),
)
GET_CROSS_ASSET_MOVES = Tool(
    name="get_cross_asset_moves",
    description=(
        "Total returns over about 1 week, 1 month and 3 months and realised volatility of the "
        "macro ETFs (equity regions and sectors, Treasuries, credit, commodities, currencies), "
        "or of the symbols asked for."
    ),
    args=CrossAssetArgs,
    fn=lambda ctx, args: cross_asset_moves(ctx.view, args.symbols),
)
GET_EVENT_CALENDAR = Tool(
    name="get_event_calendar",
    description=(
        "Macro events (FOMC decisions, CPI and payrolls releases) of the last days and those "
        "ahead, by default the next 2 weeks."
    ),
    args=CalendarArgs,
    fn=lambda ctx, args: event_calendar(ctx.view, args.horizon_days),
)

MACRO_TOOLS = (
    GET_REGIME_STATE,
    GET_MACRO_DASHBOARD,
    GET_MARKET_NEWS,
    GET_CROSS_ASSET_MOVES,
    GET_EVENT_CALENDAR,
)
"""The macro economist's tools, in brief order."""


__all__ = [
    "EPSILON",
    "EVENT_LABELS",
    "GET_CROSS_ASSET_MOVES",
    "GET_EVENT_CALENDAR",
    "GET_MACRO_DASHBOARD",
    "GET_MARKET_NEWS",
    "GET_REGIME_STATE",
    "JUSTIFIER_PREFIXES",
    "MACRO_TOOLS",
    "REAL_RATE",
    "REGIME_ERROR",
    "CalendarArgs",
    "CrossAssetArgs",
    "DashboardArgs",
    "NewsArgs",
    "RegimeArgs",
    "cross_asset_moves",
    "dashboard_span",
    "event_calendar",
    "fmt_pct",
    "fmt_value",
    "fmt_z",
    "gap_item",
    "justifiers",
    "macro_dashboard",
    "macro_etfs",
    "market_news",
    "prefetch",
    "regime_evidence",
]
