"""The quant analyst's tools (Stage 34): what the deterministic quant models say about a name.

Every tool reads the day's `QuantInputs` (`atlas.quant.agent_inputs`: the Stage 22 multi-factor
alpha, the Stage 19 risk model and factor returns, the Stage 23 pairs table, all known at the
decision) from `inputs["quant"]`, and the view only for the name's reference data and its
earnings reactions (PEAD). Numbers are rounded **once** where they are computed; the texts and
the deterministic summary use the same rounded values, so the analyst can copy them exactly.

- `get_alpha_scores` → `qalpha:<SYM>:<day>:multifactor` (composite z-score, rank and percentile
  among the scored names, expected residual return % a year, confidence, the weights, each
  component's z-score; or why the name is not scored) and `qalpha:<SYM>:<day>:pead` (the latest
  earnings reaction: window end, CAR, sessions since, decay, score, expected abnormal drift %
  a year, confidence; or why there is no prediction).
- `get_factor_exposures` → `qrisk:<SYM>:<day>` (the risk model's data date; market, sector and
  style exposures; total, factor and specific volatility annualised; the factor share of the
  name's variance; the largest factor variance contributions).
- `get_crowding` → `qcrowd:<SYM>:<day>`: the momentum crowding proxy (the brief): the momentum
  factor's return volatility over the last `crowding_short_sessions` against the last
  `crowding_long_sessions` sessions (a spike at a ratio of `crowding_vol_ratio` or more) and
  the name's percentile of momentum exposure among the risk model's stocks (the top group at
  `crowding_top_quantile` or more); the flag is the spike and the top group together. Momentum
  returns that are the same in every session of the long window (no volatility) are a gap.
- `get_pair_relationships` → one `qpair:<SYM>:<day>:<PARTNER>` per selected pair holding the
  name, or `qpair:<SYM>:<day>:none`.
- `quant_summary` → `qsum:<SYM>:<day>`, the deterministic pre-summary (Stage 34 plan D4): the
  three signals `quant_score`, `factor_risk_notes` and `crowding_flag` with their direction and
  strength, which the analyst must copy unchanged.

A piece the inputs lack (no risk model, no factor returns, the name outside the risk model, no
pairs snapshot) gives `gap:<SYM>:<day>:<tool>` with the reason. An unknown or blocked symbol is
a `DataError`. Computed items are timed one microsecond before the decision cutoff.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import numpy as np
import pandas as pd

from atlas.agents.context import AgentContext
from atlas.agents.tools.dataview_tools import SymbolArgs
from atlas.agents.tools.registry import Tool
from atlas.core.calendar import TradingCalendar
from atlas.core.config import QuantAnalystConfig
from atlas.core.errors import ConfigError
from atlas.core.types.instruments import normalize_symbol
from atlas.core.types.research import Direction, Evidence, Signal
from atlas.data.view import DataView
from atlas.quant.agent_inputs import QuantInputs
from atlas.quant.alpha import latest_reaction, pead_signal
from atlas.quant.alpha.pead import pead_decay
from atlas.quant.risk_model.factor_model import MARKET, STYLE_NAMES

CROWDING_FACTOR = "momentum"
"""The factor of the crowding proxy (the brief: "momentum crowding proxy")."""

SIGNAL_NAMES = ("quant_score", "factor_risk_notes", "crowding_flag")
"""The signals of a quant report, in order (the brief)."""

NA = "n/a"
_EPSILON = pd.Timedelta(microseconds=1).to_pytimedelta()


# --- helpers ------------------------------------------------------------------------------------


def _computed_at(view: DataView) -> datetime:
    return view.as_of.cutoff - _EPSILON


def _item(view: DataView, evidence_id: str, text: str) -> Evidence:
    return Evidence(id=evidence_id, source="atlas", as_of=_computed_at(view), text=text)


def _gap(view: DataView, symbol: str, tool: str, reason: str) -> Evidence:
    return _item(
        view,
        gap_id(view, symbol, tool),
        f"{tool} could not be computed for {symbol}: {reason}",
    )


def gap_id(view: DataView, symbol: str, tool: str) -> str:
    """The id of `tool`'s gap item for `symbol` (the other analysts' format)."""
    return f"gap:{symbol}:{view.day.isoformat()}:{tool}"


def _f(value: Any) -> float:
    """A pandas scalar as a float (a typed cast for values read with `[]`)."""
    return float(value)


def _signed(value: float, places: int = 2) -> str:
    """`value` with a sign and `places` decimals; a value that rounds to zero is `+0.00`."""
    rounded = round(value, places)
    return f"{0.0 if rounded == 0 else rounded:+.{places}f}"


def _signed_pct(fraction: float, places: int = 2) -> str:
    return f"{_signed(fraction * 100, places)}%"


def _z(value: float) -> str:
    return NA if not math.isfinite(value) else _signed(value)


def _sessions(n: int) -> str:
    return f"{n} session" if n == 1 else f"{n} sessions"


def _settings(view: DataView) -> QuantAnalystConfig:
    return view.config.agents.quant


def require(view: DataView, symbol: str) -> str:
    """`symbol` normalised; `DataError` when it is unknown or blocked at the as-of
    (`DataView.instrument` refuses both)."""
    sym = normalize_symbol(symbol)
    view.instrument(sym)
    return sym


def quant_inputs(ctx: AgentContext) -> QuantInputs:
    """The day's `QuantInputs` from `ctx.inputs["quant"]`; `ConfigError` when absent, of
    another type or of another day."""
    value = ctx.inputs.get("quant")
    if value is None:
        raise ConfigError("the quant tools need inputs['quant'] (the day's QuantInputs)")
    if not isinstance(value, QuantInputs):
        raise ConfigError(f"inputs['quant'] must be a QuantInputs, not {type(value).__name__}")
    value.check_day(ctx.day)
    return value


# --- get_alpha_scores ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ModelView:
    """One alpha model's view of a name: its expected annualised return (fraction) and its
    confidence, as shown (rounded)."""

    name: str
    exp_return: float
    confidence: float


def _components_text(inputs: QuantInputs, symbol: str) -> str:
    row = inputs.components.loc[symbol]
    parts = [f"{name} {_z(_f(row[name]))}" for name in inputs.components.columns]
    return "Components (cleaned, sector-neutral z-scores): " + ", ".join(parts) + "."


def _pull_text(inputs: QuantInputs, symbol: str) -> str:
    """Each weighted component's pull on the composite, as Stage 16's `composite` (no
    standardising) forms it before the sector neutralisation and z-scoring: weight x z-score
    over the total absolute weight of the weighted components with a value (audit A2: the
    z-scores alone do not say which way a component moves the score); empty without one."""
    row = inputs.components.loc[symbol]
    known = {
        name: float(w)
        for name, w in inputs.weights.items()
        if w != 0 and name in row.index and math.isfinite(_f(row[name]))
    }
    total = math.fsum(abs(w) for w in known.values())
    if total <= 0:
        return ""
    parts = ", ".join(f"{name} {_signed(w * _f(row[name]) / total)}" for name, w in known.items())
    return (
        " Pull of each weighted component on the composite (weight x z-score over the total "
        "weight of the components with a value, before the sector neutralisation and "
        f"z-scoring): {parts}."
    )


def multifactor_view(inputs: QuantInputs, symbol: str) -> ModelView | None:
    """The multi-factor model's view of `symbol` (rounded as shown), or `None`."""
    if symbol not in inputs.multifactor.index:
        return None
    row = inputs.multifactor.loc[symbol]
    return ModelView(
        "multifactor", round(_f(row["exp_return_ann"]), 4), round(_f(row["confidence"]), 2)
    )


