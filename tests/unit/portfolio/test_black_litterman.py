"""Stage 41 Tasks 3-6: the Black-Litterman maths, the Idzorek mapping and `expected_returns`.

Task 3: the maths against He & Litterman (1999). The reference values come from
`artifacts/reference/he_litterman_reference.py` (mpmath at 50 digits in the precision form,
cross-checked with PyPortfolioOpt); the fixture holds its raw output and its provenance.
The paper's printed optimal-weights table could not be obtained (plan R3c): the weights
below are "computed from the paper's inputs; printed table not obtained".
Task 4: Idzorek's confidence mapping. Task 6: `expected_returns` on a synthetic risk model
with real factor names (`bl_world.py`).
"""

import json
import math
from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
from bl_world import (
    AS_OF,
    CAPS,
    ETFS,
    SECTOR_OF,
    STOCKS,
    SYMBOLS,
    risk_model,
    style_inputs,
)
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from structlog.testing import capture_logs

from atlas.agents.pods.base import proposal_id_for
from atlas.core.calendar import TradingCalendar
from atlas.core.config import AtlasConfig, BlackLittermanConfig, PortfolioConfig
from atlas.core.errors import ConfigError, DataError, LookAheadError
from atlas.core.types import ExpectedReturns, PodProposal, View
from atlas.portfolio.black_litterman import (
    BLResult,
    bl_posterior,
    equilibrium_prior,
    expected_returns,
    idzorek_omega,
    market_betas,
    market_weights,
    momentum_tilt,
    risk_aversion,
    sectors_of,
)
from atlas.quant.alpha.calibration import grinold_alpha
from atlas.quant.risk_model.factor_model import RiskModel

FIXTURE = json.loads((Path(__file__).parent / "fixtures" / "he_litterman_1999.json").read_text())

NAMES = ["AUS", "CAN", "FRA", "GER", "JAP", "UK", "USA"]
CORR = np.array(
    [
        [1, 0.488, 0.478, 0.515, 0.439, 0.512, 0.491],
        [0.488, 1, 0.664, 0.655, 0.310, 0.608, 0.779],
        [0.478, 0.664, 1, 0.861, 0.355, 0.783, 0.668],
        [0.515, 0.655, 0.861, 1, 0.354, 0.777, 0.653],
        [0.439, 0.310, 0.355, 0.354, 1, 0.405, 0.306],
        [0.512, 0.608, 0.783, 0.777, 0.405, 1, 0.652],
        [0.491, 0.779, 0.668, 0.653, 0.306, 0.652, 1],
    ]
)
VOL = np.array([0.160, 0.203, 0.248, 0.271, 0.210, 0.200, 0.187])
CAP = np.array([0.016, 0.022, 0.052, 0.055, 0.116, 0.124, 0.615])  # printed market weights
SIGMA = CORR * np.outer(VOL, VOL)
DELTA, TAU = 2.5, 0.05
# The paper's printed equilibrium returns (fractions), to 0.1 pp.
PRINTED_PI = np.array([0.039, 0.069, 0.084, 0.090, 0.043, 0.068, 0.076])

# View 1 (Germany vs the rest of Europe): the paper prints -0.295 FRA, +1 GER, -0.705 UK, which
# are the FRA and UK shares of their combined market weight; Q = 5%. View 2: +1 CAN, -1 USA,
# Q = 3%.
EUROPE = CAP[2] + CAP[5]
P = np.array(
    [
        [0, 0, -0.295, 1, 0, -0.705, 0],  # as printed (3 dp), the same P as the reference
        [0, 1, 0, 0, 0, 0, -1],
    ]
)
Q = np.array([0.05, 0.03])


def omega_he_litterman(p: np.ndarray, sigma: np.ndarray, tau: float) -> np.ndarray:
    """He & Litterman's Omega: the diagonal of P tau Sigma P' (Idzorek's form at c = 0.5)."""
    return np.diag(p @ (tau * sigma) @ p.T).copy()


def _arr(key: str) -> np.ndarray:
    return np.array(FIXTURE[key], dtype=float)


def _star(sigma_bl: np.ndarray, mu: np.ndarray) -> np.ndarray:
    return np.linalg.solve(DELTA * sigma_bl, mu)


# --- the inputs are the paper's -----------------------------------------------------------


def test_the_fixture_inputs_are_the_ones_in_this_file() -> None:
    assert np.max(np.abs(_arr("sigma") - SIGMA)) < 1e-15
    assert np.max(np.abs(_arr("w_mkt") - CAP)) == 0
    assert FIXTURE["delta"] == DELTA and FIXTURE["tau"] == TAU
    assert FIXTURE["names"] == NAMES


def test_p_is_pinned_by_the_papers_own_text() -> None:
    # The printed European weights -0.295 / -0.705 are the FRA and UK cap shares (3 dp).
    assert round(CAP[2] / EUROPE, 3) == 0.295
    assert round(CAP[5] / EUROPE, 3) == 0.705
    assert np.allclose(P[0, [2, 5]], [-CAP[2] / EUROPE, -CAP[5] / EUROPE], atol=5e-4)
    assert np.max(np.abs(P - _arr("P"))) == 0  # the reference used this exact P
    assert P[0, 3] == 1 and P[1, 1] == 1 and P[1, 6] == -1
    assert np.count_nonzero(P[0]) == 3 and np.count_nonzero(P[1]) == 2
    assert Q.tolist() == [0.05, 0.03]
    assert abs(P[0].sum()) < 1e-12 and P[1].sum() == 0  # relative views


# --- (a) pi pins Sigma, w and delta ---------------------------------------------------------


def test_equilibrium_returns_match_the_printed_ones() -> None:
    pi = equilibrium_prior(SIGMA, CAP, DELTA)
    assert np.max(np.abs(pi - PRINTED_PI)) <= 0.0005  # 0.05 pp
    assert np.max(np.abs(pi - _arr("pi"))) < 1e-15
    # the thinnest margin is FRA (0.042 pp)
    assert abs(pi[2] - PRINTED_PI[2]) == pytest.approx(0.00042, abs=2e-5)


# --- (b) the acceptance check: mu, M, Sigma_BL against mpmath --------------------------------


def _he_litterman() -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    pi = equilibrium_prior(SIGMA, CAP, DELTA)
    post = bl_posterior(pi, SIGMA, P, Q, omega_he_litterman(P, SIGMA, TAU), tau=TAU)
    return post.mu, post.cov_mean, SIGMA + post.cov_mean


def test_omega_is_the_papers_diagonal() -> None:
    assert np.max(np.abs(omega_he_litterman(P, SIGMA, TAU) - _arr("omega_diag"))) < 1e-18


def test_posterior_matches_mpmath_within_the_acceptance_tolerance() -> None:
    mu, m, sigma_bl = _he_litterman()
    for got, key in ((mu, "mu_bl"), (m, "posterior_cov_of_mean"), (sigma_bl, "sigma_bl")):
        diff = np.max(np.abs(got - _arr(key)))
        assert diff <= 1e-6, key  # the brief's acceptance criterion
        assert diff <= 1e-12, key  # what the code actually achieves


def test_the_two_independent_references_agree() -> None:
    assert FIXTURE["max_abs_diff_mu_mpmath_vs_pypfopt"] <= 1e-10
    assert FIXTURE["max_abs_diff_sigma_bl_mpmath_vs_pypfopt"] <= 1e-10


# --- (c) optimal weights: computed from the paper's inputs; printed table not obtained ----------


def test_optimal_weights_two_views_regression() -> None:
    mu, _, sigma_bl = _he_litterman()
    w = _star(sigma_bl, mu)
    expected = np.array([1.5, 41.9, -3.4, 33.6, 11.0, -8.2, 18.8]) / 100
    assert np.max(np.abs(w - expected)) <= 0.0005
    assert np.max(np.abs(w - _arr("w_star"))) <= 1e-10


def test_optimal_weights_first_view_only_regression() -> None:
    pi = equilibrium_prior(SIGMA, CAP, DELTA)
    p1, q1 = P[:1], Q[:1]
    post = bl_posterior(pi, SIGMA, p1, q1, omega_he_litterman(p1, SIGMA, TAU), tau=TAU)
    w = _star(SIGMA + post.cov_mean, post.mu)
    expected = np.array([1.5, 2.1, -3.9, 35.4, 11.0, -9.5, 58.6]) / 100
    assert np.max(np.abs(w - expected)) <= 0.0006  # FRA -3.95 and UK -9.46 round half apart
    assert np.max(np.abs(w - _arr("w_star_one_view"))) <= 1e-10
    assert np.max(np.abs(post.mu - _arr("mu_bl_one_view"))) <= 1e-12


def _decimals(shown: str) -> int:
    """Digits after the decimal point in a number as the source printed it."""
    return len(shown.split(".")[1]) if "." in shown else 0


def test_view_one_matches_the_published_mathworks_reproduction() -> None:
    """R3(c) external check: view 1 against MathWorks' published table, to half a shown digit.

    The fixture holds the table as displayed (strings, so the shown digits set the tolerance):
    mu and w* in percent per year, P in percent of the view row, lambda and omega/tau as shown.
    It is a third-party computation from the paper's inputs, not the paper's print.
    """
    ref = json.loads(
        (Path(__file__).parent / "fixtures" / "mathworks_he_litterman_view1.json").read_text()
    )
    shown = ref["as_displayed"]
    rows = {r["country"]: r for r in shown["table"]}
    assert [rows[c]["country"] for c in rows] == [
        "Australia", "Canada", "France", "Germany", "Japan", "UK", "USA"
    ]  # fmt: skip

    pi = equilibrium_prior(SIGMA, CAP, DELTA)
    p1, q1 = P[:1], Q[:1]
    omega = omega_he_litterman(p1, SIGMA, TAU)
    post = bl_posterior(pi, SIGMA, p1, q1, omega, tau=TAU)
    w_star = _star(SIGMA + post.cov_mean, post.mu)
    # He & Litterman's identity w* - w_mkt/(1+tau) = P' Lambda; lambda_HL = (1+tau) Lambda.
    lam_vec, *_ = np.linalg.lstsq(p1.T, w_star - CAP / (1 + TAU), rcond=None)
    lambda_hl = (1 + TAU) * float(lam_vec[0])
    assert np.max(np.abs(p1.T @ lam_vec - (w_star - CAP / (1 + TAU)))) < 1e-12  # identity holds

    for i, country in enumerate(rows):
        row = rows[country]
        for key, got in (
            ("P", p1[0, i] * 100),
            ("mu", post.mu[i] * 100),
            ("w_star", w_star[i] * 100),
        ):
            half_unit = 0.5 * 10 ** -_decimals(row[key])
            assert abs(got - float(row[key])) <= half_unit, (country, key, got, row[key])
    assert float(shown["q"]) == Q[0] * 100
    for key, got in (("lambda", lambda_hl), ("omega_over_tau", omega[0] / TAU)):
        half_unit = 0.5 * 10 ** -_decimals(shown[key])
        assert abs(got - float(shown[key])) <= half_unit, (key, got, shown[key])


