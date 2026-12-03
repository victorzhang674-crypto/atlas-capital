"""Stage 35 Task 2: the transcript contract (plan D6)."""

import pytest
from debate_world import BEAR, BULL, RED, claim, default_entries, entry, transcript, turn
from pydantic import ValidationError

from atlas.core.types import (
    DebateEntry,
    DebatePhase,
    DebateTranscript,
    debate_balance,
)

O, R, C, F = DebatePhase.OPENING, DebatePhase.REBUTTAL, DebatePhase.CRITIQUE, DebatePhase.FINAL  # noqa: E741


@pytest.mark.parametrize(
    ("bull", "bear", "expected"),
    [(0, 0, 0.0), (3, 0, 1.0), (0, 2, -1.0), (3, 1, 0.5), (1, 3, -0.5), (2, 2, 0.0)],
)
def test_debate_balance(bull: int, bear: int, expected: float) -> None:
    assert debate_balance(bull, bear) == expected


def test_debate_balance_refuses_negative_counts() -> None:
    with pytest.raises(ValueError, match="non-negative"):
        debate_balance(-1, 0)


def test_a_full_transcript_round_trips_through_json() -> None:
    t = transcript(
        default_entries(), bull=2, bear=1, red_team_target=BULL, evidence=("rpt:x:summary",)
    )
    assert DebateTranscript.model_validate_json(t.model_dump_json()) == t
    assert t.balance == pytest.approx(1 / 3)
    assert [e.turn for e in t.entries] == list(t.turns)


def test_an_empty_transcript_is_level() -> None:
    t = transcript()
    assert t.entries == () and t.balance == 0.0 and t.turns == ()


def test_the_balance_must_match_the_points() -> None:
    with pytest.raises(ValidationError, match="balance"):
        DebateTranscript(
            ticker="AAPL", as_of=entry_day(), bull_points=2, bear_points=0, balance=0.5
        )


def entry_day():  # type: ignore[no-untyped-def]
    from debate_world import DAY

    return DAY


@pytest.mark.parametrize("value", [-1.5, 1.01])
def test_the_balance_is_bounded(value: float) -> None:
    with pytest.raises(ValidationError):
        DebateTranscript(ticker="AAPL", as_of=entry_day(), balance=value)


def test_the_red_team_is_not_a_target() -> None:
    with pytest.raises(ValidationError, match="red_team_target"):
        transcript(red_team_target=RED)


@pytest.mark.parametrize(
    ("rnd", "phase", "speaker"),
    [(1, C, BULL), (3, C, BEAR), (1, O, RED), (2, R, RED), (3, F, RED), (2, O, BULL), (1, R, BEAR)],
)
def test_an_entry_must_fit_its_phase(rnd: int, phase: DebatePhase, speaker: object) -> None:
    with pytest.raises(ValidationError):
        DebateEntry(round=rnd, phase=phase, turn=turn(speaker, claim("x", "e")))  # type: ignore[arg-type]


def test_entries_must_follow_the_protocol_order() -> None:
    e = default_entries()
    with pytest.raises(ValidationError, match="order"):
        transcript((e[2], e[0]))  # a rebuttal before an opening
    with pytest.raises(ValidationError, match="order"):
        transcript((*e[:4], e[5], e[4]))  # a final before the critique
    with pytest.raises(ValidationError, match="critique"):
        transcript((*e[:5], e[4]))  # two critiques
    with pytest.raises(ValidationError, match="round"):
        transcript((e[0], e[1], entry(3, R, turn(BULL)), entry(2, R, turn(BEAR))))


def test_finals_and_critique_share_their_round_after_the_exchange() -> None:
    e = default_entries()
    with pytest.raises(ValidationError, match="round"):
        transcript((*e[:4], entry(2, C, turn(RED))))  # critique not after the last exchange round


def test_early_stop_round_is_at_least_two() -> None:
    with pytest.raises(ValidationError):
        transcript(early_stop_round=1)


def test_dropped_ids_and_low_quality_are_kept() -> None:
    e = entry(1, O, turn(BULL, claim("x")), low_quality=True, dropped_ids=("bogus:1",))
    assert e.low_quality and e.dropped_ids == ("bogus:1",)
