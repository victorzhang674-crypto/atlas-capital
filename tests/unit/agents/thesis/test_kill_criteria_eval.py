"""Stage 36 Task 3: evaluating kill criteria by code (plan D1)."""

import math
from collections.abc import Callable
from datetime import date

import pytest

from atlas.agents.thesis.kill_criteria import (
    CriterionResult,
    KillContext,
    Status,
    evaluate,
    evaluate_all,
    parse_criterion,
)
from atlas.core.errors import ThesisError
from atlas.core.types import Direction

ENTRY_DAY = date(2024, 5, 1)
DAY = date(2024, 5, 20)


def ctx(
    *,
    direction: Direction = Direction.LONG,
    close: float | None = 100.0,
    entry: float = 100.0,
    metrics: dict[str, float | None] | None = None,
    events: set[str] | None = frozenset(),  # type: ignore[assignment]
    day: date = DAY,
) -> KillContext:
    return KillContext(
        day=day,
        direction=direction,
        entry_price=entry,
        entry_day=ENTRY_DAY,
        last_close=lambda: close,
        metric=lambda name: (metrics or {}).get(name),
        events_since=lambda since: events,
    )


def status(text: str, context: KillContext) -> Status:
    return evaluate(parse_criterion(text), context).status


@pytest.mark.parametrize(
    ("text", "close", "expected"),
    [
        ("price_below(100)", 99.99, Status.HIT),
        ("price_below(100)", 100.0, Status.CLEAR),  # strict
        ("price_below(100)", 100.01, Status.CLEAR),
        ("price_above(100)", 100.01, Status.HIT),
        ("price_above(100)", 100.0, Status.CLEAR),  # strict
        ("price_above(100)", 99.99, Status.CLEAR),
    ],
)
def test_price_criteria_are_strict(text: str, close: float, expected: Status) -> None:
    assert status(text, ctx(close=close)) is expected


@pytest.mark.parametrize(
    ("direction", "close", "expected"),
    [
        (Direction.LONG, 90.0, Status.HIT),  # exactly -10%: it reaches the drawdown
        (Direction.LONG, 90.01, Status.CLEAR),
        (Direction.LONG, 80.0, Status.HIT),
        (Direction.LONG, 120.0, Status.CLEAR),  # a gain is never adverse for a long
        (Direction.SHORT, 110.0, Status.HIT),  # exactly +10% against a short
        (Direction.SHORT, 109.99, Status.CLEAR),
        (Direction.SHORT, 80.0, Status.CLEAR),
    ],
)
def test_drawdown_from_entry_is_direction_aware(
    direction: Direction, close: float, expected: Status
) -> None:
    assert status("drawdown_from_entry(0.1)", ctx(direction=direction, close=close)) is expected


def test_drawdown_on_a_flat_thesis_is_refused() -> None:
    with pytest.raises(ThesisError, match="FLAT"):
        evaluate(parse_criterion("drawdown_from_entry(0.1)"), ctx(direction=Direction.FLAT))


@pytest.mark.parametrize(
    ("text", "value", "expected"),
    [
        ("metric_below(gross_margin, 0.4)", 0.39, Status.HIT),
        ("metric_below(gross_margin, 0.4)", 0.4, Status.CLEAR),
        ("metric_above(gross_margin, 0.4)", 0.41, Status.HIT),
        ("metric_above(gross_margin, 0.4)", 0.4, Status.CLEAR),
        ("metric_below(gross_margin, -0.05)", -0.06, Status.HIT),
    ],
)
def test_metric_criteria_are_strict(text: str, value: float, expected: Status) -> None:
    assert status(text, ctx(metrics={"gross_margin": value})) is expected


@pytest.mark.parametrize(
    ("day", "expected"),
    [
        (date(2024, 7, 31), Status.CLEAR),
        (date(2024, 8, 1), Status.CLEAR),  # the day itself has not passed
        (date(2024, 8, 2), Status.HIT),
    ],
)
def test_date_passed(day: date, expected: Status) -> None:
    assert status("date_passed(2024-08-01)", ctx(day=day)) is expected


def test_event_occurred() -> None:
    assert status("event_occurred(earnings)", ctx(events={"earnings"})) is Status.HIT
    assert status("event_occurred(earnings)", ctx(events={"fomc"})) is Status.CLEAR
    assert status("event_occurred(earnings)", ctx(events=set())) is Status.CLEAR