# --- (d) He & Litterman's identities --------------------------------------------------------


def test_without_views_the_weights_are_the_market_over_one_plus_tau() -> None:
    pi = equilibrium_prior(SIGMA, CAP, DELTA)
    none = bl_posterior(pi, SIGMA, np.zeros((0, 7)), np.zeros(0), np.zeros(0), tau=TAU)
    assert np.array_equal(none.mu, pi)
    assert np.allclose(none.cov_mean, TAU * SIGMA, atol=1e-18)
    w = _star(SIGMA + none.cov_mean, none.mu)
    assert np.max(np.abs(w - CAP / (1 + TAU))) < 1e-12


@pytest.mark.parametrize("rows", [[0, 1], [0]])
def test_the_view_tilt_lies_in_the_row_space_of_p(rows: list[int]) -> None:
    pi = equilibrium_prior(SIGMA, CAP, DELTA)
    p, q = P[rows], Q[rows]
    post = bl_posterior(pi, SIGMA, p, q, omega_he_litterman(p, SIGMA, TAU), tau=TAU)
    tilt = _star(SIGMA + post.cov_mean, post.mu) - CAP / (1 + TAU)
    lam, *_ = np.linalg.lstsq(p.T, tilt, rcond=None)
    assert np.max(np.abs(p.T @ lam - tilt)) < 1e-12
    # Lambda (the reference's convention: w* - w_mkt/(1+tau) = P' Lambda)
    key = "lambda_two_views" if len(rows) == 2 else "lambda_one_view"
    assert np.max(np.abs(lam - _arr(key))) < 1e-10


# --- risk aversion and the other prior helpers -----------------------------------------------


def test_risk_aversion_gives_the_sharpe_asked_for() -> None:
    delta = risk_aversion(SIGMA, CAP, 0.4)
    sigma_mkt = float(np.sqrt(CAP @ SIGMA @ CAP))
    assert delta * sigma_mkt == pytest.approx(0.4, abs=1e-14)
    assert sigma_mkt == pytest.approx(0.1689, abs=5e-5)
    # at delta = 2.5 the market's Sharpe is 0.422
    assert 2.5 * sigma_mkt == pytest.approx(0.422, abs=5e-4)
    # the premium delta x sigma^2 equals sharpe x sigma
    assert delta * sigma_mkt**2 == pytest.approx(0.4 * sigma_mkt, abs=1e-14)


def test_market_betas_have_a_cap_weighted_mean_of_one() -> None:
    beta = market_betas(SIGMA, CAP)
    assert CAP @ beta == pytest.approx(1.0, abs=1e-14)
    assert beta.shape == (7,)
    # beta_i = cov(r_i, r_mkt) / var(r_mkt)
    assert beta[6] == pytest.approx((SIGMA[6] @ CAP) / (CAP @ SIGMA @ CAP), abs=1e-14)


def test_equilibrium_prior_scales_with_delta() -> None:
    assert np.allclose(equilibrium_prior(SIGMA, CAP, 5.0), 2 * equilibrium_prior(SIGMA, CAP, 2.5))


@pytest.mark.parametrize("bad", [0.0, -0.1, float("nan"), float("inf")])
def test_risk_aversion_refuses_bad_sharpe(bad: float) -> None:
    with pytest.raises(ValueError, match="sharpe"):
        risk_aversion(SIGMA, CAP, bad)


def test_risk_aversion_refuses_a_zero_variance_market() -> None:
    with pytest.raises(ValueError, match="variance"):
        risk_aversion(np.zeros((2, 2)), np.array([0.5, 0.5]), 0.4)
    with pytest.raises(ValueError, match="variance"):
        market_betas(np.zeros((2, 2)), np.array([0.5, 0.5]))


# --- the posterior's structure ---------------------------------------------------------------


def test_m_and_sigma_bl_are_exactly_symmetric_and_psd() -> None:
    _, m, sigma_bl = _he_litterman()
    assert np.array_equal(m, m.T)
    assert np.array_equal(sigma_bl, sigma_bl.T)
    assert np.linalg.eigvalsh(m).min() >= -1e-12 * np.trace(m)
    assert np.linalg.eigvalsh(sigma_bl).min() > 0


def test_a_certain_view_survives_a_nearly_zero_confidence_view() -> None:
    # Plan R2: a relative cut-off erased the c = 1 view once another view had c = 1e-13.
    pi = np.zeros(7)
    p = np.array([[0, 1, 0, 0, 0, 0, 0], [0, 0, 0, 1, 0, 0, 0]], dtype=float)
    q = np.array([0.08, 0.02])
    tau_sigma_diag = np.diag(p @ (TAU * SIGMA) @ p.T)
    omega = np.array([0.0, tau_sigma_diag[1] * (1 - 1e-13) / 1e-13])
    post = bl_posterior(pi, SIGMA, p, q, omega, tau=TAU)
    assert post.mu[1] == pytest.approx(0.08, abs=1e-9)
    # without the second view the certain one is met exactly too
    only = bl_posterior(pi, SIGMA, p[:1], q[:1], omega[:1], tau=TAU)
    assert only.mu[1] == pytest.approx(0.08, abs=1e-12)


def test_gain_form_equals_the_precision_form_on_a_fixed_problem() -> None:
    rng = np.random.default_rng(7)
    a = rng.normal(size=(6, 6))
    sigma = a @ a.T / 6 + 0.1 * np.eye(6)
    p = rng.normal(size=(3, 6))
    q = rng.normal(size=3) * 0.05
    omega = np.diag(p @ (0.05 * sigma) @ p.T) * 2.0
    pi = rng.normal(size=6) * 0.03
    post = bl_posterior(pi, sigma, p, q, omega, tau=0.05)
    prec = np.linalg.inv(0.05 * sigma)
    m = np.linalg.inv(prec + p.T @ np.diag(1 / omega) @ p)
    mu = m @ (prec @ pi + p.T @ np.diag(1 / omega) @ q)
    assert np.max(np.abs(post.mu - mu)) < 1e-12
    assert np.max(np.abs(post.cov_mean - m)) < 1e-12


@settings(
    derandomize=True,
    deadline=None,
    max_examples=60,
    suppress_health_check=[HealthCheck.too_slow],
)
@given(
    n=st.integers(min_value=2, max_value=6),
    k=st.integers(min_value=1, max_value=3),
    seed=st.integers(min_value=0, max_value=10_000),
    scale=st.floats(min_value=0.2, max_value=5.0, allow_subnormal=False),
)
def test_gain_form_equals_the_precision_form_on_random_problems(
    n: int, k: int, seed: int, scale: float
) -> None:
    rng = np.random.default_rng(seed)
    a = rng.normal(size=(n, n))
    sigma = a @ a.T / n + 0.2 * np.eye(n)
    p = rng.normal(size=(k, n))
    q = rng.normal(size=k) * 0.05
    omega = np.diag(p @ (0.05 * sigma) @ p.T) * scale
    pi = rng.normal(size=n) * 0.03
    post = bl_posterior(pi, sigma, p, q, omega, tau=0.05)
    prec = np.linalg.inv(0.05 * sigma)
    m = np.linalg.inv(prec + p.T @ np.diag(1 / omega) @ p)
    mu = m @ (prec @ pi + p.T @ np.diag(1 / omega) @ q)
    assert np.max(np.abs(post.mu - mu)) < 1e-9
    assert np.max(np.abs(post.cov_mean - m)) < 1e-9


# --- shapes and finite inputs ----------------------------------------------------------------


def _ok_args() -> dict[str, np.ndarray]:
    return {
        "prior": np.zeros(7),
        "sigma": SIGMA,
        "p": P,
        "q": Q,
        "omega": omega_he_litterman(P, SIGMA, TAU),
    }


@pytest.mark.parametrize(
    "change",
    [
        {"prior": np.zeros(6)},
        {"sigma": np.eye(6)},
        {"sigma": np.ones((7, 8))},
        {"p": np.ones((2, 6))},
        {"p": np.ones(7)},
        {"q": np.ones(3)},
        {"omega": np.ones(3)},
        {"omega": np.ones((2, 2))},
        {"omega": np.array([-1.0, 1.0])},
        {"prior": np.full(7, np.nan)},
        {"sigma": np.full((7, 7), np.inf)},
        {"p": np.full((2, 7), np.nan)},
        {"q": np.array([np.nan, 0.0])},
        {"omega": np.array([np.inf, 1.0])},
    ],
)
def test_bad_shapes_and_non_finite_inputs_raise(change: dict[str, np.ndarray]) -> None:
    args = {**_ok_args(), **change}
    with pytest.raises(ValueError):
        bl_posterior(**args, tau=TAU)


@pytest.mark.parametrize("tau", [0.0, -1.0, float("nan"), float("inf")])
def test_bad_tau_raises(tau: float) -> None:
    with pytest.raises(ValueError, match="tau"):
        bl_posterior(**_ok_args(), tau=tau)


# --- Task 4: Idzorek's confidence -> Omega (plan R4) --------------------------------------------


def _implied_tilt(mu: np.ndarray, pi: np.ndarray) -> np.ndarray:
    """(delta Sigma)^-1 (mu - pi): the weight tilt a posterior implies."""
    return np.linalg.solve(DELTA * SIGMA, mu - pi)


