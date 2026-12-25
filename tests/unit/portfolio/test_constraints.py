"""Stage 42 Task 5: the constraint set, its numpy check, its active set and the first cvxpy
families (`atlas.portfolio.constraints`; plan R4, R10, R15), against the independent oracle."""

import ast
import dataclasses
import inspect
import math
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import cvxpy as cp
import numpy as np
import opt_world
import pandas as pd
import pytest
from opt_world import (
    ALL_SECTORS,
    SECTORS,
    Oracle,
    config_with,
    diagonal_model,
    loose_limits,
    market,
    risk_model,
    sector_labels,
    stock_names,
    world500,
)

from atlas.core.config import LimitsConfig, PodMandate
from atlas.core.errors import DataError
from atlas.portfolio import constraints
from atlas.portfolio.constraints import (
    ConstraintSet,
    active_constraints,
    build_constraint_set,
    check_constraints,
    cvxpy_constraints,
    restrict,
    soft_expressions,
)
from atlas.quant.risk_model.factor_model import MARKET, RiskModel

M = 1e-6
TASK_7 = ("beta_min", "beta_max", "sector", "style", "turnover")


def build(
    model: RiskModel,
    symbols: Any = None,
    *,
    limits: LimitsConfig | None = None,
    mk: Any = None,
    w0: Mapping[str, float] | None = None,
    **kw: Any,
) -> ConstraintSet:
    names = model.symbols if symbols is None else symbols
    return build_constraint_set(
        names,
        model,
        mk if mk is not None else market(model.symbols),
        w0=pd.Series(dict(w0 or {}), dtype="float64"),
        config=config_with(limits),
        **kw,
    )


def small_model(**kw: Any) -> RiskModel:
    """6 stocks in 2 sectors, 2 styles, SPY and the Information Technology SPDR."""
    kw.setdefault("sectors", ("Energy", "Information Technology"))
    kw.setdefault("etfs", ("SPY", "XLK"))
    return risk_model(6, seed=7, **kw)


def oracle(
    model: RiskModel, limits: LimitsConfig, *, mk: Any = None, n: int = 6, **kw: Any
) -> Oracle:
    mk = mk if mk is not None else market(model.symbols)
    sectors = kw.pop("sectors", ("Energy", "Information Technology"))
    return Oracle(
        model,
        mk.nav,
        mk.adv_usd.to_dict(),
        mk.shortable.to_dict(),
        limits,
        labels=sector_labels(n, sectors),
        **kw,
    )


def constants(con: cp.Constraint) -> np.ndarray:
    """The constant side of a one-sided constraint (the limit the solver is given)."""
    (value,) = [a.value for a in con.args if a.is_constant()]
    return np.asarray(value, dtype="float64")


# --- the world and the oracle -----------------------------------------------------------------


def test_the_oracle_shares_no_code_with_the_module_under_test() -> None:
    tree = ast.parse(Path(opt_world.__file__).read_text())
    forbidden = {"atlas.portfolio", "atlas.portfolio.constraints", "atlas.portfolio.vol_target"}
    top = [n for n in tree.body if isinstance(n, ast.ImportFrom | ast.Import)]
    modules = {n.module for n in top if isinstance(n, ast.ImportFrom)}
    modules |= {a.name for n in top if isinstance(n, ast.Import) for a in n.names}
    assert not modules & forbidden
    assert "import" not in inspect.getsource(Oracle)


def test_the_synthetic_model_and_the_diagonal_model() -> None:
    model = small_model()
    assert model.symbols == (*stock_names(6), "SPY", "XLK")
    assert model.factors == (MARKET, "Energy", "Information Technology", "momentum", "value")
    assert np.linalg.eigvalsh(model.f).min() > 0
    assert model.x[:6, 1:3].sum(axis=1).tolist() == [1.0] * 6
    specific = [1e-4, 4e-4, 9e-4]
    cov = diagonal_model(specific).cov().to_numpy()
    assert np.allclose(cov, np.diag([*specific, 1e-4]), rtol=0, atol=1e-19)


def test_the_thin_500_name_world() -> None:
    model, mk, labels = world500(1)
    assert len(model.symbols) == 512
    assert len(model.factors) == 20
    assert len(labels) == 500
    assert set(labels.values()) == set(ALL_SECTORS)
    assert set(mk.adv_usd.index) == set(model.symbols)


# --- the builder ------------------------------------------------------------------------------


def test_symbols_are_sorted_and_etfs_map_to_sectors() -> None:
    model = small_model()
    cs = build(model, symbols=tuple(reversed(model.symbols)))
    assert cs.symbols == tuple(sorted(model.symbols))
    sectors = dict(zip(cs.symbols, cs.sectors, strict=True))
    assert sectors["XLK"] == "Information Technology"
    assert sectors["SPY"] is None
    assert sectors["S000"] == "Energy"
    assert sectors["S001"] == "Information Technology"


def test_the_fund_set_holds_every_limit() -> None:
    limits = LimitsConfig()
    cs = build(small_model(), limits=limits, vol_cap=0.1, turnover_offset=0.02)
    assert (cs.gross, cs.net_min, cs.net_max) == (limits.max_gross, -0.10, 0.40)
    assert (cs.beta_min, cs.beta_max) == (-0.10, 0.30)
    assert (cs.sector_cap, cs.style_cap, cs.turnover_cap) == (0.15, 0.5, 1.0)
    assert (cs.vol_cap, cs.turnover_offset) == (0.1, 0.02)
    assert cs.single_long is not None and cs.single_short is not None
    assert cs.single_long.tolist() == [0.05] * 8
    assert cs.single_short.tolist() == [0.03] * 8
    assert cs.betas is not None
    betas = dict(zip(cs.symbols, cs.betas, strict=True))
    assert betas["SPY"] == pytest.approx(1.0, rel=1e-12)


def test_the_adv_cap_is_days_times_fraction_times_adv_over_nav() -> None:
    model = small_model()
    cs = build(model, mk=market(model.symbols, nav=1e7, adv=2e6))
    assert cs.adv_cap is not None
    assert cs.adv_cap.tolist() == pytest.approx([3.0 * 0.10 * 2e6 / 1e7] * 8, rel=1e-15)


@pytest.mark.parametrize("adv", [math.nan, 0.0, -5.0, math.inf, None])
def test_an_unusable_adv_only_allows_the_position_to_shrink(adv: float | None) -> None:
    model = small_model()
    advs = dict.fromkeys(model.symbols, 1e12)
    if adv is None:
        del advs["S000"], advs["S001"]
    else:
        advs["S000"] = advs["S001"] = adv
    cs = build(model, mk=market(model.symbols, adv=advs), w0={"S000": 0.02, "S001": -0.01})
    i, j = cs.symbols.index("S000"), cs.symbols.index("S001")
    assert (cs.lower[i], cs.upper[i]) == (0.0, 0.02)
    assert (cs.lower[j], cs.upper[j]) == (-0.01, 0.0)
    k = cs.symbols.index("S002")
    assert (cs.lower[k], cs.upper[k]) == (-math.inf, math.inf)


