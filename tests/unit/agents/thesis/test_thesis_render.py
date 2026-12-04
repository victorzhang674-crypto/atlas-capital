"""Stage 36 Task 10: the thesis as a Rich table and as an HTML page (plan D11)."""

from datetime import UTC, date, datetime

from agent_helpers import StepClock
from thesis_helpers import DAY, T0, make_thesis

from atlas.agents.thesis.kill_criteria import KillContext
from atlas.agents.thesis.registry import ThesisRecord, ThesisRegistry
from atlas.agents.thesis.render import render_html, render_text
from atlas.agents.thesis.review import ReviewReport, review
from atlas.core.calendar import TradingCalendar
from atlas.core.config import DirectorConfig
from atlas.core.types import Direction, Evidence

ENTRY = 190.0
RATIONALE = "Services growth and buybacks outweigh the China risk."


def record(note: str = RATIONALE, **overrides: object) -> ThesisRecord:
    reg = ThesisRegistry(clock=StepClock(T0))
    return reg.publish(
        make_thesis(**overrides),
        entry_price=ENTRY,
        entry_day=DAY,
        review_due=None,
        run_id=None,
        note=note,
    )


def report_for(rec: ThesisRecord, *, close: float = 200.0) -> ReviewReport:
    ctx = KillContext(
        day=DAY,
        direction=Direction.LONG,
        entry_price=ENTRY,
        entry_day=DAY,
        last_close=lambda: close,
        metric=lambda name: None,
        events_since=lambda since: frozenset(),
    )
    return review(rec, ctx, config=DirectorConfig(), calendar=TradingCalendar())


def item(id_: str, text: str = "A cited fact.", url: str | None = None) -> Evidence:
    return Evidence(
        id=id_, source="analyst", as_of=datetime(2024, 4, 30, tzinfo=UTC), text=text, url=url
    )


EVIDENCE = {
    "rpt:fundamental:summary": item("rpt:fundamental:summary", "Revenue grew 6%."),
    "rpt:technical:summary": item("rpt:technical:summary", "Above the 50-day average."),
}


def test_text_shows_the_thesis_fields() -> None:
    rec = record()
    text = render_text(rec, report_for(rec), EVIDENCE)
    for needle in (
        "AAPL",
        "LONG",
        "2024-05-01",
        "-5.0%",  # p10
        "+4.0%",  # p50
        "+12.0%",  # p90
        "0.60",  # conviction
        "40",  # horizon
        "Q3 results",
        "2024-08-01",
        RATIONALE,
        "price_below(150)",
        "drawdown_from_entry(0.12)",
        "Revenue grew 6%.",
    ):
        assert needle in text, needle


def test_text_has_todays_evaluation_of_every_kill_criterion() -> None:
    rec = record()
    text = render_text(rec, report_for(rec, close=140.0))
    # price_below(150) is hit at 140; the drawdown criterion (0.12) is also hit (-26%).
    assert text.count("hit") >= 2
    assert "INVALIDATE" in text


def test_text_without_a_report_says_the_criteria_were_not_evaluated() -> None:
    text = render_text(record(), None)
    assert "not evaluated" in text
    assert "price_below(150)" in text


def test_text_with_no_catalysts_renders() -> None:
    text = render_text(record(catalysts=()), None)
    assert "none" in text.lower()


def test_text_does_not_interpret_rich_markup() -> None:
    rec = record(note="[red]bold[/red] claim [link=http://x]y[/link]")
    text = render_text(rec, None)
    assert "[red]bold[/red]" in text


def test_text_is_plain_without_ansi_codes() -> None:
    rec = record()
    assert "\x1b[" not in render_text(rec, report_for(rec), EVIDENCE)


def test_text_is_deterministic() -> None:
    rec = record()
    rep = report_for(rec)
    assert render_text(rec, rep, EVIDENCE) == render_text(rec, rep, EVIDENCE)


def test_text_marks_evidence_ids_without_an_item() -> None:
    text = render_text(record(), None, {})
    assert "rpt:news:summary" in text
    assert "item not available" in text