def test_idzorek_omega_is_the_closed_form() -> None:
    c = np.array([0.25, 0.8])
    got = idzorek_omega(P, SIGMA, c, tau=TAU)
    var = np.array([P[k] @ SIGMA @ P[k] for k in range(2)])
    assert np.allclose(got, TAU * (1 - c) / c * var, rtol=1e-14, atol=0)


def test_he_litterman_omega_is_idzorek_at_half_confidence() -> None:
    # The paper's Omega = diag(P tau Sigma P') is Idzorek's form at c = 0.5.
    got = idzorek_omega(P, SIGMA, np.array([0.5, 0.5]), tau=TAU)
    assert np.max(np.abs(got - omega_he_litterman(P, SIGMA, TAU))) < 1e-17


def test_full_confidence_gives_a_zero_variance() -> None:
    assert idzorek_omega(P, SIGMA, np.array([1.0, 1.0]), tau=TAU).tolist() == [0.0, 0.0]


def _single(row: int) -> np.ndarray:
    return P[row : row + 1]


@pytest.mark.parametrize("row", [0, 1])
def test_full_confidence_makes_the_posterior_equal_the_view(row: int) -> None:
    # Brief task 2 at the maths level: an absolute (row 1 is relative; see below) view is met.
    pi = equilibrium_prior(SIGMA, CAP, DELTA)
    om = idzorek_omega(_single(row), SIGMA, np.array([1.0]), tau=TAU)
    post = bl_posterior(pi, SIGMA, _single(row), Q[row : row + 1], om, tau=TAU)
    assert (_single(row) @ post.mu)[0] == pytest.approx(Q[row], abs=1e-12)


def test_full_confidence_on_an_absolute_view_is_met_with_other_uncertain_views_present() -> None:
    pi = equilibrium_prior(SIGMA, CAP, DELTA)
    p = np.vstack([np.eye(7)[3], P[0], P[1]])  # absolute GER, then the two paper views
    q = np.array([0.11, 0.05, 0.03])
    om = idzorek_omega(p, SIGMA, np.array([1.0, 0.3, 0.6]), tau=TAU)
    post = bl_posterior(pi, SIGMA, p, q, om, tau=TAU)
    assert post.mu[3] == pytest.approx(0.11, abs=1e-12)
    # the same with the certain view last (order does not matter)
    order = [1, 2, 0]
    post2 = bl_posterior(pi, SIGMA, p[order], q[order], om[order], tau=TAU)
    assert post2.mu[3] == pytest.approx(0.11, abs=1e-12)


def test_full_confidence_on_a_relative_view_is_met_with_other_uncertain_views_present() -> None:
    pi = equilibrium_prior(SIGMA, CAP, DELTA)
    p = np.vstack([P[1], np.eye(7)[0], np.eye(7)[4]])
    q = np.array([0.03, 0.09, 0.02])
    om = idzorek_omega(p, SIGMA, np.array([1.0, 0.2, 0.9]), tau=TAU)
    post = bl_posterior(pi, SIGMA, p, q, om, tau=TAU)
    assert (p[0] @ post.mu) == pytest.approx(0.03, abs=1e-12)


@pytest.mark.parametrize("c", [0.1, 0.25, 0.5, 0.75, 0.9])
@pytest.mark.parametrize("row", [0, 1])
def test_a_single_view_moves_exactly_c_of_the_way(c: float, row: int) -> None:
    pi = equilibrium_prior(SIGMA, CAP, DELTA)
    p, q = _single(row), Q[row : row + 1]
    full = bl_posterior(pi, SIGMA, p, q, np.zeros(1), tau=TAU).mu
    part = bl_posterior(pi, SIGMA, p, q, idzorek_omega(p, SIGMA, np.array([c]), tau=TAU), tau=TAU)
    assert np.allclose(part.mu - pi, c * (full - pi), rtol=0, atol=1e-13)
    assert np.allclose(_implied_tilt(part.mu, pi), c * _implied_tilt(full, pi), rtol=0, atol=1e-11)


def test_two_views_do_not_move_exactly_c_of_the_way() -> None:
    # He & Litterman's two views at c = 0.5 move 53.2% and 51.9% of the way (plan R4): Omega
    # ignores the correlation between the views, so the single-view rule is not exact.
    pi = equilibrium_prior(SIGMA, CAP, DELTA)
    half = bl_posterior(
        pi, SIGMA, P, Q, idzorek_omega(P, SIGMA, np.array([0.5, 0.5]), tau=TAU), tau=TAU
    )
    full = bl_posterior(pi, SIGMA, P, Q, np.zeros(2), tau=TAU)
    fraction = (P @ (half.mu - pi)) / (P @ (full.mu - pi))
    assert fraction == pytest.approx([0.532, 0.519], abs=1e-3)
    assert not np.allclose(fraction, 0.5, atol=1e-2)


@pytest.mark.parametrize("tau", [0.01, 0.05, 0.3, 1.0])
def test_tau_cancels_out_of_the_posterior_mean_but_not_out_of_m(tau: float) -> None:
    pi = equilibrium_prior(SIGMA, CAP, DELTA)
    c = np.array([0.4, 0.7])
    base = bl_posterior(pi, SIGMA, P, Q, idzorek_omega(P, SIGMA, c, tau=TAU), tau=TAU)
    other = bl_posterior(pi, SIGMA, P, Q, idzorek_omega(P, SIGMA, c, tau=tau), tau=tau)
    assert np.max(np.abs(other.mu - base.mu)) < 1e-12
    if tau != TAU:
        assert np.max(np.abs(other.cov_mean - base.cov_mean)) > 1e-5


def test_two_coincident_full_confidence_views_average() -> None:
    pi = np.zeros(7)
    p = np.vstack([np.eye(7)[3], np.eye(7)[3]])
    q = np.array([0.04, 0.10])
    post = bl_posterior(
        pi, SIGMA, p, q, idzorek_omega(p, SIGMA, np.array([1.0, 1.0]), tau=TAU), tau=TAU
    )
    assert post.mu[3] == pytest.approx(0.07, abs=1e-12)


def test_a_two_name_sector_with_both_names_certain_and_inconsistent_stays_finite() -> None:
    # Sector-relative rows for two names are +-(e_A - e_B)/2; with Q_A != -Q_B they conflict.
    pi = np.zeros(7)
    d = (np.eye(7)[0] - np.eye(7)[1]) / 2
    p = np.vstack([d, -d])
    q = np.array([0.06, 0.02])  # Q_A != -Q_B
    om = idzorek_omega(p, SIGMA, np.array([1.0, 1.0]), tau=TAU)
    post = bl_posterior(pi, SIGMA, p, q, om, tau=TAU)
    assert np.all(np.isfinite(post.mu)) and np.all(np.isfinite(post.cov_mean))
    # the decomposition used for the source contributions still sums
    assert np.allclose(post.mu, pi + post.gain @ (q - p @ pi), rtol=0, atol=1e-15)
    # the pair is met as their average: (p0 mu) is the mean of the two targets
    assert (p[0] @ post.mu) == pytest.approx((q[0] - q[1]) / 2, abs=1e-12)


@pytest.mark.parametrize("bad", [0.0, -0.1, 1.0000001, 2.0, float("nan"), float("inf")])
def test_idzorek_refuses_a_bad_confidence(bad: float) -> None:
    with pytest.raises(ValueError, match="confidence"):
        idzorek_omega(P, SIGMA, np.array([0.5, bad]), tau=TAU)


def test_idzorek_refuses_a_confidence_so_small_that_omega_overflows() -> None:
    with pytest.raises(ValueError, match="omega"):
        idzorek_omega(P, SIGMA, np.array([0.5, 5e-324]), tau=TAU)


def test_idzorek_refuses_bad_shapes_and_tau() -> None:
    with pytest.raises(ValueError, match="confidence"):
        idzorek_omega(P, SIGMA, np.array([0.5]), tau=TAU)
    with pytest.raises(ValueError, match="tau"):
        idzorek_omega(P, SIGMA, np.array([0.5, 0.5]), tau=0.0)
    with pytest.raises(ValueError, match="sigma"):
        idzorek_omega(P, SIGMA[:3, :3], np.array([0.5, 0.5]), tau=TAU)
    with pytest.raises(ValueError, match="finite"):
        idzorek_omega(P, SIGMA * np.nan, np.array([0.5, 0.5]), tau=TAU)


def test_remaining_input_errors_are_refused() -> None:
    with pytest.raises(ValueError, match="delta"):
        equilibrium_prior(SIGMA, CAP, float("nan"))
    with pytest.raises(ValueError, match="prior must be a vector"):
        bl_posterior(np.zeros((7, 1)), SIGMA, P, Q, np.ones(2), tau=TAU)
    with pytest.raises(ValueError, match="p must be a matrix"):
        idzorek_omega(P[0], SIGMA, np.array([0.5]), tau=TAU)


# --- Task 6: `expected_returns` end to end (plan R5-R15) ------------------------------------------
# The world is a synthetic risk model with real factor names (`bl_world.py`).


CAL = TradingCalendar(config=AtlasConfig().calendar)
PER = 252
MODEL = risk_model()
MARKET = style_inputs()


def cfg_with(
    bl: Mapping[str, Any] | None = None, bases: Mapping[str, str] | None = None
) -> AtlasConfig:
    base = AtlasConfig()
    pods = {
        name: pod.model_copy(update={"view_basis": (bases or {}).get(name, pod.view_basis)})
        for name, pod in base.pods.items()
    }
    return AtlasConfig(
        pods=pods,
        portfolio=PortfolioConfig(black_litterman=BlackLittermanConfig(**(bl or {}))),
    )


def v(ticker: str, r: float, c: float, h: int = 21) -> View:
    return View(ticker=ticker, exp_return=r, confidence=c, horizon_days=h)


def prop(pod: str, views: Sequence[View] = (), *, day: date = AS_OF, **kw: Any) -> PodProposal:
    return PodProposal(
        id=proposal_id_for(pod, day), pod=pod, as_of=day, views=tuple(views), rationale="t", **kw
    )


