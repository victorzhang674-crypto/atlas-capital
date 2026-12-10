"""Report checks shared by the research analysts (Stage 29, moved here in Stage 30).

They are deterministic, so their text can go into a repair turn and a recorded run replays:

- `sentences`: a text split into sentences;
- `uncited_numbers`: the sentences that state a number (digits outside evidence tags and ISO
  dates) without an `[E:<id>]` tag;
- `ungrounded_numbers`: the tagged sentences with a number that none of the evidence items they
  cite states (a tag covers only the numbers its own evidence holds);
- `missing_sections`: the labelled summary sections absent or out of order;
- `quote`: at most `MAX_LISTED` offending sentences, each cut at 120 characters;
- `stated_days`: the calendar days a text states (ISO, month-name and US numeric dates), for
  the news analyst's rule that a dated catalyst rests on a day its item states (Phase 4
  checkpoint, Codex A7).
"""

import html
import re
from collections.abc import Mapping, Sequence
from datetime import date
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal, InvalidOperation
from functools import cache

from atlas.agents.evidence import TAG_RE

MAX_LISTED = 5
"""A problem lists at most this many offending sentences."""

QUOTE_CHARS = 120
"""A quoted sentence is cut at this many characters."""

_ISO_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_DIGIT = re.compile(r"\d")
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+|\n+")
_NUMBER = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?")


@cache
def _section_re(label: str) -> re.Pattern[str]:
    return re.compile(rf"(?:^|\n)[ \t*#_>-]*{re.escape(label)}[ \t*_]*:", re.IGNORECASE)


def sentences(text: str) -> list[str]:
    """`text` split into sentences (after `.`, `!`, `?` and at line breaks); a piece holding
    only evidence tags is joined to the sentence before it."""
    out: list[str] = []
    for piece in _SENTENCE_END.split(text):
        piece = piece.strip()
        if not piece:
            continue
        if out and not TAG_RE.sub("", piece).strip(" .;,"):
            out[-1] = f"{out[-1]} {piece}"
        else:
            out.append(piece)
    return out


def with_citations(text: str, ids: Sequence[str]) -> str:
    """Apply a structured claim's citations to each of its sentences."""
    tags = " ".join(f"[E:{item_id}]" for item_id in ids)
    return "\n".join(f"{sentence} {tags}" for sentence in sentences(text))


def uncited_numbers(text: str) -> list[str]:
    """The sentences of `text` that state a number (digits outside evidence tags and ISO
    dates) without an `[E:<id>]` tag."""
    return [
        s
        for s in sentences(text)
        if _DIGIT.search(_ISO_DATE.sub("", TAG_RE.sub("", s))) and not TAG_RE.search(s)
    ]


def _numbers(text: str) -> list[Decimal]:
    """The unsigned numbers written in `text` (`1,234.5` is 1234.5), with the digits they were
    written with (`2.00` keeps two places)."""
    return [Decimal(token.replace(",", "")) for token in _NUMBER.findall(text)]


def _year(date_match: re.Match[str]) -> str:
    """The year of an ISO date: the only part of a date an evidence item is taken to state
    (`FY2023`), not its month or day, which would match any small number."""
    return date_match.group()[:4]


def _grounded(number: Decimal, pool: Sequence[Decimal]) -> bool:
    """Whether `pool` holds `number`: the same value, or a value that rounds (or cuts) to it at
    the places `number` was written with (a model may round the evidence further)."""
    places = max(0, -int(number.as_tuple().exponent))
    step = Decimal(1).scaleb(-places)
    for value in pool:
        if value == number:
            return True
        try:
            if number in (
                value.quantize(step, rounding=ROUND_HALF_UP),
                value.quantize(step, rounding=ROUND_DOWN),
            ):
                return True
        except InvalidOperation:  # a value too large to round at these places
            continue
    return False


