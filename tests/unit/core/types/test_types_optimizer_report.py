"""Stage 42 Task 3: the optimiser's contracts (`Relaxation`, `OptimizerReport`; plan R13)."""

from datetime import date
from typing import Any

import pytest
from pydantic import ValidationError

from atlas.core.types import (
    FrozenDict,
    OptimizerReport,
    OptimizerStatus,
    PodStatus,
    Relaxation,
)

D = date(2024, 1, 2)
RELAX = Relaxation(constraint="turnover", limit=1.0, relaxed_to=1.2)


def report(**over: Any) -> OptimizerReport:
    fields: dict[str, Any] = {
        "status": OptimizerStatus.OPTIMAL,
        "binding_constraints": ("gross",),
        "ex_ante_vol": 0.08,
        "beta": 0.1,
        "relaxations": (),
        "as_of": D,
        "target_vol": 0.09,
        "fund_target_vol": 0.10,
        "risk_scalar": 1.0,
        "gross": 1.5,
        "net": 0.2,
        "turnover": 0.3,
        "solver": "CLARABEL",
        "solver_attempts": ("fund:CLARABEL:optimal",),
        "model_as_of": date(2023, 12, 29),
        "model_age_sessions": 2,
        "pod_status": {"systematic": PodStatus.OPTIMIZED},
        "pod_books": {"systematic": {"AAPL": 0.02}},
        "pod_targets": {"systematic": {"AAPL": 0.01}},
        "pod_vols": {"systematic": 0.03},
        "pod_vol_budgets": {"systematic": 0.05},
        "pod_risk_aversion": {"systematic": 4.0},
        "dust_gross": {"systematic": 0.001},
        "closed": {"exit": ("XOM",)},
        "dust": ("MSFT",),
        "dust_kept": (),
        "alerts": (),
    }
    fields.update(over)
    return OptimizerReport(**fields)


def test_enum_values_are_upper_case_and_complete() -> None:
    assert [s.value for s in OptimizerStatus] == ["OPTIMAL", "RELAXED", "KEPT_BOOK"]
    assert [s.value for s in PodStatus] == [
        "OPTIMIZED",
        "WEIGHTS",
        "WEIGHTS_SCALED",
        "FLAT",
        "HELD_NO_PROPOSAL",
        "HELD_MIXED_PROPOSAL",
        "HELD_STALE_WEIGHTS",
        "HELD_NO_USABLE_VIEW",
        "ZERO_BUDGET",
        "KEPT_SOLVER_FAILED",
    ]
    for enum in (OptimizerStatus, PodStatus):
        assert all(member.name == member.value for member in enum)


def test_a_relaxation_must_loosen_its_limit() -> None:
    for relaxed_to in (1.0, 0.9):
        with pytest.raises(ValidationError, match=r"relaxed_to .* must exceed limit"):
            Relaxation(constraint="turnover", limit=1.0, relaxed_to=relaxed_to)
    assert Relaxation(constraint="turnover", limit=1.0, relaxed_to=1.0 + 1e-9).relaxed_to > 1.0


def test_optimal_has_no_relaxation_and_relaxed_has_one() -> None:
    report(status=OptimizerStatus.OPTIMAL)
    with pytest.raises(ValidationError, match="OPTIMAL report cannot carry relaxations"):
        report(status=OptimizerStatus.OPTIMAL, relaxations=(RELAX,))
    report(status=OptimizerStatus.RELAXED, relaxations=(RELAX,))
    with pytest.raises(ValidationError, match="RELAXED report needs at least one relaxation"):
        report(status=OptimizerStatus.RELAXED)


def test_a_kept_book_needs_an_alert() -> None:
    report(status=OptimizerStatus.KEPT_BOOK, alerts=("fund problem infeasible",))
    with pytest.raises(ValidationError, match="KEPT_BOOK report needs at least one alert"):
        report(status=OptimizerStatus.KEPT_BOOK)


