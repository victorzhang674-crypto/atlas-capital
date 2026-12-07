"""The debate's evidence: the analysts' reports (and the day's macro outlook) as citable items.

The debate stress-tests the analysts' combined picture, so what the debaters may cite is that
picture itself, turned deterministically into `Evidence` items (plan D1), in roster order:

- `rpt:<analyst>:summary`: the analyst, the ticker, the report's confidence, its scalar extra
  fields (a sentiment report's scores, ...) and its summary;
- `rpt:<analyst>:sig:<name>`: one per signal: direction, strength, extra fields (a technical
  signal's timing and stop) and the ids of the sources it rests on;
- `rpt:<analyst>:risk:<n>`: one per risk (1-based);
- `rpt:<analyst>:<field>` / `rpt:<analyst>:<field>:<n>`: each other extra field of a report
  subclass (a sentiment divergence; one per news catalyst, ...);
- `rpt:macro:outlook`, `rpt:macro:view:<n>`, `rpt:macro:risk:<n>`: the day's `MacroOutlook`,
  when one is given (with the tilt of the symbol's sector when the outlook has one).

Inline `[E:<id>]` tags in report text become `(source <id>)`: the debaters cite report items
only, and the trail to the primary data stays readable. Every item is timed one microsecond
before the decision cutoff (the convention for computed items): it is made from what the
analysts knew at the decision.

**Low-quality inputs** (Phase 4 checkpoint, Codex audit A8). An input named in `low_quality`
(an analyst's roster name, or `macro` for the outlook) still failed its checks after the repair
turn. Its `rpt:<analyst>:summary` (or `rpt:macro:outlook`) item ends with `LOW_QUALITY_NOTE`,
and its items (`discounted_ids`) count as no citation in the debate's scoring
(`atlas.agents.debate.scoring`). With no input flagged the items are exactly as before.
"""

import re
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from datetime import date, datetime, timedelta
from enum import Enum
from typing import cast

from pydantic import BaseModel

from atlas.agents.evidence import TAG_RE
from atlas.core.errors import DataError
from atlas.core.pit import AsOf
from atlas.core.types import AnalystReport, Evidence, MacroOutlook

PREFIX = "rpt"
"""The prefix of every debate evidence id."""

SOURCE = "analyst_report"
"""`Evidence.source` of a report item."""

MACRO_SOURCE = "macro_outlook"
"""`Evidence.source` of a macro outlook item."""

MACRO = "macro"
"""The name of the day's macro outlook among the debate's inputs (its items' id part)."""

LOW_QUALITY_NOTE = (
    "Low quality: this input still failed its checks after the repair turn; claims resting "
    "only on its items are discounted like uncited claims."
)
"""The sentence that ends the summary item of a flagged input (module docstring)."""

_BASE_FIELDS = frozenset(AnalystReport.model_fields)
_SIGNAL_CORE = frozenset({"name", "direction", "strength", "evidence_ids"})
_PART = re.compile(r"[A-Za-z0-9_.\-]{1,60}")
_SOURCES = frozenset({"evidence_ids", "evidence_id", "evidence"})


def _untag(text: str) -> str:
    """`text` with each `[E:<id>]` tag written as `(source <id>)`."""
    return TAG_RE.sub(lambda m: f"(source {m.group(1)})", text)


def _value(value: object) -> str:
    if isinstance(value, Enum):
        return str(value.value)
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, (tuple, list)):
        return ", ".join(_value(v) for v in value) or "none"
    if isinstance(value, str):
        return _untag(value)
    return str(value)


def _fields(model: BaseModel, skip: frozenset[str] = frozenset()) -> str:
    """`name value; ...` of `model`'s set fields (sources last, as `sources: ...`)."""
    parts: list[str] = []
    sources: list[str] = []
    for name in type(model).model_fields:
        value = getattr(model, name)
        if name in skip or value is None:
            continue
        if name in _SOURCES:
            sources.extend([value] if isinstance(value, str) else list(value))
            continue
        parts.append(f"{name} {_value(value)}")
    if sources:
        parts.append("sources: " + ", ".join(sources))
    return "; ".join(parts)


def _part(name: str, index: int, taken: set[str]) -> str:
    """An id part for `name`: the name when it can be written in an id and is not taken yet,
    else the 1-based `index`."""
    part = name if _PART.fullmatch(name) and name not in taken else str(index)
    while part in taken:
        part += "_"
    taken.add(part)
    return part


