"""The optimiser's constraints (Stage 42): the constraint set of one problem, the cvxpy form
of its families, the numpy check of a book at the true limits, and the limits a book sits on.

Units: weights are fractions of NAV (shorts negative); gross, net, sector nets, single-name
and ADV caps and turnover are NAV fractions; betas are dimensionless; style exposures are in
cross-sectional sigmas; the vol cap is an **annual** fraction.

Report names (plan R10): `gross`, `net_min`, `net_max`, `beta_min`, `beta_max`,
`single_long:<sym>`, `single_short:<sym>`, `sector:<name>`, `adv:<sym>`, `shortability` (the
symbol is the breach's `detail`), `vol`, `style:<name>`, `turnover`; `box:<sym>` is a weight
outside an exact box a caller set (mandate side, shrink-only name, netting box).

Two kinds of bound are kept apart. **Exact boxes** (side flags, shortability, shrink-only
names, the netting box, an unusable ADV) all contain 0 as built here and are given to the
solver as they are. **Risk caps** are given to the solver moved inward by `_MARGIN`, never
across 0, and are checked at their true values.
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import date

import cvxpy as cp
import numpy as np
import pandas as pd

from atlas.core.config import AtlasConfig, PodMandate
from atlas.core.types.portfolio import Breach
from atlas.portfolio.black_litterman import sectors_of
from atlas.portfolio.vol_target import FactorForm, benchmark_betas, factor_form
from atlas.quant.metrics.exposure import UNCLASSIFIED, exposure_summary
from atlas.quant.risk_model.analytics import factor_exposures
from atlas.quant.risk_model.factor_model import STYLE_NAMES, RiskModel

_MARGIN = 1e-6
"""Numerical tolerance: how far inward a risk cap given to the solver is moved (NAV units,
sigmas for a style; relative for the vol cap), so that a solver's error stays inside the true
limit."""
_CHECK_TOL = 1e-9
"""Numerical tolerance of the post-check at the true limits, in each limit's own units."""
_ZERO_TOL = 1e-9
"""Numerical tolerance: a weight (NAV fraction) below this in size is no position."""
_BIND_TOL = 1e-5
"""Numerical tolerance: a value this close to its limit (the limit's units) is binding."""

_FAMILIES = frozenset(
    {
        "gross", "net_min", "net_max", "beta_min", "beta_max", "single_long", "single_short",
        "sector", "adv", "vol", "style", "turnover",
    }
)  # fmt: skip
"""The families `cvxpy_constraints` can be told to drop (exact boxes cannot be dropped)."""


@dataclass(frozen=True, eq=False)
class MarketInputs:
    """What the constraints need from the market on `as_of`: the fund's `nav` (USD), each
    name's average daily dollar volume `adv_usd` (USD; NaN = unusable) and whether it can be
    shorted (`shortable`, booleans; a name it does not list, or with NaN, is unknown)."""

    as_of: date
    nav: float
    adv_usd: pd.Series
    shortable: pd.Series


@dataclass(frozen=True, eq=False)
class ConstraintSet:
    """One problem's constraints over `symbols` (sorted); every array follows that order and
    is read-only. A limit of `None` means the family is absent (a pod-level set has only the
    per-name bounds, `gross` and `vol`). Units: module docstring.

    `lower`, `upper`: the exact box, the intersection of `box_lower`, `box_upper` (mandate
    sides, shrink-only names, the netting box) with shortability and the shrink-only bound of
    an unusable ADV (`adv_unusable`); infinite where unbounded. A name that is not shortable
    (`not_shortable`: the flag is False) is at least 0; one whose flag is unknown (absent or
    NaN, `short_unknown`) may keep its short but not add to it, `w >= min(0, w0)`.
    `single_long`, `single_short` (magnitude), `adv_cap` (infinite where the ADV is unusable):
    per-name risk caps. `w0`: the current book; `turnover_offset`: the closing trades of names
    left out of `symbols`. `form`: the annual factor form for the vol; `style_x` (N x S): the
    exposures to `styles`.
    """

    symbols: tuple[str, ...]
    model: RiskModel
    form: FactorForm
    w0: np.ndarray
    lower: np.ndarray
    upper: np.ndarray
    box_lower: np.ndarray
    box_upper: np.ndarray
    not_shortable: np.ndarray
    short_unknown: np.ndarray
    adv_unusable: np.ndarray
    single_long: np.ndarray | None
    single_short: np.ndarray | None
    adv_cap: np.ndarray | None
    gross: float | None
    net_min: float | None
    net_max: float | None
    betas: np.ndarray | None
    beta_min: float | None
    beta_max: float | None
    sectors: tuple[str | None, ...]
    sector_cap: float | None
    styles: tuple[str, ...]
    style_x: np.ndarray
    style_cap: float | None
    turnover_cap: float | None
    turnover_offset: float
    vol_cap: float | None


