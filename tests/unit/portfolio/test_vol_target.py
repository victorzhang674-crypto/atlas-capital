"""Stage 42 Task 4: the vol target, the pods' vol budgets and the risk numbers the optimiser
takes from the risk model (`atlas.portfolio.vol_target`; plan R1, R8)."""

import math
from dataclasses import FrozenInstanceError
from datetime import date, timedelta
from typing import Any

import numpy as np
import pandas as pd
import pytest
from bl_world import AS_OF, MODEL_DAY, SYMBOLS, risk_model

from atlas.core.config import AtlasConfig, LimitsConfig
from atlas.core.errors import DataError, LookAheadError
from atlas.portfolio.vol_target import (
    FactorForm,
    benchmark_betas,
    effective_target,
    ex_ante_vol,
    factor_form,
    pod_vol_budgets,
    target_vol,
)
from atlas.quant.regime.state import RegimeState
from atlas.quant.risk_model.analytics import portfolio_risk
from atlas.quant.risk_model.factor_model import RiskModel

P = 252


def regime(scalar: float = 1.0, *, as_of: date = AS_OF) -> RegimeState:
    return RegimeState(
        as_of=as_of,
        data_date=as_of - timedelta(days=3),
        vol_regime="NORMAL",
        trend_regime="NEUTRAL",
        hmm_probs=None,
        hmm_labels=(),
        macro_quadrant=None,
        stress_flag=False,
        risk_scalar=scalar,
    )


def two_factor_model(f: np.ndarray) -> RiskModel:
    """Three names on two factors with the factor covariance `f`."""
    return RiskModel(
        as_of=MODEL_DAY,
        symbols=("A", "B", "SPY"),
        factors=("f1", "f2"),
        x=np.array([[1.0, 0.2], [0.5, -1.0], [1.0, 0.0]]),
        f=f,
        d=np.array([1e-4, 2e-4, 1e-5]),
    )


def dense(model: RiskModel, symbols: tuple[str, ...]) -> np.ndarray:
    return P * model.cov(symbols).to_numpy()


def rebuilt(form: FactorForm) -> np.ndarray:
    exposures = form.g @ form.x.T
    return exposures.T @ exposures + np.diag(form.specific_vol**2)


@pytest.mark.parametrize("symbols", [SYMBOLS, ("MSFT", "XOM", "SPY"), ("JPM",)])
def test_the_factor_form_rebuilds_the_annual_covariance(symbols: tuple[str, ...]) -> None:
    model = risk_model()
    form = factor_form(model, symbols, periods=P)
    expected = dense(model, symbols)
    np.testing.assert_allclose(rebuilt(form), expected, rtol=1e-12, atol=0.0)
    w = np.linspace(-0.04, 0.05, len(symbols))
    assert form.vol(w) == pytest.approx(math.sqrt(w @ expected @ w), rel=1e-12)


def test_a_rank_deficient_factor_covariance_works() -> None:
    a = np.array([[0.01], [0.02]])  # rank 1: Cholesky would fail
    model = two_factor_model(a @ a.T)
    form = factor_form(model, model.symbols, periods=P)
    np.testing.assert_allclose(rebuilt(form), dense(model, model.symbols), rtol=1e-12, atol=0.0)


def test_a_factor_covariance_of_zero_works() -> None:
    model = two_factor_model(np.zeros((2, 2)))
    form = factor_form(model, model.symbols, periods=P)
    assert np.array_equal(form.g, np.zeros((2, 2)))


@pytest.mark.parametrize(
    "f", [np.diag([1e-4, -1e-6]), np.diag([1e-4, -2e-16]), np.diag([-1e-4, -1e-4])]
)
def test_an_indefinite_factor_covariance_is_refused(f: np.ndarray) -> None:
    with pytest.raises(DataError, match="not positive semi-definite"):
        factor_form(two_factor_model(f), ("A", "B"), periods=P)


def test_a_rounding_sized_negative_eigenvalue_is_read_as_zero() -> None:
    form = factor_form(two_factor_model(np.diag([1e-4, -5e-17])), ("A", "B"), periods=P)
    assert np.isfinite(form.g).all()
    assert np.linalg.matrix_rank(form.g) == 1