def _report_items(analyst: str, report: AnalystReport) -> Iterator[tuple[str, str]]:
    base = f"{PREFIX}:{analyst}"
    scalars = []
    extras: list[tuple[str, object]] = []
    for name in type(report).model_fields:
        if name in _BASE_FIELDS:
            continue
        value = getattr(report, name)
        if value is None:
            continue
        if isinstance(value, (BaseModel, tuple, list)):
            extras.append((name, value))
        else:
            scalars.append(f"{name} {_value(value)}")
    head = f"{analyst} on {report.ticker}, confidence {report.confidence}"
    head += "".join(f"; {s}" for s in scalars)
    yield f"{base}:summary", f"{head}: {_untag(report.summary)}"
    taken: set[str] = set()
    for i, signal in enumerate(report.signals, start=1):
        extra = _fields(signal, skip=_SIGNAL_CORE)
        text = (
            f"{analyst} signal {signal.name}: {signal.direction.value}, strength {signal.strength}"
        )
        if extra:
            text += f"; {extra}"
        text += "; sources: " + (", ".join(signal.evidence_ids) or "none")
        yield f"{base}:sig:{_part(signal.name, i, taken)}", text
    for i, risk in enumerate(report.risks, start=1):
        yield f"{base}:risk:{i}", f"{analyst} risk: {_untag(risk)}"
    for name, value in extras:
        if isinstance(value, BaseModel):
            yield f"{base}:{name}", f"{analyst} {name}: {_fields(value)}"
            continue
        for i, item in enumerate(cast("Sequence[object]", value), start=1):
            text = _fields(item) if isinstance(item, BaseModel) else _value(item)
            yield f"{base}:{name}:{i}", f"{analyst} {name}: {text}"


def _macro_items(outlook: MacroOutlook, sector: str | None) -> Iterator[tuple[str, str]]:
    base = f"{PREFIX}:{MACRO}"
    text = (
        f"macro outlook of {outlook.as_of.isoformat()}: regime {_untag(outlook.regime_summary)}; "
        f"growth {_untag(outlook.growth)}; inflation {_untag(outlook.inflation)}; "
        f"policy {_untag(outlook.policy)}; credit {_untag(outlook.credit)}; "
        f"risk appetite {outlook.risk_appetite}"
    )
    if sector is not None:
        tilts = {name.casefold(): (name, tilt) for name, tilt in outlook.sector_tilts.items()}
        found = tilts.get(sector.casefold())
        if found is not None:
            text += f"; tilt of sector {found[0]} {found[1]}"
    yield f"{base}:outlook", text
    for i, view in enumerate(outlook.asset_views, start=1):
        yield f"{base}:view:{i}", f"macro view: {_fields(view)}"
    for i, risk in enumerate(outlook.risks, start=1):
        yield f"{base}:risk:{i}", f"macro risk: {_untag(risk)}"


def _flagged(item_id: str, text: str, summary: str, low: bool) -> str:
    return f"{text} {LOW_QUALITY_NOTE}" if low and item_id == summary else text


def debate_evidence(
    reports: Mapping[str, AnalystReport],
    as_of: AsOf,
    *,
    symbol: str,
    outlook: MacroOutlook | None = None,
    sector: str | None = None,
    low_quality: frozenset[str] = frozenset(),
) -> tuple[Evidence, ...]:
    """The evidence items of a debate on `symbol` at `as_of` (module docstring), from
    `reports` (roster name → report, in roster order) and the day's `outlook`; the inputs named
    in `low_quality` are flagged. A report on another ticker or day, an outlook of another day,
    or a flag for an input not given raises `DataError`."""
    unknown = sorted(
        name
        for name in low_quality
        if name not in reports and not (name == MACRO and outlook is not None)
    )
    if unknown:
        raise DataError(f"low quality flag for inputs the debate was not given: {unknown}")
    stamp = as_of.cutoff - timedelta(microseconds=1)
    items: list[Evidence] = []
    for analyst, report in reports.items():
        if report.ticker != symbol or report.as_of != as_of.day:
            raise DataError(
                f"report of {analyst!r} is on {report.ticker} {report.as_of.isoformat()}, "
                f"not {symbol} {as_of.day.isoformat()}"
            )
        if not _PART.fullmatch(analyst):
            raise DataError(f"analyst name {analyst!r} cannot be written in an evidence id")
        summary, low = f"{PREFIX}:{analyst}:summary", analyst in low_quality
        items.extend(
            Evidence(id=i, source=SOURCE, as_of=stamp, text=_flagged(i, t, summary, low))
            for i, t in _report_items(analyst, report)
        )
    if outlook is not None:
        if outlook.as_of != as_of.day:
            raise DataError(
                f"macro outlook of {outlook.as_of.isoformat()} given for {as_of.day.isoformat()}"
            )
        summary, low = f"{PREFIX}:{MACRO}:outlook", MACRO in low_quality
        items.extend(
            Evidence(id=i, source=MACRO_SOURCE, as_of=stamp, text=_flagged(i, t, summary, low))
            for i, t in _macro_items(outlook, sector)
        )
    return tuple(items)


def discounted_ids(ids: Iterable[str], low_quality: Collection[str]) -> frozenset[str]:
    """The ids among `ids` that are items of the inputs named in `low_quality`
    (`rpt:<name>:...`)."""
    prefixes = tuple(f"{PREFIX}:{name}:" for name in low_quality)
    if not prefixes:
        return frozenset()
    return frozenset(i for i in ids if i.startswith(prefixes))


__all__ = [
    "LOW_QUALITY_NOTE",
    "MACRO",
    "MACRO_SOURCE",
    "PREFIX",
    "SOURCE",
    "debate_evidence",
    "discounted_ids",
]