def run(
    proposals: Sequence[PodProposal],
    *,
    bl: Mapping[str, Any] | None = None,
    bases: Mapping[str, str] | None = None,
    universe: Sequence[str] = SYMBOLS,
    model: RiskModel = MODEL,
    market: Any = MARKET,
    trust: Mapping[str, float] | None = None,
    as_of: date = AS_OF,
) -> BLResult:
    return expected_returns(
        proposals,
        model,
        as_of=as_of,
        universe=universe,
        market=market,
        trust=trust,
        config=cfg_with(bl, bases),
        calendar=CAL,
    )


def annual_sigma(symbols: Sequence[str] = SYMBOLS) -> pd.DataFrame:
    return MODEL.cov(list(symbols)) * PER


def tilt_expected(ic: float = 0.01) -> pd.Series:
    z = MODEL.exposures["momentum"].loc[list(STOCKS)]
    sig = (MODEL.specific_var.loc[list(STOCKS)] * PER) ** 0.5
    out = grinold_alpha(z, ic, sig, horizon=21, periods=PER)
    return out.reindex(list(SYMBOLS)).fillna(0.0)


# Seven long `total` views on names that are 22% of the fixture's market cap (the fund's real
# view sets are a small share of the market too; the smoke run checks it on the real lake).
LONG_TOTAL = [v(s, 0.20, 0.6, 63) for s in ("COP", "GS", "PFE", "MRK", "BAC", "CVX", "XOM")]
NO_VIEW = [s for s in SYMBOLS if s not in {x.ticker for x in LONG_TOTAL}]


def fund(*views: View) -> PodProposal:
    return prop("fundamental_ls", views)


def macro(*views: View) -> PodProposal:
    return prop("global_macro", views)


# priors ------------------------------------------------------------------------------------------


def test_zero_alpha_prior_is_the_momentum_tilt_from_grinold() -> None:
    res = run([])
    assert np.allclose(res.prior.to_numpy(), tilt_expected().to_numpy(), rtol=0, atol=1e-15)
    assert res.prior["SPY"] == 0.0  # ETF exposures are time-series betas: no tilt
    # magnitude pinned independently of grinold_alpha: ic * sigma_spec * z * sqrt(P / h)
    z = MODEL.exposures.loc["XOM", "momentum"]
    sig = math.sqrt(PER * MODEL.specific_var["XOM"])
    assert res.prior["XOM"] == pytest.approx(0.01 * sig * z * math.sqrt(PER / 21), rel=1e-12)
    assert res.prior_only is True
    assert res.delta is None and res.beta is None  # not needed without an equilibrium or `total`


def test_momentum_ic_zero_turns_the_tilt_off() -> None:
    res = run([], bl={"momentum_ic": 0.0})
    assert not res.prior.any()
    assert all(set(s) == {"prior"} for s in res.expected.source_contributions.values())


def test_a_model_without_a_momentum_factor_needs_ic_zero() -> None:
    no_mom = risk_model(with_momentum=False)
    with pytest.raises(ConfigError, match="momentum"):
        run([], model=no_mom)
    assert not run([], model=no_mom, bl={"momentum_ic": 0.0}).prior.any()


def test_momentum_tilt_function_matches_and_is_zero_for_etfs() -> None:
    t = momentum_tilt(MODEL, SYMBOLS, 0.01, horizon=21, periods=PER)
    assert np.allclose(t.to_numpy(), tilt_expected().to_numpy(), rtol=0, atol=1e-15)
    assert not momentum_tilt(MODEL, SYMBOLS, 0.0, horizon=21, periods=PER).any()


def test_equilibrium_prior_is_delta_sigma_w_plus_the_tilt() -> None:
    res = run([], bl={"prior": "equilibrium"})
    w, no_cap = market_weights(MARKET, SYMBOLS, ETFS)
    sigma = annual_sigma()
    sigma_mkt = math.sqrt(float(w.to_numpy() @ sigma.to_numpy() @ w.to_numpy()))
    delta = 0.4 / sigma_mkt
    assert res.delta == pytest.approx(delta, rel=1e-12)
    assert res.premium == pytest.approx(0.4 * sigma_mkt, rel=1e-12)
    pi_eq = delta * (sigma.to_numpy() @ w.to_numpy())
    assert np.allclose(res.prior.to_numpy(), pi_eq + tilt_expected().to_numpy(), atol=1e-14)
    assert res.prior["SPY"] != 0.0  # an ETF's equilibrium return comes from the covariance
    assert no_cap == ()
    contrib = res.expected.source_contributions
    assert contrib["XOM"]["prior"] == pytest.approx(pi_eq[SYMBOLS.index("XOM")], abs=1e-14)


def test_market_weights_are_per_listing() -> None:
    w, _ = market_weights(MARKET, SYMBOLS, ETFS)
    assert w["SPY"] == 0.0 and w.sum() == pytest.approx(1.0)
    others = CAPS.drop(["GOOGL", "GOOG"]).sum()
    combined = w["GOOGL"] + w["GOOG"]
    # the company's cap counted once, not once per listing
    assert combined == pytest.approx(CAPS["GOOGL"] / (others + CAPS["GOOGL"]), rel=1e-12)


def test_missing_caps_are_listed_and_all_missing_is_an_error() -> None:
    bad = CAPS.copy()
    bad["GS"] = float("nan")
    bad["BAC"] = -5.0
    bad["COP"] = 0.0
    w, no_cap = market_weights(style_inputs(caps=bad), SYMBOLS, ETFS)
    assert set(no_cap) == {"GS", "BAC", "COP"} and w[list(no_cap)].eq(0).all()
    assert run([], bl={"prior": "equilibrium"}, market=style_inputs(caps=bad)).no_cap == tuple(
        sorted(no_cap)
    )
    with pytest.raises(DataError, match="cap"):
        market_weights(style_inputs(caps=CAPS * float("nan")), SYMBOLS, ETFS)


def test_an_equilibrium_prior_or_total_views_need_the_caps() -> None:
    with pytest.raises(DataError, match="market"):
        run([], bl={"prior": "equilibrium"}, market=None)
    with pytest.raises(DataError, match="market"):
        run([fund(v("XOM", 0.2, 0.5, 63))], market=None)
    # without total views and with the zero-alpha prior no caps are needed
    assert run([macro(v("SPY", 0.1, 0.5))], market=None).views


# basis placement (R7) ----------------------------------------------------------------------------


def _row(res: BLResult, pod: str, ticker: str) -> np.ndarray:
    idx = [i for i, x in enumerate(res.views) if (x.pod, x.ticker) == (pod, ticker)]
    assert len(idx) == 1
    return res.pick.iloc[idx[0]].to_numpy()


def test_total_views_are_placed_as_market_hedged_alphas() -> None:
    res = run([fund(v("XOM", 0.30, 0.6, 63))], bl={"prior": "equilibrium", "momentum_ic": 0.0})
    assert res.w_mkt is not None and res.beta is not None and res.premium is not None
    p = _row(res, "fundamental_ls", "XOM")
    i = SYMBOLS.index("XOM")
    e = np.zeros(len(SYMBOLS))
    e[i] = 1.0
    assert np.allclose(p, e - res.beta["XOM"] * res.w_mkt.to_numpy(), atol=1e-15)
    sigma = annual_sigma().to_numpy()
    assert abs(res.w_mkt.to_numpy() @ sigma @ p) < 1e-14  # carries no market information
    assert abs(p @ res.prior.to_numpy()) < 1e-14  # p . pi_eq = 0 exactly
    (view,) = res.views
    q_arith = view.q_arith
    assert view.q_placed == pytest.approx(q_arith - 0.0 - res.beta["XOM"] * res.premium, abs=1e-15)
    assert view.beta == pytest.approx(res.beta["XOM"])


def test_long_biased_total_views_create_no_market_bet_but_excess_ones_do() -> None:
    hedged = run([fund(*LONG_TOTAL)])
    plain = run([fund(*LONG_TOTAL)], bases={"fundamental_ls": "excess"})
    w, _ = market_weights(MARKET, SYMBOLS, ETFS)
    # the market portfolio's implied return move w' (mu_BL - pi): exactly 0 for hedged rows
    # (w' Sigma p = 0), a large market bet for plain rows (pinned on the fixture)
    move = float(w.to_numpy() @ (hedged.mu_bl - hedged.prior).to_numpy())
    move_plain = float(w.to_numpy() @ (plain.mu_bl - plain.prior).to_numpy())
    assert abs(move) <= 1e-12 and move_plain > 0.10
    # names without a view: the spillover mean stays within +-0.5% (hedged) against about 12%
    # (plain). The plan's |corr(mu, beta)| <= 0.3 is not a unit-level invariant (the fixture has
    # 7 such names with nearly equal betas); the smoke run pre-registers it on the real lake.
    spill = pd.Series({s: hedged.expected.mu[s] for s in NO_VIEW})
    spill_plain = pd.Series({s: plain.expected.mu[s] for s in NO_VIEW})
    assert abs(spill.mean()) <= 0.005
    assert spill_plain.mean() > 0.10


def test_excess_views_are_plain_rows_with_q_unchanged() -> None:
    res = run([macro(v("SPY", 0.10, 0.5), v("XOM", -0.05, 0.4))])
    for x in res.views:
        p = _row(res, "global_macro", x.ticker)
        assert p.sum() == 1.0 and p[SYMBOLS.index(x.ticker)] == 1.0 and np.count_nonzero(p) == 1
        assert x.q_placed == x.q_clipped and x.beta is None


def _hedge(res: BLResult, pod: str, ticker: str) -> tuple[np.ndarray, np.ndarray, float]:
    """A placed row, its sector part `s = p + b w_mkt` and its hedge size b (D10)."""
    assert res.w_mkt is not None
    p = _row(res, pod, ticker)
    (view,) = [x for x in res.views if (x.pod, x.ticker) == (pod, ticker)]
    assert view.beta is not None
    return p, p + view.beta * res.w_mkt.to_numpy(), view.beta


