"""A thesis as text and as an HTML page (Stage 36, plan D11).

Both views show the same facts: the thesis (direction, return distribution, conviction,
horizon, catalysts), the Director's rationale (the `note` of the published row), each kill
criterion with today's evaluation (computed by code, never by the model), the review report
when one is given, and the cited evidence with each item's text.

`render_text` is a plain Rich table (no colours or markup: cell contents are `Text`, so
square brackets in the model's words are never interpreted). `render_html` is one
self-contained page: inline style only, no script, no external resource, every value escaped;
each cited evidence id links to its item further down the page when the item is known.

The text table shortens each evidence item to `EVIDENCE_CHARS`; the page keeps it whole.

Returns are fractions (0.05 = +5%) shown as percentages; the horizon is in trading sessions.
"""

import html
from collections.abc import Mapping
from io import StringIO
from urllib.parse import quote

from rich.console import Console
from rich.table import Table
from rich.text import Text

from atlas.agents.thesis.kill_criteria import CriterionResult
from atlas.agents.thesis.registry import ThesisRecord
from atlas.agents.thesis.review import ReviewReport
from atlas.core.types import Evidence, InvestmentThesis

WIDTH = 100
"""The width of the text table, in characters."""

EVIDENCE_CHARS = 160
"""The most characters of an evidence item the text table shows (the page shows all)."""

NOT_EVALUATED = "not evaluated"
NO_CATALYSTS = "No catalysts"
NO_ITEM = "item not available"
NO_RATIONALE = "(no rationale recorded)"


def _pct(value: float) -> str:
    return f"{value:+.1%}"


def _distribution(thesis: InvestmentThesis) -> str:
    d = thesis.exp_return
    quantiles = f"p10 {_pct(d.p10)} · p50 {_pct(d.p50)} · p90 {_pct(d.p90)}"
    return f"{quantiles} over {thesis.horizon_days} sessions"


def _headline(record: ThesisRecord) -> str:
    t = record.thesis
    return f"{t.ticker} {t.direction.value} thesis, {t.as_of.isoformat()}"


def _status_line(record: ThesisRecord) -> str:
    entered = record.entry_day.isoformat()
    return f"{record.thesis.status.value}, version {record.version}, entered {entered}"


def _catalyst_lines(thesis: InvestmentThesis) -> list[str]:
    return [
        c.description + (f" ({c.expected_date.isoformat()})" if c.expected_date else "")
        for c in thesis.catalysts
    ]


def _criterion_line(result: CriterionResult) -> str:
    return f"{result.criterion.text}: {result.status.value} — {result.reason}"


def _review_lines(report: ReviewReport) -> list[str]:
    lines = [f"action {report.action.value.upper()} on {report.day.isoformat()}"]
    if report.reasons:
        lines.append("reasons: " + ", ".join(report.reasons))
    if report.detail:
        lines.append(report.detail)
    move = "no close" if report.move is None else _pct(report.move)
    lines.append(f"age {report.age_days} sessions · move since entry {move}")
    return lines


def _short(text: str) -> str:
    """The first `EVIDENCE_CHARS` characters of `text` on one line (an ellipsis marks a cut)."""
    flat = " ".join(text.split())
    return flat if len(flat) <= EVIDENCE_CHARS else flat[: EVIDENCE_CHARS - 1].rstrip() + "…"


def _evidence_line(evidence_id: str, items: Mapping[str, Evidence]) -> str:
    found = items.get(evidence_id)
    return f"{evidence_id} — {_short(found.text) if found else NO_ITEM}"


def render_text(
    record: ThesisRecord,
    report: ReviewReport | None,
    evidence: Mapping[str, Evidence] | None = None,
) -> str:
    """The thesis of `record` as a plain-text table of `WIDTH` characters.

    `report` is the evaluation of the day (`None`: the criteria are listed as not evaluated),
    `evidence` maps an evidence id to its item (an id without an item is marked)."""
    t = record.thesis
    items = evidence or {}
    table = Table(title=_headline(record), show_header=False, box=None, pad_edge=False)
    table.add_column("field", style="", no_wrap=True)
    table.add_column("value", overflow="fold")

    def row(label: str, lines: list[str]) -> None:
        table.add_row(Text(label), Text("\n".join(lines)))

    row("Ticker", [f"{t.ticker} ({t.id})"])
    row(
        "Status",
        [f"{t.status.value}, version {record.version}, entered {record.entry_day.isoformat()}"],
    )
    row("Direction", [t.direction.value])
    row("Return", [_distribution(t)])
    row("Conviction", [f"{t.conviction:.2f}"])
    row("Horizon", [f"{t.horizon_days} sessions"])
    row("Entry price", [f"{record.entry_price:.2f}"])
    row("Catalysts", _catalyst_lines(t) or ["none"])
    row("Rationale", [record.note or NO_RATIONALE])
    if report is None:
        row("Kill criteria", [f"{text}: {NOT_EVALUATED}" for text in t.kill_criteria])
    else:
        row("Kill criteria", [_criterion_line(r) for r in report.results])
        row("Review", _review_lines(report))
    row("Evidence", [_evidence_line(e, items) for e in t.evidence])
    buffer = StringIO()
    Console(
        file=buffer, width=WIDTH, color_system=None, force_terminal=False, highlight=False
    ).print(table)
    return buffer.getvalue()