def test_an_unlisted_or_unshortable_name_cannot_be_short() -> None:
    model = small_model()
    short = dict.fromkeys(model.symbols, True)
    short["S000"] = False
    del short["S001"]
    cs = build(model, mk=market(model.symbols, shortable=short))
    lower = dict(zip(cs.symbols, cs.lower, strict=True))
    assert lower["S000"] == lower["S001"] == 0.0
    assert lower["S002"] == -math.inf


def test_styles_are_the_models_factors_in_style_names() -> None:
    cs = build(small_model(styles=("momentum",)))
    assert cs.styles == ("momentum",)
    assert cs.style_x.shape == (8, 1)
    assert build(small_model(styles=())).styles == ()


def test_no_benchmark_row_is_a_data_error() -> None:
    with pytest.raises(DataError, match="SPY"):
        build(small_model(etfs=("XLK",)))


def test_a_pod_level_set_has_only_the_name_bounds_gross_and_vol() -> None:
    model = small_model()
    mandate = PodMandate(max_gross=0.6, max_weight=0.02, short_allowed=False)
    cs = build(model, limits=LimitsConfig(), mandate=mandate, vol_cap=0.05)
    assert cs.gross == 0.6
    assert cs.vol_cap == 0.05
    assert cs.single_long is not None and cs.single_short is not None
    assert cs.single_long.tolist() == [0.02] * 8
    assert cs.single_short.tolist() == [0.02] * 8
    assert cs.lower.tolist() == [0.0] * 8
    assert cs.adv_cap is not None
    absent = (cs.net_min, cs.net_max, cs.beta_min, cs.beta_max, cs.betas)
    assert absent == (None,) * 5
    assert (cs.sector_cap, cs.style_cap, cs.turnover_cap) == (None,) * 3


def test_a_mandate_that_forbids_longs_closes_the_upper_side() -> None:
    cs = build(small_model(), mandate=PodMandate(long_allowed=False))
    assert cs.upper.tolist() == [0.0] * 8


def test_the_netting_box_and_shrink_only_names_are_intersected() -> None:
    model = small_model()
    names = list(model.symbols)
    lo = pd.Series(0.0, index=names)
    hi = pd.Series(0.03, index=names)
    short = dict.fromkeys(model.symbols, True)
    cs = build(
        model,
        box=(lo, hi),
        w0={"S000": 0.01},
        shrink_only=frozenset({"S000", "S001"}),
        mk=market(model.symbols, shortable=short),
    )
    bounds = {s: (a, b) for s, a, b in zip(cs.symbols, cs.lower, cs.upper, strict=True)}
    assert bounds["S000"] == (0.0, 0.01)
    assert bounds["S001"] == (0.0, 0.0)
    assert bounds["S002"] == (0.0, 0.03)


@pytest.mark.parametrize(
    ("kw", "message"),
    [
        ({"symbols": ("SPY", "SPY")}, "duplicate"),
        ({"w0": {"S005": 0.01}, "symbols": ("S000", "SPY")}, "turnover_offset"),
        ({"w0": {"S000": math.nan}}, "finite"),
        ({"box": (pd.Series({"S000": 0.0}), pd.Series({"S000": 1.0}))}, "box"),
        (
            {"box": (pd.Series(0.1, index=list("x")), pd.Series(0.0, index=list("x")))},
            "box",
        ),
        ({"turnover_offset": -0.1}, "turnover_offset"),
        ({"vol_cap": math.nan}, "vol_cap"),
    ],
)
def test_bad_builder_inputs_raise(kw: dict[str, Any], message: str) -> None:
    model = small_model()
    with pytest.raises(ValueError, match=message):
        build(model, **kw)


def test_an_inverted_box_raises() -> None:
    model = small_model()
    names = list(model.symbols)
    with pytest.raises(ValueError, match="empty"):
        build(model, box=(pd.Series(0.02, index=names), pd.Series(0.01, index=names)))


@pytest.mark.parametrize("nav", [0.0, -1.0, math.nan, math.inf])
def test_a_bad_nav_raises(nav: float) -> None:
    model = small_model()
    with pytest.raises(ValueError, match="nav"):
        build(model, mk=market(model.symbols, nav=nav))


# --- the margin (R4.1) ------------------------------------------------------------------------


def solver_limits(cs: ConstraintSet) -> dict[str, np.ndarray]:
    w = cp.Variable(len(cs.symbols))
    cons = cvxpy_constraints(w, cs, drop=frozenset(TASK_7))
    return {k: constants(v[0]) for k, v in cons.items() if k in ("net_min", "net_max", "gross")}


@pytest.mark.parametrize(
    ("net_min", "net_max", "given_min", "given_max"),
    [
        (0.0, 0.40, 0.0, 0.40 - M),
        (0.3, 0.40, 0.3 + M, 0.40 - M),
        (-0.10, 0.0, -0.10 + M, 0.0),
        (0.0, 2e-6, 0.0, 2e-6),
        (-1e-6, 1e-6, -1e-6, 1e-6),
        (0.1, 0.1 + 3e-6, 0.1 + M, 0.1 + 2e-6),
        (-0.5, -0.05, -0.5 + M, -0.05 - M),
        (-0.3, -0.1, -0.3 + M, -0.1 - M),
    ],
)
def test_the_margin_moves_a_band_inward_and_never_across_zero(
    net_min: float, net_max: float, given_min: float, given_max: float
) -> None:
    limits = loose_limits(net_min=net_min, net_max=net_max)
    given = solver_limits(build(small_model(), limits=limits))
    assert float(given["net_min"]) == pytest.approx(given_min, abs=1e-15)
    assert float(given["net_max"]) == pytest.approx(given_max, abs=1e-15)


def test_the_margin_on_caps() -> None:
    model = small_model()
    limits = loose_limits(max_gross=2.0, max_single_long=0.05, max_single_short=0.03)
    cs = build(model, limits=limits, mk=market(model.symbols, adv=2e6), vol_cap=0.1)
    w = cp.Variable(len(cs.symbols))
    cons = cvxpy_constraints(w, cs, drop=frozenset(TASK_7))
    assert float(constants(cons["gross"][0])) == pytest.approx(2.0 - M, abs=1e-15)
    assert constants(cons["single_long"][0]) == pytest.approx(0.05 - M, abs=1e-15)
    assert constants(cons["single_short"][0]) == pytest.approx(-(0.03 - M), abs=1e-15)
    adv = [float(np.max(np.abs(constants(c)))) for c in cons["adv"]]
    assert adv == pytest.approx([0.06 - M] * 2, abs=1e-15)
    assert float(constants(cons["vol"][0])) == pytest.approx(0.1 * (1 - M), rel=1e-15)


def test_a_single_name_cap_smaller_than_the_margin_stays_at_zero() -> None:
    cs = build(small_model(), limits=loose_limits(max_single_long=5e-7, max_single_short=5e-7))
    cons = cvxpy_constraints(cp.Variable(8), cs, drop=frozenset(TASK_7))
    assert constants(cons["single_long"][0]).tolist() == pytest.approx([0.0] * 8, abs=0.0)
    assert constants(cons["single_short"][0]).tolist() == pytest.approx([0.0] * 8, abs=0.0)


