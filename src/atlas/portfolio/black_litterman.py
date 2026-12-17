"""Black-Litterman: pod views to expected returns (Stage 41; spec §1.3 and §10).

**Units.** Every return, prior, view and covariance in this module is **annual and arithmetic**:
a fraction per year (0.05 = 5%), covariances in (fraction per year) squared, weights fractions
of NAV. Views must be converted to that basis before they reach the maths (`atlas.portfolio.
views.arithmetic_annual`).

**The maths** (He and Litterman 1999, gain form). The prior is mu ~ N(pi, tau Sigma). The views
are P mu = Q + e, e ~ N(0, Omega), with Omega diagonal. With `A = P tau Sigma P' + Omega`:

    G        = tau Sigma P' A+
    mu_BL    = pi + G (Q - P pi)
    M        = tau Sigma - G P tau Sigma         (the posterior covariance of the mean)
    Sigma_BL = Sigma + M

`A+` is an eigen pseudo-inverse with an *absolute* cut-off on the prior's scale: eigenvalues of
A at or below `PSEUDO_INVERSE_RTOL x lambda_max(P tau Sigma P')` count as zero. It equals the
inverse when A is well-conditioned on that scale, and it gives the limit Omega -> 0 when
certain views coincide. A cut-off relative to A itself would let one near-zero-confidence view
erase a certain one. numpy only (no scipy).
"""

import math
from collections import defaultdict
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from types import MappingProxyType

import numpy as np
import pandas as pd
from numpy.typing import NDArray

from atlas.core.calendar import TradingCalendar
from atlas.core.config import AtlasConfig, load_config
from atlas.core.errors import ConfigError, DataError, LookAheadError
from atlas.core.logging import get_logger
from atlas.core.types import ExpectedReturns, PodProposal
from atlas.portfolio.views import DroppedView, PlacedView, ViewBasis, collect_views
from atlas.quant.alpha.calibration import grinold_alpha
from atlas.quant.risk_model.factor_model import MARKET, STYLE_NAMES, RiskModel, _per_listing
from atlas.quant.risk_model.loader import StyleInputs

_log = get_logger(__name__)

Array = NDArray[np.float64]

PSEUDO_INVERSE_RTOL = 1e-12
"""Numerical tolerance, not a business threshold (so not a config key): eigenvalues of
`P tau Sigma P' + Omega` at or below this times `lambda_max(P tau Sigma P')` are treated as 0."""

SECTOR_DUMMY_ATOL = 1e-9
"""Numerical tolerance, not a business threshold: how far, as an absolute gap in the risk model's
dimensionless sector-exposure dummy (0 or 1), an exposure may sit from 1.0 and still count as
"in that sector"."""


@dataclass(frozen=True)
class Posterior:
    """The Black-Litterman posterior (annual, arithmetic).

    `mu`: the posterior mean, shape (n,). `cov_mean`: M, the posterior covariance of the
    mean, (n, n), exactly symmetric and positive semi-definite. `gain`: G, (n, k), so that
    `mu = prior + gain @ (q - p @ prior)`. The covariance to hand an optimiser is
    `sigma + cov_mean`.
    """

    mu: Array
    cov_mean: Array
    gain: Array


def _finite(name: str, a: Array) -> None:
    if not np.all(np.isfinite(a)):
        raise ValueError(f"{name} must be finite")


def _check_square(name: str, sigma: Array, n: int) -> None:
    if sigma.shape != (n, n):
        raise ValueError(f"{name} must have shape ({n}, {n}), got {sigma.shape}")


def risk_aversion(sigma: Array, w_mkt: Array, sharpe: float) -> float:
    """The market's risk aversion delta = sharpe / sigma_mkt.

    `sigma`: annual covariance (n, n); `w_mkt`: market weights (fractions, n); `sharpe`: the
    market's annual Sharpe ratio, > 0. sigma_mkt = sqrt(w' Sigma w) is the market's annual
    volatility (a fraction). With this delta the market premium delta x sigma_mkt^2 equals
    `sharpe x sigma_mkt`. Raises `ValueError` for a non-positive or non-finite Sharpe ratio or a
    market of zero variance.
    """
    if not np.isfinite(sharpe) or sharpe <= 0:
        raise ValueError(f"sharpe must be a positive finite number, got {sharpe}")
    variance = _market_variance(sigma, w_mkt)
    return float(sharpe / np.sqrt(variance))