_STYLE = "".join(
    (
        "body{font-family:system-ui,sans-serif;max-width:60rem;margin:2rem auto;",
        "padding:0 1rem;color:#1b1b1b;background:#fff}",
        "h1{font-size:1.4rem}h2{font-size:1.1rem;margin-top:1.6rem}",
        "table{border-collapse:collapse;width:100%}",
        "td,th{border:1px solid #ccc;padding:.35rem .6rem;text-align:left;vertical-align:top}",
        ".status{font-weight:600}.hit{color:#a40000}.clear{color:#0a6b2d}",
        ".unknown{color:#8a5a00}.muted{color:#666}",
        "@media (prefers-color-scheme:dark){body{background:#161616;color:#e8e8e8}",
        "td,th{border-color:#444}.hit{color:#ff8a80}.clear{color:#7ddc9a}",
        ".unknown{color:#ffcc66}.muted{color:#aaa}}",
    )
)


def _e(value: object) -> str:
    return html.escape(str(value), quote=True)


def _anchor(evidence_id: str) -> str:
    return "ev-" + quote(evidence_id, safe="")


def _kv(label: str, value: str) -> str:
    return f"<tr><th>{_e(label)}</th><td>{value}</td></tr>"


def _evidence_link(evidence_id: str, items: Mapping[str, Evidence]) -> str:
    if evidence_id in items:
        return f'<a href="#{_e(_anchor(evidence_id))}">{_e(evidence_id)}</a>'
    return f'{_e(evidence_id)} <span class="muted">({NO_ITEM})</span>'


def render_html(
    record: ThesisRecord,
    report: ReviewReport | None,
    evidence: Mapping[str, Evidence] | None = None,
) -> str:
    """The thesis of `record` as one self-contained HTML page (module docstring); arguments
    as for `render_text`."""
    t = record.thesis
    items = evidence or {}
    head = _headline(record)
    catalysts = (
        "<ul>" + "".join(f"<li>{_e(line)}</li>" for line in _catalyst_lines(t)) + "</ul>"
        if t.catalysts
        else f'<span class="muted">{NO_CATALYSTS}</span>'
    )
    rationale = _e(record.note or NO_RATIONALE).replace("\n", "<br>")
    if report is None:
        criteria = "".join(
            f'<tr><td>{_e(text)}</td><td class="status unknown">{NOT_EVALUATED}</td><td></td></tr>'
            for text in t.kill_criteria
        )
    else:
        criteria = "".join(
            f"<tr><td>{_e(r.criterion.text)}</td>"
            f'<td class="status {_e(r.status.value)}">{_e(r.status.value)}</td>'
            f"<td>{_e(r.reason)}</td></tr>"
            for r in report.results
        )
    review_html = (
        ""
        if report is None
        else "<h2>Review</h2><ul>"
        + "".join(f"<li>{_e(line)}</li>" for line in _review_lines(report))
        + "</ul>"
    )
    cited = "<ul>" + "".join(f"<li>{_evidence_link(e, items)}</li>" for e in t.evidence) + "</ul>"
    known = [i for e in t.evidence if (i := items.get(e)) is not None]
    sources = "".join(
        f'<tr id="{_e(_anchor(i.id))}"><td>{_e(i.id)}</td><td>{_e(i.source)}</td>'
        f"<td>{_e(i.as_of.isoformat())}</td><td>{_e(i.text)}"
        + (f' <span class="muted">{_e(i.url)}</span>' if i.url else "")
        + "</td></tr>"
        for i in known
    )
    source_table = (
        "<h2>Evidence items</h2><table><tr><th>Id</th><th>Source</th><th>Public since</th>"
        f"<th>Text</th></tr>{sources}</table>"
        if known
        else ""
    )
    rows = "".join(
        [
            _kv("Ticker", _e(f"{t.ticker} ({t.id})")),
            _kv(
                "Status",
                _e(_status_line(record)),
            ),
            _kv("Direction", _e(t.direction.value)),
            _kv("Return", _e(_distribution(t))),
            _kv("Conviction", f"{t.conviction:.2f}"),
            _kv("Horizon", f"{t.horizon_days} sessions"),
            _kv("Entry price", f"{record.entry_price:.2f}"),
            _kv("Catalysts", catalysts),
            _kv("Rationale", rationale),
        ]
    )
    return (
        "<!DOCTYPE html>\n"
        '<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{_e(head)}</title><style>{_STYLE}</style></head><body>"
        f"<h1>{_e(head)}</h1><table>{rows}</table>"
        "<h2>Kill criteria</h2><table><tr><th>Criterion</th><th>Today</th><th>Why</th></tr>"
        f"{criteria}</table>{review_html}"
        f"<h2>Evidence</h2>{cited}{source_table}</body></html>\n"
    )


__all__ = ["NOT_EVALUATED", "WIDTH", "render_html", "render_text"]