def test_a_cap_smaller_than_the_margin_stays_at_zero() -> None:
    model = small_model()
    cs = build(model, mk=market(model.symbols, adv=1.0))
    w = cp.Variable(len(cs.symbols))
    cons = cvxpy_constraints(w, cs, drop=frozenset(TASK_7))
    for con in cons["adv"]:
        assert constants(con).tolist() == [0.0] * 8


def test_exact_boxes_sides_and_shortability_never_move() -> None:
    model = small_model()
    names = list(model.symbols)
    short = dict.fromkeys(names, True) | {"S000": False}
    cs = build(
        model,
        mk=market(names, shortable=short),
        box=(pd.Series(-0.0300001, index=names), pd.Series(0.0200001, index=names)),
    )
    w = cp.Variable(len(cs.symbols))
    cons = cvxpy_constraints(w, cs, drop=frozenset(TASK_7))
    lo, hi = (constants(c) for c in cons["box"])
    assert lo.tolist() == [0.0 if s == "S000" else -0.0300001 for s in cs.symbols]
    assert hi.tolist() == [0.0200001] * 8


# --- the cvxpy families -----------------------------------------------------------------------


def test_a_family_that_is_not_set_needs_no_drop() -> None:
    cs = build(small_model(), mandate=PodMandate(), vol_cap=0.1)
    cons = cvxpy_constraints(cp.Variable(8), cs)
    assert set(cons) == {"single_long", "single_short", "adv", "gross", "vol"}


def test_an_unknown_family_to_drop_or_relax_raises() -> None:
    cs = build(small_model())
    w = cp.Variable(len(cs.symbols))
    with pytest.raises(ValueError, match="gros"):
        cvxpy_constraints(w, cs, drop=frozenset({"gros", *TASK_7}))
    with pytest.raises(ValueError, match="gross"):
        cvxpy_constraints(w, cs, drop=frozenset(TASK_7), relaxed={"gross": 3.0})


def test_the_families_are_vectorised() -> None:
    def count(n: int) -> int:
        model = risk_model(n, seed=3)
        cs = build(model, vol_cap=0.1, mk=market(model.symbols, shortable=False))
        cons = cvxpy_constraints(cp.Variable(len(cs.symbols)), cs, drop=frozenset(TASK_7))
        return sum(len(v) for v in cons.values())

    assert count(5) == count(60)


LONG_SHORT = np.array([1.0, -1.0, 1.0, -1.0, 1.0, -1.0, 1.0, -1.0])
ALL_LONG, ALL_SHORT = np.ones(8), -np.ones(8)
SOLVED = {
    # id: (limits, adv, vol_cap, direction maximised, measure of the book, its cap)
    "gross_long_short": ({"max_gross": 0.3}, 1e12, None, LONG_SHORT, "gross", 0.3),
    "gross_all_short": ({"max_gross": 0.3}, 1e12, None, ALL_SHORT, "gross", 0.3),
    "vol_long_short": ({}, 1e12, 0.02, LONG_SHORT, "vol", 0.02),
    "vol_all_long": ({}, 1e12, 0.05, ALL_LONG, "vol", 0.05),
    "adv_all_long": ({}, 5e5, None, ALL_LONG, "largest_long", 0.015),
    "adv_all_short": ({}, 5e5, None, ALL_SHORT, "largest_short", 0.015),
    "single_long": ({"max_single_long": 0.04}, 1e12, None, ALL_LONG, "largest_long", 0.04),
    "single_short": ({"max_single_short": 0.03}, 1e12, None, ALL_SHORT, "largest_short", 0.03),
    "net_max": ({"net_max": 0.1}, 1e12, None, ALL_LONG, "net", 0.1),
    "net_min": ({"net_min": 0.2}, 1e12, None, ALL_SHORT, "net", 0.2),
}


@pytest.mark.parametrize("case", SOLVED)
def test_a_solved_problem_binds_the_families_built(case: str) -> None:
    over, adv, vol_cap, direction, measure, cap = SOLVED[case]
    model = small_model()
    limits = loose_limits(**over)
    mk = market(model.symbols, adv=adv)
    cs = build(model, limits=limits, mk=mk, vol_cap=vol_cap)
    w = cp.Variable(len(cs.symbols))
    cons = cvxpy_constraints(w, cs, drop=frozenset(TASK_7))
    problem = cp.Problem(
        cp.Maximize(direction @ w),
        [c for v in cons.values() for c in v] + [w <= 0.3, w >= -0.3],
    )
    problem.solve(solver=cp.CLARABEL)
    assert problem.status == cp.OPTIMAL
    book = dict(zip(cs.symbols, w.value, strict=True))
    truth = oracle(model, limits, mk=mk, vol_cap=vol_cap)
    built = ("gross", "net_min", "net_max", "single_long", "single_short", "adv", "vol")
    assert not [name for name, _ in truth.breaches(book) if name.split(":")[0] in built]
    value = {
        "gross": truth.gross(book),
        "vol": truth.vol(book),
        "net": truth.net(book),
        "largest_long": max(book.values()),
        "largest_short": -min(book.values()),
    }[measure]
    assert value == pytest.approx(cap, abs=1e-5)
    if case.endswith("long_short"):
        assert min(book.values()) < -1e-3 < 1e-3 < max(book.values())


# --- check_constraints ------------------------------------------------------------------------


def as_keys(breaches: Any) -> dict[tuple[str, str], tuple[float, float]]:
    out = {}
    for b in breaches:
        key = (b.limit, b.detail if b.limit == "shortability" else "")
        assert key not in out, f"two breaches for {key}"
        out[key] = (b.value, b.threshold)
    return out


def tight_world() -> tuple[RiskModel, LimitsConfig, Any, dict[str, float]]:
    model = risk_model(12, seed=11, etfs=("SPY", "XLE", "XLK"))
    limits = loose_limits(
        max_gross=0.6,
        max_single_long=0.12,
        max_single_short=0.10,
        net_min=-0.15,
        net_max=0.25,
        beta_min=-0.10,
        beta_max=0.25,
        max_sector_net=0.15,
        max_style_exposure_sigma=0.20,
        max_turnover=0.8,
    )
    advs = dict.fromkeys(model.symbols, 3e6)
    advs["S003"] = math.nan
    advs["S004"] = 1e6
    short = dict.fromkeys(model.symbols, True) | {"S005": False}
    del short["S006"]
    mk = market(model.symbols, adv=advs, shortable=short)
    w0 = {"S000": 0.05, "S003": 0.04, "S007": -0.05}
    return model, limits, mk, w0


