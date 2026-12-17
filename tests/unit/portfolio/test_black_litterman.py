"""Stage 41 Tasks 3-6: the Black-Litterman maths, the Idzorek mapping and `expected_returns`.

Task 3 (this part): the maths against He & Litterman (1999). The reference values come from
`artifacts/reference/he_litterman_reference.py` (mpmath at 50 digits in the precision form,
cross-checked with PyPortfolioOpt); the fixture holds its raw output and its provenance.
The paper's printed optimal-weights table could not be obtained (plan R3c): the weights
below are "computed from the paper's inputs; printed table not obtained".
"""

import json
from pathlib import Path

import numpy as np
import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from atlas.portfolio.black_litterman import (
    bl_posterior,
    equilibrium_prior,
    idzorek_omega,
    market_betas,
    risk_aversion,
)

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
