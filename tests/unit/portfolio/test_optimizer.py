"""Stage 42, the brief's Verify file. Task 6: `solve_mvo` against its closed forms, and the
solver chain under it (plan R2-R5). Every solved book is judged by the independent `Oracle`, and
its reported objective and vol are recomputed here on the dense annual covariance."""

import dataclasses
import inspect
import itertools
import math
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import date, timedelta
from typing import Any
from weakref import WeakKeyDictionary

import clarabel
import cvxpy as cp
import numpy as np
import osqp
import pandas as pd
import pytest
import scs
import structlog
from bl_world import AS_OF, MODEL_DAY
from hypothesis import HealthCheck, event, given, settings
from hypothesis import strategies as st
from opt_world import (
    AcceptanceWorld,
    Oracle,
    acceptance_world,
    config_with,
    diagonal_model,
    held_pod,
    loose_limits,
    market,
    pods500,
    regime,
    risk_model,
    sector_labels,
    standing_pod,
    view_pod,
    weight_pod,
    world500,
)
from scipy.optimize import linprog
from structlog.testing import capture_logs

from atlas.core.calendar import TradingCalendar
from atlas.core.config import AtlasConfig, OptimizerConfig, PodMandate
from atlas.core.errors import DataError, LookAheadError
from atlas.core.types.portfolio import OptimizerStatus, PodStatus
from atlas.portfolio import optimizer
from atlas.portfolio.constraints import (
    ConstraintSet,
    active_constraints,
    build_constraint_set,
    check_constraints,
    cvxpy_constraints,
    restrict,
)
from atlas.portfolio.optimizer import MVOSolution, OptimizerResult, optimize, solve_mvo
from atlas.quant.risk_model.factor_model import MARKET, RiskModel

M = 1e-6
"""The margin the solver's caps are moved in by (plan R4)."""
CAP = 0.05
ALL_SOLVERS = ("CLARABEL", "SCS", "OSQP")


_BUILT: "WeakKeyDictionary[ConstraintSet, tuple[Any, ...]]" = WeakKeyDictionary()
"""What each set of `build` was made from, so that the `Oracle` judges it from the inputs and
not from the set's own arrays."""


def build(
    model: RiskModel,
    *,
    cap: float | None = CAP,
    w0: Mapping[str, float] | None = None,
    max_gross: float = 4.0,
    mandate: PodMandate | None = None,
    symbols: Sequence[str] | None = None,
    mk: Any = None,
    **kw: Any,
) -> ConstraintSet:
    """A pod-level set over the model's names (`cap=None`: no vol cap)."""
    given_market = mk if mk is not None else market(model.symbols)
    given_mandate = mandate if mandate is not None else PodMandate(max_gross=max_gross)
    cs = build_constraint_set(
        model.symbols if symbols is None else symbols,
        model,
        given_market,
        w0=pd.Series(dict(w0 or {}), dtype="float64"),
        config=config_with(),
        vol_cap=cap,
        mandate=given_mandate,
        **kw,
    )
    _BUILT[cs] = (given_mandate, given_market, kw.get("shrink_only", frozenset()), kw.get("box"))
    return cs


def series(cs: ConstraintSet, values: Any) -> pd.Series:
    """`values` (a number for every name, or one per name in order) over the set's names."""
    return pd.Series(values, index=list(cs.symbols), dtype="float64")


def oracle_for(model: RiskModel, cs: ConstraintSet) -> Oracle:
    """The independent judge of `cs`. For a set of `build` it gets the pod's sides, `max_weight`,
    shrink-only names, box and market; otherwise (a set built by hand) the loose market."""
    mandate, mk, shrink_only, box = _BUILT.get(
        cs, (PodMandate(max_gross=cs.gross), market(model.symbols), frozenset(), None)
    )
    cap = 1.0 if mandate.max_weight is None else mandate.max_weight
    low = dict.fromkeys(model.symbols, -math.inf if mandate.short_allowed else 0.0)
    high = dict.fromkeys(model.symbols, math.inf if mandate.long_allowed else 0.0)
    if box is not None:
        low = {s: max(v, float(box[0].get(s, v))) for s, v in low.items()}
        high = {s: min(v, float(box[1].get(s, v))) for s, v in high.items()}
    return Oracle(
        model,
        mk.nav,
        mk.adv_usd.to_dict(),
        mk.shortable.to_dict(),
        loose_limits(max_gross=cs.gross, max_single_long=cap, max_single_short=cap),
        labels=sector_labels(sum(s.startswith("S0") for s in model.symbols)),
        w0=dict(zip(cs.symbols, cs.w0.tolist(), strict=True)),
        vol_cap=cs.vol_cap,
        turnover_offset=cs.turnover_offset,
        shrink_only=shrink_only,
        box=(low, high),
    )


def cov_of(model: RiskModel, cs: ConstraintSet) -> np.ndarray:
    """The dense annual covariance of the set's names, from the model alone."""
    rows = [model.symbols.index(s) for s in cs.symbols]
    x = model.x[rows]
    return 252 * (x @ model.f @ x.T + np.diag(model.d[rows]))


def solve(model: RiskModel, cs: ConstraintSet, mu: Any, **kw: Any) -> MVOSolution:
    """`solve_mvo`, with every solved book judged: no breach by the oracle, and the vol and
    objective equal to the ones computed here."""
    mu_s = series(cs, mu)
    sol = solve_mvo(mu_s, cs, **kw)
    if sol.outcome != "solved":
        assert sol.weights is None and sol.vol is None and sol.objective is None
        return sol
    assert sol.weights is not None and sol.vol is not None
    assert list(sol.weights.index) == list(cs.symbols)
    assert oracle_for(model, cs).breaches(sol.weights.to_dict()) == {}
    w, cov = sol.weights.to_numpy(), cov_of(model, cs)
    trade = w - cs.w0
    costs = kw.get("costs")
    value = float(mu_s.to_numpy() @ w)
    if costs is not None:
        value -= float(costs.reindex(list(cs.symbols)).to_numpy() @ np.abs(trade))
    value -= kw.get("borrow", 0.0) * float(np.maximum(-w, 0.0).sum())
    value -= kw.get("tie_break", 0.0) * float(trade @ trade)
    lam = kw.get("risk_aversion")
    if lam is not None:
        value -= lam * float(w @ cov @ w)
    assert sol.vol == pytest.approx(math.sqrt(float(w @ cov @ w)), abs=1e-12)
    assert sol.objective == pytest.approx(value, abs=1e-12)
    return sol


def weights_of(sol: MVOSolution) -> np.ndarray:
    assert sol.outcome == "solved", sol.attempts
    assert sol.weights is not None
    return sol.weights.to_numpy()


def no_solve(monkeypatch: pytest.MonkeyPatch) -> None:
    def fail(problem: cp.Problem, solver: str, **settings: Any) -> str:
        pytest.fail("no solve is expected")

    monkeypatch.setattr(optimizer, "_run_solver", fail)


def spy_solver(monkeypatch: pytest.MonkeyPatch) -> list[tuple[cp.Problem, str]]:
    """Record every `(problem, solver)` given to `_run_solver`."""
    seen: list[tuple[cp.Problem, str]] = []
    original = optimizer._run_solver

    def spy(problem: cp.Problem, solver: str, **settings: Any) -> str:
        seen.append((problem, solver))
        return original(problem, solver, **settings)

    monkeypatch.setattr(optimizer, "_run_solver", spy)
    return seen


# The closed forms


def closed_world() -> tuple[RiskModel, np.ndarray]:
    """8 stocks and SPY (correlated), with alphas whose optimum is interior to every limit."""
    model = risk_model(8, seed=3)
    mu = np.random.default_rng(31).normal(0.0, 0.04, size=len(model.symbols))
    return model, mu


def cap_closed_form(cov: np.ndarray, mu: np.ndarray, cap: float) -> tuple[np.ndarray, float]:
    """`w = s Sigma^-1 mu / sqrt(mu' Sigma^-1 mu)` and `lambda = sqrt(mu' Sigma^-1 mu) / (2 s)`,
    with `s` the cap the solver is given."""
    used = cap * (1.0 - M)
    direction = np.linalg.solve(cov, mu)
    norm = math.sqrt(float(mu @ direction))
    return used * direction / norm, norm / (2.0 * used)


def test_a_the_penalty_form_is_sigma_inverse_mu_over_two_lambda() -> None:
    model, mu = closed_world()
    cs = build(model, cap=None)
    expected = np.linalg.solve(cov_of(model, cs), mu) / (2 * 5.0)
    assert np.abs(expected).max() < 1.0 and np.abs(expected).sum() < 4.0  # interior
    sol = solve(model, cs, mu, risk_aversion=5.0)
    np.testing.assert_allclose(weights_of(sol), expected, rtol=1e-6, atol=0)
    assert sol.risk_aversion == 5.0
    assert sol.solver == "CLARABEL"
    assert sol.attempts == ("CLARABEL:optimal",)
    assert active_constraints(sol.weights, cs) == ()


def test_b_the_cap_form_and_its_effective_risk_aversion() -> None:
    model, mu = closed_world()
    cs = build(model)
    expected, lam = cap_closed_form(cov_of(model, cs), mu, CAP)
    assert np.abs(expected).max() < 1.0 and np.abs(expected).sum() < 4.0
    sol = solve(model, cs, mu)
    w, cov = weights_of(sol), cov_of(model, cs)
    np.testing.assert_allclose(w, expected, rtol=0, atol=1e-6)  # NAV fractions
    used = CAP * (1.0 - M)
    best = used * math.sqrt(float(mu @ np.linalg.solve(cov, mu)))
    assert float(mu @ w) == pytest.approx(best, abs=1e-9)
    assert math.sqrt(float(w @ cov @ w)) == pytest.approx(used, abs=1e-9)
    assert sol.risk_aversion == pytest.approx(lam, rel=1e-5)
    assert sol.solver == "CLARABEL"
    assert active_constraints(sol.weights, cs) == ("vol",)


def test_b_the_vol_cap_is_a_scalar_cone_and_lambda_is_its_dual_over_twice_the_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model, mu = closed_world()
    cs = build(model)
    seen = spy_solver(monkeypatch)
    sol = solve(model, cs, mu)
    (problem, _), *rest = seen
    assert rest == []
    cone = problem.constraints[-1]
    assert cone.shape == ()
    assert "norm" in type(cone.args[0]).__name__.lower()
    assert float(cone.args[1].value) == CAP * (1.0 - M)
    dual = float(np.squeeze(cone.dual_value))
    assert sol.risk_aversion == pytest.approx(dual / (2 * CAP * (1.0 - M)), rel=1e-12)


def both_bind() -> tuple[RiskModel, np.ndarray, float]:
    """A world whose gross cap (70% of what the vol cap alone would use) and vol cap bind."""
    model, mu = closed_world()
    expected, _ = cap_closed_form(cov_of(model, build(model)), mu, CAP)
    return model, mu, 0.7 * float(np.abs(expected).sum())


def test_c_the_penalty_form_at_the_effective_lambda_gives_the_same_book() -> None:
    model, mu, gross = both_bind()
    capped = build(model, max_gross=gross)
    free = build(model, cap=None, max_gross=gross)
    first = solve(model, capped, mu)
    assert active_constraints(first.weights, capped) == ("gross", "vol")
    lam = first.risk_aversion
    assert lam is not None and lam >= 1e-3
    second = solve(model, free, mu, risk_aversion=lam)
    assert active_constraints(second.weights, free) == ("gross",)
    np.testing.assert_allclose(weights_of(first), weights_of(second), rtol=0, atol=1e-5)
    cov = cov_of(model, capped)

    def penalised(sol: MVOSolution) -> float:
        w = weights_of(sol)
        return float(mu @ w - lam * (w @ cov @ w))

    assert penalised(first) == pytest.approx(penalised(second), abs=1e-9)
    assert second.objective == pytest.approx(penalised(first), abs=1e-9)


def test_d_no_alpha_and_no_book_stays_exactly_in_cash() -> None:
    model, _ = closed_world()
    cs = build(model)
    sol = solve(model, cs, 0.0, costs=series(cs, 0.002))
    assert (weights_of(sol) == 0.0).all()
    assert sol.risk_aversion == 0.0
    assert active_constraints(sol.weights, cs) == ()


def test_d_two_identical_names_split_a_binding_gross_cap_equally() -> None:
    model = diagonal_model([1e-4, 1e-4])
    cs = build(model, cap=0.9, max_gross=0.5)
    sol = solve(model, cs, [0.1, 0.1, 0.0], tie_break=1e-6)
    first, second, spy = weights_of(sol)
    assert first == pytest.approx(second, abs=1e-3)
    assert first + second == pytest.approx(0.5, abs=2e-6)
    assert spy == 0.0
    assert sol.risk_aversion == 0.0  # the vol cap is slack
    assert active_constraints(sol.weights, cs) == ("gross",)


@pytest.mark.parametrize("solver", ["CLARABEL", "OSQP"])
def test_d_the_tie_break_weighs_the_squared_trade_from_the_book(solver: str) -> None:
    """With slack limits `mu'w - t ||w - w0||^2` peaks at `w0 + mu / (2 t)`."""
    model = diagonal_model([1e-4, 1e-4])
    cs = build(model, cap=0.9, w0={"S000": 0.02})
    sol = solve(model, cs, [0.1, -0.06, 0.0], tie_break=0.5, solvers=(solver,))
    np.testing.assert_allclose(weights_of(sol), [0.12, -0.06, 0.0], rtol=0, atol=1e-6)


def test_e_an_alpha_below_its_cost_is_not_traded() -> None:
    model = diagonal_model([1e-4] * 5)
    cs = build(model)
    mu = [0.08, 0.005, -0.005, -0.05, 0.0061, 0.0]
    sol = solve(model, cs, mu, costs=series(cs, 0.006))
    w = weights_of(sol)
    assert w[1] == 0.0 and w[2] == 0.0 and w[5] == 0.0
    assert w[0] > 0.01 and w[3] < -0.01 and w[4] > 0.0
    assert active_constraints(sol.weights, cs) == ("vol",)


def pair_model(correlation: float = 0.9) -> RiskModel:
    """Two names of 20% annual vol with the given correlation, and SPY."""
    daily = 0.04 / 252
    return RiskModel(
        as_of=closed_world()[0].as_of,
        symbols=("S000", "S001", "SPY"),
        factors=(MARKET,),
        x=np.ones((3, 1)),
        f=np.array([[correlation * daily]]),
        d=np.full(3, (1 - correlation) * daily),
        etfs=("S000", "S001", "SPY"),  # no sector rows: none of them is a stock
    )


def test_e_a_name_without_alpha_is_traded_as_a_hedge() -> None:
    model = pair_model()
    cs = build(model, cap=0.04, symbols=("S000", "S001"))
    sol = solve(model, cs, [0.10, 0.0], costs=series(cs, 0.006))
    first, second = weights_of(sol)
    assert first > 0.3 and second < -0.1
    assert active_constraints(sol.weights, cs) == ("vol",)


def test_e_every_untraded_name_meets_the_dead_band_condition() -> None:
    model = risk_model(20, seed=11)
    rng = np.random.default_rng(12)
    held = {s: float(v) for s, v in zip(model.symbols, rng.normal(0, 0.01, 21), strict=True)}
    mu = rng.normal(0.0, 0.02, size=21)
    cs = build(model, w0=held)
    costs = series(cs, 0.012)
    sol = solve(model, cs, mu, costs=costs)
    w, lam = weights_of(sol), sol.risk_aversion
    assert lam is not None and lam > 0
    assert active_constraints(sol.weights, cs) == ("vol",)
    stayed = w == cs.w0
    assert 3 <= stayed.sum() < len(w)
    marginal = np.abs(mu - 2 * lam * (cov_of(model, cs) @ w))
    assert (marginal[stayed] <= costs.to_numpy()[stayed] + 1e-7).all()


def test_f_borrow_does_not_change_a_long_only_problem() -> None:
    model, mu = closed_world()
    cs = build(model, mandate=PodMandate(max_gross=4, short_allowed=False))
    without = solve(model, cs, mu)
    charged = solve(model, cs, mu, borrow=0.5)
    assert (weights_of(charged) >= 0).all()
    np.testing.assert_allclose(weights_of(charged), weights_of(without), rtol=0, atol=1e-6)


def test_f_borrow_charges_shorts_only() -> None:
    model = diagonal_model([1e-4] * 3)
    cs = build(model)
    mu = [0.05, -0.002, -0.01, 0.0]
    w = weights_of(solve(model, cs, mu, borrow=0.003))
    assert w[1] == 0.0  # -b < mu < 0: not worth borrowing
    assert w[0] > 0.01 and w[2] < -0.01
    assert weights_of(solve(model, cs, mu))[1] < -0.001  # without borrow it is shorted


def test_g_four_times_the_covariance_halves_the_book() -> None:
    model, mu = closed_world()
    scaled = dataclasses.replace(model, f=4 * model.f, d=4 * model.d)
    first = solve(model, build(model), mu)
    second = solve(scaled, build(scaled), mu)
    w, cov = weights_of(second), cov_of(scaled, build(scaled))
    np.testing.assert_allclose(w, 0.5 * weights_of(first), rtol=0, atol=1e-6)  # NAV fractions
    used = CAP * (1.0 - M)
    base = cov_of(model, build(model))
    best = used * math.sqrt(float(mu @ np.linalg.solve(base, mu)))
    assert float(mu @ w) == pytest.approx(0.5 * best, abs=1e-9)
    assert math.sqrt(float(w @ cov @ w)) == pytest.approx(used, abs=1e-9)
    assert first.risk_aversion is not None
    assert second.risk_aversion == pytest.approx(0.5 * first.risk_aversion, rel=1e-5)


# The solver chain


Fault = Callable[[cp.Problem, Callable[[cp.Problem, str], str], str], str]


def reports(status: str) -> Fault:
    return lambda problem, run, solver: status


def solves_then_reports(status: str) -> Fault:
    def fault(problem: cp.Problem, run: Callable[[cp.Problem, str], str], solver: str) -> str:
        run(problem, solver)
        return status

    return fault


def overwrites_with(value: float) -> Fault:
    """An `optimal` solve whose weights are all `value`."""

    def fault(problem: cp.Problem, run: Callable[[cp.Problem, str], str], solver: str) -> str:
        run(problem, solver)
        (w,) = problem.variables()
        w.save_value(np.full(w.shape, value))
        return "optimal"

    return fault


def break_solvers(monkeypatch: pytest.MonkeyPatch, faults: Mapping[str, Fault]) -> list[str]:
    """Replace the named solvers' solves by faults; returns the solvers called, in order."""
    called: list[str] = []
    original = optimizer._run_solver

    def fake(problem: cp.Problem, solver: str, **settings: Any) -> str:
        called.append(solver)
        if solver in faults:
            return faults[solver](problem, original, solver)
        return original(problem, solver, **settings)

    monkeypatch.setattr(optimizer, "_run_solver", fake)
    return called


@pytest.mark.parametrize(
    ("fault", "status"),
    [
        (reports("solver_error"), "solver_error"),
        (solves_then_reports("optimal_inaccurate"), "optimal_inaccurate"),
        (reports("user_limit"), "user_limit"),
        (reports("unbounded"), "unbounded"),
        (reports("infeasible_inaccurate"), "infeasible_inaccurate"),
        (overwrites_with(0.9), "post_check_failed"),
        (reports("infeasible"), "infeasible"),
    ],
)
def test_h_a_failed_solver_is_logged_and_the_next_one_is_tried(
    monkeypatch: pytest.MonkeyPatch, fault: Fault, status: str
) -> None:
    model, mu = closed_world()
    cs = build(model)
    break_solvers(monkeypatch, {"CLARABEL": fault})
    with capture_logs() as logs:
        sol = solve(model, cs, mu)
    assert sol.outcome == "solved"
    assert sol.solver == "SCS"
    assert sol.attempts == (f"CLARABEL:{status}", "SCS:optimal")
    (entry,) = [e for e in logs if e["event"] == "optimizer.solver_failed"]
    assert entry["log_level"] == "warning"
    assert (entry["solver"], entry["status"], entry["problem"]) == ("CLARABEL", status, "mvo")


