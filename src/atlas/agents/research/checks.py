"""Report checks shared by the research analysts (Stage 29, moved here in Stage 30).

They are deterministic, so their text can go into a repair turn and a recorded run replays:

- `sentences`: a text split into sentences;
- `uncited_numbers`: the sentences that state a number (digits outside evidence tags and ISO
  dates) without an `[E:<id>]` tag;
- `quantities`: the numbers of a text with the sign, unit and scale they are written with;
- `ungrounded_numbers`: the tagged sentences with a number that none of the evidence items they
  cite states with a compatible sign, unit, scale and metric label (a tag covers only the
  numbers its own evidence holds; Phase 4 checkpoint, Codex A4);
- `missing_sections`: the labelled summary sections absent or out of order;
- `quote`: at most `MAX_LISTED` offending sentences, each cut at 120 characters;
- `stated_days`: the calendar days a text states (ISO, month-name and US numeric dates), for
  the news analyst's rule that a dated catalyst rests on a day its item states (Phase 4
  checkpoint, Codex A7).
"""

import html
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal, InvalidOperation
from functools import cache

from atlas.agents.evidence import TAG_RE

MAX_LISTED = 5
"""A problem lists at most this many offending sentences."""

QUOTE_CHARS = 120
"""A quoted sentence is cut at this many characters."""

_ISO_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_PERIOD = re.compile(r"\b(?:Q[1-4]|H[12]|[1-4]Q|[12]H)(?:\d{2})?\b")
"""A quarter or half-year label (`Q2`, `H1`, `4Q23`): a period, not a quantity, so the
grounding check does not read its digit (as it does not read an ISO date's month and day)."""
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


_WORD = re.compile(r"\w")
_SIGNS = {"-": -1, "\u2212": -1, "+": 1}
_CURRENCY = re.compile(r"(?<!\w)(?:US\$|\$|USD\s?)$")
_SCALE = re.compile(
    r"(?P<attached>[KMBT]|(?i:bn|mn|tn|k))(?!\w)"
    r"|\s(?P<word>(?i:thousand|million|billion|trillion))\b"
)
_SCALES = {
    "k": "K",
    "thousand": "K",
    "m": "M",
    "mn": "M",
    "million": "M",
    "b": "B",
    "bn": "B",
    "billion": "B",
    "t": "T",
    "tn": "T",
    "trillion": "T",
}
_UNIT = re.compile(
    r"\s?(?P<pct>%|percent\b|per cent\b|pct\b)"
    r"|\s?(?P<pp>percentage points?\b|pp\b)"
    r"|\s?(?P<bp>basis points?\b|bps?\b)"
    r"|(?P<x>x(?!\w)|\u00d7)",
    re.IGNORECASE,
)
_UNITS = {"pct": "%", "pp": "pp", "bp": "bp", "x": "x"}
_DECLARED_UNITS = (
    ("%", re.compile(r"\bper ?cent\b|\(%\)|\bin %", re.IGNORECASE)),
    ("pp", re.compile(r"\bpercentage points?\b", re.IGNORECASE)),
    ("bp", re.compile(r"\bbasis points?\b|\bbps\b", re.IGNORECASE)),
)
_DECLARED_SCALES = (
    ("K", re.compile(r"\bthousands?\b", re.IGNORECASE)),
    ("M", re.compile(r"\bmillions?\b|\bmn\b|\bmln\b", re.IGNORECASE)),
    ("B", re.compile(r"\bbillions?\b|\bbn\b", re.IGNORECASE)),
    ("T", re.compile(r"\btrillions?\b|\btn\b", re.IGNORECASE)),
)

_LABEL = re.compile(
    r"(?<![\w-])(?P<label>percentile|hedge ratio|hurst exponent|cointegration p-value"
    r"|return correlation|spread z-score|expected residual return|expected abnormal drift"
    r"|factor share of variance|full-score return|quant_score"
    r"|(?:sma|ema)[ _]?(?:200|50|20)|atr(?:\(14\)|_14)|rsi(?:\(14\)|_14)|beta(?:_252d)?)"
    r"(?!\w)(?:\s*(?:(?:is|of|at|was)\b|=))?\s*",
    re.IGNORECASE,
)
"""Metric labels a value can be bound to (the quant analyst's own, Stage 34, plus the
technical and risk metrics the tools write), each followed by an optional `is`, `of`, `at`,
`was` or `=`; the value is the quantity that starts right after (a currency is part of it)."""