def test_sector_relative_rows_are_the_equal_weighted_sector_mean_less_the_market_hedge() -> None:
    res = run([prop("systematic", [v("XOM", 0.05, 0.5), v("GOOG", -0.04, 0.5)])])
    assert res.beta is not None
    p_xom, s_xom, b_xom = _hedge(res, "systematic", "XOM")
    # the sector part sums to 0 and is the equal-weighted sector mean (D10: only then hedged)
    assert abs(s_xom.sum()) < 1e-12
    for s in ("XOM", "CVX", "COP"):
        expected = 2 / 3 if s == "XOM" else -1 / 3
        assert s_xom[SYMBOLS.index(s)] == pytest.approx(expected, abs=1e-12)
    assert np.count_nonzero(np.abs(s_xom) > 1e-12) == 3
    # b_i = beta_i - the sector's mean beta; the full row sums to -b
    energy = [SYMBOLS.index(s) for s in ("XOM", "CVX", "COP")]
    assert b_xom == pytest.approx(res.beta["XOM"] - res.beta.iloc[energy].mean(), abs=1e-12)
    assert p_xom.sum() == pytest.approx(-b_xom, abs=1e-12)
    p_goog, s_goog, b_goog = _hedge(res, "systematic", "GOOG")
    assert abs(s_goog.sum()) < 1e-12
    assert s_goog[SYMBOLS.index("GOOG")] == pytest.approx(2 / 3, abs=1e-12)
    assert s_goog[SYMBOLS.index("GOOGL")] == pytest.approx(-1 / 3, abs=1e-12)
    assert np.count_nonzero(np.abs(s_goog) > 1e-12) == 3
    assert p_goog.sum() == pytest.approx(-b_goog, abs=1e-12)
    assert all(x.q_placed == x.q_clipped for x in res.views)  # Q is not changed by the hedge


def test_sector_relative_rows_carry_no_market_information() -> None:
    res = run([prop("systematic", [v(s, 0.03, 0.5) for s in ("XOM", "JPM", "PFE", "GOOG")])])
    assert res.w_mkt is not None
    w = res.w_mkt.to_numpy()
    sigma = annual_sigma().to_numpy()
    for x in res.views:
        p = _row(res, "systematic", x.ticker)
        assert abs(w @ sigma @ p) <= 1e-12 * (w @ sigma @ w)  # w' Sigma p = 0 (D10)


def test_sector_relative_rows_have_a_zero_equilibrium_prior_value() -> None:
    res = run(
        [prop("systematic", [v(s, 0.03, 0.5) for s in ("XOM", "JPM", "PFE", "GOOG")])],
        bl={"prior": "equilibrium", "momentum_ic": 0.0},
    )
    for x in res.views:
        p = _row(res, "systematic", x.ticker)
        assert abs(p @ res.prior.to_numpy()) <= 1e-12  # p . pi_eq = 0: no CAPM spread to fight
        assert x.prior_value == pytest.approx(0.0, abs=1e-12)


def _extreme_beta_views() -> list[View]:
    """Per sector: long the lowest-beta name and short the highest-beta one (residual views)."""
    w, _ = market_weights(MARKET, SYMBOLS, ETFS)
    beta = pd.Series(market_betas(annual_sigma().to_numpy(), w.to_numpy()), index=list(SYMBOLS))
    out: list[View] = []
    for sector in sorted(set(SECTOR_OF.values())):
        names = [s for s in STOCKS if SECTOR_OF[s] == sector]
        out.append(v(beta[names].idxmin(), 0.04, 0.6))
        out.append(v(beta[names].idxmax(), -0.04, 0.6))
    return out


def test_sector_relative_views_only_move_the_market_by_nothing_unlike_the_unhedged_row() -> None:
    views = _extreme_beta_views()
    res = run([prop("systematic", views)], bl={"momentum_ic": 0.0})
    assert res.w_mkt is not None and res.beta is not None
    w = res.w_mkt.to_numpy()
    sigma = annual_sigma().to_numpy()
    move = float(w @ (res.mu_bl - res.prior).to_numpy())
    assert abs(move) <= 1e-12
    # the same views on the unhedged row (the hedge b w_mkt added back), same Q and Omega
    hedge = np.array([x.beta for x in res.views])
    p_plain = res.pick.to_numpy() + np.outer(hedge, w)
    q = np.array([x.q_effective for x in res.views])
    omega = idzorek_omega(
        res.pick.to_numpy(), sigma, np.array([x.confidence for x in res.views]), tau=0.05
    )
    plain = bl_posterior(res.prior.to_numpy(), sigma, p_plain, q, omega, tau=0.05)
    move_plain = float(w @ (plain.mu - res.prior.to_numpy()))
    assert abs(move_plain) > 1e-3  # a clear market bet that no pod proposed


def test_sector_relative_views_need_the_caps_in_either_prior() -> None:
    views = [prop("systematic", [v("XOM", 0.05, 0.5)])]
    with pytest.raises(DataError, match="market"):
        run(views, market=None)
    with pytest.raises(DataError, match="market"):
        run(views, bl={"prior": "equilibrium"}, market=None)


def test_a_sector_relative_view_that_is_dropped_still_needs_the_caps() -> None:
    # characterization (D10): the caps requirement is decided by the view's basis, not by whether
    # the row survives, as for `total` views. An ETF has no sector, so its row is dropped later.
    views = [prop("systematic", [v("SPY", 0.05, 0.5)])]
    with pytest.raises(DataError, match="market"):
        run(views, market=None)
    res = run(views)  # with the caps it runs and the view is dropped
    assert not res.views and [(d.ticker, d.reason) for d in res.dropped] == [("SPY", "no_sector")]


def test_sector_relative_drops_etfs_and_names_alone_in_their_sector() -> None:
    universe = [s for s in SYMBOLS if s not in ("CVX", "COP")]
    res = run(
        [prop("systematic", [v("SPY", 0.05, 0.5), v("XOM", 0.05, 0.5), v("JPM", 0.05, 0.5)])],
        universe=universe,
    )
    assert {(d.ticker, d.reason) for d in res.dropped} == {
        ("SPY", "no_sector"),
        ("XOM", "no_sector_peers"),
    }
    assert [x.ticker for x in res.views] == ["JPM"]


def test_sectors_are_found_by_name_and_a_stock_needs_exactly_one() -> None:
    sec = sectors_of(MODEL, SYMBOLS)
    assert sec["XOM"] == "Energy" and sec["GOOG"] == "Information Technology"
    assert sec["SPY"] is None
    broken = risk_model()
    x = broken.x.copy()
    x[0, list(broken.factors).index("Financials")] = 1.0  # XOM now has two sector dummies
    bad = RiskModel(
        as_of=broken.as_of,
        symbols=broken.symbols,
        factors=broken.factors,
        x=x,
        f=broken.f,
        d=broken.d,
        etfs=broken.etfs,
    )
    with pytest.raises(DataError, match="XOM"):
        sectors_of(bad, SYMBOLS)


# several pods on one name (brief task 3) ---------------------------------------------------------


def _marginal(q: Sequence[float], c: Sequence[float], var: float) -> float:
    omega = [var * (1 - ck) / ck for ck in c]
    num = sum(qk / ok for qk, ok in zip(q, omega, strict=True))
    return num / (1 / var + sum(1 / ok for ok in omega))


def test_conflicting_views_on_one_ticker_are_blended_by_precision() -> None:
    bl = {"momentum_ic": 0.0}
    both = run([macro(v("XOM", 0.10, 0.5)), prop("event_driven", [v("XOM", 0.02, 0.5)])], bl=bl)
    assert len(both.views) == 2
    mu = both.expected.mu["XOM"]
    assert 0.02 < mu < 0.10
    var = 0.05 * annual_sigma().loc["XOM", "XOM"]
    q = [x.q_effective for x in sorted(both.views, key=lambda x: x.pod)]
    c = [x.confidence for x in sorted(both.views, key=lambda x: x.pod)]
    assert mu == pytest.approx(_marginal(q, c, var), rel=1e-10)
    higher = run([macro(v("XOM", 0.10, 0.8)), prop("event_driven", [v("XOM", 0.02, 0.5)])], bl=bl)
    assert higher.expected.mu["XOM"] > mu  # more confidence pulls closer to 0.10
    c = [0.95, 0.95]
    limit = run([macro(v("XOM", 0.10, 1.0)), prop("event_driven", [v("XOM", 0.02, 1.0)])], bl=bl)
    assert limit.expected.mu["XOM"] == pytest.approx(
        _marginal([x.q_effective for x in sorted(limit.views, key=lambda x: x.pod)], c, var),
        rel=1e-10,
    )


# trust and contributions (brief task 4) ----------------------------------------------------------


def test_trust_moves_mu_toward_the_pods_view_and_zero_removes_it() -> None:
    bl = {"momentum_ic": 0.0}
    base = run([macro(v("XOM", 0.10, 0.3))], bl=bl).expected.mu["XOM"]
    more = run([macro(v("XOM", 0.10, 0.3))], bl=bl, trust={"global_macro": 2.0}).expected.mu["XOM"]
    less = run([macro(v("XOM", 0.10, 0.3))], bl=bl, trust={"global_macro": 0.5}).expected.mu["XOM"]
    assert 0 < less < base < more < 0.10
    none = run([macro(v("XOM", 0.10, 0.3))], bl=bl, trust={"global_macro": 0.0})
    assert none.expected.mu["XOM"] == 0.0 and none.prior_only
    assert [d.reason for d in none.dropped] == ["zero_confidence"]


def test_the_pods_own_confidence_is_used_as_given() -> None:
    # The Director's and the PM's trusts are inside the pods' confidences; BL does not re-apply
    # them: with the default trust 1 the effective confidence is the proposal's c.
    res = run([macro(v("XOM", 0.10, 0.37))])
    assert res.views[0].confidence == 0.37 and res.views[0].trust == 1.0


def test_contributions_sum_to_mu_and_name_every_source() -> None:
    res = run(
        [
            fund(*LONG_TOTAL),
            macro(v("SPY", 0.08, 0.5), v("XOM", -0.03, 0.4)),
            prop("systematic", [v("CVX", 0.04, 0.6)]),
        ],
        bl={"prior": "equilibrium", "max_abs_mu": 0.07},
    )
    contrib = res.expected.source_contributions
    mu = res.expected.mu
    assert set(mu) == set(SYMBOLS)
    for s in SYMBOLS:
        assert "prior" in contrib[s] and "momentum" in contrib[s]
        assert math.fsum(contrib[s].values()) == pytest.approx(mu[s], abs=1e-12)
    assert any("clip" in c for c in contrib.values())  # max_abs_mu 0.07 binds on some names
    pods = {k for c in contrib.values() for k in c} - {"prior", "momentum", "clip"}
    assert pods == {"fundamental_ls", "global_macro", "systematic"}


