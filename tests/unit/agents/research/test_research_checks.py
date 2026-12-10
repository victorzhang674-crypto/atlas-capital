"""Stage 30 Task 3: the report checks every research analyst shares
(`atlas.agents.research.checks`), moved out of the fundamental analyst unchanged."""

import pytest

from atlas.agents.research import checks, fundamental


def test_sentences_split_after_stops_and_lines_and_keep_trailing_tags() -> None:
    text = "Revenue grew 5%. [E:a:1]\nMargins fell! Why? Because.\n\n  [E:b:2]  "
    assert checks.sentences(text) == [
        "Revenue grew 5%. [E:a:1]",
        "Margins fell!",
        "Why?",
        "Because. [E:b:2]",
    ]


@pytest.mark.parametrize(
    ("text", "uncited"),
    [
        ("Close 182.5 [E:pxs:A:2024-02-29:ohlc].", []),
        ("Close 182.5.", ["Close 182.5."]),
        ("As of 2024-02-29 the trend is up.", []),
        ("Only a tag [E:x:2024-01-01:1] here.", []),
        ("Up 5%. Down. RSI 70.", ["Up 5%.", "RSI 70."]),
    ],
)
def test_uncited_numbers(text: str, uncited: list[str]) -> None:
    assert checks.uncited_numbers(text) == uncited


def test_missing_sections_takes_the_sections_in_order() -> None:
    sections = ("Trend", "Levels")
    assert checks.missing_sections("Trend: up.\nLevels: 180.", sections) == []
    assert checks.missing_sections("Levels: 180.\nTrend: up.", sections) == ["Levels"]
    assert checks.missing_sections("**Trend**: up. Levels: 180.", sections) == ["Levels"]
    assert checks.missing_sections("", sections) == ["Trend", "Levels"]
    assert checks.missing_sections("## trend : up\n- LEVELS: 1", sections) == []


def test_quote_lists_five_sentences_cut_at_120_characters() -> None:
    items = [f"s{i} " + "x" * 200 for i in range(7)]
    text = checks.quote(items)
    assert text.count('"') == 10 and text.endswith(" and 2 more")
    assert f'"{items[0][:120]}"' in text
    assert checks.quote(["a", "b"]) == '"a"; "b"'
    assert checks.MAX_LISTED == 5


def test_the_fundamental_analyst_keeps_its_names() -> None:
    summary = "\n".join(f"{s}: ok." for s in fundamental.SECTIONS)
    assert fundamental.missing_sections(summary) == []
    assert fundamental.missing_sections("Valuation: ok.") == [
        s for s in fundamental.SECTIONS if s != "Valuation"
    ]
    assert fundamental.sentences is checks.sentences
    assert fundamental.uncited_numbers is checks.uncited_numbers
    assert fundamental.MAX_LISTED == checks.MAX_LISTED


# --- ungrounded_numbers (audit M4): each number must be in the evidence the sentence cites -------

EVIDENCE = {
    "rev": "AAPL revenue growth +30.0% year on year; revenue USD 385.7B on 2023-12-30.",
    "mar": "AAPL TTM margins: gross 45.0%, operating 30.8%, net margin 12%.",
    "px": "close 182.5 USD; SMA200 181.18; ret_5d +2.06% (own 74, universe 84); 1,234 shares.",
}


@pytest.mark.parametrize(
    ("text", "ungrounded"),
    [
        # one tag no longer covers every number of the sentence
        (
            "Revenue grew 30% while the margin fell to 12%. [E:rev]",
            ["Revenue grew 30% while the margin fell to 12%. [E:rev]"],
        ),
        # several tags in one sentence cover the numbers each of them states
        ("Revenue grew 30% [E:rev] while the margin fell to 12% [E:mar].", []),
        ("Revenue grew 30% while the margin fell to 12%. [E:rev][E:mar]", []),
        # a number the cited item does not hold, even if another item holds it
        (
            "Close 182.5 and revenue USD 385.7B [E:px].",
            ["Close 182.5 and revenue USD 385.7B [E:px]."],
        ),
        # equal values with other formatting; an unsigned number matches either sign, a
        # signed one only its own (Codex A4: the evidence says +2.06%, so -2.06% is not stated)
        ("Growth was 30% [E:rev].", []),
        ("Shares 1234 [E:px]; ret_5d 2.06% [E:px].", []),
        (
            "Shares 1234 [E:px]; ret_5d -2.06% [E:px].",
            ["Shares 1234 [E:px]; ret_5d -2.06% [E:px]."],
        ),
        ("Shares 1,234 [E:px].", []),
        # the model rounded the evidence further, never to another value
        ("SMA200 181.2 [E:px].", []),
        ("SMA200 181.3 [E:px].", ["SMA200 181.3 [E:px]."]),
        # identifiers and the parts of dates in the evidence count as numbers it holds
        ("The 2023 filing, ret_5d at the 74th percentile [E:px][E:rev].", []),
        # not this check's business: no digits, no tag (uncited_numbers), unknown tag only
        ("Revenue grew strongly [E:rev].", []),
        ("Revenue grew 30%.", []),
        ("Revenue grew 30% [E:nope].", []),
        # ISO dates in the sentence are ignored, like in uncited_numbers
        ("As of 2024-02-29 revenue grew 30% [E:rev].", []),
    ],
)
def test_ungrounded_numbers(text: str, ungrounded: list[str]) -> None:
    assert checks.ungrounded_numbers(text, EVIDENCE) == ungrounded


