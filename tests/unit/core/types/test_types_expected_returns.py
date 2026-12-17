"""Stage 41 Task 2: the `ExpectedReturns` contract (plan R14)."""

from datetime import date
from typing import Any

import pytest
from pydantic import ValidationError

from atlas.core.types import ExpectedReturns
from atlas.core.types.base import FrozenDict

D = date(2024, 1, 2)


def _valid() -> dict[str, Any]:
    return {
        "as_of": D,
        "mu": {"AAPL": 0.05, "MSFT": -0.02},
        "source_contributions": {
            "AAPL": {"prior": 0.0, "momentum": 0.005, "fundamental_ls": 0.045},
            "MSFT": {"prior": 0.0, "systematic": -0.02},
        },
    }


def test_a_valid_instance() -> None:
    er = ExpectedReturns.model_validate(_valid())
    assert er.mu["AAPL"] == 0.05
    assert er.source_contributions["MSFT"]["systematic"] == -0.02
    assert isinstance(er.mu, FrozenDict)
    assert isinstance(er.source_contributions, FrozenDict)
    assert isinstance(er.source_contributions["AAPL"], FrozenDict)


def test_it_is_hashable_and_immutable() -> None:
    er = ExpectedReturns.model_validate(_valid())
    assert hash(er) == hash(ExpectedReturns.model_validate_json(er.model_dump_json()))
    with pytest.raises(TypeError):
        er.source_contributions["AAPL"]["x"] = 1.0  # type: ignore[index]
    with pytest.raises(TypeError):
        er.mu["AAPL"] = 1.0  # type: ignore[index]
    with pytest.raises(ValidationError):
        er.as_of = D  # type: ignore[misc]


def test_json_round_trip() -> None:
    er = ExpectedReturns.model_validate(_valid())
    assert ExpectedReturns.model_validate_json(er.model_dump_json()) == er
    assert ExpectedReturns.model_validate(er.model_dump(mode="json")) == er


def test_the_sources_must_add_up_to_mu() -> None:
    bad = _valid()
    bad["mu"] = {"AAPL": 0.05 + 2e-9, "MSFT": -0.02}
    with pytest.raises(ValidationError, match="AAPL"):
        ExpectedReturns.model_validate(bad)


def test_a_sum_within_the_tolerance_is_accepted() -> None:
    ok = _valid()
    ok["mu"] = {"AAPL": 0.05 + 5e-10, "MSFT": -0.02}
    ExpectedReturns.model_validate(ok)


def test_the_symbol_sets_must_match() -> None:
    bad = _valid()
    bad["source_contributions"] = {"AAPL": bad["source_contributions"]["AAPL"]}
    with pytest.raises(ValidationError, match="same symbols"):
        ExpectedReturns.model_validate(bad)
    bad = _valid()
    bad["mu"] = {"AAPL": 0.05}
    with pytest.raises(ValidationError, match="same symbols"):
        ExpectedReturns.model_validate(bad)


def test_every_symbol_needs_a_prior_entry() -> None:
    bad = _valid()
    bad["source_contributions"]["MSFT"] = {"systematic": -0.02}
    with pytest.raises(ValidationError, match="prior"):
        ExpectedReturns.model_validate(bad)


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -float("inf")])
def test_non_finite_numbers_are_refused(value: float) -> None:
    bad = _valid()
    bad["mu"] = {"AAPL": value, "MSFT": -0.02}
    with pytest.raises(ValidationError):
        ExpectedReturns.model_validate(bad)
    bad = _valid()
    bad["source_contributions"]["AAPL"]["momentum"] = value
    with pytest.raises(ValidationError):
        ExpectedReturns.model_validate(bad)


def test_a_bool_is_not_a_number() -> None:
    bad = _valid()
    bad["mu"] = {"AAPL": True, "MSFT": -0.02}
    with pytest.raises(ValidationError):
        ExpectedReturns.model_validate(bad)


def test_symbol_keys_are_normalised() -> None:
    er = ExpectedReturns.model_validate(
        {
            "as_of": D,
            "mu": {"brk.b": 0.01},
            "source_contributions": {"BRK.B": {"prior": 0.01}},
        }
    )
    assert set(er.mu) == set(er.source_contributions) == {"BRK.B"}


def test_two_keys_that_normalise_to_one_symbol_are_refused() -> None:
    with pytest.raises(ValidationError, match="normalise"):
        ExpectedReturns.model_validate(
            {
                "as_of": D,
                "mu": {"BRK.B": 0.01, "BRK-B": 0.01},
                "source_contributions": {"BRK-B": {"prior": 0.01}},
            }
        )
    with pytest.raises(ValidationError, match="normalise"):
        ExpectedReturns.model_validate(
            {
                "as_of": D,
                "mu": {"BRK-B": 0.01},
                "source_contributions": {
                    "BRK.B": {"prior": 0.01},
                    "BRK-B": {"prior": 0.01},
                },
            }
        )


def test_source_names_are_unique_ignoring_case() -> None:
    bad = _valid()
    bad["source_contributions"]["AAPL"] = {"prior": 0.0, "Momentum": 0.005, "momentum": 0.045}
    with pytest.raises(ValidationError):
        ExpectedReturns.model_validate(bad)


def test_an_empty_result_is_valid() -> None:
    er = ExpectedReturns(as_of=D, mu={}, source_contributions={})
    assert len(er.mu) == 0


def test_unknown_fields_are_refused() -> None:
    bad = _valid()
    bad["extra"] = 1
    with pytest.raises(ValidationError):
        ExpectedReturns.model_validate(bad)


def test_the_docstring_describes_a_pods_entry_as_its_share_of_the_joint_posterior() -> None:
    # Decision D11/D12: a pod's entry is its share of the joint posterior, cross-pod coupling
    # included, not a pod-alone posterior; the contract is what Stage 42 reads.
    doc = " ".join((ExpectedReturns.__doc__ or "").split())
    assert "joint posterior" in doc
    assert "coupling" in doc
    assert "part of `mu` that its views explain" not in doc
