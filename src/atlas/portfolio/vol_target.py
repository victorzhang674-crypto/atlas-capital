"""The optimiser's risk numbers (Stage 42): the vol target, the pods' vol budgets, and what it
reads from the risk model.

Units: weights are fractions of NAV (shorts negative). Volatilities and the covariance here
are **annual** (a fraction per year); the risk model is daily and is multiplied by
`quant.features.sessions_per_year` (P). With `F` the daily factor covariance, `D` the daily
specific variances and `G'G = P F`:

    Sigma = P (X F X' + D),   sigma(w) = || [G X'w ; sqrt(P D) w] ||

* **Fund target:** `t = limits.target_vol_annual x regime.risk_scalar`.
* **Budgets:** a pod's budget `b` is a share of the fund's **variance**: `sigma_p = sqrt(b) t`,
  so uncorrelated pods at budget add up to exactly `t`.
* **Effective target:** `t_eff = sqrt(sum_p min(sigma(w_p), sigma_p)^2)`: a budget a pod does
  not use is not handed to another pod, and hedging pods leave the fund below `t`.
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from atlas.core.config import AtlasConfig, LimitsConfig
from atlas.core.errors import DataError, LookAheadError
from atlas.quant.regime.state import RegimeState
from atlas.quant.risk_model.analytics import portfolio_risk
from atlas.quant.risk_model.factor_model import RiskModel

_EIG_TOL = 1e-12
"""Numerical tolerance, not a business threshold: an eigenvalue of the factor covariance down to
this multiple of the largest one below zero is rounding and is read as 0; anything lower means
the matrix is not a covariance."""
_BUDGET_TOL = 1e-9
"""Numerical tolerance: how far the sum of the pods' budgets may pass 1 by rounding."""


@dataclass(frozen=True, eq=False)
class FactorForm:
    """The annual covariance of some names in factor form (module docstring): `x` (N x K) their
    exposures, `g` (K x K) with `g'g = P F`, and `specific_vol` (N) = `sqrt(P D)`, an annual
    fraction. The arrays are read-only and follow the symbols `factor_form` was given."""

    x: np.ndarray
    g: np.ndarray
    specific_vol: np.ndarray

    def vol(self, weights: np.ndarray) -> float:
        """Annual volatility (a fraction) of `weights`, NAV fractions in the form's name order."""
        if weights.shape != self.specific_vol.shape:
            raise ValueError(
                f"vol needs one weight per name: {self.specific_vol.shape[0]} names, "
                f"weights of shape {weights.shape}"
            )
        factor = self.g @ (self.x.T @ weights)
        specific = self.specific_vol * weights
        return math.sqrt(float(factor @ factor) + float(specific @ specific))


def _read_only(array: np.ndarray) -> np.ndarray:
    array.setflags(write=False)
    return array


def _refuse_duplicates(symbols: Sequence[str]) -> None:
    if len(set(symbols)) != len(symbols):
        raise ValueError("duplicate symbols")


def factor_form(model: RiskModel, symbols: Sequence[str], *, periods: int) -> FactorForm:
    """The annual factor form of `symbols` under `model`, `periods` sessions a year.

    `g` comes from an eigendecomposition, so a rank-deficient factor covariance works where a
    Cholesky factor would not. A name the model does not cover, or a factor covariance that is
    not positive semi-definite, raises `DataError`; a repeated symbol raises `ValueError`
    (each copy would carry its own specific risk and understate the vol)."""
    _refuse_duplicates(symbols)
    if periods < 1:
        raise ValueError(f"periods must be at least 1, got {periods}")
    rows = model.positions(symbols)
    values, vectors = np.linalg.eigh(periods * model.f)
    tolerance = _EIG_TOL * max(float(values.max(initial=0.0)), 0.0)
    if float(values.min(initial=0.0)) < -tolerance:
        raise DataError(
            "the factor covariance is not positive semi-definite: "
            f"smallest annual eigenvalue {values.min():.3g}"
        )
    g = np.sqrt(np.clip(values, 0.0, None))[:, None] * vectors.T
    return FactorForm(
        x=_read_only(model.x[rows].copy()),
        g=_read_only(g),
        specific_vol=_read_only(np.sqrt(periods * model.d[rows])),
    )


