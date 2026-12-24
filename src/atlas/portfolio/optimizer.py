"""The portfolio optimiser (Stage 42): one mean-variance solve and the solver chain under it.

Units: weights are fractions of NAV (shorts negative). Expected returns `mu`, costs (`kappa c`,
per unit of weight traded), the borrow rate and volatilities are **annual** fractions.

`solve_mvo` maximises, over the names of a `ConstraintSet`,

    mu'w - sum costs_i |w_i - w0_i| - borrow sum max(-w_i, 0) - tie_break ||w - w0||^2

in one of two forms (plan R2): the **cap form**, `sigma(w) <= cs.vol_cap`, whose dual gives the
effective risk aversion `lambda = dual / (2 cap_used)` (0 when the cap does not bind); and the
**penalty form**, `- lambda w' Sigma w` with `lambda = risk_aversion`.

Every solve goes through `_run_solver`, and every problem through one chain (`_solve_chain`):
solvers are tried in order, and a book is accepted only if the status is `optimal`, it is
finite and it passes the post-check at the true limits (plan R4, R5). OSQP cannot solve the
cone, so in the cap form it bisects on `lambda` until `sigma(w)` is within `vol_tolerance`
below the cap (and then reports that `lambda`). Its probe at `lambda = 0` may not converge; then
a book below the floor is accepted, with `lambda = 0`, once it is within `_SLACK_GAP` of the
optimum.
"""

import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import cvxpy as cp
import numpy as np
import osqp
import pandas as pd

from atlas.core.config import OptimizerConfig
from atlas.core.logging import get_logger
from atlas.core.types.portfolio import Breach
from atlas.portfolio.constraints import (
    _BIND_TOL,
    _MARGIN,
    _ZERO_TOL,
    ConstraintSet,
    check_constraints,
    cvxpy_constraints,
    restrict,
)

_log = get_logger(__name__)

_SNAP_TOL = 1e-7
"""Numerical tolerance (NAV fraction): a solved weight this close to 0, or to the reference
book, is that value (interior-point noise)."""
_TIE_BREAK = 1e-6
"""Numerical constant, not tuned: the weight of `||w - w0||^2` that makes a production solve
with a slack vol cap unique. `solve_mvo` applies it only if asked (`tie_break`)."""

_CLARABEL_SETTINGS: Mapping[str, Any] = {
    "tol_gap_abs": 1e-10,
    "tol_gap_rel": 1e-10,
    "tol_feas": 1e-10,
    "max_threads": 1,  # the default (0) is every core: reruns would not be bit-identical
}
"""Clarabel's tolerances (dimensionless) and thread count. No time limit."""
_SCS_SETTINGS: Mapping[str, Any] = {"eps_abs": 1e-9, "eps_rel": 1e-9, "max_iters": 100_000}
"""SCS's tolerances (it ignores `eps`) and iteration cap. No time limit."""
_OSQP_SETTINGS: Mapping[str, Any] = {
    "eps_abs": 1e-8,
    "eps_rel": 1e-8,
    "max_iter": 200_000,
    "polishing": True,  # OSQP 1.x's name for `polish`
    "adaptive_rho": 1,  # update by iteration count, never by time
    "adaptive_rho_interval": 50,
}
"""OSQP's tolerances (dimensionless), iteration cap and deterministic step-size update."""
_SETTINGS: Mapping[str, Mapping[str, Any]] = {
    "CLARABEL": _CLARABEL_SETTINGS,
    "SCS": _SCS_SETTINGS,
    "OSQP": _OSQP_SETTINGS,
}
_OSQP_MAX_SOLVES = 100
"""The most solves of OSQP's bisection on `lambda` (a count); reaching it is a failure."""
_OSQP_PROBE_MAX_ITER = 20_000
"""OSQP's iteration cap for its first solve, at `lambda = 0` (a count). From about 60 names this
linear problem usually does not converge, so it is only a probe."""
_SLACK_GAP = 2e-5
"""Objective tolerance (annual NAV fraction) after a failed probe: a book below the vol floor
is accepted, with `lambda = 0`, once `lambda (cap^2 - sigma^2)` is at most this. By weak
duality that number bounds how far the book is from the optimum."""

