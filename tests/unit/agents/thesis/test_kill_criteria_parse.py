"""Stage 36 Task 2: the kill-criteria DSL parser (plan D1)."""

from datetime import date
from decimal import Decimal

import pytest

from atlas.agents.thesis.kill_criteria import (
    MAX_LENGTH,
    Criterion,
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


_KNOWN = (
    "price_below, price_above, drawdown_from_entry, metric_below, metric_above, date_passed, "
    "event_occurred"
)
_NOT_A_CALL = "is not one call of the form name(argument, ...)"
_DRAWDOWN = "the drawdown is a fraction strictly between 0 and 1 (0.15 = 15%)"


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("price_below(300) extra", f"'price_below(300) extra': {_NOT_A_CALL}"),
        (
            "price_under(300)",
            f"'price_under(300)': unknown predicate 'price_under'; known: {_KNOWN}",
        ),
        ("price_below()", "'price_below()': expects 1 argument(s), got 0"),
        ("price_below(1, 2)", "'price_below(1, 2)': expects 1 argument(s), got 2"),
        ("metric_below(x)", "'metric_below(x)': expects 2 argument(s), got 1"),
        ("event_occurred( )", "'event_occurred( )': expects 1 argument(s), got 0"),
        ("price_below(1e3)", "'price_below(1e3)': price '1e3' is not a plain decimal number"),
        (
            "metric_above(x, 1000000000000)",
            "'metric_above(x, 1000000000000)': threshold '1000000000000' is out of range",
        ),
        (
            "price_below(-1000000000000)",
            "'price_below(-1000000000000)': price '-1000000000000' is out of range",
        ),
        ("price_below(0)", "'price_below(0)': the price must be positive"),
        ("drawdown_from_entry()", "'drawdown_from_entry()': expects 1 argument(s), got 0"),
        (
            "drawdown_from_entry(x)",
            "'drawdown_from_entry(x)': drawdown 'x' is not a plain decimal number",
        ),
        ("event_occurred(a, b)", "'event_occurred(a, b)': expects 1 argument(s), got 2"),
        ("z" * 201, f"'{'z' * 77}...': is longer than 200 characters"),
        ("drawdown_from_entry(1)", f"'drawdown_from_entry(1)': {_DRAWDOWN}"),
        ("drawdown_from_entry(0)", f"'drawdown_from_entry(0)': {_DRAWDOWN}"),
        ("date_passed(2024-8-1)", "'date_passed(2024-8-1)': date '2024-8-1' is not YYYY-MM-DD"),
        (
            "date_passed(2024-02-30)",
            "'date_passed(2024-02-30)': date '2024-02-30' does not exist",
        ),
    ],
)
def test_each_refusal_gives_its_whole_message(text: str, message: str) -> None:
    # Stage 36 Task 14 (mutation survivors): each refusal names the criterion and the reason.
    with pytest.raises(ThesisError) as caught:
        parse_criterion(text)
    assert str(caught.value) == f"kill criterion {message}"


def test_the_magnitude_limit_is_exclusive() -> None:
    assert parse_criterion("price_below(999999999999.99)").text == "price_below(999999999999.99)"
    with pytest.raises(ThesisError, match="out of range"):
        parse_criterion("price_below(1000000000000)")


def test_zero_is_written_0_whatever_its_spelling() -> None:
    assert parse_criterion("metric_below(fcf_margin, 0)").text == "metric_below(fcf_margin, 0)"
    assert parse_criterion("metric_below(fcf_margin, -0.00)").text == "metric_below(fcf_margin, 0)"
    assert "below 0" in parse_criterion("metric_below(fcf_margin, 0.0)").describe()


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("y" * 80, "y" * 80),  # up to 80 characters the criterion is shown whole
        ("y" * 81, "y" * 77 + "..."),  # longer: its first 77 characters and an ellipsis
        ("z" * 201, "z" * 77 + "..."),
    ],
)
def test_a_long_criterion_is_shortened_in_the_message(text: str, shown: str) -> None:
    with pytest.raises(ThesisError) as caught:
        parse_criterion(text)
    assert str(caught.value).startswith(f"kill criterion {shown!r}: ")


@pytest.mark.parametrize(
    ("value", "shown"),
    [(300, "300"), (None, "None"), (b"price_below(1)", "b'price_below(1)'"), (["x" * 90], None)],
)
def test_a_non_string_is_named_by_its_repr(value: object, shown: str | None) -> None:
    # Stage 36 Task 14 (finding A5): a value that is not text was shown as "300..." although
    # nothing was cut; it is shown by its repr, shortened only when longer than 80 characters.
    with pytest.raises(ThesisError) as caught:
        parse_criterion(value)  # type: ignore[arg-type]
    expected = shown if shown is not None else repr(value)[:77] + "..."
    assert str(caught.value) == f"kill criterion {expected!r}: is not text"


def test_a_criterion_of_exactly_the_length_limit_is_parsed() -> None:
    # Stage 36 Task 14 (final mutation run): MAX_LENGTH characters is still allowed.
    text = "price_below(" + " " * (MAX_LENGTH - 14) + "1)"
    assert len(text) == MAX_LENGTH
    assert parse_criterion(text).text == "price_below(1)"


def test_the_base_criterion_is_only_a_frame_for_the_predicates() -> None:
    # Every predicate gives its own arguments and description; the base class has neither.
    class Bare(Criterion):
        name = "bare"

    with pytest.raises(NotImplementedError):
        _ = Bare().text
    with pytest.raises(NotImplementedError):
        Bare().describe()