def _market_variance(sigma: Array, w_mkt: Array) -> float:
    w = np.asarray(w_mkt, dtype=float)
    s = np.asarray(sigma, dtype=float)
    _check_square("sigma", s, w.shape[0])
    _finite("sigma", s)
    _finite("w_mkt", w)
    variance = float(w @ s @ w)
    if not variance > 0:
        raise ValueError(f"the market has no variance ({variance})")
    return variance


def equilibrium_prior(sigma: Array, w_mkt: Array, delta: float) -> Array:
    """The equilibrium excess returns pi = delta Sigma w_mkt (annual fractions, shape (n,))."""
    s = np.asarray(sigma, dtype=float)
    w = np.asarray(w_mkt, dtype=float)
    _check_square("sigma", s, w.shape[0])
    _finite("sigma", s)
    _finite("w_mkt", w)
    if not np.isfinite(delta):
        raise ValueError("delta must be finite")
    return np.asarray(delta * (s @ w), dtype=float)


def market_betas(sigma: Array, w_mkt: Array) -> Array:
    """Each name's beta to the market portfolio: beta = Sigma w / (w' Sigma w), shape (n,).

    The cap-weighted mean of the betas is 1. Raises `ValueError` for a market of zero variance.
    """
    variance = _market_variance(sigma, w_mkt)
    s = np.asarray(sigma, dtype=float)
    w = np.asarray(w_mkt, dtype=float)
    return np.asarray((s @ w) / variance, dtype=float)


def _pseudo_inverse(a: Array, scale: float) -> Array:
    """Eigen pseudo-inverse of the symmetric `a`, zeroing eigenvalues <= `scale`."""
    values, vectors = np.linalg.eigh((a + a.T) / 2)
    inverse = np.zeros_like(values)
    keep = values > scale
    inverse[keep] = 1.0 / values[keep]
    return np.asarray((vectors * inverse) @ vectors.T, dtype=float)


def bl_posterior(
    prior: Array, sigma: Array, p: Array, q: Array, omega: Array, *, tau: float
) -> Posterior:
    """The Black-Litterman posterior mean and covariance of the mean (module docstring).

    `prior`: pi, annual expected returns (n,). `sigma`: annual covariance (n, n). `p`: the
    pick matrix (k, n). `q`: the views' annual returns (k,), on the basis of the rows of `p`.
    `omega`: the views' error variances (k,), annual-return squared, >= 0 (0 is a certain
    view). `tau` > 0: the uncertainty of the prior. With k = 0 the posterior is the prior and
    `cov_mean` is tau x Sigma. Raises `ValueError` for inconsistent shapes, non-finite
    entries, a negative variance or a bad tau.
    """
    pi = np.asarray(prior, dtype=float)
    s = np.asarray(sigma, dtype=float)
    pm = np.asarray(p, dtype=float)
    qv = np.asarray(q, dtype=float)
    om = np.asarray(omega, dtype=float)
    if not np.isfinite(tau) or tau <= 0:
        raise ValueError(f"tau must be a positive finite number, got {tau}")
    if pi.ndim != 1:
        raise ValueError(f"prior must be a vector, got shape {pi.shape}")
    n = pi.shape[0]
    _check_square("sigma", s, n)
    if pm.ndim != 2 or pm.shape[1] != n:
        raise ValueError(f"p must have shape (k, {n}), got {pm.shape}")
    k = pm.shape[0]
    if qv.shape != (k,):
        raise ValueError(f"q must have shape ({k},), got {qv.shape}")
    if om.shape != (k,):
        raise ValueError(f"omega must be the diagonal, shape ({k},), got {om.shape}")
    for name, a in (("prior", pi), ("sigma", s), ("p", pm), ("q", qv), ("omega", om)):
        _finite(name, a)
    if np.any(om < 0):
        raise ValueError("omega must be non-negative")
    tau_sigma = tau * (s + s.T) / 2
    if k == 0:
        return Posterior(mu=pi.copy(), cov_mean=tau_sigma, gain=np.zeros((n, 0)))
    pts = pm @ tau_sigma  # (k, n)
    prior_cov = pts @ pm.T  # P tau Sigma P'
    a = prior_cov + np.diag(om)
    scale = PSEUDO_INVERSE_RTOL * float(np.max(np.linalg.eigvalsh((prior_cov + prior_cov.T) / 2)))
    gain = pts.T @ _pseudo_inverse(a, scale)  # tau Sigma P' A+
    mu = pi + gain @ (qv - pm @ pi)
    m = tau_sigma - gain @ pts
    m = (m + m.T) / 2
    return Posterior(mu=mu, cov_mean=m, gain=gain)