def multifactor_item(view: DataView, inputs: QuantInputs, symbol: str) -> Evidence:
    """`qalpha:<SYM>:<day>:multifactor` (module docstring)."""
    day = view.day.isoformat()
    head = (
        f"Multi-factor alpha of {symbol} at the {day} decision (universe {inputs.universe}, "
        f"{inputs.horizon}-session horizon): "
    )
    frame = inputs.multifactor
    min_coverage = view.config.quant.alpha.multifactor.min_coverage
    if symbol in frame.index:
        row = frame.loc[symbol]
        scores = frame["score"]
        rank = int((scores > row["score"]).sum()) + 1
        pct = float(scores.rank(pct=True)[symbol]) * 100
        coverage = float(inputs.coverage.get(symbol, np.nan))
        weights = ", ".join(f"{k} {w:.2f}" for k, w in inputs.weights.items())
        body = (
            f"composite z-score {_signed(_f(row['score']))}, rank {rank} of {len(scores)} "
            f"scored names (percentile {pct:.1f}%), expected residual return "
            f"{_signed_pct(_f(row['exp_return_ann']))} a year, confidence "
            f"{_f(row['confidence']):.2f} (components cover {coverage * 100:.1f}% of the "
            f"weight). Weights ({inputs.weight_source}): {weights}. "
            + _components_text(inputs, symbol)
            + _pull_text(inputs, symbol)
        )
    elif frame.empty and "multifactor" in inputs.missing:
        body = f"not scored: {inputs.missing['multifactor']}."
    elif symbol not in inputs.components.index:
        body = f"not scored: {symbol} is not a member of {inputs.universe} at the decision."
    else:
        coverage = float(inputs.coverage.get(symbol, np.nan))
        if math.isfinite(coverage) and coverage < min_coverage - 1e-12:
            reason = (
                f"its components cover {coverage * 100:.1f}% of the weight "
                f"({min_coverage * 100:.1f}% needed)"
            )
        else:
            reason = "no residual volatility is known to turn its score into a return"
        body = f"not scored: {reason}. " + _components_text(inputs, symbol)
    return _item(view, f"qalpha:{symbol}:{day}:multifactor", head + body)