def test_the_factor_form_is_read_only_and_checks_its_inputs() -> None:
    model = risk_model()
    form = factor_form(model, ("XOM", "SPY"), periods=P)
    with pytest.raises(FrozenInstanceError):
        form.g = form.g  # type: ignore[misc]
    for array in (form.x, form.g, form.specific_vol):
        with pytest.raises(ValueError, match="read-only"):
            array[0] = 1.0
    with pytest.raises(ValueError, match="one weight per name"):
        form.vol(np.array([0.1]))
    with pytest.raises(DataError, match="not in the risk model"):
        factor_form(model, ("XOM", "NOPE"), periods=P)
    with pytest.raises(ValueError, match="periods"):
        factor_form(model, ("XOM",), periods=0)


def test_the_factor_form_of_no_names_has_no_risk() -> None:
    assert factor_form(risk_model(), (), periods=P).vol(np.zeros(0)) == 0.0


@pytest.mark.parametrize("symbols", [("JPM", "JPM"), ("MSFT", "XOM", "MSFT")])
def test_duplicated_symbols_are_refused(symbols: tuple[str, ...]) -> None:
    # A repeated name would get independent specific risk per copy and understate the vol.
    model = risk_model()
    with pytest.raises(ValueError, match="duplicate"):
        factor_form(model, symbols, periods=P)
    with pytest.raises(ValueError, match="duplicate"):
        benchmark_betas(model, symbols, "SPY")


def test_the_factor_form_uses_its_periods() -> None:
    model = risk_model()
    symbols = ("MSFT", "XOM", "SPY")
    w = np.array([0.05, -0.03, 0.10])
    quarter = factor_form(model, symbols, periods=63).vol(w)
    config = AtlasConfig(quant={"features": {"sessions_per_year": 63}})
    weights = pd.Series(w, index=list(symbols))
    assert quarter == pytest.approx(ex_ante_vol(model, weights, config=config), rel=1e-12)
    assert quarter == pytest.approx(factor_form(model, symbols, periods=P).vol(w) / 2, rel=1e-12)


def test_ex_ante_vol_is_the_risk_models_annual_vol() -> None:
    model = risk_model()
    config = AtlasConfig()
    weights = pd.Series({"MSFT": 0.05, "XOM": -0.03, "SPY": 0.10})
    vol = ex_ante_vol(model, weights, config=config)
    assert vol == pytest.approx(portfolio_risk(model, weights).annual_vol(config=config), rel=1e-12)
    cov = dense(model, tuple(weights.index))
    assert vol == pytest.approx(math.sqrt(weights.to_numpy() @ cov @ weights.to_numpy()), rel=1e-12)
    assert ex_ante_vol(model, pd.Series(dtype="float64"), config=config) == 0.0


def test_ex_ante_vol_uses_the_configured_sessions_per_year() -> None:
    model = risk_model()
    weights = pd.Series({"MSFT": 0.05})
    config = AtlasConfig(quant={"features": {"sessions_per_year": 63}})
    assert ex_ante_vol(model, weights, config=config) == pytest.approx(
        ex_ante_vol(model, weights, config=AtlasConfig()) / 2, rel=1e-12
    )


def test_ex_ante_vol_refuses_a_held_name_without_a_risk_estimate() -> None:
    with pytest.raises(DataError):
        ex_ante_vol(risk_model(), pd.Series({"NOPE": 0.01}), config=AtlasConfig())


def test_benchmark_betas_come_from_the_model_covariance() -> None:
    model = risk_model()
    symbols = ("MSFT", "XOM", "SPY")
    betas = benchmark_betas(model, symbols, "SPY")
    cov = model.cov()
    assert list(betas.index) == list(symbols)
    for symbol in symbols:
        assert betas[symbol] == pytest.approx(
            cov.loc[symbol, "SPY"] / cov.loc["SPY", "SPY"], rel=1e-12
        )
    assert betas["SPY"] == pytest.approx(1.0, rel=1e-12)
    assert benchmark_betas(model, ("MSFT",), "SPY")["MSFT"] == betas["MSFT"]