def _read_only(array: np.ndarray) -> np.ndarray:
    array.setflags(write=False)
    return array


def _sectors(
    symbols: Sequence[str], model: RiskModel, etf_sectors: Mapping[str, str]
) -> tuple[str | None, ...]:
    """Each name's sector: a sector ETF's from the config, a stock's from the model; None for
    any other ETF."""
    etfs = set(model.etfs)
    stocks = [s for s in symbols if s not in etf_sectors and s not in etfs]
    of_stock = sectors_of(model, stocks) if stocks else pd.Series(dtype=object)
    return tuple(etf_sectors.get(s) or of_stock.get(s) for s in symbols)


def _box_side(side: pd.Series, symbols: Sequence[str]) -> np.ndarray:
    values = side.reindex(list(symbols)).to_numpy(dtype="float64")
    if np.isnan(values).any():
        missing = [s for s, v in zip(symbols, values, strict=True) if math.isnan(v)]
        raise ValueError(f"the box has no bound for {missing[:10]}")
    return values


def build_constraint_set(
    symbols: Sequence[str],
    model: RiskModel,
    market: MarketInputs,
    *,
    w0: pd.Series,
    config: AtlasConfig,
    vol_cap: float | None = None,
    mandate: PodMandate | None = None,
    shrink_only: frozenset[str] = frozenset(),
    box: tuple[pd.Series, pd.Series] | None = None,
    turnover_offset: float = 0.0,
) -> ConstraintSet:
    """The constraints of a problem over `symbols` with current book `w0` (NAV fractions; a
    name it does not list is at 0), limits from `config.limits`.

    `mandate=None` is the fund level, every family of R10; with a `mandate` it is a pod:
    per-name bounds, `gross = mandate.max_gross` and `vol_cap` only. `shrink_only` names and
    names with an unusable ADV may only move between 0 and `w0`; `box` = `(lower, upper)` per
    symbol is an exact box intersected with the rest. `vol_cap` is annual.

    A name the model does not cover, or (fund level) no `fund.benchmark` row, raises
    `DataError`; a bad NAV, book, box, offset or cap, or a non-zero `w0` outside `symbols`
    (its closing trade belongs in `turnover_offset`), raises `ValueError`.
    """
    names = tuple(sorted(symbols))
    if len(set(names)) != len(names):
        raise ValueError("duplicate symbols")
    if not (math.isfinite(market.nav) and market.nav > 0):
        raise ValueError(f"nav must be finite and positive, got {market.nav}")
    if not (math.isfinite(turnover_offset) and turnover_offset >= 0):
        raise ValueError(f"turnover_offset must be finite and not negative: {turnover_offset}")
    if vol_cap is not None and not (math.isfinite(vol_cap) and vol_cap >= 0):
        raise ValueError(f"vol_cap must be finite and not negative, got {vol_cap}")
    if w0.index.has_duplicates:
        raise ValueError("duplicate symbols in w0")
    if not np.isfinite(w0.to_numpy(dtype="float64")).all():
        raise ValueError("w0 must be finite")
    outside = sorted(set(w0[w0 != 0.0].index) - set(names))
    if outside:
        raise ValueError(
            f"w0 holds names outside the set ({outside[:10]}); count them in turnover_offset"
        )
    limits = config.limits
    n = len(names)
    book = w0.reindex(list(names)).fillna(0.0).to_numpy(dtype="float64")
    shrink_lower, shrink_upper = np.minimum(book, 0.0), np.maximum(book, 0.0)

    box_lower, box_upper = np.full(n, -np.inf), np.full(n, np.inf)
    if mandate is not None:
        if not mandate.long_allowed:
            box_upper = np.minimum(box_upper, 0.0)
        if not mandate.short_allowed:
            box_lower = np.maximum(box_lower, 0.0)
    only = np.array([s in shrink_only for s in names], dtype=bool)
    box_lower = np.where(only, np.maximum(box_lower, shrink_lower), box_lower)
    box_upper = np.where(only, np.minimum(box_upper, shrink_upper), box_upper)
    if box is not None:
        box_lower = np.maximum(box_lower, _box_side(box[0], names))
        box_upper = np.minimum(box_upper, _box_side(box[1], names))

    flags = [market.shortable.get(s) for s in names]
    short_unknown = np.array([v is None or bool(pd.isna(v)) for v in flags], dtype=bool)
    not_shortable = np.array(
        [not u and not bool(v) for u, v in zip(short_unknown, flags, strict=True)], dtype=bool
    )
    adv = market.adv_usd.reindex(list(names)).to_numpy(dtype="float64")
    unusable = ~(np.isfinite(adv) & (adv > 0))
    per_adv = limits.max_liquidation_days * limits.liquidation_adv_frac / market.nav
    adv_cap = np.where(unusable, np.inf, per_adv * np.where(unusable, 0.0, adv))

    lower = np.where(not_shortable, np.maximum(box_lower, 0.0), box_lower)
    lower = np.where(short_unknown, np.maximum(lower, shrink_lower), lower)
    lower = np.where(unusable, np.maximum(lower, shrink_lower), lower)
    upper = np.where(unusable, np.minimum(box_upper, shrink_upper), box_upper)
    if (lower > upper).any():
        empty = [s for s, bad in zip(names, lower > upper, strict=True) if bad]
        raise ValueError(f"the exact box of {empty[:10]} is empty")

    fund = mandate is None
    single_long, single_short = limits.max_single_long, limits.max_single_short
    if mandate is not None and mandate.max_weight is not None:
        single_long = min(single_long, mandate.max_weight)
        single_short = min(single_short, mandate.max_weight)
    betas = None
    if fund:  # a set with no names (every book closed) needs no benchmark
        found = (
            benchmark_betas(model, names, config.fund.benchmark).to_numpy(dtype="float64")
            if names
            else np.zeros(0)
        )
        betas = _read_only(found)
    form = factor_form(model, names, periods=config.quant.features.sessions_per_year)
    styles = tuple(f for f in model.factors if f in STYLE_NAMES)
    columns = [model.factors.index(f) for f in styles]
    return ConstraintSet(
        symbols=names,
        model=model,
        form=form,
        w0=_read_only(book),
        lower=_read_only(lower),
        upper=_read_only(upper),
        box_lower=_read_only(box_lower),
        box_upper=_read_only(box_upper),
        not_shortable=_read_only(not_shortable),
        short_unknown=_read_only(short_unknown),
        adv_unusable=_read_only(unusable),
        single_long=_read_only(np.full(n, single_long)),
        single_short=_read_only(np.full(n, single_short)),
        adv_cap=_read_only(adv_cap),
        gross=limits.max_gross if mandate is None else mandate.max_gross,
        net_min=limits.net_min if fund else None,
        net_max=limits.net_max if fund else None,
        betas=betas,
        beta_min=limits.beta_min if fund else None,
        beta_max=limits.beta_max if fund else None,
        sectors=_sectors(names, model, config.portfolio.optimizer.etf_sectors),
        sector_cap=limits.max_sector_net if fund else None,
        styles=styles,
        style_x=_read_only(form.x[:, columns].copy()),
        style_cap=limits.max_style_exposure_sigma if fund else None,
        turnover_cap=limits.max_turnover if fund else None,
        turnover_offset=turnover_offset,
        vol_cap=vol_cap,
    )


