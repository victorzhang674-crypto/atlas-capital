"""Stage 35 Task 5: turn checks and validation (plan D4)."""

from debate_world import BEAR, BULL, RED, claim, turn

from atlas.agents.debate.turns import turn_problems, validate_turn
from atlas.core.types import DebatePhase, DebateRole, DebateTurn

OP, R, C, F = DebatePhase.OPENING, DebatePhase.REBUTTAL, DebatePhase.CRITIQUE, DebatePhase.FINAL
SHOWN = ("BULL1.1", "BULL1.2", "BEAR1.1")


def problems(
    t: DebateTurn,
    role: DebateRole = BULL,
    phase: DebatePhase = R,
    visible: tuple[str, ...] = SHOWN,
    max_claims: int = 3,
    target: DebateRole | None = None,
) -> tuple[str, ...]:
    return turn_problems(
        t, role=role, phase=phase, visible=visible, max_claims=max_claims, target=target
    )


def test_a_good_rebuttal_has_no_problems() -> None:
    t = turn(
        BULL,
        claim("[C:BEAR1.1] wrong", "x"),
        concessions=["[C:BEAR1.1] partly right"],
        questions=["why?"],
    )
    assert problems(t) == ()


def test_wrong_speaker() -> None:
    assert problems(turn(BEAR, claim("a", "x"))) == ("speaker must be BULL, not BEAR.",)


def test_too_many_claims() -> None:
    t = turn(BULL, *(claim(str(i), "x") for i in range(4)))
    assert problems(t) == ("Make at most 3 claims (you made 4): keep the strongest.",)


def test_an_opening_references_nothing() -> None:
    expected = (
        "An opening statement sees no other turn: no concessions and no [C:...] references.",
    )
    assert problems(turn(BULL, claim("[C:BEAR1.1] x", "x")), phase=OP, visible=()) == expected
    assert (
        problems(turn(BULL, claim("x", "x"), concessions=["fine"]), phase=OP, visible=())
        == expected
    )
    assert problems(turn(BULL, claim("x", "x")), phase=OP, visible=()) == ()


def test_unknown_and_own_references() -> None:
    t = turn(BULL, claim("[C:BEAR2.1] [C:BULL1.2] x", "x"), concessions=["[C:BEAR1.9] y"])
    assert problems(t) == (
        "[C:BEAR2.1] names no claim shown in the transcript.",
        "[C:BULL1.2] is your own claim: reference only the other side's claims.",
        "[C:BEAR1.9] names no claim shown in the transcript.",
    )


def test_a_concession_must_name_its_claim() -> None:
    t = turn(BEAR, claim("x", "x"), concessions=["[C:BULL1.1] ok", "they have a point"])
    assert problems(t, role=BEAR) == (
        "Concession 2 must name the claim it concedes with its tag [C:<label>].",
    )


def test_the_red_team_concedes_nothing_and_attacks_both_sides_when_level() -> None:
    good = turn(RED, claim("[C:BULL1.1] [C:BEAR1.1] both assume growth", "x"))
    assert problems(good, role=RED, phase=C) == ()
    bad = turn(RED, claim("x", "x"), concessions=["[C:BULL1.1] fine"])
    assert problems(bad, role=RED, phase=C) == (
        "The red team concedes nothing: leave concessions empty.",
    )


def test_a_final_may_answer_the_red_team() -> None:
    t = turn(BEAR, claim("[C:RED.1] the risk is priced", "x"))
    assert problems(t, role=BEAR, phase=F, visible=(*SHOWN, "RED.1")) == ()


def test_validate_keeps_the_strongest_in_order_and_drops_unknown_ids() -> None:
    t = turn(
        BEAR,
        claim("a", "x", "bogus:1", strength=0.2),
        claim("b", "bogus:2", strength=0.9),
        claim("c", "x", strength=0.5),
        claim("d", "y", "bogus:1", strength=0.7),
    )
    kept, dropped = validate_turn(t, role=BULL, known_ids={"x", "y"}, max_claims=3)
    assert kept.speaker is BULL
    assert [(c.text, c.evidence_ids) for c in kept.claims] == [
        ("b", ()),
        ("c", ("x",)),
        ("d", ("y",)),
    ]
    assert dropped == ("bogus:2", "bogus:1")
    assert kept.concessions == t.concessions


def test_validate_leaves_a_clean_turn_alone() -> None:
    t = turn(BULL, claim("a", "x"))
    kept, dropped = validate_turn(t, role=BULL, known_ids={"x"}, max_claims=5)
    assert kept == t and dropped == ()


def test_every_turn_needs_a_claim() -> None:
    # Stage 26's citation check refuses an output citing nothing: a conceding turn still argues
    expected = ("Make at least one claim.",)
    assert problems(turn(BULL), phase=OP, visible=()) == expected
    assert problems(turn(RED), role=RED, phase=C) == expected
    assert problems(turn(BULL, concessions=["[C:BEAR1.1] fair"])) == expected
    assert problems(turn(BULL, concessions=["[C:BEAR1.1] fair"]), phase=F) == expected
    assert problems(turn(BULL, claim("x", "x"), concessions=["[C:BEAR1.1] fair"])) == ()


def test_a_concession_of_the_red_team_is_allowed_for_a_side() -> None:
    t = turn(BULL, claim("x", "x"), concessions=["[C:RED.1] fair"])
    assert problems(t, phase=F, visible=(*SHOWN, "RED.1")) == ()


def test_validate_with_no_claims_and_ties() -> None:
    kept, dropped = validate_turn(turn(BEAR), role=BEAR, known_ids=set(), max_claims=2)
    assert kept.claims == () and dropped == ()
    t = turn(BULL, claim("a", "x"), claim("b", "x"), claim("c", "x"))
    kept, _ = validate_turn(t, role=BULL, known_ids={"x"}, max_claims=2)
    assert [c.text for c in kept.claims] == ["a", "b"]  # equal strength: the earlier stay


def test_the_red_team_attacks_only_the_side_ahead() -> None:
    # Audit A3: the brief's red team "attacks whichever side is winning".
    both = turn(RED, claim("[C:BULL1.1] [C:BEAR1.1] both assume growth", "x"))
    assert problems(both, role=RED, phase=C, target=BULL) == (
        "[C:BEAR1.1] is not the bull's claim: attack only the side that is ahead, the bull.",
    )
    assert problems(both, role=RED, phase=C, target=BEAR) == (
        "[C:BULL1.1] is not the bear's claim: attack only the side that is ahead, the bear.",
    )
    on_target = turn(RED, claim("[C:BULL1.2] priced in", "x"))
    assert problems(on_target, role=RED, phase=C, target=BULL) == ()
    # the target binds the red team only: a side's final may answer either label it sees
    final = turn(BEAR, claim("[C:BULL1.1] [C:RED.1] wrong", "x"))
    assert problems(final, role=BEAR, phase=F, visible=(*SHOWN, "RED.1"), target=BULL) == ()