def test_a_pod_whose_views_were_all_dropped_has_no_entry_and_a_warning_is_logged() -> None:
    with capture_logs() as logs:
        res = run([macro(v("XOM", 0.10, 0.5)), prop("systematic", [v("ZZZZ", 0.05, 0.5)])])
    assert all("systematic" not in c for c in res.expected.source_contributions.values())
    warned = [x for x in logs if x["event"] == "black_litterman.pod_without_views"]
    assert len(warned) == 1 and warned[0]["pod"] == "systematic"
    assert warned[0]["log_level"] == "warning" and "not_in_universe" in str(warned[0]["reasons"])


def test_a_pods_entry_is_mu_minus_the_other_sources_and_the_clip() -> None:
    res = run([fund(*LONG_TOTAL), macro(v("XOM", -0.03, 0.4))], bl={"prior": "equilibrium"})
    c = res.expected.source_contributions
    for s in SYMBOLS:
        own = c[s]["prior"] + c[s]["momentum"] + c[s].get("global_macro", 0.0)
        others = c[s].get("fundamental_ls", 0.0) + c[s].get("clip", 0.0)
        assert own == pytest.approx(res.expected.mu[s] - others, abs=1e-12)


# guardrails (R9) ---------------------------------------------------------------------------------


def test_mu_is_bounded_even_for_a_thousand_percent_view_and_the_clip_is_recorded() -> None:
    res = run([macro(v("XOM", 10.0, 0.95, 63), v("SPY", -0.9, 0.9, 63))])
    assert all(abs(m) <= 0.50 for m in res.expected.mu.values())
    assert {x.ticker for x in res.clipped_views} == {"XOM", "SPY"}
    assert all(abs(x.q_clipped) == 0.50 for x in res.clipped_views)
    tight = run([macro(v("XOM", 0.4, 0.95))], bl={"prior": "equilibrium", "max_abs_mu": 0.03})
    assert all(abs(m) <= 0.03 + 1e-15 for m in tight.expected.mu.values())
    assert tight.clipped_names and all(
        "clip" in tight.expected.source_contributions[s] for s in tight.clipped_names
    )
    for s in SYMBOLS:
        assert math.fsum(tight.expected.source_contributions[s].values()) == pytest.approx(
            tight.expected.mu[s], abs=1e-12
        )


def test_the_short_horizon_shrink_moves_q_toward_p_pi() -> None:
    res = run([macro(v("XOM", 0.20, 0.5, 2))], bl={"prior": "equilibrium"})
    (x,) = res.views
    p = _row(res, "global_macro", "XOM")
    p_pi = float(p @ res.prior.to_numpy())
    assert x.horizon_factor == pytest.approx(0.4)
    assert x.q_effective == pytest.approx(p_pi + 0.4 * (x.q_placed - p_pi), abs=1e-14)
    full = run([macro(v("XOM", 0.20, 0.5, 21))], bl={"prior": "equilibrium"}).views[0]
    assert full.q_effective == full.q_placed


def test_a_full_confidence_view_is_capped_so_it_is_not_met_exactly() -> None:
    res = run([macro(v("XOM", 0.10, 1.0))], bl={"momentum_ic": 0.0})
    (x,) = res.views
    assert x.confidence == 0.95 and res.capped == (x,)
    assert abs(res.mu_bl["XOM"] - x.q_placed) > 1e-3


# universe and spillover (R8) ---------------------------------------------------------------------


def test_uncovered_names_are_listed_and_views_outside_the_universe_are_dropped() -> None:
    universe = [s for s in SYMBOLS if s != "CVX"] + ["ZZZZ"]
    res = run(
        [macro(v("CVX", 0.1, 0.5), v("ZZZZ", 0.1, 0.5), v("XOM", 0.1, 0.5))], universe=universe
    )
    assert res.uncovered == ("ZZZZ",)
    assert "ZZZZ" not in res.expected.mu and "CVX" not in res.expected.mu
    assert {(d.ticker, d.reason) for d in res.dropped} == {
        ("CVX", "not_in_universe"),
        ("ZZZZ", "not_in_universe"),
    }
    assert [x.ticker for x in res.views] == ["XOM"]


def test_spillover_to_a_name_without_a_view_equals_gain_times_the_surprise() -> None:
    res = run([macro(v("XOM", 0.15, 0.7))], bl={"prior": "equilibrium"})
    assert "CVX" not in {x.ticker for x in res.views}
    j = SYMBOLS.index("CVX")
    surprise = np.array(
        [x.q_effective - _row(res, x.pod, x.ticker) @ res.prior.to_numpy() for x in res.views]
    )
    spill = res.gain.to_numpy()[j] @ surprise
    assert spill != 0.0
    assert res.mu_bl["CVX"] - res.prior["CVX"] == pytest.approx(spill, abs=1e-14)


# time (R12) --------------------------------------------------------------------------------------


def test_look_ahead_is_refused() -> None:
    with pytest.raises(LookAheadError):
        run([macro(v("XOM", 0.1, 0.5))], as_of=AS_OF - timedelta(days=1))  # proposal dated AS_OF
    same_day = risk_model(as_of=AS_OF)
    with pytest.raises(LookAheadError):  # equal: would include the decision day's close
        run([], model=same_day)
    with pytest.raises(LookAheadError):
        run([], model=risk_model(as_of=AS_OF + timedelta(days=3)))
    with pytest.raises(LookAheadError):
        run([], market=style_inputs(data_date=AS_OF))
    with pytest.raises(LookAheadError):
        run([], market=style_inputs(data_date=AS_OF + timedelta(days=2)))


def test_a_model_older_than_the_limit_is_an_error() -> None:
    old = risk_model(as_of=date(2023, 12, 29))
    with pytest.raises(DataError, match="model"):
        run([], model=old, market=style_inputs(data_date=date(2023, 12, 29)))
    assert run(
        [],
        model=old,
        bl={"max_model_age_sessions": 252},
        market=style_inputs(data_date=date(2023, 12, 29)),
    )


def test_expired_and_stale_views_reach_dropped() -> None:
    day = CAL.offset(AS_OF, -12)
    res = run([prop("global_macro", [v("XOM", 0.1, 0.5, 63), v("CVX", 0.1, 0.5, 3)], day=day)])
    assert {(d.ticker, d.reason) for d in res.dropped} == {("XOM", "stale"), ("CVX", "expired")}
    assert res.prior_only


# fail safe (R13) ---------------------------------------------------------------------------------


def test_no_views_gives_the_prior_and_a_warning() -> None:
    with capture_logs() as logs:
        res = run([macro(v("XOM", 0.1, 0.0))], bl={"prior": "equilibrium"})
    assert res.prior_only is True
    assert np.allclose(res.mu_bl.to_numpy(), res.prior.to_numpy(), atol=0)
    assert np.allclose([res.expected.mu[s] for s in SYMBOLS], res.prior.to_numpy(), atol=1e-15)
    assert any(
        x["event"] == "black_litterman.prior_only" and x["log_level"] == "warning" for x in logs
    )
    # the covariance with no views is (1 + tau) Sigma
    assert np.allclose(res.sigma_bl.to_numpy(), 1.05 * annual_sigma().to_numpy(), rtol=1e-12)


def test_an_empty_universe_gives_an_empty_result() -> None:
    res = run([macro(v("XOM", 0.1, 0.5))], universe=[])
    assert res.expected.mu == {} and res.expected.source_contributions == {}
    assert res.sigma_bl.shape == (0, 0) and res.prior_only is True


def test_inconsistent_inputs_raise() -> None:
    with pytest.raises(ValueError, match="no such configured pod"):
        run([prop("nobody", [v("XOM", 0.1, 0.5)])])
    with pytest.raises(ValueError, match="trust"):
        run([macro(v("XOM", 0.1, 0.5))], trust={"research_director": 0.5})
    with pytest.raises(ValueError, match="more than one"):
        run([macro(v("XOM", 0.1, 0.5)), macro(v("CVX", 0.1, 0.5))])


# outputs (R15) -----------------------------------------------------------------------------------


def test_views_by_pod_horizons_and_counts() -> None:
    res = run(
        [
            macro(v("XOM", 0.10, 0.3, 21), v("SPY", 0.05, 1.0, 21), v("CVX", 0.1, 0.0)),
            prop("event_driven", [v("XOM", 0.04, 0.6, 63)]),
        ]
    )
    assert dict(res.views_by_pod) == {"global_macro": ("XOM", "SPY"), "event_driven": ("XOM",)}
    assert res.horizon_days["XOM"] == pytest.approx((0.3 * 21 + 0.6 * 63) / 0.9)
    assert res.horizon_days["SPY"] == 21 and "CVX" not in res.horizon_days
    assert res.counts["global_macro"] == {"placed": 2, "capped": 1, "dropped_zero_confidence": 1}
    assert res.counts["event_driven"] == {"placed": 1, "capped": 0}


def test_sigma_bl_is_symmetric_and_psd_and_m_is_the_difference() -> None:
    res = run([fund(*LONG_TOTAL), macro(v("SPY", 0.1, 0.9))])
    s = res.sigma_bl.to_numpy()
    assert np.array_equal(s, s.T)
    assert np.linalg.eigvalsh(s).min() > 0
    assert np.linalg.eigvalsh(res.cov_mean.to_numpy()).min() >= -1e-12 * np.trace(s)
    assert np.allclose(s, annual_sigma().to_numpy() + res.cov_mean.to_numpy(), rtol=0, atol=1e-15)


def test_the_result_carries_the_contract_and_pods_that_sent_weights() -> None:
    res = run([prop("statarb", target_weights={"XOM": 0.01}), prop("event_driven", exits=["CVX"])])
    assert isinstance(res.expected, ExpectedReturns) and res.expected.as_of == AS_OF
    assert res.weight_pods == ("statarb",) and res.exit_pods == ("event_driven",)
    assert list(res.symbols) == list(SYMBOLS)