def restrict(cs: ConstraintSet, pinned: frozenset[str]) -> ConstraintSet:
    """`cs` without the `pinned` names, which are held at 0: their closing trades,
    `sum |w0|` (NAV fractions), are added to `turnover_offset`. Every other limit is as in
    `cs`, so the result equals the set built on the remaining names.

    A pinned name that is not in `cs`, or whose exact box does not contain 0, raises
    `ValueError`."""
    unknown = sorted(pinned - set(cs.symbols))
    if unknown:
        raise ValueError(f"pinned names not in the set: {unknown[:10]}")
    out = np.array([s in pinned for s in cs.symbols], dtype=bool)
    barred = out & ((cs.lower > 0.0) | (cs.upper < 0.0))
    if barred.any():
        names = [s for s, bad in zip(cs.symbols, barred, strict=True) if bad]
        raise ValueError(f"the exact box of {names[:10]} excludes 0: they cannot be pinned")
    keep = ~out

    def cut(array: np.ndarray) -> np.ndarray:
        return _read_only(array[keep])

    def cut_if_set(array: np.ndarray | None) -> np.ndarray | None:
        return None if array is None else cut(array)

    return replace(
        cs,
        symbols=tuple(s for s, k in zip(cs.symbols, keep, strict=True) if k),
        form=FactorForm(x=cut(cs.form.x), g=cs.form.g, specific_vol=cut(cs.form.specific_vol)),
        w0=cut(cs.w0),
        lower=cut(cs.lower),
        upper=cut(cs.upper),
        box_lower=cut(cs.box_lower),
        box_upper=cut(cs.box_upper),
        not_shortable=cut(cs.not_shortable),
        short_unknown=cut(cs.short_unknown),
        adv_unusable=cut(cs.adv_unusable),
        single_long=cut_if_set(cs.single_long),
        single_short=cut_if_set(cs.single_short),
        adv_cap=cut_if_set(cs.adv_cap),
        betas=cut_if_set(cs.betas),
        sectors=tuple(s for s, k in zip(cs.sectors, keep, strict=True) if k),
        style_x=cut(cs.style_x),
        turnover_offset=cs.turnover_offset + math.fsum(np.abs(cs.w0[out])),
    )