def test_html_is_a_complete_page_with_the_thesis() -> None:
    rec = record()
    html = render_html(rec, report_for(rec), EVIDENCE)
    assert html.startswith("<!DOCTYPE html>")
    assert "<title>AAPL LONG thesis, 2024-05-01</title>" in html
    for needle in ("Q3 results", "2024-08-01", RATIONALE, "price_below(150)", "40 sessions"):
        assert needle in html, needle


def test_html_escapes_content() -> None:
    rec = record(
        note="<script>alert(1)</script> & more",
        catalysts=(),
    )
    ev = {"rpt:fundamental:summary": item("rpt:fundamental:summary", "<img src=x onerror=1>")}
    html = render_html(rec, None, ev)
    assert "<script>" not in html
    assert "&lt;script&gt;alert(1)&lt;/script&gt; &amp; more" in html
    assert "<img" not in html
    assert "&lt;img src=x onerror=1&gt;" in html


def test_html_loads_no_external_resource() -> None:
    rec = record()
    ev = dict(EVIDENCE)
    ev["rpt:news:summary"] = item("rpt:news:summary", "News.", url="https://example.com/a")
    html = render_html(rec, report_for(rec), ev)
    for forbidden in ("<script", "<link", "<img", "<iframe", "src=", "@import", "url("):
        assert forbidden not in html, forbidden
    # an item's url is shown as text, never as a clickable or loaded link
    assert "https://example.com/a" in html
    assert 'href="http' not in html


def test_html_links_each_evidence_id_to_its_item() -> None:
    rec = record()
    html = render_html(rec, None, EVIDENCE)
    for id_ in ("rpt:fundamental:summary", "rpt:technical:summary"):
        anchor = id_.replace(":", "%3A")
        assert f'href="#ev-{anchor}"' in html
        assert f'id="ev-{anchor}"' in html
    # no item for rpt:news:summary: shown, not linked
    assert 'href="#ev-rpt%3Anews%3Asummary"' not in html
    assert "rpt:news:summary" in html


def test_html_shows_kill_criteria_evaluation() -> None:
    rec = record()
    html = render_html(rec, report_for(rec, close=140.0), EVIDENCE)
    assert "price_below(150)" in html
    assert 'class="status hit"' in html
    assert "INVALIDATE" in html


def test_html_without_a_report_or_catalysts_renders() -> None:
    html = render_html(record(catalysts=()), None, {})
    assert "not evaluated" in html
    assert "No catalysts" in html


def test_html_is_deterministic() -> None:
    rec = record()
    rep = report_for(rec)
    assert render_html(rec, rep, EVIDENCE) == render_html(rec, rep, EVIDENCE)


def test_html_escapes_the_day_free_of_surprises() -> None:
    rec = record()
    assert date(2024, 5, 1).isoformat() in render_html(rec, None, {})


GOLDEN = """\
                                    AAPL LONG thesis, 2024-05-01
Ticker         AAPL (th_00000000000000000000000001)
Status         ACTIVE, version 1, entered 2024-05-01
Direction      LONG
Return         p10 -5.0% · p50 +4.0% · p90 +12.0% over 40 sessions
Conviction     0.60
Horizon        40 sessions
Entry price    190.00
Catalysts      Q3 results (2024-08-01)
Rationale      Services growth and buybacks outweigh the China risk.
Kill criteria  price_below(150): clear — the last close is below 150: False
               drawdown_from_entry(0.12): clear — the price has moved 12% against the entry price:
               False
Review         action NONE on 2024-05-01
               age 0 sessions · move since entry +5.3%
Evidence       rpt:fundamental:summary — Revenue grew 6%.
               rpt:technical:summary — Above the 50-day average.
               rpt:news:summary — item not available
"""


def test_text_golden() -> None:
    rec = record()
    got = render_text(rec, report_for(rec), EVIDENCE)
    assert [line.rstrip() for line in got.splitlines()] == GOLDEN.splitlines()


def test_text_shortens_long_evidence_items_and_html_keeps_them_whole() -> None:
    long_text = "word " * 200
    ev = {"rpt:fundamental:summary": item("rpt:fundamental:summary", long_text)}
    rec = record()
    text = render_text(rec, None, ev)
    assert long_text.strip() not in text and "…" in text
    assert long_text.strip() in render_html(rec, None, ev)
