"""Stage 36 Task 2: the kill-criteria DSL parser (plan D1)."""

from datetime import date
from decimal import Decimal

import pytest

from atlas.agents.thesis.kill_criteria import (
    DateIsPast,
    DrawdownFromEntry,
    EventOccurred,
    MetricAbove,
    MetricBelow,
    PriceAbove,
    PriceBelow,
    parse_criterion,
)
from atlas.core.errors import AtlasError, ThesisError
from atlas.core.types import Direction


@pytest.mark.parametrize(
    ("text", "expected", "canonical"),
    [
        ("price_below(300)", PriceBelow(Decimal("300")), "price_below(300)"),
        ("price_below( 300.0 )", PriceBelow(Decimal("300")), "price_below(300)"),
        ("price_below(0.5)", PriceBelow(Decimal("0.5")), "price_below(0.5)"),
        ("price_above(412.50)", PriceAbove(Decimal("412.5")), "price_above(412.5)"),
        (
            "drawdown_from_entry(0.15)",
            DrawdownFromEntry(Decimal("0.15")),
            "drawdown_from_entry(0.15)",
        ),
        (
            "metric_below(gross_margin, 0.4)",
            MetricBelow("gross_margin", Decimal("0.4")),
            "metric_below(gross_margin, 0.4)",
        ),
        (
            "metric_below( fcf_margin ,-0.05)",
            MetricBelow("fcf_margin", Decimal("-0.05")),
            "metric_below(fcf_margin, -0.05)",
        ),
        (
            "metric_above(net_debt_to_ebitda, 3)",
            MetricAbove("net_debt_to_ebitda", Decimal("3")),
            "metric_above(net_debt_to_ebitda, 3)",
        ),
        ("date_passed(2024-08-01)", DateIsPast(date(2024, 8, 1)), "date_passed(2024-08-01)"),
        ("event_occurred(earnings)", EventOccurred("earnings"), "event_occurred(earnings)"),
        ("  event_occurred( fomc )  ", EventOccurred("fomc"), "event_occurred(fomc)"),
    ],
)
def test_each_predicate_parses_and_normalises(text: str, expected: object, canonical: str) -> None:
    parsed = parse_criterion(text)
    assert parsed == expected
    assert parsed.text == canonical
    assert parse_criterion(parsed.text) == parsed  # round trip


def test_equivalent_spellings_are_equal() -> None:
    assert parse_criterion("price_below(300)") == parse_criterion("price_below(300.000)")
    assert parse_criterion("price_below(300)") != parse_criterion("price_above(300)")


def test_large_and_small_numbers_keep_their_digits() -> None:
    assert parse_criterion("price_below(100000)").text == "price_below(100000)"
    assert parse_criterion("price_below(0.0001)").text == "price_below(0.0001)"
    assert parse_criterion("metric_above(x, 1000000000)").text == "metric_above(x, 1000000000)"


def test_describe_is_plain_language() -> None:
    assert "300" in parse_criterion("price_below(300)").describe()
    assert "15%" in parse_criterion("drawdown_from_entry(0.15)").describe()
    assert "2024-08-01" in parse_criterion("date_passed(2024-08-01)").describe()
    assert "earnings" in parse_criterion("event_occurred(earnings)").describe()
    assert "gross_margin" in parse_criterion("metric_below(gross_margin, 0.4)").describe()


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "   ",
        "price_below",
        "price_below()",
        "price_below(300",
        "price_below 300)",
        "price_below(300) extra",
        "price_below(300) and price_above(200)",
        "price_below(300);price_above(1)",
        "Price_Below(300)",
        "price_under(300)",
        "price_below(300, 2)",
        "price_below(abc)",
        "price_below(NaN)",
        "price_below(inf)",
        "price_below(1e3)",
        "price_below(0)",
        "price_below(-5)",
        "price_below(1,5)",
        "price_below(3.)",
        "price_below(.5)",
        "price_below(+5)",
        "drawdown_from_entry(0)",
        "drawdown_from_entry(1)",
        "drawdown_from_entry(1.5)",
        "drawdown_from_entry(-0.1)",
        "drawdown_from_entry(15%)",
        "drawdown_from_entry(0.1, 0.2)",
        "metric_below(gross_margin)",
        "metric_below(0.4, gross_margin)",
        "metric_below(Gross Margin, 0.4)",
        "metric_below(gross_margin, NaN)",
        "metric_below(gross_margin, 0.4, 1)",
        "metric_above(, 1)",
        "date_passed(2024-13-01)",
        "date_passed(2024-02-30)",
        "date_passed(24-08-01)",
        "date_passed(2024/08/01)",
        "date_passed(August)",
        "event_occurred()",
        "event_occurred(Earnings)",
        "event_occurred(earnings, fomc)",
        "event_occurred(earn ings)",
        "price_below(price_above(3))",
        "price_below((300))",
        "price_below(300))",
        "price_below(300)\nprice_above(1)",
        "price_below(" + "9" * 300 + ")",
        "x" * 500,
        "price_below(\uff11\uff12\uff13)",  # full-width digits
    ],
)
def test_malformed_criteria_are_refused(bad: str) -> None:
    with pytest.raises(ThesisError):
        parse_criterion(bad)


def test_the_error_names_the_criterion_and_is_an_atlas_error() -> None:
    with pytest.raises(AtlasError, match="price_under"):
        parse_criterion("price_under(300)")


def test_unknown_predicate_error_lists_the_known_ones() -> None:
    with pytest.raises(ThesisError, match="price_below"):
        parse_criterion("price_under(300)")


def test_a_non_string_is_refused() -> None:
    with pytest.raises(ThesisError):
        parse_criterion(300)  # type: ignore[arg-type]


def test_drawdown_needs_a_direction_to_be_checked() -> None:
    from atlas.agents.thesis.kill_criteria import check_for_direction

    drawdown = parse_criterion("drawdown_from_entry(0.1)")
    check_for_direction(drawdown, Direction.LONG)
    check_for_direction(drawdown, Direction.SHORT)
    with pytest.raises(ThesisError, match="FLAT"):
        check_for_direction(drawdown, Direction.FLAT)
    check_for_direction(parse_criterion("price_below(10)"), Direction.FLAT)


@pytest.mark.parametrize(
    ("text", "message"),
    [
        (
            "metric_below(Roe, 0.1)",
            "kill criterion 'metric_below(Roe, 0.1)': metric name 'Roe' must be lower case "
            "letters, digits and underscores",
        ),
        (
            "event_occurred(rating-cut)",
            "kill criterion 'event_occurred(rating-cut)': event type 'rating-cut' must be lower "
            "case letters, digits and underscores",
        ),
    ],
)
def test_a_bad_name_is_refused_with_the_whole_message(text: str, message: str) -> None:
    # Stage 36 audit (mutation survivors): the message names the criterion and the argument.
    with pytest.raises(ThesisError) as caught:
        parse_criterion(text)
    assert str(caught.value) == message