def ex_ante_vol(model: RiskModel, weights: pd.Series, *, config: AtlasConfig) -> float:
    """Annual ex-ante volatility (a fraction) of `weights` (NAV fractions indexed by symbol), as
    `atlas.quant.risk_model.analytics.portfolio_risk` measures it. A non-zero weight in a name
    the model does not cover raises `DataError`. With a singular factor covariance, a
    factor-neutral book can round to a tiny negative factor variance, and `portfolio_risk` then
    raises `ValueError` (it fails safe; a well-conditioned model does not reach it)."""
    return portfolio_risk(model, weights).annual_vol(config=config)


def benchmark_betas(model: RiskModel, symbols: Sequence[str], benchmark: str) -> pd.Series:
    """Each name's beta to `benchmark` under the risk model, `Sigma_{i,b} / Sigma_{b,b}`
    (dimensionless; the benchmark's own is 1). The benchmark and every symbol must be in the
    model (`DataError`); a repeated symbol raises `ValueError`."""
    _refuse_duplicates(symbols)
    rows = model.positions(symbols)
    b = model.positions((benchmark,))[0]
    cov = model.x[rows] @ (model.f @ model.x[b]) + np.where(rows == b, model.d[b], 0.0)
    variance = float(model.x[b] @ model.f @ model.x[b] + model.d[b])
    return pd.Series(cov / variance, index=pd.Index(list(symbols), name="symbol"), name="beta")


def target_vol(limits: LimitsConfig, regime: RegimeState, *, as_of: date) -> float:
    """The fund's annual vol target on `as_of` (a fraction): `limits.target_vol_annual` times
    the regime's `risk_scalar`.

    The regime must be the one of `as_of`: a later one, or one that read data of `as_of` or
    after, raises `LookAheadError`; an earlier one raises `DataError`."""
    if regime.as_of > as_of:
        raise LookAheadError(f"the regime is dated {regime.as_of}, after the decision day {as_of}")
    if regime.data_date >= as_of:
        raise LookAheadError(
            f"the regime read data of {regime.data_date}, not before the decision day {as_of}"
        )
    if regime.as_of < as_of:
        raise DataError(f"the regime is dated {regime.as_of}, not the decision day {as_of}")
    return limits.target_vol_annual * regime.risk_scalar


def pod_vol_budgets(budgets: Mapping[str, float], fund_target: float) -> dict[str, float]:
    """Each pod's annual vol budget, `sqrt(b) x fund_target`, from its share `b` of the fund's
    variance. Shares are in [0, 1] and sum to at most 1, pod names are unique ignoring case,
    and `fund_target` is a finite non-negative fraction; else `ValueError`."""
    if not (math.isfinite(fund_target) and fund_target >= 0):
        raise ValueError(f"fund_target must be finite and not negative, got {fund_target}")
    if len({pod.strip().casefold() for pod in budgets}) != len(budgets):
        raise ValueError(f"pod names must be unique ignoring case: {sorted(budgets)}")
    for pod, budget in budgets.items():
        if not 0.0 <= budget <= 1.0:
            raise ValueError(f"the risk budget of pod {pod!r} must be in [0, 1], got {budget}")
    total = math.fsum(budgets.values())
    if total > 1.0 + _BUDGET_TOL:
        raise ValueError(f"the pods' risk budgets sum to {total}, more than 1")
    return {pod: math.sqrt(budget) * fund_target for pod, budget in budgets.items()}


def effective_target(pod_vols: Mapping[str, float], pod_budgets: Mapping[str, float]) -> float:
    """The annual vol the fund book is held to: `sqrt(sum_p min(vol_p, budget_p)^2)` over the
    pods of `pod_vols`, each a finite non-negative annual fraction with a vol budget in
    `pod_budgets` (else `ValueError`). No pods give 0."""
    squares: list[float] = []
    for pod, vol in pod_vols.items():
        budget = pod_budgets.get(pod)
        if budget is None:
            raise ValueError(f"pod {pod!r} has a vol but no vol budget")
        if not all(math.isfinite(v) and v >= 0 for v in (vol, budget)):
            raise ValueError(
                f"pod {pod!r}: vol and vol budget must be finite and not negative, "
                f"got {vol} and {budget}"
            )
        squares.append(min(vol, budget) ** 2)
    return math.sqrt(math.fsum(squares))