@dataclass(frozen=True)
class PeadReading:
    """A name's PEAD reading: `text` (after the header) and the model's view when live."""

    text: str
    view: ModelView | None


def pead_reading(view: DataView, symbol: str) -> PeadReading:
    """`symbol`'s PEAD at the view's decision (Stage 22's rule, through `latest_reaction`)."""
    cfg = view.config.quant.alpha.pead
    if symbol not in view.universe(cfg.universe):
        return PeadReading(f"{symbol} is not a member of {cfg.universe}, so no prediction.", None)
    calendar = TradingCalendar(config=view.config.calendar)
    latest = latest_reaction(view, symbol, calendar)
    if latest is None:
        return PeadReading("no earnings reaction is known at the decision, so no prediction.", None)
    known = (
        f"latest earnings reaction window ended {latest.window_end.isoformat()}, abnormal return "
        f"(CAR) {_signed_pct(latest.car)}, {_sessions(latest.age)} before the decision"
    )
    frame = pead_signal(
        pd.DataFrame({"car": [latest.car], "age": [float(latest.age)]}, index=[symbol]),
        decay_sessions=cfg.decay_sessions,
        drift_ann=cfg.drift_ann,
        car_full=cfg.car_full,
    )
    if frame.empty:
        return PeadReading(
            f"{known}: older than {_sessions(cfg.decay_sessions)}, so no prediction.", None
        )
    row = frame.loc[symbol]
    decay = pead_decay(latest.age, cfg.decay_sessions)
    text = (
        f"{known}; decay {decay:.2f} (linear over {_sessions(cfg.decay_sessions)}); score "
        f"{_signed(_f(row['score']))}, expected abnormal drift "
        f"{_signed_pct(_f(row['exp_return_ann']))} a year, confidence "
        f"{_f(row['confidence']):.2f}."
    )
    model = ModelView("PEAD", round(_f(row["exp_return_ann"]), 4), round(_f(row["confidence"]), 2))
    return PeadReading(text, model)


def pead_item(view: DataView, symbol: str, reading: PeadReading | None = None) -> Evidence:
    """`qalpha:<SYM>:<day>:pead` (module docstring)."""
    cfg = view.config.quant.alpha.pead
    day = view.day.isoformat()
    found = reading if reading is not None else pead_reading(view, symbol)
    head = f"PEAD of {symbol} at the {day} decision ({cfg.horizon}-session horizon): "
    return _item(view, f"qalpha:{symbol}:{day}:pead", head + found.text)