def ungrounded_numbers(text: str, evidence: Mapping[str, str]) -> list[str]:
    """The sentences of `text` that cite known evidence (`evidence`: id to text) yet state a
    number (digits outside evidence tags and ISO dates, signs ignored) that none of the items
    they cite holds. A tag covers only the numbers its own item states, so one tag cannot stand
    for every figure of a sentence; several tags in a sentence cover the sum of their items.
    A number matches an item's number of the same value, or one that rounds or cuts to it at
    the places written; the year of an ISO date in the evidence counts as a number it holds (not
    its month or day). Sentences with no digit, no tag or only unknown tags are left to
    `uncited_numbers` and the citation check."""
    return [sentence for sentence, _ in _ungrounded(text, evidence)]


def _ungrounded(text: str, evidence: Mapping[str, str]) -> list[tuple[str, list[Decimal]]]:
    out = []
    for sentence in sentences(text):
        known = [t for t in dict.fromkeys(TAG_RE.findall(sentence)) if t in evidence]
        if not known:
            continue
        stated = _numbers(_ISO_DATE.sub("", TAG_RE.sub("", sentence)))
        pool = [n for t in known for n in _numbers(_ISO_DATE.sub(_year, evidence[t]))]
        missing = [n for n in stated if not _grounded(n, pool)]
        if missing:
            out.append((sentence, missing))
    return out


def _quote_grounding(bad: Sequence[tuple[str, list[Decimal]]]) -> str:
    """Expand examples when the short excerpt would hide an offending number."""
    shown = []
    for sentence, missing in bad[:MAX_LISTED]:
        excerpt = sentence[:QUOTE_CHARS]
        visible = set(_numbers(_ISO_DATE.sub("", TAG_RE.sub("", excerpt))))
        hidden = [n for n in dict.fromkeys(missing) if n not in visible]
        if hidden:
            numbers = ", ".join(str(n) for n in hidden)
            shown.append(f'"{sentence}" (not stated: {numbers})')
        else:
            shown.append(f'"{excerpt}"')
    more = f" and {len(bad) - MAX_LISTED} more" if len(bad) > MAX_LISTED else ""
    return "; ".join(shown) + more


def grounding_problems(
    summary: str,
    risks: Sequence[str],
    evidence: Mapping[str, str],
    others: Mapping[str, Sequence[str]] | None = None,
) -> list[str]:
    """The `ungrounded_numbers` problem of a report (its `summary`, each of its `risks` and
    each text of `others`, a label such as `catalysts` to the texts under it) as the
    repair-turn text, or no problem."""
    bad = _ungrounded(summary, evidence)
    labelled = {"risks": risks, **(others or {})}
    for label, texts in labelled.items():
        for i, text in enumerate(texts):
            bad += [(f"{label}[{i}]: {s}", numbers) for s, numbers in _ungrounded(text, evidence)]
    if not bad:
        return []
    return [
        "every number must be stated by an evidence item cited in the same sentence: put the "
        "[E:<id>] of the item that states each number in that sentence (several tags are fine), "
        "or drop the number. These sentences state a number that the evidence they cite does "
        f"not hold: {_quote_grounding(bad)}"
    ]


def missing_sections(summary: str, sections: Sequence[str]) -> list[str]:
    """The `sections` labels absent from `summary`, or out of order (each must start a line,
    optionally after markdown marks, end with a colon and come after the one before; case is
    ignored)."""
    missing, position = [], 0
    for label in sections:
        found = _section_re(label).search(summary, position)
        if found is None:
            missing.append(label)
        else:
            position = found.end()
    return missing


def section_text(summary: str, label: str, sections: Sequence[str]) -> str:
    """The text of the `label` section of `summary`: after its `label:` up to the next of the
    other `sections` labels found after it (or the end), stripped; "" when `label` is absent."""
    found = _section_re(label).search(summary)
    if found is None:
        return ""
    end = len(summary)
    for other in sections:
        if other == label:
            continue
        after = _section_re(other).search(summary, found.end())
        if after is not None:
            end = min(end, after.start())
    return summary[found.end() : end].strip()