def _upper_inward(cap: float) -> float:
    """An upper limit moved down by `_MARGIN`, not across 0."""
    return max(cap - _MARGIN, 0.0) if cap >= 0 else cap - _MARGIN


def _lower_inward(floor: float) -> float:
    """A lower limit moved up by `_MARGIN`, not across 0."""
    return min(floor + _MARGIN, 0.0) if floor <= 0 else floor + _MARGIN


def _band(low: float | None, high: float | None) -> tuple[float | None, float | None]:
    """The band given to the solver: moved inward only if it is wider than two margins."""
    if low is not None and high is not None and high - low <= 2 * _MARGIN:
        return low, high
    return (
        None if low is None else _lower_inward(low),
        None if high is None else _upper_inward(high),
    )


def _check_relaxed(cs: ConstraintSet, relaxed: Mapping[str, float]) -> None:
    """Only the soft limits (`turnover`, `style:<name>`) may ever be relaxed, and only to a
    finite value not below the true limit (each in the limit's own units): a NaN or an
    infinity would switch the limit off in the post-check."""
    soft: dict[str, float | None] = {"turnover": cs.turnover_cap}
    soft |= {f"style:{s}": cs.style_cap for s in cs.styles}
    hard = sorted(set(relaxed) - set(soft))
    if hard:
        raise ValueError(f"only turnover and style limits may be relaxed, not {hard}")
    for name, value in relaxed.items():
        limit = soft[name]
        if not math.isfinite(value) or (limit is not None and value < limit):
            raise ValueError(
                f"the relaxed value of {name} must be finite and not below its limit "
                f"{limit}, got {value}"
            )


def soft_expressions(w: cp.Variable, cs: ConstraintSet) -> dict[str, tuple[cp.Expression, float]]:
    """The soft limits of `cs` as `report name -> (value of w, true limit)`: `turnover`
    (`sum |w - w0| + turnover_offset`, NAV fractions) and `style:<name>` (the book's absolute
    exposure to the style, in cross-sectional sigmas). A limit the set does not have is left
    out. This is the only cvxpy definition of them: `cvxpy_constraints` and the phase-1
    problems use it."""
    out: dict[str, tuple[cp.Expression, float]] = {}
    if cs.turnover_cap is not None:
        out["turnover"] = (cp.norm1(w - cs.w0) + cs.turnover_offset, cs.turnover_cap)
    if cs.style_cap is not None:
        for k, style in enumerate(cs.styles):
            out[f"style:{style}"] = (cp.abs(cs.style_x[:, k] @ w), cs.style_cap)
    return out


def _sector_matrix(cs: ConstraintSet) -> np.ndarray:
    """(sectors x N) with 1 where the name is in the sector (sectors with a name only)."""
    present = sorted({s for s in cs.sectors if s is not None})
    return np.array([[1.0 if x == s else 0.0 for x in cs.sectors] for s in present])


