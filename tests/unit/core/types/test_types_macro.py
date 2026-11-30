"""Stage 33: the macro economist's output contract (plan D1). `AssetView` gains
`evidence_ids` (a claim for the citation check); `StressOverride` is the brief's "unless
justified": an explanation and the evidence ids it rests on; `MacroOutlook.stress_override`
is optional."""

from datetime import date
from typing import Any

import pytest
from pydantic import ValidationError

from atlas.agents.evidence import check_citations
from atlas.core import types
from atlas.core.types.research import AssetView, Direction, MacroOutlook, StressOverride


def _view(**kw: Any) -> AssetView:
    base: dict[str, Any] = {
        "etf": "TLT",
        "direction": Direction.LONG,
        "conviction": 0.6,
        "horizon_days": 21,
        "evidence_ids": ("macro:DGS10:2020-03-16",),
    }
    return AssetView(**{**base, **kw})


def _override(**kw: Any) -> StressOverride:
    base: dict[str, Any] = {
        "explanation": "The Fed cut to zero overnight [E:evt:macro:fomc-2020-03-15].",
        "evidence_ids": ("evt:macro:fomc-2020-03-15",),
    }
    return StressOverride(**{**base, **kw})


def _outlook(**kw: Any) -> MacroOutlook:
    base: dict[str, Any] = {
        "as_of": date(2020, 3, 16),
        "regime_summary": "Crisis vol, down trend [E:regime:2020-03-16:market].",
        "growth": "Collapsing [E:macro:ICSA:2020-03-16].",
        "inflation": "Falling [E:macro:CPIAUCSL:2020-03-16].",
        "policy": "Zero rates [E:macro:DGS10:2020-03-16].",
        "credit": "Widening [E:macro:BAA10Y:2020-03-16].",
        "risks": ("Funding stress [E:macro:BAA10Y:2020-03-16].",),
        "asset_views": (_view(),),
        "sector_tilts": {"Utilities": 0.3},
        "risk_appetite": 0.2,
        "evidence": ("regime:2020-03-16:market",),
    }
    return MacroOutlook(**{**base, **kw})


KNOWN = {
    "regime:2020-03-16:market",
    "macro:DGS10:2020-03-16",
    "macro:ICSA:2020-03-16",
    "macro:CPIAUCSL:2020-03-16",
    "macro:BAA10Y:2020-03-16",
}
"""Every id the sample outlook cites except the override's."""


def test_an_asset_view_cites_evidence_and_defaults_to_none() -> None:
    assert _view().evidence_ids == ("macro:DGS10:2020-03-16",)
    bare = AssetView(etf="SPY", direction=Direction.SHORT, conviction=0.5, horizon_days=10)
    assert bare.evidence_ids == ()
    with pytest.raises(ValidationError):
        _view(evidence_ids=("",))


def test_an_asset_view_is_a_claim_for_the_citation_check() -> None:
    known = KNOWN
    good = check_citations(_outlook(), known)
    assert good.ok
    assert "macro:DGS10:2020-03-16" in good.cited
    uncited = check_citations(_outlook(asset_views=(_view(evidence_ids=()),)), known)
    assert not uncited.ok
    assert uncited.uncited_claims == ("asset_views[0]",)


def test_a_stress_override_needs_an_explanation_and_at_least_one_evidence_id() -> None:
    o = _override()
    assert o.evidence_ids == ("evt:macro:fomc-2020-03-15",)
    for bad in ({"explanation": ""}, {"explanation": "  "}, {"evidence_ids": ()}):
        with pytest.raises(ValidationError):
            _override(**bad)
    with pytest.raises(ValidationError):
        _override(evidence_ids=("",))
    with pytest.raises(ValidationError):
        StressOverride.model_validate({"explanation": "x", "evidence_ids": ["a"], "x": 1})


def test_the_stress_override_is_optional_and_a_claim() -> None:
    assert _outlook().stress_override is None
    data = _outlook().model_dump()
    data.pop("stress_override")
    assert MacroOutlook.model_validate(data).stress_override is None
    known = KNOWN
    report = check_citations(_outlook(stress_override=_override()), known)
    assert report.unknown == ("evt:macro:fomc-2020-03-15",)


def test_json_round_trip_keeps_every_field() -> None:
    outlook = _outlook(stress_override=_override(), risk_appetite=0.7)
    assert MacroOutlook.model_validate_json(outlook.model_dump_json()) == outlook


def test_the_types_package_exports_the_override() -> None:
    assert types.StressOverride is StressOverride
    assert "StressOverride" in types.__all__