def test_the_target_vol_never_exceeds_the_fund_target() -> None:
    report(target_vol=0.10, fund_target_vol=0.10)
    report(target_vol=0.10 * (1 + 5e-10), fund_target_vol=0.10)
    with pytest.raises(ValidationError, match=r"target_vol .* exceeds fund_target_vol"):
        report(target_vol=0.10 * (1 + 2e-9), fund_target_vol=0.10)


def test_a_zero_target_vol_is_allowed() -> None:
    assert report(target_vol=0.0).target_vol == 0.0


@pytest.mark.parametrize("field", ["ex_ante_vol", "beta"])
def test_only_a_kept_book_may_lack_vol_or_beta(field: str) -> None:
    for status, extra in (
        (OptimizerStatus.OPTIMAL, {}),
        (OptimizerStatus.RELAXED, {"relaxations": (RELAX,)}),
    ):
        with pytest.raises(ValidationError, match="only a KEPT_BOOK report may lack"):
            report(status=status, **{field: None}, **extra)
    kept = report(status=OptimizerStatus.KEPT_BOOK, alerts=("x",), **{field: None})
    assert getattr(kept, field) is None


@pytest.mark.parametrize(
    "bad",
    [
        {"ex_ante_vol": -0.01},
        {"target_vol": -0.01},
        {"fund_target_vol": 0.0},
        {"risk_scalar": 0.0},
        {"risk_scalar": 1.01},
        {"gross": -0.1},
        {"turnover": -0.1},
        {"model_age_sessions": -1},
        {"model_age_sessions": True},
        {"beta": float("nan")},
        {"net": float("inf")},
        {"binding_constraints": ("  ",)},
        {"solver_attempts": ("",)},
        {"alerts": ("",)},
        {"pod_vols": {"systematic": -0.01}},
        {"pod_vol_budgets": {"systematic": -0.01}},
        {"pod_risk_aversion": {"systematic": -1.0}},
        {"dust_gross": {"systematic": -0.001}},
        {"pod_status": {"systematic": "OPTIMISED"}},
        {"pod_books": {"systematic": {"AAPL": 0.01, "aapl": 0.02}}},
        {"pod_vols": {"Systematic": 0.01, "systematic": 0.01}},
        {"unknown": 1},
    ],
)
def test_bad_fields_are_refused(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        report(**bad)


def test_the_report_round_trips_through_json_and_cannot_be_changed() -> None:
    original = report(
        status=OptimizerStatus.RELAXED,
        relaxations=(RELAX,),
        closed={"exit": (" brk-b ",)},
        alerts=("a",),
    )
    again = OptimizerReport.model_validate_json(original.model_dump_json())
    assert again == original
    assert hash(again) == hash(original)
    assert again.closed["exit"] == ("BRK.B",)
    assert isinstance(again.pod_books["systematic"], FrozenDict)
    with pytest.raises(ValidationError):
        again.gross = 0.0  # type: ignore[misc]
    with pytest.raises(TypeError):
        again.pod_books["systematic"]["AAPL"] = 1.0  # type: ignore[index]


def test_the_maps_and_lists_default_to_empty_and_frozen() -> None:
    bare = OptimizerReport(
        status=OptimizerStatus.OPTIMAL,
        ex_ante_vol=0.0,
        beta=0.0,
        as_of=D,
        target_vol=0.0,
        fund_target_vol=0.1,
        risk_scalar=1.0,
        gross=0.0,
        net=0.0,
        turnover=0.0,
        solver=None,
        model_as_of=D,
        model_age_sessions=0,
    )
    assert bare.binding_constraints == bare.relaxations == bare.solver_attempts == ()
    assert bare.dust == bare.dust_kept == bare.alerts == ()
    for name in (
        "pod_status",
        "pod_books",
        "pod_targets",
        "pod_vols",
        "pod_vol_budgets",
        "pod_risk_aversion",
        "dust_gross",
        "closed",
    ):
        value = getattr(bare, name)
        assert isinstance(value, FrozenDict) and not value, name