def alpha_scores(view: DataView, inputs: QuantInputs, symbol: str) -> list[Evidence]:
    """`get_alpha_scores`: the multi-factor and the PEAD items of `symbol`."""
    sym = require(view, symbol)
    return [multifactor_item(view, inputs, sym), pead_item(view, sym)]


# --- get_factor_exposures -----------------------------------------------------------------------


@dataclass(frozen=True)
class FactorReading:
    """A name's risk: `text` (the item's), the factor share of its variance (rounded to 3
    decimals), or the `error` that stopped it."""

    text: str | None
    factor_share: float | None
    error: str | None


def _not_in_model(inputs: QuantInputs, symbol: str) -> str | None:
    rm = inputs.risk_model
    if rm is None:
        return f"no risk model ({inputs.missing.get('risk_model', 'not supplied')})"
    if symbol in rm.symbols:
        return None
    where = f"{symbol} is not in the risk model of {rm.as_of.isoformat()}"
    reason = rm.dropped.get(symbol)
    return where if reason is None else f"{where} (dropped: {reason})"


def factor_reading(view: DataView, inputs: QuantInputs, symbol: str) -> FactorReading:
    """`symbol`'s exposures and risk from the day's risk model (module docstring)."""
    error = _not_in_model(inputs, symbol)
    rm = inputs.risk_model
    if error is not None or rm is None:
        return FactorReading(None, None, error)
    periods = view.config.quant.features.sessions_per_year
    calendar = TradingCalendar(config=view.config.calendar)
    x = rm.exposures.loc[symbol].astype("float64")
    f = rm.factor_cov.reindex(index=x.index, columns=x.index).to_numpy(dtype="float64")
    fx = f @ x.to_numpy()
    by_factor = pd.Series(x.to_numpy() * fx, index=x.index)
    factor_var = float(by_factor.sum())
    specific = _f(rm.specific_var[symbol])
    total = factor_var + specific
    share = round(factor_var / total, 3)
    behind = len(calendar.sessions(rm.as_of, view.day)) - 1
    parts = []
    for name, value in x.items():
        if name == MARKET or name in STYLE_NAMES:
            parts.append(f"{name} {_signed(_f(value))}")
        elif value != 0:
            parts.append(f"sector {name} {_signed(_f(value))}")
    order = sorted(by_factor.index, key=lambda n: (-abs(_f(by_factor[n])), str(n)))
    top = order[: _settings(view).top_factor_contributions]
    contributions = ", ".join(f"{n} {_signed_pct(_f(by_factor[n]) / total, 1)}" for n in top)

    def ann(var: float) -> str:
        return f"{math.sqrt(max(var, 0.0) * periods) * 100:.1f}%"

    text = (
        f"Risk model of {symbol} (data date {rm.as_of.isoformat()}, {_sessions(behind)} before the "
        f"decision; {rm.n_days} sessions of factor returns): exposures "
        + ", ".join(parts)
        + f". Annualised volatility: total {ann(total)}, factor {ann(factor_var)}, specific "
        f"{ann(specific)}; factor share of variance {share * 100:.1f}%. Largest factor variance "
        f"contributions: {contributions} of the variance."
    )
    return FactorReading(text, share, None)


def factor_exposures(view: DataView, inputs: QuantInputs, symbol: str) -> list[Evidence]:
    """`get_factor_exposures`: `qrisk:<SYM>:<day>`, or its gap item."""
    sym = require(view, symbol)
    reading = factor_reading(view, inputs, sym)
    if reading.text is None:
        return [_gap(view, sym, "get_factor_exposures", str(reading.error))]
    return [_item(view, f"qrisk:{sym}:{view.day.isoformat()}", reading.text)]


# --- get_crowding -------------------------------------------------------------------------------


@dataclass(frozen=True)
class CrowdingReading:
    """The crowding proxy of a name (module docstring), rounded as shown: `ratio` (2
    decimals), `percentile` (in %, 1 decimal), `flag`; or the `error` that stopped it (then
    `flag` is `None`)."""

    text: str | None = None
    ratio: float | None = None
    percentile: float | None = None
    flag: bool | None = None
    error: str | None = None


