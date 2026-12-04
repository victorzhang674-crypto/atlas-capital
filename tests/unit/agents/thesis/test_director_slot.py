"""Stage 36 Task 9: the pure helpers of the Director slot (plan D7): the thesis built from a
draft, the note stored with it, the debate digest of the memory episode."""

from datetime import date

from debate_world import BEAR, BULL, RED, claim, entry, transcript, turn
from thesis_helpers import make_thesis

from atlas.agents.director import (
    build_thesis,
    debate_digest,
    debate_text,
    describe_prior,
    publication_note,
    thesis_id_for,
)
from atlas.agents.thesis.draft import DirectorDraft
from atlas.agents.thesis.registry import ThesisRegistry
from atlas.core.types import DebatePhase, DebateRole, Direction, ReturnDistribution

DAY = date(2024, 5, 1)


def draft(**over: object) -> DirectorDraft:
    fields: dict[str, object] = {
        "direction": Direction.SHORT,
        "exp_return": ReturnDistribution(p10=-0.12, p50=-0.04, p90=0.05),
        "horizon_days": 30,
        "conviction": 0.4,
        "kill_criteria": ("price_above(200.0)", " drawdown_from_entry( 0.10 )"),
        "evidence": ("rpt:a:summary", "rpt:b:summary", "rpt:a:summary", "rpt:c:summary"),
        "rationale": "Weak demand [E:rpt:a:summary].",
    }
    fields.update(over)
    return DirectorDraft(**fields)  # type: ignore[arg-type]


def test_the_thesis_has_the_codes_identity_and_canonical_criteria() -> None:
    thesis = build_thesis(draft(), symbol="MSFT", as_of=DAY)
    assert thesis.id == thesis_id_for("MSFT", DAY)
    assert (thesis.ticker, thesis.as_of) == ("MSFT", DAY)
    assert thesis.status.value == "ACTIVE" and thesis.direction is Direction.SHORT
    assert thesis.kill_criteria == ("price_above(200)", "drawdown_from_entry(0.1)")
    assert thesis.evidence == ("rpt:a:summary", "rpt:b:summary", "rpt:c:summary")  # first-seen
    assert thesis.horizon_days == 30 and thesis.conviction == 0.4


def test_the_note_holds_the_rationale_then_the_optional_parts() -> None:
    assert publication_note(draft()) == "Weak demand [E:rpt:a:summary]."
    full = publication_note(draft(divergence_note=" Bull missed it. ", changes_from_prior="Wider."))
    assert full == (
        "Weak demand [E:rpt:a:summary].\n\n"
        "Divergence from the debate: Bull missed it.\n\n"
        "Changes from the prior thesis: Wider."
    )


def _debate():  # type: ignore[no-untyped-def]
    o, r, c = DebatePhase.OPENING, DebatePhase.REBUTTAL, DebatePhase.CRITIQUE
    long_text = "word " * 80  # 400 characters
    ent = (
        entry(1, o, turn(BULL, claim("Small point.", "rpt:x:summary", strength=0.3))),
        entry(1, o, turn(BEAR, claim("Bear point.", "rpt:y:summary", strength=0.9))),
        entry(2, r, turn(BULL, claim(long_text, "rpt:x:summary", strength=0.8))),
        entry(2, r, turn(BEAR, claim("Weaker later.", "rpt:y:summary", strength=0.5))),
        entry(3, c, turn(RED, claim("[C:BEAR1.1] Priced in.", "rpt:y:summary"))),
    )
    return transcript(ent, bull=2, bear=5, red_team_target=DebateRole.BEAR)


def test_the_digest_names_the_balance_each_sides_strongest_claim_and_the_critique() -> None:
    text = debate_digest(_debate())
    assert text.startswith("Debate on AAPL 2024-05-01: balance -0.43 (bull 2 points, bear 5)")
    assert "the red team attacked the bear." in text
    assert "Bear strongest: Bear point." in text
    bull = next(p for p in text.split(" Bear strongest")[0].split("Bull strongest: ")[1:])
    assert bull.endswith("…") and len(bull) <= 161  # clipped
    assert text.endswith("Red team: [C:BEAR1.1] Priced in.")


def test_the_digest_of_an_empty_debate() -> None:
    text = debate_digest(transcript())
    assert text == (
        "Debate on AAPL 2024-05-01: balance +0.00 (bull 0 points, bear 0); "
        "the red team attacked both sides."
    )


def test_the_debate_text_is_what_the_director_reads() -> None:
    text = debate_text(_debate().model_copy(update={"early_stop_round": 3}))
    first = text.splitlines()[0]
    assert first.startswith("Balance -0.43 (positive favours the bull): bull 2, bear 5")
    assert "the red team attacked the bear." in first
    assert "The exchange stopped early after round 3." in first
    assert "BEAR1.1 [strength 0.9; cites rpt:y:summary]: Bear point." in text
    low = transcript(
        (
            entry(
                1,
                DebatePhase.OPENING,
                turn(BULL, claim("A", "rpt:x:summary")),
                low_quality=True,
            ),
        )
    )
    assert "1 turn(s) failed their checks (low quality)." in debate_text(low)


def test_the_prior_thesis_text_lists_criteria_catalysts_and_the_review() -> None:
    from atlas.agents.thesis.kill_criteria import KillContext
    from atlas.agents.thesis.review import review
    from atlas.core.calendar import TradingCalendar
    from atlas.core.config import DirectorConfig
    from atlas.core.types import Catalyst

    registry = ThesisRegistry()
    thesis = make_thesis(
        catalysts=(
            Catalyst(description="Q3 results", expected_date=date(2024, 8, 1)),
            Catalyst(description="Product day"),
        )
    )
    record = registry.publish(
        thesis, entry_price=190.0, entry_day=DAY, review_due=None, run_id=None
    )
    ctx = KillContext(
        day=date(2024, 5, 3),
        direction=Direction.LONG,
        entry_price=190.0,
        entry_day=DAY,
        last_close=lambda: 195.0,
        metric=lambda name: None,
        events_since=lambda since: frozenset(),
    )
    report = review(record, ctx, config=DirectorConfig(), calendar=TradingCalendar())
    text = describe_prior(record, report)
    assert "version 1, LONG, written 2024-05-01, entered 2024-05-01 at 190.00" in text
    assert "p10 -0.050, p50 +0.040, p90 +0.120; conviction 0.60." in text
    assert "Kill criteria: price_below(150); drawdown_from_entry(0.12)" in text
    assert "Catalysts: Q3 results (2024-08-01); Product day (undated)" in text
    assert (
        "Review on 2024-05-03: none (no trigger); 2 sessions old, price move since entry +2.6%"
        in text
    )
    assert "price_below(150): clear" in text
    assert "Review" not in describe_prior(record, None)
