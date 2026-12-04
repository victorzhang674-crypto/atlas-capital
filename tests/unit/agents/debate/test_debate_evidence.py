"""Stage 35 Task 3: the analysts' reports as the debate's evidence (plan D1)."""

from datetime import UTC, date, datetime

import pytest
from debate_world import DAY, outlook
from pydantic import BaseModel

from atlas.agents.debate.evidence import MACRO_SOURCE, SOURCE, debate_evidence
from atlas.core.errors import DataError
from atlas.core.pit import AsOf
from atlas.core.types import (
    AnalystReport,
    Direction,
    Impact,
    NewsCatalyst,
    NewsReport,
    ScoreDivergence,
    SentimentReport,
    Signal,
    TechnicalReport,
    TechnicalSignal,
    Timing,
)
from atlas.data.view import guard_evidence

AS_OF = AsOf.for_session(DAY)


def fundamental() -> AnalystReport:
    return AnalystReport(
        ticker="AAPL",
        as_of=DAY,
        analyst="fundamental_analyst",
        summary="Margins rose to 46.6% [E:fund:AAPL:gm] and cash is ample.",
        signals=(
            Signal(
                name="valuation",
                direction=Direction.SHORT,
                strength=0.6,
                evidence_ids=("fund:AAPL:pe",),
            ),
            Signal(
                name="quality",
                direction=Direction.LONG,
                strength=0.8,
                evidence_ids=("fund:AAPL:gm", "fund:AAPL:roe"),
            ),
        ),
        risks=("China revenue fell 8% [E:fund:AAPL:china].", "Buyback pace may slow."),
        confidence=0.7,
    )


def technical() -> TechnicalReport:
    return TechnicalReport(
        ticker="AAPL",
        as_of=DAY,
        analyst="technical_analyst",
        summary="Below the 200-day average.",
        signals=(
            TechnicalSignal(
                name="trend",
                direction=Direction.SHORT,
                strength=0.4,
                evidence_ids=("tech:AAPL:ma",),
                timing=Timing.WAIT_FOR_PULLBACK,
                suggested_stop_pct=0.08,
            ),
        ),
        risks=(),
        confidence=0.5,
    )


def by_id(items):  # type: ignore[no-untyped-def]
    return {e.id: e for e in items}


def test_report_items_ids_and_texts() -> None:
    items = debate_evidence({"fundamental_analyst": fundamental()}, AS_OF, symbol="AAPL")
    assert [e.id for e in items] == [
        "rpt:fundamental_analyst:summary",
        "rpt:fundamental_analyst:sig:valuation",
        "rpt:fundamental_analyst:sig:quality",
        "rpt:fundamental_analyst:risk:1",
        "rpt:fundamental_analyst:risk:2",
    ]
    found = by_id(items)
    assert found["rpt:fundamental_analyst:summary"].text == (
        "fundamental_analyst on AAPL, confidence 0.7: "
        "Margins rose to 46.6% (source fund:AAPL:gm) and cash is ample."
    )
    assert found["rpt:fundamental_analyst:sig:quality"].text == (
        "fundamental_analyst signal quality: LONG, strength 0.8; "
        "sources: fund:AAPL:gm, fund:AAPL:roe"
    )
    assert found["rpt:fundamental_analyst:risk:1"].text == (
        "fundamental_analyst risk: China revenue fell 8% (source fund:AAPL:china)."
    )
    assert all(e.source == SOURCE for e in items)
    assert all("[E:" not in e.text for e in items)


def test_items_are_timed_just_before_the_cutoff() -> None:
    items = debate_evidence({"fundamental_analyst": fundamental()}, AS_OF, symbol="AAPL")
    assert {e.as_of for e in items} == {datetime(2024, 5, 1, 11, 59, 59, 999999, tzinfo=UTC)}
    assert guard_evidence(list(items), AS_OF) == list(items)


def test_subclass_fields_are_shown() -> None:
    news = NewsReport(
        ticker="AAPL",
        as_of=DAY,
        analyst="news_analyst",
        summary="Quiet.",
        signals=(),
        risks=(),
        confidence=0.4,
        catalysts=(
            NewsCatalyst(
                date=date(2024, 5, 2),
                description="Q2 earnings",
                evidence_id="evt:AAPL:1",
                expected_impact=Impact.MIXED,
            ),
        ),
    )
    sentiment = SentimentReport(
        ticker="AAPL",
        as_of=DAY,
        analyst="sentiment_analyst",
        summary="Mildly positive.",
        signals=(),
        risks=(),
        confidence=0.5,
        sentiment_score=0.2,
        baseline_score=0.1,
        divergence=ScoreDivergence(explanation="Social tone above news", evidence_ids=("soc:1",)),
    )
    reports = {
        "technical_analyst": technical(),
        "news_analyst": news,
        "sentiment_analyst": sentiment,
    }
    found = by_id(debate_evidence(reports, AS_OF, symbol="AAPL"))
    assert found["rpt:technical_analyst:sig:trend"].text == (
        "technical_analyst signal trend: SHORT, strength 0.4; timing WAIT_FOR_PULLBACK; "
        "suggested_stop_pct 0.08; sources: tech:AAPL:ma"
    )
    assert found["rpt:news_analyst:catalysts:1"].text == (
        "news_analyst catalysts: date 2024-05-02; description Q2 earnings; expected_impact MIXED; "
        "sources: evt:AAPL:1"
    )
    assert found["rpt:sentiment_analyst:summary"].text == (
        "sentiment_analyst on AAPL, confidence 0.5; sentiment_score 0.2; baseline_score 0.1: "
        "Mildly positive."
    )
    assert found["rpt:sentiment_analyst:divergence"].text == (
        "sentiment_analyst divergence: explanation Social tone above news; sources: soc:1"
    )
    assert list(found)[:2] == ["rpt:technical_analyst:summary", "rpt:technical_analyst:sig:trend"]