def idzorek_omega(p: Array, sigma: Array, confidence: Array, *, tau: float) -> Array:
    """Idzorek's confidence-to-uncertainty map: omega_k = tau (1 - c_k) / c_k x p_k Sigma p_k'.

    `p`: the pick matrix (k, n). `sigma`: annual covariance (n, n). `confidence`: c_k in
    (0, 1], shape (k,): 1 is a certain view (omega 0), and a small c a nearly worthless one.
    `tau` > 0: the prior's uncertainty. Returns the diagonal of Omega (k,), annual-return
    squared. For a single view in isolation, the posterior mean and the tilt `(delta Sigma)^-1
    (mu - pi)` move exactly the fraction c of the way from the prior to the 100% posterior;
    with several views this is only approximate, because Omega ignores the correlation
    between views. tau cancels out of the posterior mean under this Omega (it still scales the
    posterior covariance of the mean). Raises `ValueError` for a confidence outside (0, 1] or
    not finite, bad shapes or tau, or an omega that is not finite (a confidence so small that
    omega overflows).
    """
    pm = np.asarray(p, dtype=float)
    s = np.asarray(sigma, dtype=float)
    c = np.asarray(confidence, dtype=float)
    if not np.isfinite(tau) or tau <= 0:
        raise ValueError(f"tau must be a positive finite number, got {tau}")
    if pm.ndim != 2:
        raise ValueError(f"p must be a matrix, got shape {pm.shape}")
    _check_square("sigma", s, pm.shape[1])
    if c.shape != (pm.shape[0],):
        raise ValueError(f"confidence must have shape ({pm.shape[0]},), got {c.shape}")
    _finite("p", pm)
    _finite("sigma", s)
    if not np.all(np.isfinite(c)) or np.any(c <= 0) or np.any(c > 1):
        raise ValueError(f"confidence must be finite and in (0, 1], got {c.tolist()}")
    variance = np.einsum("ki,ij,kj->k", pm, (s + s.T) / 2, pm)
    with np.errstate(over="ignore", invalid="ignore"):
        omega = tau * (1.0 - c) / c * variance
    if not np.all(np.isfinite(omega)):
        raise ValueError("omega is not finite: a confidence is too small")
    return np.asarray(omega, dtype=float)


# --- from pod views to expected returns (Stage 41, plan R5-R15) --------------------------------


def market_weights(
    market: StyleInputs, symbols: Sequence[str], etfs: Collection[str]
) -> tuple[pd.Series, tuple[str, ...]]:
    """Market-cap weights of `symbols` (fractions summing to 1), from **per-listing** caps.

    `market.caps` carries a company's whole cap on each of its listings, and `market.classes`
    the number of listings, so a listing's cap is `cap / classes` (as the risk model does):
    GOOGL and GOOG together weigh as one company. ETFs (`etfs`) have no cap weight (0.0). A
    stock without a positive finite cap gets weight 0 and is returned in the sorted tuple of
    `no_cap` names. Raises `DataError` when no stock has a usable cap.
    """
    stocks = [s for s in symbols if s not in set(etfs)]
    caps = market.caps.reindex(stocks).astype("float64")
    per_listing, _ = _per_listing(caps, market.classes)
    usable = np.isfinite(per_listing) & (per_listing > 0)
    if not bool(usable.any()):
        raise DataError("no usable market cap among the universe's stocks")
    weights = pd.Series(0.0, index=list(symbols), dtype="float64")
    total = float(per_listing[usable].sum())
    weights.loc[usable.index[usable]] = per_listing[usable] / total
    return weights, tuple(sorted(usable.index[~usable]))


