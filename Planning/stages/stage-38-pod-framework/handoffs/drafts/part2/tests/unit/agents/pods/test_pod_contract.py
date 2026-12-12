"""Stage 38 Task 2 (plan D1): `PodProposal.exits` and the proposal's consistency checks."""

from datetime import date
from typing import Any

import pytest
from pydantic import ValidationError

from atlas.core.types import IdPrefix, PodProposal, View, new_id

DAY = date(2024, 5, 1)


def _view(ticker: str, exp_return: float = 0.10) -> View:
    return View(ticker=ticker, exp_return=exp_return, confidence=0.5, horizon_days=63)


def _proposal(**overrides: Any) -> PodProposal:
    fields: dict[str, Any] = {
        "id": new_id(IdPrefix.PROPOSAL),
        "pod": "fundamental_ls",
        "as_of": DAY,
        "rationale": "r",
    }
    fields.update(overrides)
    return PodProposal(**fields)


def test_exits_default_to_none() -> None:
    assert _proposal().exits == ()


def test_exits_are_normalised_symbols_and_round_trip() -> None:
    proposal = _proposal(views=(_view("AAPL"),), exits=("xom", "JPM"))
    assert proposal.exits == ("XOM", "JPM")
    again = PodProposal.model_validate_json(proposal.model_dump_json())
    assert again == proposal
    assert PodProposal.model_validate(proposal.model_dump()) == proposal


def test_a_view_ticker_appears_once() -> None:
    with pytest.raises(ValidationError, match="views name AAPL more than once"):
        _proposal(views=(_view("AAPL"), _view("aapl", -0.1)))


def test_an_exit_appears_once() -> None:
    with pytest.raises(ValidationError, match="exits name XOM more than once"):
        _proposal(exits=("XOM", "xom"))


def test_a_ticker_is_not_both_a_view_and_an_exit() -> None:
    with pytest.raises(ValidationError, match="both a view and an exit: AAPL"):
        _proposal(views=(_view("AAPL"),), exits=("AAPL",))


def test_an_exit_has_no_target_weight() -> None:
    with pytest.raises(ValidationError, match="both a target weight and an exit: MSFT"):
        _proposal(target_weights={"MSFT": 0.02}, exits=("MSFT",))


def test_model_copy_revalidates_the_checks() -> None:
    proposal = _proposal(views=(_view("AAPL"),))
    with pytest.raises(ValidationError, match="both a view and an exit"):
        proposal.model_copy(update={"exits": ("AAPL",)})

