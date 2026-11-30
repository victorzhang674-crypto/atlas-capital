"""The macro economist's tools (Stage 33): `get_regime_state`, `get_macro_dashboard`,
`get_market_news`, `get_cross_asset_moves` and `get_event_calendar` (`MACRO_TOOLS`, the
brief's order), `prefetch` and `justifiers`. The economist interprets what these return; every
number comes through the context's `DataView` (point in time) or the Stage 21 regime, and every
statistic is computed here, never by the model.

Evidence, with stable ids:

- `regime:<day>:market`: the fund's market regime (Stage 21 `RegimeState`; Stage 30's
  `regime_item`, the same text in every agent), given by the caller (`inputs["regime"]`, the
  fund graph's `FundState.regime`) or computed with `regime_at` from the view;
- `macro:<SERIES>:<day>`: one series of the dashboard (`agents.macro.dashboard`), by kind:
  `level` (the latest value, its change since `change_months` earlier, the z-score of the
  level), `growth` (the index level, YoY %, 3-month annualised %, the YoY a year earlier, the
  z-score of the YoY), `change` (the latest period change, the mean of the last three, the
  z-score of the period change); each with the observation date, when that value was first
  published and how many later revisions are known. Units are FRED's (the catalog's
  description says which); transforms and z-scores are Stage 10's (`data.macro`:
  `zscore_window_years`, `zscore_min_years`, `transform_lag_tolerance_days`);
- `macro:real_rate_10y:<day>`: the 10-year Treasury yield minus core PCE inflation YoY (Stage
  10's `real_rate`), percentage points;
- `mnews:<day>:<N>d`: how many market-wide articles (untagged or tagged with a
  `data.news.market_symbols` ETF) the last N calendar days hold, and the shown ones'
  `news:<article_id>` items (Stage 11's `to_evidence`: the same id and text everywhere);
- `xasset:<SYM>:<day>`: one symbol's simple total returns (adjusted closes) over
  `cross_asset_windows` sessions to its last known bar, and its `vol_window`-session realised
  volatility, annualised;
- `evt:macro:<event_id>`: a macro event (FOMC decision, CPI or payrolls release) ahead within
  the horizon, or one that took place in the last `recent_event_days`; `evt:macro:<day>:none:<N>d`
  when none is ahead within N days;
- `gap:<SERIES | SYM | macro>:<day>:<tool>`: what could not be gathered, and why.

Computed items are timed one microsecond before the decision cutoff (Stage 29's convention);
articles carry their own publish time. Dates in texts are New York dates; observation dates
are FRED's (a monthly value is dated the first of its month). Settings: `agents.macro`
(`config/fund.yaml`). A value that cannot be computed reads "n/a", never a guess.
"""

import math
import re
from collections.abc import Callable, Sequence
from datetime import date, timedelta
from typing import Annotated

import numpy as np
import pandas as pd
from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from atlas.agents.tools.fundamental_tools import gap_item
from atlas.agents.tools.registry import Tool
from atlas.agents.tools.technical_tools import given_regime, regime_item
from atlas.core.config import MacroEconomistConfig
from atlas.core.errors import DataError
from atlas.core.types.instruments import normalize_symbol
from atlas.core.types.research import Evidence
from atlas.data.macro.transforms import annualized_3m_pct, months_ago, real_rate, yoy_pct, zscore
from atlas.data.news import to_evidence
from atlas.data.view import DataView
from atlas.quant.regime import RegimeState, regime_at

EPSILON = timedelta(microseconds=1)
"""Computed items are timed this long before the decision cutoff."""

NA = "n/a"

MACRO = "macro"
"""The subject of the `gap:` items that name no series or symbol."""

REAL_RATE = "real_rate_10y"
"""The token of the real-rate item (`macro:real_rate_10y:<day>`)."""

REAL_RATE_INPUTS = ("DGS10", "PCEPILFE")
"""The nominal 10-year yield and the core PCE price index behind the real rate."""

JUSTIFIER_PREFIXES = ("news:", "macro:", "xasset:", "evt:macro:")
"""The evidence that may justify a risk appetite above the cap under stress (module
docstring): market news, the dashboard, cross-asset moves and macro events; never the regime
item itself, a `gap:` item or a coverage or none item."""

EVENT_LABELS = {
    "fomc": "FOMC policy decision",
    "cpi": "CPI release (BLS)",
    "nfp": "Employment Situation release (BLS payrolls and unemployment)",
}
"""How each macro event type is named in the texts (another type is written as it is)."""

_NONE_RE = re.compile(r":none:\d+d$")


# --- formatting -------------------------------------------------------------------------------


def _finite(x: float | None) -> bool:
    return x is not None and math.isfinite(x)


