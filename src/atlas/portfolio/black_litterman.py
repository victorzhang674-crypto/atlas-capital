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

from dataclasses import dataclass

import numpy as np
from numpy.typing import NDArray

Array = NDArray[np.float64]

PSEUDO_INVERSE_RTOL = 1e-12
"""Numerical tolerance, not a business threshold (so not a config key): eigenvalues of
`P tau Sigma P' + Omega` at or below this times `lambda_max(P tau Sigma P')` are treated as 0."""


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