@dataclass(frozen=True)
class Quantity:
    """A number as written in a text.

    `value` is unsigned (`1,234.5` is 1234.5, keeping the places written); `sign` is -1 for a
    `-` or U+2212 minus and +1 for a `+` written before the number (or before its `$`/`USD`)
    and not after a word character (`ret_5d -2.06%` is signed, `12-1` and `2-4` are not),
    else 0; `unit` is `"%"` (also "percent", "per cent", "pct"), `"pp"` (percentage points),
    `"bp"` (basis points) or `"x"` (an attached `x` or U+00D7; a spaced `2 x ATR` has none), or
    ""; `scale` is `"K"`, `"M"`, `"B"` or `"T"` (attached `K M B T k bn mn tn`, or the words
    thousand to trillion), or ""; `text` is the quantity as written, sign, currency, scale and
    unit included."""

    value: Decimal
    sign: int
    unit: str
    scale: str
    text: str


def _spans(text: str) -> list[tuple[Quantity, int]]:
    """The quantities of `text` with the offset each starts at (its sign or currency)."""
    out = []
    for match in _NUMBER.finditer(text):
        start, end = match.start(), match.end()
        currency = _CURRENCY.search(text, 0, start)
        lead = start - len(currency.group()) if currency else start
        sign = 0
        if (
            lead >= 1
            and text[lead - 1] in _SIGNS
            and not (lead >= 2 and _WORD.match(text[lead - 2]))
        ):
            sign = _SIGNS[text[lead - 1]]
            lead -= 1
        scale, unit = "", ""
        if found := _SCALE.match(text, end):
            scale = _SCALES[(found["attached"] or found["word"]).lower()]
            end = found.end()
        if found := _UNIT.match(text, end):
            unit = next(_UNITS[k] for k in _UNITS if found[k])
            end = found.end()
        value = Decimal(match.group().replace(",", ""))
        out.append((Quantity(value, sign, unit, scale, text[lead:end]), lead))
    return out


def quantities(text: str) -> list[Quantity]:
    """The numbers written in `text` with their sign, unit and scale (see `Quantity`); the
    numbers themselves are those `_NUMBER` reads, digits inside words included."""
    return [quantity for quantity, _ in _spans(text)]


def _labelled(text: str, spans: Sequence[tuple[Quantity, int]]) -> list[tuple[str, str, Quantity]]:
    """The metric values of `text` (its `_spans`): (normalised label, label as written,
    quantity) for each recognised label directly followed by a quantity."""
    starts = {start: quantity for quantity, start in spans}
    out = []
    for match in _LABEL.finditer(text):
        if (quantity := starts.get(match.end())) is not None:
            label = match["label"]
            out.append((_normalised(label), label, quantity))
    return out


def _normalised(label: str) -> str:
    key = re.sub(r"[\s_()\-]", "", label.casefold())
    return "beta" if key == "beta252d" else key


def _same_value(number: Decimal, value: Decimal) -> bool:
    """Whether `value` is `number`: the same value, or one that rounds (or cuts) to it at the
    places `number` was written with (a model may round the evidence further)."""
    if value == number:
        return True
    places = max(0, -int(number.as_tuple().exponent))
    step = Decimal(1).scaleb(-places)
    try:
        return number in (
            value.quantize(step, rounding=ROUND_HALF_UP),
            value.quantize(step, rounding=ROUND_DOWN),
        )
    except InvalidOperation:  # a value too large to round at these places
        return False


@dataclass(frozen=True)
class _Item:
    """What a cited evidence item states: its quantities, which of them are metric values, and
    the units and scales it declares in words outside its numbers (for its numbers written
    without one)."""

    quantities: tuple[Quantity, ...]
    labels: tuple[tuple[str, str, Quantity], ...]
    units: frozenset[str]
    scales: frozenset[str]


def _item(text: str) -> _Item:
    plain = _ISO_DATE.sub(_year, text)
    spans = _spans(plain)
    words, position = [], 0
    for quantity, start in spans:
        words.append(plain[position:start])
        position = start + len(quantity.text)
    words.append(plain[position:])
    rest = " ".join(words)
    return _Item(
        tuple(q for q, _ in spans),
        tuple(_labelled(plain, spans)),
        frozenset(unit for unit, pattern in _DECLARED_UNITS if pattern.search(rest)),
        frozenset(scale for scale, pattern in _DECLARED_SCALES if pattern.search(rest)),
    )


def _matches(claim: Quantity, found: Quantity, item: _Item) -> bool:
    """Whether the quantity `found` of an evidence `item` states the `claim`: the same value
    (`_same_value`); a signed claim needs the same sign (a `+` also matches an unsigned number),
    an unsigned one matches either (the words carry the direction); a claim with a unit needs
    the same unit (`x` also matches none, and a number written without a unit takes one its
    item declares in words, as in "Unemployment rate, percent: 3.50"), one with none matches
    any; likewise for the scale ("thousands", "millions USD")."""
    if not _same_value(claim.value, found.value):
        return False
    if claim.sign and claim.sign != found.sign and not (claim.sign == 1 and found.sign == 0):
        return False
    declared = not found.unit and (claim.unit == "x" or claim.unit in item.units)
    if claim.unit and claim.unit != found.unit and not declared:
        return False
    if claim.scale and claim.scale != found.scale:
        return not found.scale and claim.scale in item.scales
    return True