def crowding_reading(view: DataView, inputs: QuantInputs, symbol: str) -> CrowdingReading:
    """`symbol`'s crowding proxy at the view's decision (module docstring)."""
    error = _not_in_model(inputs, symbol)
    rm = inputs.risk_model
    if error is not None or rm is None:
        return CrowdingReading(error=error)
    if inputs.factor_returns is None:
        missing = inputs.missing.get("factor_returns", "not supplied")
        return CrowdingReading(error=f"no factor returns ({missing})")
    if CROWDING_FACTOR not in inputs.factor_returns.columns or CROWDING_FACTOR not in rm.factors:
        return CrowdingReading(error=f"the risk model has no {CROWDING_FACTOR} factor")
    if symbol in rm.etfs:
        return CrowdingReading(
            error=(
                f"{symbol} is an ETF in the risk model of {rm.as_of.isoformat()}, and the "
                f"crowding proxy ranks the {CROWDING_FACTOR} exposure of stocks only"
            )
        )
    cfg = _settings(view)
    returns = inputs.factor_returns[CROWDING_FACTOR].dropna()
    calendar = TradingCalendar(config=view.config.calendar)
    last = pd.Timestamp(returns.index.max()).date() if len(returns) else None
    behind = 0 if last is None else len(calendar.sessions(last, view.day)) - 1
    stale = view.config.quant.risk_model.factor_model.max_stale_sessions
    if last is not None and behind > stale:
        return CrowdingReading(
            error=(
                f"the {CROWDING_FACTOR} factor returns end {last.isoformat()}, "
                f"{_sessions(behind)} before the decision (at most {stale} allowed: "
                "quant.risk_model.factor_model.max_stale_sessions)"
            )
        )
    if len(returns) < cfg.crowding_long_sessions:
        return CrowdingReading(
            error=(
                f"only {len(returns)} sessions of {CROWDING_FACTOR} factor returns are known "
                f"({cfg.crowding_long_sessions} needed)"
            )
        )
    window = returns.iloc[-cfg.crowding_long_sessions :]
    if window.nunique() == 1:
        # Exact test, not `std == 0`: pandas' std of a constant is ~1e-19 (float noise), which
        # would give a ratio of noise; a zero std would give `inf`, a false spike (audit A15).
        return CrowdingReading(
            error=(
                f"the {CROWDING_FACTOR} factor's return is the same in each of the last "
                f"{_sessions(cfg.crowding_long_sessions)}, so its volatility is zero and there "
                "is no spike to measure"
            )
        )
    periods = view.config.quant.features.sessions_per_year
    short = float(returns.iloc[-cfg.crowding_short_sessions :].std(ddof=1)) * math.sqrt(periods)
    long = float(window.std(ddof=1)) * math.sqrt(periods)
    ratio = round(short / long, 2)
    spike = ratio >= cfg.crowding_vol_ratio
    stocks = [s for s in rm.symbols if s not in rm.etfs]
    exposures = rm.exposures.loc[stocks, CROWDING_FACTOR].astype("float64")
    percentile = round(float(exposures.rank(pct=True)[symbol]) * 100, 1)
    top = percentile >= cfg.crowding_top_quantile * 100 - 1e-9
    flag = spike and top
    verdict = (
        "ON (spike and top group)"
        if flag
        else "OFF (spike, but not in the top group)"
        if spike
        else "OFF (no spike)"
        if top
        else "OFF (no spike, not in the top group)"
    )
    text = (
        f"Momentum crowding of {symbol} at the {view.day.isoformat()} decision: the "
        f"{CROWDING_FACTOR} factor's return volatility is {short * 100:.1f}% a year over the last "
        f"{_sessions(cfg.crowding_short_sessions)} against {long * 100:.1f}% over the last "
        f"{_sessions(cfg.crowding_long_sessions)} ({CROWDING_FACTOR} factor returns through "
        f"{last}, {_sessions(behind)} before the decision), ratio {ratio:.2f} (a spike at "
        f"{cfg.crowding_vol_ratio:.2f} or more: {'yes' if spike else 'no'}). {symbol}'s "
        f"{CROWDING_FACTOR} exposure {_signed(_f(exposures[symbol]))} ranks at percentile "
        f"{percentile:.1f}% of the {len(stocks)} stocks in the risk model (the top group at "
        f"{cfg.crowding_top_quantile * 100:.1f}% or more: {'yes' if top else 'no'}). Crowding "
        f"flag: {verdict}."
    )
    return CrowdingReading(text=text, ratio=ratio, percentile=percentile, flag=flag)