def quote(sentences_: Sequence[str]) -> str:
    """At most `MAX_LISTED` of `sentences_`, quoted and cut at `QUOTE_CHARS` characters,
    joined by "; ", with " and N more" when some are left out."""
    shown = "; ".join(f'"{s[:QUOTE_CHARS]}"' for s in sentences_[:MAX_LISTED])
    more = f" and {len(sentences_) - MAX_LISTED} more" if len(sentences_) > MAX_LISTED else ""
    return shown + more


_MONTHS = {
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "apr": 4,
    "may": 5,
    "jun": 6,
    "jul": 7,
    "aug": 8,
    "sep": 9,
    "oct": 10,
    "nov": 11,
    "dec": 12,
}
_MONTH = (
    r"(?P<{name}>jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
    r"|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b\.?"
)
_ORDINAL = r"(?:st|nd|rd|th)?"
_YEAR = r"(?:,?\s+(?P<year>\d{4})\b)?"
_ISO_DAY = re.compile(r"\b(?P<year>\d{4})-(?P<month>\d{2})-(?P<day>\d{2})\b")
_MONTH_DAY = re.compile(
    r"\b"
    + _MONTH.format(name="month")
    + r"\s+(?P<day>\d{1,2})"
    + _ORDINAL
    + r"(?:\s*[-\u2013]\s*(?P<end>\d{1,2})"
    + _ORDINAL
    + r")?\b"
    + _YEAR,
    re.IGNORECASE,
)
_DAY_MONTH = re.compile(
    r"\b(?P<day>\d{1,2})" + _ORDINAL + r"(?:\s+of)?\s+" + _MONTH.format(name="month") + _YEAR,
    re.IGNORECASE,
)
_US_DAY = re.compile(r"\b(?P<month>\d{1,2})/(?P<day>\d{1,2})/(?P<year>\d{4}|\d{2})\b")


def _day(year: int, month: int, day: int) -> date | None:
    try:
        return date(year, month, day)
    except ValueError:
        return None


def _nearest(month: int, day: int, published: date) -> date | None:
    """The day `month`/`day` in the year, of the publication year and its neighbours, in which
    it exists and lies nearest `published` (an article's "May 7" is the nearest May 7)."""
    days = [
        d
        for y in (published.year - 1, published.year, published.year + 1)
        if (d := _day(y, month, day))
    ]
    return min(days, key=lambda d: (abs((d - published).days), d), default=None)


def stated_days(text: str, published: date) -> frozenset[date]:
    """The calendar days `text` states: ISO dates (`2024-05-07`), month-name dates with or
    without the year, an ordinal or an abbreviation ("May 7", "May 7, 2024", "Sept. 3rd",
    "14 June", "the 14th of June 2024"; both ends of a range "May 7-9") and US numeric dates
    ("5/7/2024", "5/7/24"). A day written without its year is read in the nearest year to
    `published` (the item's publication day) in which it exists. Weekdays, relative words
    ("tomorrow", "next week"), months alone ("May 2024") and periods ("Q2 2024") state no day;
    impossible dates are ignored. HTML entities are unescaped first."""
    plain = html.unescape(text)
    found: set[date] = set()
    for match in _ISO_DAY.finditer(plain):
        if day := _day(int(match["year"]), int(match["month"]), int(match["day"])):
            found.add(day)
    for match in _US_DAY.finditer(plain):
        year = int(match["year"])
        if day := _day(year + 2000 if year < 100 else year, int(match["month"]), int(match["day"])):
            found.add(day)
    for pattern in (_MONTH_DAY, _DAY_MONTH):
        for match in pattern.finditer(plain):
            month = _MONTHS[match["month"][:3].lower()]
            ends = [match["day"]] + ([match["end"]] if match.groupdict().get("end") else [])
            for end in ends:
                if match["year"]:
                    day = _day(int(match["year"]), month, int(end))
                else:
                    day = _nearest(month, int(end), published)
                if day:
                    found.add(day)
    return frozenset(found)


__all__ = [
    "MAX_LISTED",
    "QUOTE_CHARS",
    "grounding_problems",
    "missing_sections",
    "quote",
    "section_text",
    "sentences",
    "stated_days",
    "uncited_numbers",
    "ungrounded_numbers",
    "with_citations",
]