def momentum_tilt(
    model: RiskModel, symbols: Sequence[str], ic: float, *, horizon: int, periods: int
) -> pd.Series:
    """The momentum tilt on the prior: Grinold's `ic x sigma_spec x z x sqrt(P / h)`, an annual
    arithmetic return (fraction) per name of `symbols`.

    `z` is the risk model's `momentum` style exposure, `sigma_spec` the annualised specific
    volatility `sqrt(P x d)`, `horizon` h the IC's horizon in sessions and `periods` P the
    sessions per year. ETFs get 0 (their exposures are time-series betas). `ic` = 0 turns the
    tilt off. A model without a `momentum` factor with `ic` != 0 raises `ConfigError`. The
    tilt's cross-sectional mean is not 0.
    """
    out = pd.Series(0.0, index=list(symbols), dtype="float64")
    if ic == 0.0:
        return out
    if "momentum" not in model.factors:
        raise ConfigError(
            "the risk model has no 'momentum' factor but portfolio.black_litterman.momentum_ic "
            f"is {ic}; set it to 0 or use a model with the momentum style"
        )
    stocks = [s for s in symbols if s not in set(model.etfs)]
    z = model.exposures["momentum"].reindex(stocks)
    sigma = (model.specific_var.reindex(stocks) * periods) ** 0.5
    alpha = grinold_alpha(z, ic, sigma, horizon=horizon, periods=periods)
    out.loc[stocks] = alpha.to_numpy()
    return out


def sectors_of(model: RiskModel, symbols: Sequence[str]) -> pd.Series:
    """Each name's sector (the model's sector factor whose exposure is 1), None for an ETF.

    The sector columns are the model's factors that are neither `market` nor a style, found
    by name. A stock must have exactly one sector exposure equal to 1, else `DataError`.
    """
    sector_cols = [f for f in model.factors if f != MARKET and f not in STYLE_NAMES]
    exposures = model.exposures[sector_cols] if sector_cols else None
    out: dict[str, str | None] = {}
    for sym in symbols:
        if sym in set(model.etfs):
            out[sym] = None
            continue
        row = exposures.loc[sym] if exposures is not None else pd.Series(dtype="float64")
        hot = [c for c in row.index if math.isclose(float(row[c]), 1.0, abs_tol=SECTOR_DUMMY_ATOL)]
        if len(hot) != 1:
            raise DataError(f"{sym}: expected exactly one sector exposure equal to 1, got {hot}")
        out[sym] = str(hot[0])
    return pd.Series(out, index=list(symbols), dtype="object")


@dataclass(frozen=True)
class BLView:
    """A view as the maths used it (annual arithmetic returns).

    `q_raw`, `q_arith`, `q_clipped`: the contract return, on the arithmetic basis, and clipped
    at `max_abs_mu`. `q_placed`: on the prior's basis (`total`: `q_clipped - r_f - beta x
    premium`; else `q_clipped`). `q_effective`: after the short-horizon shrink toward the
    prior's value of the same portfolio, `prior_value = p . pi`. `confidence_raw`, `trust`,
    `confidence` (effective, used for Omega), `capped`, `horizon_factor` as in `PlacedView`.
    `beta`: the size b of the market hedge in the view's row (`p = ... - b x w_mkt`) when it
    was market-hedged, else None: `total`: the name's beta; `sector_relative`: its beta less the
    mean beta of its sector.
    """

    pod: str
    ticker: str
    basis: ViewBasis
    horizon_days: int
    q_raw: float
    q_arith: float
    q_clipped: float
    clipped: bool
    q_placed: float
    q_effective: float
    prior_value: float
    confidence_raw: float
    trust: float
    confidence: float
    capped: bool
    horizon_factor: float
    beta: float | None