def random_books(truth: Oracle, w0: Mapping[str, float]) -> list[np.ndarray]:
    """Seeded books over `truth.symbols`: wild draws; draws pulled toward a clean interior book
    until the oracle passes them; and books just past the first limit met along a direction
    that stresses one family."""
    names = truth.symbols
    # strictly inside the exact bounds: S003 (no ADV) between 0 and w0, S005 and S006 long
    interior = {"S003": 0.02, "S005": 0.02, "S006": 0.02}
    base = np.array([interior.get(s, w0.get(s, 0.0)) for s in names])

    def clean(book: np.ndarray) -> bool:
        return not truth.breaches(dict(zip(names, book, strict=True)))

    assert clean(base)
    rng = np.random.default_rng(5)
    books: list[np.ndarray] = []
    for trial in range(200):
        books.append(rng.normal(0.0, [0.0, 0.01, 0.05, 0.15][trial % 4], len(names)))
    for _ in range(100):
        step = rng.normal(0.0, 0.1, len(names))
        for _ in range(60):
            if clean(base + step):
                break
            step *= 0.7
        books.append(base + step)

    directions = [truth.betas, -truth.betas, np.ones(len(names)), -np.ones(len(names))]
    directions.append(np.array([(-1.0) ** i for i in range(len(names))]))
    directions += [sign * e for e in np.eye(len(names)) for sign in (1.0, -1.0)]
    for sector in SECTORS:
        members = np.array([1.0 if x == sector else 0.0 for x in truth.sector])
        directions += [members, -members]
    for k, factor in enumerate(truth.factors):
        if factor in ("momentum", "value"):
            x = truth.x[:, k]
            directions += [x - x.mean(), x.mean() - x, x]
    directions += [rng.normal(size=len(names)) for _ in range(150)]
    for direction in directions:
        d = direction / np.abs(direction).max()
        for t in (0.05, 0.15, 0.4):
            books.append(base + t * d)
        low, high = 0.0, 3.0
        for _ in range(60):
            mid = (low + high) / 2
            low, high = (mid, high) if clean(base + mid * d) else (low, mid)
        books.append(base + (low + 1e-5) * d)
    return books


def test_check_agrees_with_the_oracle_on_random_books() -> None:
    model, limits, mk, w0 = tight_world()
    cs = build(model, limits=limits, mk=mk, w0=w0, vol_cap=0.08, turnover_offset=0.05)
    truth = oracle(
        model,
        limits,
        mk=mk,
        n=12,
        sectors=SECTORS,
        w0=w0,
        vol_cap=0.08,
        turnover_offset=0.05,
    )
    clean: set[bytes] = set()
    breaching: dict[str, int] = {}
    just_past: set[str] = set()
    for trial, values in enumerate(random_books(truth, w0)):
        book = dict(zip(truth.symbols, values.tolist(), strict=True))
        expected = truth.breaches(book)
        got = as_keys(check_constraints(pd.Series(book), cs))
        assert set(got) == set(expected), trial
        for key, (value, threshold) in expected.items():
            assert got[key] == pytest.approx((value, threshold), abs=1e-12), (trial, key)
        if not got and np.any(values):
            clean.add(values.tobytes())
        for family in {name.split(":")[0] for name, _ in got}:
            breaching[family] = breaching.get(family, 0) + 1
        if len(got) == 1:
            (((name, _), (value, threshold)),) = got.items()
            if abs(value - threshold) <= 1e-4:
                just_past.add(name.split(":")[0])
    families = {
        "gross", "net_min", "net_max", "beta_min", "beta_max", "single_long", "single_short",
        "sector", "style", "adv", "shortability", "turnover", "vol",
    }  # fmt: skip
    assert set(breaching) == families
    assert min(breaching.values()) >= 5, breaching
    assert len(clean) >= 40
    assert just_past >= {"gross", "net_min", "net_max", "sector", "style", "adv", "shortability"}


def test_check_reports_the_exact_boxes() -> None:
    model = small_model()
    names = list(model.symbols)
    box = (pd.Series(-0.01, index=names), pd.Series(0.02, index=names))
    cs = build(model, box=box, shrink_only=frozenset({"S002"}), w0={"S002": 0.005})
    book = {"S000": 0.03, "S001": -0.02, "S002": 0.01}
    truth = oracle(
        model,
        loose_limits(),
        box=(box[0].to_dict(), box[1].to_dict()),
        shrink_only={"S002"},
        w0={"S002": 0.005},
    )
    got = as_keys(check_constraints(pd.Series(book), cs))
    assert got == truth.breaches(book)
    assert set(got) == {("box:S000", ""), ("box:S001", ""), ("box:S002", "")}


def test_check_honours_relaxed_soft_limits() -> None:
    model = small_model()
    limits = loose_limits(max_style_exposure_sigma=0.001, max_turnover=0.05)
    cs = build(model, limits=limits)
    book = pd.Series({"S000": 0.2, "S001": 0.1})
    names = {b.limit for b in check_constraints(book, cs)}
    assert names == {"style:momentum", "style:value", "turnover"}
    relaxed = {"style:momentum": 5.0, "turnover": 0.31}
    after = check_constraints(book, cs, relaxed=relaxed)
    assert {b.limit for b in after} == {"style:value"}
    short = check_constraints(book, cs, relaxed={"turnover": 0.29})
    assert [b.threshold for b in short if b.limit == "turnover"] == [0.29]


def test_a_breach_within_the_check_tolerance_is_not_reported() -> None:
    cs = build(small_model(), limits=loose_limits(net_max=0.1))
    assert check_constraints(pd.Series({"S000": 0.1 + 5e-10}), cs) == ()
    assert [b.limit for b in check_constraints(pd.Series({"S000": 0.1 + 2e-9}), cs)] == ["net_max"]


@pytest.mark.parametrize(
    ("book", "relaxed", "message"),
    [
        ({"ZZZ": 0.1}, None, "ZZZ"),
        ({"S000": math.nan}, None, "finite"),
        ({"S000": 0.1}, {"gross": 9.0}, "gross"),
    ],
)
def test_check_refuses_what_it_cannot_judge(
    book: dict[str, float], relaxed: dict[str, float] | None, message: str
) -> None:
    cs = build(small_model())
    with pytest.raises(ValueError, match=message):
        check_constraints(pd.Series(book), cs, relaxed=relaxed)


@pytest.mark.parametrize("name", ["turnover", "style:momentum"])
@pytest.mark.parametrize("value", [math.nan, math.inf, -math.inf, -1.0, 0.0009])
def test_a_relaxed_value_must_be_finite_and_not_below_the_true_limit(
    name: str, value: float
) -> None:
    # A NaN would switch the limit off: `breach > nan` is always False.
    cs = build(
        small_model(), limits=loose_limits(max_style_exposure_sigma=0.001, max_turnover=0.05)
    )
    book = pd.Series({"S000": 0.2})
    with pytest.raises(ValueError, match="relaxed"):
        check_constraints(book, cs, relaxed={name: value})
    w = cp.Variable(len(cs.symbols))
    with pytest.raises(ValueError, match="relaxed"):
        cvxpy_constraints(w, cs, drop=frozenset(TASK_7), relaxed={name: value})


def test_a_relaxed_value_equal_to_the_true_limit_is_accepted() -> None:
    cs = build(small_model(), limits=loose_limits(max_style_exposure_sigma=0.5, max_turnover=0.05))
    relaxed = {"turnover": 0.05, "style:momentum": 0.5}
    assert check_constraints(pd.Series(dtype="float64"), cs, relaxed=relaxed) == ()
    cvxpy_constraints(cp.Variable(8), cs, drop=frozenset(TASK_7), relaxed=relaxed)