def test_h_a_negative_dual_is_noise_and_gives_a_zero_lambda(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def negative(problem: cp.Problem, run: Callable[[cp.Problem, str], str], solver: str) -> str:
        status = run(problem, solver)
        problem.constraints[-1].dual_variables[0].save_value(np.array(-1e-3))
        return status

    model, mu = closed_world()
    break_solvers(monkeypatch, {"CLARABEL": negative})
    assert solve(model, build(model), mu).risk_aversion == 0.0


@pytest.mark.parametrize("dual", [None, math.nan, math.inf])
def test_h_a_vol_dual_that_is_missing_or_not_finite_is_a_failed_solver(
    monkeypatch: pytest.MonkeyPatch, dual: float | None
) -> None:
    def fault(problem: cp.Problem, run: Callable[[cp.Problem, str], str], solver: str) -> str:
        status = run(problem, solver)
        value = None if dual is None else np.array(dual)
        problem.constraints[-1].dual_variables[0].save_value(value)
        return status

    model, mu = closed_world()
    break_solvers(monkeypatch, {"CLARABEL": fault})
    sol = solve(model, build(model), mu)
    assert sol.solver == "SCS"
    assert sol.attempts == ("CLARABEL:no_dual", "SCS:optimal")


def test_h_a_missing_dual_is_of_no_account_without_a_vol_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def no_duals(problem: cp.Problem, run: Callable[[cp.Problem, str], str], solver: str) -> str:
        status = run(problem, solver)
        for constraint in problem.constraints:
            for variable in constraint.dual_variables:
                variable.save_value(None)
        return status

    model, mu = closed_world()
    break_solvers(monkeypatch, {"CLARABEL": no_duals})
    sol = solve(model, build(model, cap=None), mu, risk_aversion=5.0)
    assert sol.attempts == ("CLARABEL:optimal",)


@pytest.mark.parametrize("value", [math.nan, math.inf])
def test_h_a_solution_that_is_not_finite_is_a_failed_solver(
    monkeypatch: pytest.MonkeyPatch, value: float
) -> None:
    model, mu = closed_world()
    break_solvers(monkeypatch, {"CLARABEL": overwrites_with(value)})
    sol = solve(model, build(model), mu)
    assert sol.solver == "SCS"
    assert sol.attempts == ("CLARABEL:non_finite", "SCS:optimal")


def test_h_every_solver_failing_is_an_outcome_not_an_exception(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model, mu = closed_world()
    called = break_solvers(monkeypatch, {s: reports("solver_error") for s in ALL_SOLVERS})
    with capture_logs() as logs:
        sol = solve(model, build(model), mu)
    assert sol.outcome == "solver_failed"
    assert sol.solver is None and sol.risk_aversion is None
    assert called == list(ALL_SOLVERS)  # the default order
    assert sol.attempts == tuple(f"{s}:solver_error" for s in ALL_SOLVERS)
    assert [e["solver"] for e in logs] == list(ALL_SOLVERS)


def test_h_the_solvers_are_tried_in_the_order_given(monkeypatch: pytest.MonkeyPatch) -> None:
    model, mu = closed_world()
    called = break_solvers(monkeypatch, {"OSQP": reports("solver_error")})
    sol = solve(model, build(model), mu, solvers=("OSQP", "SCS"))
    assert called == ["OSQP", "SCS"]
    assert sol.solver == "SCS"


def test_h_a_solver_error_raised_by_cvxpy_is_the_solver_error_status(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def raises(*args: Any, **kwargs: Any) -> None:
        raise cp.error.SolverError("boom")

    monkeypatch.setattr(cp.Problem, "solve", raises)
    assert optimizer._run_solver(cp.Problem(cp.Minimize(0)), "SCS") == "solver_error"


@pytest.mark.parametrize(
    "error",
    [
        cp.error.SolverError("boom"),
        ValueError("boom"),
        ArithmeticError("boom"),
        ZeroDivisionError("boom"),
        osqp.OSQPException(1),
    ],
    ids=lambda e: type(e).__name__,
)
def test_h_a_library_error_is_the_solver_error_status(
    monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    def raises(*args: Any, **kwargs: Any) -> None:
        raise error

    monkeypatch.setattr(cp.Problem, "solve", raises)
    assert optimizer._run_solver(cp.Problem(cp.Minimize(0)), "SCS") == "solver_error"


@pytest.mark.parametrize(
    "error", [cp.error.DCPError("bug"), TypeError("bug")], ids=lambda e: type(e).__name__
)
def test_h_a_programming_error_is_not_a_solver_error(
    monkeypatch: pytest.MonkeyPatch, error: Exception
) -> None:
    def raises(*args: Any, **kwargs: Any) -> None:
        raise error

    monkeypatch.setattr(cp.Problem, "solve", raises)
    with pytest.raises(type(error)):
        optimizer._run_solver(cp.Problem(cp.Minimize(0)), "SCS")


@pytest.mark.parametrize("solver", ALL_SOLVERS)
def test_h_the_log_carries_the_text_of_the_solvers_exception(
    monkeypatch: pytest.MonkeyPatch, solver: str
) -> None:
    def raises(*args: Any, **kwargs: Any) -> None:
        raise cp.error.SolverError("ran out of luck")

    monkeypatch.setattr(cp.Problem, "solve", raises)
    model, mu = closed_world()
    with capture_logs() as logs:
        sol = solve(model, build(model), mu, solvers=(solver,))
    assert sol.attempts == (f"{solver}:solver_error",)
    (entry,) = [e for e in logs if e["event"] == "optimizer.solver_failed"]
    assert entry["error"] == "ran out of luck"
    assert entry["breaches"] == [] and entry["breach_detail"] == []


def test_h_the_log_has_no_error_text_when_nothing_was_raised_and_details_each_breach(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model, mu = closed_world()
    cs = build(model)
    break_solvers(monkeypatch, {"CLARABEL": overwrites_with(0.9)})
    with capture_logs() as logs:
        solve(model, cs, mu)
    (entry,) = [e for e in logs if e["event"] == "optimizer.solver_failed"]
    assert entry["error"] is None
    expected = check_constraints(series(cs, 0.9), cs)
    assert expected
    assert entry["breaches"] == [b.limit for b in expected]
    assert entry["breach_detail"] == [
        {"limit": b.limit, "value": b.value, "threshold": b.threshold} for b in expected
    ]


def test_h_a_chain_without_solvers_raises() -> None:
    def never(*args: Any) -> Any:
        pytest.fail("there is no solver to try")

    with pytest.raises(ValueError, match="solver"):
        optimizer._solve_chain((), never, never, (), labels={"problem": "mvo"})


def boxed(
    model: RiskModel,
    lows: Mapping[str, float],
    *,
    upper: Mapping[str, float] | None = None,
    **kw: Any,
) -> ConstraintSet:
    lows_all = pd.Series(-1.0, index=list(model.symbols))
    highs = pd.Series(1.0, index=list(model.symbols))
    for symbol, low in lows.items():
        lows_all[symbol] = low
    for symbol, high in (upper or {}).items():
        highs[symbol] = high
    return build(model, box=(lows_all, highs), **kw)


@pytest.mark.parametrize("solvers", [ALL_SOLVERS, ("SCS",), ("OSQP",)])
def test_h_a_true_infeasibility_is_returned_as_such(solvers: tuple[str, ...]) -> None:
    model, mu = closed_world()
    cs = boxed(model, {"S000": 0.5}, max_gross=0.4)  # no known point meets it
    sol = solve(model, cs, mu, solvers=solvers)
    assert sol.outcome == "infeasible"
    assert sol.attempts == (f"{solvers[0]}:infeasible",)


@pytest.mark.parametrize(
    ("held", "outcome"),
    [
        (0.49, "solved"),  # the book meets the problem, so `infeasible` was the solver's error
        (0.5, "infeasible"),  # on the true gross cap but outside the margin: not a known point
    ],
)
def test_h_a_known_point_must_meet_the_solved_problem_margins_included(
    monkeypatch: pytest.MonkeyPatch, held: float, outcome: str
) -> None:
    model, mu = closed_world()
    cs = boxed(model, {"S000": 0.01}, cap=0.9, max_gross=0.5, w0={"S000": held})
    break_solvers(monkeypatch, {"CLARABEL": reports("infeasible")})
    sol = solve(model, cs, mu)
    assert sol.outcome == outcome
    assert sol.attempts[0] == "CLARABEL:infeasible"
    assert len(sol.attempts) == (2 if outcome == "solved" else 1)


# The clean-up


def clean(
    candidate: Sequence[float],
    *,
    lower: Sequence[float] | None = None,
    upper: Sequence[float] | None = None,
    reference: Sequence[float] | None = None,
    check: Callable[[np.ndarray], tuple[Any, ...]] = lambda w: (),
) -> tuple[np.ndarray | None, tuple[Any, ...]]:
    n = len(candidate)
    return optimizer._clean(
        np.array(candidate),
        np.full(n, -1.0) if lower is None else np.array(lower),
        np.full(n, 1.0) if upper is None else np.array(upper),
        np.zeros(n) if reference is None else np.array(reference),
        check,
    )


def test_noise_is_snapped_to_zero_and_to_the_reference() -> None:
    book, breaches = clean(
        [5e-8, -5e-8, 2e-7, 0.03 + 5e-8, 0.03 + 2e-7], reference=[0, 0, 0, 0.03, 0.03]
    )
    assert breaches == ()
    assert book is not None
    assert book.tolist() == [0.0, 0.0, 2e-7, 0.03, 0.03 + 2e-7]


def test_the_box_is_clipped_to_and_a_snap_never_leaves_it() -> None:
    book, _ = clean(
        [1.5, -1e-9, 5e-8, 0.02 - 5e-8],
        lower=[-1.0, 0.0, 1e-8, -1.0],
        upper=[1.0, 1.0, 1.0, 0.02 - 2e-8],
        reference=[0.0, 0.0, 0.0, 0.02],
    )
    assert book is not None
    assert book.tolist() == [1.0, 0.0, 5e-8, 0.02 - 5e-8]


def test_the_clipped_book_is_used_when_only_the_snapped_one_fails() -> None:
    def needs_noise(w: np.ndarray) -> tuple[str, ...]:
        return () if w[0] != 0.0 else ("limit",)

    book, breaches = clean([5e-8], check=needs_noise)
    assert breaches == ()
    assert book is not None and book.tolist() == [5e-8]


def test_a_book_that_fails_both_ways_is_refused_with_its_breaches() -> None:
    book, breaches = clean([5e-8], check=lambda w: ("limit",))
    assert book is None
    assert breaches == ("limit",)


def test_no_weight_comes_out_as_minus_zero() -> None:
    def only_clipped(w: np.ndarray) -> tuple[str, ...]:
        return () if np.signbit(w[0]) else ("limit",)

    for book in (
        clean([0.0], reference=[-0.0])[0],
        clean([-0.0], check=only_clipped)[0],
    ):
        assert book is not None
        assert book.tolist() == [0.0]
        assert not np.signbit(book).any()


def test_a_solved_book_is_cleaned(monkeypatch: pytest.MonkeyPatch) -> None:
    model, mu = closed_world()
    cs = build(model, w0={"S001": 0.01})

    def noisy(problem: cp.Problem, run: Callable[[cp.Problem, str], str], solver: str) -> str:
        run(problem, solver)  # for the vol dual: without one the attempt fails
        (w,) = problem.variables()
        values = np.zeros(w.shape)
        values[0], values[1] = 5e-8, 0.01 - 5e-8
        w.save_value(values)
        return "optimal"

    break_solvers(monkeypatch, {"CLARABEL": noisy})
    w = weights_of(solve(model, cs, mu))
    assert w[0] == 0.0
    assert w[1] == 0.01


# SCS alone and OSQP alone


def reference_case(case: str) -> tuple[RiskModel, np.ndarray, float]:
    """The problems of (b) (vol binds) and (c) (gross and vol bind)."""
    if case == "vol":
        model, mu = closed_world()
        return model, mu, 4.0
    return both_bind()


@pytest.mark.parametrize("case", ["vol", "gross and vol"])
def test_i_scs_alone(case: str) -> None:
    model, mu, gross = reference_case(case)
    cs = build(model, max_gross=gross)
    best = solve(model, cs, mu)
    sol = solve(model, cs, mu, solvers=("SCS",))
    assert sol.solver == "SCS"
    assert sol.attempts == ("SCS:optimal",)
    assert sol.objective == pytest.approx(best.objective, abs=1e-6)
    assert sol.risk_aversion == pytest.approx(best.risk_aversion, rel=1e-3)


@pytest.mark.parametrize("case", ["vol", "gross and vol"])
def test_i_osqp_alone_bisects_to_within_the_vol_tolerance(case: str) -> None:
    model, mu, gross = reference_case(case)
    cs = build(model, max_gross=gross)
    best = solve(model, cs, mu)
    sol = solve(model, cs, mu, solvers=("OSQP",))
    assert sol.solver == "OSQP"
    assert sol.attempts == ("OSQP:optimal",)
    assert sol.vol is not None and 0.995 * CAP <= sol.vol <= CAP
    assert sol.risk_aversion == pytest.approx(best.risk_aversion, rel=0.05)


@pytest.mark.parametrize("scale", [0.002, 1.0, 200.0])
def test_i_osqp_brackets_lambda_from_either_side(scale: float) -> None:
    """The cap book does not depend on the size of mu, but lambda is proportional to it."""
    model, mu = closed_world()
    sol = solve(model, build(model), scale * mu, solvers=("OSQP",))
    assert sol.vol is not None and 0.995 * CAP <= sol.vol <= CAP


@pytest.mark.parametrize("scale", [0.5, 1.0, 2.0, 3.0, 5.0])
def test_i_osqp_stops_inside_the_cap_the_solver_is_given(scale: float) -> None:
    model, mu = closed_world()
    sol = solve(model, build(model), scale * mu, solvers=("OSQP",), vol_tolerance=2e-6)
    assert sol.vol is not None
    assert (1.0 - 2e-6) * CAP <= sol.vol <= CAP * (1.0 - M) + 1e-12


def test_i_osqp_keeps_the_lambda_zero_book_when_the_cap_is_slack(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model, mu = closed_world()
    cs = build(model, cap=0.9, max_gross=0.5)
    seen = spy_solver(monkeypatch)
    sol = solve(model, cs, mu, solvers=("OSQP",), tie_break=1e-6)
    assert len(seen) == 1
    assert sol.risk_aversion == 0.0


def test_i_osqp_solves_the_penalty_form_once(monkeypatch: pytest.MonkeyPatch) -> None:
    model, mu = closed_world()
    cs = build(model, cap=None)
    seen = spy_solver(monkeypatch)
    sol = solve(model, cs, mu, risk_aversion=5.0, solvers=("OSQP",))
    assert len(seen) == 1
    assert sol.risk_aversion == 5.0
    expected = np.linalg.solve(cov_of(model, cs), mu) / 10.0
    np.testing.assert_allclose(weights_of(sol), expected, rtol=0, atol=1e-5)


def test_i_osqp_reaching_its_solve_limit_is_a_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    model, mu = closed_world()
    monkeypatch.setattr(optimizer, "_OSQP_MAX_SOLVES", 3)
    seen = spy_solver(monkeypatch)
    sol = solve(model, build(model), mu, solvers=("OSQP",))
    assert sol.outcome == "solver_failed"
    assert sol.attempts == ("OSQP:bisection_limit",)
    assert len(seen) == 3


def test_i_osqp_failing_in_the_middle_of_the_bisection_is_a_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = optimizer._run_solver
    calls: list[str] = []

    def second_fails(problem: cp.Problem, solver: str, **settings: Any) -> str:
        calls.append(solver)
        return "user_limit" if len(calls) == 2 else original(problem, solver, **settings)

    monkeypatch.setattr(optimizer, "_run_solver", second_fails)
    model, mu = closed_world()
    sol = solve(model, build(model), mu, solvers=("OSQP",))
    assert sol.outcome == "solver_failed"
    assert sol.attempts == ("OSQP:user_limit",)
    assert len(calls) == 2


def large_pod(n: int, seed: int, mu_seed: int) -> tuple[RiskModel, np.ndarray]:
    """`n - 1` stocks and SPY with large alphas. At these sizes OSQP's solve at `lambda = 0`
    runs out of iterations (finding M1)."""
    model = risk_model(n - 1, seed=seed)
    mu = np.random.default_rng(mu_seed).normal(0.0, 0.1, size=len(model.symbols))
    return model, mu


def production_terms(cs: ConstraintSet) -> dict[str, Any]:
    """Costs, borrow and the production tie-break."""
    costs = np.linspace(0.001, 0.004, len(cs.symbols))
    return {"costs": series(cs, costs), "borrow": 0.003, "tie_break": optimizer._TIE_BREAK}


@pytest.mark.parametrize("n", [60, 120])
def test_i_osqp_solves_a_large_pod_with_the_vol_cap_binding(n: int) -> None:
    model, mu = large_pod(n, 5, 51)
    cs = build(model, mandate=PodMandate(max_gross=1.0, max_weight=0.05))
    kw = production_terms(cs)
    best = solve(model, cs, mu, **kw)
    assert "vol" in active_constraints(best.weights, cs)
    sol = solve(model, cs, mu, solvers=("OSQP",), **kw)
    assert sol.solver == "OSQP" and sol.attempts == ("OSQP:optimal",)
    used, floor = CAP * (1.0 - M), (1.0 - 0.005) * CAP
    assert sol.vol is not None and floor <= sol.vol <= used
    assert best.objective is not None and sol.objective is not None
    assert sol.risk_aversion is not None and sol.risk_aversion > 0
    # weak duality: no book under the cap beats this one by more than lambda (cap^2 - sigma^2)
    allowed = sol.risk_aversion * (used**2 - floor**2)
    assert best.objective - allowed - 1e-7 <= sol.objective <= best.objective + 1e-7


def small_slack_pod() -> tuple[RiskModel, np.ndarray, ConstraintSet]:
    """8 stocks and SPY whose gross cap of 0.3 binds and whose vol cap of 10% is slack. It is
    small enough that OSQP converges at every `lambda` of the bracket with a wide margin."""
    model, mu = large_pod(9, 3, 4)
    return model, mu, build(model, cap=0.1, mandate=PodMandate(max_gross=0.3, max_weight=0.1))


def forced_limit_at(
    monkeypatch: pytest.MonkeyPatch, forced: set[int], form: Any
) -> list[tuple[float, float | None, dict[str, Any]]]:
    """OSQP's real solves, with `user_limit` returned (unsolved) at the calls numbered in
    `forced` (the probe is 1). Returns `(lambda, vol, settings)` per call; vol None if forced."""
    calls: list[tuple[float, float | None, dict[str, Any]]] = []
    original = optimizer._run_solver

    def fake(problem: cp.Problem, solver: str, **settings: Any) -> str:
        lam = float(problem.parameters()[0].value)
        if len(calls) + 1 in forced:
            calls.append((lam, None, settings))
            return "user_limit"
        status = original(problem, solver, **settings)
        (w,) = problem.variables()
        calls.append((lam, form.vol(w.value), settings))
        return status

    monkeypatch.setattr(optimizer, "_run_solver", fake)
    return calls


def test_i_after_a_failed_probe_the_slack_stop_takes_the_first_certified_book(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model, mu, cs = small_slack_pod()
    kw = production_terms(cs)
    best = solve(model, cs, mu, **kw)
    active = active_constraints(best.weights, cs)
    assert "gross" in active and "vol" not in active
    iterations: list[int] = []
    original = osqp.OSQP.solve

    def spy(self: Any, *args: Any, **kwargs: Any) -> Any:
        result = original(self, *args, **kwargs)
        iterations.append(result.info.iter)
        return result

    monkeypatch.setattr(osqp.OSQP, "solve", spy)
    calls = forced_limit_at(monkeypatch, {1}, cs.form)
    sol = solve(model, cs, mu, solvers=("OSQP",), **kw)

    assert sol.solver == "OSQP" and sol.attempts == ("OSQP:optimal",)
    assert sol.risk_aversion == 0.0
    assert best.objective is not None and sol.objective is not None
    assert best.objective - 2e-5 - 1e-7 <= sol.objective <= best.objective + 1e-7
    assert calls[0][2]["max_iter"] == 20_000  # the probe's own bound
    # it stops at the first lambda whose book is certified: lambda (cap^2 - sigma^2) <= 2e-5
    used = 0.1 * (1.0 - M)
    gaps = [lam * (used**2 - vol**2) for lam, vol, _ in calls[1:] if vol is not None]
    assert len(gaps) == len(calls) - 1 > 1
    assert all(gap > 2e-5 for gap in gaps[:-1]) and gaps[-1] <= 2e-5
    assert max(iterations) < 20_000  # a tenth of the limit: the platform cannot flip it


def test_i_osqp_returns_no_book_when_it_stops_converging_before_the_certificate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model, mu, cs = small_slack_pod()
    calls = forced_limit_at(monkeypatch, {1, 3}, cs.form)
    with capture_logs() as logs:
        sol = solve(model, cs, mu, solvers=("OSQP",), **production_terms(cs))
    assert sol.outcome == "solver_failed" and sol.weights is None
    assert sol.attempts == ("OSQP:user_limit",)
    assert len(calls) == 3
    (entry,) = [e for e in logs if e["event"] == "optimizer.solver_failed"]
    assert (entry["solver"], entry["status"]) == ("OSQP", "user_limit")


def slack_pod(n: int, seed: int) -> tuple[RiskModel, np.ndarray, ConstraintSet]:
    """A large pod (model seed `seed`, mu seed `seed + 1`) whose gross cap binds and whose vol
    cap of 10% is slack."""
    model, mu = large_pod(n, seed, seed + 1)
    return model, mu, build(model, cap=0.1, mandate=PodMandate(max_gross=1.0, max_weight=0.05))


@pytest.mark.parametrize(("n", "seed"), [(60, 1), (60, 2), (120, 1)])
def test_i_osqp_on_a_large_slack_pod_gives_a_certified_book_or_fails_safe(
    n: int, seed: int
) -> None:
    """Whether OSQP converges on a hard slack pod depends on the platform, so either outcome
    is right; nothing else is."""
    model, mu, cs = slack_pod(n, seed)
    kw = production_terms(cs)
    best = solve(model, cs, mu, **kw)
    active = active_constraints(best.weights, cs)
    assert "gross" in active and "vol" not in active
    with capture_logs() as logs:
        sol = solve(model, cs, mu, solvers=("OSQP",), **kw)  # post-checks any book
    failures = [e for e in logs if e["event"] == "optimizer.solver_failed"]
    if sol.outcome == "solved":
        assert sol.attempts == ("OSQP:optimal",) and failures == []
        assert sol.risk_aversion == 0.0
        assert best.objective is not None and sol.objective is not None
        assert best.objective - 2e-5 - 1e-7 <= sol.objective <= best.objective + 1e-7
    else:
        assert sol.outcome == "solver_failed" and sol.weights is None
        assert sol.attempts == ("OSQP:user_limit",)
        assert [(e["solver"], e["status"]) for e in failures] == [("OSQP", "user_limit")]


def test_i_the_osqp_probe_has_its_own_iteration_bound(monkeypatch: pytest.MonkeyPatch) -> None:
    bounds: list[int] = []
    original = osqp.OSQP.solve

    def spy(self: Any, *args: Any, **kwargs: Any) -> Any:
        bounds.append(self.settings.max_iter)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(osqp.OSQP, "solve", spy)
    model, mu = closed_world()
    solve(model, build(model), mu, solvers=("OSQP",))
    assert len(bounds) > 1
    assert bounds[0] == 20_000 and set(bounds[1:]) == {200_000}


@pytest.mark.parametrize("status", ["user_limit", "optimal_inaccurate"])
def test_i_a_probe_that_does_not_solve_goes_on_to_the_bracket(
    monkeypatch: pytest.MonkeyPatch, status: str
) -> None:
    original = optimizer._run_solver
    calls: list[str] = []

    def first_fails(problem: cp.Problem, solver: str, **settings: Any) -> str:
        calls.append(solver)
        return status if len(calls) == 1 else original(problem, solver, **settings)

    monkeypatch.setattr(optimizer, "_run_solver", first_fails)
    model, mu = closed_world()
    sol = solve(model, build(model), mu, solvers=("OSQP",))
    assert sol.attempts == ("OSQP:optimal",)
    assert sol.vol is not None and 0.995 * CAP <= sol.vol <= CAP
    assert len(calls) > 2


@pytest.mark.parametrize("status", ["solver_error", "infeasible_inaccurate", "unbounded"])
def test_i_any_other_probe_status_ends_the_attempt(
    monkeypatch: pytest.MonkeyPatch, status: str
) -> None:
    calls: list[str] = []

    def fails(problem: cp.Problem, solver: str, **settings: Any) -> str:
        calls.append(solver)
        return status

    monkeypatch.setattr(optimizer, "_run_solver", fails)
    model, mu = closed_world()
    sol = solve(model, build(model), mu, solvers=("OSQP",))
    assert sol.attempts == (f"OSQP:{status}",) and len(calls) == 1


def test_i_the_slack_stop_is_only_for_a_failed_probe() -> None:
    """mu so small that lambda (cap^2 - sigma^2) is under the gap long before sigma reaches the
    floor: after a solved probe the bisection still goes on to the floor."""
    model, mu = closed_world()
    sol = solve(model, build(model), 2e-4 * mu, solvers=("OSQP",))
    assert sol.vol is not None and 0.995 * CAP <= sol.vol <= CAP
    assert sol.risk_aversion is not None and sol.risk_aversion > 0


# Settings: what each solver really receives


def test_clarabel_receives_its_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[Any] = []
    original = clarabel.DefaultSolver

    def spy(*args: Any) -> Any:
        seen.append(args[-1])
        return original(*args)

    monkeypatch.setattr(clarabel, "DefaultSolver", spy)
    model, mu = closed_world()
    solve(model, build(model), mu, solvers=("CLARABEL",))
    (settings,) = seen
    assert (settings.tol_gap_abs, settings.tol_gap_rel, settings.tol_feas) == (1e-10,) * 3
    assert settings.max_threads == 1
    assert settings.time_limit == math.inf


def test_scs_receives_its_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[dict[str, Any]] = []
    original = scs.solve

    def spy(*args: Any, **kwargs: Any) -> Any:
        seen.append(kwargs)
        return original(*args, **kwargs)

    monkeypatch.setattr(scs, "solve", spy)
    model, mu = closed_world()
    solve(model, build(model), mu, solvers=("SCS",))
    (kwargs,) = seen
    assert (kwargs["eps_abs"], kwargs["eps_rel"], kwargs["max_iters"]) == (1e-9, 1e-9, 100_000)
    assert "eps" not in kwargs and "time_limit_secs" not in kwargs


def test_osqp_receives_its_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    solvers: list[Any] = []
    original = osqp.OSQP.setup

    def spy(self: Any, *args: Any, **kwargs: Any) -> Any:
        solvers.append(self)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(osqp.OSQP, "setup", spy)
    model, mu = closed_world()
    solve(model, build(model), mu, solvers=("OSQP",))
    assert solvers
    for solver in solvers:
        settings = solver.settings
        assert (settings.eps_abs, settings.eps_rel, settings.max_iter) == (1e-8, 1e-8, 200_000)
        assert settings.polishing == 1
        assert (settings.adaptive_rho, settings.adaptive_rho_interval) == (1, 50)


# Pins, exact values and determinism


def test_j_pinned_names_are_exactly_zero_and_their_closing_trades_are_charged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model, mu = closed_world()
    cs = build(model, w0={"S000": 0.04, "S002": -0.03})
    seen = spy_solver(monkeypatch)
    costs = series(cs, 0.001)
    sol = solve(model, cs, mu, costs=costs, pinned=frozenset({"S000", "S002", "S005"}))
    w = weights_of(sol)
    assert w[0] == 0.0 and w[2] == 0.0 and w[5] == 0.0
    ((problem, _),) = seen
    assert problem.variables()[0].shape == (len(cs.symbols) - 3,)


def test_j_a_name_whose_box_is_zero_is_not_a_variable(monkeypatch: pytest.MonkeyPatch) -> None:
    model, mu = closed_world()
    adv = dict.fromkeys(model.symbols, 1e12)
    adv["S001"] = math.nan
    cs = build(model, mk=market(model.symbols, adv=adv))
    seen = spy_solver(monkeypatch)
    sol = solve_mvo(series(cs, mu), cs)
    assert weights_of(sol)[1] == 0.0
    ((problem, _),) = seen
    assert problem.variables()[0].shape == (len(cs.symbols) - 1,)


def test_j_the_book_and_the_exact_bounds_come_back_exactly() -> None:
    model = diagonal_model([1e-4] * 4)
    held = {"S000": 0.0123, "S001": 0.0217, "S002": 0.0131}
    cs = build(model, w0=held, shrink_only=frozenset({"S000", "S001"}))
    costs = series(cs, [0.0, 0.0, 0.5, 0.0, 0.0])
    w = weights_of(solve(model, cs, [0.08, -0.08, 0.01, 0.03, 0.0], costs=costs))
    assert w[0] == 0.0123  # shrink-only, wants more: stays on its bound
    assert w[1] == 0.0  # shrink-only, wants to flip: closed
    assert w[2] == 0.0131  # in the dead band: not traded


def test_j_every_name_pinned_needs_no_solve(monkeypatch: pytest.MonkeyPatch) -> None:
    model, mu = closed_world()
    cs = build(model, w0={"S000": 0.04})
    no_solve(monkeypatch)
    costs = series(cs, 0.001)
    sol = solve(model, cs, mu, costs=costs, pinned=frozenset(model.symbols))
    assert (weights_of(sol) == 0.0).all()
    assert sol.solver is None and sol.attempts == ()
    assert sol.objective == pytest.approx(-0.001 * 0.04, abs=1e-15)
    assert sol.risk_aversion == 0.0


def test_j_every_name_pinned_is_infeasible_when_the_empty_book_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model, _ = closed_world()
    fund = build_constraint_set(
        model.symbols,
        model,
        market(model.symbols),
        w0=pd.Series(dtype="float64"),
        config=config_with(loose_limits(net_min=0.1)),
        vol_cap=CAP,
    )
    no_solve(monkeypatch)
    sol = solve_mvo(series(fund, 0.0), fund, pinned=frozenset(model.symbols))
    assert sol.outcome == "infeasible"


@pytest.mark.parametrize("solver", ALL_SOLVERS)
def test_k_two_calls_are_bit_identical(solver: str) -> None:
    model, mu = closed_world()
    cs = build(model, w0={"S000": 0.02, "S003": -0.01})

    def run() -> MVOSolution:
        return solve(
            model, cs, mu, costs=series(cs, 0.002), borrow=0.003, tie_break=1e-6, solvers=(solver,)
        )

    first, second = run(), run()
    assert np.array_equal(weights_of(first), weights_of(second))
    assert (first.risk_aversion, first.objective, first.vol) == (
        second.risk_aversion,
        second.objective,
        second.vol,
    )


# Bad inputs


def bad_cases() -> dict[str, tuple[str, dict[str, Any]]]:
    """name -> (message, changes to the good call)."""
    n = 9
    names = [f"S{i:03d}" for i in range(8)] + ["SPY"]
    nan = [0.0] * (n - 1) + [math.nan]
    return {
        "no cap and no lambda": ("exactly one", {"cap": None}),
        "both": ("exactly one", {"risk_aversion": 1.0}),
        "cap of zero": ("cap must be positive", {"cap": 0.0}),
        "lambda of zero": ("risk_aversion", {"cap": None, "risk_aversion": 0.0}),
        "lambda nan": ("risk_aversion", {"cap": None, "risk_aversion": math.nan}),
        "lambda infinite": ("risk_aversion", {"cap": None, "risk_aversion": math.inf}),
        "mu nan": ("mu must be finite", {"mu": pd.Series(nan, index=names)}),
        "mu infinite": ("mu must be finite", {"mu": pd.Series(math.inf, index=names)}),
        "mu missing a name": ("no value", {"mu": pd.Series(0.0, index=names[1:])}),
        "mu repeated": ("duplicate", {"mu": pd.Series(0.0, index=[*names, "SPY"])}),
        "costs nan": ("costs must be finite", {"costs": pd.Series(nan, index=names)}),
        "costs negative": ("negative", {"costs": pd.Series(-0.001, index=names)}),
        "costs missing a name": ("no value", {"costs": pd.Series(0.0, index=names[1:])}),
        "borrow negative": ("borrow", {"borrow": -0.001}),
        "borrow nan": ("borrow", {"borrow": math.nan}),
        "tie break negative": ("tie_break", {"tie_break": -1e-6}),
        "no solver": ("solvers", {"solvers": ()}),
        "unknown solver": ("solvers", {"solvers": ("ECOS",)}),
        "vol tolerance of zero": ("vol_tolerance", {"vol_tolerance": 0.0}),
        "w0 nan": ("w0", {"w0_nan": True}),
    }


@pytest.mark.parametrize("name", list(bad_cases()))
def test_l_a_bad_input_raises_before_any_solve(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    message, changes = bad_cases()[name]
    model, mu = closed_world()
    cs = build(model, cap=changes.pop("cap", CAP))
    if changes.pop("w0_nan", False):
        cs = dataclasses.replace(cs, w0=np.full(len(cs.symbols), math.nan))
    given = changes.pop("mu", series(cs, mu))
    no_solve(monkeypatch)
    with pytest.raises(ValueError, match=message):
        solve_mvo(given, cs, **changes)


# The oracle itself sees each of the pod's own limits (T5)


@pytest.mark.parametrize(
    ("kwargs", "weights", "breach"),
    [
        ({"mandate": PodMandate(max_gross=4, short_allowed=False)}, {"S000": -0.01}, "box:S000"),
        ({"mandate": PodMandate(max_gross=4, long_allowed=False)}, {"S000": 0.01}, "box:S000"),
        ({"mandate": PodMandate(max_gross=4, max_weight=0.02)}, {"S000": 0.03}, "single_long:S000"),
        ({"shrink_only": frozenset({"S000"}), "w0": {"S000": 0.01}}, {"S000": 0.02}, "box:S000"),
        (
            {
                "box": (
                    pd.Series(-1.0, index=["S000", "S001", "SPY"]),
                    pd.Series({"S000": 0.01, "S001": 1.0, "SPY": 1.0}),
                )
            },
            {"S000": 0.02},
            "box:S000",
        ),
        ({"mk": "thin adv"}, {"S000": 0.3}, "adv:S000"),
        ({"mk": "not shortable"}, {"S000": -0.01}, "shortability"),
    ],
    ids=["no shorts", "no longs", "max weight", "shrink only", "box", "adv", "shortability"],
)
def test_j_the_oracle_judges_each_limit_of_the_pod(
    kwargs: dict[str, Any], weights: dict[str, float], breach: str
) -> None:
    model = diagonal_model([1e-4] * 2)
    markets = {
        "thin adv": market(model.symbols, adv={"S000": 1e6, "S001": 1e12, "SPY": 1e12}),
        "not shortable": market(model.symbols, shortable={"S000": False, "S001": True}),
    }
    if "mk" in kwargs:
        kwargs = {**kwargs, "mk": markets[kwargs["mk"]]}
    cs = build(model, cap=0.9, **kwargs)
    found = oracle_for(model, cs).breaches(weights)
    assert [name for name, _ in found] == [breach]


# Pins and names are read by symbol (T1)


def test_j_mu_and_costs_are_read_by_symbol() -> None:
    model, mu = closed_world()
    cs = build(model, w0={"S001": 0.01})
    means, costs = series(cs, mu), series(cs, np.linspace(0.001, 0.009, 9))
    want = solve_mvo(means, cs, costs=costs)
    got = solve_mvo(means.iloc[::-1], cs, costs=costs.sample(frac=1, random_state=3))
    assert np.array_equal(weights_of(want), weights_of(got))


def test_j_a_name_in_mu_that_is_not_in_the_set_is_ignored() -> None:
    model, mu = closed_world()
    cs = build(model)
    extra = pd.concat([pd.Series({"AAA": 9.0}), series(cs, mu)])
    want = solve_mvo(series(cs, mu), cs)
    assert np.array_equal(weights_of(want), weights_of(solve_mvo(extra, cs)))


@pytest.mark.parametrize("solver", ALL_SOLVERS)
def test_j_a_pinned_solve_is_the_solve_of_the_remaining_names(solver: str) -> None:
    """Distinct `mu` and costs, so that a shifted name would show."""
    model, mu = closed_world()
    cs = build(model, w0={"S000": 0.04, "S003": -0.02})
    costs = series(cs, np.linspace(0.001, 0.009, 9))
    pins = frozenset({"S000", "S004"})
    rest = [s for s in cs.symbols if s not in pins]
    alone = build(model, symbols=rest, w0={"S003": -0.02})
    got = solve(model, cs, mu, costs=costs, pinned=pins, solvers=(solver,))
    want = solve_mvo(series(cs, mu)[rest], alone, costs=costs[rest], solvers=(solver,))
    assert got.weights is not None and want.weights is not None
    np.testing.assert_allclose(
        got.weights[rest].to_numpy(), want.weights.to_numpy(), rtol=0, atol=1e-9
    )


# A closed form of costs and borrow for all three solvers (T2)


@pytest.mark.parametrize("solver", ALL_SOLVERS)
def test_a_costs_and_borrow_on_a_diagonal_model(solver: str) -> None:
    """`mu_i - 2 lambda v w_i - c_i sign(w_i - w0_i) + b [w_i < 0] = 0`, name by name: a buy, a
    short, short more, part of a short covered, part of a long sold, and buy more."""
    v, lam, b = 252e-4, 5.0, 0.004
    model = diagonal_model([1e-4] * 6)
    w0 = [0.0, 0.0, -0.05, -0.15, 0.20, 0.03]
    mu = [0.05, -0.03, -0.04, -0.02, 0.01, 0.06]
    c = [0.002, 0.003, 0.004, 0.005, 0.006, 0.001]
    gradient = [
        0.05 - 0.002,
        -0.03 + 0.003 + b,
        -0.04 + 0.004 + b,
        -0.02 - 0.005 + b,
        0.01 + 0.006,
        0.06 - 0.001,
    ]
    want = np.array(gradient) / (2 * lam * v)
    assert np.sign(want - np.array(w0)).tolist() == [1, -1, -1, 1, -1, 1], want
    cs = build(model, cap=None, w0=dict(zip(model.symbols, w0, strict=False)))
    sol = solve(
        model,
        cs,
        [*mu, 0.0],
        costs=series(cs, [*c, 0.0]),
        borrow=b,
        risk_aversion=lam,
        solvers=(solver,),
    )
    atol = 2e-5 if solver == "OSQP" else 1e-6
    np.testing.assert_allclose(weights_of(sol)[:6], want, rtol=0, atol=atol)


# The post-check refuses a book a hair over a limit (T3)


def scaled_to(factor: float) -> Fault:
    """An `optimal` solve whose weights are `factor` times the solver's."""

    def fault(problem: cp.Problem, run: Callable[[cp.Problem, str], str], solver: str) -> str:
        run(problem, solver)
        (w,) = problem.variables()
        w.save_value(np.array(w.value) * factor)
        return "optimal"

    return fault


def test_h_a_book_a_hair_over_the_vol_cap_is_refused_and_named(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model, mu = closed_world()
    break_solvers(monkeypatch, {"CLARABEL": scaled_to(1 + 2e-6)})
    with capture_logs() as logs:
        sol = solve(model, build(model), mu)
    assert sol.attempts == ("CLARABEL:post_check_failed", "SCS:optimal")
    assert logs[0]["breaches"] == ["vol"]


def test_h_a_single_name_breach_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    model, mu = closed_world()
    cs = build(model, cap=0.9, mandate=PodMandate(max_gross=4, max_weight=0.05))
    break_solvers(monkeypatch, {"CLARABEL": scaled_to(1 + 4e-5)})
    assert solve(model, cs, mu, tie_break=1e-6).attempts[0] == "CLARABEL:post_check_failed"


def test_h_a_solve_is_clipped_to_the_exact_box(monkeypatch: pytest.MonkeyPatch) -> None:
    model = diagonal_model([1e-4] * 3)
    cs = boxed(model, {}, upper={"S000": 0.01}, cap=0.9)

    def over(problem: cp.Problem, run: Callable[[cp.Problem, str], str], solver: str) -> str:
        run(problem, solver)
        (w,) = problem.variables()
        w.save_value(np.array([0.02, 0.0, 0.0, 0.0]))
        return "optimal"

    break_solvers(monkeypatch, {"CLARABEL": over})
    sol = solve(model, cs, [0.05, 0.0, 0.0, 0.0])
    assert sol.attempts == ("CLARABEL:optimal",)
    assert weights_of(sol)[0] == 0.01


# Infeasibility and the known points (T4)


def test_h_zero_is_a_known_point_when_the_book_breaches(monkeypatch: pytest.MonkeyPatch) -> None:
    model, mu = closed_world()
    cs = build(model, w0={"S000": 0.9})  # far over the vol cap
    break_solvers(monkeypatch, {"CLARABEL": reports("infeasible")})
    assert solve(model, cs, mu).attempts == ("CLARABEL:infeasible", "SCS:optimal")


def test_h_a_book_over_the_vol_cap_is_not_a_known_point(monkeypatch: pytest.MonkeyPatch) -> None:
    model, mu = closed_world()
    cs = boxed(model, {"S000": 0.01}, w0={"S000": 0.9})
    break_solvers(monkeypatch, {"CLARABEL": reports("infeasible")})
    assert solve(model, cs, mu).attempts == ("CLARABEL:infeasible",)


@pytest.mark.parametrize("status", ["infeasible_inaccurate", "unbounded"])
def test_h_only_infeasible_is_an_answer(monkeypatch: pytest.MonkeyPatch, status: str) -> None:
    model, mu = closed_world()
    cs = boxed(model, {"S000": 0.5}, max_gross=0.4)
    break_solvers(monkeypatch, {"CLARABEL": reports(status)})
    sol = solve(model, cs, mu)
    assert sol.attempts == (f"CLARABEL:{status}", "SCS:infeasible")
    assert sol.outcome == "infeasible"


def test_h_a_false_infeasible_then_failures_is_solver_failed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model, mu = closed_world()
    break_solvers(
        monkeypatch,
        {
            "CLARABEL": reports("infeasible"),
            "SCS": reports("solver_error"),
            "OSQP": reports("infeasible"),
        },
    )
    sol = solve(model, build(model), mu)
    assert sol.outcome == "solver_failed"
    assert sol.attempts == ("CLARABEL:infeasible", "SCS:solver_error", "OSQP:infeasible")


def test_h_a_known_point_may_miss_a_constraint_by_round_off_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model, mu = closed_world()
    held = {"S000": 0.5 - M + 5e-8}  # 5e-8 over the solver's gross cap
    cs = boxed(model, {"S000": 0.01}, cap=0.9, max_gross=0.5, w0=held)
    break_solvers(monkeypatch, {"CLARABEL": reports("infeasible")})
    assert solve(model, cs, mu).outcome == "infeasible"


# The active set of the solved books of (f) and (g) (T6)


def test_f_and_g_leave_only_the_vol_cap_active() -> None:
    model, mu = closed_world()
    cs = build(model, mandate=PodMandate(max_gross=4, short_allowed=False))
    assert active_constraints(solve(model, cs, mu).weights, cs) == ("vol",)
    diagonal = diagonal_model([1e-4] * 3)
    cs = build(diagonal)
    sol = solve(diagonal, cs, [0.05, -0.002, -0.01, 0.0], borrow=0.003)
    assert active_constraints(sol.weights, cs) == ("vol",)
    scaled = dataclasses.replace(model, f=4 * model.f, d=4 * model.d)
    cs = build(scaled)
    assert active_constraints(solve(scaled, cs, mu).weights, cs) == ("vol",)


# Exact values and the clean-up (T7)


def test_j_shrink_only_shorts_come_back_exactly() -> None:
    model = diagonal_model([1e-4] * 4)
    held = {"S000": -0.0123, "S001": -0.0217}
    cs = build(model, w0=held, shrink_only=frozenset(held))
    w = weights_of(solve_mvo(series(cs, [-0.08, 0.08, 0.01, 0.03, 0.0]), cs))
    assert w[0] == -0.0123 and w[1] == 0.0


def test_the_clean_up_of_shorts_and_of_a_reference_outside_the_box() -> None:
    book, _ = clean(
        [-5e-8, -0.02 + 5e-8, 4e-8, -5e-8],
        lower=[-1, -0.02, -1, -1],
        upper=[0, 1, 1, -1e-8],
        reference=[0, -0.02, 5e-8, 0],
    )
    assert book is not None
    assert book.tolist() == [0.0, -0.02, 5e-8, -5e-8]


# Restriction keeps the long and the short cap apart (T8)


def test_j_restrict_keeps_the_long_and_short_caps_apart() -> None:
    model, _ = closed_world()
    fund = build_constraint_set(
        model.symbols,
        model,
        market(model.symbols),
        w0=pd.Series(dtype="float64"),
        config=config_with(loose_limits(max_single_long=0.05, max_single_short=0.03)),
        vol_cap=CAP,
    )
    got = restrict(fund, frozenset({"S000"}))
    assert got.single_long is not None and got.single_short is not None
    assert set(got.single_long) == {0.05} and set(got.single_short) == {0.03}


# The solver seam and the defaults (T9)


def test_h_the_solvers_status_is_passed_on(monkeypatch: pytest.MonkeyPatch) -> None:
    model, mu = closed_world()
    monkeypatch.setitem(optimizer._SETTINGS, "SCS", {**optimizer._SCS_SETTINGS, "max_iters": 60})
    cs = build(model)
    sol = solve_mvo(series(cs, mu), cs, solvers=("SCS",))
    assert sol.outcome == "solver_failed"
    assert sol.attempts == ("SCS:optimal_inaccurate",)


def test_osqp_has_no_time_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[Any] = []
    original = osqp.OSQP.setup

    def spy(self: Any, *args: Any, **kwargs: Any) -> Any:
        seen.append(self)
        return original(self, *args, **kwargs)

    monkeypatch.setattr(osqp.OSQP, "setup", spy)
    model, mu = closed_world()
    solve(model, build(model), mu, solvers=("OSQP",))
    assert seen and all(s.settings.time_limit >= 1e9 for s in seen)


def test_the_defaults_of_solve_mvo_are_the_configs() -> None:
    parameters = inspect.signature(solve_mvo).parameters
    assert parameters["solvers"].default == OptimizerConfig().solvers
    assert parameters["vol_tolerance"].default == OptimizerConfig().vol_tolerance


# The solution object and lambda (T11)


def test_j_every_name_pinned_reports_its_lambda_in_the_penalty_form() -> None:
    model, mu = closed_world()
    cs = build(model, cap=None)
    sol = solve(model, cs, mu, risk_aversion=5.0, pinned=frozenset(model.symbols))
    assert sol.risk_aversion == 5.0


def test_j_a_solution_is_frozen() -> None:
    model, mu = closed_world()
    sol = solve(model, build(model), mu)
    with pytest.raises(dataclasses.FrozenInstanceError):
        sol.vol = 0.0  # type: ignore[misc]


@pytest.mark.parametrize(("gap", "zero"), [(5e-6, False), (2e-5, True)])
def test_h_lambda_is_zero_only_beyond_the_binding_tolerance(
    monkeypatch: pytest.MonkeyPatch, gap: float, zero: bool
) -> None:
    model, mu = closed_world()
    break_solvers(monkeypatch, {"CLARABEL": scaled_to(1 - gap)})
    assert (solve(model, build(model), mu).risk_aversion == 0.0) is zero


# More bad inputs (T12)


@pytest.mark.parametrize(
    "name",
    [
        "one nan",
        "infinite borrow",
        "infinite tie break",
        "vol tolerance of one",
        "a tiny cap",
        "one negative cost",
        "an unknown pinned name",
    ],
)
def test_l_more_bad_inputs(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    model, mu = closed_world()
    cs = build(model, cap=1e-10 if name == "a tiny cap" else CAP)
    kwargs: dict[str, Any] = {
        "infinite borrow": {"borrow": math.inf},
        "infinite tie break": {"tie_break": math.inf},
        "vol tolerance of one": {"vol_tolerance": 1.0},
        "one negative cost": {"costs": series(cs, [0.001] * 8 + [-0.001])},
        "an unknown pinned name": {"pinned": frozenset({"ZZZ"})},
    }.get(name, {})
    means = series(cs, mu)
    if name == "one nan":
        means.iloc[2] = math.nan
    no_solve(monkeypatch)
    with pytest.raises(ValueError):
        solve_mvo(means, cs, **kwargs)


def test_h_one_nan_in_the_solution_is_enough(monkeypatch: pytest.MonkeyPatch) -> None:
    def fault(problem: cp.Problem, run: Callable[[cp.Problem, str], str], solver: str) -> str:
        run(problem, solver)
        (w,) = problem.variables()
        x = np.array(w.value)
        x[2] = math.nan
        w.save_value(x)
        return "optimal"

    model, mu = closed_world()
    break_solvers(monkeypatch, {"CLARABEL": fault})
    assert solve(model, build(model), mu).attempts == ("CLARABEL:non_finite", "SCS:optimal")


# Gaps the fault proof found


def test_h_a_missing_dual_does_not_hide_the_status_of_a_solve_that_did_not_end(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fault(problem: cp.Problem, run: Callable[[cp.Problem, str], str], solver: str) -> str:
        run(problem, solver)
        problem.constraints[-1].dual_variables[0].save_value(None)
        return "optimal_inaccurate"

    model, mu = closed_world()
    break_solvers(monkeypatch, {"CLARABEL": fault})
    sol = solve(model, build(model), mu)
    assert sol.attempts == ("CLARABEL:optimal_inaccurate", "SCS:optimal")


def test_j_a_name_at_its_adv_cap_is_held_there_by_the_conic_solve() -> None:
    model, mu = closed_world()
    big = int(np.argmax(np.abs(mu)))
    adv = dict.fromkeys(model.symbols, 1e12)
    adv[model.symbols[big]] = 5e5
    cs = build(model, cap=0.9, max_gross=0.9, mk=market(model.symbols, adv=adv))
    assert cs.adv_cap is not None and cs.adv_cap[big] < 0.03
    sol = solve(model, cs, mu, tie_break=1e-6)
    assert sol.solver == "CLARABEL" and sol.attempts == ("CLARABEL:optimal",)
    assert abs(weights_of(sol)[big]) == pytest.approx(cs.adv_cap[big] - M, abs=1e-8)


def test_j_the_weights_are_indexed_by_symbol() -> None:
    model, mu = closed_world()
    sol = solve(model, build(model), mu)
    assert sol.weights is not None and sol.weights.index.name == "symbol"


# Task 7: every family binds (brief task 2; R10)

SLACK_VOL = 5.0
"""An annual vol cap no book here comes near: the set needs one, and it binds nothing."""


def fam_model() -> RiskModel:
    """6 stocks in Energy and Information Technology, momentum and value, SPY and XLK."""
    return risk_model(6, seed=7, sectors=("Energy", "Information Technology"), etfs=("SPY", "XLK"))


def fam_oracle(
    model: RiskModel,
    limits: Any,
    mk: Any,
    *,
    w0: Mapping[str, float] | None = None,
    vol_cap: float | None = None,
) -> Oracle:
    return Oracle(
        model,
        mk.nav,
        mk.adv_usd.to_dict(),
        mk.shortable.to_dict(),
        limits,
        labels=sector_labels(6, ("Energy", "Information Technology")),
        w0=dict(w0 or {}),
        vol_cap=vol_cap,
    )


def fund_set(
    model: RiskModel,
    limits: Any,
    mk: Any,
    *,
    w0: Mapping[str, float] | None = None,
    vol_cap: float = SLACK_VOL,
) -> ConstraintSet:
    return build_constraint_set(
        model.symbols,
        model,
        mk,
        w0=pd.Series(dict(w0 or {}), dtype="float64"),
        config=config_with(limits),
        vol_cap=vol_cap,
    )


def without(cs: ConstraintSet, mu: np.ndarray, drop: frozenset[str]) -> dict[str, float]:
    """The counterfactual: maximise `mu'w` under `cs` with only the `drop` families left out."""
    w = cp.Variable(len(cs.symbols))
    families = cvxpy_constraints(w, cs, drop=drop)
    problem = cp.Problem(cp.Maximize(mu @ w), [c for group in families.values() for c in group])
    problem.solve(solver=cp.CLARABEL)
    assert problem.status == cp.OPTIMAL
    return dict(zip(cs.symbols, w.value.tolist(), strict=True))


@dataclasses.dataclass(frozen=True)
class Case:
    """One family binding. `mu` is by name (0 elsewhere). The counterfactual drops `drop`, or,
    for an exact box, is built on `free_market`. `value` measures the family on a book, `limit`
    is its true limit, `breach` the oracle's key and `active` the report name (None for an
    exact box, which must hold exactly)."""

    mu: Mapping[str, float]
    value: Callable[[Oracle, Mapping[str, float]], float]
    limit: float
    breach: tuple[str, str]
    active: str | None
    limits: Mapping[str, Any] = dataclasses.field(default_factory=dict)
    drop: frozenset[str] = frozenset()
    market: Mapping[str, Any] = dataclasses.field(default_factory=dict)
    free_market: Mapping[str, Any] | None = None
    w0: Mapping[str, float] = dataclasses.field(default_factory=dict)
    vol_cap: float = SLACK_VOL
    both_sides: bool = False


def total(oracle: Oracle, book: Mapping[str, float]) -> float:
    return oracle.net(book)


def name_value(name: str, sign: float = 1.0) -> Callable[[Oracle, Mapping[str, float]], float]:
    return lambda oracle, book: sign * book[name]


def sector_value(oracle: Oracle, book: Mapping[str, float]) -> float:
    return oracle.sector_net(book)["Information Technology"]


def momentum(oracle: Oracle, book: Mapping[str, float]) -> float:
    return oracle.style(book)["momentum"]


ENERGY, TECH = ("S000", "S002", "S004"), ("S001", "S003", "S005", "XLK")
MIXED = {"S000": 0.05, "S001": -0.04, "S002": 0.03, "S003": -0.02, "S004": 0.01, "S005": -0.06}
"""A current book with longs and shorts."""
LS_MU = {"S000": -0.05, "S001": 0.06, "S002": -0.07, "S003": 0.04, "S004": 0.08, "S005": 0.03}
ALL_UP = {s: 0.02 + 0.005 * i for i, s in enumerate((*ENERGY, *TECH, "SPY"))}
ALL_DOWN = {s: -v for s, v in ALL_UP.items()}
ADV = 5e5  # 3 days x 10% x 5e5 / 1e7 = 1.5% of NAV
STYLE_MU = {
    s: float(v)
    for s, v in zip(
        fam_model().symbols, fam_model().x[:, fam_model().factors.index("momentum")], strict=True
    )
}

CASES: dict[str, Case] = {
    "gross": Case(
        LS_MU,
        lambda o, b: o.gross(b),
        0.3,
        ("gross", ""),
        "gross",
        limits={"max_gross": 0.3, "max_single_long": 0.1, "max_single_short": 0.1},
        drop=frozenset({"gross"}),
        both_sides=True,
    ),
    "net_min": Case(
        ALL_DOWN,
        total,
        0.2,
        ("net_min", ""),
        "net_min",
        limits={"net_min": 0.2, "max_gross": 0.6},
        drop=frozenset({"net_min"}),
    ),
    "net_max": Case(
        ALL_UP,
        total,
        0.1,
        ("net_max", ""),
        "net_max",
        limits={"net_max": 0.1, "max_gross": 0.6},
        drop=frozenset({"net_max"}),
    ),
    "beta_min": Case(
        ALL_DOWN,
        lambda o, b: o.beta(b),
        -0.1,
        ("beta_min", ""),
        "beta_min",
        limits={"beta_min": -0.1, "max_gross": 0.6},
        drop=frozenset({"beta_min"}),
    ),
    "beta_max": Case(
        ALL_UP,
        lambda o, b: o.beta(b),
        0.1,
        ("beta_max", ""),
        "beta_max",
        limits={"beta_max": 0.1, "max_gross": 0.6},
        drop=frozenset({"beta_max"}),
    ),
    "single_long": Case(
        {"S001": 0.05},
        name_value("S001"),
        0.1,
        ("single_long:S001", ""),
        "single_long:S001",
        limits={"max_single_long": 0.1},
        drop=frozenset({"single_long"}),
    ),
    "single_short": Case(
        {"S002": -0.05},
        name_value("S002", -1.0),
        0.08,
        ("single_short:S002", ""),
        "single_short:S002",
        limits={"max_single_short": 0.08},
        drop=frozenset({"single_short"}),
    ),
    "sector_long": Case(
        {s: 0.02 + 0.01 * i for i, s in enumerate(TECH)},
        sector_value,
        0.1,
        ("sector:Information Technology", ""),
        "sector:Information Technology",
        limits={"max_sector_net": 0.1, "max_gross": 0.6},
        drop=frozenset({"sector"}),
    ),
    "sector_short": Case(
        {s: -0.02 - 0.01 * i for i, s in enumerate(TECH)},
        lambda o, b: -sector_value(o, b),
        0.1,
        ("sector:Information Technology", ""),
        "sector:Information Technology",
        limits={"max_sector_net": 0.1, "max_gross": 0.6},
        drop=frozenset({"sector"}),
    ),
    "style_long": Case(
        STYLE_MU,
        momentum,
        0.1,
        ("style:momentum", ""),
        "style:momentum",
        limits={"max_style_exposure_sigma": 0.1, "max_gross": 0.6},
        drop=frozenset({"style"}),
    ),
    "style_short": Case(
        {s: -v for s, v in STYLE_MU.items()},
        lambda o, b: -momentum(o, b),
        0.1,
        ("style:momentum", ""),
        "style:momentum",
        limits={"max_style_exposure_sigma": 0.1, "max_gross": 0.6},
        drop=frozenset({"style"}),
    ),
    "adv_long": Case(
        {"S003": 0.05},
        name_value("S003"),
        0.015,
        ("adv:S003", ""),
        "adv:S003",
        market={"adv": ADV},
        drop=frozenset({"adv"}),
    ),
    "adv_short": Case(
        {"S004": -0.05},
        name_value("S004", -1.0),
        0.015,
        ("adv:S004", ""),
        "adv:S004",
        market={"adv": ADV},
        drop=frozenset({"adv"}),
    ),
    "adv_unusable": Case(
        {"S000": 0.05},
        name_value("S000"),
        0.05,
        ("adv:S000", ""),
        None,
        market={"adv": {**dict.fromkeys(fam_model().symbols, 1e12), "S000": math.nan}},
        free_market={},
        w0={"S000": 0.05},
    ),
    "not_shortable": Case(
        {"S000": -0.05},
        name_value("S000"),
        0.0,
        ("shortability", "S000"),
        None,
        market={"shortable": {**dict.fromkeys(fam_model().symbols, True), "S000": False}},
        free_market={},
    ),
    "unknown_shortable": Case(
        {"S000": -0.05},
        name_value("S000"),
        0.0,
        ("shortability", "S000"),
        None,
        market={"shortable": dict.fromkeys(fam_model().symbols[1:], True)},
        free_market={},
    ),
    "turnover": Case(
        LS_MU,
        lambda o, b: o.turnover(b),
        0.1,
        ("turnover", ""),
        "turnover",
        limits={"max_turnover": 0.1},
        drop=frozenset({"turnover"}),
        w0=MIXED,
        both_sides=True,
    ),
    "vol": Case(
        LS_MU,
        lambda o, b: o.vol(b),
        0.02,
        ("vol", ""),
        "vol",
        limits={"max_gross": 4.0},
        drop=frozenset({"vol"}),
        vol_cap=0.02,
        both_sides=True,
    ),
}


def best_value(truth: Oracle, limits: Any, mu: np.ndarray) -> float:
    """The largest `mu'w` under every linear limit of the oracle (the vol cap, slack, left out):
    a linear programme in the long part, the short part and the absolute trade of each name."""
    n = len(truth.symbols)
    eye, zero = np.eye(n), np.zeros((n, n))
    one, none = np.ones(n), np.zeros(n)

    def row(w: np.ndarray, gross: np.ndarray | None = None, trade: np.ndarray | None = None) -> Any:
        extra = none if gross is None else gross
        return np.concatenate([w + extra, -w + extra, none if trade is None else trade])

    rows: list[Any] = [row(none, gross=one), row(one), row(-one)]
    bounds_ = [limits.max_gross, limits.net_max, -limits.net_min]
    rows += [row(truth.betas), row(-truth.betas), row(none, trade=one)]
    bounds_ += [limits.beta_max, -limits.beta_min, limits.max_turnover - truth.offset]
    for sector in sorted({s for s in truth.sector if s is not None}):
        member = np.array([1.0 if s == sector else 0.0 for s in truth.sector])
        rows += [row(member), row(-member)]
        bounds_ += [limits.max_sector_net] * 2
    for k, factor in enumerate(truth.factors):
        if factor in ("momentum", "value"):
            rows += [row(truth.x[:, k]), row(-truth.x[:, k])]
            bounds_ += [limits.max_style_exposure_sigma] * 2
    for i in range(n):
        rows += [row(eye[i]), row(-eye[i])]
        cap, held = truth.adv_cap[i], truth.w0[i]
        high = limits.max_single_long if cap is None else min(limits.max_single_long, cap)
        low = limits.max_single_short if cap is None else min(limits.max_single_short, cap)
        if cap is None:
            high, low = min(high, max(held, 0.0)), min(low, -min(held, 0.0))
        if truth.short_ok[i] is None:
            low = min(low, -min(held, 0.0))
        elif not truth.short_ok[i]:
            low = 0.0
        bounds_ += [high, low]
        aux = np.concatenate([none, none, eye[i]])
        rows += [row(eye[i]) - aux, row(-eye[i]) - aux]
        bounds_ += [held, -held]
    del zero
    result = linprog(
        np.concatenate([-mu, mu, none]), A_ub=np.array(rows), b_ub=np.array(bounds_), method="highs"
    )
    assert result.success, result.message
    return float(-result.fun)


def run_case(name: str, solver: str) -> None:
    case, model = CASES[name], fam_model()
    limits = loose_limits(**case.limits)
    mk = market(model.symbols, **case.market)
    cs = fund_set(model, limits, mk, w0=case.w0, vol_cap=case.vol_cap)
    mu = np.array([case.mu.get(s, 0.0) for s in cs.symbols])
    truth = fam_oracle(model, limits, mk, w0=case.w0, vol_cap=case.vol_cap)

    free_cs = cs
    if case.free_market is not None:
        free_cs = fund_set(
            model,
            limits,
            market(model.symbols, **case.free_market),
            w0=case.w0,
            vol_cap=case.vol_cap,
        )
    counterfactual = without(free_cs, mu, case.drop)
    assert case.breach in truth.breaches(counterfactual), "the family must really bind"

    sol = solve_mvo(series(cs, mu), cs, solvers=(solver,))
    assert sol.outcome == "solved", sol.attempts
    assert sol.weights is not None
    book = sol.weights.to_dict()
    assert truth.breaches(book) == {}
    if case.vol_cap == SLACK_VOL:  # linear: a stricter, wrong family would fall short of this
        got = float(mu @ np.array([book[s] for s in cs.symbols]))
        assert got == pytest.approx(best_value(truth, limits, mu), abs=2e-6)
    active = active_constraints(sol.weights, cs)
    if case.active is None:
        assert case.value(truth, book) == case.limit  # an exact box holds exactly
        assert not any(a.startswith(("adv:", "shortability", "box:")) for a in active)
    else:
        assert case.value(truth, book) == pytest.approx(case.limit, abs=1e-5)
        assert case.active in active
    if case.both_sides:
        assert min(book.values()) < -1e-3 < 1e-3 < max(book.values())


@pytest.mark.parametrize("name", CASES)
def test_task7_every_family_binds(name: str) -> None:
    run_case(name, "CLARABEL")


@pytest.mark.parametrize("solver", ["SCS", "OSQP"])
@pytest.mark.parametrize(
    "name", ["single_long", "single_short", "adv_long", "adv_short", "adv_unusable"]
)
def test_task7_name_caps_bind_for_the_other_solvers_alone(
    name: str, solver: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """T10. OSQP converges on these far inside a tenth of its probe limit, so the platform
    cannot flip the result."""
    iterations: list[int] = []
    original = optimizer._run_solver

    def spy(problem: cp.Problem, used: str, **settings: Any) -> str:
        status = original(problem, used, **settings)
        iterations.append(int(problem.solver_stats.num_iters))
        return status

    monkeypatch.setattr(optimizer, "_run_solver", spy)
    run_case(name, solver)
    if solver == "OSQP":
        assert iterations and max(iterations) < optimizer._OSQP_PROBE_MAX_ITER // 10


def test_task7_a_pinned_held_name_uses_up_turnover_in_the_solve() -> None:
    model = fam_model()
    limits = loose_limits(max_turnover=0.25)
    mk = market(model.symbols)
    held = {"S000": 0.1}
    cs = fund_set(model, limits, mk, w0=held)
    mu = series(cs, [0.0 if s == "S000" else LS_MU.get(s, 0.0) for s in cs.symbols])
    sol = solve_mvo(mu, cs, pinned=frozenset({"S000"}))
    assert sol.outcome == "solved", sol.attempts
    assert sol.weights is not None
    book = sol.weights.to_dict()
    assert book["S000"] == 0.0
    truth = fam_oracle(model, limits, mk, w0=held, vol_cap=SLACK_VOL)
    assert truth.breaches(book) == {}
    assert truth.turnover(book) == pytest.approx(0.25, abs=1e-5)
    traded = sum(abs(v) for s, v in book.items() if s != "S000")
    assert traded == pytest.approx(0.25 - 0.1, abs=1e-5)
    assert "turnover" in active_constraints(sol.weights, cs)


def style_pair_model() -> RiskModel:
    """6 stocks whose momentum and value exposures are chosen by hand (SPY has none)."""
    drawn = fam_model()
    x = drawn.x.copy()
    m, v = drawn.factors.index("momentum"), drawn.factors.index("value")
    x[:, [m, v]] = 0.0
    x[:4, m] = [1.0, -1.0, 0.0, 0.0]
    x[:4, v] = [0.0, 0.0, 1.0, -1.0]
    return dataclasses.replace(drawn, x=x)


def test_task7_momentum_is_cut_while_value_stays_at_its_cap() -> None:
    model = style_pair_model()
    limits = loose_limits(max_style_exposure_sigma=0.1, max_gross=1.0)
    mk = market(model.symbols)
    held = {"S000": 0.3, "S002": 0.1}  # momentum 0.3 over its cap, value exactly at it
    cs = fund_set(model, limits, mk, w0=held)
    assert [b.limit for b in check_constraints(pd.Series(held), cs)] == ["style:momentum"]
    mu = series(cs, [{"S000": 0.05, "S002": 0.04}.get(s, 0.0) for s in cs.symbols])
    sol = solve_mvo(mu, cs)
    assert sol.outcome == "solved", sol.attempts
    assert sol.weights is not None
    book = sol.weights.to_dict()
    truth = fam_oracle(model, limits, mk, w0=held, vol_cap=SLACK_VOL)
    assert truth.breaches(book) == {}
    assert truth.style(book)["momentum"] == pytest.approx(0.1, abs=1e-5)
    assert truth.style(book)["value"] == pytest.approx(0.1, abs=1e-5)
    active = active_constraints(sol.weights, cs)
    assert "style:momentum" in active and "style:value" in active


def test_task7_a_sector_etf_and_its_stocks_share_one_cap_and_spy_has_no_sector() -> None:
    model = fam_model()
    limits = loose_limits(max_sector_net=0.1, max_gross=1.0, max_single_long=0.06)
    mk = market(model.symbols, shortable=False)  # no short IT stock can offset the sector
    cs = fund_set(model, limits, mk)
    both = pd.Series({"S001": 0.06, "XLK": 0.06, "SPY": 0.06})
    assert [b.limit for b in check_constraints(both, cs)] == ["sector:Information Technology"]
    mu = series(cs, [{"S001": 0.05, "XLK": 0.04, "SPY": 0.01}.get(s, 0.0) for s in cs.symbols])
    sol = solve_mvo(mu, cs)
    assert sol.outcome == "solved", sol.attempts
    assert sol.weights is not None
    w = sol.weights
    assert w["S001"] + w["XLK"] == pytest.approx(0.1, abs=1e-5)
    assert w["S001"] == pytest.approx(0.06, abs=1e-5)  # its own cap, then XLK takes the rest
    assert w["SPY"] == pytest.approx(0.06, abs=1e-5)


# Task 8: two levels and netting (brief task 3; R6, R7, R9, R11)


def two_stock_world() -> RiskModel:
    """12 stocks and SPY, correlated."""
    return risk_model(12, seed=11)


def cfg(**limits: Any) -> Any:
    return config_with(loose_limits(**limits))


def run(
    pods: Sequence[Any],
    model: RiskModel,
    *,
    config: Any = None,
    mk: Any = None,
    scalar: float = 1.0,
    **kw: Any,
) -> OptimizerResult:
    return optimize(
        pods,
        model,
        mk if mk is not None else market(model.symbols),
        as_of=AS_OF,
        regime=regime(scalar),
        config=config if config is not None else cfg(),
        **kw,
    )


def vol_of(model: RiskModel, weights: Mapping[str, float]) -> float:
    w = np.array([float(weights.get(s, 0.0)) for s in model.symbols])
    cov = 252 * (model.x @ model.f @ model.x.T + np.diag(model.d))
    return math.sqrt(float(w @ cov @ w))


def mu_of(seed: int, names: Sequence[str], scale: float = 0.05) -> dict[str, float]:
    draws = np.random.default_rng(seed).normal(0.0, scale, len(names))
    return dict(zip(names, draws.tolist(), strict=True))


STOCKS12 = tuple(f"S{i:03d}" for i in range(12))


def spy_all_calls(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    seen: list[str] = []
    original = optimizer._run_solver

    def spy(problem: cp.Problem, solver: str, **settings: Any) -> str:
        seen.append(solver)
        return original(problem, solver, **settings)

    monkeypatch.setattr(optimizer, "_run_solver", spy)
    return seen


# Level 1


def test_l1_a_view_pod_sits_at_its_vol_budget() -> None:
    model = two_stock_world()
    out = run(
        [view_pod("a", mu_of(1, STOCKS12), budget=0.5)], model, config=cfg(target_vol_annual=0.1)
    )
    sigma_p = math.sqrt(0.5) * 0.1
    assert vol_of(model, out.report.pod_books["a"]) == pytest.approx(sigma_p, rel=1e-5)
    assert out.report.pod_vol_budgets["a"] == pytest.approx(sigma_p, abs=1e-15)
    assert out.report.pod_vols["a"] == pytest.approx(sigma_p, rel=1e-5)
    assert out.report.pod_status["a"] == PodStatus.OPTIMIZED
    assert out.report.pod_risk_aversion["a"] > 0
    assert out.report.status == OptimizerStatus.OPTIMAL
    assert "pod_vol:a" in out.report.binding_constraints
    assert out.pod_mu["a"] == mu_of(1, STOCKS12)
    assert out.pod_horizons["a"] == dict.fromkeys(STOCKS12, 63.0)


@pytest.mark.parametrize(
    ("mandate", "check"),
    [
        (
            PodMandate(max_gross=0.2),
            lambda b: sum(map(abs, b.values())) == pytest.approx(0.2, abs=1e-5),
        ),
        (
            PodMandate(max_gross=4, max_weight=0.03),
            lambda b: max(map(abs, b.values())) == pytest.approx(0.03, abs=1e-5),
        ),
        (PodMandate(max_gross=4, short_allowed=False), lambda b: min(b.values()) >= 0),
        (PodMandate(max_gross=4, long_allowed=False), lambda b: max(b.values()) <= 0),
    ],
    ids=["max_gross", "max_weight", "long_only", "short_only"],
)
def test_l1_the_mandate_binds_a_view_pod(
    mandate: PodMandate, check: Callable[[Mapping[str, float]], bool]
) -> None:
    model = two_stock_world()
    out = run([view_pod("a", mu_of(1, STOCKS12), mandate=mandate)], model)
    book = out.report.pod_books["a"]
    assert book and check(book)
    if mandate.max_gross < 1:
        assert "pod_gross:a" in out.report.binding_constraints


@pytest.mark.parametrize(
    ("limits", "mandate", "scale"),
    [
        ({"target_vol_annual": 0.02}, PodMandate(max_gross=4), "vol"),
        ({}, PodMandate(max_gross=0.3), "gross"),
    ],
    ids=["vol", "gross"],
)
def test_l1_a_weight_pod_is_scaled_down(
    limits: Mapping[str, float], mandate: PodMandate, scale: str
) -> None:
    model = two_stock_world()
    weights = {"S000": 0.3, "S001": -0.2, "S002": 0.1}
    out = run([weight_pod("w", weights, mandate=mandate, budget=1.0)], model, config=cfg(**limits))
    book = out.report.pod_books["w"]
    factor = 0.02 / vol_of(model, weights) if scale == "vol" else 0.3 / 0.6
    assert factor < 1
    assert book == pytest.approx({s: factor * v for s, v in weights.items()}, rel=1e-12)
    assert out.report.pod_status["w"] == PodStatus.WEIGHTS_SCALED


def test_l1_a_weight_pod_is_never_scaled_up_and_needs_no_solve(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model = two_stock_world()
    weights = {"S000": 0.03, "S001": -0.02}
    no_solve(monkeypatch)
    out = run([weight_pod("w", weights)], model)
    assert out.report.pod_books["w"] == weights
    assert out.report.pod_status["w"] == PodStatus.WEIGHTS
    assert out.report.pod_risk_aversion["w"] == 0.0
    assert out.target.weights == weights
    assert out.report.solver is None


def test_l1_a_held_pod_with_slack_caps_comes_back_unchanged_exactly() -> None:
    model = two_stock_world()
    book = {"S000": 0.05, "S001": -0.031, "S005": 0.0123}
    out = run([held_pod("h", book)], model)
    assert out.report.pod_books["h"] == book
    assert out.target.weights == book
    assert out.report.pod_status["h"] == PodStatus.HELD_NO_PROPOSAL


def test_l1_a_held_pod_above_its_budget_only_shrinks() -> None:
    model = two_stock_world()
    book = {"S000": 0.5, "S001": -0.4, "S005": 0.3}
    out = run([held_pod("h", book, budget=1.0)], model, config=cfg(target_vol_annual=0.05))
    new = out.report.pod_books["h"]
    assert vol_of(model, new) == pytest.approx(0.05, rel=1e-5)
    for name, value in new.items():
        assert value * book[name] > 0 and abs(value) <= abs(book[name])


def test_l1_a_held_name_with_no_view_only_shrinks_in_a_view_pod() -> None:
    model = two_stock_world()
    pod = view_pod("a", {"S000": 0.1}, book={"S003": 0.02}, shrink_only=frozenset({"S003"}))
    out = run([pod], model, config=cfg(target_vol_annual=0.05))
    assert 0 <= out.report.pod_books["a"].get("S003", 0.0) <= 0.02
    assert out.report.pod_books["a"]["S000"] > 0


def test_l1_an_unlisted_held_name_is_shrink_only_too() -> None:
    """Fail safe: a held name in neither `mu` nor `shrink_only` can never grow."""
    model = two_stock_world()
    pod = view_pod("a", {"S000": 0.1}, book={"S003": 0.02})
    out = run([pod], model)
    assert 0 <= out.report.pod_books["a"].get("S003", 0.0) <= 0.02


def test_l1_a_zero_budget_closes_without_a_solve(monkeypatch: pytest.MonkeyPatch) -> None:
    model = two_stock_world()
    no_solve(monkeypatch)
    out = run([view_pod("a", {"S000": 0.1}, budget=0.0, book={"S001": 0.02})], model)
    assert out.report.pod_status["a"] == PodStatus.ZERO_BUDGET
    assert out.report.pod_books["a"] == {}
    assert out.report.closed["zero_budget"] == ("S001",)
    assert out.target.weights == {}
    assert out.report.status == OptimizerStatus.OPTIMAL


def test_l1_a_flat_pod_closes_what_it_holds() -> None:
    model = two_stock_world()
    pod = dataclasses.replace(
        held_pod("f", {"S000": 0.03, "S001": 0.02}, status="FLAT"), closed={"S001": "exit"}
    )
    out = run([pod], model)
    assert out.report.pod_books["f"] == {}
    assert out.report.closed == {"exit": ("S001",), "not_proposed": ("S000",)}


def test_l1_exits_and_unmodelled_names_are_closed() -> None:
    model = two_stock_world()
    pod = held_pod("h", {"S000": 0.03, "S001": 0.02, "ZZZ": 0.01}, closed={"S001": "exit"})
    out = run([pod], model)
    assert out.report.pod_books["h"] == {"S000": 0.03}
    assert out.report.closed == {"exit": ("S001",), "unmodelled": ("ZZZ",)}
    assert out.report.turnover == pytest.approx(0.03, abs=1e-12)


def test_l1_a_weight_pod_drops_unmodelled_targets() -> None:
    model = two_stock_world()
    out = run([weight_pod("w", {"S000": 0.03, "ZZZ": 0.01})], model)
    assert out.target.weights == {"S000": 0.03}
    assert out.report.closed == {}
    assert out.report.alerts == ("pod w: no risk estimate for ZZZ (wanted 0.01)",)


def test_l1_input_alerts_are_reported_with_their_pod() -> None:
    model = two_stock_world()
    pod = held_pod("h", {"S000": 0.03}, status="HELD_MIXED_PROPOSAL", alerts=("mixed proposal",))
    out = run([pod], model)
    assert out.report.alerts == ("pod h: mixed proposal",)


def test_l1_a_pod_whose_solvers_all_fail_keeps_its_book_and_the_others_go_on(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model = two_stock_world()
    big = view_pod(
        "big",
        mu_of(1, STOCKS12),
        book={"S000": 0.04, "ZZZ": 0.01, "S002": 0.02},
        closed={"S002": "exit"},
    )
    small = view_pod("small", {"S005": 0.1, "S006": -0.1})
    original = optimizer._run_solver

    def fake(problem: cp.Problem, solver: str, **settings: Any) -> str:
        if problem.variables()[0].size == len(STOCKS12) - 1:  # "big" without S002
            return "solver_error"
        return original(problem, solver, **settings)

    monkeypatch.setattr(optimizer, "_run_solver", fake)
    out = run([big, small], model)
    assert out.report.pod_status["big"] == PodStatus.KEPT_SOLVER_FAILED
    assert out.report.pod_books["big"] == {"S000": 0.04}  # its exit is applied (part 10, S8)
    assert out.report.closed == {"exit": ("S002",), "unmodelled": ("ZZZ",)}
    assert out.report.pod_status["small"] == PodStatus.OPTIMIZED
    assert out.report.pod_books["small"]["S005"] > 0
    assert any("big" in a for a in out.report.alerts)
    assert not any("small" in a for a in out.report.alerts)


def test_l1_two_pods_share_no_variable() -> None:
    model = two_stock_world()
    b = view_pod("b", mu_of(2, STOCKS12))
    first = run([view_pod("a", mu_of(1, STOCKS12)), b], model)
    second = run([view_pod("a", mu_of(3, STOCKS12)), b], model)
    assert first.report.pod_books["a"] != second.report.pod_books["a"]
    assert first.report.pod_books["b"] == second.report.pod_books["b"]


def test_l1_a_zero_alpha_hedge_gets_no_weight_when_gross_binds_first() -> None:
    """R2: no base risk aversion, so under a slack vol cap the hedge is not bought."""
    model = pair_model()
    pod = view_pod("a", {"S000": 0.10, "S001": 0.0}, mandate=PodMandate(max_gross=0.1))
    out = run([pod], model, config=cfg(target_vol_annual=0.5))
    assert out.report.pod_books["a"] == pytest.approx({"S000": 0.1}, abs=1e-5)
    assert "pod_gross:a" in out.report.binding_constraints
    assert "pod_vol:a" not in out.report.binding_constraints


def test_l1_costs_use_the_config_and_the_horizon(monkeypatch: pytest.MonkeyPatch) -> None:
    model = two_stock_world()
    seen: list[dict[str, Any]] = []
    original = optimizer.solve_mvo

    def spy(mu: pd.Series, cs: ConstraintSet, **kw: Any) -> MVOSolution:
        seen.append({"mu": mu, **kw})
        return original(mu, cs, **kw)

    monkeypatch.setattr(optimizer, "solve_mvo", spy)
    config = cfg()
    pod = view_pod(
        "a",
        {"S000": 0.1},
        horizon_days={"S000": 42.0},
        book={"S001": 0.01},
        shrink_only=frozenset({"S001"}),
    )
    run([pod], model, config=config)
    (call,) = seen
    c = config.backtest.costs.half_spread_bps / 1e4
    opt = config.portfolio.optimizer
    assert call["costs"]["S000"] == pytest.approx(opt.cost_aversion * 252 / 42 * c)
    assert call["costs"]["S001"] == pytest.approx(
        opt.cost_aversion * 252 / opt.held_horizon_sessions * c
    )
    assert call["borrow"] == opt.borrow_aversion * config.backtest.costs.borrow_gc_annual
    assert call["tie_break"] == optimizer._TIE_BREAK
    assert call["solvers"] == opt.solvers
    assert call["vol_tolerance"] == opt.vol_tolerance
    assert call["mu"]["S001"] == 0.0


def test_l1_the_tie_break_is_1e_6() -> None:
    assert optimizer._TIE_BREAK == 1e-6


# Level 2


def only_vol_binds() -> tuple[RiskModel, dict[str, float]]:
    model = two_stock_world()
    return model, {"S000": 0.1, "S001": -0.06, "S002": 0.08}


def with_solvers(config: Any, *solvers: str) -> Any:
    optimizer_config = config.portfolio.optimizer.model_copy(update={"solvers": solvers})
    portfolio = config.portfolio.model_copy(update={"optimizer": optimizer_config})
    return config.model_copy(update={"portfolio": portfolio})


@pytest.mark.parametrize("solver", ["CLARABEL", "SCS", "OSQP"])
def test_l2_when_only_vol_binds_the_book_is_the_sum_scaled(solver: str) -> None:
    """Two pods with the same book at `sqrt(.5) t`: each keeps `(1 - M) / sqrt(2)` of it."""
    model, half = only_vol_binds()
    t = math.sqrt(2) * vol_of(model, half)
    config = with_solvers(cfg(target_vol_annual=t), solver)
    out = run([weight_pod("a", half), weight_pod("b", half)], model, config=config)
    share = (1 - M) / math.sqrt(2)
    assert out.target.weights == pytest.approx(
        {k: 2 * v * share for k, v in half.items()}, abs=1e-6
    )
    for pod in ("a", "b"):
        expected = {k: v * share for k, v in half.items()}
        assert out.report.pod_targets[pod] == pytest.approx(expected, abs=1e-6)
    assert out.report.solver == solver
    assert set(out.report.binding_constraints) == {"vol", "pod_vol:a", "pod_vol:b"}
    assert out.target.expected_vol == pytest.approx(t * (1 - M), rel=1e-5)


def test_l2_osqp_scales_the_sum_without_a_solve_when_only_vol_breaks(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """C6."""
    model, half = only_vol_binds()
    config = with_solvers(cfg(target_vol_annual=math.sqrt(2) * vol_of(model, half)), "OSQP")
    seen = spy_all_calls(monkeypatch)
    out = run([weight_pod("a", half), weight_pod("b", half)], model, config=config)
    assert seen == []
    assert out.report.solver == "OSQP"


def test_l2_when_only_the_beta_cap_binds_the_book_is_the_projection() -> None:
    model = two_stock_world()
    h = 0.02
    s = {"S000": 0.10, "S001": 0.09, "S002": 0.08}
    a = {**s, "S005": h}
    b = {"S005": -h}
    cov = 252 * (model.x @ model.f @ model.x.T + np.diag(model.d))
    spy = model.symbols.index("SPY")
    beta = cov[:, spy] / cov[spy, spy]
    idx = [model.symbols.index(n) for n in s]
    s_vec = np.array(list(s.values()))
    limit = 0.9 * float(beta[idx] @ s_vec)
    out = run([weight_pod("a", a), weight_pod("b", b)], model, config=cfg(beta_max=limit))
    sub = cov[np.ix_(idx, idx)]
    direction = np.linalg.solve(sub, beta[idx])
    expected = s_vec - direction * (float(beta[idx] @ s_vec) - (limit - M)) / float(
        beta[idx] @ direction
    )
    assert (expected > 0).all() and (expected < s_vec).all()  # the box is slack
    assert vol_of(model, dict(zip(s, expected, strict=True))) < out.report.fund_target_vol - 1e-4
    assert out.target.weights == pytest.approx(
        dict(zip(s, expected.tolist(), strict=True)), abs=1e-5
    )
    assert out.report.binding_constraints == ("beta_max",)


def active_set_oracle(
    metric: np.ndarray, target: np.ndarray, rows: list[tuple[np.ndarray, float]]
) -> np.ndarray:
    """Minimise `(w-s)' metric (w-s)` with `a'w <= b` for every row, by trying every active set
    of at most 3 rows."""
    best: tuple[float, np.ndarray] | None = None
    n = len(target)
    for k in range(4):
        for chosen in itertools.combinations(rows, k):
            a = np.array([r[0] for r in chosen]).reshape(k, n)
            b = np.array([r[1] for r in chosen])
            kkt = np.block([[2 * metric, a.T], [a, np.zeros((k, k))]])
            if np.linalg.matrix_rank(kkt) < n + k:
                continue
            w = np.linalg.solve(kkt, np.concatenate([2 * metric @ target, b]))[:n]
            if all(float(r @ w) <= limit + 1e-12 for r, limit in rows):
                value = float((w - target) @ metric @ (w - target))
                if best is None or value < best[0]:
                    best = (value, w)
    assert best is not None
    return best[1]


def test_l2_against_an_active_set_oracle() -> None:
    model = risk_model(3, seed=5)
    names = ("S000", "S001", "S002")
    s = np.array([0.20, -0.15, 0.10])
    cov = 252 * (model.x @ model.f @ model.x.T + np.diag(model.d))
    spy = model.symbols.index("SPY")
    idx = [model.symbols.index(n) for n in names]
    beta = (cov[:, spy] / cov[spy, spy])[idx]
    net_max, sector_cap, gross = 0.05, 0.5, 1.0
    beta_max = 0.6 * float(beta @ s)
    out = run(
        [weight_pod("a", dict(zip(names, s.tolist(), strict=True)), budget=1.0)],
        model,
        config=cfg(
            net_max=net_max,
            net_min=-net_max,
            beta_max=beta_max,
            max_sector_net=sector_cap,
            max_gross=gross,
        ),
    )
    eye, sign = np.eye(3), np.sign(s)
    rows: list[tuple[np.ndarray, float]] = []
    for i in range(3):
        rows.append((eye[i], max(0.0, s[i])))
        rows.append((-eye[i], -min(0.0, s[i])))
        rows.append((eye[i], sector_cap - M))
        rows.append((-eye[i], sector_cap - M))
    rows += [(np.ones(3), net_max - M), (-np.ones(3), net_max - M)]
    rows += [(beta, beta_max - M), (-beta, 2.0 - M), (sign, gross - M)]
    sub = cov[np.ix_(idx, idx)]
    expected = active_set_oracle(sub, s, rows)
    assert (
        vol_of(model, dict(zip(names, expected, strict=True))) < out.report.fund_target_vol - 1e-6
    )
    got = np.array([out.target.weights.get(n, 0.0) for n in names])
    np.testing.assert_allclose(got, expected, rtol=0, atol=1e-5)
    euclid = active_set_oracle(np.eye(3), s, rows)
    assert np.abs(euclid - expected).max() > 1e-3

    def error(w: np.ndarray) -> float:
        return float((w - s) @ sub @ (w - s))

    assert error(euclid) > error(got) * 1.001


def test_l2_only_shrinks_toward_the_sum() -> None:
    model = two_stock_world()
    pods = [view_pod("a", mu_of(1, STOCKS12)), view_pod("b", mu_of(2, STOCKS12))]
    out = run(pods, model, config=cfg(max_gross=0.3, net_max=0.01, beta_max=0.05))
    s: dict[str, float] = {}
    for book in out.report.pod_books.values():
        for name, value in book.items():
            s[name] = s.get(name, 0.0) + value
    assert out.report.solver == "CLARABEL"
    for name, value in out.target.weights.items():
        assert value * s[name] > 0 and abs(value) <= abs(s[name])


def test_l2_a_feasible_sum_is_the_book_without_a_solve(monkeypatch: pytest.MonkeyPatch) -> None:
    model = two_stock_world()
    a, b = {"S000": 0.03, "S001": 0.01}, {"S001": -0.03}  # they partly hedge
    no_solve(monkeypatch)
    out = run([weight_pod("a", a), weight_pod("b", b)], model)
    assert out.target.weights == {"S000": 0.03, "S001": math.fsum([0.01, -0.03])}
    assert out.report.solver is None
    assert out.report.pod_targets == {"a": a, "b": b}


# Attribution


def test_attribution_shares_the_cut_among_the_same_side() -> None:
    books = {"a": {"X": 0.04}, "b": {"X": 0.02}, "c": {"X": -0.01}}
    targets = optimizer._attribute(books, {"X": 0.05}, {"X": 0.03})
    assert targets["a"]["X"] == pytest.approx(0.0266667, abs=1e-6)
    assert targets["b"]["X"] == pytest.approx(0.0133333, abs=1e-6)
    assert targets["c"]["X"] == -0.01
    mirrored = {p: {"X": -bk["X"]} for p, bk in books.items()}
    flipped = optimizer._attribute(mirrored, {"X": -0.05}, {"X": -0.03})
    assert flipped["a"]["X"] == pytest.approx(-0.0266667, abs=1e-6)
    assert flipped["c"]["X"] == 0.01


def test_attribution_of_offsetting_pods_changes_nobody() -> None:
    books = {"a": {"X": 0.02}, "b": {"X": -0.02}}
    assert optimizer._attribute(books, {"X": 0.0}, {"X": 0.0}) == books


def test_attribution_sums_to_the_fund_book_and_never_exceeds_level_one() -> None:
    model = two_stock_world()
    pods = [
        weight_pod("a", {"S000": 0.04, "S001": 0.02}, budget=0.3),
        weight_pod("b", {"S000": 0.02}, budget=0.3),
        weight_pod("c", {"S000": -0.01, "S001": -0.005}, budget=0.3),
    ]
    out = run(pods, model, config=cfg(max_single_long=0.03))
    w = out.target.weights
    assert w["S000"] == pytest.approx(0.03 - M, abs=1e-7)
    books, targets = out.report.pod_books, out.report.pod_targets
    for name in ("S000", "S001"):
        total = sum(t.get(name, 0.0) for t in targets.values())
        assert total == pytest.approx(w.get(name, 0.0), abs=1e-12)
    for pod, target in targets.items():
        for name, value in target.items():
            assert value * books[pod][name] > 0 and abs(value) <= abs(books[pod][name])
    assert targets["c"] == books["c"]


def test_an_exit_is_per_pod() -> None:
    model = two_stock_world()
    a = held_pod("a", {"S000": 0.02}, closed={"S000": "exit"})
    b = held_pod("b", {"S000": 0.03})
    out = run([a, b], model)
    assert out.target.weights == {"S000": 0.03}


def test_all_books_empty_is_an_optimal_empty_target(monkeypatch: pytest.MonkeyPatch) -> None:
    model = two_stock_world()
    no_solve(monkeypatch)
    out = run([weight_pod("a", {}), held_pod("b", {})], model)
    assert out.report.status == OptimizerStatus.OPTIMAL
    assert out.target.weights == {} and out.target.expected_vol == 0.0
    assert out.target.expected_beta == 0.0
    assert out.report.solver is None


@pytest.mark.parametrize("gap", [0.0, 1e-12, 1e-8], ids=["exact", "below_zero_tol", "tiny"])
def test_offsetting_pods_give_finite_numbers(gap: float) -> None:
    model = two_stock_world()
    pods = [weight_pod("a", {"S000": 0.05 + gap}), weight_pod("b", {"S000": -0.05})]
    out = run(pods, model)
    assert out.report.status == OptimizerStatus.OPTIMAL
    assert math.isfinite(out.report.ex_ante_vol)
    assert sum(map(abs, out.target.weights.values())) <= 2 * gap


def test_an_unshortable_sum_is_pinned_and_the_rest_follows() -> None:
    """A short the fund cannot hold is dropped from the variables; its trade is still costed."""
    model = two_stock_world()
    mk = market(model.symbols, shortable=False)
    out = run([weight_pod("a", {"S000": 0.04, "S001": -0.03})], model, mk=mk)
    assert out.report.status == OptimizerStatus.OPTIMAL
    assert "S001" not in out.target.weights
    assert 0 < out.target.weights["S000"] <= 0.04


def test_turnover_counts_the_names_nobody_keeps() -> None:
    model = two_stock_world()
    pods = [weight_pod("a", {"S000": 0.05}, book={"S001": 0.04})]
    out = run(pods, model)
    assert out.report.turnover == pytest.approx(0.09, abs=1e-12)
    assert out.report.gross == pytest.approx(0.05) and out.report.net == pytest.approx(0.05)


# Fail safe: KEPT_BOOK


def infeasible_pods() -> list[Any]:
    a = held_pod("a", {"S000": 0.03}, closed={"S000": "exit"})
    return [a, held_pod("b", {"S001": 0.02, "ZZZ": 0.01})]


def check_kept(out: OptimizerResult) -> None:
    assert out.report.status == OptimizerStatus.KEPT_BOOK
    assert out.target.weights == {"S000": 0.03, "S001": 0.02, "ZZZ": 0.01}
    books = {"a": {"S000": 0.03}, "b": {"S001": 0.02, "ZZZ": 0.01}}
    assert out.report.pod_targets == books
    assert out.report.pod_books == {"a": {}, "b": {"S001": 0.02}}  # what they asked for
    assert set(out.report.pod_vols) == {"a", "b"}
    assert out.report.gross == pytest.approx(0.06) and out.report.net == pytest.approx(0.06)
    assert out.report.pod_risk_aversion == {"a": 0.0, "b": 0.0}
    assert out.report.closed == {} and out.report.dust == ()
    assert out.report.turnover == 0.0
    assert out.report.ex_ante_vol is None and out.report.beta is None
    assert out.target.expected_vol is None and out.target.expected_beta is None
    assert out.report.alerts and "S000" in out.report.alerts[-1]


def test_an_infeasible_fund_keeps_its_book_and_logs_an_error() -> None:
    model = two_stock_world()
    with capture_logs() as logs:
        out = run(
            infeasible_pods(),
            model,
            mk=market(model.symbols, shortable=False),
            config=cfg(net_max=-0.05),
        )
    check_kept(out)
    assert [r["log_level"] for r in logs if r["event"] == "optimizer.kept_book"] == ["error"]


def test_a_fund_whose_solvers_all_fail_keeps_its_book(monkeypatch: pytest.MonkeyPatch) -> None:
    model = two_stock_world()
    monkeypatch.setattr(optimizer, "_run_solver", lambda problem, solver, **kw: "solver_error")
    pods = [
        weight_pod("a", {"S000": 0.3}, book={"S000": 0.03}, closed={"S001": "exit"}),
        weight_pod("b", {"S001": 0.02}, book={"S001": 0.02}),
    ]
    out = run(pods, model, config=cfg(max_gross=0.1))
    assert out.report.status == OptimizerStatus.KEPT_BOOK
    assert out.target.weights == {"S000": 0.03, "S001": 0.02}
    assert out.report.pod_targets == {"a": {"S000": 0.03}, "b": {"S001": 0.02}}
    assert out.report.ex_ante_vol == pytest.approx(vol_of(model, out.target.weights))
    assert out.report.beta is not None
    assert out.report.solver is None
    assert out.report.solver_attempts == (
        "fund:CLARABEL:solver_error",
        "fund:SCS:solver_error",
        "fund:OSQP:solver_error",
    )


def fail_clarabel_at_level_2(monkeypatch: pytest.MonkeyPatch) -> None:
    original = optimizer._run_solver

    def fake(problem: cp.Problem, solver: str, **settings: Any) -> str:
        level = structlog.contextvars.get_contextvars().get("optimizer_level")
        if solver == "CLARABEL" and level == 2:
            return "solver_error"
        return original(problem, solver, **settings)

    monkeypatch.setattr(optimizer, "_run_solver", fake)


def test_one_solver_falling_back_is_no_alert(monkeypatch: pytest.MonkeyPatch) -> None:
    """M4."""
    model = two_stock_world()
    fail_clarabel_at_level_2(monkeypatch)
    out = run([view_pod("a", mu_of(1, STOCKS12))], model, config=cfg(max_gross=0.2))
    assert out.report.status == OptimizerStatus.OPTIMAL
    assert out.report.alerts == ()
    assert out.report.solver == "SCS"
    assert out.report.solver_attempts == (
        "a:CLARABEL:optimal",
        "fund:CLARABEL:solver_error",
        "fund:SCS:optimal",
    )


def test_a_failed_solver_is_logged_with_its_level_and_pod(monkeypatch: pytest.MonkeyPatch) -> None:
    model = two_stock_world()
    monkeypatch.setattr(optimizer, "_run_solver", lambda problem, solver, **kw: "solver_error")
    pods = [view_pod("a", mu_of(1, STOCKS12)), weight_pod("w", {"S000": 0.3})]
    with capture_logs(processors=[structlog.contextvars.merge_contextvars]) as logs:
        run(pods, model, config=cfg(max_gross=0.1))
    failed = [r for r in logs if r["event"] == "optimizer.solver_failed"]
    assert [(r["optimizer_level"], r.get("pod"), r["problem"]) for r in failed] == [
        *[(1, "a", "mvo")] * 3,
        *[(2, None, "netting")] * 3,
    ]
    assert structlog.contextvars.get_contextvars() == {}


# R11 input checks


def good() -> dict[str, Any]:
    model = two_stock_world()
    return {
        "pods": [view_pod("a", {"S000": 0.05}), held_pod("b", {"S001": 0.01})],
        "model": model,
        "market": market(model.symbols),
        "as_of": AS_OF,
        "regime": regime(),
        "config": cfg(),
    }


def with_pod(**kw: Any) -> Callable[[dict[str, Any]], None]:
    def change(args: dict[str, Any]) -> None:
        args["pods"] = [dataclasses.replace(args["pods"][0], **kw), args["pods"][1]]

    return change


def with_second(**kw: Any) -> Callable[[dict[str, Any]], None]:
    """The same fault in the second pod, behind a view pod that needs a solve."""

    def change(args: dict[str, Any]) -> None:
        args["pods"] = [args["pods"][0], dataclasses.replace(args["pods"][1], **kw)]

    return change


def with_(key: str, make: Callable[[dict[str, Any]], Any]) -> Callable[[dict[str, Any]], None]:
    def change(args: dict[str, Any]) -> None:
        args[key] = make(args)

    return change


def sessions_before(n: int) -> date:
    cal = TradingCalendar(config=AtlasConfig().calendar)
    days = cal.sessions(AS_OF - timedelta(days=120), AS_OF)
    return days[-(n + 1)]


LATER = AS_OF + timedelta(days=1)
BAD: dict[str, tuple[Callable[[dict[str, Any]], None], type[Exception]]] = {
    "model_today": (
        with_("model", lambda a: dataclasses.replace(a["model"], as_of=AS_OF)),
        LookAheadError,
    ),
    "model_too_old": (
        with_("model", lambda a: dataclasses.replace(a["model"], as_of=sessions_before(31))),
        DataError,
    ),
    "regime_later": (
        with_("regime", lambda a: a["regime"].model_copy(update={"as_of": LATER})),
        LookAheadError,
    ),
    "regime_data_today": (
        with_("regime", lambda a: a["regime"].model_copy(update={"data_date": AS_OF})),
        LookAheadError,
    ),
    "regime_older": (
        with_("regime", lambda a: a["regime"].model_copy(update={"as_of": MODEL_DAY})),
        DataError,
    ),
    "market_later": (
        with_("market", lambda a: dataclasses.replace(a["market"], as_of=LATER)),
        LookAheadError,
    ),
    "market_older": (
        with_("market", lambda a: dataclasses.replace(a["market"], as_of=MODEL_DAY)),
        DataError,
    ),
    "book_later": (with_pod(book_as_of=LATER), LookAheadError),
    "proposal_later": (with_pod(proposal_as_of=LATER), LookAheadError),
    "nav_zero": (with_("market", lambda a: dataclasses.replace(a["market"], nav=0.0)), ValueError),
    "nav_nan": (
        with_("market", lambda a: dataclasses.replace(a["market"], nav=math.nan)),
        ValueError,
    ),
    "mu_nan": (with_pod(mu={"S000": math.nan}), ValueError),
    "book_inf": (with_pod(book={"S000": math.inf}), ValueError),
    "weights_nan": (with_pod(status=PodStatus.WEIGHTS, weights={"S000": math.nan}), ValueError),
    "horizon_below_1": (with_pod(horizon_days={"S000": 0.5}), ValueError),
    "horizon_nan": (with_pod(horizon_days={"S000": math.nan}), ValueError),
    "budget_above_1": (with_pod(budget=1.5), ValueError),
    "budgets_above_1": (with_pod(budget=0.6), ValueError),
    "duplicate_pods": (with_pod(pod="B"), ValueError),
    "the_same_pod_twice": (with_pod(pod="b"), ValueError),
    "outcome_status": (with_pod(status=PodStatus.WEIGHTS_SCALED), ValueError),
    "weight_pod_without_weights": (with_pod(status=PodStatus.WEIGHTS), ValueError),
    "view_pod_without_mu": (with_pod(mu=None), ValueError),
    "held_later_book": (with_second(book_as_of=LATER), LookAheadError),
    "second_mu_nan": (with_second(status=PodStatus.OPTIMIZED, mu={"S000": math.nan}), ValueError),
    "second_book_inf": (with_second(book={"S000": math.inf}), ValueError),
    "second_weights_nan": (
        with_second(status=PodStatus.WEIGHTS, weights={"S000": math.nan}),
        ValueError,
    ),
    "second_horizon": (with_second(horizon_days={"S000": 0.0}), ValueError),
    "second_status": (with_second(status=PodStatus.KEPT_SOLVER_FAILED), ValueError),
    "tiny_name": (with_second(book={"s000": 0.01}), ValueError),
    "dashed_name": (with_second(book={"BRK-B": 0.01}), ValueError),
    "no_letters": (with_second(book={"123X": 0.01}), ValueError),
    "bad_mu_name": (with_pod(mu={"s000": 0.05}), ValueError),
    "bad_weight_name": (
        with_second(status=PodStatus.WEIGHTS, weights={"s000": 0.01}),
        ValueError,
    ),
    "bad_closed_name": (with_second(closed={"s000": "exit"}), ValueError),
    "bad_shrink_name": (with_second(shrink_only=frozenset({"s000"})), ValueError),
    "bad_horizon_name": (with_second(horizon_days={"s000": 5.0}), ValueError),
    "blank_pod": (with_second(pod=" "), ValueError),
    "blank_reason": (with_second(closed={"S001": " "}), ValueError),
    "no_benchmark": (
        with_(
            "model",
            lambda a: dataclasses.replace(
                a["model"],
                symbols=(*a["model"].symbols[:-1], "QQQ"),
                etfs=("QQQ",),
            ),
        ),
        DataError,
    ),
}


@pytest.mark.parametrize("name", BAD)
def test_each_bad_input_raises_before_any_solve(monkeypatch: pytest.MonkeyPatch, name: str) -> None:
    change, error = BAD[name]
    args = good()
    change(args)
    no_solve(monkeypatch)
    pods, model, mk = args.pop("pods"), args.pop("model"), args.pop("market")
    with pytest.raises(error):
        optimize(pods, model, mk, **args)


def test_the_good_inputs_of_the_bad_cases_run() -> None:
    args = good()
    pods, model, mk = args.pop("pods"), args.pop("model"), args.pop("market")
    assert optimize(pods, model, mk, **args).report.status == OptimizerStatus.OPTIMAL


def test_a_model_30_sessions_old_passes() -> None:
    args = good()
    model = dataclasses.replace(args.pop("model"), as_of=sessions_before(30))
    pods, mk = args.pop("pods"), args.pop("market")
    out = optimize(pods, model, mk, **args)
    assert out.report.model_age_sessions == 30
    assert out.report.model_as_of == model.as_of


def test_the_report_carries_the_run_numbers() -> None:
    model = two_stock_world()
    out = run(
        [weight_pod("a", {"S000": 0.05})], model, scalar=0.5, config=cfg(target_vol_annual=0.2)
    )
    r = out.report
    assert (r.as_of, r.risk_scalar, r.fund_target_vol) == (AS_OF, 0.5, 0.1)
    assert r.ex_ante_vol == pytest.approx(vol_of(model, {"S000": 0.05}), rel=1e-12)
    cov = 252 * (model.x @ model.f @ model.x.T + np.diag(model.d))
    spy = model.symbols.index("SPY")
    beta = cov[0, spy] / cov[spy, spy] * 0.05
    assert r.beta == pytest.approx(beta, rel=1e-12)
    assert out.target.expected_beta == r.beta and out.target.hedges == {}


def test_two_runs_are_bit_identical() -> None:
    model = two_stock_world()
    pods = [view_pod("a", mu_of(1, STOCKS12)), view_pod("b", mu_of(2, STOCKS12))]
    first = run(pods, model, config=cfg(max_gross=0.3))
    second = run(pods[::-1], model, config=cfg(max_gross=0.3))
    assert first.target == second.target
    assert first.report == second.report


def test_l1_a_held_pod_ignores_any_mu_and_a_shrink_only_name_any_view() -> None:
    model = two_stock_world()
    book = {"S000": 0.05, "S001": -0.031}
    held = held_pod("h", book, mu={"S000": 0.3, "S001": -0.3}, budget=0.5)
    out = run([held], model)
    assert out.report.pod_books["h"] == book
    stale = view_pod("v", {"S000": -0.4}, book={"S000": 0.05}, shrink_only=frozenset({"S000"}))
    assert run([stale], model).report.pod_books["v"] == {"S000": 0.05}


def test_l2_the_closing_trades_of_dropped_names_use_up_turnover() -> None:
    model = two_stock_world()
    pod = weight_pod("a", {"S000": 0.05}, book={"S001": 0.04}, closed={"S001": "exit"})
    out = run([pod], model, config=cfg(max_turnover=0.05))
    assert out.report.status == OptimizerStatus.OPTIMAL
    assert out.target.weights == pytest.approx({"S000": 0.01}, abs=1e-5)
    assert out.report.turnover == pytest.approx(0.05, abs=1e-5)
    assert "turnover" in out.report.binding_constraints


def test_l2_a_pinned_short_still_counts_in_the_tracking_error() -> None:
    """The long is cut to `w = 0.04 - 0.9 x 0.03`: the part of the unheld short it hedged."""
    model = pair_model()
    out = run(
        [weight_pod("a", {"S000": 0.04, "S001": -0.03}, budget=1.0)],
        model,
        mk=market(model.symbols, shortable=False),
    )
    assert out.report.status == OptimizerStatus.OPTIMAL
    assert out.target.weights == pytest.approx({"S000": 0.04 - 0.9 * 0.03}, abs=1e-6)


def test_l2_osqp_scales_its_qp_book_to_the_vol_target(monkeypatch: pytest.MonkeyPatch) -> None:
    """The sum breaks the vol target and the net cap, so OSQP solves the QP and then scales."""
    model, half = only_vol_binds()
    t = math.sqrt(2) * vol_of(model, half)
    config = with_solvers(cfg(net_max=0.2, target_vol_annual=t), "OSQP")
    iterations: list[int] = []
    original = optimizer._run_solver

    def spy(problem: cp.Problem, solver: str, **settings: Any) -> str:
        status = original(problem, solver, **settings)
        iterations.append(int(problem.solver_stats.num_iters))
        return status

    monkeypatch.setattr(optimizer, "_run_solver", spy)
    out = run([weight_pod("a", half), weight_pod("b", half)], model, config=config)
    assert len(iterations) == 1 and iterations[0] < optimizer._OSQP_SETTINGS["max_iter"] // 10
    assert out.report.solver == "OSQP"
    assert vol_of(model, out.target.weights) == pytest.approx(out.report.fund_target_vol, rel=1e-5)
    assert out.target.weights and sum(out.target.weights.values()) <= 0.2


def test_a_bad_nav_raises_even_when_there_is_nothing_to_solve() -> None:
    model = two_stock_world()
    with pytest.raises(ValueError, match="nav"):
        run([held_pod("h", {})], model, mk=market(model.symbols, nav=0.0))


def test_a_kept_fund_reports_the_current_books_even_when_the_pods_wanted_to_flip(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model = two_stock_world()
    monkeypatch.setattr(optimizer, "_run_solver", lambda problem, solver, **kw: "solver_error")
    out = run(
        [weight_pod("a", {"S000": -0.3}, book={"S000": 0.03})], model, config=cfg(max_gross=0.1)
    )
    assert out.report.status == OptimizerStatus.KEPT_BOOK
    assert out.report.pod_targets == {"a": {"S000": 0.03}}


# Task 8b: shortability, mandate sides, reasons, alerts


def test_a_data_gap_covers_no_short_and_says_which() -> None:
    model = two_stock_world()
    book = {"S000": 0.03, "S001": -0.029, "S002": -0.028}
    out = run([held_pod("h", book)], model, mk=market(model.symbols, shortable={}))
    assert out.report.pod_books["h"] == book and out.target.weights == book
    assert out.report.closed == {}
    assert any("S001" in a and "unknown" in a and a.startswith("pod h:") for a in out.report.alerts)
    assert any("S002" in a and "unknown" in a for a in out.report.alerts)


def test_a_real_false_covers_the_short_and_records_it() -> None:
    model = two_stock_world()
    book = {"S000": 0.03, "S001": -0.029}
    mk = market(model.symbols, shortable={**dict.fromkeys(model.symbols, True), "S001": False})
    out = run([held_pod("h", book)], model, mk=mk)
    assert out.target.weights == {"S000": 0.03}
    assert out.report.closed == {"not_shortable": ("S001",)}
    assert any("pod h:" in a and "S001" in a and "not shortable" in a for a in out.report.alerts)


def test_a_view_that_wants_a_barred_short_is_alerted_and_not_recorded_as_closed() -> None:
    model = two_stock_world()
    mk = market(model.symbols, shortable=False)
    out = run([view_pod("v", {"S000": -0.2, "S001": 0.1})], model, mk=mk)
    assert "S000" not in out.target.weights
    assert out.report.closed == {}
    assert any("S000" in a and "not shortable" in a for a in out.report.alerts)
    assert not any("S001" in a for a in out.report.alerts)


@pytest.mark.parametrize(
    ("mandate", "name"),
    [
        (PodMandate(max_gross=4, short_allowed=False), "S001"),
        (PodMandate(max_gross=4, long_allowed=False), "S000"),
    ],
)
def test_a_held_name_on_a_barred_side_is_closed_as_mandate_side(
    mandate: PodMandate, name: str
) -> None:
    model = two_stock_world()
    book = {"S000": 0.03, "S001": -0.029}
    out = run([held_pod("h", book, mandate=mandate)], model)
    assert name not in out.target.weights
    assert out.report.closed == {"mandate_side": (name,)}
    assert any(name in a and "mandate" in a for a in out.report.alerts)


def test_the_fund_does_not_open_a_barred_short_a_weight_pod_wants() -> None:
    model = two_stock_world()
    mk = market(model.symbols, shortable={**dict.fromkeys(model.symbols, True), "S001": False})
    out = run([weight_pod("w", {"S000": 0.03, "S001": -0.02})], model, mk=mk)
    assert "S001" not in out.target.weights and out.report.closed == {}
    assert any("S001" in a and "not shortable" in a for a in out.report.alerts)


def test_the_fund_records_a_held_short_it_must_cover() -> None:
    model = two_stock_world()
    mk = market(model.symbols, shortable={**dict.fromkeys(model.symbols, True), "S001": False})
    pod = weight_pod("w", {"S000": 0.03, "S001": -0.02}, book={"S001": -0.02})
    out = run([pod], model, mk=mk)
    assert "S001" not in out.target.weights
    assert out.report.closed == {"not_shortable": ("S001",)}


def test_the_fund_grows_no_short_of_unknown_shortability_and_says_so() -> None:
    model = two_stock_world()
    short = dict.fromkeys(model.symbols, True)
    del short["S001"], short["S002"]
    pod = weight_pod("w", {"S000": 0.03, "S001": -0.04, "S002": -0.01}, book={"S001": -0.02})
    out = run([pod], model, mk=market(model.symbols, shortable=short))
    assert out.target.weights["S001"] == pytest.approx(-0.02, abs=1e-6)
    assert "S002" not in out.target.weights
    assert out.report.closed == {}
    for name in ("S001", "S002"):
        assert any(name in a and "unknown" in a for a in out.report.alerts)


def test_a_weight_pods_held_name_left_out_is_not_proposed() -> None:
    model = two_stock_world()
    out = run([weight_pod("w", {"S000": 0.05}, book={"S001": 0.04})], model)
    assert out.report.closed == {"not_proposed": ("S001",)}


def test_closed_lists_only_names_the_pod_holds() -> None:
    model = two_stock_world()
    pod = held_pod("h", {"S000": 0.03}, closed={"S001": "exit", "S002": "expired"})
    assert run([pod], model).report.closed == {}


def test_every_unmodelled_name_is_alerted_with_its_weight() -> None:
    model = two_stock_world()
    pods = [
        held_pod("h", {"S000": 0.03, "ZZZ": -0.012}),
        view_pod("v", {"S001": 0.1, "YYY": 0.2}),
    ]
    out = run(pods, model)
    assert "pod h: no risk estimate for ZZZ (held -0.012)" in out.report.alerts
    assert "pod v: no risk estimate for YYY (wanted by a view)" in out.report.alerts
    assert out.report.closed == {"unmodelled": ("ZZZ",)}


@pytest.mark.parametrize("budget", [5.55e-17, 1e-9])
def test_a_rounding_sized_budget_is_a_zero_budget(
    budget: float, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = two_stock_world()
    no_solve(monkeypatch)
    out = run([view_pod("a", {"S000": 0.1}, budget=budget, book={"S001": 0.02})], model)
    assert out.report.pod_status["a"] == PodStatus.ZERO_BUDGET
    assert out.report.closed == {"zero_budget": ("S001",)}


@pytest.mark.parametrize(
    ("weights", "mandate", "vol", "expected"),
    [
        ({"S000": 0.3, "S001": -0.2}, PodMandate(max_gross=4), 0.02, ("pod_vol:w",)),
        ({"S000": 0.3, "S001": -0.2}, PodMandate(max_gross=0.2), 0.9, ("pod_gross:w",)),
    ],
    ids=["vol", "gross"],
)
def test_a_scaled_weight_pod_names_the_cap_that_set_its_scale(
    weights: Mapping[str, float], mandate: PodMandate, vol: float, expected: tuple[str, ...]
) -> None:
    model = two_stock_world()
    pod = weight_pod("w", weights, mandate=mandate, budget=1.0)
    out = run([pod], model, config=cfg(target_vol_annual=vol))
    binding = out.report.binding_constraints
    assert {b for b in binding if b.startswith("pod_")} == set(expected)


def test_a_weight_pod_on_both_caps_names_both_and_one_exactly_on_a_cap_does_too() -> None:
    model = two_stock_world()
    weights = {"S000": 0.3, "S001": -0.2}
    # A hair above the book's vol: the code's vol and this one may differ in the last bit (they
    # do on Linux), and a factor of 1 - 1e-16 would read as scaled. The pod is on the cap.
    vol = vol_of(model, weights) * (1 + 1e-9)
    both = weight_pod("w", weights, mandate=PodMandate(max_gross=0.5), budget=1.0)
    out = run([both], model, config=cfg(target_vol_annual=vol))
    assert out.report.pod_status["w"] == PodStatus.WEIGHTS
    assert {"pod_gross:w", "pod_vol:w"} <= set(out.report.binding_constraints)


def test_a_weight_pod_over_both_caps_takes_the_smaller_factor() -> None:
    model = two_stock_world()
    weights = {"S000": 0.3, "S001": -0.2}
    cap = 0.5 * vol_of(model, weights)
    pod = weight_pod("w", weights, mandate=PodMandate(max_gross=0.3), budget=1.0)
    out = run([pod], model, config=cfg(target_vol_annual=cap))
    assert out.report.pod_books["w"] == pytest.approx(
        {s: 0.5 * v for s, v in weights.items()}, rel=1e-9
    )


def test_a_weight_pod_drops_a_closed_name_that_is_also_in_its_weights() -> None:
    model = two_stock_world()
    pod = weight_pod("w", {"S000": 0.03, "S001": 0.02}, closed={"S001": "exit"})
    assert run([pod], model).target.weights == {"S000": 0.03}


def test_an_attribution_of_a_sum_below_zero_tol_adds_up() -> None:
    books = {"a": {"X": 0.0174102629746}, "b": {"X": -0.0174102630602}}
    targets = optimizer._attribute(books, {"X": 0.0174102629746 - 0.0174102630602}, {})
    total = sum(t.get("X", 0.0) for t in targets.values())
    assert total == pytest.approx(0.0, abs=1e-12)


def test_the_kept_book_alert_names_the_refused_closings_by_pod_and_reason() -> None:
    model = two_stock_world()
    mk = market(model.symbols, shortable=False)
    pods = [
        held_pod("a", {"S000": 0.03}, closed={"S000": "exit", "S009": "exit"}, budget=0.3),
        weight_pod("b", {}, book={"S001": 0.02, "S002": 0.01}, budget=0.3),
        view_pod("c", {"S003": 0.1}, budget=0.0, book={"S004": 0.05}),
        weight_pod("d", {"S006": 0.01}, budget=0.3),
    ]
    out = run(pods, model, mk=mk, config=cfg(net_max=-0.05))
    assert out.report.status == OptimizerStatus.KEPT_BOOK
    assert out.report.alerts[-1].startswith(
        "the fund keeps its current book: no book meets the fund limits; "
        "exits not applied: pod a: S000; "
        "other closings not applied: pod b: not_proposed S001, S002, pod c: zero_budget S004"
    )


def test_the_kept_book_alert_says_the_vol_against_the_target() -> None:
    model = two_stock_world()
    mk = market(model.symbols, shortable=False)
    config = cfg(net_max=-0.05, target_vol_annual=0.01)
    out = run([held_pod("a", {"S000": 0.5})], model, mk=mk, config=config)
    vol = vol_of(model, {"S000": 0.5})
    assert f"the kept book's vol {vol:.4f} is above the fund target 0.0100" in out.report.alerts[-1]


def test_the_kept_book_alert_says_the_vol_is_unknown() -> None:
    model = two_stock_world()
    mk = market(model.symbols, shortable=False)
    out = run([held_pod("a", {"S000": 0.5, "ZZZ": 0.01})], model, mk=mk, config=cfg(net_max=-0.05))
    assert "the kept book's vol is unknown (no risk estimate for ZZZ)" in out.report.alerts[-1]


# Task 8b: level 2 enforces every family (T-1)


def t1_case(model: RiskModel, name: str) -> tuple[dict[str, float], dict[str, Any]]:
    """The pod sum that breaks family `name`, and the limits (and market) that make it do so."""
    cov = 252 * (model.x @ model.f @ model.x.T + np.diag(model.d))
    spy = model.symbols.index("SPY")
    beta = dict(zip(model.symbols, (cov[:, spy] / cov[spy, spy]).tolist(), strict=True))
    longs = {"S000": 0.1, "S001": 0.1, "S002": 0.1}
    shorts = {s: -v for s, v in longs.items()}
    mom = model.x[:, model.factors.index("momentum")]
    signed = {f"S{i:03d}": 0.1 * float(np.sign(mom[i])) for i in range(6)}
    exposure = float(sum(mom[model.symbols.index(s)] * v for s, v in signed.items()))
    table: dict[str, tuple[dict[str, float], dict[str, Any]]] = {
        "gross": ({"S000": 0.2, "S001": -0.2, "S002": 0.2}, {"limits": {"max_gross": 0.3}}),
        "net_max": (longs, {"limits": {"net_max": 0.15}}),
        "net_min": (shorts, {"limits": {"net_min": -0.15}}),
        "beta_max": (
            longs,
            {"limits": {"beta_max": 0.5 * sum(beta[s] * v for s, v in longs.items())}},
        ),
        "beta_min": (
            shorts,
            {"limits": {"beta_min": 0.5 * sum(beta[s] * v for s, v in shorts.items())}},
        ),
        "single_long:S000": ({"S000": 0.2, "S001": -0.1}, {"limits": {"max_single_long": 0.1}}),
        "single_short:S000": ({"S000": -0.2, "S001": 0.1}, {"limits": {"max_single_short": 0.1}}),
        "sector:Energy": ({"S000": 0.2, "S001": 0.05}, {"limits": {"max_sector_net": 0.15}}),
        "style:momentum": (signed, {"limits": {"max_style_exposure_sigma": 0.5 * exposure}}),
        "adv:S000": ({"S000": 0.1, "S001": -0.01}, {"market": {"adv": 5e5}}),
        "shortability": (
            {"S000": 0.1, "S001": -0.1},
            {"market": {"shortable": {**dict.fromkeys(model.symbols, True), "S001": False}}},
        ),
        "turnover": (
            {"S000": 0.3, "S001": -0.1, "S002": -0.05},
            {"limits": {"max_turnover": 0.1}, "book": {"S000": 0.1, "S001": -0.1, "S002": 0.05}},
        ),
    }
    return table[name]


@pytest.mark.parametrize(
    "name",
    [
        "gross", "net_max", "net_min", "beta_max", "beta_min", "single_long:S000",
        "single_short:S000", "sector:Energy", "style:momentum", "adv:S000", "shortability",
        "turnover",
    ],
)  # fmt: skip
def test_t1_optimize_enforces_every_family_at_level_2(name: str) -> None:
    model = two_stock_world()
    weights, spec = t1_case(model, name)
    limits = loose_limits(**spec.get("limits", {}))
    mk = market(model.symbols, **spec.get("market", {}))
    book = spec.get("book", {})
    out = run(
        [weight_pod("a", weights, book=book, budget=1.0)], model, mk=mk, config=config_with(limits)
    )
    truth = Oracle(
        model,
        mk.nav,
        mk.adv_usd.to_dict(),
        mk.shortable.to_dict(),
        limits,
        labels=sector_labels(12),
        w0=book,
    )
    key = ("shortability", "S001") if name == "shortability" else (name, "")
    assert key in truth.breaches(weights)  # the counterfactual: the pod sum breaks it
    assert out.report.status == OptimizerStatus.OPTIMAL
    assert out.report.solver == "CLARABEL"
    target = dict(out.target.weights)
    assert truth.breaches(target) == {}
    if name != "shortability":
        assert name in out.report.binding_constraints
    if name == "turnover":
        assert truth.turnover(target) == pytest.approx(0.1, abs=1e-5)


# Task 8b: level 2 fails safe (T-3)


def test_t3_level_2_post_checks_what_a_solver_says_is_optimal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model = two_stock_world()
    original = optimizer._run_solver

    def fake(problem: cp.Problem, solver: str, **settings: Any) -> str:
        status = original(problem, solver, **settings)
        for variable in problem.variables():
            variable.save_value(variable.value * 3.0)
        return status

    monkeypatch.setattr(optimizer, "_run_solver", fake)
    out = run([weight_pod("a", {"S000": 0.3})], model, config=cfg(max_gross=0.1))
    assert out.report.status == OptimizerStatus.KEPT_BOOK


def test_t3_when_every_name_is_pinned_the_empty_book_is_still_checked() -> None:
    model = two_stock_world()
    pod = weight_pod("a", {"S001": -0.1}, book={"S000": 0.5})
    mk = market(model.symbols, shortable=False)
    out = run([pod], model, mk=mk, config=cfg(net_min=0.05))
    assert out.report.status == OptimizerStatus.KEPT_BOOK
    assert out.target.weights == {"S000": 0.5}


def test_t3_a_false_infeasible_at_level_2_goes_on_to_the_next_solver(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model = two_stock_world()
    original = optimizer._run_solver

    def fake(problem: cp.Problem, solver: str, **settings: Any) -> str:
        return "infeasible" if solver == "CLARABEL" else original(problem, solver, **settings)

    monkeypatch.setattr(optimizer, "_run_solver", fake)
    out = run([weight_pod("a", {"S000": 0.3})], model, config=cfg(max_gross=0.1))
    assert out.report.status == OptimizerStatus.OPTIMAL
    assert out.report.solver == "SCS"


# Task 8b: report numbers, per-pod outputs (T-5, T-8, T-12, S13)


def test_t5_the_report_numbers_are_those_of_the_fund_book() -> None:
    model = two_stock_world()
    limits = loose_limits(max_gross=0.3, target_vol_annual=0.1)
    mk = market(model.symbols)
    book = {"S003": 0.02}
    pods = [
        view_pod("a", mu_of(1, STOCKS12)),
        weight_pod("w", {"S000": 0.2, "S001": -0.15, "S003": 0.02}, book=book, budget=0.5),
    ]
    out = run(pods, model, config=config_with(limits))
    truth = Oracle(
        model, mk.nav, mk.adv_usd.to_dict(), mk.shortable.to_dict(), limits,
        labels=sector_labels(12), w0=book,
    )  # fmt: skip
    r, w = out.report, dict(out.target.weights)
    assert out.report.solver is not None and min(w.values()) < 0 < max(w.values())
    assert r.gross == pytest.approx(truth.gross(w), abs=1e-12)
    assert r.net == pytest.approx(truth.net(w), abs=1e-12)
    assert r.beta == pytest.approx(truth.beta(w), abs=1e-12)
    assert r.ex_ante_vol == pytest.approx(truth.vol(w), abs=1e-12)
    assert out.target.expected_vol == r.ex_ante_vol
    assert r.turnover == pytest.approx(truth.turnover(w), abs=1e-12)
    for pod, pod_book in r.pod_books.items():
        assert r.pod_vols[pod] == pytest.approx(truth.vol(pod_book), abs=1e-12)
    assert r.pod_risk_aversion["w"] == 0.0


def test_t8_each_pods_alerts_caps_closings_and_views_are_its_own() -> None:
    model = two_stock_world()
    a = view_pod(
        "a", {"S000": 0.1}, horizon_days={"S000": 42.0}, book={"S001": 0.02},
        closed={"S001": "exit"},
    )  # fmt: skip
    b = view_pod(
        "b", {"S002": 0.2, "S004": 0.1}, horizon_days={"S002": 21.0, "S004": 126.0},
        book={"S005": 0.02}, closed={"S005": "exit"}, alerts=("late",),
        mandate=PodMandate(max_gross=0.1),
    )  # fmt: skip
    out = run([a, b], model, config=cfg(target_vol_annual=0.05))
    assert out.report.alerts == ("pod b: late",)
    assert "pod_gross:b" in out.report.binding_constraints
    assert "pod_gross:a" not in out.report.binding_constraints
    assert out.report.closed == {"exit": ("S001", "S005")}
    assert out.pod_mu == {"a": {"S000": 0.1}, "b": {"S002": 0.2, "S004": 0.1}}
    assert out.pod_horizons == {"a": {"S000": 42.0}, "b": {"S002": 21.0, "S004": 126.0}}
    assert out.report.pod_risk_aversion["a"] != out.report.pod_risk_aversion["b"]


def test_t8_the_failing_pod_sorts_second_and_is_the_one_named(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model = two_stock_world()
    original = optimizer._run_solver

    def fake(problem: cp.Problem, solver: str, **settings: Any) -> str:
        if structlog.contextvars.get_contextvars().get("pod") == "z":
            return "solver_error"
        return original(problem, solver, **settings)

    monkeypatch.setattr(optimizer, "_run_solver", fake)
    pods = [view_pod("a", {"S000": 0.1}), view_pod("z", {"S001": 0.1}, book={"S002": 0.01})]
    out = run(pods, model)
    assert [a.split(":")[0] for a in out.report.alerts] == ["pod z"]
    assert out.report.pod_status["z"] == PodStatus.KEPT_SOLVER_FAILED


def test_t8_the_alerts_are_logged_and_a_kept_fund_with_a_capped_pod_names_no_binding() -> None:
    model = two_stock_world()
    mk = market(model.symbols, shortable=False)
    pod = view_pod("v", {"S000": 0.3}, mandate=PodMandate(max_gross=0.1), alerts=("late",))
    with capture_logs() as logs:
        out = run([pod], model, mk=mk, config=cfg(net_max=-0.05))
    assert out.report.status == OptimizerStatus.KEPT_BOOK
    assert out.report.binding_constraints == ()
    warned = [r["message"] for r in logs if r["event"] == "optimizer.alert"]
    assert "pod v: late" in warned


def test_s13_a_zero_budget_status_closes_the_pod_whatever_its_budget() -> None:
    model = two_stock_world()
    pod = held_pod("h", {"S000": 0.02}, status="ZERO_BUDGET", budget=0.5)
    out = run([pod], model)
    assert out.report.pod_books["h"] == {} and out.report.closed == {"zero_budget": ("S000",)}


@pytest.mark.parametrize(
    "status",
    ["HELD_NO_PROPOSAL", "HELD_MIXED_PROPOSAL", "HELD_STALE_WEIGHTS", "HELD_NO_USABLE_VIEW"],
)
def test_t12_every_held_status_ignores_mu(status: str) -> None:
    model = two_stock_world()
    book = {"S000": 0.05, "S001": -0.031}
    pod = held_pod("h", book, status=status, mu={"S000": 0.5, "S001": -0.5, "S002": 0.5})
    out = run([pod], model)
    assert out.report.pod_books["h"] == book


def test_t12_level_1_applies_the_adv_cap_and_shortability() -> None:
    model = two_stock_world()
    mk = market(model.symbols, adv=5e5, shortable=False)  # 1.5% of NAV a name
    out = run([view_pod("v", mu_of(1, STOCKS12))], model, mk=mk)
    book = out.report.pod_books["v"]
    assert book and min(book.values()) >= 0
    assert max(book.values()) <= 0.015 + 1e-9


def test_t12_the_model_age_limit_and_the_borrow_aversion_come_from_the_config(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model = two_stock_world()
    base = cfg()
    portfolio = base.portfolio
    config = base.model_copy(
        update={
            "portfolio": portfolio.model_copy(
                update={
                    "black_litterman": portfolio.black_litterman.model_copy(
                        update={"max_model_age_sessions": 5}
                    ),
                    "optimizer": portfolio.optimizer.model_copy(update={"borrow_aversion": 2.0}),
                }
            )
        }
    )
    with pytest.raises(DataError, match="sessions old"):
        run([view_pod("a", {"S000": 0.1})], model, config=config)
    seen: list[float] = []
    original = optimizer.solve_mvo

    def spy(mu: pd.Series, cs: ConstraintSet, **kw: Any) -> MVOSolution:
        seen.append(kw["borrow"])
        return original(mu, cs, **kw)

    monkeypatch.setattr(optimizer, "solve_mvo", spy)
    fresh = dataclasses.replace(model, as_of=sessions_before(3))
    run([view_pod("a", {"S000": 0.1})], fresh, config=config)
    assert seen == [2.0 * config.backtest.costs.borrow_gc_annual]


def test_t12_a_shrink_only_name_with_a_stale_view_takes_the_held_horizon(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model = two_stock_world()
    seen: list[pd.Series] = []
    original = optimizer.solve_mvo

    def spy(mu: pd.Series, cs: ConstraintSet, **kw: Any) -> MVOSolution:
        seen.append(kw["costs"])
        return original(mu, cs, **kw)

    monkeypatch.setattr(optimizer, "solve_mvo", spy)
    config = cfg()
    pod = view_pod(
        "a", {"S000": 0.1, "S001": 0.2}, horizon_days={"S000": 63.0, "S001": 5.0},
        book={"S001": 0.01}, shrink_only=frozenset({"S001"}),
    )  # fmt: skip
    run([pod], model, config=config)
    c = config.backtest.costs.half_spread_bps / 1e4
    opt = config.portfolio.optimizer
    assert seen[0]["S001"] == pytest.approx(opt.cost_aversion * 252 / opt.held_horizon_sessions * c)


def test_t12_a_held_name_below_a_millionth_stays_in_the_book() -> None:
    model = two_stock_world()
    book = {"S000": 0.05, "S001": 5e-7}
    assert run([held_pod("h", book)], model).target.weights == book


# Task 8b: netting details (T-6, T-9, level-2 snaps and margin)


def test_t6_the_netting_box_is_what_keeps_a_name_from_growing_or_flipping() -> None:
    model = two_stock_world()
    s = {"S000": 0.10, "S001": -0.02, "S002": 0.08, "S005": 0.004}
    cov = 252 * (model.x @ model.f @ model.x.T + np.diag(model.d))
    spy = model.symbols.index("SPY")
    beta = sum(cov[model.symbols.index(n), spy] / cov[spy, spy] * v for n, v in s.items())
    out = run([weight_pod("a", s, budget=1.0)], model, config=cfg(beta_max=0.3 * float(beta)))
    w = out.target.weights
    for name, value in w.items():
        assert value * s[name] > 0 and abs(value) <= abs(s[name])
    assert w["S001"] == s["S001"]
    assert "S005" not in w


def test_t9_offsetting_names_that_still_need_a_solve_stay_finite() -> None:
    model = two_stock_world()
    mk = market(model.symbols, shortable={**dict.fromkeys(model.symbols, True), "S001": False})
    for gap in (1e-4, 1e-8):
        pods = [
            weight_pod("a", {"S000": 0.05 + gap, "S001": 0.05 - gap}),
            weight_pod("b", {"S000": -0.05, "S001": -0.05}),
        ]
        out = run(pods, model, mk=mk)
        assert out.report.status == OptimizerStatus.OPTIMAL
        total = 0.05 + gap - 0.05
        for name, value in out.target.weights.items():
            assert name == "S000" and 0 <= value <= total
        assert math.isfinite(out.report.ex_ante_vol)
    tiny = [weight_pod("a", {"S000": 0.05 + 1e-12}), weight_pod("b", {"S000": -0.05})]
    assert run(tiny, model).target.weights == {}


def test_l2_an_untouched_name_is_the_sum_exactly() -> None:
    """The netted book snaps to the pod sum, not to the current book."""
    model = two_stock_world()
    pod = weight_pod("a", {"S000": 0.2, "S001": 0.03}, budget=1.0)
    out = run([pod], model, config=cfg(max_single_long=0.1))
    assert out.target.weights["S001"] == 0.03


def test_l2_osqp_scales_inside_the_margin() -> None:
    model = two_stock_world()
    total = {"S000": 0.1, "S001": -0.06, "S002": 0.08}
    base = cfg()
    config = base.model_copy(
        update={
            "portfolio": base.portfolio.model_copy(
                update={
                    "optimizer": base.portfolio.optimizer.model_copy(update={"solvers": ("OSQP",)})
                }
            )
        }
    )
    cap = 0.5 * vol_of(model, total)
    netted = optimizer._net(total, {}, model, market(model.symbols), vol_cap=cap, config=config)
    assert netted.book is not None
    assert vol_of(model, netted.book) <= cap * (1 - 0.5 * M)


def test_l2_only_the_scaled_osqp_book_is_called_an_approximation() -> None:
    model = two_stock_world()
    half = {"S000": 0.1, "S001": -0.06, "S002": 0.08}
    t = math.sqrt(2) * vol_of(model, half)
    config = with_solvers(cfg(net_max=0.2, target_vol_annual=t), "OSQP")
    out = run([weight_pod("a", half), weight_pod("b", half)], model, config=config)
    assert any("approximation" in a for a in out.report.alerts)
    loose = run(
        [weight_pod("a", half), weight_pod("b", half)],
        model,
        config=with_solvers(cfg(), "OSQP"),
    )
    assert not any("approximation" in a for a in loose.report.alerts)


def test_two_view_pods_with_unequal_budgets_each_sit_at_their_own() -> None:
    """T-2, the level-1 part."""
    model = two_stock_world()
    pods = [
        view_pod("a", mu_of(1, STOCKS12), budget=0.6),
        view_pod("b", mu_of(2, STOCKS12), budget=0.2),
    ]
    out = run(pods, model, config=cfg(target_vol_annual=0.1))
    for name, budget in (("a", 0.6), ("b", 0.2)):
        sigma = math.sqrt(budget) * 0.1
        assert vol_of(model, out.report.pod_books[name]) == pytest.approx(sigma, rel=1e-5)
        assert out.report.pod_vol_budgets[name] == pytest.approx(sigma, abs=1e-15)


def test_a_kept_fund_reports_no_lambda() -> None:
    model = two_stock_world()
    mk = market(model.symbols, shortable=False)
    config = cfg(net_max=-0.05, target_vol_annual=0.02)
    out = run([view_pod("v", mu_of(1, STOCKS12))], model, mk=mk, config=config)
    assert out.report.status == OptimizerStatus.KEPT_BOOK
    assert out.report.pod_risk_aversion == {"v": 0.0}


# Task 8c: the fund cap is the fund target, and pods between proposals


def shipped(**over: Any) -> Any:
    """The shipped limits and config; `over` replaces limits."""
    base = AtlasConfig()
    return base.model_copy(update={"limits": base.limits.model_copy(update=over)})


def books_of(out: OptimizerResult) -> dict[str, dict[str, float]]:
    return {p: dict(b) for p, b in out.report.pod_targets.items()}


def test_s1_two_quiet_correlated_pods_are_left_alone_over_ten_calls() -> None:
    model = risk_model(20, seed=11)
    requests = {
        "a": {f"S{i:03d}": 0.01 for i in range(10)},
        "b": {f"S{i:03d}": 0.01 for i in range(10, 20)},
    }
    books = dict(requests)
    for _ in range(10):
        pods = [standing_pod(p, requests[p], book=books[p]) for p in ("a", "b")]
        out = run(pods, model, config=shipped())
        assert books_of(out) == books
        assert out.report.solver is None
        assert "vol" not in out.report.binding_constraints
        books = books_of(out)


def standing_and_trading() -> tuple[RiskModel, dict[str, float], dict[str, float]]:
    model = diagonal_model([1e-4] * 10)
    quiet = {f"S{i:03d}": 0.04 for i in range(5)}
    trading = {f"S{i:03d}": 0.05 for i in range(5, 10)}
    return model, quiet, trading


def test_net_max_shares_the_cut_the_same_way_on_every_call() -> None:
    model, quiet, trading = standing_and_trading()
    books: dict[str, dict[str, float]] = {"h": dict(quiet), "t": {}}
    for _ in range(10):
        pods = [
            standing_pod("h", quiet, book=books["h"]),
            weight_pod("t", trading, book=books["t"]),
        ]
        out = run(pods, model, config=cfg(net_max=0.30))
        assert books_of(out)["h"] == pytest.approx(dict.fromkeys(quiet, 0.0249999), abs=1e-7)
        assert books_of(out)["t"] == pytest.approx(dict.fromkeys(trading, 0.0349999), abs=1e-7)
        books = books_of(out)


def fixed_point_case(name: str) -> tuple[RiskModel, dict[str, float], dict[str, float], Any]:
    model = two_stock_world()
    cov = 252 * (model.x @ model.f @ model.x.T + np.diag(model.d))
    spy = model.symbols.index("SPY")
    beta = dict(zip(model.symbols, (cov[:, spy] / cov[spy, spy]).tolist(), strict=True))
    quiet = {"S000": 0.1, "S002": 0.08, "S004": 0.06}
    trading = {"S001": 0.1, "S003": 0.07, "S005": -0.02}
    both = {**quiet, **trading}
    mom = model.x[:, model.factors.index("momentum")]
    exposure = abs(sum(mom[model.symbols.index(s)] * v for s, v in both.items()))
    limits: dict[str, dict[str, float]] = {
        "net_max": {"net_max": 0.2},
        "net_min": {"net_min": -0.1},
        "beta": {"beta_max": 0.6 * sum(beta[s] * v for s, v in both.items())},
        "sector": {"max_sector_net": 0.1},
        "style": {"max_style_exposure_sigma": 0.5 * float(exposure)},
        "gross": {"max_gross": 0.25},
        "vol": {"target_vol_annual": 0.7 * vol_of(model, both)},
    }
    if name == "net_min":
        quiet = {k: -v for k, v in quiet.items()}
        trading = {k: -v for k, v in trading.items()}
    return model, quiet, trading, cfg(**limits[name])


@pytest.mark.parametrize("name", ["net_max", "net_min", "beta", "sector", "style", "gross", "vol"])
def test_repeating_a_call_moves_no_pod_target(name: str) -> None:
    model, quiet, trading, config = fixed_point_case(name)
    books: dict[str, dict[str, float]] = {"h": dict(quiet), "t": {}}
    history = []
    for _ in range(4):
        pods = [
            standing_pod("h", quiet, book=books["h"]),
            weight_pod("t", trading, book=books["t"]),
        ]
        out = run(pods, model, config=config)
        assert out.report.status == OptimizerStatus.OPTIMAL
        books = books_of(out)
        history.append(books)
    wanted = {**quiet, **trading}
    held = {s: v for book in history[0].values() for s, v in book.items()}
    assert any(abs(held.get(s, 0.0) - v) > 1e-3 for s, v in wanted.items())  # the limit bites
    for later in history[1:]:
        for pod, book in later.items():
            assert book == pytest.approx(history[0][pod], abs=1e-5)


@pytest.mark.parametrize("how", ["flat", "exit"])
def test_a_kept_book_remembers_what_the_pod_asked_for(how: str) -> None:
    model = two_stock_world()
    book = {"S000": 0.03, "S001": 0.02}
    if how == "flat":
        pod = held_pod("h", book, status="FLAT")
        asked: dict[str, float] = {}
    else:
        pod = weight_pod("h", {"S001": 0.02}, book=book, closed={"S000": "exit"})
        asked = {"S001": 0.02}
    other = held_pod("z", {"S005": 0.02}, budget=0.3)
    mk = market(model.symbols, shortable=False)
    out = run([pod, other], model, mk=mk, config=cfg(net_max=-0.05))
    assert out.report.status == OptimizerStatus.KEPT_BOOK
    assert out.report.pod_books["h"] == asked
    assert out.report.pod_targets["h"] == book
    later = run([standing_pod("h", out.report.pod_books["h"], book=book)], model)
    assert later.report.pod_targets["h"] == asked
    assert later.report.closed["not_proposed"] == (("S000", "S001") if how == "flat" else ("S000",))


@pytest.mark.parametrize(
    ("status", "asked", "held", "kw", "expected"),
    [
        ("STANDING", 0.02, 0.05, {"shrink_only": frozenset({"S000"})}, {"S000": 0.02}),
        ("STANDING", 0.02, 0.03, {"closed": {"S000": "exit"}}, {}),
        ("WEIGHTS", 0.05, 0.01, {"shrink_only": frozenset({"S000"})}, {"S000": 0.01}),
        ("STANDING", -0.02, 0.05, {"shrink_only": frozenset({"S000"})}, {}),
        ("STANDING", -0.05, -0.01, {"shrink_only": frozenset({"S000"})}, {"S000": -0.01}),
    ],
    ids=["standing_smaller", "standing_exited", "weights_no_growth", "no_flip", "short_no_growth"],
)
def test_shrink_only_and_closed_names_of_a_request(
    status: str, asked: float, held: float, kw: dict[str, Any], expected: dict[str, float]
) -> None:
    model = two_stock_world()
    pod = dataclasses.replace(
        standing_pod("h", {"S000": asked}, book={"S000": held}, **kw), status=PodStatus(status)
    )
    out = run([pod], model)
    assert out.report.pod_books["h"] == expected
    if held != 0.0 and not expected:
        reason = "exit" if "closed" in kw else "not_proposed"
        assert out.report.closed == {reason: ("S000",)}


def test_a_silent_pod_buys_nothing_when_room_is_freed_and_says_so() -> None:
    model, quiet, trading = standing_and_trading()
    held = dict.fromkeys(quiet, 0.025)
    pods = [held_pod("h", held), weight_pod("t", {}, book=trading)]
    out = run(pods, model, config=cfg(net_max=0.30))
    assert out.report.pod_targets["h"] == held
    assert any(a.startswith("pod h:") and "no usable request" in a for a in out.report.alerts)
    empty = run([held_pod("e", {})], model)
    assert empty.report.alerts == ()


def test_an_alert_of_the_builder_does_not_hide_that_the_pod_only_holds() -> None:
    model = two_stock_world()
    pod = held_pod("h", {"S000": 0.02}, alerts=("the standing request is too old",))
    assert run([pod], model).report.alerts == (
        "pod h: the standing request is too old",
        "pod h: no usable request today: the pod only holds",
    )


@pytest.mark.parametrize("scalar", [1.0, 0.25])
def test_a_standing_request_follows_the_regime_scalar(scalar: float) -> None:
    model = two_stock_world()
    request = {"S000": 0.3, "S001": -0.1}
    t = 2 * vol_of(model, request)  # sqrt(.25) t = the request's vol at scalar 1
    pod = standing_pod("h", request, book=request, budget=0.25)
    out = run([pod], model, scalar=scalar, config=cfg(target_vol_annual=t))
    assert out.report.pod_status["h"] == PodStatus.STANDING
    assert out.report.pod_books["h"] == pytest.approx(
        {s: scalar * v for s, v in request.items()}, rel=1e-9
    )
    if scalar < 1:
        assert "pod_vol:h" in out.report.binding_constraints


def test_a_standing_request_is_scaled_to_its_gross_cap_and_left_alone_inside_it() -> None:
    model = two_stock_world()
    request = {"S000": 0.3, "S001": -0.1}
    cut = run([standing_pod("h", request, mandate=PodMandate(max_gross=0.2))], model)
    assert cut.report.pod_books["h"] == pytest.approx({"S000": 0.15, "S001": -0.05}, rel=1e-12)
    assert "pod_gross:h" in cut.report.binding_constraints
    whole = run([standing_pod("h", request)], model)
    assert whole.report.pod_books["h"] == request
    assert whole.report.pod_status["h"] == PodStatus.STANDING


def test_a_turnover_cap_delays_a_build_and_does_not_limit_it() -> None:
    model, quiet, trading = standing_and_trading()
    books: dict[str, dict[str, float]] = {"h": {}, "t": {}}
    seen = []
    for _ in range(2):
        pods = [
            standing_pod("h", quiet, book=books["h"]),
            weight_pod("t", trading, book=books["t"]),
        ]
        out = run(pods, model, config=cfg(max_turnover=0.30))
        books = books_of(out)
        seen.append((sum(books["h"].values()), sum(books["t"].values())))
    assert seen[0] == pytest.approx((0.125, 0.175), abs=1e-5)
    assert seen[1] == pytest.approx((0.20, 0.25), abs=1e-5)


def test_a_held_name_the_request_leaves_out_is_closed_and_named() -> None:
    model = two_stock_world()
    out = run([standing_pod("h", {"S000": 0.03}, book={"S000": 0.03, "S001": 0.02})], model)
    assert out.report.pod_books["h"] == {"S000": 0.03}
    assert out.report.closed == {"not_proposed": ("S001",)}
    assert any("S001" in a and a.startswith("pod h:") for a in out.report.alerts)


def test_the_mandate_clips_a_standing_request() -> None:
    model = two_stock_world()
    pod = standing_pod(
        "h", {"S000": 0.1, "S001": -0.05, "S002": 0.02}, book={"S001": -0.05},
        mandate=PodMandate(max_gross=4, max_weight=0.04, short_allowed=False),
    )  # fmt: skip
    out = run([pod], model)
    assert out.report.pod_books["h"] == {"S000": 0.04, "S002": 0.02}
    assert out.report.closed == {"mandate_side": ("S001",)}
    assert any("S001" in a and "mandate" in a for a in out.report.alerts)


@pytest.mark.parametrize("over", [True, False], ids=["above_budget", "inside_budget"])
def test_a_failed_pods_book_is_scaled_into_its_caps_and_its_closings_applied(
    over: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = two_stock_world()
    kept = {"S000": 0.3, "S001": -0.2}
    book = {**kept, "S002": 0.05}
    vol = vol_of(model, kept)
    t = vol if over else 4 * vol
    original = optimizer._run_solver

    def fake(problem: cp.Problem, solver: str, **settings: Any) -> str:
        if structlog.contextvars.get_contextvars().get("pod") == "f":
            return "solver_error"
        return original(problem, solver, **settings)

    monkeypatch.setattr(optimizer, "_run_solver", fake)
    failed = view_pod("f", {"S000": 0.1}, book=book, budget=0.25, closed={"S002": "exit"})
    healthy = view_pod("g", {"S005": 0.1}, budget=0.25)
    out = run([failed, healthy], model, config=cfg(target_vol_annual=t))
    assert out.report.pod_status["f"] == PodStatus.KEPT_SOLVER_FAILED
    assert out.report.closed == {"exit": ("S002",)}
    assert ("pod_vol:f" in out.report.binding_constraints) is over
    scale = min(1.0, 0.5 * t / vol)
    assert (scale < 1) is over
    assert out.report.pod_books["f"] == pytest.approx(
        {s: scale * v for s, v in kept.items()}, rel=1e-12
    )
    assert vol_of(model, out.report.pod_books["g"]) == pytest.approx(0.5 * t, rel=1e-5)
    mine = [a for a in out.report.alerts if a.startswith("pod f:")]
    assert len(mine) == 1
    assert ("scaled" in mine[0]) is over


def test_a_failed_pod_is_scaled_to_its_gross_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    model = two_stock_world()
    monkeypatch.setattr(optimizer, "_run_solver", lambda problem, solver, **kw: "solver_error")
    book = {"S000": 0.3, "S001": -0.1}
    pod = view_pod("f", {"S000": 0.1}, book=book, mandate=PodMandate(max_gross=0.2))
    out = run([pod], model)
    assert out.report.pod_books["f"] == pytest.approx({"S000": 0.15, "S001": -0.05}, rel=1e-12)
    assert "pod_gross:f" in out.report.binding_constraints
    (mine,) = [a for a in out.report.alerts if a.startswith("pod f:")]
    assert "0.5" in mine


def test_a_standing_request_needs_weights_and_its_date_is_checked() -> None:
    model = two_stock_world()
    bad = dataclasses.replace(standing_pod("h", {}), weights=None)
    with pytest.raises(ValueError, match="weights"):
        run([bad], model)
    late = standing_pod("h", {"S000": 0.01}, proposal_as_of=AS_OF + timedelta(days=1))
    with pytest.raises(LookAheadError):
        run([late], model)


# Task 9: vol targeting accuracy (brief task 4; R8)


def fifty() -> tuple[RiskModel, dict[str, float]]:
    model = risk_model(50, seed=9)
    return model, mu_of(4, [f"S{i:03d}" for i in range(50)])


def shortfalls(out: OptimizerResult) -> list[str]:
    return [a for a in out.report.alerts if a.startswith("vol_shortfall")]


@pytest.mark.parametrize("scalar", [1.0, 0.5, 0.25])
def test_t9_one_pod_hits_the_target(scalar: float) -> None:
    model, mu = fifty()
    config = cfg(target_vol_annual=0.10)
    out = run([view_pod("a", mu, budget=1.0)], model, scalar=scalar, config=config)
    target = 0.10 * scalar
    assert out.report.fund_target_vol == pytest.approx(target, rel=1e-12)
    ratio = vol_of(model, out.target.weights) / target
    assert abs(ratio - 1) <= 0.005
    assert abs(ratio - 1) <= 1e-5
    assert shortfalls(out) == []


def two_pods(mu_b: dict[str, float], mu_a: dict[str, float], model: RiskModel) -> OptimizerResult:
    pods = [view_pod("a", mu_a), view_pod("b", mu_b)]
    return run(pods, model, config=cfg(target_vol_annual=0.10))


def test_t9_two_pods_with_the_same_views_are_scaled_to_the_target() -> None:
    model = two_stock_world()
    mu = mu_of(1, STOCKS12)
    out = two_pods(mu, mu, model)
    assert vol_of(model, out.target.weights) == pytest.approx(0.10, rel=1e-5)
    assert "vol" in out.report.binding_constraints
    assert shortfalls(out) == []


def test_t9_two_uncorrelated_pods_add_up_to_the_target() -> None:
    model = diagonal_model([1e-4] * 10)
    a = {f"S{i:03d}": 0.05 + 0.01 * i for i in range(5)}
    b = {f"S{i:03d}": -0.03 - 0.01 * i for i in range(5, 10)}  # short: the nets cancel
    out = two_pods(b, a, model)
    assert vol_of(model, out.target.weights) == pytest.approx(0.10, rel=1e-5)
    assert shortfalls(out) == []


def test_t9_pods_that_offset_leave_the_fund_short_of_the_target_and_say_so() -> None:
    model = two_stock_world()
    mu = mu_of(1, STOCKS12)
    out = two_pods({s: -v for s, v in mu.items() if s != "S000"}, mu, model)
    sigma = vol_of(model, out.target.weights)
    assert sigma < 0.10 * (1 - 0.005)
    (alert,) = shortfalls(out)
    assert f"{sigma:.4f}" in alert and "0.1000" in alert


def test_t9_one_idle_pod_leaves_its_share_unused_without_an_alert() -> None:
    model = two_stock_world()
    pods = [view_pod("a", mu_of(1, STOCKS12)), held_pod("b", {})]
    out = run(pods, model, config=cfg(target_vol_annual=0.10))
    assert vol_of(model, out.target.weights) == pytest.approx(0.10 * math.sqrt(0.5), rel=1e-5)
    assert shortfalls(out) == []
    assert "vol" not in out.report.binding_constraints


def test_t9_a_mixed_day_adds_up_to_the_hand_value() -> None:
    model = diagonal_model([1e-4] * 10)
    sigma_p = 0.10 * math.sqrt(0.5)
    name_vol = math.sqrt(252 * 1e-4)
    weight = 0.5 * sigma_p / name_vol  # one name at half the pod's vol budget
    view = view_pod("a", {f"S{i:03d}": (-1) ** i * (0.05 + 0.01 * i) for i in range(5)})
    out = run([view, weight_pod("w", {"S007": weight})], model, config=cfg(target_vol_annual=0.10))
    expected = sigma_p * math.sqrt(1 + 0.25)
    assert vol_of(model, out.target.weights) == pytest.approx(expected, rel=1e-5)
    assert shortfalls(out) == []


def test_t9_a_pod_whose_gross_binds_first_stays_below_and_is_not_scaled_up() -> None:
    model = two_stock_world()
    pod = view_pod("a", mu_of(1, STOCKS12), mandate=PodMandate(max_gross=0.2), budget=1.0)
    out = run([pod], model, config=cfg(target_vol_annual=0.10))
    assert vol_of(model, out.target.weights) < 0.10 * 0.9
    assert "pod_gross:a" in out.report.binding_constraints
    assert "vol" not in out.report.binding_constraints
    assert sum(map(abs, out.target.weights.values())) == pytest.approx(0.2, abs=1e-5)


def test_t9_a_kept_book_raises_no_shortfall() -> None:
    model = two_stock_world()
    mk = market(model.symbols, shortable=False)
    pods = [view_pod("a", mu_of(1, STOCKS12), budget=1.0, book={"S000": 0.001})]
    out = run(pods, model, mk=mk, config=cfg(net_max=-0.05, target_vol_annual=0.10))
    assert out.report.status == OptimizerStatus.KEPT_BOOK
    assert shortfalls(out) == []


# Task 8d: the review of Tasks 8b, 8c and 9


def alerts_with(out: OptimizerResult, *words: str) -> list[str]:
    return [a for a in out.report.alerts if all(word in a for word in words)]


def bars(*names: str) -> Any:
    model = two_stock_world()
    flags = {**dict.fromkeys(model.symbols, True), **dict.fromkeys(names, False)}
    return market(model.symbols, shortable=flags)


def unknowns(*names: str) -> Any:
    model = two_stock_world()
    return market(model.symbols, shortable={s: True for s in model.symbols if s not in names})


def test_b2_a_pod_that_covers_by_itself_gets_no_shortability_note() -> None:
    model = two_stock_world()
    exits = held_pod("h", {"S000": 0.03, "S001": -0.02}, closed={"S001": "exit"})
    left_out = weight_pod("h", {"S000": 0.03}, book={"S001": -0.02})
    flat = held_pod("h", {"S001": -0.02}, status="FLAT")
    for flags in (bars("S001"), unknowns("S001")):
        for pod, closed in (
            (exits, {"exit": ("S001",)}),
            (left_out, {"not_proposed": ("S001",)}),
            (flat, {"not_proposed": ("S001",)}),
        ):
            out = run([pod], model, mk=flags)
            assert out.report.closed == closed
            assert alerts_with(out, "shortab") == []


def test_b2_a_positive_view_on_a_held_short_covers_by_itself() -> None:
    model = two_stock_world()
    pod = view_pod("v", {"S001": 0.5}, book={"S001": -0.03})
    out = run([pod], model, mk=bars("S001"))
    assert alerts_with(out, "shortable") == []


def test_b2_a_forced_cover_is_recorded_when_the_fund_nets_to_nothing() -> None:
    model = two_stock_world()
    pods = [
        standing_pod("a", {"S000": 0.01, "S001": -0.02}, book={"S001": -0.02}),
        held_pod("b", {"S001": 0.02}, closed={"S001": "exit"}),
    ]
    for flags in (bars("S001"), unknowns("S001")):
        out = run(pods, model, mk=flags)
        assert out.report.pod_targets["a"].get("S001", 0.0) == 0.0
        assert out.report.closed["not_shortable"] == ("S001",)
        (mine,) = alerts_with(out, "pod a:", "S001")
        assert "covered" in mine


def test_b2_a_held_pods_unknown_short_that_netting_covers_is_recorded() -> None:
    model = two_stock_world()
    pods = [
        held_pod("a", {"S000": 0.01, "S001": -0.02}),
        held_pod("b", {"S001": 0.02}, closed={"S001": "exit"}),
    ]
    out = run(pods, model, mk=unknowns("S001"))
    assert out.report.closed["not_shortable"] == ("S001",)
    (mine,) = alerts_with(out, "pod a:", "S001")
    assert "covered" in mine and "unknown" in mine


def test_b2_one_pods_view_does_not_hide_another_pods_covered_short() -> None:
    model = two_stock_world()
    pods = [
        view_pod("a", {"S001": -0.3, "S002": 0.1}),
        weight_pod("b", {"S000": 0.02, "S001": -0.02}, book={"S001": -0.02}),
    ]
    out = run(pods, model, mk=bars("S001"))
    assert alerts_with(out, "pod a:", "no short is opened", "S001")
    assert alerts_with(out, "pod b:", "covered", "S001")


def test_b2_a_mandate_alert_does_not_hide_a_shortability_alert() -> None:
    model = two_stock_world()
    pods = [
        standing_pod(
            "h", {"S001": -0.01, "S002": 0.01}, book={"S002": 0.01},
            mandate=PodMandate(max_gross=4, short_allowed=False),
        ),
        weight_pod("w", {"S000": 0.03, "S001": -0.02}),
    ]  # fmt: skip
    for flags in (bars("S001"), unknowns("S001")):
        out = run(pods, model, mk=flags)
        assert alerts_with(out, "pod h:", "mandate", "S001")
        assert alerts_with(out, "pod w:", "S001", "short")


def test_b2_one_alert_per_pod_and_cause_lists_the_names() -> None:
    model = two_stock_world()
    book = {"S001": -0.02, "S002": -0.02, "S003": -0.01}
    out = run([held_pod("h", book)], model, mk=bars("S001", "S002"))
    (covered,) = alerts_with(out, "not shortable")
    assert covered == "pod h: not shortable, the held short is covered: S001, S002"


@pytest.mark.parametrize("flags", [bars, unknowns], ids=["barred", "unknown"])
def test_b2_a_held_pod_says_a_short_once(flags: Callable[..., Any]) -> None:
    model = two_stock_world()
    pod = held_pod("h", {"S001": -0.02}, status="HELD_STALE_WEIGHTS")
    assert len(alerts_with(run([pod], model, mk=flags("S001")), "S001")) == 1


def test_b2_a_long_sold_by_one_pod_is_no_forced_cover() -> None:
    model = two_stock_world()
    pods = [
        held_pod("a", {"S001": 0.02}, status="FLAT"),
        weight_pod("b", {"S001": -0.02}),
    ]
    assert run(pods, model, mk=bars("S001")).report.closed == {"not_proposed": ("S001",)}
    turned = weight_pod("a", {"S001": 0.02}, book={"S001": -0.02})
    out = run([turned], model, mk=bars("S001"))
    assert out.report.closed == {} and out.target.weights == {"S001": 0.02}


@pytest.mark.parametrize("status", ["WEIGHTS", "STANDING"])
@pytest.mark.parametrize("asked", [0.0, -0.02], ids=["zero", "other_side"])
def test_b3_a_held_name_that_ends_at_zero_is_not_proposed(status: str, asked: float) -> None:
    model = two_stock_world()
    pod = dataclasses.replace(
        standing_pod(
            "h", {"S000": asked, "S001": 0.02}, book={"S000": 0.02},
            shrink_only=frozenset({"S000"}),
        ),
        status=PodStatus(status),
    )  # fmt: skip
    out = run([pod], model)
    assert out.report.closed == {"not_proposed": ("S000",)}
    kept = run([pod], model, mk=market(model.symbols, shortable=False), config=cfg(net_max=-0.05))
    assert kept.report.status == OptimizerStatus.KEPT_BOOK
    assert "pod h: not_proposed S000" in kept.report.alerts[-1]


@pytest.mark.parametrize("budget", [0.0, 1e-10])
def test_b4_a_silent_pod_with_no_budget_does_not_say_it_holds(budget: float) -> None:
    model = two_stock_world()
    out = run([held_pod("h", {"S000": 0.03}, budget=budget)], model)
    assert out.report.closed == {"zero_budget": ("S000",)}
    assert out.report.alerts == ()


@pytest.mark.parametrize("status", ["OPTIMIZED", "WEIGHTS", "STANDING", "FLAT"])
def test_b5_a_request_without_a_date_raises_before_any_solve(
    status: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = two_stock_world()
    no_solve(monkeypatch)
    pod = dataclasses.replace(
        view_pod("a", {"S000": 0.1}), status=PodStatus(status), weights={}, proposal_as_of=None
    )
    with pytest.raises(ValueError, match="proposal_as_of"):
        run([pod], model)


@pytest.mark.parametrize("status", ["HELD_NO_PROPOSAL", "view"])
def test_b6_the_borrow_fee_never_argues_for_covering_a_shrink_only_short(status: str) -> None:
    model = two_stock_world()
    base = shipped()
    costs = base.backtest.costs.model_copy(update={"half_spread_bps": 1.0})
    config = base.model_copy(update={"backtest": base.backtest.model_copy(update={"costs": costs})})
    book = {f"S{i:03d}": (0.03 if i < 6 else -0.029) for i in range(12)}
    if status == "view":
        pod = view_pod("v", {"S000": 0.0}, book=book, shrink_only=frozenset(book) - {"S000"})
    else:
        pod = held_pod("v", book)
    out = run([pod], model, config=config)
    shorts = {s: v for s, v in book.items() if v < 0}
    assert {s: v for s, v in out.report.pod_books["v"].items() if v < 0} == shorts


def test_b7_the_two_pod_shortfall_names_the_fund_limits_or_says_none() -> None:
    model = two_stock_world()
    mu = mu_of(1, STOCKS12)
    pods = [view_pod("a", mu), view_pod("b", {s: -v for s, v in mu.items() if s != "S000"})]
    (alert,) = shortfalls(run(pods, model, config=cfg(target_vol_annual=0.10)))
    assert alert.endswith("; no fund limit binds")
    (cut,) = shortfalls(run(pods, model, config=cfg(target_vol_annual=0.10, max_gross=0.02)))
    assert "; fund limits binding: gross" in cut


# Tests only: P-1, the fund cap at lower scalars


@pytest.mark.parametrize("scalar", [1.0, 0.5, 0.25])
@pytest.mark.parametrize("share", [0.5, 0.3], ids=["budgets_1", "budgets_0.6"])
def test_p1_the_fund_is_held_to_the_scaled_target(scalar: float, share: float) -> None:
    model = two_stock_world()
    mu = mu_of(1, STOCKS12)
    pods = [view_pod("a", mu, budget=share), view_pod("b", mu, budget=share)]
    out = run(pods, model, scalar=scalar, config=cfg(target_vol_annual=0.10))
    pods_alone = math.sqrt(share) * 0.10 * scalar * 2
    expected = min(0.10 * scalar, pods_alone)
    assert vol_of(model, out.target.weights) == pytest.approx(expected, rel=1e-5)
    assert ("vol" in out.report.binding_constraints) is (pods_alone > 0.10 * scalar)


def test_p1_the_shortfall_and_the_kept_alert_use_the_scaled_target() -> None:
    model = two_stock_world()
    mu = mu_of(1, STOCKS12)
    pods = [view_pod("a", mu), view_pod("b", {s: -v for s, v in mu.items() if s != "S000"})]
    (alert,) = shortfalls(run(pods, model, scalar=0.5, config=cfg(target_vol_annual=0.10)))
    assert "the target 0.0500" in alert
    vol = vol_of(model, {"S000": 0.3})
    out = run(
        [held_pod("a", {"S000": 0.3})], model, scalar=0.25,
        mk=market(model.symbols, shortable=False),
        config=cfg(net_max=-0.05, target_vol_annual=2 * vol),
    )  # fmt: skip
    assert f"is above the fund target {0.5 * vol:.4f}" in out.report.alerts[-1]


# P-3: the mandate clip and the order of the steps


def test_p3_the_mandate_clips_shorts_bars_longs_and_comes_before_the_scale() -> None:
    model = two_stock_world()
    short = standing_pod("h", {"S000": -0.1}, mandate=PodMandate(max_gross=4, max_weight=0.04))
    assert run([short], model).report.pod_books["h"] == {"S000": -0.04}
    no_long = standing_pod(
        "h", {"S000": 0.1, "S001": -0.03}, mandate=PodMandate(max_gross=4, long_allowed=False)
    )
    assert run([no_long], model).report.pod_books["h"] == {"S001": -0.03}
    both = standing_pod(
        "h", {"S000": 0.5, "S001": 0.1}, mandate=PodMandate(max_gross=0.2, max_weight=0.1)
    )
    assert run([both], model).report.pod_books["h"] == pytest.approx(
        {"S000": 0.1, "S001": 0.1}, rel=1e-12
    )


# P-7 to P-13


def test_p7_a_kept_day_reports_the_level_1_vols_and_no_false_warning() -> None:
    model = two_stock_world()
    mk = market(model.symbols, shortable=False)
    pods = [
        held_pod("f", {"S000": 0.03}, status="FLAT"),
        weight_pod("g", {"S001": 0.01}, book={"S001": 0.02}),
    ]
    config = cfg(net_max=-0.05)
    out = run(pods, model, mk=mk, config=config)
    assert out.report.status == OptimizerStatus.KEPT_BOOK
    assert out.report.pod_vols == pytest.approx(
        {"f": 0.0, "g": vol_of(model, {"S001": 0.01})}, abs=1e-12
    )
    assert "above" not in out.report.alerts[-1]
    lost = run([held_pod("a", {"S000": 0.01, "ZZZ": 0.01})], model, mk=mk, config=config)
    assert "unmodelled ZZZ" in lost.report.alerts[-1]


@pytest.mark.parametrize(
    ("mu", "mandate", "unknown", "word"),
    [
        ({"S000": -0.2, "S001": 0.1}, PodMandate(max_gross=4), True, "unknown"),
        (
            {"S000": 0.2, "S001": -0.1},
            PodMandate(max_gross=4, long_allowed=False),
            False,
            "mandate",
        ),
        (
            {"S000": -0.2, "S001": 0.1},
            PodMandate(max_gross=4, short_allowed=False),
            False,
            "mandate",
        ),
    ],
    ids=["unknown_wanted_short", "barred_wanted_long", "barred_wanted_short"],
)
def test_p8_a_view_that_wants_a_barred_or_unknown_side_is_alerted(
    mu: dict[str, float], mandate: PodMandate, unknown: bool, word: str
) -> None:
    model = two_stock_world()
    mk = unknowns("S000") if unknown else None
    out = run([view_pod("v", mu, mandate=mandate)], model, mk=mk)
    assert alerts_with(out, "pod v:", "S000", word)


def test_p8_a_closing_keeps_its_own_reason() -> None:
    model = two_stock_world()
    sold_long = view_pod("v", {"S001": -0.5}, book={"S001": 0.03})
    out = run([sold_long], model, mk=bars("S001"))
    assert "S001" not in out.report.pod_books["v"] and out.report.closed == {}
    covered = view_pod(
        "v", {"S001": 0.5}, book={"S001": -0.03},
        mandate=PodMandate(max_gross=4, long_allowed=False),
    )  # fmt: skip
    out = run([covered], model)
    assert "S001" not in out.report.pod_books["v"] and out.report.closed == {}


def test_p9_level_2_holds_a_name_with_unusable_adv_to_shrinking() -> None:
    model = two_stock_world()
    adv = {**dict.fromkeys(model.symbols, 1e12), "S000": math.nan}
    pod = weight_pod("w", {"S000": 0.05, "S001": -0.01}, book={"S000": 0.01})
    out = run([pod], model, mk=market(model.symbols, adv=adv))
    assert out.target.weights["S000"] == pytest.approx(0.01, abs=1e-6)


def test_p10_a_fallback_at_level_1_is_no_alert(monkeypatch: pytest.MonkeyPatch) -> None:
    model = two_stock_world()
    original = optimizer._run_solver

    def fake(problem: cp.Problem, solver: str, **settings: Any) -> str:
        return "solver_error" if solver == "CLARABEL" else original(problem, solver, **settings)

    monkeypatch.setattr(optimizer, "_run_solver", fake)
    out = run([view_pod("a", mu_of(1, STOCKS12))], model, config=cfg(target_vol_annual=0.1))
    assert out.report.solver_attempts[:1] == ("a:CLARABEL:solver_error",)
    assert out.report.pod_status["a"] == PodStatus.OPTIMIZED and out.report.alerts == ()


def test_p13_shortfall_is_logged_and_its_tolerance_is_the_configs() -> None:
    model = two_stock_world()
    with capture_logs() as logs:
        out = run(
            [weight_pod("a", {"S000": 0.5}), weight_pod("b", {"S000": -0.45})],
            model, config=cfg(target_vol_annual=0.1),
        )  # fmt: skip
    assert shortfalls(out)
    assert any("vol_shortfall" in r["message"] for r in logs if r["event"] == "optimizer.alert")
    mu = mu_of(1, STOCKS12)
    base = cfg(target_vol_annual=0.1)
    loose_tol = base.portfolio.optimizer.model_copy(update={"vol_tolerance": 0.97})
    portfolio = base.portfolio.model_copy(update={"optimizer": loose_tol})
    pods = [view_pod("a", mu), view_pod("b", {s: -v for s, v in mu.items() if s != "S000"})]
    assert shortfalls(run(pods, model, config=base))
    assert not shortfalls(run(pods, model, config=base.model_copy(update={"portfolio": portfolio})))


def test_p13_a_failed_pod_with_nothing_still_says_so(monkeypatch: pytest.MonkeyPatch) -> None:
    model = two_stock_world()
    monkeypatch.setattr(optimizer, "_run_solver", lambda p, s, **k: "solver_error")
    out = run([view_pod("a", mu_of(1, STOCKS12))], model)
    assert alerts_with(out, "pod a", "every solver failed")


def test_p13_any_scaling_of_osqps_book_is_called_an_approximation() -> None:
    model = two_stock_world()
    half = {"S000": 0.1, "S001": -0.06, "S002": 0.08}
    plain = run(
        [weight_pod("a", half), weight_pod("b", half)], model,
        config=with_solvers(cfg(net_max=0.2), "OSQP"),
    )  # fmt: skip
    assert not alerts_with(plain, "approximation")
    t = 0.998 * vol_of(model, plain.target.weights)  # a cut of 0.2%
    out = run(
        [weight_pod("a", half), weight_pod("b", half)], model,
        config=with_solvers(cfg(net_max=0.2, target_vol_annual=t), "OSQP"),
    )  # fmt: skip
    assert out.report.solver == "OSQP" and alerts_with(out, "approximation")


def test_p13_an_exit_of_a_zero_budget_pod_stays_an_exit() -> None:
    model = two_stock_world()
    pod = held_pod("a", {"S000": 0.01, "S001": 0.01}, budget=0.0, closed={"S000": "exit"})
    assert run([pod], model).report.closed == {"exit": ("S000",), "zero_budget": ("S001",)}


def test_p13_every_uncovered_held_name_is_alerted() -> None:
    model = two_stock_world()
    book = {"S000": 0.03, "S001": 0.02, "S002": 0.02}
    out = run([standing_pod("h", {"S000": 0.03}, book=book)], model)
    assert alerts_with(out, "S001") and alerts_with(out, "S002")


def test_p13_a_missing_benchmark_is_not_an_error_with_nothing_held() -> None:
    model = two_stock_world()
    nospy = dataclasses.replace(model, symbols=(*model.symbols[:-1], "QQQ"), etfs=("QQQ",))
    assert run([held_pod("h", {})], nospy).report.status == OptimizerStatus.OPTIMAL


@pytest.mark.parametrize("kind", ["weight", "held"])
def test_p05_a_missing_benchmark_raises_before_any_solve(
    kind: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    model = two_stock_world()
    nospy = dataclasses.replace(model, symbols=(*model.symbols[:-1], "QQQ"), etfs=("QQQ",))
    no_solve(monkeypatch)
    pod = weight_pod("w", {"S000": 0.01}) if kind == "weight" else held_pod("h", {"S000": 0.01})
    with pytest.raises(DataError):
        run([pod], nospy)


def test_p13_unmodelled_names_give_held_and_wanted_and_a_pod_just_under_its_cap() -> None:
    model = two_stock_world()
    out = run([weight_pod("w", {"ZZZ": 0.02}, book={"ZZZ": 0.01})], model)
    assert alerts_with(out, "ZZZ (held 0.01, wanted 0.02)")
    near = weight_pod("w", {"S000": 0.1995}, mandate=PodMandate(max_gross=0.2))
    assert "pod_gross:w" not in run([near], model).report.binding_constraints


def test_p13_untouched_targets_are_the_books_exactly() -> None:
    rng = np.random.default_rng(0)
    for _ in range(300):
        a, b, c = rng.uniform(0.01, 0.1, 3).tolist()
        books = {"a": {"X": a}, "b": {"X": b}, "c": {"X": -c}}
        total = {"X": math.fsum([a, b, -c])}
        assert optimizer._attribute(books, total, total) == books


def test_p03_an_unknown_short_cuts_the_netting_box_and_does_not_replace_it() -> None:
    model = two_stock_world()
    s = {"S000": 0.10, "S001": -0.02, "S002": 0.08}
    cov = 252 * (model.x @ model.f @ model.x.T + np.diag(model.d))
    spy = model.symbols.index("SPY")
    beta = sum(cov[model.symbols.index(n), spy] / cov[spy, spy] * v for n, v in s.items())
    pod = weight_pod("a", s, budget=1.0, book={"S001": -0.05})
    out = run([pod], model, mk=unknowns("S001"), config=cfg(beta_max=0.3 * float(beta)))
    assert out.report.status == OptimizerStatus.OPTIMAL and out.report.solver == "CLARABEL"
    assert out.target.weights["S001"] == -0.02


def test_p13_a_name_asked_at_zero_is_not_proposed() -> None:
    model = two_stock_world()
    out = run([weight_pod("w", {"S000": 0.0, "S002": 0.01}, book={"S000": 0.03})], model)
    assert out.report.closed == {"not_proposed": ("S000",)}


def test_p55_a_shortfall_is_judged_against_the_target_not_the_pods_sum() -> None:
    """The pods' own vols add up to 0.996 t and the fund's vol is 0.993 t."""
    model = pair_model()
    pods = [
        weight_pod("a", {"S000": 0.0996 / 0.2}, budget=0.995),
        weight_pod("b", {"S001": -0.000336 / 0.2}, budget=0.005),
    ]
    out = run(pods, model, config=cfg(target_vol_annual=0.10))
    pods_sum = math.sqrt(sum(v**2 for v in out.report.pod_vols.values()))
    vol = vol_of(model, out.target.weights)
    assert 0.0995 < pods_sum < 0.10 and 0.995 * pods_sum < vol < 0.0995
    assert shortfalls(out)


def test_p14_a_closed_name_raises_no_shortability_alert_for_its_view() -> None:
    model = two_stock_world()
    pod = view_pod("v", {"S000": -0.2, "S001": 0.1}, book={"S000": 0.02}, closed={"S000": "exit"})
    assert alerts_with(run([pod], model, mk=bars("S000")), "shortable") == []


def test_p25_a_silent_pod_that_holds_only_an_unmodelled_name_says_so() -> None:
    model = two_stock_world()
    out = run([held_pod("h", {"ZZZ": 0.01})], model)
    assert alerts_with(out, "pod h:", "no usable request")


def test_b2_a_short_flipped_into_a_long_hedge_is_no_closing() -> None:
    model = pair_model()
    pod = view_pod("v", {"S000": -0.3, "S001": 0.0}, book={"S001": -0.02})
    flags = market(model.symbols, shortable={"S000": True, "S001": False})
    out = run([pod], model, mk=flags, config=cfg(target_vol_annual=0.04))
    assert out.target.weights["S001"] > 0.01  # bought to hedge the short in S000
    assert "not_shortable" not in out.report.closed


def test_b2_a_short_crossed_inside_the_fund_needs_no_note() -> None:
    model = two_stock_world()
    pods = [
        weight_pod("a", {"S001": -0.01}, book={"S001": -0.01}),
        weight_pod("b", {"S001": 0.03}, book={"S001": 0.03}),
    ]
    out = run(pods, model, mk=bars("S001"))
    assert out.report.pod_targets["a"] == {"S001": -0.01}
    assert alerts_with(out, "shortable") == [] and out.report.closed == {}


def test_b2_a_stale_view_on_a_shrink_only_name_does_not_cover_by_itself() -> None:
    model = two_stock_world()
    pod = view_pod(
        "v", {"S001": 0.5, "S000": 0.1}, book={"S001": -0.03}, shrink_only=frozenset({"S001"})
    )
    out = run([pod], model, mk=bars("S001"))
    assert out.report.closed == {"not_shortable": ("S001",)}
    assert alerts_with(out, "pod v:", "covered", "S001")


def test_p14_a_closed_name_raises_no_mandate_alert_for_its_view() -> None:
    model = two_stock_world()
    pod = view_pod(
        "v", {"S000": -0.2, "S001": 0.1}, book={"S000": 0.02}, closed={"S000": "exit"},
        mandate=PodMandate(max_gross=4, short_allowed=False),
    )  # fmt: skip
    assert alerts_with(run([pod], model), "mandate") == []


# Task 10: infeasibility and the relaxation order (brief task 5; R10)


def with_order(config: Any, *order: str) -> Any:
    optimizer_config = config.portfolio.optimizer.model_copy(update={"relaxation_order": order})
    portfolio = config.portfolio.model_copy(update={"optimizer": optimizer_config})
    return config.model_copy(update={"portfolio": portfolio})


def relaxed_of(out: OptimizerResult) -> dict[str, float]:
    return {r.constraint: r.relaxed_to for r in out.report.relaxations}


def approx_from(value: float) -> Any:
    """`x` in `[value, value + 1e-5]` (plan Task 10)."""
    return pytest.approx(value + 5e-6, abs=5e-6)


def oracle_of(model: RiskModel, limits: Any, mk: Any, w0: Mapping[str, float]) -> Oracle:
    return Oracle(
        model,
        mk.nav,
        mk.adv_usd.to_dict(),
        mk.shortable.to_dict(),
        limits,
        labels=sector_labels(len(model.symbols) - 1),
        w0=w0,
    )


def check_relaxed(
    out: OptimizerResult,
    model: RiskModel,
    limits: Any,
    mk: Any,
    w0: Mapping[str, float],
    expected: Mapping[str, float],
) -> None:
    """`RELAXED` with exactly `expected` relaxations, and the oracle clean at those values."""
    assert out.report.status == OptimizerStatus.RELAXED, out.report.alerts
    found = relaxed_of(out)
    assert found == {name: approx_from(value) for name, value in expected.items()}
    for entry in out.report.relaxations:
        assert entry.limit == (
            limits.max_turnover
            if entry.constraint == "turnover"
            else limits.max_style_exposure_sigma
        )
        assert entry.constraint not in out.report.binding_constraints
    truth = oracle_of(model, limits, mk, w0)
    assert truth.breaches(dict(out.target.weights), relaxed=found) == {}


def big_book(seed: int, n: int = 120, gross: float = 2.5) -> dict[str, float]:
    """A long-short book of `n` names (alternating signs) of the given gross."""
    sizes = np.random.default_rng(seed).uniform(0.5, 1.5, n)
    sizes *= gross / sizes.sum()
    return {f"S{i:03d}": float(v) * (1 if i % 2 == 0 else -1) for i, v in enumerate(sizes)}


def turnover_only(seed: int, cap: float = 0.1) -> tuple[RiskModel, Any, dict[str, float]]:
    """(a): a held book of gross 2.5 under `max_gross` 2.0: it must trade 0.5."""
    model = risk_model(120, seed=11)
    return model, loose_limits(max_gross=2.0, max_turnover=cap), big_book(seed)


def held_run(
    model: RiskModel, limits: Any, book: Mapping[str, float], *order: str
) -> OptimizerResult:
    config = config_with(limits)
    if order:
        config = with_order(config, *order)
    return run([held_pod("h", book, budget=1.0)], model, config=config)


@pytest.mark.parametrize("seed", range(20))
def test_t10a_a_book_that_cannot_be_cut_within_the_turnover_cap(seed: int) -> None:
    model, limits, book = turnover_only(seed)
    mk = market(model.symbols)
    out = held_run(model, limits, book)
    check_relaxed(out, model, limits, mk, book, {"turnover": 0.5})
    assert oracle_of(model, limits, mk, book).gross(dict(out.target.weights)) <= 2.0 + 1e-9
    assert vol_of(model, out.target.weights) < 0.5  # the vol cap (0.99) plays no part


def styled_model(momentum_of: float = 1.0, value_of: Sequence[float] = ()) -> RiskModel:
    """12 stocks and SPY whose momentum is `momentum_of` (SPY 0) and value `value_of`."""
    drawn = two_stock_world()
    x = drawn.x.copy()
    m, v = drawn.factors.index("momentum"), drawn.factors.index("value")
    x[:, [m, v]] = 0.0
    x[:12, m] = momentum_of
    x[: len(value_of), v] = value_of
    return dataclasses.replace(drawn, x=x)


def long_book(n: int, size: float) -> dict[str, float]:
    return {f"S{i:03d}": size for i in range(n)}


@pytest.mark.parametrize(
    ("turnover_cap", "expected"),
    [(1.0, {"style:momentum": 0.3}), (0.1, {"style:momentum": 0.3, "turnover": 0.3})],
    ids=["b_style_only", "c_both"],
)
def test_t10bc_a_style_the_net_floor_forces(
    turnover_cap: float, expected: Mapping[str, float]
) -> None:
    model = styled_model()
    limits = loose_limits(net_min=0.3, max_style_exposure_sigma=0.1, max_turnover=turnover_cap)
    out = run([weight_pod("a", long_book(6, 0.1), budget=1.0)], model, config=config_with(limits))
    check_relaxed(out, model, limits, market(model.symbols), {}, expected)


@pytest.mark.parametrize(
    ("order", "expected"),
    [
        (("turnover", "style"), {"turnover": 0.4}),
        (("style", "turnover"), {"style:momentum": 0.8}),
    ],
    ids=["turnover_first", "style_first"],
)
def test_t10d_the_order_decides_what_is_given_up(
    order: tuple[str, ...], expected: Mapping[str, float]
) -> None:
    model = styled_model()
    limits = loose_limits(max_style_exposure_sigma=0.5, max_turnover=0.1)
    book = long_book(9, 0.1)
    out = held_run(model, limits, book, *order)
    check_relaxed(out, model, limits, market(model.symbols), book, expected)


def test_t10e_each_style_has_its_own_slack() -> None:
    model = styled_model(value_of=[1.0] * 4)
    limits = loose_limits(net_min=0.3, max_style_exposure_sigma=0.1)
    weights = long_book(12, 0.05)
    mk = market(model.symbols)
    truth = oracle_of(model, limits, mk, {})
    assert truth.style(weights)["value"] == pytest.approx(0.2)  # value is over its cap in s
    out = run([weight_pod("a", weights, budget=1.0)], model, config=config_with(limits))
    check_relaxed(out, model, limits, mk, {}, {"style:momentum": 0.3})
    assert abs(truth.style(dict(out.target.weights))["value"]) <= 0.1 + 1e-9


def test_t10f_a_barely_infeasible_turnover_cap_is_recorded() -> None:
    model, limits, book = turnover_only(1, cap=0.5 - 5e-8)
    out = held_run(model, limits, book)
    check_relaxed(out, model, limits, market(model.symbols), book, {"turnover": 0.5})
    loose = loose_limits(max_gross=2.0, max_turnover=0.501)
    above = held_run(model, loose, book)
    assert above.report.status == OptimizerStatus.OPTIMAL
    assert above.report.relaxations == ()


@pytest.mark.parametrize("order", [(), ("style",)], ids=["nothing", "style_only"])
def test_t10h_a_limit_left_out_of_the_order_is_never_relaxed(order: tuple[str, ...]) -> None:
    model, limits, book = turnover_only(1)
    config = with_order(config_with(limits), *order)
    out = run([held_pod("h", book, budget=1.0)], model, config=config)
    assert out.report.status == OptimizerStatus.KEPT_BOOK
    assert out.report.relaxations == ()
    assert dict(out.target.weights) == book


def test_t10g_the_kept_book_of_a_hard_infeasible_fund_names_the_exits() -> None:
    model = two_stock_world()
    mk = market(model.symbols, shortable=False)
    out = run(infeasible_pods(), model, mk=mk, config=cfg(net_max=-0.05))
    check_kept(out)
    assert "exits not applied: pod a: S000" in out.report.alerts[-1]


def phase1_solve(problem: cp.Problem) -> bool:
    """A phase-1 problem has slacks beside the weights."""
    return len(problem.variables()) > 1


def fail_when(
    monkeypatch: pytest.MonkeyPatch, fails: Callable[[cp.Problem, int], bool]
) -> list[tuple[bool, str]]:
    """`solver_error` for the solves `fails(problem, phase-1 solves so far)` picks; returns
    `(is phase 1, solver)` per call."""
    called: list[tuple[bool, str]] = []
    original = optimizer._run_solver

    def fake(problem: cp.Problem, solver: str, **settings: Any) -> str:
        before = sum(one for one, _ in called)
        called.append((phase1_solve(problem), solver))
        if fails(problem, before):
            return "solver_error"
        return original(problem, solver, **settings)

    monkeypatch.setattr(optimizer, "_run_solver", fake)
    return called


@pytest.mark.parametrize(
    "fails",
    [
        lambda problem, before: phase1_solve(problem),  # every phase-1 solve
        lambda problem, before: phase1_solve(problem) and before >= 1,  # the sum of slacks
    ],
    ids=["phase1", "sum_of_slacks"],
)
def test_t10i_a_solver_failure_anywhere_keeps_the_book(
    monkeypatch: pytest.MonkeyPatch, fails: Callable[[cp.Problem, int], bool]
) -> None:
    """(The main solve failing no longer keeps the book: Task 11b, phase 1's own book.)"""
    model = styled_model(value_of=[1.0] * 4)
    limits = loose_limits(net_min=0.3, max_style_exposure_sigma=0.1)
    called = fail_when(monkeypatch, fails)
    out = run([weight_pod("a", long_book(12, 0.05), budget=1.0)], model, config=config_with(limits))
    assert out.report.status == OptimizerStatus.KEPT_BOOK
    assert out.report.relaxations == () and dict(out.target.weights) == {}
    assert "every solver failed" in out.report.alerts[-1]
    assert [solver for one, solver in called if one and solver == "OSQP"] == []
    assert any(one for one, _ in called)


def test_t10i_the_attempts_name_the_phase_1_problem(monkeypatch: pytest.MonkeyPatch) -> None:
    model = styled_model(value_of=[1.0] * 4)
    limits = loose_limits(net_min=0.3, max_style_exposure_sigma=0.1, max_turnover=0.1)
    out = run([weight_pod("a", long_book(12, 0.05), budget=1.0)], model, config=config_with(limits))
    assert out.report.solver_attempts == (
        "fund:CLARABEL:infeasible",
        "fund:style:CLARABEL:optimal",
        "fund:style:CLARABEL:optimal",
        "fund:turnover:CLARABEL:optimal",
        "fund:CLARABEL:optimal",
    )


@pytest.mark.parametrize("damage", [9.0, math.nan], ids=["hard_breach", "not_finite"])
def test_t10i_a_phase_1_answer_is_post_checked(
    monkeypatch: pytest.MonkeyPatch, damage: float
) -> None:
    model, limits, book = turnover_only(1)
    iterations = spy_iterations(monkeypatch)
    original = optimizer._run_solver

    def fake(problem: cp.Problem, solver: str, **settings: Any) -> str:
        status = original(problem, solver, **settings)
        if phase1_solve(problem):
            for variable in problem.variables():
                variable.save_value(np.full(variable.shape, damage))
        return status

    monkeypatch.setattr(optimizer, "_run_solver", fake)
    out = held_run(model, limits, book, "turnover")
    assert out.report.status == OptimizerStatus.KEPT_BOOK
    expected = "post_check_failed" if damage == 9.0 else "non_finite"
    assert f"fund:turnover:CLARABEL:{expected}" in out.report.solver_attempts
    assert f"fund:turnover:SCS:{expected}" in out.report.solver_attempts
    assert max(iterations) < 20_000


def test_t10_without_a_conic_solver_nothing_is_relaxed_and_the_alert_says_so() -> None:
    model, limits, book = turnover_only(1)
    config = with_solvers(config_with(limits), "OSQP")
    out = run([held_pod("h", book, budget=1.0)], model, config=config)
    assert out.report.status == OptimizerStatus.KEPT_BOOK
    assert "no conic solver is configured" in out.report.alerts[-1]


def test_t10_a_kept_book_with_a_conic_solver_does_not_say_there_is_none() -> None:
    model = two_stock_world()
    mk = market(model.symbols, shortable=False)
    out = run(infeasible_pods(), model, mk=mk, config=cfg(net_max=-0.05))
    assert "conic" not in out.report.alerts[-1]


def random_infeasible(seed: int) -> tuple[RiskModel, Any, Any, list[Any], dict[str, float]]:
    """A random held book and weight pod under limits drawn tight enough to be infeasible."""
    rng = np.random.default_rng(seed)
    model = risk_model(12, seed=seed)
    names = STOCKS12
    book = {s: float(v) for s, v in zip(names, rng.uniform(-0.12, 0.15, 12), strict=True)}
    wanted = {s: float(v) for s, v in zip(names, rng.uniform(-0.05, 0.1, 12), strict=True)}
    low = float(rng.uniform(-0.3, 0.2))
    limits = loose_limits(
        max_gross=float(rng.uniform(0.6, 1.5)),
        net_min=low,
        net_max=low + float(rng.uniform(0.05, 0.6)),
        max_single_long=float(rng.uniform(0.08, 0.2)),
        max_single_short=float(rng.uniform(0.08, 0.2)),
        max_sector_net=float(rng.uniform(0.1, 0.5)),
        max_style_exposure_sigma=float(rng.uniform(0.01, 0.2)),
        max_turnover=float(rng.uniform(0.02, 0.6)),
        target_vol_annual=float(rng.uniform(0.05, 0.5)),
    )
    shortable = {s: bool(v) for s, v in zip(model.symbols, rng.random(13) > 0.2, strict=True)}
    mk = market(model.symbols, shortable=shortable)
    pods = [held_pod("h", book, budget=0.5), weight_pod("w", wanted, budget=0.5)]
    return model, limits, mk, pods, book


def test_t10j_no_infeasible_problem_raises_and_hard_limits_hold() -> None:
    seen: dict[OptimizerStatus, int] = {}
    for seed in range(60):
        model, limits, mk, pods, book = random_infeasible(seed)
        out = run(pods, model, mk=mk, config=config_with(limits))
        status = out.report.status
        seen[status] = seen.get(status, 0) + 1
        if status == OptimizerStatus.KEPT_BOOK:
            assert dict(out.target.weights) == book
            total = sum_of(list(out.report.pod_books.values()))
            assert_no_hard_book(
                oracle_of(model, limits, mk, book), total, out.report.fund_target_vol
            )
            continue
        found = relaxed_of(out)
        truth = oracle_of(model, limits, mk, book)
        assert truth.breaches(dict(out.target.weights), relaxed=found) == {}, seed
        assert truth.vol(dict(out.target.weights)) <= out.report.fund_target_vol * (1 + 1e-9)
    assert seen.get(OptimizerStatus.RELAXED, 0) >= 15, seen
    assert seen.get(OptimizerStatus.KEPT_BOOK, 0) >= 1, seen


# Task 10 (k): closing everything is checked like any other book

CLOSED_BOOK = {f"S{i:03d}": 0.1 if i % 2 else -0.1 for i in range(12)}  # gross 1.2


def closers(how: str) -> list[Any]:
    """Pods that leave nothing of `CLOSED_BOOK`."""
    if how == "weights":
        return [weight_pod("a", {}, book=CLOSED_BOOK)]
    if how == "flat":
        return [held_pod("a", CLOSED_BOOK, status="FLAT")]
    if how == "zero_budget":
        return [held_pod("a", CLOSED_BOOK, budget=0.0)]
    if how == "offsetting":
        return [
            weight_pod("a", {"S000": 0.05}, book=CLOSED_BOOK, budget=0.4),
            weight_pod("b", {"S000": -0.05}, budget=0.4),
        ]
    assert how == "pinned"  # a wanted short that cannot be opened: no free variable
    return [weight_pod("a", {"S000": -0.05}, book=CLOSED_BOOK)]


def closing_run(how: str, **over: Any) -> OptimizerResult:
    model = two_stock_world()
    mk = market(model.symbols, shortable=how != "pinned")
    order = over.pop("order", None)
    config = cfg(**over) if order is None else with_order(cfg(**over), *order)
    return run(closers(how), model, mk=mk, config=config)


CLOSERS = ["weights", "flat", "zero_budget", "offsetting", "pinned"]


@pytest.mark.parametrize("how", CLOSERS)
def test_t10k_closing_everything_within_the_limits_is_optimal(
    monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    no_solve(monkeypatch)
    out = closing_run(how, max_turnover=2.0)
    assert out.report.status == OptimizerStatus.OPTIMAL
    assert dict(out.target.weights) == {} and out.report.solver is None
    assert "vol" not in out.report.binding_constraints
    assert out.report.turnover == pytest.approx(1.2)


@pytest.mark.parametrize("how", CLOSERS)
def test_t10k_closing_more_than_the_turnover_cap_is_relaxed_without_a_solve(
    monkeypatch: pytest.MonkeyPatch, how: str
) -> None:
    no_solve(monkeypatch)
    out = closing_run(how, max_turnover=1.0)
    assert out.report.status == OptimizerStatus.RELAXED, out.report.alerts
    assert relaxed_of(out) == {"turnover": pytest.approx(1.2 + 2 * M, abs=1e-12)}
    assert [r.limit for r in out.report.relaxations] == [1.0]
    assert dict(out.target.weights) == {} and out.report.solver is None
    assert "turnover" not in out.report.binding_constraints


@pytest.mark.parametrize("over", [{"net_min": 0.05}, {"net_max": -0.05}], ids=["floor", "cap"])
@pytest.mark.parametrize("how", CLOSERS)
def test_t10k_a_hard_band_without_zero_keeps_the_book(how: str, over: dict[str, float]) -> None:
    out = closing_run(how, max_turnover=1.0, **over)
    if out.report.status != OptimizerStatus.KEPT_BOOK:
        pytest.fail(f"{how}: {out.report.status}")
    assert dict(out.target.weights) == CLOSED_BOOK and out.report.relaxations == ()


@pytest.mark.parametrize("order", [(), ("style",)], ids=["nothing", "style_only"])
@pytest.mark.parametrize("how", CLOSERS)
def test_t10k_a_close_out_above_an_unrelaxable_cap_keeps_the_book(
    how: str, order: tuple[str, ...]
) -> None:
    out = closing_run(how, max_turnover=1.0, order=order)
    assert out.report.status == OptimizerStatus.KEPT_BOOK
    assert dict(out.target.weights) == CLOSED_BOOK


def test_t10k_nothing_held_and_nothing_wanted_is_still_checked() -> None:
    model = two_stock_world()
    out = run([held_pod("a", {})], model, config=cfg(net_min=0.05))
    assert out.report.status == OptimizerStatus.KEPT_BOOK


def test_t10k_a_one_basis_point_leftover_has_the_same_status_as_none() -> None:
    model = two_stock_world()
    config = cfg(max_turnover=1.0)
    none = run([weight_pod("a", {}, book=CLOSED_BOOK)], model, config=config)
    some = run([weight_pod("a", {"S000": -1e-4}, book=CLOSED_BOOK)], model, config=config)
    assert none.report.status == some.report.status == OptimizerStatus.RELAXED
    assert relaxed_of(some)["turnover"] == approx_from(1.2 - 1e-4)


# Task 10 (l): a point is judged with every variable set


def slack_problem() -> tuple[cp.Problem, cp.Variable, cp.Variable]:
    w, s = cp.Variable(2), cp.Variable(1)
    return cp.Problem(cp.Minimize(cp.sum(s)), [w >= 0, cp.sum(w) <= 1 + s, s >= 0]), w, s


def test_t10l_a_point_is_judged_with_its_own_slacks() -> None:
    problem, w, s = slack_problem()
    point = np.array([1.0, 0.5])
    assert optimizer._meets(problem, {w: point, s: np.array([0.5])})
    assert not optimizer._meets(problem, {w: point, s: np.array([0.4])})


def test_t10l_left_over_slacks_of_an_earlier_solve_change_nothing() -> None:
    problem, w, s = slack_problem()
    s.save_value(np.array([100.0]))
    w.save_value(np.array([-5.0, -5.0]))
    assert not optimizer._meets(problem, {w: np.array([1.0, 0.5]), s: np.array([0.0])})
    assert optimizer._meets(problem, {w: np.array([0.5, 0.5]), s: np.array([0.0])})


def test_t10l_a_missing_variable_raises() -> None:
    problem, w, _ = slack_problem()
    with pytest.raises(ValueError, match="variable"):
        optimizer._meets(problem, {w: np.array([0.0, 0.0])})


def test_t10e_the_largest_slack_comes_before_the_sum() -> None:
    """Momentum 1 on six names, value 2 on the other six, a net floor of 0.3: the least largest
    slack is 0.1 each. The sum alone would give 0.15 to momentum and nothing to value."""
    drawn = styled_model()
    x = drawn.x.copy()
    m, v = drawn.factors.index("momentum"), drawn.factors.index("value")
    x[:12, [m, v]] = [[1.0, 0.0]] * 6 + [[0.0, 2.0]] * 6
    model = dataclasses.replace(drawn, x=x)
    limits = loose_limits(net_min=0.3, max_style_exposure_sigma=0.1)
    out = run([weight_pod("a", long_book(12, 0.05), budget=1.0)], model, config=config_with(limits))
    expected = {"style:momentum": 0.2, "style:value": 0.2}
    check_relaxed(out, model, limits, market(model.symbols), {}, expected)


def test_t10i_a_false_infeasible_in_phase_1_goes_on_to_the_next_solver(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model, limits, book = turnover_only(1)
    iterations = spy_iterations(monkeypatch)
    original = optimizer._run_solver

    def fake(problem: cp.Problem, solver: str, **settings: Any) -> str:
        if phase1_solve(problem) and solver == "CLARABEL":
            return "infeasible"
        return original(problem, solver, **settings)

    monkeypatch.setattr(optimizer, "_run_solver", fake)
    with capture_logs() as logs:
        out = held_run(model, limits, book, "turnover")
    check_relaxed(out, model, limits, market(model.symbols), book, {"turnover": 0.5})
    assert "fund:turnover:SCS:optimal" in out.report.solver_attempts
    failed = [r for r in logs if r["event"] == "optimizer.solver_failed"]
    assert [(r["problem"], r["solver"]) for r in failed] == [("phase1", "CLARABEL")]
    assert max(iterations) < 20_000  # SCS (cap 100,000) is nowhere near it on any platform


def test_t10_the_vol_cap_holds_in_phase_1() -> None:
    """One name held at 0.2; two pods want more than the fund's vol cap allows, so the least
    turnover is down to the cap, not down to their sum."""
    model = two_stock_world()
    one = vol_of(model, {"S000": 1.0})
    limits = loose_limits(max_turnover=0.01, target_vol_annual=0.05005 * one)
    pods = [
        weight_pod("a", {"S000": 0.1}, book={"S000": 0.2}, budget=0.5),
        weight_pod("b", {"S000": 0.1}, budget=0.5),
    ]
    out = run(pods, model, config=config_with(limits))
    check_relaxed(
        out, model, limits, market(model.symbols), {"S000": 0.2}, {"turnover": 0.2 - 0.05005}
    )


# Task 11: dust (R7, R9)

FLOOR = 0.0025


def dusty(**limits: Any) -> Any:
    """Loose limits with the shipped minimum position."""
    return cfg(min_position=FLOOR, **limits)


def small_names(weights: Mapping[str, float]) -> list[str]:
    return sorted(s for s, v in weights.items() if 0 < abs(v) < FLOOR)


def test_t11_a_view_pods_small_names_go_and_it_still_sits_at_its_vol_cap() -> None:
    model = diagonal_model([1e-4] * 10)
    mu = {f"S{i:03d}": 0.4 if i < 5 else 0.006 for i in range(10)}
    pod = view_pod("v", mu, budget=1.0)
    off = run([pod], model, config=cfg(target_vol_annual=0.05))
    assert small_names(off.report.pod_books["v"]) == [f"S{i:03d}" for i in range(5, 10)]
    out = run([pod], model, config=dusty(target_vol_annual=0.05))
    book = out.report.pod_books["v"]
    assert set(book) == {f"S{i:03d}" for i in range(5)}
    assert vol_of(model, book) == pytest.approx(0.05, rel=1e-5)
    assert dict(out.target.weights) == pytest.approx(book, abs=1e-5)
    assert out.report.dust == tuple(f"S{i:03d}" for i in range(5, 10))
    assert out.report.dust_kept == () and out.report.closed == {}
    assert out.report.dust_gross["v"] == pytest.approx(
        sum(off.report.pod_books["v"][s] for s in small_names(off.report.pod_books["v"])),
        rel=1e-2,
    )
    assert [s for s in out.report.alerts if "dust" in s] == []


def test_t11_a_held_name_trimmed_below_the_minimum_is_sold_out() -> None:
    model = two_stock_world()
    out = run([held_pod("h", {"S000": 0.002, "S001": 0.05})], model, config=dusty())
    assert dict(out.target.weights) == {"S001": 0.05}
    assert out.report.dust == ("S000",) and out.report.closed == {}
    assert out.report.dust_gross == {"h": pytest.approx(0.002)}
    assert out.report.turnover == pytest.approx(0.002)
    assert out.report.status == OptimizerStatus.OPTIMAL
    assert out.report.alerts == ("pod h: no usable request today: the pod only holds",)


def test_t11_a_small_netted_name_is_dropped_without_a_solve(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model = two_stock_world()
    no_solve(monkeypatch)
    out = run([weight_pod("a", {"S000": 0.05, "S001": 0.002})], model, config=dusty())
    assert dict(out.target.weights) == {"S000": 0.05}
    assert out.report.solver is None and out.report.dust == ("S001",)
    assert out.report.pod_books["a"] == {"S000": 0.05, "S001": 0.002}  # not re-solved
    assert out.report.dust_gross["a"] == pytest.approx(0.002)
    assert out.report.closed == {}


def test_t11_a_weight_pods_dust_name_it_holds_is_dust_and_not_closed() -> None:
    model = two_stock_world()
    book = {"S001": 0.002}
    out = run([weight_pod("a", {"S000": 0.05, "S001": 0.002}, book=book)], model, config=dusty())
    assert dict(out.target.weights) == {"S000": 0.05}
    assert out.report.dust == ("S001",) and out.report.closed == {}
    assert out.report.turnover == pytest.approx(0.052)


def test_t11_netting_creates_dust_that_is_dropped_and_listed() -> None:
    model = two_stock_world()
    pods = [
        weight_pod("a", {"S000": 0.004, "S001": 0.05}),
        weight_pod("b", {"S000": -0.002}),
    ]
    out = run(pods, model, config=dusty())
    assert dict(out.target.weights) == {"S001": 0.05}
    assert out.report.dust == ("S000",)
    # the long pod gives up the net of 0.002; the crossed 0.002 stays on each side
    assert out.report.pod_targets["a"]["S000"] == pytest.approx(0.002)
    assert out.report.pod_targets["b"] == {"S000": -0.002}
    assert out.report.dust_gross == {"a": pytest.approx(0.002), "b": 0.0}
    assert alerts_with(out, "pod b:", "dust") == []
    assert alerts_with(out, "pod a:", "dust took") == []  # 0.002 of 0.054 is under a quarter


def netting_dust() -> tuple[RiskModel, list[Any], Any]:
    """Two pods that together break the fund vol cap; the cut takes `S002` below the floor."""
    model = two_stock_world()
    pods = [
        weight_pod("a", {"S000": 0.1, "S002": 0.003}, budget=0.5),
        weight_pod("b", {"S000": 0.1}, budget=0.5),
    ]
    cap = 0.7 * vol_of(model, {"S000": 0.2})
    return model, pods, dusty(target_vol_annual=cap)


def test_t11_dust_the_netting_solve_leaves_is_pinned_and_solved_again(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model, pods, config = netting_dust()
    off = run(pods, model, config=cfg(target_vol_annual=config.limits.target_vol_annual))
    assert 0 < off.target.weights["S002"] < FLOOR  # the netting solve creates the dust
    seen = spy_solver(monkeypatch)
    out = run(pods, model, config=config)
    assert "S002" not in out.target.weights and small_names(out.target.weights) == []
    assert out.report.dust == ("S002",) and out.report.dust_kept == ()
    assert len(seen) == 2 and out.report.status == OptimizerStatus.OPTIMAL
    assert out.report.solver_attempts.count("fund:CLARABEL:optimal") == 2
    assert out.report.dust_gross["a"] > 0 and out.report.dust_gross["b"] == 0.0


def test_t11_a_netting_re_solve_that_fails_keeps_the_book_and_the_name(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model, pods, config = netting_dust()
    config = with_solvers(config, "CLARABEL", "SCS")  # OSQP would scale without a solve
    off = run(pods, model, config=cfg(target_vol_annual=config.limits.target_vol_annual))
    original = optimizer._run_solver
    calls: list[str] = []

    def fake(problem: cp.Problem, solver: str, **settings: Any) -> str:
        calls.append(solver)
        return original(problem, solver, **settings) if len(calls) == 1 else "solver_error"

    monkeypatch.setattr(optimizer, "_run_solver", fake)
    out = run(pods, model, config=config)
    assert out.report.status == OptimizerStatus.OPTIMAL
    assert dict(out.target.weights) == dict(off.target.weights)
    assert out.report.dust_kept == ("S002",) and out.report.dust == ()
    assert alerts_with(out, "dust kept", "fund", "S002")


def test_t11_a_level_1_re_solve_that_fails_keeps_the_pod_book(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model = diagonal_model([1e-4] * 10)
    mu = {f"S{i:03d}": 0.4 if i < 5 else 0.006 for i in range(10)}
    original = optimizer._run_solver

    def fake(problem: cp.Problem, solver: str, **settings: Any) -> str:
        level = structlog.contextvars.get_contextvars()["optimizer_level"]
        first = not calls
        if level == 1:
            calls.append(solver)
        return original(problem, solver, **settings) if level != 1 or first else "solver_error"

    calls: list[str] = []
    monkeypatch.setattr(optimizer, "_run_solver", fake)
    out = run([view_pod("v", mu, budget=1.0)], model, config=dusty(target_vol_annual=0.05))
    book = out.report.pod_books["v"]
    assert small_names(book) == [f"S{i:03d}" for i in range(5, 10)]  # the last accepted book
    assert out.report.pod_status["v"] == PodStatus.OPTIMIZED
    assert alerts_with(out, "pod v:", "dust kept", "S005")
    # the fund drops them before its own solve
    assert small_names(out.target.weights) == [] and out.report.dust_kept == ()
    assert out.report.dust == tuple(f"S{i:03d}" for i in range(5, 10))


def sleeve_world() -> RiskModel:
    return diagonal_model([1e-4] * 12)


def test_t11_a_pairs_sleeve_scaled_down_loses_every_leg() -> None:
    model = sleeve_world()
    legs = {"S000": 0.004, "S001": -0.004, "S002": 0.004, "S003": -0.004}
    cap = 0.6 * vol_of(model, legs)
    out = run([weight_pod("pairs", legs, budget=1.0)], model, config=dusty(target_vol_annual=cap))
    assert out.report.pod_status["pairs"] == PodStatus.WEIGHTS_SCALED
    assert dict(out.target.weights) == {} and out.report.solver is None
    assert out.report.dust == tuple(sorted(legs))
    gross = sum(map(abs, out.report.pod_books["pairs"].values()))
    assert gross == pytest.approx(0.6 * 0.016, rel=1e-6)
    assert out.report.dust_gross["pairs"] == pytest.approx(gross, rel=1e-12)
    assert alerts_with(out, "pod pairs:", "dust took")


def test_t11_an_event_sleeve_scaled_less_loses_nothing() -> None:
    model = sleeve_world()
    names = {f"S{i:03d}": 0.005 for i in range(10)}
    cap = 0.9 * vol_of(model, names)
    out = run([weight_pod("events", names, budget=1.0)], model, config=dusty(target_vol_annual=cap))
    assert out.report.pod_status["events"] == PodStatus.WEIGHTS_SCALED
    assert dict(out.target.weights) == pytest.approx(dict.fromkeys(names, 0.0045), rel=1e-5)
    assert out.report.dust == () and out.report.dust_gross == {"events": 0.0}
    assert alerts_with(out, "dust") == []


@pytest.mark.parametrize(("share", "alerted"), [(0.19, True), (0.21, False)])
def test_t11_the_dust_alert_is_above_its_share_of_the_pods_gross(
    share: float, alerted: bool
) -> None:
    model = two_stock_world()
    optimizer_config = dusty().portfolio.optimizer.model_copy(update={"dust_alert_share": share})
    portfolio = dusty().portfolio.model_copy(update={"optimizer": optimizer_config})
    config = dusty().model_copy(update={"portfolio": portfolio})
    out = run([weight_pod("a", {"S000": 0.008, "S001": 0.002})], model, config=config)
    assert bool(alerts_with(out, "pod a:", "dust took")) == alerted


def test_t11_a_name_another_pod_keeps_is_not_listed_as_dust() -> None:
    model = two_stock_world()
    pods = [weight_pod("a", {"S000": 0.002}), weight_pod("b", {"S000": 0.04})]
    out = run(pods, model, config=dusty())
    assert dict(out.target.weights) == {"S000": pytest.approx(0.042)}
    assert out.report.dust == () and out.report.dust_gross == {"a": 0.0, "b": 0.0}


def test_t11_a_short_of_unknown_shortability_that_is_dust_is_not_listed_as_covered() -> None:
    model = two_stock_world()
    pod = weight_pod("a", {"S000": 0.05, "S001": -0.002}, book={"S001": -0.002})
    out = run([pod], model, mk=unknowns("S001"), config=dusty())
    assert dict(out.target.weights) == {"S000": 0.05}
    assert out.report.dust == ("S001",) and out.report.closed == {}
    assert alerts_with(out, "covered") == []


def test_t11_a_request_that_is_dust_every_day_reads_the_same_every_day() -> None:
    model = two_stock_world()
    first = run([weight_pod("a", {"S000": 0.05, "S001": 0.002})], model, config=dusty())
    book = dict(first.target.weights)
    seen = []
    request = dict(first.report.pod_books["a"])
    for _ in range(3):
        out = run([standing_pod("a", request, book=book)], model, config=dusty())
        seen.append(
            (
                dict(out.target.weights),
                out.report.dust,
                dict(out.report.dust_gross),
                dict(out.report.closed),
                out.report.turnover,
                out.report.pod_books["a"],
            )
        )
        request = dict(out.report.pod_books["a"])
    assert seen[0] == seen[1] == seen[2]
    assert seen[0][:5] == (book, ("S001",), {"a": pytest.approx(0.002)}, {}, 0.0)
    assert seen[0][5] == {"S000": 0.05, "S001": 0.002}  # the request still asks for it


def test_t11_a_kept_book_reports_no_dust() -> None:
    model = two_stock_world()
    mk = market(model.symbols, shortable=False)
    pods = [
        weight_pod("a", {"S000": 0.002}, book={"S000": 0.03, "S002": 0.001}),
        weight_pod("b", {"S001": 0.05}),
    ]
    out = run(pods, model, mk=mk, config=dusty(net_max=-0.05))
    assert out.report.status == OptimizerStatus.KEPT_BOOK
    assert out.report.dust == () and out.report.dust_kept == ()
    assert out.report.dust_gross == {"a": 0.0, "b": 0.0}
    assert alerts_with(out, "dust") == []


def test_t11_every_pass_pins_a_new_name_so_the_loop_ends(monkeypatch: pytest.MonkeyPatch) -> None:
    model = two_stock_world()
    seen = spy_solver(monkeypatch)
    for seed in range(8):
        seen.clear()
        pod = view_pod("v", mu_of(seed, STOCKS12), budget=1.0)
        out = run([pod], model, config=dusty(target_vol_annual=0.01))
        assert small_names(out.target.weights) == []
        assert len(seen) <= 2 * (len(STOCKS12) + 1)


@pytest.mark.parametrize("floor", [FLOOR, 0.0])
def test_t11_no_target_weight_is_below_the_minimum(floor: float) -> None:
    with_dust = 0
    for seed in range(20):
        model = risk_model(12, seed=seed)
        rng = np.random.default_rng(seed)
        sizes = rng.uniform(-0.01, 0.01, 12)
        pods = [
            view_pod("v", mu_of(seed, STOCKS12), budget=0.5),
            weight_pod("w", dict(zip(STOCKS12, sizes.tolist(), strict=True)), budget=0.5),
        ]
        out = run(pods, model, config=cfg(min_position=floor, target_vol_annual=0.02))
        assert out.report.status == OptimizerStatus.OPTIMAL
        assert out.report.dust_kept == ()
        smallest = min((abs(v) for v in out.target.weights.values()), default=1.0)
        assert smallest >= max(floor, 1e-9), seed
        with_dust += out.report.dust != ()
    assert (with_dust >= 10) == (floor > 0), with_dust


def vol_accuracy_pod() -> tuple[RiskModel, Any]:
    """5 strong names and 40 weak ones whose weights sit just under 0.25% at a 1% vol."""
    model = diagonal_model([1e-4] * 45)
    mu = {f"S{i:03d}": 0.4 if i < 5 else 0.0304 for i in range(45)}
    return model, view_pod("v", mu, budget=1.0)


def test_t11_vol_accuracy_holds_because_dust_is_solved_again() -> None:
    model, pod = vol_accuracy_pod()
    off = run([pod], model, config=cfg(target_vol_annual=0.01))
    book = off.report.pod_books["v"]
    dropped = small_names(book)
    assert len(dropped) == 40
    # the counterfactual: drop them after level 1 without another solve
    after = {s: v for s, v in book.items() if s not in dropped}
    assert abs(vol_of(model, after) / 0.01 - 1.0) > 0.005
    out = run([pod], model, config=dusty(target_vol_annual=0.01))
    assert out.report.dust == tuple(dropped)
    assert abs(vol_of(model, out.target.weights) / 0.01 - 1.0) <= 0.005


def test_t11_dropping_dust_that_breaks_the_turnover_cap_is_a_relaxation() -> None:
    model = two_stock_world()
    book = {"S000": 0.002, "S001": 0.05}
    pod = weight_pod("a", book, book=book)
    out = run([pod], model, config=dusty(max_turnover=0.001))
    assert out.report.status == OptimizerStatus.RELAXED
    assert relaxed_of(out) == {"turnover": approx_from(0.002)}
    assert dict(out.target.weights) == {"S001": pytest.approx(0.05)}
    assert out.report.dust == ("S000",)


def test_t11_a_weight_exactly_at_the_minimum_stays() -> None:
    model = two_stock_world()
    out = run([weight_pod("a", {"S000": 0.05, "S001": FLOOR})], model, config=dusty())
    assert out.target.weights["S001"] == FLOOR and out.report.dust == ()


def test_t11_each_level_1_solve_is_listed_and_every_pass_keeps_the_earlier_pins() -> None:
    """Seed 4 needs two passes: the names that go in the second are small only after the first."""
    model = two_stock_world()
    pod = view_pod("v", mu_of(4, STOCKS12), budget=1.0)
    out = run([pod], model, config=dusty(target_vol_annual=0.01))
    assert [a for a in out.report.solver_attempts if a.startswith("v:")] == [
        "v:CLARABEL:optimal"
    ] * 3
    assert small_names(out.report.pod_books["v"]) == []
    assert alerts_with(out, "dust kept") == [] and out.report.dust_kept == ()
    # two names go in the first pass; dropping them leaves two more below the minimum
    assert out.report.dust == ("S000", "S001", "S005", "S009")
    assert set(out.report.dust).isdisjoint(out.report.pod_books["v"])


def test_t11_level_1_dust_another_pod_holds_is_not_listed() -> None:
    model = diagonal_model([1e-4] * 10)
    mu = {f"S{i:03d}": 0.4 if i < 5 else 0.006 for i in range(10)}
    pods = [view_pod("v", mu, budget=0.99), weight_pod("w", {"S005": 0.04}, budget=0.01)]
    out = run(pods, model, config=dusty(target_vol_annual=0.05))
    assert out.target.weights["S005"] > FLOOR
    assert out.report.dust == ("S006", "S007", "S008", "S009")
    assert out.report.dust_gross["v"] > 0


def test_t11_a_dust_re_solve_keeps_the_relaxed_limits(monkeypatch: pytest.MonkeyPatch) -> None:
    """The first netting answer after phase 1 is replaced by a book that meets the relaxed
    limits and holds 0.2% of `S006`: the re-solve must still run at those limits."""
    model = styled_model()
    weights = {**long_book(6, 0.1), "S006": 0.0033}
    limits = loose_limits(net_min=0.3, max_style_exposure_sigma=0.1, min_position=FLOOR)
    answer = {**long_book(5, 0.05), "S005": 0.048001, "S006": 0.002}
    original = optimizer._run_solver
    mains: list[str] = []

    def fake(problem: cp.Problem, solver: str, **settings: Any) -> str:
        status = original(problem, solver, **settings)
        if not phase1_solve(problem):
            mains.append(solver)
            if len(mains) == 2:  # the first was infeasible
                (w,) = problem.variables()
                w.save_value(np.array([answer.get(s, 0.0) for s in STOCKS12[:7]]))
        return status

    monkeypatch.setattr(optimizer, "_run_solver", fake)
    out = run([weight_pod("a", weights, budget=1.0)], model, config=config_with(limits))
    assert out.report.status == OptimizerStatus.RELAXED
    assert len(mains) == 3
    assert out.report.dust == ("S006",) and out.report.dust_kept == ()
    assert set(relaxed_of(out)) == {"style:momentum"}
    assert alerts_with(out, "dust kept") == []


def test_t11_osqp_scales_the_book_without_the_dust(monkeypatch: pytest.MonkeyPatch) -> None:
    """The dust pass pins a wanted name, so OSQP solves its QP and scales (Task 11b, P-2)."""
    model, pods, config = netting_dust()
    iterations = spy_iterations(monkeypatch)
    out = run(pods, model, config=with_solvers(config, "OSQP"))
    assert iterations and max(iterations) < 20_000  # far under the cap, on any platform
    assert alerts_with(out, "approximation")
    assert out.report.dust == ("S002",)
    cap = config.limits.target_vol_annual
    assert vol_of(model, out.target.weights) == pytest.approx(cap * (1 - M), rel=1e-9)


# Task 12: acceptance, random problems (the brief's criterion)

_HELD_LIKE = (
    PodStatus.HELD_NO_PROPOSAL,
    PodStatus.HELD_MIXED_PROPOSAL,
    PodStatus.HELD_STALE_WEIGHTS,
    PodStatus.HELD_NO_USABLE_VIEW,
    PodStatus.KEPT_SOLVER_FAILED,
)
_SOLVED = (OptimizerStatus.OPTIMAL, OptimizerStatus.RELAXED)


def netting_target(total: Mapping[str, float], floor: float) -> dict[str, float]:
    """The pod sum the netting may not exceed: without its dust."""
    return {s: (0.0 if abs(v) < floor else v) for s, v in total.items()}


def assert_no_hard_book(truth: Oracle, total: Mapping[str, float], fund_target: float) -> None:
    """No book inside the netting box meets every hard limit: a linear programme over the
    linear ones (independent of the module, from the oracle's numbers), and, should that have
    a solution, the least vol of such a book is above the target."""
    lim = truth.limits
    names = [s for s in truth.symbols if total.get(s, 0.0) != 0.0]
    at = [truth.symbols.index(s) for s in names]
    bounds = []
    for s, i in zip(names, at, strict=True):
        low, high = min(0.0, total[s]), max(0.0, total[s])
        held_low, held_high = min(0.0, truth.w0[i]), max(0.0, truth.w0[i])
        low = max(low, -lim.max_single_short)
        high = min(high, lim.max_single_long)
        cap = truth.adv_cap[i]
        if cap is None:
            low, high = max(low, held_low), min(high, held_high)
        else:
            low, high = max(low, -cap), min(high, cap)
        if truth.short_ok[i] is None:
            low = max(low, held_low)
        elif not truth.short_ok[i]:
            low = max(low, 0.0)
        bounds.append((low, high))
    if any(low > high for low, high in bounds):
        return
    n = len(names)
    signs = np.sign([total[s] for s in names])  # the box fixes each sign: gross is linear
    rows: list[tuple[np.ndarray, float]] = [(signs, lim.max_gross)]
    betas = truth.betas[at]
    rows += [(np.ones(n), lim.net_max), (-np.ones(n), -lim.net_min)]
    rows += [(betas, lim.beta_max), (-betas, -lim.beta_min)]
    for sector in {truth.sector[i] for i in at} - {None}:
        members = np.array([1.0 if truth.sector[i] == sector else 0.0 for i in at])
        rows += [(members, lim.max_sector_net), (-members, lim.max_sector_net)]
    if not names:
        assert any(bound < 0 for _, bound in rows)
        return
    a = np.array([row for row, _ in rows])
    b = np.array([bound for _, bound in rows])
    found = linprog(np.zeros(n), A_ub=a, b_ub=b, bounds=bounds, method="highs")
    if found.status == 2:  # infeasible
        return
    w = cp.Variable(n)
    low_high = np.array(bounds)
    cov = cp.psd_wrap(truth.cov[np.ix_(at, at)])
    least = cp.Problem(
        cp.Minimize(cp.quad_form(w, cov)),
        [a @ w <= b, w >= low_high[:, 0], w <= low_high[:, 1]],
    )
    least.solve(solver="CLARABEL")
    assert least.status == "optimal", least.status
    assert math.sqrt(max(float(least.value), 0.0)) > fund_target * (1 - 1e-6), "a hard book exists"


def solve_world(world: AcceptanceWorld, pods: Sequence[Any] | None = None) -> OptimizerResult:
    return optimize(
        list(world.pods if pods is None else pods),
        world.model,
        world.market,
        as_of=AS_OF,
        regime=regime(world.scalar),
        config=world.config,
    )


def sum_of(books: Sequence[Mapping[str, float]]) -> dict[str, float]:
    names = sorted({s for book in books for s in book})
    return {s: math.fsum(book.get(s, 0.0) for book in books) for s in names}


def known_book(world: AcceptanceWorld) -> tuple[dict[str, float], float]:
    """The fund's book in modelled names, and the gross of the rest."""
    known = {s: v for s, v in world.current.items() if s in world.model.symbols}
    return known, math.fsum(abs(v) for s, v in world.current.items() if s not in known)


def world_oracle(world: AcceptanceWorld) -> Oracle:
    known, offset = known_book(world)
    return Oracle(
        world.model,
        world.market.nav,
        world.market.adv_usd.to_dict(),
        world.market.shortable.to_dict(),
        world.config.limits,
        labels=world.labels,
        w0=known,
        turnover_offset=offset,
    )


def assert_check_agrees(
    world: AcceptanceWorld,
    truth: Oracle,
    book: Mapping[str, float],
    fund_target: float,
    relaxed: Mapping[str, float],
) -> None:
    """`check_constraints` names exactly the breaches the oracle names."""
    known, offset = known_book(world)
    cs = build_constraint_set(
        world.model.symbols,
        world.model,
        world.market,
        w0=pd.Series(known, dtype="float64"),
        config=world.config,
        vol_cap=fund_target,
        turnover_offset=offset,
    )
    found = {
        (b.limit, b.detail if b.limit == "shortability" else "")
        for b in check_constraints(pd.Series(dict(book), dtype="float64"), cs, relaxed=relaxed)
    }
    expected = set(truth.breaches(book, relaxed=relaxed))
    if truth.vol(book) > fund_target + 1e-9:
        expected.add(("vol", ""))
    assert found == expected


def request_of(world: AcceptanceWorld, pod: Any) -> dict[str, float]:
    """What a weight or standing pod asks for before the scale into its own caps (R6)."""
    held = {s: v for s, v in pod.book.items() if v != 0.0}
    out = {
        s: v
        for s, v in (pod.weights or {}).items()
        if v != 0.0 and s in world.model.symbols and s not in pod.closed
    }
    if pod.status == PodStatus.STANDING:
        cap = math.inf if pod.mandate.max_weight is None else pod.mandate.max_weight
        out = {
            s: max(-cap, min(cap, v))
            for s, v in out.items()
            if (pod.mandate.long_allowed if v > 0 else pod.mandate.short_allowed)
        }
    for s in pod.shrink_only & set(out):
        now = held.get(s, 0.0)
        out[s] = max(min(0.0, now), min(max(0.0, now), out[s]))
    return {s: v for s, v in out.items() if v != 0.0}


def assert_pod_books(world: AcceptanceWorld, out: OptimizerResult) -> None:
    limits, market_inputs = world.config.limits, world.market
    for pod in world.pods:
        status = out.report.pod_status[pod.pod]
        book = out.report.pod_books[pod.pod]
        sigma = out.report.pod_vol_budgets[pod.pod]
        gross = math.fsum(abs(v) for v in book.values())
        if status in (PodStatus.ZERO_BUDGET, PodStatus.FLAT):
            assert book == {}
            continue
        if status == PodStatus.OPTIMIZED:
            assert gross <= pod.mandate.max_gross + 1e-9
            assert vol_of(world.model, book) <= sigma * (1 + 1e-9)
            for s, v in book.items():
                cap = limits.max_single_long if v > 0 else limits.max_single_short
                if pod.mandate.max_weight is not None:
                    cap = min(cap, pod.mandate.max_weight)
                assert abs(v) <= cap + 1e-9, (pod.pod, s)
                assert pod.mandate.long_allowed or v < 0
                assert pod.mandate.short_allowed or v > 0
                if market_inputs.shortable[s] is False:
                    assert v > 0, (pod.pod, s)
        elif status in (PodStatus.WEIGHTS, PodStatus.WEIGHTS_SCALED, PodStatus.STANDING):
            asked = request_of(world, pod)
            assert set(book) == set(asked)
            shares = [book[s] / asked[s] for s in book]
            if shares:
                assert min(shares) >= 0.0 and max(shares) <= 1.0 + 1e-12
                assert max(shares) - min(shares) <= 1e-9
            assert gross <= pod.mandate.max_gross + 1e-9
            assert vol_of(world.model, book) <= sigma * (1 + 1e-9)
        else:
            assert status in _HELD_LIKE
            for s, v in book.items():
                now = pod.book.get(s, 0.0)
                assert min(0.0, now) - 1e-12 <= v <= max(0.0, now) + 1e-12, (pod.pod, s)


def name_cap(world: AcceptanceWorld, pod: Any, s: str, weight: float) -> float:
    """The most `pod` may hold of `s` on the side of `weight`, from first principles."""
    limits, inputs = world.config.limits, world.market
    cap = limits.max_single_long if weight > 0 else limits.max_single_short
    if pod.mandate.max_weight is not None:
        cap = min(cap, pod.mandate.max_weight)
    adv = inputs.adv_usd[s]
    per_adv = limits.max_liquidation_days * limits.liquidation_adv_frac / inputs.nav
    return min(cap, per_adv * adv) if adv > 0 else 0.0


def may_follow(world: AcceptanceWorld, pod: Any, s: str, mu: float) -> bool:
    """Whether nothing but its caps keeps `pod` from trading its view on `s`."""
    side = pod.mandate.long_allowed if mu > 0 else pod.mandate.short_allowed
    return (
        side
        and s in world.model.symbols
        and s not in pod.closed
        and s not in pod.shrink_only
        and (mu > 0 or world.market.shortable[s] is True)
        and world.market.adv_usd[s] > 0
    )


def assert_view_pods_sit_at_their_budget(world: AcceptanceWorld, out: OptimizerResult) -> None:
    """A view pod with a strong view it may follow and no name or gross cap near is at
    `sigma_p` (the lazy book 0 is not)."""
    for pod in world.pods:
        if out.report.pod_status[pod.pod] != PodStatus.OPTIMIZED:
            continue
        book = out.report.pod_books[pod.pod]
        strong = [
            s for s, m in (pod.mu or {}).items() if abs(m) > 0.05 and may_follow(world, pod, s, m)
        ]
        near = any(abs(v) > name_cap(world, pod, s, v) - 1e-4 for s, v in book.items())
        gross = math.fsum(abs(v) for v in book.values())
        if strong and not near and gross < pod.mandate.max_gross - 1e-4:
            event("a view pod with slack caps")
            sigma = out.report.pod_vol_budgets[pod.pod]
            assert vol_of(world.model, book) == pytest.approx(sigma, abs=1e-5), pod.pod


def assert_same_next_day(world: AcceptanceWorld, out: OptimizerResult) -> None:
    """Every pod stands on its request and holds its share: nothing moves, unless turnover
    binds (or a dust re-solve failed)."""

    def turnover_bound(result: OptimizerResult) -> bool:
        return "turnover" in result.report.binding_constraints or "turnover" in relaxed_of(result)

    if turnover_bound(out) or out.report.dust_kept:
        return
    again = solve_world(
        dataclasses.replace(world, current=sum_of(list(out.report.pod_targets.values()))),
        [
            standing_pod(
                pod.pod,
                out.report.pod_books[pod.pod],
                budget=pod.budget,
                mandate=pod.mandate,
                book=dict(out.report.pod_targets[pod.pod]),
            )
            for pod in world.pods
        ],
    )
    if turnover_bound(again):
        return
    event("repeated")
    assert again.report.status in _SOLVED
    for pod in world.pods:
        before, after = out.report.pod_targets[pod.pod], again.report.pod_targets[pod.pod]
        for s in set(before) | set(after):
            assert after.get(s, 0.0) == pytest.approx(before.get(s, 0.0), abs=1e-5), (pod.pod, s)


def assert_world(world: AcceptanceWorld) -> OptimizerResult:
    out = solve_world(world)
    report, limits = out.report, world.config.limits
    weights = dict(out.target.weights)
    truth = world_oracle(world)
    target = report.fund_target_vol
    books = sum_of(list(report.pod_books.values()))
    total = {s: 0.0 if abs(v) <= 1e-9 else v for s, v in books.items()}
    assert_pod_books(world, out)
    assert_view_pods_sit_at_their_budget(world, out)
    assert report.turnover == pytest.approx(
        math.fsum(
            abs(weights.get(s, 0.0) - world.current.get(s, 0.0))
            for s in set(weights) | set(world.current)
        ),
        abs=1e-9,
    )
    assert report.gross == pytest.approx(math.fsum(map(abs, weights.values())), abs=1e-9)
    assert report.net == pytest.approx(math.fsum(weights.values()), abs=1e-9)
    if set(weights) <= set(world.model.symbols):
        assert report.ex_ante_vol == pytest.approx(truth.vol(weights), abs=1e-9)
        assert report.beta == pytest.approx(truth.beta(weights), abs=1e-9)

    zero_is_hard_feasible = (
        limits.net_min <= 0 <= limits.net_max and limits.beta_min <= 0 <= limits.beta_max
    )
    if report.status == OptimizerStatus.KEPT_BOOK:
        assert not zero_is_hard_feasible, report.alerts
        assert_no_hard_book(truth, netting_target(total, limits.min_position), target)
        assert weights == world.current
        assert report.alerts
        return out

    assert report.status in _SOLVED
    relaxed = relaxed_of(out)
    assert truth.breaches(weights, relaxed=relaxed) == {}
    assert truth.vol(weights) <= target * (1 + 1e-9)
    assert_check_agrees(world, truth, weights, target, relaxed)
    for s, v in weights.items():
        assert min(0.0, total[s]) - 1e-12 <= v <= max(0.0, total[s]) + 1e-12, s
    assert {s for s, v in weights.items() if abs(v) < limits.min_position} <= set(report.dust_kept)
    if report.dust_kept:  # only a dust re-solve that failed may leave a small name
        assert any("dust kept" in alert for alert in report.alerts), report.dust_kept
    shares = sum_of(list(report.pod_targets.values()))
    for s in set(shares) | set(weights):
        assert shares.get(s, 0.0) == pytest.approx(weights.get(s, 0.0), abs=1e-12), s

    unclipped = {s: v for s, v in total.items() if v != 0.0}
    dustless = all(abs(v) >= limits.min_position for v in unclipped.values())
    if dustless and not truth.breaches(total) and truth.vol(total) <= target:
        event("the pod sum passes")
        assert weights == unclipped
    assert_check_agrees(world, truth, total, target, {})
    assert_same_next_day(world, out)
    return out


@settings(
    derandomize=True,
    deadline=None,
    max_examples=150,
    suppress_health_check=[HealthCheck.too_slow],
)
@given(
    seed=st.integers(0, 2**32 - 1),
    n=st.integers(5, 40),
    n_etf=st.integers(0, 3),
    n_sector=st.integers(2, 4),
    n_style=st.integers(2, 3),
    n_view=st.integers(1, 3),
    n_weight=st.integers(0, 2),
    n_held=st.integers(0, 2),
    band=st.sampled_from(["around", "around", "around", "long", "short"]),
)
def test_property_every_constraint_is_honoured(**drawn: Any) -> None:
    out = assert_world(acceptance_world(**drawn))
    event(f"status {out.report.status.value}")


def seeded_world(seed: int) -> AcceptanceWorld:
    rng = np.random.default_rng(seed)
    return acceptance_world(
        seed,
        n=int(rng.integers(5, 41)),
        n_etf=int(rng.integers(0, 4)),
        n_sector=int(rng.integers(2, 5)),
        n_style=int(rng.integers(2, 4)),
        n_view=int(rng.integers(1, 4)),
        n_weight=int(rng.integers(0, 3)),
        n_held=int(rng.integers(0, 3)),
        band=str(rng.choice(["around", "around", "around", "long", "short"])),
    )


def test_random_problems_are_mostly_solved() -> None:
    solved = non_empty = 0
    for seed in range(60):
        out = solve_world(seeded_world(seed))
        if out.report.status in _SOLVED:
            solved += 1
            non_empty += bool(out.target.weights)
    assert solved >= 0.6 * 60, solved
    assert non_empty >= 0.8 * solved, (non_empty, solved)


# Task 13: 500 names (brief task 6)

BUDGET_SECONDS = 3.0
"""The brief's wall-clock budget for 500 names."""


def run500(seed: int, *, solvers: Sequence[str] = (), **limits: Any) -> OptimizerResult:
    """`optimize` on `world500` and `pods500` under the shipped config, `limits` replaced."""
    model, mk, _ = world500(seed)
    pods, _current = pods500(seed)
    config = shipped(**limits)
    if solvers:
        config = with_solvers(config, *solvers)
    return run(pods, model, mk=mk, config=config)


def timed500(seed: int, **limits: Any) -> tuple[OptimizerResult, float]:
    """One warm-up call on other data, then the timed `optimize` alone."""
    run500(seed + 1, **limits)
    model, mk, _ = world500(seed)
    pods, _current = pods500(seed)
    config = shipped(**limits)
    start = time.perf_counter()
    out = run(pods, model, mk=mk, config=config)
    return out, time.perf_counter() - start


def test_t13_the_pods_ask_for_all_500_stocks_and_hold_a_book_of_gross_about_one_and_a_half() -> (
    None
):
    pods, current = pods500(1)
    asked = {s for pod in pods for s in (pod.mu or pod.weights or {})}
    assert asked == {f"S{i:03d}" for i in range(500)}
    assert [len(pod.mu or pod.weights or {}) for pod in pods] == [300, 100, 12, 120, 40]
    assert 1.3 < math.fsum(map(abs, current.values())) < 1.6
    assert small_names(dict(pods[3].weights or {}))  # some legs of the pairs are dust


@pytest.mark.timing
def test_optimize_500_names_under_3s(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = spy_solver(monkeypatch)
    run500(2)
    warm_up = len(calls)
    model, mk, _ = world500(1)
    pods, _current = pods500(1)
    start = time.perf_counter()
    out = run(pods, model, mk=mk, config=shipped())
    elapsed = time.perf_counter() - start
    assert out.report.status == OptimizerStatus.OPTIMAL
    assert out.report.dust != ()
    view_pods = sum(pod.mu is not None for pod in pods)
    assert len(calls) - warm_up > view_pods + 1  # dust was solved again
    assert elapsed < BUDGET_SECONDS, f"optimize took {elapsed:.2f}s"


@pytest.mark.timing
def test_optimize_500_names_turnover_infeasible_under_3s() -> None:
    out, elapsed = timed500(1, max_turnover=0.05)
    assert out.report.status == OptimizerStatus.RELAXED
    assert set(relaxed_of(out)) == {"turnover"}
    assert elapsed < BUDGET_SECONDS, f"optimize took {elapsed:.2f}s"


def every_family_500(seed: int) -> tuple[ConstraintSet, pd.Series]:
    """A fund-level set of the 500 stocks with every family of R10, and views for it."""
    model, mk, _ = world500(seed)
    names = [f"S{i:03d}" for i in range(500)]
    empty = pd.Series(dtype="float64")
    cs = build_constraint_set(names, model, mk, w0=empty, config=shipped(), vol_cap=0.1)
    mu = pd.Series(np.random.default_rng(seed).normal(0.01, 0.08, 500), index=names)
    return cs, mu


@pytest.mark.timing
def test_solve_mvo_500_names_with_every_family_under_3s() -> None:
    warm, warm_mu = every_family_500(2)
    solve_mvo(warm_mu, warm)
    cs, mu = every_family_500(1)
    limits = (cs.gross, cs.net_max, cs.beta_max, cs.sector_cap, cs.style_cap, cs.turnover_cap)
    assert all(limit is not None for limit in limits) and cs.adv_cap is not None
    start = time.perf_counter()
    sol = solve_mvo(mu, cs)
    elapsed = time.perf_counter() - start
    assert sol.outcome == "solved" and sol.weights is not None
    assert len(sol.weights) == 500
    assert check_constraints(sol.weights, cs) == ()
    assert elapsed < BUDGET_SECONDS, f"solve_mvo took {elapsed:.2f}s"


def test_t13_scs_alone_solves_the_500_names() -> None:
    out = run500(1, solvers=("SCS",))
    assert out.report.status == OptimizerStatus.OPTIMAL
    assert out.report.solver == "SCS"
    cs, mu = every_family_500(1)
    sol = solve_mvo(mu, cs, solvers=("SCS",))
    assert sol.outcome == "solved" and sol.weights is not None
    assert check_constraints(sol.weights, cs) == ()


# Task 11b: the review of Tasks 10 and 11


def on_phase1_solve(monkeypatch: pytest.MonkeyPatch, number: int, status: str) -> list[int]:
    """The `number`-th phase-1 solve (from 1) answers `status` without solving."""
    original = optimizer._run_solver
    seen: list[int] = []

    def fake(problem: cp.Problem, solver: str, **settings: Any) -> str:
        if phase1_solve(problem):
            seen.append(1)
            if len(seen) == number:
                return status
        return original(problem, solver, **settings)

    monkeypatch.setattr(optimizer, "_run_solver", fake)
    return seen


@pytest.mark.parametrize(
    ("order", "number"),
    [(("turnover", "style"), 2), (("style", "turnover"), 3)],
    ids=["style_first", "turnover_first"],
)
def test_p1_a_false_infeasible_in_the_second_stage_does_not_raise(
    monkeypatch: pytest.MonkeyPatch, order: tuple[str, ...], number: int
) -> None:
    """The stage that sums the slacks has no variable for the largest one. The held book (net
    a hair over the floor) is a known point of that stage, so the chain goes on to SCS."""
    model = styled_model()
    limits = loose_limits(net_min=0.3, max_style_exposure_sigma=0.1)
    seen = on_phase1_solve(monkeypatch, number, "infeasible")
    config = with_order(config_with(limits), *order)
    book = long_book(6, 0.05 + 0.25 * M)
    out = run([held_pod("h", book, budget=1.0)], model, config=config)
    assert len(seen) > number  # the chain went on to the next solver
    assert out.report.status in (OptimizerStatus.RELAXED, OptimizerStatus.KEPT_BOOK)
    attempts = out.report.solver_attempts
    at = attempts.index("fund:style:CLARABEL:infeasible")
    assert attempts[at + 1].startswith("fund:style:SCS:")


@pytest.mark.parametrize("over", [1.0, 1.5, 1.9])
def test_b3_a_style_cap_a_hair_above_the_floor_is_not_a_kept_book(over: float) -> None:
    model = styled_model()
    limits = loose_limits(net_min=0.3, max_style_exposure_sigma=0.3 + over * M, max_turnover=1.0)
    out = run([weight_pod("a", long_book(6, 0.1), budget=1.0)], model, config=config_with(limits))
    assert out.report.status in (OptimizerStatus.RELAXED, OptimizerStatus.OPTIMAL)
    assert set(relaxed_of(out)) <= {"style:momentum"}


@pytest.mark.parametrize("over", [0.5, 1.1, 1.5, 1.9])
def test_b3_only_the_culprit_of_a_barely_infeasible_fund_is_listed(over: float) -> None:
    """The least turnover is `0.5 + M`: a cap up to `2M` above 0.5 is still infeasible inside."""
    model, limits, book = turnover_only(1, cap=0.5 + over * M)
    out = held_run(model, limits, book)
    assert out.report.status == OptimizerStatus.RELAXED, out.report.alerts
    assert relaxed_of(out) == {"turnover": pytest.approx(0.5 + 3 * M, abs=2e-8)}


def test_p7_no_second_stage_when_no_style_needs_a_slack(monkeypatch: pytest.MonkeyPatch) -> None:
    model = styled_model()
    limits = loose_limits(max_style_exposure_sigma=0.5, max_turnover=0.1)
    seen = spy_solver(monkeypatch)
    held_run(model, limits, long_book(9, 0.1))
    assert sum(phase1_solve(problem) for problem, _ in seen) == 2  # one per family


def test_p7_scs_alone_relaxes_when_no_style_needs_a_slack() -> None:
    model = styled_model()
    limits = loose_limits(max_style_exposure_sigma=0.5, max_turnover=0.1)
    book = long_book(9, 0.1)
    config = with_solvers(config_with(limits), "SCS")
    out = run([held_pod("h", book, budget=1.0)], model, config=config)
    assert out.report.status == OptimizerStatus.RELAXED, out.report.alerts


def fail_main_after_phase1(monkeypatch: pytest.MonkeyPatch) -> None:
    fail_when(monkeypatch, lambda problem, before: not phase1_solve(problem) and before >= 1)


def test_b2_the_phase_1_book_is_the_answer_when_no_solver_finishes_the_netting(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model = styled_model(value_of=[1.0] * 4)
    limits = loose_limits(net_min=0.3, max_style_exposure_sigma=0.1)
    fail_main_after_phase1(monkeypatch)
    out = run([weight_pod("a", long_book(12, 0.05), budget=1.0)], model, config=config_with(limits))
    assert out.report.status == OptimizerStatus.RELAXED, out.report.alerts
    assert out.report.solver == "CLARABEL"
    assert alerts_with(out, "not the closest book")
    truth = oracle_of(model, limits, market(model.symbols), {})
    assert truth.breaches(dict(out.target.weights), relaxed=relaxed_of(out)) == {}


def test_b2_the_phase_1_book_goes_through_the_dust_rule(monkeypatch: pytest.MonkeyPatch) -> None:
    """Phase 1's answer is replaced by one with a small name: it is dropped, not kept."""
    model = styled_model()
    limits = loose_limits(net_min=0.3, max_style_exposure_sigma=0.1, min_position=FLOOR)
    weights = {**long_book(6, 0.1), "S006": 0.0033}
    answer = {**long_book(5, 0.05), "S005": 0.048001, "S006": 0.002}
    original = optimizer._run_solver

    def fake(problem: cp.Problem, solver: str, **settings: Any) -> str:
        if not phase1_solve(problem):
            return original(problem, solver, **settings) if not first else "solver_error"
        status = original(problem, solver, **settings)
        w = next(v for v in problem.variables() if v.size == 7)
        w.save_value(np.array([answer.get(s, 0.0) for s in STOCKS12[:7]]))
        first.append(1)
        return status

    first: list[int] = []
    monkeypatch.setattr(optimizer, "_run_solver", fake)
    out = run([weight_pod("a", weights, budget=1.0)], model, config=config_with(limits))
    assert out.report.status == OptimizerStatus.RELAXED, out.report.alerts
    assert alerts_with(out, "not the closest book")


def test_b2_a_phase_1_book_that_fails_the_post_check_keeps_the_book(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model = styled_model()
    limits = loose_limits(net_min=0.3, max_style_exposure_sigma=0.1)
    original = optimizer._run_solver
    solved: list[int] = []

    def fake(problem: cp.Problem, solver: str, **settings: Any) -> str:
        if not phase1_solve(problem):
            return original(problem, solver, **settings) if not solved else "solver_error"
        solved.append(1)
        return original(problem, solver, **settings)

    monkeypatch.setattr(optimizer, "_run_solver", fake)
    monkeypatch.setattr(optimizer, "_clean", lambda *args: (None, ()))
    out = run([weight_pod("a", long_book(6, 0.1), budget=1.0)], model, config=config_with(limits))
    assert out.report.status == OptimizerStatus.KEPT_BOOK


@pytest.mark.parametrize(
    ("kind", "seed"), [("accept", 88), ("accept", 1045), ("accept", 1445), ("tight", 333)]
)
def test_b2_the_worlds_no_solver_finished_are_not_kept(kind: str, seed: int) -> None:
    if kind == "accept":
        world = seeded_world(seed)
        out = solve_world(world)
        truth, weights = world_oracle(world), dict(out.target.weights)
    else:
        model, limits, mk, pods, book = random_infeasible(seed)
        out = run(pods, model, mk=mk, config=config_with(limits))
        truth, weights = oracle_of(model, limits, mk, book), dict(out.target.weights)
    assert out.report.status == OptimizerStatus.RELAXED, out.report.alerts
    assert truth.breaches(weights, relaxed=relaxed_of(out)) == {}


def test_p2_osqp_with_a_pinned_wanted_short_solves_and_says_it_approximates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Two pods hold the same longs, a third wants shorts that are barred: the longs alone
    break the vol cap, and scaling them is not the closest book to the request."""
    model = two_stock_world()
    longs = {"S000": 0.1, "S001": 0.08, "S002": 0.06}
    shorts = {"S003": -0.1, "S004": -0.08}
    flags = {**dict.fromkeys(model.symbols, True), **dict.fromkeys(shorts, False)}
    mk = market(model.symbols, shortable=flags)
    config = cfg(target_vol_annual=0.6 * vol_of(model, longs))
    pods = [
        weight_pod("a", longs, budget=0.4),
        weight_pod("b", longs, budget=0.4),
        weight_pod("c", shorts, budget=0.2),
    ]
    iterations = spy_iterations(monkeypatch)
    out = run(pods, model, mk=mk, config=with_solvers(config, "OSQP"))
    assert out.report.status == OptimizerStatus.OPTIMAL
    assert alerts_with(out, "approximation")
    assert iterations and max(iterations) < 20_000  # far under the cap, on any platform


def spy_iterations(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """The iteration count of every solve that reports one."""
    original = optimizer._run_solver
    seen: list[int] = []

    def fake(problem: cp.Problem, solver: str, **settings: Any) -> str:
        status = original(problem, solver, **settings)
        if status == "optimal":
            seen.append(problem.solver_stats.num_iters)
        return status

    monkeypatch.setattr(optimizer, "_run_solver", fake)
    return seen


def dust_after_phase1(monkeypatch: pytest.MonkeyPatch, held: bool) -> OptimizerResult:
    """Six held names of 0.1 must come down to 0.4 gross, so turnover is relaxed to the least
    that does it. The netting answer is replaced by one that also holds `S006` below the
    minimum (bought from nothing, or `held` already), and the re-solve without it fails at
    every solver."""
    model = styled_model()
    limits = loose_limits(max_gross=0.4, max_turnover=0.05, min_position=FLOOR)
    book = long_book(6, 0.1)
    wanted = {**book, "S006": 0.0033}
    if held:
        book = {**book, "S006": 0.002}
        answer = {**long_book(6, (0.4 - 0.002) / 6), "S006": 0.002}
    else:
        answer = {**long_book(6, (0.4 - 1e-6) / 6), "S006": 1e-6}
    original = optimizer._run_solver
    mains: list[str] = []

    def fake(problem: cp.Problem, solver: str, **settings: Any) -> str:
        if phase1_solve(problem):
            return original(problem, solver, **settings)
        mains.append(solver)
        if len(mains) > 2:  # the infeasible one, the answer, then every re-solve fails
            return "solver_error"
        status = original(problem, solver, **settings)
        if len(mains) == 2:
            (w,) = problem.variables()
            w.save_value(np.array([answer.get(s, 0.0) for s in STOCKS12[:7]]))
        return status

    monkeypatch.setattr(optimizer, "_run_solver", fake)
    pod = weight_pod("a", wanted, budget=1.0, book=book)
    return run([pod], model, config=config_with(limits))


def test_b4_in_a_relaxed_fund_a_small_name_not_held_is_dropped_without_a_solve(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    out = dust_after_phase1(monkeypatch, held=False)
    assert out.report.status == OptimizerStatus.RELAXED, out.report.alerts
    assert "S006" not in out.target.weights
    assert out.report.dust == ("S006",) and out.report.dust_kept == ()
    assert alerts_with(out, "dust kept") == []


def test_b4_a_small_name_the_fund_holds_on_that_side_is_kept(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    out = dust_after_phase1(monkeypatch, held=True)
    assert out.report.status == OptimizerStatus.RELAXED, out.report.alerts
    assert out.target.weights["S006"] == pytest.approx(0.002)
    assert out.report.dust_kept == ("S006",) and out.report.dust == ()
    assert out.report.solver == "CLARABEL" and out.report.dust_gross == {"a": 0.0}
    assert alerts_with(out, "dust kept", "fund", "S006")


def request_needing_its_dust() -> tuple[RiskModel, dict[str, float]]:
    """A standing request equal to the book: without its 0.24% names the net floor is missed."""
    model = risk_model(25, seed=3)
    book = {**long_book(5, 0.02), **{f"S{i:03d}": 0.0024 for i in range(5, 25)}}
    return model, book


@pytest.mark.parametrize(
    ("limits", "order"),
    [
        ({"net_min": 0.12}, ()),
        ({"net_min": 0.12, "max_turnover": 0.04}, ("style",)),
    ],
    ids=["hard", "turnover_outside_the_order"],
)
def test_b5_a_request_that_needs_its_dust_is_the_answer(
    limits: dict[str, float], order: tuple[str, ...]
) -> None:
    model, book = request_needing_its_dust()
    config = cfg(min_position=FLOOR, **limits)
    if order:
        config = with_order(config, *order)
    out = run([standing_pod("a", book, book=book, budget=1.0)], model, config=config)
    assert out.report.status == OptimizerStatus.OPTIMAL, out.report.alerts
    assert dict(out.target.weights) == book
    assert out.report.dust_kept == tuple(f"S{i:03d}" for i in range(5, 25))
    assert out.report.dust == () and out.report.turnover == 0.0
    assert alerts_with(out, "dust kept", "request")


def test_b6_the_level_1_alert_says_it_is_the_pods_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    out = level1_dust_fails(monkeypatch)
    assert alerts_with(out, "pod v:", "dust kept", "pod's request", "the fund drops")


def level1_dust_fails(monkeypatch: pytest.MonkeyPatch) -> OptimizerResult:
    model = diagonal_model([1e-4] * 10)
    mu = {f"S{i:03d}": 0.4 if i < 5 else 0.006 for i in range(10)}
    original = optimizer._run_solver
    calls: list[str] = []

    def fake(problem: cp.Problem, solver: str, **settings: Any) -> str:
        level = structlog.contextvars.get_contextvars()["optimizer_level"]
        first = not calls
        if level == 1:
            calls.append(solver)
        return original(problem, solver, **settings) if level != 1 or first else "solver_error"

    monkeypatch.setattr(optimizer, "_run_solver", fake)
    return run([view_pod("v", mu, budget=1.0)], model, config=dusty(target_vol_annual=0.05))


def test_b7_dust_gross_does_not_count_what_an_adv_cap_took() -> None:
    model = two_stock_world()
    adv = {**dict.fromkeys(model.symbols, 1e12), "S004": 0.002 * 1e7 / 0.3}  # a cap of 0.2%
    out = run(
        [weight_pod("a", {"S000": 0.03, "S004": 0.03}, budget=1.0)],
        model,
        mk=market(model.symbols, adv=adv),
        config=dusty(),
    )
    assert dict(out.target.weights) == {"S000": pytest.approx(0.03)}
    assert out.report.dust == ("S004",)
    assert out.report.dust_gross["a"] == pytest.approx(0.002, abs=2e-6)
    assert alerts_with(out, "dust took") == []


def test_p3_several_dust_passes_each_pinning_what_the_last_left(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The netting's answers are replaced so that each pass leaves one more small name."""
    model = two_stock_world()
    answers = {4: [0.1, 0.05, 0.02, 0.002], 3: [0.1, 0.05, 0.002], 2: [0.1, 0.002]}
    original = optimizer._run_solver
    calls: list[int] = []

    def fake(problem: cp.Problem, solver: str, **settings: Any) -> str:
        calls.append(1)
        if len(calls) > 6:
            return "solver_error"
        status = original(problem, solver, **settings)
        (w,) = problem.variables()
        if w.size in answers:
            w.save_value(np.array(answers[w.size]))
        return status

    monkeypatch.setattr(optimizer, "_run_solver", fake)
    wanted = {"S000": 0.2, "S001": 0.05, "S002": 0.05, "S003": 0.05}
    pod = weight_pod("a", wanted, budget=1.0)
    out = run([pod], model, config=dusty(max_gross=0.2))
    assert out.report.status == OptimizerStatus.OPTIMAL
    assert len(calls) == 4  # three passes, each keeping the pins before it
    assert out.report.dust == ("S001", "S002", "S003") and out.report.dust_kept == ()
    assert dict(out.target.weights) == {"S000": pytest.approx(0.2, abs=1e-4)}


def test_p3_a_seeded_world_with_several_dust_passes_ends_clean() -> None:
    out = solve_world(seeded_world(10))
    assert out.report.status == OptimizerStatus.OPTIMAL
    assert sum(a.startswith("fund:") for a in out.report.solver_attempts) >= 3
    assert small_names(out.target.weights) == [] and out.report.dust_kept == ()


def test_p3_pins_that_empty_the_book_under_a_net_floor_keep_the_last_book() -> None:
    model = two_stock_world()
    book = long_book(6, 0.0015)
    both = {s: 2 * v for s, v in book.items()}
    pods = [weight_pod("a", book, budget=0.5), weight_pod("b", book, budget=0.5)]
    config = dusty(net_min=0.01, target_vol_annual=0.75 * vol_of(model, both))
    out = run(pods, model, config=config)
    assert out.report.status == OptimizerStatus.OPTIMAL
    assert out.report.dust_kept == tuple(book) and out.report.dust == ()
    assert math.fsum(out.target.weights.values()) >= 0.01
    assert alerts_with(out, "dust kept", "fund")


def test_p3_a_re_solve_that_is_infeasible_keeps_the_last_book() -> None:
    """The vol cut takes four names below the floor; without them the net floor is out of
    reach of `S000` alone."""
    model = diagonal_model([1e-4] * 5)
    wanted = {"S000": 0.05, **{f"S{i:03d}": 0.003 for i in range(1, 5)}}
    config = dusty(net_min=0.04, target_vol_annual=0.75 * vol_of(model, wanted))
    out = run([weight_pod("a", wanted, budget=1.0)], model, config=config)
    assert out.report.status == OptimizerStatus.OPTIMAL
    assert "fund:CLARABEL:infeasible" in out.report.solver_attempts
    assert out.report.dust_kept == ("S001", "S002", "S003", "S004")
    assert alerts_with(out, "dust kept", "fund", "S001")


def test_p3_an_emptied_re_solve_is_judged_at_the_relaxed_limits() -> None:
    """A held long book and shorts wanted: the least turnover closes everything, and the
    empty book left by the dust meets the relaxed turnover, not the true one."""
    model = two_stock_world()
    book = long_book(6, 0.2)
    pod = weight_pod("a", {s: -0.01 for s in book}, book=book, budget=1.0)
    out = run([pod], model, config=dusty(max_turnover=1.0))
    assert out.report.status == OptimizerStatus.RELAXED, out.report.alerts
    assert dict(out.target.weights) == {} and out.report.dust_kept == ()
    assert alerts_with(out, "dust kept") == []


def test_p4_each_style_takes_its_own_slack() -> None:
    model = styled_model(value_of=[0.5] * 12)
    limits = loose_limits(net_min=0.3, max_style_exposure_sigma=0.1)
    out = run([weight_pod("a", long_book(12, 0.05), budget=1.0)], model, config=config_with(limits))
    expected = {"style:momentum": 0.3, "style:value": 0.15}
    check_relaxed(out, model, limits, market(model.symbols), {}, expected)


def nine_book_beta_cut(
    model: RiskModel, book: Mapping[str, float], by: float
) -> tuple[float, float]:
    """The beta cap `by` below the book's beta, and the least turnover that meets it (a
    fractional knapsack: sell the highest beta first)."""
    truth = oracle_of(model, loose_limits(), market(model.symbols), {})
    beta = dict(zip(truth.symbols, truth.betas.tolist(), strict=True))
    cap = math.fsum(beta[s] * v for s, v in book.items()) - by
    excess, sold = by + M, 0.0
    for s in sorted(book, key=lambda name: -beta[name]):
        take = min(book[s], excess / beta[s])
        sold, excess = sold + take, excess - take * beta[s]
        if excess <= 1e-15:
            break
    return cap, sold


@pytest.mark.parametrize("case", ["sector", "single", "adv", "beta", "turnover_only_order"])
def test_p6_phase_1_honours_every_hard_family(case: str) -> None:
    model = styled_model()
    book = long_book(9, 0.1)
    mk = market(model.symbols)
    over: dict[str, Any] = {"max_style_exposure_sigma": 5.0}
    pod: Any = held_pod("h", book, budget=1.0)
    order: tuple[str, ...] = ()
    if case == "sector":
        over["max_sector_net"], expected = 0.15, 0.3
    elif case == "single":
        over["max_single_long"], expected = 0.06, 0.36 + 9 * M
        pod = weight_pod("a", book, book=book, budget=1.0)
    elif case == "adv":
        mk = market(model.symbols, adv=0.06 * 1e7 / 0.3)
        expected = 0.36 + 9 * M
        pod = weight_pod("a", book, book=book, budget=1.0)
    elif case == "beta":
        over["beta_max"], expected = nine_book_beta_cut(model, book, 0.05)
    else:
        over["max_style_exposure_sigma"], expected = 0.5, 0.4
        order = ("turnover",)
    config = config_with(loose_limits(max_turnover=0.1, **over))
    if order:
        config = with_order(config, *order)
    out = run([pod], model, mk=mk, config=config)
    assert out.report.status == OptimizerStatus.RELAXED, out.report.alerts
    assert relaxed_of(out) == {"turnover": approx_from(expected)}


def test_p6_a_fund_of_one_name_still_has_its_beta_cap() -> None:
    model = two_stock_world()
    truth = oracle_of(model, loose_limits(), market(model.symbols), {})
    beta = truth.betas[truth.symbols.index("S000")]
    limits = loose_limits(beta_max=0.5 * 0.2 * beta)
    out = run([weight_pod("a", {"S000": 0.2}, budget=1.0)], model, config=config_with(limits))
    assert out.target.weights["S000"] == pytest.approx(0.1, abs=1e-5)
    assert "beta_max" in out.report.binding_constraints


def test_p8_a_relaxed_report_still_says_what_binds_and_who_solved() -> None:
    model, limits, book = turnover_only(1)
    out = held_run(model, limits, book)
    assert out.report.binding_constraints == ("gross",)
    assert out.report.solver == "CLARABEL"
    styled = styled_model()
    limits = loose_limits(max_style_exposure_sigma=0.5, max_turnover=0.1)
    out = held_run(styled, limits, long_book(9, 0.1), "turnover", "style")
    assert "style:momentum" in out.report.binding_constraints


def test_p9_a_held_pod_scaled_below_the_minimum_is_solved_again() -> None:
    model = diagonal_model([1e-4] * 2)
    book = {"S000": 0.004, "S001": 0.004}
    config = dusty(target_vol_annual=0.5 * vol_of(model, book))
    out = run([held_pod("h", book, budget=1.0)], model, config=config)
    assert out.report.pod_books["h"] == {}
    assert out.report.dust == ("S000", "S001")


def test_p9_a_failed_level_1_re_solve_counts_the_dust_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    out = level1_dust_fails(monkeypatch)
    book = out.report.pod_books["v"]
    small = math.fsum(book[s] for s in small_names(book))
    assert out.report.dust_gross["v"] == pytest.approx(small, rel=1e-12)


def test_p9_the_dust_alert_is_logged() -> None:
    model = two_stock_world()
    with capture_logs() as logs:
        run([weight_pod("a", {"S000": 0.008, "S001": 0.0024}, budget=1.0)], model, config=dusty())
    messages = [r["message"] for r in logs if r["event"] == "optimizer.alert"]
    assert any(m.startswith("pod a: dust took") for m in messages) is False
    with capture_logs() as logs:
        run([weight_pod("a", {"S000": 0.004, "S001": 0.0024}, budget=1.0)], model, config=dusty())
    messages = [r["message"] for r in logs if r["event"] == "optimizer.alert"]
    assert any(m.startswith("pod a: dust took") for m in messages)


def test_p9_a_dust_short_that_cannot_be_shorted_is_closed_as_not_shortable() -> None:
    model = two_stock_world()
    pod = weight_pod("a", {"S000": 0.05, "S001": -0.002}, book={"S001": -0.002})
    out = run([pod], model, mk=bars("S001"), config=dusty())
    assert out.report.closed == {"not_shortable": ("S001",)}


def test_p9_a_relaxed_close_out_lists_its_dust() -> None:
    model = two_stock_world()
    pod = weight_pod("a", {"S000": -1e-4}, book=CLOSED_BOOK)
    out = run([pod], model, config=dusty(max_turnover=1.0))
    assert out.report.status == OptimizerStatus.RELAXED
    assert out.report.dust == ("S000",)


def test_p10_a_missing_variable_raises_even_with_an_old_value() -> None:
    problem, w, s = slack_problem()
    s.save_value(np.array([100.0]))
    with pytest.raises(ValueError, match="variable"):
        optimizer._meets(problem, {w: np.array([0.0, 0.0])})


def test_p10_the_held_book_with_its_slacks_disproves_a_false_infeasible(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Zero misses the net floor, so only the held book (value has room to spare: its slack is
    0, not negative) shows that phase 1 is feasible."""
    model = styled_model()
    limits = loose_limits(net_min=0.3, max_style_exposure_sigma=0.1, max_turnover=0.1)
    iterations = spy_iterations(monkeypatch)
    on_phase1_solve(monkeypatch, 1, "infeasible")
    out = held_run(model, limits, long_book(6, 0.1))
    assert "fund:style:SCS:optimal" in out.report.solver_attempts
    assert out.report.status == OptimizerStatus.RELAXED, out.report.alerts
    assert max(iterations) < 20_000


def test_p3_an_emptied_re_solve_of_held_names_passes_at_the_relaxed_turnover() -> None:
    """A gross cap of 3e-6 leaves dust of six held names; turnover is relaxed by just enough
    that selling all of it is allowed. No name is unheld, so only the re-solve can drop them."""
    model = two_stock_world()
    book = long_book(6, 0.1)
    pod = weight_pod("a", book, book=book, budget=1.0)
    out = run([pod], model, config=dusty(max_gross=3 * M, max_turnover=0.1))
    assert out.report.status == OptimizerStatus.RELAXED, out.report.alerts
    assert dict(out.target.weights) == {} and out.report.dust_kept == ()
    assert out.report.dust == tuple(book)


def test_b4_a_held_small_name_stays_even_when_dropping_it_would_pass(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A style is relaxed (the beta floor forces it), turnover is loose, and `S006` has no
    beta and no style: dropping it would pass, but the fund holds it, so it stays."""
    drawn = styled_model()
    x = drawn.x.copy()
    x[6, 0] = 0.0  # no market exposure, and SPY no sector: with a diagonal F, beta 0
    x[6, drawn.factors.index("momentum")] = 0.0
    x[drawn.symbols.index("SPY"), 1:5] = 0.0
    model = dataclasses.replace(drawn, x=x, f=np.diag(np.diag(drawn.f)))
    truth = oracle_of(model, loose_limits(), market(model.symbols), {})
    beta = math.fsum(truth.betas[truth.symbols.index(s)] * 0.1 for s in STOCKS12[:6])
    limits = loose_limits(beta_min=0.5 * beta, max_style_exposure_sigma=0.1, min_position=FLOOR)
    original = optimizer._run_solver
    mains: list[str] = []

    def fake(problem: cp.Problem, solver: str, **settings: Any) -> str:
        if phase1_solve(problem):
            return original(problem, solver, **settings)
        mains.append(solver)
        if len(mains) > 2:
            return "solver_error"
        status = original(problem, solver, **settings)
        if len(mains) == 2:
            (w,) = problem.variables()
            changed = np.array(w.value)
            changed[6] = 0.002
            w.save_value(changed)
        return status

    monkeypatch.setattr(optimizer, "_run_solver", fake)
    wanted = {**long_book(6, 0.1), "S006": 0.0033}
    pod = weight_pod("a", wanted, budget=1.0, book={"S006": 0.002})
    out = run([pod], model, config=config_with(limits))
    assert out.report.status == OptimizerStatus.RELAXED, out.report.alerts
    assert len(mains) == 5  # the infeasible one, the answer, three failed re-solves
    assert out.report.dust_kept == ("S006",)
    assert out.target.weights["S006"] == pytest.approx(0.002)