@dataclass(frozen=True, eq=False)
class BLResult:
    """What `expected_returns` returns (all returns annual arithmetic fractions).

    `expected`: the contract (mu and the source contributions; a pod's contribution is its share
    of the **joint** posterior, including coupling with the other pods' views through A+, not the
    posterior that pod would give alone). `symbols`: the names that got
    a mu, in universe order. `prior`: pi including the momentum tilt, `tilt`: the tilt alone,
    `mu_bl`: the posterior mean before the output clip. `sigma_bl`: Sigma + M, annual, exactly
    symmetric and positive definite; `cov_mean`: M. `pick`: the pick matrix (one row per placed
    view, in `views` order) and `gain`: G (names x views). `views`, `dropped`, `capped`,
    `clipped_views`, `clipped_names`: what was placed, left out (with reasons), capped at the
    confidence cap, and clipped at `max_abs_mu`. `views_by_pod`: tickers placed per pod.
    `horizon_days`: for each directly viewed name, the confidence-weighted mean horizon of its
    views (spillover-only names are absent). `uncovered`: universe names the model does not
    cover; `no_cap`: stocks without a usable cap. `delta`, `premium`, `beta`, `w_mkt`: the
    market's risk aversion, premium (delta x sigma_mkt^2), the names' betas and market
    weights, when computed (else None). `weight_pods` and `exit_pods`: pods that sent
    `target_weights` / `exits` (not views). `prior_only`: no view was placed, so mu is the
    prior: callers must treat it as "no new risk". `counts`: per pod, placed / capped /
    dropped_<reason>.
    """

    expected: ExpectedReturns
    symbols: tuple[str, ...]
    prior: pd.Series
    tilt: pd.Series
    mu_bl: pd.Series
    sigma_bl: pd.DataFrame
    cov_mean: pd.DataFrame
    pick: pd.DataFrame
    gain: pd.DataFrame
    views: tuple[BLView, ...]
    dropped: tuple[DroppedView, ...]
    capped: tuple[BLView, ...]
    clipped_views: tuple[BLView, ...]
    clipped_names: tuple[str, ...]
    views_by_pod: Mapping[str, tuple[str, ...]]
    horizon_days: Mapping[str, float]
    uncovered: tuple[str, ...]
    no_cap: tuple[str, ...]
    delta: float | None
    premium: float | None
    beta: pd.Series | None
    w_mkt: pd.Series | None
    weight_pods: tuple[str, ...]
    exit_pods: tuple[str, ...]
    prior_only: bool
    counts: Mapping[str, Mapping[str, int]]


def _check_times(
    model: RiskModel,
    market: StyleInputs | None,
    as_of: date,
    cfg_bl_max_age: int,
    calendar: TradingCalendar,
) -> None:
    if model.as_of >= as_of:
        raise LookAheadError(
            f"the risk model is dated {model.as_of}, not before the decision day {as_of}"
        )
    if market is not None and market.data_date >= as_of:
        raise LookAheadError(
            f"the market caps are dated {market.data_date}, not before the decision day {as_of}"
        )
    age = len(calendar.sessions(model.as_of + timedelta(days=1), as_of))
    if age > cfg_bl_max_age:
        raise DataError(
            f"the risk model is {age} sessions old (as of {model.as_of}); the limit is "
            f"{cfg_bl_max_age}"
        )


@dataclass(frozen=True)
class _Row:
    view: PlacedView
    p: Array
    q_placed: float
    beta: float | None