def test_a_zero_weight_outside_the_set_is_allowed() -> None:
    cs = build(small_model())
    assert check_constraints(pd.Series({"ZZZ": 0.0}), cs) == ()


# --- active_constraints -----------------------------------------------------------------------

BOOK = {
    "S000": 0.20, "S001": -0.10, "S002": 0.05, "S003": 0.02, "S004": -0.03, "S005": 0.01,
    "SPY": 0.04,
}  # fmt: skip
ACTIVE_CASES = (
    "gross", "net_min", "net_max", "beta_min", "beta_max", "single_long", "single_short",
    "sector", "style", "adv", "turnover", "vol",
)  # fmt: skip


def active_case(family: str, gap: float) -> tuple[ConstraintSet, str]:
    """A set whose one tight limit sits `gap` above (or below) `BOOK`'s own value of it."""
    model = small_model()
    measure = oracle(model, loose_limits(), w0={"S000": 0.1})
    over: dict[str, Any] = {}
    vol_cap, advs, name = None, dict.fromkeys(model.symbols, 1e12), family
    if family == "gross":
        over["max_gross"] = measure.gross(BOOK) + gap
    elif family == "net_min":
        over["net_min"] = measure.net(BOOK) - gap
    elif family == "net_max":
        over["net_max"] = measure.net(BOOK) + gap
    elif family == "beta_min":
        over["beta_min"] = measure.beta(BOOK) - gap
    elif family == "beta_max":
        over["beta_max"] = measure.beta(BOOK) + gap
    elif family == "single_long":
        over["max_single_long"], name = 0.20 + gap, "single_long:S000"
    elif family == "single_short":
        over["max_single_short"], name = 0.10 + gap, "single_short:S001"
    elif family == "sector":
        sector, value = max(measure.sector_net(BOOK).items(), key=lambda kv: abs(kv[1]))
        over["max_sector_net"], name = abs(value) + gap, f"sector:{sector}"
    elif family == "style":
        style, value = max(measure.style(BOOK).items(), key=lambda kv: abs(kv[1]))
        over["max_style_exposure_sigma"], name = abs(value) + gap, f"style:{style}"
    elif family == "adv":
        advs["S000"], name = (0.20 + gap) * 1e7 / (3.0 * 0.10), "adv:S000"
    elif family == "turnover":
        over["max_turnover"] = measure.turnover(BOOK) + gap
    else:
        vol_cap = measure.vol(BOOK) + gap
    cs = build(
        model,
        limits=loose_limits(**over),
        mk=market(model.symbols, adv=advs),
        w0={"S000": 0.1},
        vol_cap=vol_cap,
    )
    return cs, name


@pytest.mark.parametrize("family", ACTIVE_CASES)
@pytest.mark.parametrize(("gap", "listed"), [(0.0, True), (5e-6, True), (1e-4, False)])
def test_a_limit_is_active_within_the_binding_tolerance(
    family: str, gap: float, listed: bool
) -> None:
    cs, name = active_case(family, gap)
    assert active_constraints(pd.Series(BOOK), cs) == ((name,) if listed else ())


def test_pins_boxes_and_shortability_are_never_active() -> None:
    model = small_model()
    names = list(model.symbols)
    cs = build(
        model,
        mk=market(names, shortable=False, adv=dict.fromkeys(names, math.nan)),
        box=(pd.Series(0.0, index=names), pd.Series(0.0, index=names)),
        mandate=PodMandate(long_allowed=False),
    )
    assert active_constraints(pd.Series({"S000": 0.0}), cs) == ()


def test_a_zero_position_binds_no_name_limit() -> None:
    model = small_model()
    cs = build(model, mk=market(model.symbols, adv=1.0))
    assert active_constraints(pd.Series(dtype="float64"), cs) == ()


# --- the post-check tolerance on every limit (TS-4) -------------------------------------------


@pytest.mark.parametrize("family", ACTIVE_CASES)
def test_the_check_tolerance_is_the_same_on_every_family(family: str) -> None:
    inside, name = active_case(family, -5e-10)  # the book is 5e-10 past the limit
    assert check_constraints(pd.Series(BOOK), inside) == ()
    past, name = active_case(family, -2e-9)
    assert [b.limit for b in check_constraints(pd.Series(BOOK), past)] == [name]


@pytest.mark.parametrize(
    ("symbol", "bound", "outward", "limit"),
    [
        ("S000", 0.0, -1.0, "shortability"),
        ("S001", -0.2, -1.0, "box:S001"),
        ("S001", 0.2, 1.0, "box:S001"),
        ("S002", 0.0, -1.0, "adv:S002"),
        ("S002", 0.05, 1.0, "adv:S002"),
    ],
)
def test_the_check_tolerance_on_the_exact_bounds(
    symbol: str, bound: float, outward: float, limit: str
) -> None:
    model = small_model()
    names = list(model.symbols)
    advs = dict.fromkeys(names, 1e12) | {"S002": math.nan}
    cs = build(
        model,
        mk=market(names, adv=advs, shortable=dict.fromkeys(names, True) | {"S000": False}),
        w0={"S002": 0.05},
        box=(pd.Series(-0.2, index=names), pd.Series(0.2, index=names)),
    )
    rest = {"S002": 0.01}
    assert check_constraints(pd.Series(rest | {symbol: bound + outward * 5e-10}), cs) == ()
    past = check_constraints(pd.Series(rest | {symbol: bound + outward * 2e-9}), cs)
    assert [b.limit for b in past] == [limit]


@pytest.mark.parametrize(
    ("gap", "listed"), [(8e-6, True), (2e-5, False), (-1e-4, False)]
)  # fmt: skip
@pytest.mark.parametrize("family", ["gross", "net_min", "vol"])
def test_the_binding_tolerance_is_1e_5_and_a_breach_is_not_active(
    family: str, gap: float, listed: bool
) -> None:
    cs, name = active_case(family, gap)
    assert active_constraints(pd.Series(BOOK), cs) == ((name,) if listed else ())


def test_a_held_name_on_its_box_is_not_active() -> None:
    cs = build(small_model(), w0={"S000": 0.02}, shrink_only=frozenset({"S000"}))
    assert active_constraints(pd.Series({"S000": 0.02}), cs) == ()


# --- the pod level (TS-1) ---------------------------------------------------------------------


def test_the_pod_level_check_reports_every_pod_limit() -> None:
    model = small_model()
    mandate = PodMandate(max_gross=0.3, max_weight=0.1, short_allowed=False)
    cs = build(model, mandate=mandate, vol_cap=0.02)
    book = {"S000": 0.2, "S001": 0.15, "S002": -0.05}
    got = as_keys(check_constraints(pd.Series(book), cs))
    assert {name for name, _ in got} == {
        "gross", "single_long:S000", "single_long:S001", "vol", "box:S002",
    }  # fmt: skip
    vol = oracle(model, loose_limits()).vol(book)
    assert got[("gross", "")] == pytest.approx((0.4, 0.3), rel=1e-12)
    assert got[("single_long:S000", "")] == pytest.approx((0.2, 0.1), rel=1e-12)
    assert got[("single_long:S001", "")] == pytest.approx((0.15, 0.1), rel=1e-12)
    assert got[("vol", "")] == pytest.approx((vol, 0.02), rel=1e-12)
    assert got[("box:S002", "")] == (-0.05, 0.0)


