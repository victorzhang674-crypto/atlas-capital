"""Draft of the A4 quantity binding for checks.py (moved into src after the baseline run)."""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal, InvalidOperation

_NUMBER = re.compile(r"\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?")
_WORD = re.compile(r"\w")
_SIGNS = {"-": -1, "−": -1, "+": 1}
_CURRENCY = re.compile(r"(?:\$|USD\s?|US\$)$")
_SCALE = re.compile(
    r"(?:(?P<attached>[KMBT]|bn|mn|tn)\b|\s?(?P<word>thousand|million|billion|trillion)\b)",
)
_SCALES = {"k": "K", "thousand": "K", "m": "M", "mn": "M", "million": "M", "b": "B", "bn": "B",
           "billion": "B", "t": "T", "tn": "T", "trillion": "T"}
_UNIT = re.compile(
    r"(?:\s?(?P<pct>%|percent\b|per cent\b)|\s?(?P<pp>percentage points?\b|pp\b)"
    r"|\s?(?P<bp>basis points?\b|bps?\b)|(?P<x>x\b|×))",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Quantity:
    value: Decimal
    sign: int
    unit: str
    scale: str
    text: str


def quantities(text: str) -> list[Quantity]:
    out = []
    for match in _NUMBER.finditer(text):
        start, end = match.start(), match.end()
        head = text[:start]
        cur = _CURRENCY.search(head)
        lead = start - (len(cur.group()) if cur else 0)
        sign = 0
        if lead >= 1 and text[lead - 1] in _SIGNS and not (lead >= 2 and _WORD.match(text[lead - 2])):
            sign = _SIGNS[text[lead - 1]]
            lead -= 1
        elif cur is None and start >= 1 and text[start - 1] in _SIGNS:
            pass
        rest = text[end:]
        scale = ""
        if m := _SCALE.match(rest):
            scale = _SCALES[(m["attached"] or m["word"]).lower()]
            rest_off = m.end()
        else:
            rest_off = 0
        unit = ""
        if u := _UNIT.match(rest[rest_off:]):
            unit = next(k for k in ("pct", "pp", "bp", "x") if u[k])
            rest_off += u.end()
        out.append(Quantity(Decimal(match.group().replace(",", "")), sign, unit, scale,
                            text[lead:end + rest_off]))
    return out


if __name__ == "__main__":
    for t in ["revenue -0.5%, net income +6.0%", "USD 20.82B", "$3B sales", "-$5.0B", "6.8x",
              "2 x ATR", "SMA50 172.84", "12-1", "25 basis points", "3.2 percentage points",
              "9.31 billion", "momentum_12_1 +0.74%", "(−0.4)", "+0.73 sd", "15.44B shares", "Q4"]:
        print(t, "->", [(str(q.value), q.sign, q.unit, q.scale, q.text) for q in quantities(t)])