def crowding(view: DataView, inputs: QuantInputs, symbol: str) -> list[Evidence]:
    """`get_crowding`: `qcrowd:<SYM>:<day>`, or its gap item."""
    sym = require(view, symbol)
    reading = crowding_reading(view, inputs, sym)
    if reading.text is None:
        return [_gap(view, sym, "get_crowding", str(reading.error))]
    return [_item(view, f"qcrowd:{sym}:{view.day.isoformat()}", reading.text)]


# --- get_pair_relationships ---------------------------------------------------------------------


def _pair_text(row: pd.Series, symbol: str, day: str) -> tuple[str, str]:
    y, x = str(row["y"]), str(row["x"])
    leg, partner = ("y", x) if symbol == y else ("x", y)
    state = str(row["signal"])
    z = _f(row["z"])
    text = (
        f"Pair {row['pair_id']} ({row['sector']}) selected at the {day} decision: {symbol} is the "
        f"{leg} leg, partner {partner}; hedge ratio {_f(row['hedge_ratio']):.2f} (log prices), "
        f"half-life {_f(row['half_life']):.1f} sessions, Hurst exponent "
        f"{_f(row['hurst']):.2f}, cointegration p-value {_f(row['pvalue']):.4f}, return "
        f"correlation {_f(row['corr']):.2f}; spread z-score {_z(z)} over "
        f"{_sessions(int(row['lookback']))}; state {state}"
    )
    confidence = f"confidence {_f(row['confidence']):.2f}."
    if state in ("LONG_SPREAD", "SHORT_SPREAD"):
        long, short = (y, x) if state == "LONG_SPREAD" else (x, y)
        text += (
            f" (long {long}, short {short}), expected return "
            f"{_signed_pct(_f(row['exp_return']))} a year of the pair's gross notional, "
            + confidence
        )
    else:
        text += " (no position), " + confidence
    return partner, text


def pair_relationships(view: DataView, inputs: QuantInputs, symbol: str) -> list[Evidence]:
    """`get_pair_relationships`: one item per selected pair holding `symbol`, a `none` item,
    or the gap item without a pairs snapshot."""
    sym = require(view, symbol)
    day = view.day.isoformat()
    table = inputs.pairs
    if table is None:
        reason = f"no pairs snapshot ({inputs.missing.get('pairs', 'not supplied')})"
        return [_gap(view, sym, "get_pair_relationships", reason)]
    own = table[(table["y"] == sym) | (table["x"] == sym)]
    if own.empty:
        text = f"{sym} is in none of the {len(table)} pairs selected at the {day} decision."
        return [_item(view, f"qpair:{sym}:{day}:none", text)]
    items = []
    for _, row in own.iterrows():
        partner, text = _pair_text(row, sym, day)
        items.append(_item(view, f"qpair:{sym}:{day}:{partner}", text))
    return items


# --- the deterministic summary ------------------------------------------------------------------


@dataclass(frozen=True)
class QuantSummary:
    """The deterministic pre-summary of a name (module docstring): `quant_score` (in [-1, 1],
    2 decimals; `None` when no alpha model scores the name), the `combined` expected return
    behind it, `factor_share` (3 decimals) and `crowding` (`None` when unknown), the three
    `signals` and the `qsum:` item that states them."""

    quant_score: float | None
    combined: float | None
    factor_share: float | None
    crowding: bool | None
    signals: tuple[Signal, ...]
    item: Evidence

    @property
    def no_alpha(self) -> bool:
        """Whether no alpha model scores the name."""
        return self.quant_score is None


def _direction(score: float, threshold: float) -> Direction:
    if score >= threshold - 1e-12:
        return Direction.LONG
    if score <= -threshold + 1e-12:
        return Direction.SHORT
    return Direction.FLAT