_DEFAULTS = OptimizerConfig()
_SOLVER_ERRORS = (cp.error.SolverError, ValueError, ArithmeticError, osqp.OSQPException)
"""What a solver (or cvxpy on its behalf) raises when it fails. Named, never `Exception`: a
`DCPError` or a `TypeError` is a bug here and must still raise."""

Outcome = Literal["solved", "infeasible", "solver_failed"]
Vector = np.ndarray
Accept = Callable[[Vector], tuple[Vector | None, tuple[Breach, ...]]]


def _run_solver(
    problem: cp.Problem,
    solver: str,
    *,
    max_iter: int | None = None,
    errors: list[str] | None = None,
) -> str:
    """Solve `problem` with `solver` and its fixed settings; the only call to `Problem.solve`.
    `max_iter` replaces the solver's iteration cap; it is for OSQP only (the other solvers name
    their cap differently). Returns the cvxpy status, or
    `"solver_error"` when the solver raises one of `_SOLVER_ERRORS`; the exception's text is
    then appended to `errors`, if given (the chain logs it)."""
    settings = dict(_SETTINGS[solver])
    if max_iter is not None:
        settings["max_iter"] = max_iter
    try:
        problem.solve(solver=solver, **settings)
    except _SOLVER_ERRORS as error:
        if errors is not None:
            errors.append(str(error))
        return "solver_error"
    return str(problem.status)


@dataclass(frozen=True, eq=False)
class _Attempt:
    """What one solver made of one problem: the `status`, the `candidate` (None if it has no
    finite one), `feasible_at(point)`, whether `point` meets every constraint of the problem
    that was solved, `info`, the caller's own number, and `error`, the text of the exception
    the solver raised (None if none)."""

    status: str
    candidate: Vector | None
    feasible_at: Callable[[Vector], bool]
    info: float = 0.0
    error: str | None = None


@dataclass(frozen=True, eq=False)
class _ChainResult:
    """`book` and `solver` are set only when `solved`; `attempts` is one `solver:status` entry
    per try, in order; `info` is the accepted attempt's."""

    outcome: Outcome
    book: Vector | None
    solver: str | None
    attempts: tuple[str, ...]
    info: float = 0.0


def _meets(problem: cp.Problem, variable: cp.Variable, point: Vector) -> bool:
    """Whether `point` satisfies every constraint of `problem`, margins included."""
    variable.value = point
    return all(bool(c.value(1e-9)) for c in problem.constraints)


def _finite(values: Any) -> Vector | None:
    if values is None:
        return None
    array = np.array(values, dtype="float64")
    return array if np.isfinite(array).all() else None


def _clean(
    candidate: Vector,
    lower: Vector,
    upper: Vector,
    reference: Vector,
    check: Callable[[Vector], tuple[Breach, ...]],
) -> tuple[Vector | None, tuple[Breach, ...]]:
    """The clean-up of an accepted solve (plan R4.4): clip to the exact box, snap to 0 and then
    to `reference` where that lies in the box, and post-check. If the snapped book fails, the
    clipped one is tried. Returns `(book, ())`, or `(None, breaches)` if neither passes. A
    returned book has no minus zero."""
    clipped = np.clip(candidate, lower, upper)
    snapped = clipped.copy()
    snapped[(np.abs(snapped) <= _SNAP_TOL) & (lower <= 0.0) & (upper >= 0.0)] = 0.0
    near = (np.abs(snapped - reference) <= _SNAP_TOL) & (lower <= reference) & (reference <= upper)
    snapped[near] = reference[near]
    if not check(snapped):
        return snapped + 0.0, ()  # x + 0.0 turns -0.0 into 0.0
    breaches = check(clipped)
    return (clipped + 0.0, ()) if not breaches else (None, breaches)


