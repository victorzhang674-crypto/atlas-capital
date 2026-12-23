"""Stage 42 Task 5: the constraint set, its numpy check, its active set and the first cvxpy
families (`atlas.portfolio.constraints`; plan R4, R10, R15), against the independent oracle."""

import ast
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
from atlas.portfolio.constraints import (
    ConstraintSet,
    active_constraints,
    build_constraint_set,
    check_constraints,
    cvxpy_constraints,
)
from atlas.quant.risk_model.factor_model import MARKET, RiskModel

M = 1e-6
UNBUILT = ("beta_min", "beta_max", "sector", "style", "turnover")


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


@pytest.mark.parametrize("nav", [0.0, -1.0, math.nan])
def test_a_bad_nav_raises(nav: float) -> None:
    model = small_model()
    with pytest.raises(ValueError, match="nav"):
        build(model, mk=market(model.symbols, nav=nav))


# --- the margin (R4.1) ------------------------------------------------------------------------


def solver_limits(cs: ConstraintSet) -> dict[str, np.ndarray]:
    w = cp.Variable(len(cs.symbols))
    cons = cvxpy_constraints(w, cs, drop=frozenset(UNBUILT))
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
    cons = cvxpy_constraints(w, cs, drop=frozenset(UNBUILT))
    assert float(constants(cons["gross"][0])) == pytest.approx(2.0 - M, abs=1e-15)
    assert constants(cons["single_long"][0]) == pytest.approx(0.05 - M, abs=1e-15)
    assert constants(cons["single_short"][0]) == pytest.approx(-(0.03 - M), abs=1e-15)
    adv = [float(np.max(np.abs(constants(c)))) for c in cons["adv"]]
    assert adv == pytest.approx([0.06 - M] * 2, abs=1e-15)
    assert float(constants(cons["vol"][0])) == pytest.approx(0.1 * (1 - M), rel=1e-15)


def test_a_cap_smaller_than_the_margin_stays_at_zero() -> None:
    model = small_model()
    cs = build(model, mk=market(model.symbols, adv=1.0))
    w = cp.Variable(len(cs.symbols))
    cons = cvxpy_constraints(w, cs, drop=frozenset(UNBUILT))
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
    cons = cvxpy_constraints(w, cs, drop=frozenset(UNBUILT))
    lo, hi = (constants(c) for c in cons["box"])
    assert lo.tolist() == [0.0 if s == "S000" else -0.0300001 for s in cs.symbols]
    assert hi.tolist() == [0.0200001] * 8


# --- the cvxpy families -----------------------------------------------------------------------


@pytest.mark.parametrize("family", ["beta_min", "beta_max", "sector", "style", "turnover"])
def test_a_family_that_is_set_but_not_built_raises(family: str) -> None:
    cs = build(small_model())
    w = cp.Variable(len(cs.symbols))
    drop = frozenset(UNBUILT) - {family}
    with pytest.raises(NotImplementedError, match=family):
        cvxpy_constraints(w, cs, drop=drop)


def test_a_family_that_is_not_set_needs_no_drop() -> None:
    cs = build(small_model(), mandate=PodMandate(), vol_cap=0.1)
    cons = cvxpy_constraints(cp.Variable(8), cs)
    assert set(cons) == {"single_long", "single_short", "adv", "gross", "vol"}


def test_an_unknown_family_to_drop_or_relax_raises() -> None:
    cs = build(small_model())
    w = cp.Variable(len(cs.symbols))
    with pytest.raises(ValueError, match="gros"):
        cvxpy_constraints(w, cs, drop=frozenset({"gros", *UNBUILT}))
    with pytest.raises(ValueError, match="gross"):
        cvxpy_constraints(w, cs, drop=frozenset(UNBUILT), relaxed={"gross": 3.0})


def test_the_families_are_vectorised() -> None:
    def count(n: int) -> int:
        model = risk_model(n, seed=3)
        cs = build(model, vol_cap=0.1, mk=market(model.symbols, shortable=False))
        cons = cvxpy_constraints(cp.Variable(len(cs.symbols)), cs, drop=frozenset(UNBUILT))
        return sum(len(v) for v in cons.values())

    assert count(5) == count(60)


@pytest.mark.parametrize("family", ["gross", "net_max", "net_min", "single_long", "vol", "adv"])
def test_a_solved_problem_holds_the_families_built(family: str) -> None:
    model = small_model()
    over: dict[str, Any] = {
        "gross": {"max_gross": 0.3},
        "net_max": {"net_max": 0.1},
        "net_min": {"net_min": 0.2},
        "single_long": {"max_single_long": 0.04},
        "vol": {},
        "adv": {},
    }[family]
    limits = loose_limits(**over)
    mk = market(model.symbols, adv=5e5 if family == "adv" else 1e12)
    vol_cap = 0.05 if family == "vol" else None
    cs = build(model, limits=limits, mk=mk, vol_cap=vol_cap)
    w = cp.Variable(len(cs.symbols))
    cons = cvxpy_constraints(w, cs, drop=frozenset(UNBUILT))
    sign = -1.0 if family == "net_min" else 1.0
    objective = sign * cp.sum(w) if family != "gross" else cp.norm1(w - 1.0) * -1
    extra = [w <= 0.3, w >= -0.3]
    if family == "gross":
        objective = cp.sum(w)
    problem = cp.Problem(cp.Maximize(objective), [c for v in cons.values() for c in v] + extra)
    problem.solve(solver=cp.CLARABEL)
    assert problem.status == cp.OPTIMAL
    book = dict(zip(cs.symbols, w.value, strict=True))
    found = oracle(model, limits, mk=mk, vol_cap=vol_cap).breaches(book)
    built = ("gross", "net_min", "net_max", "single_long", "single_short", "adv", "vol")
    assert not [name for name, _ in found if name.split(":")[0] in built]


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
        max_gross=1.0,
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
    rng = np.random.default_rng(5)
    seen: set[str] = set()
    clean = 0
    for trial in range(200):
        scale = [0.0, 0.01, 0.05, 0.15][trial % 4]
        book = {s: float(rng.normal(0.0, scale)) for s in model.symbols}
        if trial % 8 == 1:  # a feasible book near w0
            book = {s: w0.get(s, 0.0) for s in model.symbols}
        expected = truth.breaches(book)
        got = as_keys(check_constraints(pd.Series(book), cs))
        assert set(got) == set(expected), trial
        for key, (value, threshold) in expected.items():
            assert got[key] == pytest.approx((value, threshold), abs=1e-12), (trial, key)
        seen |= {name.split(":")[0] for name, _ in got}
        clean += not got
    assert seen == {
        "gross", "net_min", "net_max", "beta_min", "beta_max", "single_long", "single_short",
        "sector", "style", "adv", "shortability", "turnover", "vol",
    }  # fmt: skip
    assert clean >= 20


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