def test_ungrounded_numbers_checks_each_known_tag_of_the_sentence_only() -> None:
    text = "Growth 30% [E:rev] and margin 12.5% [E:mar][E:nope]."
    assert checks.ungrounded_numbers(text, EVIDENCE) == [text]
    assert checks.ungrounded_numbers("", EVIDENCE) == []
    assert checks.ungrounded_numbers("Growth 30% [E:rev].", {}) == []


def test_ungrounded_numbers_is_public_and_the_analysts_use_it() -> None:
    assert "ungrounded_numbers" in checks.__all__
    assert fundamental.ungrounded_numbers is checks.ungrounded_numbers


def test_section_text_is_the_text_up_to_the_next_section() -> None:
    from atlas.agents.research.checks import section_text

    labels = ("Alpha", "Beta", "Gamma")
    summary = "Alpha: one [E:x].\nmore of one\n**Beta**: two\nGamma: three"
    assert section_text(summary, "Alpha", labels) == "one [E:x].\nmore of one"
    assert section_text(summary, "Beta", labels) == "two"
    assert section_text(summary, "Gamma", labels) == "three"
    assert section_text("Beta: two", "Alpha", labels) == ""
    assert section_text("Alpha: a\nGamma: c", "Alpha", labels) == "a"  # Beta missing


def test_grounding_repair_names_a_number_beyond_the_excerpt() -> None:
    sentence = "The reported figure has several caveats " + "and qualifications " * 8
    sentence += "but the final amount was 987.65 [E:source]."
    problems = checks.grounding_problems(sentence, (), {"source": "The final amount was 2.00."})
    assert len(problems) == 1
    assert "987.65" in problems[0]
    assert "but the final amount was 987.65 [E:source]." in problems[0]


# --- Phase 4 checkpoint Tier 2 item 3 (Codex A7): the days a text states -------------------


@pytest.mark.parametrize(
    ("text", "days"),
    [
        # ISO and month-name days, with or without the year, ordinal, abbreviation
        ("Deliveries resume on 2024-05-14.", {(2024, 5, 14)}),
        ("Apple has planned a digital launch event for May 7.", {(2024, 5, 7)}),
        ("The vote is on May 7, 2024 in Cupertino.", {(2024, 5, 7)}),
        ("Results due Sept. 3rd after the close", {(2024, 9, 3)}),
        ("The hearing is set for 14 June", {(2024, 6, 14)}),
        ("The hearing is set for the 14th of June 2024", {(2024, 6, 14)}),
        ("Investor day on Jun 3; dividend paid 6/28/2024", {(2024, 6, 3), (2024, 6, 28)}),
        ("The conference runs May 7-9", {(2024, 5, 7), (2024, 5, 9)}),
        ("The conference runs May&#160;7", {(2024, 5, 7)}),  # HTML entities unescaped
        # a day without its year is read in the year nearest the publication day
        ("Sales fell after April 25", {(2024, 4, 25)}),
        # no day stated: periods, months alone, weekdays, relative words, other numbers
        ("The merger should close in Q2 2024.", set()),
        ("Shipments start in May 2024 and in the second quarter.", set()),
        ("Earnings come out on Tuesday, tomorrow or next week.", set()),
        ("Apple may 3x its AI budget; 9.3M units; up 16% in 2024", set()),
        ("No such day: February 30 or 2024-02-30 or 13/45/2024.", set()),
    ],
)
def test_stated_days(text: str, days: set[tuple[int, int, int]]) -> None:
    from datetime import date

    published = date(2024, 4, 29)
    assert checks.stated_days(text, published) == frozenset(date(*d) for d in days)


def test_stated_days_without_a_year_take_the_nearest_year() -> None:
    from datetime import date

    assert checks.stated_days("Due January 5", date(2024, 12, 20)) == {date(2025, 1, 5)}
    assert checks.stated_days("Since December 20", date(2025, 1, 5)) == {date(2024, 12, 20)}
    assert checks.stated_days("Due 1/5/25", date(2024, 12, 20)) == {date(2025, 1, 5)}
    # a written year wins over the nearest year, after an abbreviation's dot too
    assert checks.stated_days("Paid 3 Sept. 2024", date(2025, 6, 1)) == {date(2024, 9, 3)}
    assert checks.stated_days("Paid Sept. 3, 2024", date(2025, 6, 1)) == {date(2024, 9, 3)}
    assert checks.stated_days("The Mayor met on 5 Marchers", date(2025, 6, 1)) == frozenset()
    # a leap day is read in the nearest year in which it exists (2022 and 2023 have none)
    assert checks.stated_days("On February 29", date(2024, 2, 1)) == {date(2024, 2, 29)}
    assert checks.stated_days("On February 29", date(2023, 6, 1)) == {date(2024, 2, 29)}