def _place(
    rows: Sequence[PlacedView],
    symbols: Sequence[str],
    *,
    sectors: pd.Series | None,
    beta: pd.Series | None,
    w_mkt: Array | None,
    premium: float,
    risk_free: float,
) -> tuple[list[_Row], list[DroppedView]]:
    """Place each view on the prior's basis (plan R7, D10); one that cannot be placed is dropped.

    `total`: `e_i - beta_i w_mkt`, `Q - r_f - beta_i x premium`. `sector_relative`: `e_i - the
    equal-weighted sector mean - b_i w_mkt`, `b_i = beta_i - the sector's mean beta`, Q
    unchanged. Both rows have `w_mkt' Sigma p = 0`. `excess`: `e_i`, Q unchanged.
    """
    n = len(symbols)
    index = {s: i for i, s in enumerate(symbols)}
    placed: list[_Row] = []
    dropped: list[DroppedView] = []
    for view in rows:
        i = index[view.ticker]
        p = np.zeros(n)
        p[i] = 1.0
        q = view.q_clipped
        b: float | None = None
        if view.basis is ViewBasis.TOTAL:
            assert beta is not None and w_mkt is not None  # guaranteed by the caller
            b = float(beta[view.ticker])
            p = p - b * w_mkt
            q = view.q_clipped - risk_free - b * premium
        elif view.basis is ViewBasis.SECTOR_RELATIVE:
            assert sectors is not None
            sector = sectors[view.ticker]
            if sector is None:
                dropped.append(DroppedView(view.pod, view.ticker, "no_sector"))
                continue
            peers = [index[s] for s in symbols if sectors[s] == sector]
            if len(peers) < 2:
                dropped.append(DroppedView(view.pod, view.ticker, "no_sector_peers"))
                continue
            p[peers] -= 1.0 / len(peers)
            # market-hedge the residual row (D10): b = beta_i - the sector's mean beta is the
            # size of the market exposure `s' Sigma w_mkt / (w_mkt' Sigma w_mkt)` of the sector
            # part s, so w_mkt' Sigma p = 0 and p . pi_eq = 0 exactly. Q is unchanged.
            assert beta is not None and w_mkt is not None  # guaranteed by the caller
            b = float(beta[view.ticker]) - float(np.mean(beta.to_numpy()[peers]))
            p = p - b * w_mkt
        placed.append(_Row(view, p, q, b))
    return placed, dropped