def _solve_chain(
    solvers: Sequence[str],
    attempt: Callable[[str], _Attempt],
    accept: Accept,
    known_points: Sequence[Vector],
    *,
    labels: Mapping[str, str],
) -> _ChainResult:
    """Try `solvers` in order on one problem (it knows nothing about what the problem is).

    `attempt(solver)` builds and solves that solver's form; `accept(candidate)` returns the book
    or the breaches. Anything but an `optimal`, finite candidate that passes is logged as
    `optimizer.solver_failed` with `labels` and the next solver is tried. An `infeasible` is a
    failure when one of `known_points` meets the problem, else it is the answer at once.
    No solver at all raises `ValueError`.
    """
    if not solvers:
        raise ValueError("at least one solver is needed")
    attempts: list[str] = []
    for solver in solvers:
        result = attempt(solver)
        status = result.status
        breaches: tuple[Breach, ...] = ()
        if status == cp.OPTIMAL:
            candidate = result.candidate
            if candidate is None:
                status = "non_finite"
            else:
                book, breaches = accept(candidate)
                if book is not None:
                    attempts.append(f"{solver}:{status}")
                    return _ChainResult("solved", book, solver, tuple(attempts), result.info)
                status = "post_check_failed"
        elif status == cp.INFEASIBLE and not any(result.feasible_at(p) for p in known_points):
            attempts.append(f"{solver}:{status}")
            return _ChainResult("infeasible", None, None, tuple(attempts))
        attempts.append(f"{solver}:{status}")
        _log.warning(
            "optimizer.solver_failed",
            solver=solver,
            status=status,
            breaches=[b.limit for b in breaches],
            breach_detail=[
                {"limit": b.limit, "value": b.value, "threshold": b.threshold} for b in breaches
            ],
            error=result.error,
            **labels,
        )
    return _ChainResult("solver_failed", None, None, tuple(attempts))


@dataclass(frozen=True, eq=False)
class MVOSolution:
    """One mean-variance solve. `weights`: NAV fractions over every name of the constraint set,
    pinned ones exactly 0.0 (None unless `solved`). `vol`: annual, of those weights.
    `risk_aversion`: the effective `lambda` (cap form: 0 when the cap does not bind), or the
    one given (penalty form). `objective`: the module's objective at `weights`, over every name,
    with `- lambda w' Sigma w` in the penalty form. `solver`: None when no solve was needed.
    `attempts`: `solver:status` per try."""

    outcome: Outcome
    weights: pd.Series | None
    vol: float | None
    risk_aversion: float | None
    objective: float | None
    solver: str | None
    attempts: tuple[str, ...]


def _per_name(values: pd.Series, symbols: Sequence[str], what: str) -> Vector:
    """`values` over `symbols`; a missing, repeated or non-finite entry raises `ValueError`."""
    if values.index.has_duplicates:
        raise ValueError(f"duplicate symbols in {what}")
    missing = sorted(set(symbols) - set(values.index))
    if missing:
        raise ValueError(f"{what} has no value for {missing[:10]}")
    out = values.reindex(list(symbols)).to_numpy(dtype="float64")
    if not np.isfinite(out).all():
        raise ValueError(f"{what} must be finite")
    return out


def _validate(
    cs: ConstraintSet,
    risk_aversion: float | None,
    borrow: float,
    tie_break: float,
    solvers: Sequence[str],
    vol_tolerance: float,
) -> None:
    if (cs.vol_cap is None) == (risk_aversion is None):
        raise ValueError("exactly one of the set's vol cap and risk_aversion is needed")
    if cs.vol_cap is not None and cs.vol_cap <= _ZERO_TOL:
        raise ValueError(f"the vol cap must be positive, got {cs.vol_cap}")
    if risk_aversion is not None and not (math.isfinite(risk_aversion) and risk_aversion > 0):
        raise ValueError(f"risk_aversion must be finite and positive, got {risk_aversion}")
    if not (math.isfinite(borrow) and borrow >= 0):
        raise ValueError(f"borrow must be finite and not negative, got {borrow}")
    if not (math.isfinite(tie_break) and tie_break >= 0):
        raise ValueError(f"tie_break must be finite and not negative, got {tie_break}")
    if not (math.isfinite(vol_tolerance) and 0 < vol_tolerance < 1):
        raise ValueError(f"vol_tolerance must be in (0, 1), got {vol_tolerance}")
    unknown = sorted(set(solvers) - set(_SETTINGS))
    if unknown or not solvers:
        raise ValueError(f"solvers must be a non-empty list of {sorted(_SETTINGS)}, got {unknown}")
    if not np.isfinite(cs.w0).all():
        raise ValueError("w0 must be finite")