def test_a_logged_summary_line_carries_the_counts() -> None:
    with capture_logs() as logs:
        run([macro(v("XOM", 0.1, 0.5))])
    (line,) = [x for x in logs if x["event"] == "black_litterman.expected_returns"]
    assert line["placed"] == 1 and line["prior"] == "zero_alpha" and line["names"] == len(SYMBOLS)


# properties (D7) ---------------------------------------------------------------------------------

_pods = st.sampled_from(["fundamental_ls", "global_macro", "systematic", "event_driven"])
_view = st.builds(
    v,
    st.sampled_from(list(SYMBOLS)),
    st.floats(-0.9, 5.0, allow_nan=False, allow_subnormal=False),
    st.floats(1e-4, 1.0, allow_nan=False, allow_subnormal=False),
    st.sampled_from([1, 5, 21, 63]),
)


@st.composite
def _proposals(draw: st.DrawFn) -> list[PodProposal]:
    pods = draw(st.lists(_pods, min_size=1, max_size=4, unique=True))
    out = []
    for pod in pods:
        views = draw(st.lists(_view, min_size=0, max_size=5, unique_by=lambda x: x.ticker))
        out.append(prop(pod, views))
    return out


@settings(derandomize=True, deadline=None, max_examples=40)
@given(proposals=_proposals(), prior=st.sampled_from(["zero_alpha", "equilibrium"]))
def test_properties_sum_bound_determinism_and_order(
    proposals: list[PodProposal], prior: str
) -> None:
    res = run(proposals, bl={"prior": prior})
    for s in SYMBOLS:
        sources = res.expected.source_contributions[s]
        assert math.fsum(sources.values()) == pytest.approx(res.expected.mu[s], abs=1e-9)
        assert abs(res.expected.mu[s]) <= 0.50 + 1e-15
    again = run(proposals, bl={"prior": prior})
    assert again.expected == res.expected
    assert np.array_equal(again.sigma_bl.to_numpy(), res.sigma_bl.to_numpy())
    shuffled = run(list(reversed(proposals)), bl={"prior": prior})
    assert shuffled.expected == res.expected


@settings(derandomize=True, deadline=None, max_examples=25)
@given(
    r=st.floats(-0.5, 0.5, allow_nan=False, allow_subnormal=False),
    ticker=st.sampled_from(list(SYMBOLS)),
)
def test_a_single_view_at_the_cap_moves_exactly_the_cap_of_the_way(r: float, ticker: str) -> None:
    res = run([macro(v(ticker, r, 1.0))], bl={"prior": "equilibrium"})
    (x,) = res.views
    p = _row(res, "global_macro", ticker)
    full = bl_posterior(
        res.prior.to_numpy(),
        annual_sigma().to_numpy(),
        p[None, :],
        np.array([x.q_effective]),
        np.zeros(1),
        tau=0.05,
    ).mu
    assert np.allclose(
        res.mu_bl.to_numpy() - res.prior.to_numpy(),
        0.95 * (full - res.prior.to_numpy()),
        rtol=0,
        atol=1e-12,
    )


def test_a_view_that_agrees_with_the_prior_adds_no_contribution_entry() -> None:
    res = run([macro(v("XOM", 0.0, 0.5))], bl={"momentum_ic": 0.0})
    assert len(res.views) == 1 and not res.prior_only
    assert all(set(c) == {"prior"} for c in res.expected.source_contributions.values())


# --- Task 9: edge tests that pin what mutation testing showed was not pinned --------------------
# Each test names the behaviour it protects: error messages that name the offending argument,
# boundaries, the labels of the result frames, the log fields and the counts.


def _finite_msg(name: str) -> str:
    return f"^{name} must be finite$"


def test_market_variance_errors_name_the_argument() -> None:
    w = CAP.copy()
    for fn in (
        lambda s, x: risk_aversion(s, x, 0.4),
        lambda s, x: equilibrium_prior(s, x, 2.5),
    ):
        with pytest.raises(ValueError, match=r"^sigma must have shape \(7, 7\), got \(6, 6\)$"):
            fn(np.eye(6), w)
        with pytest.raises(ValueError, match=_finite_msg("sigma")):
            fn(SIGMA * np.nan, w)
        with pytest.raises(ValueError, match=_finite_msg("w_mkt")):
            fn(SIGMA, w * np.nan)
    with pytest.raises(ValueError, match=r"^delta must be finite$"):
        equilibrium_prior(SIGMA, w, float("inf"))


@pytest.mark.parametrize("name", ["prior", "sigma", "p", "q", "omega"])
def test_bl_posterior_names_the_non_finite_argument(name: str) -> None:
    args = _ok_args()
    args[name] = args[name] * np.nan
    with pytest.raises(ValueError, match=_finite_msg(name)):
        bl_posterior(**args, tau=TAU)


def test_bl_posterior_shape_and_sign_errors_say_what_is_wrong() -> None:
    ok = _ok_args()
    with pytest.raises(ValueError, match=r"^sigma must have shape \(7, 7\), got \(6, 6\)$"):
        bl_posterior(**{**ok, "sigma": np.eye(6)}, tau=TAU)
    with pytest.raises(ValueError, match=r"^p must have shape \(k, 7\), got \(2, 6\)$"):
        bl_posterior(**{**ok, "p": np.ones((2, 6))}, tau=TAU)
    with pytest.raises(ValueError, match=r"^q must have shape \(2,\), got \(3,\)$"):
        bl_posterior(**{**ok, "q": np.ones(3)}, tau=TAU)
    with pytest.raises(ValueError, match=r"^omega must be the diagonal, shape \(2,\), got \(3,\)$"):
        bl_posterior(**{**ok, "omega": np.ones(3)}, tau=TAU)
    with pytest.raises(ValueError, match=r"^omega must be non-negative$"):
        bl_posterior(**{**ok, "omega": np.array([-1.0, 1.0])}, tau=TAU)


def test_bl_posterior_without_views_returns_float_arrays_of_the_right_shape() -> None:
    post = bl_posterior(
        np.zeros(7, dtype=int), SIGMA, np.zeros((0, 7)), np.zeros(0), np.zeros(0), tau=TAU
    )
    assert post.mu.dtype == np.float64 and post.mu.shape == (7,)
    assert post.gain.shape == (7, 0)
    assert np.allclose(post.cov_mean, TAU * SIGMA)


def test_the_posterior_does_not_depend_on_the_scale_of_p_and_q() -> None:
    # the pseudo-inverse cut-off is relative to the scale of P tau Sigma P': rows 1e-5 times
    # smaller (with Q scaled alike) are the same views, and must not be cut off as noise
    pi = equilibrium_prior(SIGMA, CAP, DELTA)
    c = np.array([0.5, 0.5])
    base = bl_posterior(pi, SIGMA, P, Q, idzorek_omega(P, SIGMA, c, tau=TAU), tau=TAU)
    for s in (1e-5, 1e5):
        small = bl_posterior(
            pi, SIGMA, P * s, Q * s, idzorek_omega(P * s, SIGMA, c, tau=TAU), tau=TAU
        )
        assert np.max(np.abs(small.mu - base.mu)) < 1e-9
        assert np.max(np.abs(small.cov_mean - base.cov_mean)) < 1e-9


@pytest.mark.parametrize(
    ("gap", "kept"),
    [(1e-6, False), (3.5e-6, False), (5e-6, True), (1e-5, True)],
)
def test_the_pseudo_inverse_cuts_off_at_1e_12_of_the_largest_eigenvalue(
    gap: float, kept: bool
) -> None:
    # Two certain views whose rows differ by `gap` in another name's direction: the smallest
    # eigenvalue of A is `ratio` times the largest, with ratio = 0.64e-12 (gap / 1e-6)^2 here.
    # Below the cut-off (1e-12) the pair is one view (the single-view posterior); above it, the
    # tiny difference is a real second constraint and moves the posterior by about 2.4 pp.
    pi = equilibrium_prior(SIGMA, CAP, DELTA)
    p1 = np.eye(7)[3]
    p = np.vstack([p1, p1 + gap * np.eye(7)[0]])
    eig = np.linalg.eigvalsh(p @ (TAU * SIGMA) @ p.T)
    assert bool(eig[0] / eig[-1] > 1e-12) is kept  # the case is on the intended side of the cut-off
    q = np.array([0.04, 0.04])
    pair = bl_posterior(pi, SIGMA, p, q, np.zeros(2), tau=TAU)
    one = bl_posterior(pi, SIGMA, p1[None], q[:1], np.zeros(1), tau=TAU)
    moved = float(np.max(np.abs(pair.mu - one.mu)))
    assert bool(moved > 1e-3) is kept
    if not kept:
        assert moved < 1e-6


def test_a_pick_row_of_zeros_is_no_view_at_all() -> None:
    pi = equilibrium_prior(SIGMA, CAP, DELTA)
    post = bl_posterior(pi, SIGMA, np.zeros((1, 7)), np.array([0.1]), np.zeros(1), tau=TAU)
    assert np.array_equal(post.mu, pi) and np.all(post.gain == 0.0)


def test_idzorek_errors_name_the_argument_and_the_shape() -> None:
    c2 = np.array([0.5, 0.5])
    with pytest.raises(ValueError, match=r"^confidence must have shape \(2,\), got \(1,\)$"):
        idzorek_omega(P, SIGMA, np.array([0.5]), tau=TAU)
    with pytest.raises(ValueError, match=r"^sigma must have shape \(7, 7\), got \(3, 3\)$"):
        idzorek_omega(P, SIGMA[:3, :3], c2, tau=TAU)
    with pytest.raises(ValueError, match=_finite_msg("p")):
        idzorek_omega(P * np.nan, SIGMA, c2, tau=TAU)
    with pytest.raises(ValueError, match=_finite_msg("sigma")):
        idzorek_omega(P, SIGMA * np.nan, c2, tau=TAU)
    with pytest.raises(ValueError, match=r"^confidence must be finite and in \(0, 1\]"):
        idzorek_omega(P, SIGMA, np.array([0.5, 0.0]), tau=TAU)
    with pytest.raises(ValueError, match=r"^omega is not finite: a confidence is too small$"):
        idzorek_omega(P, SIGMA, np.array([0.5, 5e-324]), tau=TAU)


