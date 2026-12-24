"""Stage 42, the brief's Verify file. Task 6: `solve_mvo` against its closed forms, and the
solver chain under it (plan R2-R5). Every solved book is judged by the independent `Oracle`, and
its reported objective and vol are recomputed here on the dense annual covariance."""

import dataclasses
import math
from collections.abc import Callable, Mapping, Sequence
from typing import Any

import clarabel
import cvxpy as cp
import numpy as np
import osqp
import pandas as pd
import pytest
import scs
from opt_world import (
    Oracle,
    config_with,
    diagonal_model,
    loose_limits,
    market,
    risk_model,
    sector_labels,
)
from structlog.testing import capture_logs

from atlas.core.config import PodMandate
from atlas.portfolio import optimizer
from atlas.portfolio.constraints import (
    ConstraintSet,
    active_constraints,
    build_constraint_set,
    check_constraints,
)
from atlas.portfolio.optimizer import MVOSolution, solve_mvo
from atlas.quant.risk_model.factor_model import MARKET, RiskModel

M = 1e-6
"""The margin the solver's caps are moved in by (plan R4)."""
CAP = 0.05
ALL_SOLVERS = ("CLARABEL", "SCS", "OSQP")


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
    return build_constraint_set(
        model.symbols if symbols is None else symbols,
        model,
        mk if mk is not None else market(model.symbols),
        w0=pd.Series(dict(w0 or {}), dtype="float64"),
        config=config_with(),
        vol_cap=cap,
        mandate=mandate if mandate is not None else PodMandate(max_gross=max_gross),
        **kw,
    )


def series(cs: ConstraintSet, values: Any) -> pd.Series:
    """`values` (a number for every name, or one per name in order) over the set's names."""
    return pd.Series(values, index=list(cs.symbols), dtype="float64")


def oracle_for(model: RiskModel, cs: ConstraintSet) -> Oracle:
    mk = market(model.symbols)
    return Oracle(
        model,
        mk.nav,
        mk.adv_usd.to_dict(),
        mk.shortable.to_dict(),
        loose_limits(max_gross=cs.gross),
        labels=sector_labels(sum(s.startswith("S0") for s in model.symbols)),
        w0=dict(zip(cs.symbols, cs.w0.tolist(), strict=True)),
        vol_cap=cs.vol_cap,
        turnover_offset=cs.turnover_offset,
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


def boxed(model: RiskModel, lows: Mapping[str, float], **kw: Any) -> ConstraintSet:
    lower = pd.Series(-1.0, index=list(model.symbols))
    upper = pd.Series(1.0, index=list(model.symbols))
    for symbol, low in lows.items():
        lower[symbol] = low
    return build(model, box=(lower, upper), **kw)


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


def slack_pod(n: int, seed: int) -> tuple[RiskModel, np.ndarray, ConstraintSet]:
    """A large pod (model seed `seed`, mu seed `seed + 1`) whose gross cap binds and whose vol
    cap of 10% is slack."""
    model, mu = large_pod(n, seed, seed + 1)
    return model, mu, build(model, cap=0.1, mandate=PodMandate(max_gross=1.0, max_weight=0.05))


@pytest.mark.parametrize(("n", "seed"), [(60, 2), (120, 1)])
def test_i_osqp_solves_a_large_pod_with_gross_binding_and_the_vol_cap_slack(
    n: int, seed: int
) -> None:
    """Rule for the fixtures: `seed` is the first of 1, 2, ... whose `slack_pod` OSQP alone
    solves. It does not solve every such pod (see the next test)."""
    model, mu, cs = slack_pod(n, seed)
    kw = production_terms(cs)
    best = solve(model, cs, mu, **kw)
    active = active_constraints(best.weights, cs)
    assert "gross" in active and "vol" not in active
    sol = solve(model, cs, mu, solvers=("OSQP",), **kw)
    assert sol.solver == "OSQP" and sol.attempts == ("OSQP:optimal",)
    assert sol.risk_aversion == 0.0
    assert best.objective is not None and sol.objective is not None
    assert best.objective - 2e-5 - 1e-7 <= sol.objective <= best.objective + 1e-7


def test_i_osqp_returns_no_book_when_the_slack_stop_is_out_of_its_reach() -> None:
    """Fails safe: seed 1 at 60 names. OSQP stops converging at a `lambda` above the one the
    slack stop needs."""
    model, mu, cs = slack_pod(60, 1)
    with capture_logs() as logs:
        sol = solve(model, cs, mu, solvers=("OSQP",), **production_terms(cs))
    assert sol.outcome == "solver_failed" and sol.weights is None
    assert sol.attempts == ("OSQP:user_limit",)
    (entry,) = [e for e in logs if e["event"] == "optimizer.solver_failed"]
    assert (entry["solver"], entry["status"]) == ("OSQP", "user_limit")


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


def test_a_fund_level_set_waits_for_the_cvxpy_forms_of_its_families() -> None:
    model, mu = closed_world()
    fund = build_constraint_set(
        model.symbols,
        model,
        market(model.symbols),
        w0=pd.Series(dtype="float64"),
        config=config_with(),
        vol_cap=CAP,
    )
    with pytest.raises(NotImplementedError):
        solve_mvo(series(fund, mu), fund)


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