def solve_mvo(
    mu: pd.Series,
    cs: ConstraintSet,
    *,
    risk_aversion: float | None = None,
    costs: pd.Series | None = None,
    borrow: float = 0.0,
    tie_break: float = 0.0,
    pinned: frozenset[str] = frozenset(),
    solvers: Sequence[str] = _DEFAULTS.solvers,
    vol_tolerance: float = _DEFAULTS.vol_tolerance,
) -> MVOSolution:
    """Maximise the module's objective over `cs`, starting from the book `cs.w0`.

    `mu` and `costs` (annual, `kappa c` per unit of weight traded; None = none) need every name
    of `cs`; `borrow` is the annual rate charged on short weight. `pinned` names, and names
    whose exact box is {0}, are held at exactly 0 and are not variables; their closing trades
    count in turnover and in the objective. Exactly one of `cs.vol_cap` (above 0) and
    `risk_aversion` is needed.

    A bad input raises `ValueError` before any solve. A family with no cvxpy form raises
    `NotImplementedError`. No solve is needed, and `solver` is None, when every name is pinned.
    Infeasibility and the failure of every solver are outcomes, not exceptions.

    Two limits of the numbers: `lambda` is not reliable at vol caps of about 1e-3 (annual) and
    below; and a `vol_tolerance` near 1e-7 is finer than OSQP's bisection can reach, so OSQP
    then always ends in `bisection_limit` (it fails safe).
    """
    _validate(cs, risk_aversion, borrow, tie_break, solvers, vol_tolerance)
    mu_all = _per_name(mu, cs.symbols, "mu")
    costs_all = (
        np.zeros(len(cs.symbols)) if costs is None else _per_name(costs, cs.symbols, "costs")
    )
    if (costs_all < 0).any():
        raise ValueError("costs must not be negative")

    closed = frozenset(
        s for s, low, high in zip(cs.symbols, cs.lower, cs.upper, strict=True) if low == high == 0.0
    )
    free = restrict(cs, pinned | closed)
    keep = np.isin(cs.symbols, free.symbols)
    mu_free, costs_free = mu_all[keep], costs_all[keep]

    def full(book: Vector) -> pd.Series:
        out = np.zeros(len(cs.symbols))
        out[keep] = book
        return pd.Series(out, index=pd.Index(cs.symbols, name="symbol"))

    def solution(
        book: Vector, lam: float, solver: str | None, attempts: tuple[str, ...]
    ) -> MVOSolution:
        weights = full(book)
        w = weights.to_numpy()
        vol = cs.form.vol(w)
        trade = w - cs.w0
        value = float(mu_all @ w - costs_all @ np.abs(trade))
        value -= borrow * float(np.maximum(-w, 0.0).sum()) + tie_break * float(trade @ trade)
        if risk_aversion is not None:
            value -= risk_aversion * vol * vol
        return MVOSolution("solved", weights, vol, lam, value, solver, attempts)

    def failed(outcome: Outcome, attempts: tuple[str, ...]) -> MVOSolution:
        return MVOSolution(outcome, None, None, None, None, None, attempts)

    if not free.symbols:
        if check_constraints(full(np.zeros(0)), cs):
            return failed("infeasible", ())
        lam = risk_aversion if risk_aversion is not None else 0.0
        return solution(np.zeros(0), lam, None, ())

    form = free.form

    def objective(w: cp.Variable) -> cp.Expression:
        out: cp.Expression = mu_free @ w
        if costs_free.any():
            out = out - cp.sum(cp.multiply(costs_free, cp.abs(w - free.w0)))
        if borrow > 0:
            out = out - borrow * cp.sum(cp.pos(-w))
        if tie_break > 0:
            out = out - tie_break * cp.sum_squares(w - free.w0)
        return out

    def variance(w: cp.Variable) -> cp.Expression:
        return cp.sum_squares((form.g @ form.x.T) @ w) + cp.sum_squares(
            cp.multiply(form.specific_vol, w)
        )

    def conic(solver: str) -> _Attempt:
        w = cp.Variable(len(free.symbols))
        families = cvxpy_constraints(w, free)
        goal = objective(w)
        if risk_aversion is not None:
            goal = goal - risk_aversion * variance(w)
        problem = cp.Problem(cp.Maximize(goal), [c for group in families.values() for c in group])
        errors: list[str] = []
        status = _run_solver(problem, solver, errors=errors)
        candidate = _finite(w.value)
        lam = risk_aversion if risk_aversion is not None else 0.0
        if free.vol_cap is not None and status == cp.OPTIMAL and candidate is not None:
            dual = families["vol"][0].dual_value
            value = None if dual is None else float(np.squeeze(dual))
            if value is None or not math.isfinite(value):
                status = "no_dual"  # no lambda to report: a failed solver
            else:
                lam = max(value, 0.0) / (2.0 * free.vol_cap * (1.0 - _MARGIN))
        error = errors[-1] if errors else None
        return _Attempt(status, candidate, lambda p: _meets(problem, w, p), lam, error)

    def penalised() -> _Attempt:
        """OSQP's QP form: the penalty at a `lambda`, bisected in the cap form (plan R5)."""
        w = cp.Variable(len(free.symbols))
        families = cvxpy_constraints(w, free, drop=frozenset({"vol"}))
        lam = cp.Parameter(nonneg=True)
        problem = cp.Problem(
            cp.Maximize(objective(w) - lam * variance(w)),
            [c for group in families.values() for c in group],
        )

        errors: list[str] = []

        def feasible_at(point: Vector) -> bool:
            return _meets(problem, w, point)

        def at(value: float, max_iter: int | None = None) -> tuple[str, Vector | None]:
            lam.value = value
            status = _run_solver(problem, "OSQP", max_iter=max_iter, errors=errors)
            return status, _finite(w.value) if status == cp.OPTIMAL else None

        def done(status: str, x: Vector | None, value: float) -> _Attempt:
            return _Attempt(status, x, feasible_at, value, errors[-1] if errors else None)

        if free.vol_cap is None:
            assert risk_aversion is not None  # exactly one of the two (checked)
            status, x = at(risk_aversion)
            return done(status, x, risk_aversion)

        cap_used = free.vol_cap * (1.0 - _MARGIN)
        floor = (1.0 - vol_tolerance) * free.vol_cap
        status, x = at(0.0, _OSQP_PROBE_MAX_ITER)
        failed_probe = status in (cp.USER_LIMIT, cp.OPTIMAL_INACCURATE)
        if not failed_probe and (x is None or form.vol(x) <= cap_used):
            return done(status, x, 0.0)
        low: float | None = None
        high: float | None = None
        value, solves = 1.0, 1
        while solves < _OSQP_MAX_SOLVES:
            status, x = at(value)
            solves += 1
            if x is None:
                return done(status, x, value)
            vol = form.vol(x)
            if floor <= vol <= cap_used:
                return done(status, x, value)
            if failed_probe and vol < floor and value * (cap_used**2 - vol**2) <= _SLACK_GAP:
                return done(status, x, 0.0)
            if vol > cap_used:
                low = value
            else:
                high = value
            if low is None:
                assert high is not None
                value = high / 2.0
            elif high is None:
                value = low * 2.0
            else:
                value = math.sqrt(low * high)
        return done("bisection_limit", None, value)

    def attempt(solver: str) -> _Attempt:
        return penalised() if solver == "OSQP" else conic(solver)

    def check(book: Vector) -> tuple[Breach, ...]:
        return check_constraints(full(book), cs)

    def accept(candidate: Vector) -> tuple[Vector | None, tuple[Breach, ...]]:
        return _clean(candidate, free.lower, free.upper, free.w0, check)

    result = _solve_chain(
        solvers,
        attempt,
        accept,
        (np.zeros(len(free.symbols)), np.array(free.w0)),
        labels={"problem": "mvo"},
    )
    if result.book is None:
        return failed(result.outcome, result.attempts)
    lam = result.info
    if risk_aversion is None and result.solver != "OSQP":
        assert cs.vol_cap is not None
        if cs.form.vol(full(result.book).to_numpy()) < cs.vol_cap * (1.0 - _MARGIN) * (
            1.0 - _BIND_TOL
        ):
            lam = 0.0
    return solution(result.book, lam, result.solver, result.attempts)