def summary_id(view: DataView, symbol: str) -> str:
    """The id of the `qsum:` item of `symbol`."""
    return f"qsum:{symbol}:{view.day.isoformat()}"


def quant_summary(
    view: DataView,
    inputs: QuantInputs,
    symbol: str,
    *,
    pead: PeadReading | None = None,
    factor: FactorReading | None = None,
    crowd: CrowdingReading | None = None,
) -> QuantSummary:
    """The deterministic summary of `symbol` (module docstring and Stage 34 plan D4); the
    readings are computed unless given."""
    sym = require(view, symbol)
    cfg = _settings(view)
    day = view.day.isoformat()
    sid = summary_id(view, sym)
    pead = pead if pead is not None else pead_reading(view, sym)
    factor = factor if factor is not None else factor_reading(view, inputs, sym)
    crowd = crowd if crowd is not None else crowding_reading(view, inputs, sym)
    models = [m for m in (multifactor_view(inputs, sym), pead.view) if m is not None]
    models = [m for m in models if m.confidence > 0]
    head = (
        f"Deterministic quant summary of {sym} at the {day} decision (fixed numbers: copy them "
        "exactly, never change them): "
    )
    score: float | None = None
    combined: float | None = None
    if models:
        weight = math.fsum(m.confidence for m in models)
        combined = round(math.fsum(m.confidence * m.exp_return for m in models) / weight, 4)
        raw = round(min(max(combined / cfg.full_score_return, -1.0), 1.0), 2)
        score = 0.0 if raw == 0 else raw
        direction = _direction(score, cfg.min_signal)
        listed = " and ".join(
            f"{m.name} {_signed_pct(m.exp_return)} at confidence {m.confidence:.2f}" for m in models
        )
        alpha_text = (
            f"quant_score {_signed(score)}, so the quant_score signal is {direction.value} with "
            f"strength {abs(score):.2f} (the confidence-weighted expected return "
            f"{_signed_pct(combined)} a year of {listed}, divided by the full-score return "
            f"{cfg.full_score_return * 100:.2f}% a year and cut to [-1, 1]; LONG at "
            f"{_signed(cfg.min_signal)} or more, SHORT at {_signed(-cfg.min_signal)} or less)."
        )
    else:
        direction = Direction.FLAT
        alpha_text = (
            f"no alpha model scores {sym} with a confidence above 0.00, so the quant_score "
            "signal is FLAT with strength 0.00."
        )
    share = factor.factor_share
    factor_strength = 0.0 if share is None else round(share, 2)
    factor_text = f" The factor_risk_notes signal is FLAT with strength {factor_strength:.2f} " + (
        "(no factor risk known)."
        if share is None
        else f"(factor share of variance {share * 100:.1f}%)."
    )
    flag = crowd.flag
    crowd_strength = 1.0 if flag else 0.0
    crowd_text = f" The crowding_flag signal is FLAT with strength {crowd_strength:.2f} " + (
        "(crowding unknown)." if flag is None else f"(crowding flag {'ON' if flag else 'OFF'})."
    )
    alpha_ids = (sid, f"qalpha:{sym}:{day}:multifactor", f"qalpha:{sym}:{day}:pead")
    factor_ids = (
        sid,
        f"qrisk:{sym}:{day}" if share is not None else gap_id(view, sym, "get_factor_exposures"),
    )
    crowd_ids = (
        sid,
        f"qcrowd:{sym}:{day}" if flag is not None else gap_id(view, sym, "get_crowding"),
    )
    signals = (
        Signal(
            name="quant_score",
            direction=direction,
            strength=abs(score) if score is not None else 0.0,
            evidence_ids=alpha_ids,
        ),
        Signal(
            name="factor_risk_notes",
            direction=Direction.FLAT,
            strength=factor_strength,
            evidence_ids=factor_ids,
        ),
        Signal(
            name="crowding_flag",
            direction=Direction.FLAT,
            strength=crowd_strength,
            evidence_ids=crowd_ids,
        ),
    )
    item = _item(view, sid, head + alpha_text + factor_text + crowd_text)
    return QuantSummary(score, combined, share, flag, signals, item)


