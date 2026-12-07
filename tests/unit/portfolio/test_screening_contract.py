"""The research-queue contracts of the screen (Stage 37, plan D1): `ScreenSource`,
`QueueReason`, `QueueItem`, `ResearchQueue`, and the `SCREENING` audit event type."""

from datetime import date
from typing import Any

import pytest
from pydantic import ValidationError

from atlas.core.audit import EventType
from atlas.core.types import QueueItem, QueueReason, ResearchQueue, ScreenSource

DAY = date(2024, 5, 1)


def reason(source: str = "alpha_extreme", score: float = 0.9, detail: str = "") -> QueueReason:
    return QueueReason(source=ScreenSource(source), score=score, detail=detail)


def item(
    symbol: str, priority: float, *, mandatory: bool = False, sources: tuple[str, ...] = ()
) -> QueueItem:
    picked = sources or (("thesis_trigger",) if mandatory else ("alpha_extreme",))
    return QueueItem(
        symbol=symbol,
        reasons=tuple(reason(s, 1.0) for s in picked),
        priority=priority,
        mandatory=mandatory,
    )


def queue(**fields: Any) -> ResearchQueue:
    base: dict[str, Any] = {
        "as_of": DAY,
        "items": (item("AAA", 5.0, mandatory=True), item("BBB", 1.0), item("CCC", 0.9)),
        "deferred": (),
        "cost_per_name_usd": 0.1,
        "budget_usd": 1.0,
        "max_names": 25,
    }
    base.update(fields)
    return ResearchQueue(**base)


def test_sources_are_the_seven_of_the_brief() -> None:
    assert [s.value for s in ScreenSource] == [
        "thesis_trigger",
        "review_due",
        "rotation",
        "alpha_extreme",
        "earnings",
        "unusual_move",
        "news_spike",
    ]


def test_a_valid_queue_round_trips_through_json() -> None:
    q = queue(skipped_sources=(ScreenSource.NEWS_SPIKE,))
    again = ResearchQueue.model_validate_json(q.model_dump_json())
    assert again == q
    assert q.symbols == ("AAA", "BBB", "CCC")
    assert q.estimated_cost_usd == pytest.approx(0.3)
    assert q.items[0].sources == (ScreenSource.THESIS_TRIGGER,)


def test_an_empty_queue_is_valid() -> None:
    q = queue(items=(), budget_usd=0.0)
    assert q.symbols == ()
    assert q.estimated_cost_usd == 0.0


def test_symbols_are_normalised() -> None:
    assert item("brk-b", 1.0).symbol == "BRK.B"


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        (
            {"items": (item("AAA", 2.0), item("AAA", 1.0))},
            "AAA is queued twice",
        ),
        (
            {
                "items": (item("AAA", 2.0, mandatory=True),),
                "deferred": (item("AAA", 1.0, mandatory=True),),
            },
            "AAA is queued twice",
        ),
        (
            {"items": (item("BBB", 9.0), item("AAA", 1.0, mandatory=True))},
            "mandatory items come first",
        ),
        (
            {"items": (item("AAA", 1.0), item("BBB", 2.0))},
            "items must be in priority order",
        ),
        (
            {"items": (item("BBB", 1.0), item("AAA", 1.0))},
            "items must be in priority order",
        ),
        (
            {"items": (item("AAA", 1.0),), "budget_usd": 0.05},
            "1 names at USD 0.1 each cost USD 0.1, over the budget of USD 0.05",
        ),
        (
            {"items": (item("AAA", 2.0), item("BBB", 1.0)), "max_names": 1},
            "2 optional names with 0 mandatory, over max_names 1",
        ),
        (
            {"items": (item("AAA", 2.0, mandatory=True), item("BBB", 1.0)), "max_names": 1},
            "1 optional names with 1 mandatory, over max_names 1",
        ),
        (
            {"items": (), "deferred": (item("AAA", 1.0),)},
            "deferred item AAA is not mandatory",
        ),
        (
            {"items": (item("AAA", 1.0),), "deferred": (item("BBB", 1.0, mandatory=True),)},
            "an optional name is queued while mandatory names are deferred",
        ),
        (
            {
                "items": (),
                "deferred": (item("BBB", 1.0, mandatory=True), item("AAA", 2.0, mandatory=True)),
            },
            "deferred items must be in priority order",
        ),
        (
            # Stage 37 audit A5: the budget goes to the highest-priority mandatory names
            {
                "items": (item("AAA", 1.0, mandatory=True),),
                "deferred": (item("BBB", 2.0, mandatory=True),),
                "budget_usd": 0.1,
            },
            "deferred item BBB ranks above a queued mandatory item",
        ),
        (
            {"skipped_sources": (ScreenSource.NEWS_SPIKE, ScreenSource.NEWS_SPIKE)},
            "skipped source news_spike appears twice",
        ),
    ],
)
def test_the_queue_refuses_what_breaks_its_rules(fields: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        queue(**fields)


def test_mandatory_items_are_not_capped_by_max_names() -> None:
    q = queue(
        items=(item("AAA", 3.0, mandatory=True), item("BBB", 2.0, mandatory=True)),
        max_names=0,
    )
    assert len(q.items) == 2


def test_optional_items_fill_max_names_after_the_mandatory_ones() -> None:
    q = queue(
        items=(item("AAA", 3.0, mandatory=True), item("BBB", 2.0), item("CCC", 1.0)),
        max_names=3,
    )
    assert q.symbols == ("AAA", "BBB", "CCC")


def test_the_budget_rule_has_a_float_tolerance_only() -> None:
    queue(items=(item("AAA", 2.0), item("BBB", 1.0), item("CCC", 0.5)), budget_usd=0.3)
    with pytest.raises(ValidationError, match="over the budget"):
        queue(
            items=(item("AAA", 2.0), item("BBB", 1.0), item("CCC", 0.5)),
            budget_usd=0.3 - 1e-6,
        )


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"reasons": ()}, "at least 1 item"),
        (
            {"reasons": (reason("earnings"), reason("earnings"))},
            "source earnings appears twice",
        ),
        ({"priority": -0.1}, "greater than or equal to 0"),
        ({"priority": float("nan")}, "finite number"),
        ({"priority": True}, "a bool is not a number"),
    ],
)
def test_an_item_refuses_bad_fields(fields: dict[str, Any], message: str) -> None:
    base: dict[str, Any] = {
        "symbol": "AAA",
        "reasons": (reason(),),
        "priority": 1.0,
        "mandatory": False,
    }
    base.update(fields)
    with pytest.raises(ValidationError, match=message):
        QueueItem(**base)


@pytest.mark.parametrize("score", [-0.01, 1.01, float("inf")])
def test_a_reason_score_lies_in_the_unit_interval(score: float) -> None:
    with pytest.raises(ValidationError):
        reason(score=score)


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"cost_per_name_usd": 0.0}, "greater than 0"),
        ({"budget_usd": -1.0}, "greater than or equal to 0"),
        ({"max_names": -1}, "greater than or equal to 0"),
    ],
)
def test_the_queue_refuses_bad_numbers(fields: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        queue(**fields)


def test_screening_is_an_audit_event_type() -> None:
    assert EventType.SCREENING == "SCREENING"
