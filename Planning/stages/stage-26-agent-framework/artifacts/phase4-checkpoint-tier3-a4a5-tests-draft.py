"""Numbers bound to their sign, unit, scale and label in the shared grounding check, and repair
text that always names the number at fault (Phase 4 checkpoint Tier 3, Codex A4/A5)."""

from decimal import Decimal

import pytest

from atlas.agents.research import checks

EVIDENCE = {
    "growth": "AAPL TTM growth: revenue -0.5%, operating income +4.1%, net income +6.0%.",
    "frank": "AAPL growth vs peers: style composite at percentile 25 of 65 peers.",
    "cap": "AAPL market cap USD 2.63T; TTM free cash flow USD 106.9B; volume 50.90M.",
    "val": "AAPL P/S (market cap / TTM revenue): now 6.8; median 6.6.",
    "ma": "SMA20 169.62 (close +0.42% vs it); SMA50 172.84 (close -1.45% vs it); SMA200 181.18.",
    "stops": "ATR(14) 3.41 USD = 2.00% of the last close 170.33; 2 x ATR = 4.01%.",
    "pair": "AAPL/MSFT hedge ratio 0.25; hurst exponent 0.50; spread z-score -1.20.",
    "bp": "the 10-year yield rose 25 bp to 4.20%; the curve steepened 0.3 percentage points.",
}


def ungrounded(text: str) -> list[str]:
    return checks.ungrounded_numbers(text, EVIDENCE)


@pytest.mark.parametrize(
    "text",
    [
        # signs: an explicit sign must be the evidence's sign
        "Revenue grew +0.5% [E:growth].",
        "Operating income fell -4.1% [E:growth].",
        "Net income moved \u22126.0% [E:growth].",  # U+2212 minus
        "The close sits +1.45% from SMA50 [E:ma].",
        # units: a percent is not a unitless number, basis points are not percent
        "Growth ranks at percentile 25% [E:frank].",
        "The yield rose 25% [E:bp].",
        "The yield rose 0.3% [E:bp].",
        "The yield rose 4.20 bp [E:bp].",
        # scales: billions are not millions or trillions
        "Free cash flow was USD 106.9M [E:cap].",
        "Market cap is $2.63B [E:cap].",
        "Volume was 50.9B shares [E:cap].",
        # labels: a value stated only for another recognised metric
        "The hedge ratio is 0.50 [E:pair].",
        "The hurst exponent of 0.25 says trending [E:pair].",
        "SMA200 172.84 caps the price [E:ma].",
    ],
)
def test_a_number_with_another_sign_unit_scale_or_label_is_not_grounded(text: str) -> None:
    assert ungrounded(text) == [text]


@pytest.mark.parametrize(
    "text",
    [
        # unsigned numbers state a size; the words carry the direction
        "Revenue fell 0.5% [E:growth].",
        "Revenue moved -0.5% while operating income rose +4.1% [E:growth].",
        "Net income grew 6% [E:growth].",
        # a number with no unit asserts none; a multiple is a ratio
        "Revenue fell 0.5 [E:growth].",
        "P/S is 6.8x, above the median 6.6x [E:val].",
        "P/S is 6.8 [E:val].",
        "Free cash flow was 106.9 [E:cap].",
        # scales written as words or letters
        "Free cash flow was USD 106.9 billion [E:cap].",
        "Free cash flow was $106.9B and market cap $2.6 trillion [E:cap].",
        "Volume was 50.9 million shares [E:cap].",
        # percent written as a word, basis points and percentage points
        "The yield rose 25 basis points to 4.2 percent [E:bp].",
        "The curve steepened 0.3 pp [E:bp].",
        # the right label, an unlabelled copy of the value, or a label the check does not know
        "The hedge ratio is 0.25 and the hurst exponent 0.50 [E:pair].",
        "The spread z-score is -1.20 [E:pair].",
        "SMA50 172.84 caps the price [E:ma].",
        "The 50-day average of 172.84 caps the price [E:ma].",
        "The stop is 2 x ATR, 4.01% away [E:stops].",
        "ATR(14) is 3.41, or 2% of the close [E:stops].",
    ],
)
def test_numbers_bound_to_the_same_sign_unit_scale_and_label_are_grounded(text: str) -> None:
    assert ungrounded(text) == []