def cvxpy_constraints(
    w: cp.Variable,
    cs: ConstraintSet,
    *,
    drop: frozenset[str] = frozenset(),
    relaxed: Mapping[str, float] | None = None,
) -> dict[str, list[cp.Constraint]]:
    """The constraints on `w` (one entry per `cs.symbols`) by family: `box` (the exact bounds,
    as they are), then the risk caps `single_long`, `single_short`, `adv`, `gross`, `net_min`,
    `net_max`, `beta_min`, `beta_max`, `sector`, `style` (one per style), `turnover` and `vol`,
    moved inward by the margin (R4.1). The number of constraints does not grow with the names.
    `drop` leaves whole families out; `relaxed` maps a soft limit's report name to its new
    value (finite and not below the true limit, else `ValueError`).
    """
    unknown = sorted(drop - _FAMILIES)
    if unknown:
        raise ValueError(f"unknown constraint families to drop: {unknown}")
    relaxed = relaxed or {}
    _check_relaxed(cs, relaxed)

    out: dict[str, list[cp.Constraint]] = {}
    box: list[cp.Constraint] = []
    low, high = np.flatnonzero(np.isfinite(cs.lower)), np.flatnonzero(np.isfinite(cs.upper))
    if low.size:
        box.append(w[low] >= cs.lower[low])
    if high.size:
        box.append(w[high] <= cs.upper[high])
    if box:
        out["box"] = box
    if cs.single_long is not None and "single_long" not in drop:
        out["single_long"] = [w <= np.maximum(cs.single_long - _MARGIN, 0.0)]
    if cs.single_short is not None and "single_short" not in drop:
        out["single_short"] = [w >= -np.maximum(cs.single_short - _MARGIN, 0.0)]
    if cs.adv_cap is not None and "adv" not in drop:
        rows = np.flatnonzero(np.isfinite(cs.adv_cap))
        if rows.size:
            cap = np.maximum(cs.adv_cap[rows] - _MARGIN, 0.0)
            out["adv"] = [w[rows] <= cap, w[rows] >= -cap]
    if cs.gross is not None and "gross" not in drop:
        out["gross"] = [cp.norm1(w) <= _upper_inward(cs.gross)]
    net_min, net_max = _band(cs.net_min, cs.net_max)
    if net_min is not None and "net_min" not in drop:
        out["net_min"] = [cp.sum(w) >= net_min]
    if net_max is not None and "net_max" not in drop:
        out["net_max"] = [cp.sum(w) <= net_max]
    beta_min, beta_max = _band(cs.beta_min, cs.beta_max)
    if beta_min is not None and "beta_min" not in drop:
        out["beta_min"] = [cs.betas @ w >= beta_min]
    if beta_max is not None and "beta_max" not in drop:
        out["beta_max"] = [cs.betas @ w <= beta_max]
    if cs.sector_cap is not None and "sector" not in drop:
        matrix = _sector_matrix(cs)
        if matrix.size:
            out["sector"] = [cp.abs(matrix @ w) <= _upper_inward(cs.sector_cap)]
    for name, (value, limit) in soft_expressions(w, cs).items():
        family = name.split(":", 1)[0]
        if family not in drop:
            out.setdefault(family, []).append(value <= _upper_inward(relaxed.get(name, limit)))
    if cs.vol_cap is not None and "vol" not in drop:
        form = cs.form
        parts = cp.hstack([(form.g @ form.x.T) @ w, cp.multiply(form.specific_vol, w)])
        out["vol"] = [cp.norm(parts, 2) <= cs.vol_cap * (1.0 - _MARGIN)]
    return out


def _vector(weights: pd.Series, cs: ConstraintSet) -> np.ndarray:
    """`weights` over `cs.symbols`; a non-zero weight outside them cannot be judged."""
    if weights.index.has_duplicates:
        raise ValueError("duplicate symbols in weights")
    if not np.isfinite(weights.to_numpy(dtype="float64")).all():
        raise ValueError("weights must be finite")
    outside = sorted(set(weights[weights != 0.0].index) - set(cs.symbols))
    if outside:
        raise ValueError(f"weights in names outside the constraint set: {outside[:10]}")
    return weights.reindex(list(cs.symbols)).fillna(0.0).to_numpy(dtype="float64")


@dataclass(frozen=True)
class _Measure:
    """One risk limit against one book: `value` and `limit` in the limit's units; `floor` when
    the limit is a lower one; `position` the name's own weight for a per-name limit."""

    name: str
    value: float
    limit: float
    floor: bool = False
    position: float | None = None