def fmt_value(x: float | None, *, sign: bool = False) -> str:
    """A value in its series' own units: thousands separators and no decimals from 1,000 up,
    one decimal from 100, two below; `sign` writes a + on a positive change; `n/a` when not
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
    return f"{x:+.2f}%" if x is not None and math.isfinite(x) else NA


def fmt_z(x: float | None) -> str:
    """A z-score with a sign and two decimals; `n/a` when not finite."""
    return f"{x:+.2f}" if x is not None and math.isfinite(x) else NA


# --- helpers ----------------------------------------------------------------------------------


def _settings(view: DataView) -> MacroEconomistConfig:
    return view.config.agents.macro


def _computed(view: DataView, evidence_id: str, text: str) -> Evidence:
    return Evidence(id=evidence_id, source="atlas", as_of=view.as_of.cutoff - EPSILON, text=text)


def _count(n: int, noun: str) -> str:
    return f"{n} {noun}" if n == 1 else f"{n} {noun}s"


def _last(series: pd.Series) -> float | None:
    """The last finite value of `series`, `None` without one."""
    clean = series[np.isfinite(series.to_numpy(dtype="float64"))]
    return float(clean.iloc[-1]) if len(clean) else None


def _ny(stamp: object) -> pd.Timestamp:
    return pd.Timestamp(stamp).tz_convert(MARKET_TZ)


# --- get_regime_state -------------------------------------------------------------------------


def regime_evidence(
    view: DataView, regime: RegimeState | None = None, error: str | None = None
) -> list[Evidence]:
    """The `regime:<day>:market` item of `regime` (Stage 30's `regime_item`); with no regime
    but an `error` (the regime could not be computed earlier in the run), that `DataError`;
    with neither, the regime computed with `regime_at(view)` (its `DataError` passes)."""
    if regime is not None:
        return [regime_item(view, regime)]
    if error is not None:
        raise DataError(error)
    return [regime_item(view, regime_at(view))]


# --- get_macro_dashboard ----------------------------------------------------------------------


def dashboard_span(view: DataView) -> timedelta:
    """How far back the dashboard reads: the z-score window plus one year (a YoY needs the
    year before) and a month of slack, in calendar days."""
    years = view.config.data.macro.zscore_window_years + 1
    return timedelta(days=math.ceil(365.25 * years) + 31)


def _published(vintages: pd.DataFrame, series_id: str, obs: pd.Timestamp) -> str:
    """When the observation `obs` of `series_id` was first published, and its latest revision
    if any, as New York dates (from the vintages known at the cutoff)."""
    rows = vintages.loc[
        (vintages["series_id"] == series_id)
        & (pd.to_datetime(vintages["obs_date"]) == obs)
    ]
    if rows.empty:  # pragma: no cover - a value always comes from a known vintage
        return "publication date unknown"
    first, latest = _ny(rows["available_at"].min()).date(), _ny(rows["available_at"].max()).date()
    text = f"first published {first.isoformat()}"
    if latest != first:
        text += f", latest revision published {latest.isoformat()}"
    return text


def _changes(values: pd.Series, view: DataView) -> str:
    macro = view.config.data.macro
    last = float(values.iloc[-1])
    parts = []
    for months in _settings(view).change_months:
        before = _last(months_ago(values, months, macro).iloc[-1:])
        noun = "month" if months == 1 else "months"
        if before is None:
            parts.append(f"since {months} {noun} earlier {NA}")
        else:
            parts.append(
                f"since {months} {noun} earlier {fmt_value(last - before, sign=True)} "
                f"(from {fmt_value(before)})"
            )
    return "Change " + "; ".join(parts) + "."


def _z(series: pd.Series, view: DataView) -> str:
    macro = view.config.data.macro
    clean = series.dropna()
    value = _last(zscore(clean, macro).iloc[-1:]) if len(clean) else None
    return fmt_z(value)


def _series_text(view: DataView, series_id: str, kind: str, values: pd.Series, pub: str) -> str:
    macro = view.config.data.macro
    description = view.macro_catalog.get(series_id).description
    obs = values.index[-1].date().isoformat()
    head = f"{series_id} ({description}): {fmt_value(float(values.iloc[-1]))} for {obs} ({pub})."
    window = f"the trailing {macro.zscore_window_years} years"
    if kind == "level":
        return f"{head} {_changes(values, view)} Z-score of the level against {window}: {_z(values, view)}."
    if kind == "growth":
        yoy = yoy_pct(values, macro)
        earlier = _last(months_ago(yoy.dropna(), 12, macro).iloc[-1:]) if yoy.notna().any() else None
        return (
            f"{head} YoY {fmt_pct(_last(yoy.iloc[-1:]))}; 3-month annualised "
            f"{fmt_pct(_last(annualized_3m_pct(values, macro).iloc[-1:]))}; YoY 12 months "
            f"earlier {fmt_pct(earlier)}; z-score of the YoY against {window}: {_z(yoy, view)}."
        )
    diffs = values.diff()
    recent = diffs.dropna().tail(3)
    mean = float(recent.mean()) if len(recent) == 3 else None
    return (
        f"{head} Change from the previous observation {fmt_value(_last(diffs.iloc[-1:]), sign=True)}; "
        f"mean change over the last 3 observations {fmt_value(mean, sign=True)}; z-score of the "
        f"change against {window}: {_z(diffs, view)}."
    )