def test_the_pod_level_active_set() -> None:
    model = small_model()
    book = {"S000": 0.2, "S001": 0.1}
    truth = oracle(model, loose_limits())
    mandate = PodMandate(max_gross=truth.gross(book), max_weight=0.2)
    cs = build(model, mandate=mandate, vol_cap=truth.vol(book))
    assert active_constraints(pd.Series(book), cs) == ("gross", "single_long:S000", "vol")


# --- the exact boxes and caps (TS-3, TS-7, TS-9, T5-3) ----------------------------------------


def bounds_of(cs: ConstraintSet, symbol: str) -> tuple[float, float]:
    i = cs.symbols.index(symbol)
    return float(cs.lower[i]), float(cs.upper[i])


def test_a_shrink_only_name_may_only_move_toward_zero_and_keeps_its_side() -> None:
    model = small_model()
    names = list(model.symbols)
    both = frozenset({"S000", "S001"})
    cs = build(model, w0={"S000": -0.02, "S001": 0.02}, shrink_only=both)
    assert bounds_of(cs, "S000") == (-0.02, 0.0)
    assert bounds_of(cs, "S001") == (0.0, 0.02)
    long_only = build(
        model, w0={"S000": -0.02}, shrink_only=both, mandate=PodMandate(short_allowed=False)
    )
    assert bounds_of(long_only, "S000") == (0.0, 0.0)
    short_only = build(
        model, w0={"S000": 0.02}, shrink_only=both, mandate=PodMandate(long_allowed=False)
    )
    assert bounds_of(short_only, "S000") == (0.0, 0.0)
    wide = (pd.Series(-0.05, index=names), pd.Series(0.0, index=names))
    boxed = build(model, w0={"S000": -0.02}, shrink_only=both, box=wide)
    assert bounds_of(boxed, "S000") == (-0.02, 0.0)


def test_an_unusable_adv_does_not_widen_the_other_bounds() -> None:
    model = small_model()
    names = list(model.symbols)
    advs = dict.fromkeys(names, 1e12) | {"S000": math.nan, "S001": math.nan}
    cs = build(
        model,
        w0={"S000": -0.02, "S001": 0.05},
        mk=market(names, adv=advs, shortable=dict.fromkeys(names, True) | {"S000": False}),
        box=(pd.Series(-0.1, index=names), pd.Series(0.03, index=names)),
    )
    assert bounds_of(cs, "S000") == (0.0, 0.0)
    assert bounds_of(cs, "S001") == (0.0, 0.03)


def test_shortability_does_not_lower_a_positive_box_floor() -> None:
    model = small_model()
    names = list(model.symbols)
    box = (pd.Series(0.01, index=names), pd.Series(0.03, index=names))
    cs = build(model, mk=market(names, shortable=False), box=box)
    assert bounds_of(cs, "S000") == (0.01, 0.03)


def test_a_nan_shortable_flag_means_not_shortable() -> None:
    model = small_model()
    short: dict[str, bool | float] = dict.fromkeys(model.symbols, True)
    short["S000"] = math.nan
    mk = market(model.symbols, shortable=short)
    assert mk.shortable.isna().sum() == 1  # the helper keeps the NaN
    cs = build(model, mk=mk)
    assert bounds_of(cs, "S000")[0] == 0.0
    assert bounds_of(cs, "S001")[0] == -math.inf
    breaches = oracle(model, loose_limits(), mk=mk).breaches({"S000": -0.05})
    assert set(breaches) == {("shortability", "S000")}


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_the_oracle_refuses_a_non_finite_weight(bad: float) -> None:
    with pytest.raises(AssertionError, match="finite"):
        oracle(small_model(), loose_limits()).breaches({"S000": bad})


def test_a_wider_mandate_cap_does_not_raise_the_fund_cap() -> None:
    cs = build(small_model(), limits=LimitsConfig(), mandate=PodMandate(max_weight=0.2))
    assert cs.single_long is not None and cs.single_short is not None
    assert cs.single_long.tolist() == [0.05] * 8
    assert cs.single_short.tolist() == [0.03] * 8


def test_the_adv_cap_scales_with_the_nav() -> None:
    model = small_model()
    cs = build(model, mk=market(model.symbols, nav=5e7, adv=2e6))
    assert cs.adv_cap is not None
    assert cs.adv_cap.tolist() == pytest.approx([0.012] * 8, rel=1e-12)


# --- config wiring (TS-10) --------------------------------------------------------------------


def test_style_x_holds_the_models_style_columns() -> None:
    model = small_model()
    cs = build(model)
    rows = [model.symbols.index(s) for s in cs.symbols]
    columns = [model.factors.index("momentum"), model.factors.index("value")]
    assert np.array_equal(cs.style_x, model.x[rows][:, columns])


def test_the_adv_rule_the_benchmark_and_the_sessions_come_from_the_config() -> None:
    model = small_model()
    limits = loose_limits(max_liquidation_days=2.0, liquidation_adv_frac=0.2)
    base = config_with(limits)
    features = base.quant.features.model_copy(update={"sessions_per_year": 365})
    config = base.model_copy(
        update={
            "fund": base.fund.model_copy(update={"benchmark": "XLK"}),
            "quant": base.quant.model_copy(update={"features": features}),
        }
    )
    mk = market(model.symbols, adv=2e6)
    cs = build_constraint_set(
        model.symbols, model, mk, w0=pd.Series(dtype="float64"), config=config
    )
    truth = oracle(model, limits, mk=mk, periods=365, benchmark="XLK")
    assert cs.adv_cap is not None and cs.betas is not None
    assert cs.adv_cap.tolist() == pytest.approx([2.0 * 0.2 * 2e6 / 1e7] * 8, rel=1e-12)
    assert cs.betas.tolist() == pytest.approx(truth.betas.tolist(), rel=1e-12)
    book = {"S000": 0.05, "SPY": -0.02}
    assert cs.form.vol(truth.vector(book)) == pytest.approx(truth.vol(book), rel=1e-12)


def test_dropping_a_family_removes_only_that_family() -> None:
    cs = build(small_model(), vol_cap=0.1)
    w = cp.Variable(len(cs.symbols))
    full = cvxpy_constraints(w, cs)
    built = {"single_long", "single_short", "adv", "gross", "net_min", "net_max", "vol", *TASK_7}
    assert set(full) == built
    for family in built:
        rest = cvxpy_constraints(w, cs, drop=frozenset({family}))
        assert set(rest) == built - {family}
        assert {k: len(v) for k, v in rest.items()} == {
            k: len(v) for k, v in full.items() if k != family
        }