def test_the_events_lookup_gets_the_entry_day() -> None:
    seen: list[date] = []
    context = KillContext(
        day=DAY,
        direction=Direction.LONG,
        entry_price=100.0,
        entry_day=ENTRY_DAY,
        last_close=lambda: 100.0,
        metric=lambda name: None,
        events_since=lambda since: seen.append(since) or set(),
    )
    evaluate(parse_criterion("event_occurred(earnings)"), context)
    assert seen == [ENTRY_DAY]


@pytest.mark.parametrize(
    "text",
    [
        "price_below(100)",
        "price_above(100)",
        "drawdown_from_entry(0.1)",
    ],
)
@pytest.mark.parametrize("missing", [None, math.nan, math.inf, -math.inf])
def test_missing_prices_are_unknown_not_hit(text: str, missing: float | None) -> None:
    result = evaluate(parse_criterion(text), ctx(close=missing))
    assert result.status is Status.UNKNOWN
    assert not result.hit
    assert result.reason


@pytest.mark.parametrize("missing", [None, math.nan])
def test_missing_metric_is_unknown(missing: float | None) -> None:
    result = evaluate(
        parse_criterion("metric_below(gross_margin, 0.4)"), ctx(metrics={"gross_margin": missing})
    )
    assert result.status is Status.UNKNOWN
    assert "gross_margin" in result.reason


def test_unavailable_events_are_unknown() -> None:
    result = evaluate(parse_criterion("event_occurred(earnings)"), ctx(events=None))
    assert result.status is Status.UNKNOWN


def test_a_criterion_reads_only_the_data_it_needs() -> None:
    calls: list[str] = []

    def spy(name: str, value: object) -> Callable[..., object]:
        def read(*args: object) -> object:
            calls.append(name)
            return value

        return read

    context = KillContext(
        day=DAY,
        direction=Direction.LONG,
        entry_price=100.0,
        entry_day=ENTRY_DAY,
        last_close=spy("close", 100.0),  # type: ignore[arg-type]
        metric=spy("metric", 1.0),  # type: ignore[arg-type]
        events_since=spy("events", set()),  # type: ignore[arg-type]
    )
    evaluate(parse_criterion("date_passed(2024-08-01)"), context)
    assert calls == []
    evaluate(parse_criterion("price_below(90)"), context)
    assert calls == ["close"]
    evaluate(parse_criterion("metric_below(x, 1)"), context)
    evaluate(parse_criterion("event_occurred(earnings)"), context)
    assert calls == ["close", "metric", "events"]


def test_a_failing_lookup_propagates() -> None:
    def broken() -> float:
        raise RuntimeError("no prices")

    context = KillContext(
        day=DAY,
        direction=Direction.LONG,
        entry_price=100.0,
        entry_day=ENTRY_DAY,
        last_close=broken,
        metric=lambda name: None,
        events_since=lambda since: set(),
    )
    with pytest.raises(RuntimeError):
        evaluate(parse_criterion("price_below(90)"), context)


def test_results_carry_the_criterion_and_what_was_seen() -> None:
    result = evaluate(parse_criterion("price_below(100)"), ctx(close=95.5))
    assert isinstance(result, CriterionResult)
    assert result.criterion == parse_criterion("price_below(100)")
    assert result.hit
    assert "95.5" in result.observed


def test_evaluate_all_keeps_the_order() -> None:
    criteria = tuple(
        parse_criterion(t)
        for t in ("price_below(90)", "date_passed(2024-05-02)", "price_above(99)")
    )
    results = evaluate_all(criteria, ctx(close=95.0))
    assert [r.status for r in results] == [Status.CLEAR, Status.HIT, Status.CLEAR]
    assert [r.criterion for r in results] == list(criteria)


@pytest.mark.parametrize("entry", [0.0, -1.0, math.nan, math.inf])
def test_the_context_refuses_a_bad_entry_price(entry: float) -> None:
    with pytest.raises(ThesisError):
        ctx(entry=entry)


def test_the_context_refuses_an_evaluation_before_the_entry() -> None:
    with pytest.raises(ThesisError):
        ctx(day=date(2024, 4, 30))


