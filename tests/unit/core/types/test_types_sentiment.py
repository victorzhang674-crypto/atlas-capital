"""Stage 32: the sentiment analyst's output contract. `SentimentReport` is an `AnalystReport`
with the analyst's `sentiment_score`, the numeric `baseline_score` it is anchored on and an
optional `divergence` (why the score leaves the band, with the evidence ids it rests on)."""

from datetime import date
from typing import Any

import pytest
from pydantic import ValidationError

from atlas.agents.evidence import cap_confidence, check_citations
from atlas.core import types
from atlas.core.types.research import (
    AnalystReport,
    Direction,
    ScoreDivergence,
    SentimentReport,
    Signal,
)


def _divergence(**kw: Any) -> ScoreDivergence:
    base: dict[str, Any] = {
        "explanation": "The lexicon reads 'beats' as neutral [E:news:a1].",
        "evidence_ids": ("news:a1",),
    }
    return ScoreDivergence(**{**base, **kw})


def _report(**kw: Any) -> SentimentReport:
    base: dict[str, Any] = {
        "ticker": "AAA",
        "as_of": date(2024, 3, 1),
        "analyst": "sentiment_analyst",
        "summary": "Level vs trend: positive [E:sent:AAA:2024-03-01:level].",
        "signals": (
            Signal(
                name="sentiment_level",
                direction=Direction.LONG,
                strength=0.4,
                evidence_ids=("sent:AAA:2024-03-01:level",),
            ),
        ),
        "risks": ("Crowded optimism [E:sent:AAA:2024-03-01:level].",),
        "confidence": 0.5,
        "sentiment_score": 0.3,
        "baseline_score": 0.25,
    }
    return SentimentReport(**{**base, **kw})


def test_a_sentiment_report_is_an_analyst_report() -> None:
    report = _report()
    assert isinstance(report, AnalystReport)
    assert (report.sentiment_score, report.baseline_score, report.divergence) == (0.3, 0.25, None)


def test_the_scores_and_the_divergence_are_optional() -> None:
    data = _report().model_dump()
    for name in ("sentiment_score", "baseline_score", "divergence"):
        data.pop(name)
    report = SentimentReport.model_validate(data)
    assert (report.sentiment_score, report.baseline_score, report.divergence) == (None, None, None)


@pytest.mark.parametrize("field", ["sentiment_score", "baseline_score"])
@pytest.mark.parametrize("value", [-1.0, 0.0, 1.0])
def test_scores_on_the_lexicon_scale_are_kept(field: str, value: float) -> None:
    assert getattr(_report(**{field: value}), field) == value


@pytest.mark.parametrize("field", ["sentiment_score", "baseline_score"])
@pytest.mark.parametrize("bad", [-1.01, 1.01, float("nan"), float("inf"), True, "high"])
def test_scores_off_the_scale_are_refused(field: str, bad: object) -> None:
    with pytest.raises(ValidationError, match=field):
        _report(**{field: bad})


def test_a_divergence_needs_an_explanation_and_at_least_one_evidence_id() -> None:
    d = _divergence()
    assert (d.explanation, d.evidence_ids) == (
        "The lexicon reads 'beats' as neutral [E:news:a1].",
        ("news:a1",),
    )
    for bad in ({"explanation": ""}, {"explanation": "   "}, {"evidence_ids": ()}):
        with pytest.raises(ValidationError):
            _divergence(**bad)
    with pytest.raises(ValidationError):
        _divergence(evidence_ids=("",))
    with pytest.raises(ValidationError):
        ScoreDivergence.model_validate({"explanation": "x", "evidence_ids": ["news:1"], "x": 1})


def test_extra_keys_are_refused() -> None:
    data = _report().model_dump()
    data["anchor"] = 0.1
    with pytest.raises(ValidationError):
        SentimentReport.model_validate(data)


def test_json_round_trip_keeps_every_field() -> None:
    report = _report(divergence=_divergence(), sentiment_score=-0.2)
    assert SentimentReport.model_validate_json(report.model_dump_json()) == report


def test_cap_confidence_keeps_the_subclass_and_the_scores() -> None:
    capped = cap_confidence(_report(confidence=0.9, divergence=_divergence()), 0.3)
    assert isinstance(capped, SentimentReport)
    assert capped.confidence == 0.3
    assert (capped.sentiment_score, capped.divergence) == (0.3, _divergence())


def test_the_divergence_is_a_claim_for_the_citation_check() -> None:
    known = {"sent:AAA:2024-03-01:level", "news:a1"}
    good = check_citations(_report(divergence=_divergence()), known)
    assert good.ok and "news:a1" in good.cited
    unknown = check_citations(_report(divergence=_divergence(evidence_ids=("news:zz",))), known)
    assert unknown.unknown == ("news:zz",)


def test_the_types_package_exports_them() -> None:
    assert types.SentimentReport is SentimentReport
    assert types.ScoreDivergence is ScoreDivergence
    assert {"SentimentReport", "ScoreDivergence"} <= set(types.__all__)
