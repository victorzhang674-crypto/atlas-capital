"""The portfolio optimiser (Stage 42): the two-level allocation, one mean-variance solve and the
solver chain under them.

Positions below `min_position` are dust: dropped, and the problem solved again, at level 1 and
at level 2.

`optimize` sizes each pod alone inside its own risk budget (level 1), adds the pod books up and
projects the sum onto the fund limits, only ever shrinking it (level 2). When the fund problem
has no solution the soft limits (turnover, styles) are relaxed in a set order (phase 1: the
smallest slacks); if no solver then finishes the netting, phase 1's own book is the answer. It
returns the target book and a report, or keeps the current book (`KEPT_BOOK`) when no
relaxation helps or every solver fails before there is a book.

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
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from functools import partial
from typing import Any, Literal

import cvxpy as cp
import numpy as np
import osqp
import pandas as pd
import structlog

from atlas.core.calendar import TradingCalendar
from atlas.core.config import AtlasConfig, OptimizerConfig, PodMandate, load_config
from atlas.core.errors import DataError, LookAheadError
from atlas.core.logging import get_logger
from atlas.core.types.instruments import normalize_symbol
from atlas.core.types.portfolio import (
    Breach,
    OptimizerReport,
    OptimizerStatus,
    PodStatus,
    Relaxation,
    TargetPortfolio,
)
from atlas.portfolio.constraints import (
    _BIND_TOL,
    _MARGIN,
    _ZERO_TOL,
    ConstraintSet,
    MarketInputs,
    _upper_inward,
    active_constraints,
    build_constraint_set,
    check_constraints,
    cvxpy_constraints,
    restrict,
    soft_expressions,
)
from atlas.portfolio.vol_target import (
    _BUDGET_TOL,
    benchmark_betas,
    ex_ante_vol,
    pod_vol_budgets,
    target_vol,
)
from atlas.quant.regime.state import RegimeState
from atlas.quant.risk_model.factor_model import RiskModel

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


def _meets(problem: cp.Problem, values: Mapping[cp.Variable, Vector]) -> bool:
    """Whether the point `values` satisfies every constraint of `problem`, margins included.
    Every variable of the problem must be in `values` (else `ValueError`), so no slack or
    weight left over from an earlier solve is judged."""
    missing = [v.name() for v in problem.variables() if v not in values]
    if missing:
        raise ValueError(f"no value for the variable(s) {missing}")
    for variable, value in values.items():
        variable.value = value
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

    A bad input raises `ValueError` before any solve. No solve is needed, and `solver` is None,
    when every name is pinned. Infeasibility and the failure of every solver are outcomes, not
    exceptions.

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
        return _Attempt(status, candidate, lambda p: _meets(problem, {w: p}), lam, error)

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
            return _meets(problem, {w: point})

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


# The two levels (plan R6-R9, R11)


_INPUT_STATUSES = frozenset(
    {
        PodStatus.OPTIMIZED,
        PodStatus.WEIGHTS,
        PodStatus.STANDING,
        PodStatus.FLAT,
        PodStatus.HELD_NO_PROPOSAL,
        PodStatus.HELD_MIXED_PROPOSAL,
        PodStatus.HELD_STALE_WEIGHTS,
        PodStatus.HELD_NO_USABLE_VIEW,
        PodStatus.ZERO_BUDGET,
    }
)
"""The statuses a `PodInput` may have; the other two are outcomes of `optimize`."""
_HELD = frozenset(
    {
        PodStatus.HELD_NO_PROPOSAL,
        PodStatus.HELD_MIXED_PROPOSAL,
        PodStatus.HELD_STALE_WEIGHTS,
        PodStatus.HELD_NO_USABLE_VIEW,
    }
)


@dataclass(frozen=True, eq=False, kw_only=True)
class PodInput:
    """What the optimiser is told about one pod (plan R6 decides it).

    `status`: what the pod wants. `OPTIMIZED` (a view pod: `mu`, annual, and `horizon_days` per
    name), `WEIGHTS` (`weights`, NAV fractions), `STANDING` (not due today: `weights` is its
    last level-1 book in today's weights, its date `proposal_as_of`), `FLAT`, `ZERO_BUDGET` or
    one of the `HELD_*` ones. `budget` is the pod's share of the fund's variance in [0, 1];
    `book` its current weights (NAV fractions). `shrink_only` names may only move toward 0, in
    weight and standing pods too; in a view pod a held name with no `mu` is shrink-only, and in
    a held pod every name is. `closed` maps a
    name to the reason it goes to 0. `alerts` are reported under the pod's name. `book_as_of`
    and `proposal_as_of` (None = no proposal) date the inputs.
    """

    pod: str
    status: PodStatus
    budget: float
    mandate: PodMandate
    book: Mapping[str, float]
    book_as_of: date
    proposal_as_of: date | None
    mu: Mapping[str, float] | None = None
    horizon_days: Mapping[str, float] = field(default_factory=dict)
    shrink_only: frozenset[str] = frozenset()
    weights: Mapping[str, float] | None = None
    closed: Mapping[str, str] = field(default_factory=dict)
    alerts: tuple[str, ...] = ()


@dataclass(frozen=True, eq=False)
class OptimizerResult:
    """`optimize`'s answer: the `target` book, how it was reached (`report`), and each view
    pod's `mu` (annual) and view horizons (sessions), for Stage 43."""

    target: TargetPortfolio
    report: OptimizerReport
    pod_mu: Mapping[str, Mapping[str, float]]
    pod_horizons: Mapping[str, Mapping[str, float]]


@dataclass(frozen=True)
class _Level1:
    """One pod's level-1 result. `book`: its non-zero weights. `vol`: annual. `closed`: name to
    reason. `binding`: the pod caps the book sits on."""

    status: PodStatus
    book: dict[str, float]
    vol_budget: float
    closed: Mapping[str, str]
    vol: float = 0.0
    risk_aversion: float = 0.0
    attempts: tuple[str, ...] = ()
    binding: tuple[str, ...] = ()
    alerts: tuple[str, ...] = ()
    dust: frozenset[str] = frozenset()
    dust_lost: float = 0.0


def _dust(weights: Mapping[str, float], floor: float) -> frozenset[str]:
    """The names of `weights` (NAV fractions) that are positions below `floor`, the minimum
    position (0 turns the rule off)."""
    return frozenset(s for s, v in weights.items() if 0.0 < abs(v) < floor)


def _nonzero(weights: Mapping[str, float]) -> dict[str, float]:
    return {s: float(weights[s]) for s in sorted(weights) if weights[s] != 0.0}


def _as_dict(weights: pd.Series) -> dict[str, float]:
    return {str(s): float(v) for s, v in weights.items()}


def _finite_values(values: Mapping[str, float], what: str) -> None:
    bad = sorted(s for s, v in values.items() if not math.isfinite(v))
    if bad:
        raise ValueError(f"{what} must be finite: {bad[:10]}")


def _check_inputs(
    pods: Sequence[PodInput],
    model: RiskModel,
    market: MarketInputs,
    *,
    as_of: date,
    config: AtlasConfig,
    calendar: TradingCalendar,
) -> int:
    """The fail-safe checks of R11, before any solve; returns the risk model's age in trading
    sessions. The regime is checked by `target_vol`, the budgets by `pod_vol_budgets`."""
    if model.as_of >= as_of:
        raise LookAheadError(
            f"the risk model is dated {model.as_of}, not before the decision day {as_of}"
        )
    age = len(calendar.sessions(model.as_of + timedelta(days=1), as_of))
    limit = config.portfolio.black_litterman.max_model_age_sessions
    if age > limit:
        raise DataError(
            f"the risk model is {age} sessions old (as of {model.as_of}); the limit is {limit}"
        )
    if market.as_of > as_of:
        raise LookAheadError(f"the market inputs are dated {market.as_of}, after {as_of}")
    if market.as_of < as_of:
        raise DataError(f"the market inputs are dated {market.as_of}, not the decision day {as_of}")
    if not (math.isfinite(market.nav) and market.nav > 0):
        raise ValueError(f"nav must be finite and positive, got {market.nav}")
    for p in pods:
        if not p.pod.strip():
            raise ValueError("a pod name must not be blank")
        if any(not reason.strip() for reason in p.closed.values()):
            raise ValueError(f"pod {p.pod!r}: a close reason must not be blank")
        symbols = [*p.book, *(p.weights or {}), *(p.mu or {}), *p.closed, *p.shrink_only]
        for symbol in [*symbols, *p.horizon_days]:
            if normalize_symbol(symbol) != symbol:
                raise ValueError(f"pod {p.pod!r}: {symbol!r} is not in canonical form")
        requests = (PodStatus.OPTIMIZED, PodStatus.WEIGHTS, PodStatus.STANDING, PodStatus.FLAT)
        if p.status in requests and p.proposal_as_of is None:
            raise ValueError(f"pod {p.pod!r}: {p.status} needs proposal_as_of")
        dated = [p.book_as_of] + ([] if p.proposal_as_of is None else [p.proposal_as_of])
        if max(dated) > as_of:
            raise LookAheadError(f"pod {p.pod!r} is dated {max(dated)}, after {as_of}")
        if p.status not in _INPUT_STATUSES:
            raise ValueError(f"pod {p.pod!r}: {p.status} is not an input status")
        if p.status in (PodStatus.WEIGHTS, PodStatus.STANDING) and p.weights is None:
            raise ValueError(f"pod {p.pod!r}: {p.status} needs weights")
        if p.status == PodStatus.OPTIMIZED and p.mu is None:
            raise ValueError(f"pod {p.pod!r}: a view pod needs mu")
        _finite_values(p.book, f"the book of pod {p.pod!r}")
        _finite_values(p.mu or {}, f"mu of pod {p.pod!r}")
        _finite_values(p.weights or {}, f"the weights of pod {p.pod!r}")
        _finite_values(p.horizon_days, f"the horizons of pod {p.pod!r}")
        short = sorted(s for s, h in p.horizon_days.items() if h < 1)
        if short:
            raise ValueError(f"pod {p.pod!r}: horizons must be at least 1 session: {short[:10]}")
    benchmark = config.fund.benchmark
    if benchmark not in model.symbols and any(p.book or p.mu or p.weights for p in pods):
        raise DataError(f"the risk model has no row for the benchmark {benchmark}")
    return age


def _pod_book_vol(model: RiskModel, book: Mapping[str, float], config: AtlasConfig) -> float:
    if not book:
        return 0.0
    return ex_ante_vol(model, pd.Series(dict(book), dtype="float64"), config=config)


def _shortability(market: MarketInputs, symbol: str) -> Literal["yes", "no", "unknown"]:
    flag = market.shortable.get(symbol)
    if flag is None or pd.isna(flag):
        return "unknown"
    return "yes" if flag else "no"


def _mandate_notes(
    held: Mapping[str, float],
    wanted: Mapping[str, float],
    book: Mapping[str, float],
    mandate: PodMandate,
) -> tuple[dict[str, str], list[str]]:
    """What the mandate's sides did to one view or held pod (R6): the held names they forced to
    0 (name to `mandate_side`) and the alerts. `held` is the pod's book; `wanted` the sign of
    each view; `book` its level-1 result."""
    closed: dict[str, str] = {}
    alerts: list[str] = []
    for symbol in sorted(set(held) | set(wanted)):
        now, want = held.get(symbol, 0.0), wanted.get(symbol, 0.0)
        barred_long = not mandate.long_allowed and (now > 0 or want > 0)
        barred_short = not mandate.short_allowed and (now < 0 or want < 0)
        if barred_long or barred_short:
            side = "long" if barred_long else "short"
            alerts.append(f"the mandate bars a {side} position in {symbol}")
            gone = book.get(symbol, 0.0) == 0.0
            if gone and (now > 0 if barred_long else now < 0):
                closed[symbol] = "mandate_side"
    return closed, alerts


def _unmodelled_note(pod: PodInput, known: set[str]) -> list[str]:
    """One alert naming every name the pod holds or wants that the risk model does not cover."""
    parts: dict[str, list[str]] = {}
    for symbol, weight in pod.book.items():
        if weight != 0.0:
            parts.setdefault(symbol, []).append(f"held {weight:g}")
    for symbol, weight in (pod.weights or {}).items():
        if weight != 0.0:
            parts.setdefault(symbol, []).append(f"wanted {weight:g}")
    for symbol in pod.mu or {}:
        parts.setdefault(symbol, []).append("wanted by a view")
    lost = [f"{s} ({', '.join(parts[s])})" for s in sorted(parts) if s not in known]
    return [f"no risk estimate for {', '.join(lost)}"] if lost else []


def _scale_into_caps(
    weights: Mapping[str, float], vol: float, vol_budget: float, max_gross: float
) -> tuple[float, tuple[str, ...]]:
    """The factor `c <= 1` that takes `weights` (NAV fractions, annual `vol`) inside the pod's
    vol budget and gross cap, and which of `gross`, `vol` the scaled book sits on."""
    gross = math.fsum(abs(v) for v in weights.values())
    scale = min(
        1.0,
        vol_budget / vol if vol > 0 else 1.0,
        max_gross / gross if gross > 0 else 1.0,
    )
    caps = (("gross", gross, max_gross), ("vol", vol, vol_budget))
    return scale, tuple(n for n, value, cap in caps if abs(value * scale - cap) <= _BIND_TOL)


def _clip_request(
    wanted: Mapping[str, float], held: Mapping[str, float], mandate: PodMandate
) -> tuple[dict[str, float], dict[str, str], list[str]]:
    """A standing request inside the mandate (`max_weight` and the sides), with the held names
    that forced to 0 (`mandate_side`) and the alerts that name them."""
    out: dict[str, float] = {}
    closed: dict[str, str] = {}
    alerts: list[str] = []
    for symbol, weight in wanted.items():
        if (weight > 0 and not mandate.long_allowed) or (weight < 0 and not mandate.short_allowed):
            alerts.append(
                f"the mandate bars a {'long' if weight > 0 else 'short'} position in {symbol}"
            )
            if held.get(symbol, 0.0) != 0.0:
                closed[symbol] = "mandate_side"
            continue
        cap = mandate.max_weight
        out[symbol] = weight if cap is None else max(-cap, min(cap, weight))
    return out, closed, alerts


def _level1(
    pod: PodInput,
    model: RiskModel,
    market: MarketInputs,
    *,
    vol_budget: float,
    config: AtlasConfig,
) -> _Level1:
    """One pod alone inside its own budget (R6, R7). It reads nothing of the other pods."""
    known = set(model.symbols)
    closed = dict(pod.closed)
    holding = {s for s, v in pod.book.items() if v != 0.0}
    closed |= {s: "unmodelled" for s in sorted(holding - known)}
    held = {s: float(v) for s, v in pod.book.items() if v != 0.0 and s in known}
    notes = _unmodelled_note(pod, known)
    if pod.status == PodStatus.HELD_NO_PROPOSAL and holding and pod.budget > _BUDGET_TOL:
        notes = [*notes, "no usable request today: the pod only holds"]

    def result(status: PodStatus, book: Mapping[str, float], **kw: Any) -> _Level1:
        clean = _nonzero(book)
        vol = _pod_book_vol(model, clean, config)
        mine = {s: r for s, r in closed.items() if s in holding}
        alerts = (*notes, *kw.pop("alerts", ()))
        return _Level1(status, clean, vol_budget, mine, vol=vol, alerts=alerts, **kw)

    if pod.budget <= _BUDGET_TOL or pod.status == PodStatus.ZERO_BUDGET:
        closed |= {s: "zero_budget" for s in held if s not in closed}
        return result(PodStatus.ZERO_BUDGET, {})
    if pod.status == PodStatus.FLAT:
        closed |= {s: "not_proposed" for s in held if s not in closed}
        return result(PodStatus.FLAT, {})
    if pod.status in (PodStatus.WEIGHTS, PodStatus.STANDING):
        assert pod.weights is not None  # checked
        standing = pod.status == PodStatus.STANDING
        wanted = _nonzero({s: v for s, v in pod.weights.items() if s in known and s not in closed})
        side_alerts: list[str] = []
        if standing:
            wanted, forced, side_alerts = _clip_request(wanted, held, pod.mandate)
            closed |= forced
            left_out = sorted(s for s in held if s not in closed and s not in pod.weights)
            side_alerts += [
                f"the standing request does not cover the held name {s}: it is closed"
                for s in left_out
            ]
        else:
            left_out = [s for s in held if s not in closed and s not in wanted]
        closed |= dict.fromkeys(left_out, "not_proposed")
        for symbol in pod.shrink_only & set(wanted):
            now = held.get(symbol, 0.0)
            wanted[symbol] = max(min(0.0, now), min(max(0.0, now), wanted[symbol]))
        wanted = _nonzero(wanted)
        closed |= {s: "not_proposed" for s in held if s not in closed and s not in wanted}
        vol = _pod_book_vol(model, wanted, config)
        scale, binding = _scale_into_caps(wanted, vol, vol_budget, pod.mandate.max_gross)
        book = wanted if scale >= 1.0 else {s: v * scale for s, v in wanted.items()}
        if not standing:
            status = PodStatus.WEIGHTS if scale >= 1.0 else PodStatus.WEIGHTS_SCALED
        else:
            status = PodStatus.STANDING
        return result(status, book, binding=binding, alerts=tuple(side_alerts))

    views = {} if pod.status in _HELD else dict(pod.mu or {})
    names = sorted((set(views) & known | set(held)) - set(closed))
    status = pod.status
    if not names:
        return result(status, {})
    shrink_only = frozenset(s for s in names if s in pod.shrink_only or s not in views)
    w0 = pd.Series({s: held[s] for s in names if s in held}, dtype="float64")
    cs = build_constraint_set(
        names,
        model,
        market,
        w0=w0,
        config=config,
        vol_cap=vol_budget,
        mandate=pod.mandate,
        shrink_only=shrink_only,
    )
    opt = config.portfolio.optimizer
    costs = config.backtest.costs
    one_way = costs.half_spread_bps / 1e4
    periods = config.quant.features.sessions_per_year
    horizon = {
        s: pod.horizon_days.get(s, opt.held_horizon_sessions)
        if s in views and s not in shrink_only
        else opt.held_horizon_sessions
        for s in names
    }
    borrow = opt.borrow_aversion * costs.borrow_gc_annual
    # A shrink-only short earns `-borrow`: its borrow fee never argues for covering it.
    mu = pd.Series(
        {
            s: (-borrow if held.get(s, 0.0) < 0 else 0.0) if s in shrink_only else views[s]
            for s in names
        },
        dtype="float64",
    )
    kappa_c = pd.Series(
        {s: opt.cost_aversion * periods / horizon[s] * one_way for s in names}, dtype="float64"
    )

    def solve(pinned: frozenset[str]) -> MVOSolution:
        return solve_mvo(
            mu,
            cs,
            costs=kappa_c,
            borrow=borrow,
            tie_break=_TIE_BREAK,
            pinned=pinned,
            solvers=opt.solvers,
            vol_tolerance=opt.vol_tolerance,
        )

    solution = solve(frozenset())
    if solution.weights is None:
        kept = {s: v for s, v in held.items() if s not in closed}
        vol = _pod_book_vol(model, kept, config)
        scale, binding = _scale_into_caps(kept, vol, vol_budget, pod.mandate.max_gross)
        note = "every solver failed; the pod keeps its book"
        if scale < 1.0:
            kept = {s: v * scale for s, v in kept.items()}
            note += f", scaled by {scale:.4g} into its caps"
        return result(
            PodStatus.KEPT_SOLVER_FAILED,
            kept,
            attempts=solution.attempts,
            binding=binding,
            alerts=(note,),
        )
    # Dust (R7): names below the minimum are pinned to 0 and the pod solved again, so its vol
    # cap binds on the book it really holds. Each pass pins a new name, so the loop ends.
    attempts = solution.attempts
    pinned: frozenset[str] = frozenset()
    dust_lost = 0.0
    dust_alerts: list[str] = []
    while True:
        assert solution.weights is not None
        book = _as_dict(solution.weights)
        small = _dust(book, config.limits.min_position) - pinned
        if not small:
            break
        again = solve(pinned | small)
        attempts += again.attempts
        if again.weights is None:
            dust_alerts.append(
                "dust kept in the pod's request: the solve without the names below the minimum "
                f"position failed: {', '.join(sorted(small))}; the fund drops those that stay "
                "below it"
            )
            break
        dust_lost += math.fsum(abs(book[s]) for s in small)
        pinned |= small
        solution = again
    assert solution.weights is not None
    active = active_constraints(solution.weights, cs)
    wanted_sides = {s: v for s, v in views.items() if s not in shrink_only and s not in closed}
    wanted_sides = {s: v for s, v in wanted_sides.items() if s in known}
    held_free = {s: v for s, v in held.items() if s not in closed}
    forced, side_alerts = _mandate_notes(held_free, wanted_sides, book, pod.mandate)
    closed |= forced
    return result(
        status,
        book,
        alerts=(*side_alerts, *dust_alerts),
        dust=pinned,
        dust_lost=dust_lost,
        risk_aversion=solution.risk_aversion or 0.0,
        attempts=attempts,
        binding=tuple(n for n in ("gross", "vol") if n in active),
    )


_CONIC = ("CLARABEL", "SCS")
"""The solvers that take the vol cone and the slacks of a phase-1 problem; OSQP does not."""


@dataclass(frozen=True)
class _Netted:
    """Level 2's result: the fund `book` (None = no solution), the solver used (None = none),
    the tries, the fund limits binding, why it failed, and the soft limits relaxed. `dust` maps
    each name dropped as dust to the weight it had when it was pinned."""

    book: dict[str, float] | None
    solver: str | None = None
    attempts: tuple[str, ...] = ()
    binding: tuple[str, ...] = ()
    failure: str = ""
    approximate: bool = False
    relaxations: tuple[Relaxation, ...] = ()
    dust: Mapping[str, float] = field(default_factory=dict)
    alerts: tuple[str, ...] = ()


_INFEASIBLE = "no book meets the fund limits"
_ALL_FAILED = "every solver failed"


def _relaxation(name: str, limit: float, slack: float) -> Relaxation:
    """The soft limit `name` loosened by `slack` (its own units), measured from the limit the
    solver holds (`limit` moved one margin inward), plus one margin so that the solver, held
    one margin inside `relaxed_to`, keeps room."""
    return Relaxation(constraint=name, limit=limit, relaxed_to=limit + slack + _MARGIN)


def _enforced(relaxations: Sequence[Relaxation]) -> dict[str, float]:
    return {r.constraint: r.relaxed_to for r in relaxations}


@dataclass(frozen=True, eq=False)
class _Phase1:
    """Phase 1's result: the `slacks` by report name (measured from the limit the solver holds),
    the last book found (over the names of the set) and its solver, the tries, and why it
    failed (`slacks` None)."""

    slacks: Mapping[str, float] | None
    book: Vector | None = None
    solver: str | None = None
    attempts: tuple[str, ...] = ()
    failure: str = ""


def _smallest_slacks(
    cs: ConstraintSet,
    family: str,
    *,
    dropped: frozenset[str],
    relaxed: Mapping[str, float],
    solvers: Sequence[str],
) -> _Phase1:
    """Phase 1 for one soft `family` (`turnover` or `style`): the smallest slack of each of
    its limits (the limit's units, from the limit one margin inside) with the `dropped`
    families left out, the others at their `relaxed` or true values and every hard limit as in
    the main problem. With several limits (the styles) the largest slack is minimised first,
    then, holding it, their sum (not needed when the largest is nothing)."""
    probe = cp.Variable(len(cs.symbols))
    names = [n for n in soft_expressions(probe, cs) if n.split(":", 1)[0] == family]
    k = len(names)
    if not k:
        return _Phase1({})
    attempts: list[str] = []

    def run(worst: float | None) -> tuple[Vector | None, str | None, str]:
        """`worst` None: minimise the largest slack; else the sum, with each at most `worst`.
        Returns `(book and slacks, solver, failure)`."""
        n = len(cs.symbols)

        def build() -> tuple[cp.Problem, cp.Variable, cp.Variable, cp.Variable]:
            """A fresh problem per solver: a failed solve must leave nothing behind."""
            w, slack, top = cp.Variable(n), cp.Variable(k), cp.Variable()
            soft = soft_expressions(w, cs)
            groups = cvxpy_constraints(w, cs, drop=dropped, relaxed=relaxed)
            constraints = [c for group in groups.values() for c in group]
            constraints += [
                soft[m][0] <= _upper_inward(soft[m][1]) + slack[i] for i, m in enumerate(names)
            ]
            constraints += [slack >= 0, slack <= (top if worst is None else worst + _MARGIN)]
            goal = top if worst is None else cp.sum(slack)
            return cp.Problem(cp.Minimize(goal), constraints), w, slack, top

        def point_of(book: Vector) -> Vector:
            """`book`, the slacks it needs and the largest of them, as one vector."""
            w = cp.Variable(n)
            w.value = book
            found = soft_expressions(w, cs)
            over = [
                max(
                    0.0,
                    float(np.squeeze(np.asarray(found[m][0].value))) - _upper_inward(found[m][1]),
                )
                for m in names
            ]
            return np.concatenate([book, over, [max(over)]])

        def attempt(solver: str) -> _Attempt:
            problem, w, slack, top = build()

            def feasible_at(point: Vector) -> bool:
                values = {w: point[:n], slack: point[n : n + k]}
                if worst is None:  # `top` is a variable of this stage's problem only
                    values[top] = point[n + k]
                return _meets(problem, values)

            errors: list[str] = []
            status = _run_solver(problem, solver, errors=errors)
            candidate = None
            if w.value is not None and slack.value is not None:
                candidate = _finite(np.concatenate([w.value, slack.value]))
            error = errors[-1] if errors else None
            return _Attempt(status, candidate, feasible_at, error=error)

        def accept(candidate: Vector) -> tuple[Vector | None, tuple[Breach, ...]]:
            book = np.clip(candidate[:n], cs.lower, cs.upper)
            weights = pd.Series(book, index=pd.Index(cs.symbols, name="symbol"))
            breaches = tuple(
                b
                for b in check_constraints(weights, cs, relaxed=relaxed)
                if b.limit.split(":", 1)[0] not in dropped
            )
            return (None, breaches) if breaches else (candidate, ())

        known = [point_of(np.zeros(n)), point_of(np.array(cs.w0))]
        result = _solve_chain(solvers, attempt, accept, known, labels={"problem": "phase1"})
        attempts.extend(f"{family}:{a}" for a in result.attempts)
        if result.book is None:
            return None, None, _INFEASIBLE if result.outcome == "infeasible" else _ALL_FAILED
        return result.book, result.solver, ""

    found, solver, failure = run(None)
    n = len(cs.symbols)
    if found is not None and k > 1:
        worst = float(np.maximum(found[n:], 0.0).max())
        if worst > _ZERO_TOL:
            found, solver, failure = run(worst)
    if found is None:
        return _Phase1(None, attempts=tuple(attempts), failure=failure)
    slacks = np.maximum(found[n:], 0.0).tolist()
    book = np.array(found[:n])
    return _Phase1(dict(zip(names, slacks, strict=True)), book, solver, tuple(attempts))


def _relax(
    cs: ConstraintSet, order: Sequence[str], solvers: Sequence[str]
) -> tuple[list[Relaxation] | None, _Phase1]:
    """Phase 1 (R10), one pass from the most important soft family of `order` (given up
    last) to the least; a family's less important ones are left out while it is minimised.
    Returns `(relaxations, last)`: `relaxations` is None when there is no solution; `last`
    holds the last book found, its solver, every attempt and the failure."""
    important_first = tuple(reversed(order))
    probe = soft_expressions(cp.Variable(len(cs.symbols)), cs)
    found: list[Relaxation] = []
    last = _Phase1({})
    attempts: list[str] = []
    for i, family in enumerate(important_first):
        step = _smallest_slacks(
            cs,
            family,
            dropped=frozenset(important_first[i:]),
            relaxed=_enforced(found),
            solvers=solvers,
        )
        attempts += step.attempts
        if step.slacks is None:
            return None, replace(step, attempts=tuple(attempts))
        for name, slack in step.slacks.items():
            if slack > _ZERO_TOL:
                found.append(_relaxation(name, probe[name][1], slack))
        if step.book is not None:
            last = step
    return found, replace(last, attempts=tuple(attempts))


def _empty_book_relaxations(
    breaches: Sequence[Breach], cs: ConstraintSet, order: Sequence[str]
) -> list[Relaxation] | None:
    """For a set with no free name, the relaxations that let the empty book stand, or None
    when it cannot: only `turnover` can be breached by it softly (its closing trades are a
    constant, `cs.turnover_offset` plus the pinned names, so no solver is needed)."""
    if cs.turnover_cap is None or "turnover" not in order:
        return None
    if [b.limit for b in breaches] != ["turnover"]:
        return None
    slack = breaches[0].value - _upper_inward(cs.turnover_cap)
    return [_relaxation("turnover", cs.turnover_cap, slack)]


def _net(
    total: Mapping[str, float],
    current: Mapping[str, float],
    model: RiskModel,
    market: MarketInputs,
    *,
    vol_cap: float,
    config: AtlasConfig,
) -> _Netted:
    """The fund book closest to the pod sum `total` under the fund limits, never adding to it
    (R9). `current` is the fund's book `w0`; `total` must name every pod-book symbol (it may
    be empty). Weights below `_ZERO_TOL` in the sum are 0. When no book meets every limit,
    the soft ones are relaxed in `relaxation_order` (R10).

    Dust (R9): names whose sum is below `min_position` are dropped before any solve (the
    netting box means they can never reach it), and names the netting itself leaves below it
    are pinned and solved again. If such a solve fails, the last accepted book is kept (in a
    relaxed fund the small names it does not hold are dropped first), and if the request only
    meets the limits with its dust, the request is the answer.

    If phase 1 succeeds and no solver finishes the netting problem, phase 1's last book is
    used (it meets every limit, but is not the closest to the request)."""
    names = sorted(total)
    s = pd.Series(
        {n: 0.0 if abs(total[n]) <= _ZERO_TOL else total[n] for n in names}, dtype="float64"
    )
    floor = config.limits.min_position
    dust = _dust(_as_dict(s), floor)
    boxed = s.where(~s.index.isin(dust), 0.0)
    inside = {n: current[n] for n in names if n in current}
    offset = math.fsum(abs(v) for n, v in current.items() if n not in total)
    boxes = partial(
        build_constraint_set,
        names,
        model,
        market,
        w0=pd.Series(inside, dtype="float64"),
        config=config,
        vol_cap=vol_cap,
        turnover_offset=offset,
    )
    cs = boxes(box=(boxed.clip(upper=0.0), boxed.clip(lower=0.0)))
    solvers = config.portfolio.optimizer.solvers
    order = config.portfolio.optimizer.relaxation_order
    conic = [x for x in solvers if x in _CONIC]

    def done(
        book: pd.Series,
        solver: str | None,
        attempts: tuple[str, ...],
        approximate: bool = False,
        relaxations: Sequence[Relaxation] = (),
        pinned_at: Mapping[str, float] | None = None,
        alerts: Sequence[str] = (),
    ) -> _Netted:
        gone = _enforced(relaxations)
        binding = tuple(n for n in active_constraints(book, cs) if n not in gone)
        clean = _nonzero(_as_dict(book))
        return _Netted(
            clean,
            solver,
            attempts,
            binding,
            approximate=approximate,
            relaxations=tuple(relaxations),
            dust={n: float(s[n]) for n in dust} if pinned_at is None else pinned_at,
            alerts=tuple(alerts),
        )

    def kept(attempts: Sequence[str], failure: str, *, solved: bool = True) -> _Netted:
        """No book for the request without its dust (or none at all): the request itself if it
        meets every limit, else the current book."""
        if failure == _INFEASIBLE and dust:
            whole = boxes(box=(s.clip(upper=0.0), s.clip(lower=0.0)))
            if not check_constraints(s, whole):
                text = (
                    "dust kept: the fund keeps the request, because no book without these "
                    f"names below the minimum position meets the limits: {', '.join(sorted(dust))}"
                )
                return done(s, None, tuple(attempts), pinned_at={}, alerts=(text,))
        if solved and not conic:
            failure += "; no conic solver is configured, so nothing can be relaxed"
        return _Netted(None, attempts=tuple(attempts), failure=failure)

    if not check_constraints(boxed, cs):
        return done(boxed, None, ())

    pinned = frozenset(
        n for n, low, high in zip(cs.symbols, cs.lower, cs.upper, strict=True) if low == high == 0.0
    )

    def over_all(book: Vector, keep: np.ndarray) -> pd.Series:
        out = np.zeros(len(cs.symbols))
        out[keep] = book
        return pd.Series(out, index=pd.Index(cs.symbols, name="symbol"))

    free = restrict(cs, pinned)
    if not free.symbols:
        zero = pd.Series(0.0, index=pd.Index(cs.symbols, name="symbol"))
        breaches = check_constraints(zero, cs)
        if not breaches:
            return done(zero, None, ())
        closing = _empty_book_relaxations(breaches, cs, order)
        if closing is None:
            return kept((), _INFEASIBLE, solved=False)
        return done(zero, None, (), relaxations=closing)

    values = s.to_numpy()
    sigma_s = cs.form.vol(values)
    cap_used = vol_cap * (1.0 - _MARGIN)

    def nearest(relaxed: Mapping[str, float], out: frozenset[str]) -> _ChainResult:
        """The netting solve itself with the `out` names at 0, the soft limits at their
        `relaxed` or true values; the result's book is over every name of the set."""
        free = restrict(cs, out)
        keep = np.isin(cs.symbols, free.symbols)
        full = partial(over_all, keep=keep)
        if not free.symbols:
            zero = np.zeros(len(cs.symbols))
            if check_constraints(full(np.zeros(0)), cs, relaxed=relaxed):
                return _ChainResult("infeasible", None, None, ())
            return _ChainResult("solved", zero, None, ())
        wanted, dropped = values[keep], values[~keep]
        form = free.form
        pinned_factor = (form.g @ cs.form.x[~keep].T) @ dropped

        def tracking(w: cp.Variable) -> cp.Expression:
            """The squared tracking error to `s` as a share of its variance (less a
            constant)."""
            diff = w - wanted
            factor = (form.g @ form.x.T) @ diff - pinned_factor
            specific = cp.multiply(form.specific_vol, diff)
            return (cp.sum_squares(factor) + cp.sum_squares(specific)) / sigma_s**2

        def attempt(solver: str) -> _Attempt:
            w = cp.Variable(len(free.symbols))
            scaled = solver == "OSQP"  # OSQP cannot solve the cone: drop it, then scale to it
            families = cvxpy_constraints(
                w, free, drop=frozenset({"vol"}) if scaled else frozenset(), relaxed=relaxed
            )
            problem = cp.Problem(
                cp.Minimize(tracking(w)), [c for group in families.values() for c in group]
            )

            def feasible_at(point: Vector) -> bool:
                return _meets(problem, {w: point})

            # Scaling the sum is the answer only when nothing the request asked for was pinned
            if (
                scaled
                and not dropped.any()
                and {b.limit for b in check_constraints(s, cs, relaxed=relaxed)} == {"vol"}
            ):
                return _Attempt(cp.OPTIMAL, wanted * (cap_used / sigma_s), feasible_at)
            errors: list[str] = []
            status = _run_solver(problem, solver, errors=errors)
            candidate = _finite(w.value)
            shrunk = 0.0
            if scaled and candidate is not None:
                vol = form.vol(candidate)
                if vol > cap_used:
                    candidate, shrunk = candidate * (cap_used / vol), 1.0
            error = errors[-1] if errors else None
            return _Attempt(status, candidate, feasible_at, shrunk, error)

        def accept(candidate: Vector) -> tuple[Vector | None, tuple[Breach, ...]]:
            return _clean(
                candidate,
                free.lower,
                free.upper,
                wanted,
                lambda book: check_constraints(full(book), cs, relaxed=relaxed),
            )

        found = _solve_chain(
            solvers,
            attempt,
            accept,
            (np.zeros(len(free.symbols)), np.array(free.w0)),
            labels={"problem": "netting"},
        )
        if found.book is None:
            return found
        return replace(found, book=full(found.book).to_numpy())

    result = nearest({}, pinned)
    attempts = list(result.attempts)
    relaxations: list[Relaxation] = []
    alerts: list[str] = []
    if result.outcome == "infeasible" and order and conic:
        found, phase1 = _relax(free, order, conic)
        attempts += phase1.attempts
        if found is None:
            return kept(attempts, phase1.failure)
        relaxations = found
        result = nearest(_enforced(relaxations), pinned)
        attempts += result.attempts
        if result.book is None and phase1.book is not None:
            # no solver finished: phase 1's own book meets every limit
            relaxed = _enforced(relaxations)
            keep = np.isin(cs.symbols, free.symbols)
            book, breaches = _clean(
                phase1.book,
                free.lower,
                free.upper,
                s.to_numpy()[keep],
                lambda b: check_constraints(over_all(b, keep), cs, relaxed=relaxed),
            )
            if book is not None and not breaches:
                full_book = over_all(book, keep).to_numpy()
                result = _ChainResult("solved", full_book, phase1.solver, ())
                alerts.append(
                    "the fund book meets every limit but is not the closest book to the "
                    "request: no solver finished the netting solve"
                )
    if result.book is None:
        return kept(attempts, _INFEASIBLE if result.outcome == "infeasible" else _ALL_FAILED)
    # Dust the netting left: pin it and solve again. Each pass pins a new name, so it ends.
    book = result.book
    pinned_at = {n: float(s[n]) for n in dust}
    while True:
        assert book is not None
        weights = dict(zip(cs.symbols, book.tolist(), strict=True))
        small = _dust(weights, floor) - pinned
        if not small:
            break
        again = nearest(_enforced(relaxations), pinned | small)
        attempts += again.attempts
        if again.book is None:
            if relaxations:  # selling needs turnover: first drop what the fund does not hold
                held = dict(zip(cs.symbols, cs.w0.tolist(), strict=True))
                unheld = {n for n in small if held[n] * weights[n] <= 0.0}
                candidate = np.where(np.isin(cs.symbols, list(unheld)), 0.0, book)
                series = pd.Series(candidate, index=pd.Index(cs.symbols, name="symbol"))
                if unheld and not check_constraints(series, cs, relaxed=_enforced(relaxations)):
                    pinned_at |= {n: weights[n] for n in unheld}
                    book, small = candidate, small - unheld
            if small:
                alerts.append(
                    "dust kept: the fund solve without the names below the minimum position "
                    "failed: " + ", ".join(sorted(small))
                )
            break
        pinned = pinned | small
        pinned_at |= {n: weights[n] for n in small}
        book, result = again.book, again
    return done(
        pd.Series(book, index=pd.Index(cs.symbols, name="symbol")),
        result.solver,
        tuple(attempts),
        result.info == 1.0,
        relaxations,
        pinned_at,
        alerts,
    )


def _attribute(
    books: Mapping[str, Mapping[str, float]],
    total: Mapping[str, float],
    fund: Mapping[str, float],
) -> dict[str, dict[str, float]]:
    """Each pod's share of the fund book (R9). For a name with `total > 0` (mirrored for
    `< 0`), the pods on that side keep the share `(fund - others) / same side` of their book and
    the opposite-side pods keep theirs, so the shares add up to the fund weight and none
    exceeds its level-1 book. A name whose `total` is 0 changes nobody."""
    out = {pod: dict(book) for pod, book in books.items()}
    for symbol in sorted(total):
        s, w = total[symbol], fund.get(symbol, 0.0)
        if s == 0.0 or w == s:
            continue
        holders = {p: b[symbol] for p, b in books.items() if symbol in b}
        same = math.fsum(v for v in holders.values() if v * s > 0)
        opposite = math.fsum(v for v in holders.values() if v * s < 0)
        share = (w - opposite) / same
        for pod, value in holders.items():
            if value * s > 0:
                out[pod][symbol] = value * share
    return {pod: _nonzero(book) for pod, book in out.items()}


def _sum_books(books: Sequence[Mapping[str, float]]) -> dict[str, float]:
    names = sorted({s for book in books for s in book})
    return {s: math.fsum(book.get(s, 0.0) for book in books) for s in names}


_SHORT_NOTES = {
    ("no", "covered"): "not shortable, the held short is covered",
    ("no", "not_opened"): "not shortable, no short is opened",
    ("unknown", "covered"): "shortability unknown, the held short is covered",
    ("unknown", "not_opened"): "shortability unknown, no short is opened",
    ("unknown", "kept"): "shortability unknown, the held short is kept but not grown",
}
"""The text of one pod's shortability alert, by (flag, what happened)."""


def _short_note(
    *, flag: str, solved: bool, held: float, book: float, target: float, view: float | None
) -> str | None:
    """What shortability did to one pod's position in one name (weights in NAV fractions):
    `covered`, `not_opened`, `kept` or nothing. `solved`: level 1 solved the pod under the
    shortability bounds (a view or held pod), so `book` already obeys them; `view`: the pod's
    own live view on the name."""
    if solved and held < 0 and flag == "no":
        return "covered" if view is None or view <= 0 else None  # a positive view covers anyway
    if held >= 0 and solved:
        return "not_opened" if view is not None and view < 0 else None
    if book >= 0 or (flag == "no" and target < 0):
        return None  # the pod covers by itself, or the short is crossed inside the fund
    if held >= 0:
        return "not_opened" if target >= 0 else None
    return "covered" if target == 0.0 else "kept"


def _short_notes(
    pods: Sequence[PodInput],
    levels: Mapping[str, _Level1],
    current: Mapping[str, Mapping[str, float]],
    targets: Mapping[str, Mapping[str, float]],
    market: MarketInputs,
    dust: frozenset[str],
) -> tuple[dict[str, dict[str, str]], list[str]]:
    """What shortability did, pod by pod, from what each pod asks for (R10): the held shorts it
    forced to 0 (pod to name to `not_shortable`) and one alert per pod and cause that lists the
    names. `current` are the pods' books, `targets` their shares of the fund book."""
    closed: dict[str, dict[str, str]] = {}
    alerts: list[str] = []
    for pod in pods:
        level = levels[pod.pod]
        if level.status in (PodStatus.FLAT, PodStatus.ZERO_BUDGET):
            continue  # such a pod closes its shorts by itself
        solved = level.status == PodStatus.OPTIMIZED or level.status in _HELD
        views = pod.mu if level.status == PodStatus.OPTIMIZED and pod.mu else {}
        held, book, target = current[pod.pod], level.book, targets[pod.pod]
        found: dict[tuple[str, str], list[str]] = {}
        for symbol in sorted(set(held) | set(book) | set(views)):
            flag = _shortability(market, symbol)
            if flag == "yes" or symbol in pod.closed:
                continue
            before, after = held.get(symbol, 0.0), target.get(symbol, 0.0)
            what = _short_note(
                flag=flag,
                solved=solved,
                held=before,
                book=book.get(symbol, 0.0),
                target=after,
                view=None if symbol in pod.shrink_only else views.get(symbol),
            )
            if what is None or (what == "covered" and flag == "unknown" and symbol in dust):
                continue  # an unknown short that is dust was dropped as dust, not covered
            found.setdefault((flag, what), []).append(symbol)
            if what == "covered" and after == 0.0:
                closed.setdefault(pod.pod, {})[symbol] = "not_shortable"
        alerts += [
            f"pod {pod.pod}: {_SHORT_NOTES[key]}: {', '.join(names)}"
            for key, names in sorted(found.items())
        ]
    return closed, alerts


def _vol_shortfall(
    vol: float,
    pod_vols: Sequence[float],
    fund_target: float,
    tolerance: float,
    binding: Sequence[str],
) -> list[str]:
    """The `vol_shortfall` alert (R8): the pods' own vols add up (in variance) to the target,
    yet the fund's annual `vol` falls short of it by more than `tolerance` (relative). It names
    the fund limits in `binding`, or says that none binds."""
    floor = (1.0 - tolerance) * fund_target
    if vol >= floor or math.sqrt(math.fsum(v**2 for v in pod_vols)) < floor:
        return []
    return [
        f"vol_shortfall: the fund's vol {vol:.4f} is below the target {fund_target:.4f} "
        "although the pods' own vols add up to it; "
        + (f"fund limits binding: {', '.join(binding)}" if binding else "no fund limit binds")
    ]


def _kept_alert(
    failure: str,
    levels: Mapping[str, _Level1],
    vol: float | None,
    fund_target: float,
    unmodelled: Sequence[str],
) -> str:
    """The `KEPT_BOOK` alert (R10): why, the closings that were refused, by pod and reason, and
    what the kept book's vol is against the target."""
    exits: list[str] = []
    others: list[str] = []
    for pod, level in levels.items():
        by_reason: dict[str, list[str]] = {}
        for symbol, reason in sorted(level.closed.items()):
            by_reason.setdefault(reason, []).append(symbol)
        for reason, symbols in sorted(by_reason.items()):
            if reason == "exit":
                exits.append(f"pod {pod}: {', '.join(symbols)}")
            else:
                others.append(f"pod {pod}: {reason} {', '.join(symbols)}")
    message = (
        f"the fund keeps its current book: {failure}; "
        f"exits not applied: {', '.join(exits) or 'none'}; "
        f"other closings not applied: {', '.join(others) or 'none'}"
    )
    if vol is None:
        message += (
            f"; the kept book's vol is unknown (no risk estimate for {', '.join(unmodelled)})"
        )
    elif vol > fund_target:
        message += f"; the kept book's vol {vol:.4f} is above the fund target {fund_target:.4f}"
    return message


def optimize(
    pods: Sequence[PodInput],
    model: RiskModel,
    market: MarketInputs,
    *,
    as_of: date,
    regime: RegimeState,
    config: AtlasConfig | None = None,
    calendar: TradingCalendar | None = None,
) -> OptimizerResult:
    """The target book of the fund on `as_of`, from each pod's `PodInput` (module docstring).

    Level 1 sizes each pod alone: `sigma_p = sqrt(budget) * t`, with `t` the regime's vol target;
    a pod that was not due (`STANDING`) asks for its request, scaled into its caps.
    Level 2 nets the pod books and projects the sum onto every fund limit, `t` among them. When
    no book meets them all, the soft limits are relaxed in `relaxation_order` (turnover and
    styles, never a risk cap) and the report is `RELAXED`, listing each with its new value.
    Weights are NAV fractions, volatilities annual. `pod_books` are what each pod asked for,
    also when the fund keeps its book; `pod_targets` are its share of the fund's.

    Bad or look-ahead inputs raise (`ValueError`, `DataError`, `LookAheadError`) before any
    solve. A fund problem with no solution, or one every solver fails, gives `KEPT_BOOK`: the
    target is the current book exactly. Neither raises.
    """
    config = config if config is not None else load_config()
    calendar = calendar if calendar is not None else TradingCalendar(config=config.calendar)
    age = _check_inputs(pods, model, market, as_of=as_of, config=config, calendar=calendar)
    fund_target = target_vol(config.limits, regime, as_of=as_of)
    budgets = pod_vol_budgets({p.pod: p.budget for p in pods}, fund_target)
    if len({p.pod for p in pods}) != len(pods):
        raise ValueError("duplicate pods")
    ordered = sorted(pods, key=lambda p: p.pod)

    levels: dict[str, _Level1] = {}
    for pod in ordered:
        with structlog.contextvars.bound_contextvars(optimizer_level=1, pod=pod.pod):
            levels[pod.pod] = _level1(
                pod, model, market, vol_budget=budgets[pod.pod], config=config
            )

    books = {name: level.book for name, level in levels.items()}
    current_books = {p.pod: _nonzero(p.book) for p in ordered}
    current = _sum_books(list(current_books.values()))
    total = _sum_books(list(books.values()))
    with structlog.contextvars.bound_contextvars(optimizer_level=2):
        netted = _net(total, current, model, market, vol_cap=fund_target, config=config)

    alerts = [f"pod {p.pod}: {text}" for p in ordered for text in p.alerts]
    alerts += [f"pod {p}: {text}" for p, lv in levels.items() for text in lv.alerts]
    alerts += netted.alerts

    fund = netted.book
    kept = fund is None
    # On a kept day each pod's own level-1 book is what shortability is judged against.
    shares = books if fund is None else _attribute(books, total, fund)
    short_closed, short_alerts = _short_notes(
        ordered, levels, current_books, shares, market, frozenset(netted.dust)
    )
    alerts += short_alerts
    for name, forced in short_closed.items():
        levels[name] = replace(levels[name], closed={**levels[name].closed, **forced})
    if netted.approximate:
        alerts.append(
            "the fund book is OSQP's, scaled to the vol target: an approximation of the "
            "netting solution"
        )
    if fund is None:
        fund = _nonzero(current)
    unmodelled = sorted(set(fund) - set(model.symbols))
    vol = None if unmodelled else _pod_book_vol(model, fund, config)
    if not kept:
        assert vol is not None  # a solved book holds no unmodelled name
        alerts += _vol_shortfall(
            vol,
            [lv.vol for lv in levels.values()],
            fund_target,
            config.portfolio.optimizer.vol_tolerance,
            netted.binding,
        )
    for message in alerts:
        _log.warning("optimizer.alert", message=message)
    if kept:
        message = _kept_alert(netted.failure, levels, vol, fund_target, unmodelled)
        alerts.append(message)
        _log.error("optimizer.kept_book", message=message)
        targets = current_books
    else:
        targets = shares
    beta: float | None = None
    if not unmodelled:
        beta = 0.0
        if fund:
            betas = benchmark_betas(model, sorted(fund), config.fund.benchmark)
            beta = math.fsum(betas[s] * fund[s] for s in fund)

    dust_gross = {p: 0.0 for p in levels}
    dropped: set[str] = set()
    dust_kept: tuple[str, ...] = ()
    if not kept:
        floor = config.limits.min_position
        # each pod's share of the book when a dust name was pinned: what the netting's other
        # limits had already taken is not dust
        at_pin = _attribute(books, total, netted.dust)
        for name, level in levels.items():
            book, share = books[name], targets[name]
            lost = level.dust_lost + math.fsum(
                abs(at_pin[name].get(s, 0.0)) - abs(share.get(s, 0.0)) for s in netted.dust
            )
            dust_gross[name] = max(lost, 0.0)
            before = level.dust_lost + math.fsum(abs(v) for v in book.values())
            if dust_gross[name] > config.portfolio.optimizer.dust_alert_share * before:
                text = f"pod {name}: dust took {dust_gross[name]:.4g} of its gross {before:.4g}"
                alerts.append(text)
                _log.warning("optimizer.alert", message=text)
            dropped |= level.dust
        dropped |= set(netted.dust)
        dropped -= set(fund)
        dust_kept = tuple(sorted(_dust(fund, floor)))

    closed: dict[str, set[str]] = {}
    if not kept:
        for level in levels.values():
            for symbol, reason in level.closed.items():
                closed.setdefault(reason, set()).add(symbol)

    attempts = [f"{p}:{a}" for p, lv in levels.items() for a in lv.attempts]
    attempts += [f"fund:{a}" for a in netted.attempts]
    binding = list(netted.binding)
    binding += [f"pod_{n}:{p}" for p, lv in levels.items() for n in lv.binding]
    status = OptimizerStatus.RELAXED if netted.relaxations else OptimizerStatus.OPTIMAL
    if kept:
        status = OptimizerStatus.KEPT_BOOK
    report = OptimizerReport(
        status=status,
        relaxations=netted.relaxations,
        binding_constraints=() if kept else tuple(binding),
        ex_ante_vol=vol,
        beta=beta,
        as_of=as_of,
        fund_target_vol=fund_target,
        risk_scalar=regime.risk_scalar,
        gross=math.fsum(abs(v) for v in fund.values()),
        net=math.fsum(fund.values()),
        turnover=math.fsum(
            abs(fund.get(s, 0.0) - current.get(s, 0.0)) for s in set(fund) | set(current)
        ),
        solver=netted.solver,
        solver_attempts=tuple(attempts),
        model_as_of=model.as_of,
        model_age_sessions=age,
        pod_status={p: lv.status for p, lv in levels.items()},
        pod_books=books,
        pod_targets=targets,
        pod_vols={
            p: _pod_book_vol(model, book, config)
            for p, book in books.items()
            if set(book) <= set(model.symbols)
        },
        pod_vol_budgets={p: lv.vol_budget for p, lv in levels.items()},
        pod_risk_aversion={p: 0.0 if kept else lv.risk_aversion for p, lv in levels.items()},
        dust_gross=dust_gross,
        dust=tuple(sorted(dropped)),
        dust_kept=dust_kept,
        closed={reason: tuple(sorted(symbols)) for reason, symbols in closed.items()},
        alerts=tuple(alerts),
    )
    target = TargetPortfolio(as_of=as_of, weights=fund, expected_vol=vol, expected_beta=beta)
    view_pods = [p for p in ordered if p.status == PodStatus.OPTIMIZED]
    return OptimizerResult(
        target,
        report,
        {p.pod: dict(p.mu or {}) for p in view_pods},
        {p.pod: dict(p.horizon_days) for p in view_pods},
    )