# --- prefetch and the tools ---------------------------------------------------------------------


def prefetch(view: DataView, inputs: QuantInputs, symbol: str) -> list[Evidence]:
    """Every tool's evidence for `symbol`, then the `qsum:` summary. An unknown or blocked
    symbol is a `DataError` (the run fails: no report, no new risk)."""
    sym = require(view, symbol)
    pead = pead_reading(view, sym)
    factor = factor_reading(view, inputs, sym)
    crowd = crowding_reading(view, inputs, sym)
    summary = quant_summary(view, inputs, sym, pead=pead, factor=factor, crowd=crowd)
    return [
        multifactor_item(view, inputs, sym),
        pead_item(view, sym, pead),
        *factor_exposures(view, inputs, sym),
        *crowding(view, inputs, sym),
        *pair_relationships(view, inputs, sym),
        summary.item,
    ]


def _alpha_tool(ctx: AgentContext, args: SymbolArgs) -> Sequence[Evidence]:
    return alpha_scores(ctx.view, quant_inputs(ctx), args.symbol)


def _factor_tool(ctx: AgentContext, args: SymbolArgs) -> Sequence[Evidence]:
    return factor_exposures(ctx.view, quant_inputs(ctx), args.symbol)


def _crowding_tool(ctx: AgentContext, args: SymbolArgs) -> Sequence[Evidence]:
    return crowding(ctx.view, quant_inputs(ctx), args.symbol)


def _pairs_tool(ctx: AgentContext, args: SymbolArgs) -> Sequence[Evidence]:
    return pair_relationships(ctx.view, quant_inputs(ctx), args.symbol)


GET_ALPHA_SCORES = Tool(
    name="get_alpha_scores",
    description=(
        "A stock's systematic alpha at today's decision: the multi-factor composite z-score, "
        "its rank and percentile, expected residual return, confidence and component z-scores, "
        "and the post-earnings drift (PEAD) reading."
    ),
    args=SymbolArgs,
    fn=_alpha_tool,
    version=2,  # v2 (audit A2): the multi-factor item states each component's pull
)
GET_FACTOR_EXPOSURES = Tool(
    name="get_factor_exposures",
    description=(
        "A stock's exposures in the fund's factor risk model (market, sector, styles), its "
        "total, factor and specific volatility, the factor share of its variance and the "
        "largest factor contributions."
    ),
    args=SymbolArgs,
    fn=_factor_tool,
)
GET_CROWDING = Tool(
    name="get_crowding",
    description=(
        "The momentum crowding proxy of a stock: the momentum factor's recent return "
        "volatility against its longer-run level, and the stock's momentum-exposure percentile."
    ),
    args=SymbolArgs,
    fn=_crowding_tool,
    version=2,  # v2 (audit A1, A3): ETF and stale-return gaps; the last session stated
)
GET_PAIR_RELATIONSHIPS = Tool(
    name="get_pair_relationships",
    description=(
        "The statistical-arbitrage pairs a stock is in today: partner, hedge ratio, half-life, "
        "cointegration p-value, spread z-score and state."
    ),
    args=SymbolArgs,
    fn=_pairs_tool,
)

QUANT_TOOLS = (GET_ALPHA_SCORES, GET_FACTOR_EXPOSURES, GET_CROWDING, GET_PAIR_RELATIONSHIPS)
"""The quant analyst's tools, in the brief's order."""


__all__ = [
    "CROWDING_FACTOR",
    "GET_ALPHA_SCORES",
    "GET_CROWDING",
    "GET_FACTOR_EXPOSURES",
    "GET_PAIR_RELATIONSHIPS",
    "QUANT_TOOLS",
    "SIGNAL_NAMES",
    "CrowdingReading",
    "FactorReading",
    "ModelView",
    "PeadReading",
    "QuantSummary",
    "alpha_scores",
    "crowding",
    "crowding_reading",
    "factor_exposures",
    "factor_reading",
    "gap_id",
    "multifactor_item",
    "multifactor_view",
    "pair_relationships",
    "pead_item",
    "pead_reading",
    "prefetch",
    "quant_inputs",
    "quant_summary",
    "require",
    "summary_id",
]