def _measures(w: np.ndarray, cs: ConstraintSet, relaxed: Mapping[str, float]) -> list[_Measure]:
    """Every risk limit the set has, at its true (or relaxed) value."""
    index = pd.Index(cs.symbols, name="symbol")
    weights = pd.Series(w, index=index)
    summary = exposure_summary(
        weights,
        betas=None if cs.betas is None else pd.Series(cs.betas, index=index),
        sectors=pd.Series(list(cs.sectors), index=index, dtype=object),
    )
    out: list[_Measure] = []
    if cs.gross is not None:
        out.append(_Measure("gross", summary.gross, cs.gross))
    if cs.net_min is not None:
        out.append(_Measure("net_min", summary.net, cs.net_min, floor=True))
    if cs.net_max is not None:
        out.append(_Measure("net_max", summary.net, cs.net_max))
    beta = summary.beta_adjusted_net
    if beta is not None and cs.beta_min is not None:
        out.append(_Measure("beta_min", beta, cs.beta_min, floor=True))
    if beta is not None and cs.beta_max is not None:
        out.append(_Measure("beta_max", beta, cs.beta_max))
    for i, symbol in enumerate(cs.symbols):
        x = float(w[i])
        if cs.single_long is not None:
            out.append(_Measure(f"single_long:{symbol}", x, float(cs.single_long[i]), position=x))
        if cs.single_short is not None:
            out.append(
                _Measure(f"single_short:{symbol}", -x, float(cs.single_short[i]), position=-x)
            )
        if cs.adv_cap is not None and not cs.adv_unusable[i]:
            out.append(_Measure(f"adv:{symbol}", abs(x), float(cs.adv_cap[i]), position=abs(x)))
    if cs.sector_cap is not None and summary.sector_net is not None:
        for sector, net in summary.sector_net.items():
            if sector != UNCLASSIFIED:
                out.append(_Measure(f"sector:{sector}", abs(float(net)), cs.sector_cap))
    if cs.style_cap is not None:
        exposures = factor_exposures(cs.model, weights)
        for style in cs.styles:
            name = f"style:{style}"
            out.append(
                _Measure(name, abs(float(exposures[style])), relaxed.get(name, cs.style_cap))
            )
    if cs.turnover_cap is not None:
        turnover = float(np.abs(w - cs.w0).sum()) + cs.turnover_offset
        out.append(_Measure("turnover", turnover, relaxed.get("turnover", cs.turnover_cap)))
    if cs.vol_cap is not None:
        out.append(_Measure("vol", cs.form.vol(w), cs.vol_cap))
    return out


def _exact_breaches(w: np.ndarray, cs: ConstraintSet) -> list[Breach]:
    """The exact bounds `w` leaves: shortability, the unusable-ADV bound and the boxes."""
    out: list[Breach] = []

    def outside(name: str, x: float, low: float, high: float, detail: str) -> None:
        if x < low - _CHECK_TOL:
            out.append(Breach(limit=name, value=x, threshold=low, detail=detail))
        elif x > high + _CHECK_TOL:
            out.append(Breach(limit=name, value=x, threshold=high, detail=detail))

    for i, symbol in enumerate(cs.symbols):
        x, held = float(w[i]), float(cs.w0[i])
        if cs.not_shortable[i]:
            outside("shortability", x, 0.0, math.inf, symbol)
        if cs.short_unknown[i]:
            outside("shortability", x, min(held, 0.0), math.inf, symbol)
        if cs.adv_cap is not None and cs.adv_unusable[i]:
            outside(f"adv:{symbol}", x, min(held, 0.0), max(held, 0.0), "no usable ADV")
        outside(f"box:{symbol}", x, float(cs.box_lower[i]), float(cs.box_upper[i]), "")
    return out


def check_constraints(
    weights: pd.Series, cs: ConstraintSet, *, relaxed: Mapping[str, float] | None = None
) -> tuple[Breach, ...]:
    """Every limit of `cs` that `weights` (NAV fractions by symbol) breaks by more than
    `_CHECK_TOL`, at the true limits, or at `relaxed[name]` for a soft limit (finite and not
    below the true limit, else `ValueError`)."""
    _check_relaxed(cs, relaxed or {})
    w = _vector(weights, cs)
    out = [
        Breach(limit=m.name, value=m.value, threshold=m.limit)
        for m in _measures(w, cs, relaxed or {})
        if (m.value < m.limit - _CHECK_TOL if m.floor else m.value > m.limit + _CHECK_TOL)
    ]
    return (*out, *_exact_breaches(w, cs))


def active_constraints(weights: pd.Series, cs: ConstraintSet) -> tuple[str, ...]:
    """The risk limits `weights` sits on (within `_BIND_TOL` of the true limit), by report
    name. Never a pin, a box or shortability, and no per-name limit for a name not held."""
    return tuple(
        m.name
        for m in _measures(_vector(weights, cs), cs, {})
        if abs(m.value - m.limit) <= _BIND_TOL and (m.position is None or m.position > _ZERO_TOL)
    )