def _year(date_match: re.Match[str]) -> str:
    """The year of an ISO date: the only part of a date an evidence item is taken to state
    (`FY2023`), not its month or day, which would match any small number."""
    return date_match.group()[:4]


def _fault(claim: Quantity, label: str | None, items: Sequence[_Item]) -> str | None:
    """Why the cited `items` do not state `claim` (written after the metric `label`, if any),
    as the repair text names it, or None when they do."""
    matching = [q for item in items for q in item.quantities if _matches(claim, q, item)]
    if not matching:
        forms = dict.fromkeys(
            q.text for item in items for q in item.quantities if _same_value(claim.value, q.value)
        )
        return f"{claim.text} (the cited items have {' or '.join(forms)})" if forms else claim.text
    if label is None:
        return None
    others: list[str] = []
    for q in matching:
        bound = [(key, written) for item in items for key, written, b in item.labels if b is q]
        if not bound or any(key == label for key, _ in bound):
            return None  # an unlabelled copy, or the same metric
        others += [written for _, written in bound]
    return f"{claim.text} (the cited items have it for {' or '.join(dict.fromkeys(others))})"


def ungrounded_numbers(text: str, evidence: Mapping[str, str]) -> list[str]:
    """The sentences of `text` that cite known evidence (`evidence`: id to text) yet state a
    number (digits outside evidence tags, ISO dates and quarter or half-year labels such as
    `Q2`) that none of the items they cite holds.
    A tag covers only the numbers its own item states, so one tag cannot stand for every figure
    of a sentence; several tags in a sentence cover the sum of their items. A number matches an
    item's number of the same value, or one that rounds or cuts to it at the places written,
    with a compatible sign, unit and scale (`_matches`); a number written after a metric label
    (`hedge ratio 0.25`, `SMA50 172.84`) must not be stated only as another metric's value. The
    year of an ISO date in the evidence counts as a number it holds (not its month or day).
    Sentences with no digit, no tag or only unknown tags are left to `uncited_numbers` and the
    citation check."""
    return [sentence for sentence, _ in _ungrounded(text, evidence)]


def _claimed(sentence: str) -> str:
    """The part of `sentence` whose numbers it claims: without evidence tags, ISO dates and
    period labels (`_PERIOD`)."""
    return _PERIOD.sub("", _ISO_DATE.sub("", TAG_RE.sub("", sentence)))


def _ungrounded(
    text: str, evidence: Mapping[str, str]
) -> list[tuple[str, list[tuple[Quantity, str]]]]:
    """The offending sentences of `text`, each with its numbers at fault and how the repair
    names them (`_fault`)."""
    out = []
    for sentence in sentences(text):
        known = [t for t in dict.fromkeys(TAG_RE.findall(sentence)) if t in evidence]
        if not known:
            continue
        plain = _claimed(sentence)
        items = [_item(evidence[t]) for t in known]
        spans = _spans(plain)
        labels = {id(q): key for key, _, q in _labelled(plain, spans)}
        faults = []
        for quantity, _ in spans:
            fault = _fault(quantity, labels.get(id(quantity)), items)
            if fault is not None:
                faults.append((quantity, fault))
        if faults:
            out.append((sentence, faults))
    return out


def _quote_grounding(bad: Sequence[tuple[str, list[tuple[Quantity, str]]]]) -> str:
    """Each offending sentence with its numbers at fault named; the sentence is cut at
    `QUOTE_CHARS` unless the cut would hide one of them (then it is quoted whole)."""
    shown = []
    for sentence, faults in bad[:MAX_LISTED]:
        excerpt = sentence[:QUOTE_CHARS]
        visible = set(quantities(_claimed(excerpt)))
        hidden = any(quantity not in visible for quantity, _ in faults)
        named = ", ".join(dict.fromkeys(fault for _, fault in faults))
        shown.append(f'"{sentence if hidden else excerpt}" (not stated: {named})')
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
    repair-turn text, or no problem. Each listed sentence names its numbers at fault as
    written, with the form the cited items give the same value in, or the metric they give it
    for, when they do (Codex A5)."""
    bad = _ungrounded(summary, evidence)
    labelled = {"risks": risks, **(others or {})}
    for label, texts in labelled.items():
        for i, text in enumerate(texts):
            bad += [(f"{label}[{i}]: {s}", faults) for s, faults in _ungrounded(text, evidence)]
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
    "Quantity",
    "grounding_problems",
    "missing_sections",
    "quantities",
    "quote",
    "section_text",
    "sentences",
    "stated_days",
    "uncited_numbers",
    "ungrounded_numbers",
    "with_citations",
]