@pytest.mark.parametrize(("symbols", "benchmark"), [(("XOM",), "QQQ"), (("NOPE",), "SPY")])
def test_benchmark_betas_need_every_name_in_the_model(
    symbols: tuple[str, ...], benchmark: str
) -> None:
    with pytest.raises(DataError, match="not in the risk model"):
        benchmark_betas(risk_model(), symbols, benchmark)


@pytest.mark.parametrize(("scalar", "expected"), [(1.0, 0.10), (0.5, 0.05), (0.25, 0.025)])
def test_the_target_is_scaled_by_the_regime(scalar: float, expected: float) -> None:
    assert target_vol(LimitsConfig(), regime(scalar), as_of=AS_OF) == pytest.approx(
        expected, rel=1e-12
    )


def test_a_regime_of_another_day_is_refused() -> None:
    with pytest.raises(LookAheadError, match="regime"):
        target_vol(LimitsConfig(), regime(as_of=AS_OF + timedelta(days=1)), as_of=AS_OF)
    with pytest.raises(DataError, match="regime"):
        target_vol(LimitsConfig(), regime(as_of=AS_OF - timedelta(days=1)), as_of=AS_OF)


@pytest.mark.parametrize("data_date", [AS_OF, AS_OF + timedelta(days=1)])
def test_a_regime_that_read_the_decision_day_is_refused(data_date: date) -> None:
    # `RegimeState` refuses this itself; `model_copy` skips that check, and the optimiser
    # must not trust its input (plan R11).
    state = regime().model_copy(update={"data_date": data_date})
    with pytest.raises(LookAheadError, match="data"):
        target_vol(LimitsConfig(), state, as_of=AS_OF)


def test_a_budget_is_a_variance_share() -> None:
    budgets = pod_vol_budgets({"a": 0.36, "b": 0.64}, 0.10)
    assert budgets == {"a": pytest.approx(0.06), "b": pytest.approx(0.08)}
    assert pod_vol_budgets({"a": 0.0, "b": 1.0}, 0.10) == {"a": 0.0, "b": pytest.approx(0.10)}
    assert pod_vol_budgets({"a": 0.5, "b": 0.5 + 5e-10}, 0.10)["b"] > 0
    assert pod_vol_budgets({}, 0.10) == {}


@pytest.mark.parametrize(
    "budgets",
    [
        {"a": 0.5, "b": 0.5 + 1e-6},
        {"a": 0.5, "b": 0.5 + 2e-9},
        {"a": -0.1},
        {"a": 1.1},
        {"a": float("nan")},
        {"a": 0.1, "A ": 0.1},
    ],
)
def test_bad_budgets_are_refused(budgets: dict[str, float]) -> None:
    with pytest.raises(ValueError, match=r"budget|pod"):
        pod_vol_budgets(budgets, 0.10)


@pytest.mark.parametrize("target", [-0.01, float("nan"), float("inf")])
def test_a_bad_fund_target_is_refused(target: float) -> None:
    with pytest.raises(ValueError, match="fund_target"):
        pod_vol_budgets({"a": 0.5}, target)


def test_the_effective_target_adds_the_pods_variances() -> None:
    budgets = {"a": 0.06, "b": 0.08}
    assert effective_target({"a": 0.06, "b": 0.05}, budgets) == pytest.approx(0.0781025, abs=1e-7)
    assert effective_target({"a": 0.09, "b": 0.05}, budgets) == pytest.approx(
        math.sqrt(0.06**2 + 0.05**2), rel=1e-12
    )
    assert effective_target({}, {}) == 0.0
    assert effective_target({}, budgets) == 0.0


@pytest.mark.parametrize(
    ("vols", "budgets"),
    [
        ({"a": 0.05}, {}),
        ({"a": -0.05}, {"a": 0.06}),
        ({"a": float("nan")}, {"a": 0.06}),
        ({"a": 0.05}, {"a": float("nan")}),
        ({"a": 0.05}, {"a": -0.06}),
    ],
)
def test_bad_pod_vols_are_refused(vols: dict[str, Any], budgets: dict[str, Any]) -> None:
    with pytest.raises(ValueError, match="pod"):
        effective_target(vols, budgets)