def test_idzorek_overflow_is_an_error_not_a_numpy_warning() -> None:
    import warnings

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        # a confidence so small that tau (1 - c) / c overflows, on a row with no variance
        with pytest.raises(ValueError, match="omega is not finite"):
            idzorek_omega(np.zeros((1, 7)), SIGMA, np.array([5e-324]), tau=TAU)
        # a row so large that its variance overflows, at full confidence: 0 x inf
        with pytest.raises(ValueError, match="omega is not finite"):
            idzorek_omega(np.eye(7)[:1] * 1e200, SIGMA, np.array([1.0]), tau=TAU)


def test_a_cap_below_one_is_still_a_cap() -> None:
    caps = CAPS.copy()
    caps["GS"] = 0.5  # tiny against the others, but positive and finite
    w, no_cap = market_weights(style_inputs(caps=caps), SYMBOLS, ETFS)
    assert "GS" not in no_cap and 0.0 < w["GS"] < 1e-6


def test_all_caps_missing_error_message() -> None:
    zero = CAPS * 0.0
    with pytest.raises(DataError, match=r"^no usable market cap among the universe's stocks$"):
        market_weights(style_inputs(caps=zero), SYMBOLS, ETFS)


def test_the_missing_momentum_factor_error_says_which_key_to_set() -> None:
    with pytest.raises(
        ConfigError,
        match=r"^the risk model has no 'momentum' factor but portfolio\.black_litterman"
        r"\.momentum_ic is 0\.01; set it to 0 or use a model with the momentum style$",
    ):
        momentum_tilt(risk_model(with_momentum=False), SYMBOLS, 0.01, horizon=21, periods=PER)


def test_an_etf_listed_first_does_not_hide_the_stocks_after_it() -> None:
    sec = sectors_of(MODEL, ("SPY", *STOCKS))
    assert sec["SPY"] is None
    assert {s: sec[s] for s in STOCKS} == SECTOR_OF


def test_time_errors_say_which_input_is_too_new_or_too_old() -> None:
    with pytest.raises(LookAheadError, match=r"^the risk model is dated 2024-03-18, not before"):
        run([], model=risk_model(as_of=AS_OF))
    with pytest.raises(LookAheadError, match=r"^the market caps are dated 2024-03-18, not before"):
        run([], market=style_inputs(data_date=AS_OF))


def test_a_model_exactly_at_the_age_limit_is_fine_and_one_session_older_is_not() -> None:
    age = len(CAL.sessions(MODEL.as_of + timedelta(days=1), AS_OF))
    assert run([], bl={"max_model_age_sessions": age}).prior_only
    with pytest.raises(DataError, match=rf"^the risk model is {age} sessions old"):
        run([], bl={"max_model_age_sessions": age - 1})


def test_total_views_subtract_the_risk_free_rate() -> None:
    base = cfg_with()
    metrics = base.quant.metrics.model_copy(update={"risk_free_annual": 0.03})
    cfg = base.model_copy(update={"quant": base.quant.model_copy(update={"metrics": metrics})})
    res = expected_returns(
        [fund(v("XOM", 0.20, 0.6, 63))],
        MODEL,
        as_of=AS_OF,
        universe=SYMBOLS,
        market=MARKET,
        config=cfg,
        calendar=CAL,
    )
    x = res.views[0]
    assert res.premium is not None and x.beta is not None
    assert x.q_placed == pytest.approx(x.q_clipped - 0.03 - x.beta * res.premium, abs=1e-15)


def test_a_sector_with_exactly_two_names_can_still_place_a_relative_view() -> None:
    universe = [s for s in SYMBOLS if s != "COP"]  # Energy keeps XOM and CVX
    res = run([prop("systematic", [v("XOM", 0.05, 0.5)])], universe=universe)
    assert [x.ticker for x in res.views] == ["XOM"] and not res.dropped
    row = _row(res, "systematic", "XOM")
    sector_part = row + res.views[0].beta * res.w_mkt.to_numpy()  # type: ignore[operator, union-attr]
    assert sector_part[universe.index("XOM")] == pytest.approx(0.5)
    assert sector_part[universe.index("CVX")] == pytest.approx(-0.5)


def test_defaults_come_from_the_config_and_the_calendar_of_the_config() -> None:
    res = expected_returns([], MODEL, as_of=AS_OF, universe=SYMBOLS, market=MARKET)
    assert res.prior_only and set(res.expected.mu) == set(SYMBOLS)


def test_the_given_calendar_is_the_one_used() -> None:
    class Slow(TradingCalendar):
        def sessions(self, start: date, end: date) -> tuple[date, ...]:
            return tuple(AS_OF for _ in range(99))

    with pytest.raises(DataError, match="99 sessions old"):
        expected_returns(
            [],
            MODEL,
            as_of=AS_OF,
            universe=SYMBOLS,
            market=MARKET,
            config=cfg_with(),
            calendar=Slow(config=AtlasConfig().calendar),
        )


def test_no_market_inputs_are_reported_as_none_and_empty() -> None:
    res = run([macro(v("SPY", 0.1, 0.5))], market=None)
    assert res.premium is None and res.delta is None and res.beta is None and res.w_mkt is None
    assert res.no_cap == ()


def test_each_placed_view_carries_its_basis_and_raw_inputs() -> None:
    res = run([fund(v("XOM", 0.20, 0.6, 63)), macro(v("SPY", 0.05, 0.5, 21))])
    by = {x.ticker: x for x in res.views}
    assert by["XOM"].basis.value == "total" and by["SPY"].basis.value == "excess"
    assert by["XOM"].q_raw == 0.20 and by["XOM"].confidence_raw == 0.6
    assert by["SPY"].q_raw == 0.05 and by["SPY"].confidence_raw == 0.5


def test_the_result_frames_are_labelled_by_name() -> None:
    res = run([fund(v("XOM", 0.20, 0.6, 63), v("JPM", -0.10, 0.5, 63))])
    names = list(res.symbols)
    assert list(res.sigma_bl.index) == names and list(res.sigma_bl.columns) == names
    assert list(res.cov_mean.index) == names and list(res.cov_mean.columns) == names
    assert list(res.pick.columns) == names and len(res.pick) == 2
    assert list(res.gain.index) == names and res.gain.shape == (len(names), 2)
    assert np.allclose(res.tilt.to_numpy(), tilt_expected().to_numpy())
    assert list(res.tilt.index) == names


def test_the_counts_per_pod_add_up_placed_capped_and_each_drop_reason() -> None:
    res = run(
        [
            fund(v("XOM", 0.20, 0.5, 63), v("JPM", 0.10, 0.5, 63)),
            macro(v("QQQQ", 0.05, 0.5), v("RRRR", 0.05, 0.5)),
        ],
        trust={"fundamental_ls": 4.0},
    )
    assert {p: dict(c) for p, c in res.counts.items()} == {
        "fundamental_ls": {"placed": 2, "capped": 2},
        "global_macro": {"placed": 0, "capped": 0, "dropped_not_in_universe": 2},
    }


def test_the_clipped_names_are_exactly_those_with_a_clip_term() -> None:
    res = run([fund(v("XOM", 0.60, 0.9, 63), v("JPM", -0.50, 0.9, 63))], bl={"max_abs_mu": 0.05})
    contrib = res.expected.source_contributions
    want = {s for s in SYMBOLS if "clip" in contrib[s]}
    assert want and want != set(SYMBOLS)
    assert set(res.clipped_names) == want


def test_the_summary_log_carries_the_counts_of_the_run() -> None:
    with capture_logs() as logs:
        res = run(
            [fund(v("XOM", 0.60, 0.9, 63), v("QQQQ", 0.05, 0.5), v("RRRR", 0.05, 0.5))],
            bl={"prior": "equilibrium", "max_abs_mu": 0.05},
            trust={"fundamental_ls": 2.0},
            universe=(*SYMBOLS, "ZZZZ"),
        )
    (info,) = [x for x in logs if x["event"] == "black_litterman.expected_returns"]
    assert info["log_level"] == "info" and info["prior"] == "equilibrium"
    assert info["names"] == len(SYMBOLS) and info["placed"] == 1
    assert info["dropped"] == {"not_in_universe": 2}
    assert info["capped"] == 1 and info["clipped_views"] == 1 and info["uncovered"] == 1
    assert info["clipped_names"] == len(res.clipped_names) >= 1
    assert info["delta"] == res.delta and res.delta is not None


def test_the_prior_only_warning_says_how_many_names() -> None:
    with capture_logs() as logs:
        run([])
    (warned,) = [x for x in logs if x["event"] == "black_litterman.prior_only"]
    assert warned["names"] == len(SYMBOLS)


def test_missing_caps_are_an_error_that_says_when_they_are_needed() -> None:
    with pytest.raises(
        DataError,
        match=r"^market caps are needed \(the equilibrium prior, or total or sector-relative "
        r"views\) but `market` was not given$",
    ):
        run([], bl={"prior": "equilibrium"}, market=None)


def test_a_model_without_sector_factors_is_a_data_error_for_every_stock() -> None:
    keep = [i for i, f in enumerate(MODEL.factors) if f not in SECTOR_OF.values()]
    bare = RiskModel(
        as_of=MODEL.as_of,
        symbols=MODEL.symbols,
        factors=tuple(MODEL.factors[i] for i in keep),
        x=MODEL.x[:, keep],
        f=MODEL.f[np.ix_(keep, keep)],
        d=MODEL.d,
        etfs=MODEL.etfs,
    )
    with pytest.raises(DataError, match=r"^XOM: expected exactly one sector exposure"):
        sectors_of(bare, SYMBOLS)


def test_the_calendar_comes_from_the_config_when_none_is_given() -> None:
    base = cfg_with()
    short = base.model_copy(
        update={
            "calendar": base.calendar.model_copy(
                update={"start": date(2024, 1, 2), "end": date(2024, 3, 1)}
            )
        }
    )
    with pytest.raises(ValueError, match="outside the calendar"):
        expected_returns([], MODEL, as_of=AS_OF, universe=SYMBOLS, market=MARKET, config=short)