def expected_returns(
    proposals: Sequence[PodProposal],
    model: RiskModel,
    *,
    as_of: date,
    universe: Sequence[str],
    market: StyleInputs | None = None,
    trust: Mapping[str, float] | None = None,
    config: AtlasConfig | None = None,
    calendar: TradingCalendar | None = None,
) -> BLResult:
    """The pods' views blended with the prior into an expected return per name (Stage 41).

    `proposals`: at most one `PodProposal` per pod (their `target_weights` and `exits` are not
    views and are ignored). `model`: the risk model, a data date strictly before `as_of`, the
    decision day (`LookAheadError` otherwise, and `DataError` if older than
    `max_model_age_sessions`); its ETFs must come from a view at or before the model date.
    `universe`: the names that get a mu (required: pass the day's tradable names, never a stale
    snapshot's delisted ones); names the model does not cover are left out and listed.
    `market`: per-listing caps (a `StyleInputs` with `data_date` before `as_of`), needed for the
    `equilibrium` prior and for `total`- and `sector_relative`-basis views (both are
    market-hedged rows, plan D10). `trust`: pod id -> trust (missing pods get
    `default_trust`). `config`: default `load_config()`; `calendar`: default from the config.

    A view that cannot be placed is dropped with a reason, never guessed. With no placed view,
    mu is the prior and `prior_only` is True (a warning is logged): callers must keep the
    current book (no new risk). Raises `LookAheadError`, `DataError`, `ConfigError` or
    `ValueError` for inconsistent inputs (see the module docstring and `collect_views`).
    """
    cfg = config if config is not None else load_config()
    bl = cfg.portfolio.black_litterman
    periods = cfg.quant.features.sessions_per_year
    risk_free = cfg.quant.metrics.risk_free_annual
    cal = calendar if calendar is not None else TradingCalendar(config=cfg.calendar)
    _check_times(model, market, as_of, bl.max_model_age_sessions, cal)

    collected = collect_views(
        proposals,
        as_of=as_of,
        pods=cfg.pods,
        trust=trust,
        config=bl,
        calendar=cal,
        sessions_per_year=periods,
    )
    covered = set(model.symbols)
    symbols = tuple(dict.fromkeys(s for s in universe if s in covered))
    uncovered = tuple(dict.fromkeys(s for s in universe if s not in covered))
    in_universe = set(symbols)
    dropped: list[DroppedView] = list(collected.dropped)
    rows: list[PlacedView] = []
    for view in collected.rows:
        if view.ticker in in_universe:
            rows.append(view)
        else:
            dropped.append(DroppedView(view.pod, view.ticker, "not_in_universe"))

    n = len(symbols)
    tilt = momentum_tilt(
        model, symbols, bl.momentum_ic, horizon=bl.momentum_horizon_days, periods=periods
    )
    empty = pd.DataFrame(np.zeros((0, 0)))  # the covariances of an empty universe
    sigma_arr = np.zeros((n, n))
    if n:
        cov = model.cov(list(symbols)).to_numpy() * periods
        sigma_arr = (cov + cov.T) / 2

    needs_market = bl.prior == "equilibrium" or any(
        r.basis in (ViewBasis.TOTAL, ViewBasis.SECTOR_RELATIVE) for r in rows
    )
    w_mkt: pd.Series | None = None
    beta: pd.Series | None = None
    delta: float | None = None
    premium: float | None = None
    no_cap: tuple[str, ...] = ()
    if needs_market and n:
        if market is None:
            raise DataError(
                "market caps are needed (the equilibrium prior, or total or sector-relative "
                "views) but `market` was not given"
            )
        w_mkt, no_cap = market_weights(market, symbols, model.etfs)
        w = w_mkt.to_numpy()
        delta = risk_aversion(sigma_arr, w, bl.market_sharpe)
        premium = bl.market_sharpe * math.sqrt(float(w @ sigma_arr @ w))
        beta = pd.Series(market_betas(sigma_arr, w), index=list(symbols))
    pi_eq = np.zeros(n)
    if bl.prior == "equilibrium" and w_mkt is not None and delta is not None:
        pi_eq = equilibrium_prior(sigma_arr, w_mkt.to_numpy(), delta)
    pi = pi_eq + tilt.to_numpy()

    sectors = None
    if any(r.basis is ViewBasis.SECTOR_RELATIVE for r in rows):
        sectors = sectors_of(model, symbols)
    rows_placed, unplaced = _place(
        rows,
        symbols,
        sectors=sectors,
        beta=beta,
        w_mkt=None if w_mkt is None else w_mkt.to_numpy(),
        premium=premium or 0.0,
        risk_free=risk_free,
    )
    dropped.extend(unplaced)

    k = len(rows_placed)
    p_mat = np.vstack([r.p for r in rows_placed]) if k else np.zeros((0, n))
    p_pi = p_mat @ pi if k else np.zeros(0)
    s_factor = np.array([r.view.horizon_factor for r in rows_placed])
    q_eff = p_pi + s_factor * (np.array([r.q_placed for r in rows_placed]) - p_pi)
    conf = np.array([r.view.confidence for r in rows_placed])
    omega = idzorek_omega(p_mat, sigma_arr, conf, tau=bl.tau) if k else np.zeros(0)
    post = bl_posterior(pi, sigma_arr, p_mat, q_eff, omega, tau=bl.tau)
    surprise = q_eff - p_pi
    mu_final = np.clip(post.mu, -bl.max_abs_mu, bl.max_abs_mu)

    views = tuple(
        BLView(
            pod=r.view.pod,
            ticker=r.view.ticker,
            basis=r.view.basis,
            horizon_days=r.view.horizon_days,
            q_raw=r.view.q_raw,
            q_arith=r.view.q_arith,
            q_clipped=r.view.q_clipped,
            clipped=r.view.clipped,
            q_placed=r.q_placed,
            q_effective=float(q_eff[j]),
            prior_value=float(p_pi[j]),
            confidence_raw=r.view.confidence_raw,
            trust=r.view.trust,
            confidence=r.view.confidence,
            capped=r.view.capped,
            horizon_factor=r.view.horizon_factor,
            beta=r.beta,
        )
        for j, r in enumerate(rows_placed)
    )

    pod_terms: dict[str, Array] = {}
    for j, r in enumerate(rows_placed):
        term = post.gain[:, j] * surprise[j]
        pod_terms[r.view.pod] = pod_terms.get(r.view.pod, np.zeros(n)) + term
    clip_term = mu_final - post.mu
    contributions: dict[str, dict[str, float]] = {}
    for i, sym in enumerate(symbols):
        entry: dict[str, float] = {"prior": float(pi_eq[i])}
        if bl.momentum_ic != 0.0:
            entry["momentum"] = float(tilt.iloc[i])
        for pod in sorted(pod_terms):
            if pod_terms[pod][i] != 0.0:
                entry[pod] = float(pod_terms[pod][i])
        if clip_term[i] != 0.0:
            entry["clip"] = float(clip_term[i])
        contributions[sym] = entry
    expected = ExpectedReturns(
        as_of=as_of,
        mu={sym: float(mu_final[i]) for i, sym in enumerate(symbols)},
        source_contributions=contributions,
    )

    by_pod: dict[str, list[str]] = defaultdict(list)
    weighted: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for x in views:
        by_pod[x.pod].append(x.ticker)
        weighted[x.ticker].append((x.confidence, float(x.horizon_days)))
    horizon_days = {
        t: sum(c * h for c, h in ch) / sum(c for c, _ in ch) for t, ch in weighted.items()
    }
    counts: dict[str, dict[str, int]] = {}
    for x in views:
        entry_c = counts.setdefault(x.pod, {"placed": 0, "capped": 0})
        entry_c["placed"] += 1
        entry_c["capped"] += int(x.capped)
    for d in dropped:
        entry_c = counts.setdefault(d.pod, {"placed": 0, "capped": 0})
        key = f"dropped_{d.reason}"
        entry_c[key] = entry_c.get(key, 0) + 1

    prior_only = k == 0
    result = BLResult(
        expected=expected,
        symbols=symbols,
        prior=pd.Series(pi, index=list(symbols), dtype="float64"),
        tilt=tilt,
        mu_bl=pd.Series(post.mu, index=list(symbols), dtype="float64"),
        sigma_bl=pd.DataFrame(sigma_arr + post.cov_mean, index=list(symbols), columns=list(symbols))
        if n
        else empty,
        cov_mean=pd.DataFrame(post.cov_mean, index=list(symbols), columns=list(symbols))
        if n
        else empty,
        pick=pd.DataFrame(p_mat, columns=list(symbols)),
        gain=pd.DataFrame(post.gain, index=list(symbols)),
        views=views,
        dropped=tuple(dropped),
        capped=tuple(x for x in views if x.capped),
        clipped_views=tuple(x for x in views if x.clipped),
        clipped_names=tuple(sym for i, sym in enumerate(symbols) if clip_term[i] != 0.0),
        views_by_pod=MappingProxyType({p: tuple(t) for p, t in by_pod.items()}),
        horizon_days=MappingProxyType(horizon_days),
        uncovered=uncovered,
        no_cap=no_cap,
        delta=delta,
        premium=premium,
        beta=beta,
        w_mkt=w_mkt,
        weight_pods=collected.weight_pods,
        exit_pods=collected.exit_pods,
        prior_only=prior_only,
        counts=MappingProxyType({p: MappingProxyType(c) for p, c in counts.items()}),
    )
    _report(result, bl.prior)
    return result


def _report(result: BLResult, prior: str) -> None:
    reasons: dict[str, list[str]] = defaultdict(list)
    for d in result.dropped:
        reasons[d.pod].append(d.reason)
    for pod, why in sorted(reasons.items()):
        if result.counts[pod]["placed"] == 0:
            _log.warning("black_litterman.pod_without_views", pod=pod, reasons=sorted(set(why)))
    if result.prior_only:
        _log.warning("black_litterman.prior_only", names=len(result.symbols))
    dropped_by_reason: dict[str, int] = defaultdict(int)
    for d in result.dropped:
        dropped_by_reason[d.reason] += 1
    _log.info(
        "black_litterman.expected_returns",
        prior=prior,
        names=len(result.symbols),
        placed=len(result.views),
        dropped=dict(dropped_by_reason),
        capped=len(result.capped),
        clipped_views=len(result.clipped_views),
        clipped_names=len(result.clipped_names),
        delta=result.delta,
        uncovered=len(result.uncovered),
    )
