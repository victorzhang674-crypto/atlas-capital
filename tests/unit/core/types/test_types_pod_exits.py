"""Stage 38 (plan D8): `PodProposal.exits`, the names a pod closes, from the brief's
`PodProposal{views, exits[], rationale}`."""

from datetime import date

import pytest
from pydantic import ValidationError

from atlas.core.types import PodProposal, View

DAY = date(2026, 11, 24)


def _proposal(**kw: object) -> PodProposal:
    return PodProposal.model_validate(
        {
            "id": "prop_01JTEST0000000000000000000",
            "pod": "fundamental_ls",
            "as_of": DAY,
            "rationale": "r",
            **kw,
        }
    )


def _view(ticker: str) -> dict[str, object]:
    return View(ticker=ticker, exp_return=0.1, confidence=0.5, horizon_days=21).model_dump()


def test_exits_default_to_none_and_round_trip() -> None:
    assert _proposal().exits == ()
    proposal = _proposal(exits=["aapl", "MSFT"])
    assert proposal.exits == ("AAPL", "MSFT")  # symbols normalised
    assert PodProposal.model_validate_json(proposal.model_dump_json()) == proposal


def test_an_exit_is_named_once() -> None:
    with pytest.raises(ValidationError, match="more than once"):
        _proposal(exits=["AAPL", "aapl"])


def test_a_name_cannot_be_both_exited_and_held() -> None:
    with pytest.raises(ValidationError, match=r"AAPL.*both"):
        _proposal(views=[_view("AAPL")], exits=["AAPL"])
    with pytest.raises(ValidationError, match=r"MSFT.*both"):
        _proposal(target_weights={"MSFT": 0.1}, exits=["MSFT"])