# --- only soft limits are relaxed (T5-3) ------------------------------------------------------


@pytest.mark.parametrize(
    "name",
    [
        "gross", "net_min", "net_max", "beta_min", "beta_max", "single_long", "single_long:S000",
        "single_short:S000", "sector", "sector:Energy", "adv:S000", "shortability", "vol",
        "box:S000",
    ],
)  # fmt: skip
def test_no_hard_limit_can_be_relaxed(name: str) -> None:
    cs = build(small_model(), vol_cap=0.1)
    with pytest.raises(ValueError, match="only turnover and style"):
        check_constraints(pd.Series({"S000": 0.1}), cs, relaxed={name: 9.0})
    with pytest.raises(ValueError, match="only turnover and style"):
        cvxpy_constraints(cp.Variable(8), cs, drop=frozenset(TASK_7), relaxed={name: 9.0})


# --- guards (Task 16) -------------------------------------------------------------------------


def test_duplicated_symbols_in_weights_and_in_the_book_are_refused() -> None:
    model = small_model()
    twice = pd.Series([0.01, 0.01], index=["S000", "S000"])
    cs = build(model)
    with pytest.raises(ValueError, match="duplicate symbols in weights"):
        check_constraints(twice, cs)
    with pytest.raises(ValueError, match="duplicate symbols in weights"):
        active_constraints(twice, cs)
    with pytest.raises(ValueError, match="duplicate symbols in w0"):
        build_constraint_set(
            model.symbols, model, market(model.symbols), w0=twice, config=config_with()
        )


def test_a_negative_vol_cap_is_refused() -> None:
    with pytest.raises(ValueError, match="vol_cap"):
        build(small_model(), vol_cap=-0.01)


def test_a_name_with_a_negative_beta_counts_with_its_sign() -> None:
    drawn = small_model()
    x = drawn.x.copy()
    x[drawn.symbols.index("S002"), 0] = -1.5
    model = small_model(x=x)
    limits = loose_limits(beta_min=-0.1, beta_max=0.1)
    cs = build(model, limits=limits)
    truth = oracle(model, limits)
    betas = dict(zip(cs.symbols, truth.betas, strict=True))
    assert betas["S002"] < -0.5
    assert cs.betas is not None
    assert cs.betas.tolist() == pytest.approx(truth.betas.tolist(), rel=1e-12)
    for book in ({"S002": 0.5}, {"S002": -0.5}):
        expected = truth.breaches(book)
        got = as_keys(check_constraints(pd.Series(book), cs))
        assert set(got) == set(expected)
        family = "beta_min" if book["S002"] > 0 else "beta_max"
        assert got[(family, "")] == pytest.approx(expected[(family, "")], rel=1e-12)


# restrict: the set without its pinned names (R4.3, R15; Task 6)


def assert_same_set(a: ConstraintSet, b: ConstraintSet) -> None:
    """Every field of the two sets is equal; arrays and the factor form's arrays by value and
    read-only."""
    for field in dataclasses.fields(ConstraintSet):
        x, y = getattr(a, field.name), getattr(b, field.name)
        if field.name == "form":
            pairs = [(x.x, y.x), (x.g, y.g), (x.specific_vol, y.specific_vol)]
        elif isinstance(x, np.ndarray):
            pairs = [(x, y)]
        else:
            assert x == y, field.name
            continue
        for got, want in pairs:
            assert np.array_equal(got, want), field.name
            assert not got.flags.writeable, field.name


RESTRICT_W0 = {"S000": 0.04, "S001": -0.03, "S002": 0.02, "XLK": 0.01}


def restrict_case(level: str) -> tuple[RiskModel, Any, dict[str, Any]]:
    """A set with every per-name difference: an unusable ADV, unshortable names, a shrink-only
    name and a netting box."""
    model = small_model()
    adv: dict[str, float] = dict.fromkeys(model.symbols, 1e12)
    adv["S002"] = math.nan
    adv["S003"] = 2e6
    mk = market(model.symbols, adv=adv, shortable={"S000": True, "S001": True, "S003": False})
    kw: dict[str, Any] = {"vol_cap": 0.1, "shrink_only": frozenset({"S001"})}
    if level == "pod":
        kw["mandate"] = PodMandate(max_gross=2.0, max_weight=0.05)
    return model, mk, kw


@pytest.mark.parametrize("level", ["fund", "pod"])
@pytest.mark.parametrize(
    "pinned",
    [frozenset({"S001"}), frozenset({"S000", "S003", "XLK"}), frozenset({"S002", "SPY"})],
)
def test_restrict_equals_the_set_built_on_the_remaining_names(
    level: str, pinned: frozenset[str]
) -> None:
    model, mk, kw = restrict_case(level)
    full = build(model, mk=mk, w0=RESTRICT_W0, turnover_offset=0.005, **kw)
    closing = sum(abs(RESTRICT_W0.get(s, 0.0)) for s in pinned)
    rest = [s for s in model.symbols if s not in pinned]
    want = build(
        model,
        rest,
        mk=mk,
        w0={s: v for s, v in RESTRICT_W0.items() if s not in pinned},
        turnover_offset=0.005,
        **kw,
    )
    got = restrict(full, pinned)
    assert got.turnover_offset == pytest.approx(0.005 + closing, abs=1e-15)
    assert_same_set(dataclasses.replace(got, turnover_offset=0.005), want)


def test_restrict_leaves_the_set_it_was_given_alone() -> None:
    model, mk, kw = restrict_case("fund")
    full = build(model, mk=mk, w0=RESTRICT_W0, **kw)
    restrict(full, frozenset({"S000"}))
    assert "S000" in full.symbols
    assert full.turnover_offset == 0.0
    assert len(full.w0) == len(full.symbols)


def test_restrict_of_nothing_changes_nothing() -> None:
    model, mk, kw = restrict_case("fund")
    full = build(model, mk=mk, w0=RESTRICT_W0, **kw)
    assert_same_set(restrict(full, frozenset()), full)


def test_restrict_twice_adds_both_closing_trades() -> None:
    model, mk, kw = restrict_case("fund")
    full = build(model, mk=mk, w0=RESTRICT_W0, **kw)
    once = restrict(full, frozenset({"S000"}))
    twice = restrict(once, frozenset({"S001"}))
    assert twice.turnover_offset == pytest.approx(0.07, abs=1e-15)
    assert_same_set(twice, restrict(full, frozenset({"S000", "S001"})))


def test_a_pinned_held_name_uses_up_turnover() -> None:
    """Task 6 (j): the closing trade of a pinned name still counts against `max_turnover`."""
    model = small_model()
    limits = loose_limits(max_turnover=0.05)
    full = build(model, limits=limits, w0={"S000": 0.04, "S001": 0.02})
    rest = restrict(full, frozenset({"S000"}))
    book = pd.Series({"S001": 0.035}, dtype="float64")
    breaches = check_constraints(book, rest)
    assert [b.limit for b in breaches] == ["turnover"]
    assert breaches[0].value == pytest.approx(0.04 + 0.015, abs=1e-15)
    assert breaches[0].threshold == 0.05
    assert check_constraints(pd.Series({"S001": 0.029}), rest) == ()