def test_odd_or_repeated_signal_names_fall_back_to_their_position() -> None:
    report = fundamental().model_copy(
        update={
            "signals": (
                Signal(name="p/e vs peers", direction=Direction.FLAT, strength=0.1),
                Signal(name="dup", direction=Direction.FLAT, strength=0.1),
                Signal(name="dup", direction=Direction.FLAT, strength=0.2),
            )
        }
    )
    ids = [e.id for e in debate_evidence({"f": report}, AS_OF, symbol="AAPL")]
    assert ids[1:4] == ["rpt:f:sig:1", "rpt:f:sig:dup", "rpt:f:sig:3"]
    found = by_id(debate_evidence({"f": report}, AS_OF, symbol="AAPL"))
    assert found["rpt:f:sig:1"].text.endswith("sources: none")


def test_macro_items_with_the_sector_tilt() -> None:
    items = debate_evidence(
        {}, AS_OF, symbol="AAPL", outlook=outlook(), sector="information technology"
    )
    found = by_id(items)
    assert list(found) == ["rpt:macro:outlook", "rpt:macro:view:1", "rpt:macro:risk:1"]
    assert found["rpt:macro:outlook"].text == (
        "macro outlook of 2024-05-01: regime Late cycle (source reg:1); growth slowing; "
        "inflation sticky; policy on hold; credit tight; risk appetite 0.45; "
        "tilt of sector Information Technology -0.2"
    )
    assert found["rpt:macro:view:1"].text == (
        "macro view: etf SPY; direction FLAT; conviction 0.4; horizon_days 63; sources: reg:1"
    )
    assert all(e.source == MACRO_SOURCE for e in items)


def test_no_tilt_shown_for_an_unlisted_or_unknown_sector() -> None:
    for sector in (None, "Energy"):
        text = by_id(debate_evidence({}, AS_OF, symbol="AAPL", outlook=outlook(), sector=sector))
        assert "tilt" not in text["rpt:macro:outlook"].text


def test_reports_or_outlook_of_another_ticker_or_day_are_refused() -> None:
    with pytest.raises(DataError, match="MSFT"):
        debate_evidence({"f": fundamental()}, AS_OF, symbol="MSFT")
    other_day = fundamental().model_copy(update={"as_of": date(2024, 4, 30)})
    with pytest.raises(DataError, match="2024-04-30"):
        debate_evidence({"f": other_day}, AS_OF, symbol="AAPL")
    with pytest.raises(DataError, match="macro outlook"):
        debate_evidence({}, AS_OF, symbol="AAPL", outlook=outlook(date(2024, 4, 30)))


def test_an_analyst_name_that_cannot_be_an_id_is_refused() -> None:
    with pytest.raises(DataError, match="analyst name"):
        debate_evidence({"bad name": fundamental()}, AS_OF, symbol="AAPL")


def test_no_reports_no_items() -> None:
    assert debate_evidence({}, AS_OF, symbol="AAPL") == ()


def test_a_fallback_id_that_is_taken_gets_a_suffix() -> None:
    report = fundamental().model_copy(
        update={
            "signals": (
                Signal(name="2", direction=Direction.FLAT, strength=0.1),
                Signal(name="p/e", direction=Direction.FLAT, strength=0.1),
            )
        }
    )
    ids = [e.id for e in debate_evidence({"f": report}, AS_OF, symbol="AAPL")]
    assert ids[1:3] == ["rpt:f:sig:2", "rpt:f:sig:2_"]


class _Tagged(BaseModel):
    label: str
    tags: tuple[str, ...] = ()


class _TaggedReport(AnalystReport):
    items: tuple[_Tagged, ...] = ()


def test_list_values_inside_an_extra_field_are_listed() -> None:
    report = _TaggedReport(
        **fundamental().model_dump(),
        items=(_Tagged(label="a", tags=("x [E:fund:AAPL:gm]", "y")), _Tagged(label="b")),
    )
    found = by_id(debate_evidence({"f": report}, AS_OF, symbol="AAPL"))
    assert found["rpt:f:items:1"].text == "f items: label a; tags x (source fund:AAPL:gm), y"
    assert found["rpt:f:items:2"].text == "f items: label b; tags none"


class _Sourced(BaseModel):
    note: str
    evidence_ids: tuple[str, ...] = ()


class _MixedReport(AnalystReport):
    missing: str | None = None
    detail: _Sourced | None = None
    words: tuple[str, ...] = ()
    score: float = 0.0


def test_every_extra_field_after_a_missing_one_or_a_model_is_shown() -> None:
    # Mutation (Task 13): an unset extra field is skipped, not the end of the fields; a model
    # field is one item and the fields after it still follow; a list of plain values gives
    # one item per value; several sources are listed comma-separated.
    report = _MixedReport(
        **fundamental().model_dump(),
        detail=_Sourced(note="n [E:x:1]", evidence_ids=("x:1", "x:2")),
        words=("alpha", "beta [E:x:3]"),
        score=0.5,
    )
    found = by_id(debate_evidence({"f": report}, AS_OF, symbol="AAPL"))
    assert found["rpt:f:summary"].text.startswith("f on AAPL, confidence ")
    assert "; score 0.5: " in found["rpt:f:summary"].text
    assert found["rpt:f:detail"].text == "f detail: note n (source x:1); sources: x:1, x:2"
    assert found["rpt:f:words:1"].text == "f words: alpha"
    assert found["rpt:f:words:2"].text == "f words: beta (source x:3)"
    assert not any(i.startswith("rpt:f:missing") for i in found)