def test_ranges_and_identifiers_carry_no_sign() -> None:
    evidence = {"m": "momentum_12_1 +0.74%; ret_63d -9.30%; range 2-4 weeks."}
    assert checks.ungrounded_numbers("momentum_12_1 is +0.74% [E:m].", evidence) == []
    assert checks.ungrounded_numbers("It takes 2-4 weeks [E:m].", evidence) == []
    assert checks.ungrounded_numbers("ret_63d was -9.3% [E:m].", evidence) == []


def test_quantities_read_sign_unit_and_scale_as_written() -> None:
    found = checks.quantities("revenue -0.5%, -$5.0B, USD 20.82B, 6.8x, 25 bp, (\u22120.4), 12-1")
    assert [(q.value, q.sign, q.unit, q.scale, q.text) for q in found] == [
        (Decimal("0.5"), -1, "%", "", "-0.5%"),
        (Decimal("5.0"), -1, "", "B", "-$5.0B"),
        (Decimal("20.82"), 0, "", "B", "USD 20.82B"),
        (Decimal("6.8"), 0, "x", "", "6.8x"),
        (Decimal("25"), 0, "bp", "", "25 bp"),
        (Decimal("0.4"), -1, "", "", "\u22120.4"),
        (Decimal("12"), 0, "", "", "12"),
        (Decimal("1"), 0, "", "", "1"),
    ]


# --- A5: the repair text names every number at fault --------------------------------------


def test_the_repair_names_the_number_even_when_the_excerpt_shows_it() -> None:
    sentence = "A close above SMA50 172.84 would turn the 63-day trend [E:ma]."
    (problem,) = checks.grounding_problems(sentence, (), EVIDENCE)
    assert '"A close above SMA50 172.84 would turn the 63-day trend [E:ma]." (not stated: 63)' in (
        problem
    )


def test_the_repair_says_how_the_cited_items_write_a_mismatched_number() -> None:
    (problem,) = checks.grounding_problems("Revenue grew +0.5% [E:growth].", (), EVIDENCE)
    assert "(not stated: +0.5% (the cited items have -0.5%))" in problem
    (problem,) = checks.grounding_problems("The hedge ratio is 0.50 [E:pair].", (), EVIDENCE)
    assert "(not stated: 0.50 (the cited items have it for hurst exponent))" in problem


def test_the_repair_quotes_a_long_sentence_whole_when_the_cut_hides_the_number() -> None:
    sentence = "The reported figure has several caveats " + "and qualifications " * 8
    sentence += "but the final amount was 987.65 [E:source]."
    (problem,) = checks.grounding_problems(sentence, (), {"source": "The amount was 2.00."})
    assert f'"{sentence}" (not stated: 987.65)' in problem


def test_the_repair_cuts_a_long_sentence_when_the_number_is_in_the_excerpt() -> None:
    sentence = "Revenue grew +0.5% " + "while many other things happened " * 6 + "[E:growth]."
    (problem,) = checks.grounding_problems(sentence, (), EVIDENCE)
    assert f'"{sentence[: checks.QUOTE_CHARS]}" (not stated: +0.5%' in problem
    assert sentence not in problem


def test_labelled_texts_keep_their_label_in_the_repair() -> None:
    (problem,) = checks.grounding_problems(
        "", ("Free cash flow was USD 106.9M [E:cap].",), EVIDENCE
    )
    assert '"risks[0]: Free cash flow was USD 106.9M [E:cap]." (not stated: USD 106.9M' in problem