_EVENT_REASON = "an event of type earnings has happened since the entry"


@pytest.mark.parametrize(
    ("text", "context", "expected"),
    [
        (
            "price_below(100)",
            ctx(close=95.5),
            ("hit", "last close 95.50", "the last close is below 100: True"),
        ),
        (
            "price_above(100)",
            ctx(close=95.5),
            ("clear", "last close 95.50", "the last close is above 100: False"),
        ),
        (
            "price_below(100)",
            ctx(close=None),
            ("unknown", "no close", "no close is known at the evaluation day"),
        ),
        (
            "drawdown_from_entry(0.1)",
            ctx(close=88.0),
            (
                "hit",
                "last close 88.00, adverse move 12.0% from the entry 100.00",
                "the price has moved 10% against the entry price: True",
            ),
        ),
        (
            "drawdown_from_entry(0.1)",
            ctx(direction=Direction.SHORT, close=95.0),
            (
                "clear",
                "last close 95.00, adverse move -5.0% from the entry 100.00",
                "the price has moved 10% against the entry price: False",
            ),
        ),
        (
            "metric_below(gross_margin, 0.4)",
            ctx(metrics={"gross_margin": 0.123456}),
            ("hit", "gross_margin = 0.1235", "gross_margin is below 0.4: True"),
        ),
        (
            "metric_above(gross_margin, 0.4)",
            ctx(metrics={}),
            (
                "unknown",
                "gross_margin unknown",
                "the metric gross_margin is not known at the evaluation day",
            ),
        ),
        (
            "date_passed(2024-05-02)",
            ctx(),
            ("hit", "evaluation day 2024-05-20", "the date 2024-05-02 has passed: True"),
        ),
        (
            "event_occurred(earnings)",
            ctx(events={"fomc", "earnings"}),
            ("hit", "events since the entry: earnings, fomc", f"{_EVENT_REASON}: True"),
        ),
        (
            "event_occurred(earnings)",
            ctx(events=set()),
            ("clear", "events since the entry: none", f"{_EVENT_REASON}: False"),
        ),
        (
            "event_occurred(earnings)",
            ctx(events=None),
            ("unknown", "events unavailable", "no event data at the evaluation day"),
        ),
    ],
)
def test_each_result_says_what_was_seen_and_why(
    text: str, context: KillContext, expected: tuple[str, str, str]
) -> None:
    # Stage 36 Task 14 (mutation survivors): the observation and the reason reach the review
    # report and the daily table, so their text is checked whole.
    result = evaluate(parse_criterion(text), context)
    assert (result.status.value, result.observed, result.reason) == expected


def test_the_context_messages_name_the_bad_value() -> None:
    with pytest.raises(ThesisError) as bad_price:
        ctx(entry=0.0)
    assert str(bad_price.value) == "entry price must be positive and finite, got 0.0"
    with pytest.raises(ThesisError) as too_early:
        ctx(day=date(2024, 4, 30))
    assert str(too_early.value) == "evaluation day 2024-04-30 is before the entry day 2024-05-01"
    assert ctx(entry=0.5).entry_price == 0.5  # any positive price, also below 1


def test_a_drawdown_on_a_flat_thesis_points_to_the_price_criteria() -> None:
    from atlas.agents.thesis.kill_criteria import check_for_direction

    with pytest.raises(ThesisError) as caught:
        check_for_direction(parse_criterion("drawdown_from_entry(0.1)"), Direction.FLAT)
    assert str(caught.value) == (
        "kill criterion 'drawdown_from_entry(0.1)': a FLAT thesis has no adverse move "
        "(use price_below / price_above)"
    )


def test_a_drawdown_short_by_exactly_the_tolerance_still_reaches_it() -> None:
    # Stage 36 Task 14 (mutation survivor): 1 - 0.900000001 / 1 is exactly 0.1 - 1e-9 in
    # floating point, the edge of the reach tolerance, which counts as reached (>=).
    assert -(0.900000001 / 1.0 - 1) == 0.1 - 1e-9
    context = ctx(close=0.900000001, entry=1.0)
    assert status("drawdown_from_entry(0.1)", context) is Status.HIT
    assert status("drawdown_from_entry(0.1)", ctx(close=0.90000001, entry=1.0)) is Status.CLEAR