def test_restrict_refuses_a_name_outside_the_set() -> None:
    full = build(small_model())
    with pytest.raises(ValueError, match="not in the set"):
        restrict(full, frozenset({"S000", "ZZZ"}))


@pytest.mark.parametrize(("low", "high"), [(0.01, 0.05), (-0.05, -0.01)])
def test_restrict_refuses_a_name_whose_exact_box_excludes_zero(low: float, high: float) -> None:
    model = small_model()
    lower = pd.Series(-1.0, index=list(model.symbols))
    upper = pd.Series(1.0, index=list(model.symbols))
    lower["S000"], upper["S000"] = low, high
    full = build(model, box=(lower, upper))
    with pytest.raises(ValueError, match="excludes 0"):
        restrict(full, frozenset({"S000"}))


@pytest.mark.parametrize(("low", "high"), [(0.0, 0.05), (-0.05, 0.0)])
def test_restrict_accepts_a_box_that_ends_at_zero(low: float, high: float) -> None:
    model = small_model()
    lower = pd.Series(-1.0, index=list(model.symbols))
    upper = pd.Series(1.0, index=list(model.symbols))
    lower["S000"], upper["S000"] = low, high
    assert "S000" not in restrict(build(model, box=(lower, upper)), frozenset({"S000"})).symbols


# --- Task 7: the soft limits have one definition; the new families ----------------------------


def test_soft_expressions_equal_the_numpy_measures_on_random_books() -> None:
    model = risk_model(12, seed=11)
    names = list(model.symbols)
    w0 = {names[0]: 0.05, names[1]: -0.04}
    cs = build(model, w0=w0, turnover_offset=0.02)
    w = cp.Variable(len(cs.symbols))
    soft = soft_expressions(w, cs)
    assert list(soft) == ["turnover", "style:momentum", "style:value"]
    assert [limit for _, limit in soft.values()] == [
        cs.turnover_cap,
        cs.style_cap,
        cs.style_cap,
    ]
    truth = oracle(model, LimitsConfig(), n=12, sectors=SECTORS, w0=w0, turnover_offset=0.02)
    rng = np.random.default_rng(9)
    for _ in range(50):
        values = rng.normal(0.0, 0.05, len(cs.symbols))
        book = dict(zip(cs.symbols, values, strict=True))
        w.value = values
        assert float(soft["turnover"][0].value) == pytest.approx(truth.turnover(book), abs=1e-12)
        for style, exposure in truth.style(book).items():
            got = float(soft[f"style:{style}"][0].value)
            assert got == pytest.approx(abs(exposure), abs=1e-12)


def test_an_absent_soft_limit_has_no_expression() -> None:
    cs = build(small_model(), mandate=PodMandate())
    assert soft_expressions(cp.Variable(8), cs) == {}
    no_styles = build(small_model(styles=()))
    assert list(soft_expressions(cp.Variable(8), no_styles)) == ["turnover"]
    assert "style" not in cvxpy_constraints(cp.Variable(8), no_styles)


def test_the_cvxpy_form_of_turnover_and_styles_is_soft_expressions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cs = build(small_model())
    w = cp.Variable(len(cs.symbols))
    sentinel = cp.sum(w) * 3.0
    fake = {"turnover": (sentinel, 7.0), "style:momentum": (sentinel, 5.0)}
    monkeypatch.setattr(constraints, "soft_expressions", lambda w, cs: fake)
    out = cvxpy_constraints(w, cs)
    assert out["turnover"][0].args[0] is sentinel
    assert out["style"][0].args[0] is sentinel
    assert constants(out["turnover"][0]) == pytest.approx(7.0 - M, abs=1e-12)
    assert constants(out["style"][0]) == pytest.approx(5.0 - M, abs=1e-12)


def test_the_new_families_take_the_margin_and_a_relaxed_value() -> None:
    limits = LimitsConfig()
    cs = build(small_model(), limits=limits)
    w = cp.Variable(len(cs.symbols))
    out = cvxpy_constraints(w, cs)
    assert constants(out["beta_min"][0]) == pytest.approx(limits.beta_min + M, abs=1e-12)
    assert constants(out["beta_max"][0]) == pytest.approx(limits.beta_max - M, abs=1e-12)
    assert constants(out["sector"][0]) == pytest.approx(limits.max_sector_net - M, abs=1e-12)
    assert constants(out["turnover"][0]) == pytest.approx(limits.max_turnover - M, abs=1e-12)
    for con in out["style"]:
        assert constants(con) == pytest.approx(limits.max_style_exposure_sigma - M, abs=1e-12)
    relaxed = cvxpy_constraints(w, cs, relaxed={"turnover": 1.7, "style:value": 0.9})
    assert constants(relaxed["turnover"][0]) == pytest.approx(1.7 - M, abs=1e-12)
    assert [float(constants(c)) for c in relaxed["style"]] == pytest.approx(
        [limits.max_style_exposure_sigma - M, 0.9 - M], abs=1e-12
    )


def test_the_new_families_stay_vectorised() -> None:
    def count(n: int) -> int:
        model = risk_model(n, seed=3)
        out = cvxpy_constraints(cp.Variable(n + 1), build(model, vol_cap=0.1))
        return sum(len(v) for v in out.values())

    assert count(8) == count(60)


def test_a_model_without_sectors_has_no_sector_constraint() -> None:
    cs = build(diagonal_model([1e-4, 1e-4]))
    assert "sector" not in cvxpy_constraints(cp.Variable(3), cs)


# --- shortability: False covers, unknown is shrink-only (Task 8b, S2) --------------------------


def test_an_unknown_shortability_allows_no_new_and_no_larger_short() -> None:
    model = small_model()
    short: dict[str, bool | float] = dict.fromkeys(model.symbols, True)
    del short["S000"]
    short["S001"] = math.nan
    short["S002"] = False
    w0 = {"S000": -0.02, "S001": 0.03, "S002": -0.02}
    cs = build(model, mk=market(model.symbols, shortable=short), w0=w0)
    assert bounds_of(cs, "S000")[0] == -0.02  # keep the short, not one bit more
    assert bounds_of(cs, "S001")[0] == 0.0
    assert bounds_of(cs, "S002")[0] == 0.0  # a real False covers
    book = {"S000": -0.02, "S001": 0.0, "S002": 0.0}
    assert check_constraints(pd.Series(book), cs) == ()
    worse = {"S000": -0.03, "S001": -0.01, "S002": -0.02}
    got = {(b.limit, b.detail, b.threshold) for b in check_constraints(pd.Series(worse), cs)}
    assert got == {
        ("shortability", "S000", -0.02),
        ("shortability", "S001", 0.0),
        ("shortability", "S002", 0.0),
    }
    truth = oracle(model, loose_limits(), mk=market(model.symbols, shortable=short), w0=w0)
    assert set(truth.breaches(worse)) == {
        ("shortability", "S000"),
        ("shortability", "S001"),
        ("shortability", "S002"),
    }
    assert truth.breaches(book) == {}
