"""Stage 35 Task 4: labels, references, the citation discount and the balance (plan D3, D5).
Every expected number below is worked out by hand from the rules in `scoring`'s docstring."""

import pytest
from debate_world import BEAR, BULL, RED, claim, default_entries, entry, turn

from atlas.agents.debate import scoring as sc
from atlas.core.types import DebatePhase, DebateRole

OP, R, C, F = DebatePhase.OPENING, DebatePhase.REBUTTAL, DebatePhase.CRITIQUE, DebatePhase.FINAL
W = 0.25


def test_labels() -> None:
    assert sc.claim_label(BULL, 1, 2) == "BULL1.2"
    assert sc.claim_label(BEAR, 12, 1) == "BEAR12.1"
    assert sc.claim_label(RED, 3, 4) == "RED.4"
    for bad in ((0, 1), (1, 0)):
        with pytest.raises(ValueError, match="1-based"):
            sc.claim_label(BULL, *bad)
    e = entry(2, R, turn(BEAR, claim("a", "x"), claim("b", "x")))
    assert sc.entry_labels(e) == ("BEAR2.1", "BEAR2.2")
    assert sc.reference_tag("RED.1") == "[C:RED.1]"


def test_references_are_parsed_in_order_once() -> None:
    text = (
        "[C:BEAR1.2] and [C:RED.1], again [C:BEAR1.2]; "
        "not [C:BULL0.1], [C:bear1.1], [E:x], [C:BULL1.01], [C:RED.0], [C: BULL1.1]"
    )
    assert sc.references(text) == ("BEAR1.2", "RED.1")
    t = turn(
        BULL,
        claim("[C:BEAR1.1] x"),
        claim("[C:BEAR1.1] [C:RED.2] y"),
        concessions=["[C:BEAR1.3] ok", "no tag"],
    )
    assert sc.turn_references(t) == ("BEAR1.1", "RED.2")
    assert sc.conceded_labels(t) == ("BEAR1.3",)


def test_sides() -> None:
    assert sc.label_side("BULL2.1") is BULL
    assert sc.label_side("BEAR1.1") is BEAR
    assert sc.label_side("RED.1") is RED
    assert sc.opponent(BULL) is BEAR and sc.opponent(BEAR) is BULL
    with pytest.raises(ValueError, match=r"^the red team has no opponent side$"):
        sc.opponent(RED)
    assert sc.label_round("BULL12.3") == 12
    assert sc.label_round("RED.2") is None


def test_the_citation_discount() -> None:
    cited, uncited = claim("a", "x", strength=0.8), claim("b", strength=0.8)
    assert sc.is_cited(cited) and not sc.is_cited(uncited)
    assert sc.effective_strength(cited, W) == 0.8
    assert sc.effective_strength(uncited, W) == pytest.approx(0.2)
    assert sc.effective_strength(uncited, 0.0) == 0.0


def test_the_default_debate_scores_by_hand() -> None:
    # BULL1.1 is contested by RED.1; BEAR1.1 by BULL2.1; BULL2.1 and BEAR2.1 stand; the finals
    # stand too but score no point (A4): bull 1 (BULL2.1), bear 1 (BEAR2.1) -> balance 0.
    score = sc.score_entries(default_entries(), W, red_team_target=BULL)
    status = {c.label: (c.cited, c.contested_by, c.counts) for c in score.claims}
    assert [c.label for c in score.claims] == [
        "BULL1.1",
        "BEAR1.1",
        "BULL2.1",
        "BEAR2.1",
        "RED.1",
        "BULL3.1",
        "BEAR3.1",
    ]
    assert status["BULL1.1"] == (True, ("RED.1",), False)
    assert status["BEAR1.1"] == (True, ("BULL2.1",), False)
    assert status["BULL2.1"] == (True, (), True)
    assert status["BEAR2.1"] == (True, (), True)
    assert status["RED.1"] == (True, (), False)  # the red team scores for nobody
    assert status["BULL3.1"] == (True, (), False)  # a final scores no point
    assert status["BEAR3.1"] == (True, (), False)
    assert (score.bull_points, score.bear_points, score.balance) == (1, 1, 0.0)


def test_a_concession_beats_a_contest() -> None:
    entries = (
        entry(1, OP, turn(BULL, claim("cheap", "x"))),
        entry(1, OP, turn(BEAR, claim("slowing", "y"))),
        entry(2, R, turn(BULL, claim("[C:BEAR1.1] one quarter only", "x"))),
        entry(
            2,
            R,
            turn(BEAR, claim("[C:BULL1.1] not cheap", "y"), concessions=["[C:BULL1.1] fair"]),
        ),
    )
    score = sc.score_entries(entries, W, red_team_target=None)
    bull11 = next(c for c in score.claims if c.label == "BULL1.1")
    assert bull11.contested_by == ("BEAR2.1",) and bull11.conceded and bull11.counts
    # bull: BULL1.1 (conceded), BULL2.1 -> 2; bear: BEAR1.1 contested, BEAR2.1 stands -> 1
    assert (score.bull_points, score.bear_points) == (2, 1)
    assert score.balance == pytest.approx(1 / 3)


def test_a_red_team_attack_is_lifted_by_no_concession() -> None:
    base = (
        entry(1, OP, turn(BULL, claim("cheap", "x"))),
        entry(1, OP, turn(BEAR, claim("slowing", "y"))),
        entry(2, C, turn(RED, claim("[C:BULL1.1] priced in", "x"))),
    )
    assert sc.score_entries(base, W, red_team_target=BULL).bull_points == 0
    # neither the bull conceding its own claim nor the bear conceding it lifts the attack (A2)
    own = (*base, entry(2, F, turn(BULL, concessions=["[C:BULL1.1] maybe"])))
    assert sc.score_entries(own, W, red_team_target=BULL).bull_points == 0
    other = (*base, entry(2, F, turn(BULL)), entry(2, F, turn(BEAR, concessions=["[C:BULL1.1]"])))
    scored = sc.score_entries(other, W, red_team_target=BULL)
    assert scored.claims[0].conceded and scored.claims[0].attacked
    assert scored.bull_points == 0


def test_only_later_rounds_contest_or_concede() -> None:
    # Rounds are simultaneous (both sides see only earlier rounds), so a reference or a
    # concession within the same round never counts: neither side gets the last word.
    entries = (
        entry(1, OP, turn(BULL, claim("[C:BULL1.1] self", "x"))),
        entry(1, OP, turn(BEAR, claim("[C:BULL1.1] same round", "y"))),
        entry(2, R, turn(BULL, claim("b", "x"))),
        entry(
            2,
            R,
            turn(BEAR, claim("[C:BULL2.1] same round again", "y"), concessions=["[C:BULL1.1]"]),
        ),
        entry(3, F, turn(BULL, claim("final", "x"))),
        entry(3, F, turn(BEAR, claim("[C:BULL3.1] last word", "y"))),
    )
    score = sc.score_entries(entries, W, red_team_target=None)
    by_label = {c.label: c for c in score.claims}
    assert by_label["BULL1.1"].contested_by == ()  # own and same-round references
    assert by_label["BULL1.1"].conceded  # BEAR's round-2 concession is a later round
    assert by_label["BULL2.1"].contested_by == ()
    assert by_label["BULL3.1"].contested_by == ()
    assert (score.bull_points, score.bear_points) == (2, 2)  # the finals score no point


def test_an_earlier_claim_cannot_contest_a_later_one() -> None:
    entries = (
        entry(1, OP, turn(BULL, claim("[C:BEAR2.1] pre-emptive", "x"))),
        entry(1, OP, turn(BEAR)),
        entry(2, R, turn(BULL)),
        entry(2, R, turn(BEAR, claim("late", "y"))),
    )
    assert sc.score_entries(entries, W, red_team_target=None).bear_points == 1


def test_an_uncited_claim_neither_scores_nor_contests() -> None:
    entries = (
        entry(1, OP, turn(BULL, claim("cheap", "x"))),
        entry(1, OP, turn(BEAR, claim("slowing", "y"))),
        entry(2, R, turn(BULL, claim("[C:BEAR1.1] says who", strength=1.0))),
        entry(2, R, turn(BEAR, claim("[C:BULL1.1] not cheap", "y"))),
    )
    score = sc.score_entries(entries, W, red_team_target=None)
    by_label = {c.label: c for c in score.claims}
    assert by_label["BEAR1.1"].contested_by == ()  # the uncited rebuttal does not contest
    assert by_label["BULL1.1"].contested_by == ("BEAR2.1",)
    assert not by_label["BULL2.1"].counts
    assert by_label["BULL2.1"].effective_strength == pytest.approx(0.25)
    assert (score.bull_points, score.bear_points) == (0, 2)
    assert score.balance == -1.0


def test_uncited_claims_never_count_but_keep_a_discounted_weight() -> None:
    entries = (
        entry(1, OP, turn(BULL, claim("a", strength=0.8), claim("b", "x", strength=0.4))),
        entry(1, OP, turn(BEAR, claim("c", strength=0.9))),
    )
    score = sc.score_entries(entries, W, red_team_target=None)
    assert (score.bull_points, score.bear_points) == (1, 0)
    assert score.balance == 1.0
    assert score.strength(BULL) == pytest.approx(0.8 * W + 0.4)
    assert score.strength(BEAR) == pytest.approx(0.9 * W)
    assert score.strength(RED) == 0.0


def test_the_same_claim_twice_is_one_point() -> None:
    entries = (
        entry(1, OP, turn(BULL, claim("Margins  RISE", "x"), claim("margins rise", "y"))),
        entry(1, OP, turn(BEAR)),
        entry(2, R, turn(BULL, claim("[C:BEAR1.1] margins rise ", "x"))),
        entry(2, R, turn(BEAR)),
    )
    assert sc.score_entries(entries, W, red_team_target=None).bull_points == 1


def test_no_entries_score_zero() -> None:
    score = sc.score_entries((), W, red_team_target=None)
    assert (score.claims, score.bull_points, score.bear_points, score.balance) == ((), 0, 0, 0.0)


def test_winning_side_and_its_tie_break() -> None:
    lead = (entry(1, OP, turn(BULL, claim("a", "x"))), entry(1, OP, turn(BEAR)))
    assert sc.winning_side(sc.score_entries(lead, W, red_team_target=None)) is BULL
    behind = (entry(1, OP, turn(BULL)), entry(1, OP, turn(BEAR, claim("a", "x"))))
    assert sc.winning_side(sc.score_entries(behind, W, red_team_target=None)) is BEAR
    level = (
        entry(1, OP, turn(BULL, claim("a", "x", strength=0.3))),
        entry(1, OP, turn(BEAR, claim("b", "x", strength=0.6))),
    )
    assert sc.winning_side(sc.score_entries(level, W, red_team_target=None)) is BEAR
    level_bull = (
        entry(1, OP, turn(BULL, claim("a", "x", strength=0.6))),
        entry(1, OP, turn(BEAR, claim("b", "x", strength=0.3))),
    )
    assert sc.winning_side(sc.score_entries(level_bull, W, red_team_target=None)) is BULL
    even = (entry(1, OP, turn(BULL, claim("a", "x"))), entry(1, OP, turn(BEAR, claim("b", "y"))))
    assert sc.winning_side(sc.score_entries(even, W, red_team_target=None)) is None
    assert sc.winning_side(sc.score_entries((), W, red_team_target=None)) is None


def test_key_points_are_the_strongest_by_effective_strength() -> None:
    e = entry(
        1,
        OP,
        turn(
            BULL,
            claim("a", "x", strength=0.5),
            claim("b", strength=0.9),
            claim("c", "x", strength=0.6),
            claim("d", "x", strength=0.5),
        ),
    )
    # effective: a 0.5, b 0.225, c 0.6, d 0.5 -> top 2: c, then a (earlier of the 0.5 ties)
    assert sc.key_points(e, 2, W) == ("BULL1.1", "BULL1.3")
    assert sc.key_points(e, 1, W) == ("BULL1.3",)
    assert sc.key_points(e, 10, W) == ("BULL1.1", "BULL1.2", "BULL1.3", "BULL1.4")
    assert sc.key_points(entry(1, OP, turn(BULL)), 2, W) == ()


def test_concedes_all() -> None:
    t = turn(BEAR, concessions=["[C:BULL1.1] yes", "[C:BULL1.3] and [C:BULL1.4]"])
    assert sc.concedes_all(t, ("BULL1.1", "BULL1.4"))
    assert not sc.concedes_all(t, ("BULL1.1", "BULL1.2"))
    assert not sc.concedes_all(t, ())


def test_converged_needs_both_sides() -> None:
    prev = (
        entry(1, OP, turn(BULL, claim("a", "x", strength=0.9), claim("b", "x", strength=0.1))),
        entry(1, OP, turn(BEAR, claim("c", "y", strength=0.7))),
    )
    both = (
        entry(2, R, turn(BULL, concessions=["[C:BEAR1.1] ok"])),
        entry(2, R, turn(BEAR, concessions=["[C:BULL1.1] ok", "[C:BULL1.2] ok"])),
    )
    bear_one = entry(2, R, turn(BEAR, concessions=["[C:BULL1.1] ok"]))
    assert sc.converged(prev, both, 2, W)
    assert sc.converged(prev, (both[0], bear_one), 1, W)
    assert not sc.converged(prev, (both[0], bear_one), 2, W)
    assert not sc.converged(prev, (entry(2, R, turn(BULL)), both[1]), 2, W)
    # a side with no claims has no key points to concede: no early stop
    empty = (prev[0], entry(1, OP, turn(BEAR)))
    assert not sc.converged(empty, both, 2, W)


def test_converged_ranks_each_sides_key_points_with_the_discount() -> None:
    # Mutation (Task 13): each side's key points are its own `k` strongest claims by effective
    # strength. An uncited claim, however strong, is discounted below the cited ones, and a
    # claim outside the top `k` need not be conceded.
    prev = (
        entry(
            1,
            OP,
            turn(
                BULL,
                claim("a", "x", strength=0.9),
                claim("b", "x", strength=0.5),
                claim("c", strength=0.95),  # uncited: 0.2375
            ),
        ),
        entry(
            1,
            OP,
            turn(
                BEAR,
                claim("d", "y", strength=0.8),
                claim("e", "y", strength=0.6),
                claim("f", strength=1.0),  # uncited: 0.25
                claim("g", "y", strength=0.1),
            ),
        ),
    )
    now = (
        entry(2, R, turn(BULL, concessions=["[C:BEAR1.1] ok", "[C:BEAR1.2] ok"])),
        entry(2, R, turn(BEAR, concessions=["[C:BULL1.1] ok", "[C:BULL1.2] ok"])),
    )
    assert sc.key_points(prev[0], 2, W) == ("BULL1.1", "BULL1.2")
    assert sc.key_points(prev[1], 2, W) == ("BEAR1.1", "BEAR1.2")
    assert sc.converged(prev, now, 2, W)
    # without the discount the uncited claims would be key points nobody conceded
    assert not sc.converged(prev, now, 2, 1.0)
    # with every claim a key point, neither side conceded enough
    assert not sc.converged(prev, now, 4, W)


def test_every_scored_claim_in_full() -> None:
    # Mutation (Task 13): the whole `ScoredClaim` of each claim, the red team's included (it
    # is never conceded); a concession in the same round acts on nothing (plan D12), so the
    # bear's final still contests BULL2.1.
    op, r, c, f = DebatePhase.OPENING, DebatePhase.REBUTTAL, DebatePhase.CRITIQUE, DebatePhase.FINAL
    cheap, margins = claim("Cheap.", "x", strength=0.7), claim("Margins expand.", "x", strength=0.6)
    red = claim("[C:BULL1.1] Priced in.", "z", strength=0.4)
    entries = (
        entry(1, op, turn(BULL, cheap)),
        entry(1, op, turn(BEAR, claim("Thin.", "y"))),
        entry(2, r, turn(BULL, margins)),
        entry(2, r, turn(BEAR, claim("[C:BULL1.1] No.", "y"), concessions=["[C:BULL2.1] ok"])),
        entry(3, c, turn(RED, red)),
        entry(3, f, turn(BULL, claim("[C:RED.1] No.", "x"))),
        entry(3, f, turn(BEAR, claim("[C:BULL2.1] Margins peak.", "y"))),
    )
    s = sc.score_entries(entries, W, red_team_target=BULL)
    assert [x.label for x in s.claims] == [
        "BULL1.1",
        "BEAR1.1",
        "BULL2.1",
        "BEAR2.1",
        "RED.1",
        "BULL3.1",
        "BEAR3.1",
    ]
    assert s.claims[0] == sc.ScoredClaim(
        "BULL1.1", BULL, 1, op, cheap, True, 0.7, ("BEAR2.1", "RED.1"), False
    )
    assert s.claims[2] == sc.ScoredClaim(
        "BULL2.1", BULL, 2, r, margins, True, 0.6, ("BEAR3.1",), False
    )
    assert s.claims[4] == sc.ScoredClaim("RED.1", RED, 3, c, red, True, 0.4, (), False)
    assert (s.bull_points, s.bear_points) == (0, 2)


def test_a_red_team_attack_stands_even_on_a_conceded_claim() -> None:
    # Audit A2: a concession lifts only the conceding side's own contest; the red team tests
    # the consensus, so its attack on a claim both sides accept still stands.
    entries = (
        entry(1, OP, turn(BULL, claim("cheap", "x"), claim("growing", "x"))),
        entry(1, OP, turn(BEAR, claim("slowing", "y"))),
        entry(2, R, turn(BULL, claim("b", "x"))),
        entry(
            2,
            R,
            turn(
                BEAR,
                claim("[C:BULL1.2] not growing", "y"),
                concessions=["[C:BULL1.1] fair", "[C:BULL1.2] fair"],
            ),
        ),
        entry(3, C, turn(RED, claim("[C:BULL1.1] priced in", "x"))),
        entry(3, F, turn(BULL, claim("f", "x"))),
        entry(3, F, turn(BEAR, claim("g", "y"))),
    )
    score = sc.score_entries(entries, W, red_team_target=BULL)
    by = {c.label: c for c in score.claims}
    assert by["BULL1.1"].conceded and by["BULL1.1"].contested_by == ("RED.1",)
    assert by["BULL1.1"].attacked and not by["BULL1.1"].disputed and not by["BULL1.1"].counts
    assert by["BULL1.2"].conceded and by["BULL1.2"].contested_by == ("BEAR2.1",)
    assert not by["BULL1.2"].attacked and not by["BULL1.2"].disputed and by["BULL1.2"].counts
    # bull: BULL1.2, BULL2.1 -> 2; bear: BEAR1.1, BEAR2.1 -> 2 (finals score nothing)
    assert (score.bull_points, score.bear_points, score.balance) == (2, 2, 0.0)


def test_final_statements_score_no_points_but_their_contests_do() -> None:
    # Audit A4: nothing comes after a final, so none of its claims could be contested.
    entries = (
        entry(1, OP, turn(BULL, claim("cheap", "x"))),
        entry(1, OP, turn(BEAR, claim("slowing", "y"))),
        entry(2, C, turn(RED, claim("[C:BEAR1.1] one quarter", "x"))),
        entry(2, F, turn(BULL, claim("[C:BEAR1.1] noise", "x"), claim("buybacks", "x"))),
        entry(2, F, turn(BEAR, claim("dear", "y"))),
    )
    score = sc.score_entries(entries, W, red_team_target=BEAR)
    by = {c.label: c for c in score.claims}
    assert by["BEAR1.1"].contested_by == ("RED.1", "BULL2.1") and not by["BEAR1.1"].counts
    for label in ("BULL2.1", "BULL2.2", "BEAR2.1"):
        assert by[label].phase is F and by[label].cited and by[label].contested_by == ()
        assert not by[label].counts
    assert (score.bull_points, score.bear_points, score.balance) == (1, 0, 1.0)


def test_the_red_team_contests_only_the_side_it_attacks() -> None:
    # Audit A3: a red-team reference to the side it does not attack contests nothing.
    entries = (
        entry(1, OP, turn(BULL, claim("cheap", "x"))),
        entry(1, OP, turn(BEAR, claim("slowing", "y"))),
        entry(2, C, turn(RED, claim("[C:BULL1.1] [C:BEAR1.1] both wrong", "x"))),
    )

    def contested(target: DebateRole | None) -> dict[str, tuple[str, ...]]:
        score = sc.score_entries(entries, W, red_team_target=target)
        return {c.label: c.contested_by for c in score.claims if c.speaker is not RED}

    assert contested(BULL) == {"BULL1.1": ("RED.1",), "BEAR1.1": ()}
    assert contested(BEAR) == {"BULL1.1": (), "BEAR1.1": ("RED.1",)}
    assert contested(None) == {"BULL1.1": ("RED.1",), "BEAR1.1": ("RED.1",)}
    with pytest.raises(ValueError, match=r"^red_team_target must be BULL, BEAR or None \(both\)$"):
        sc.score_entries(entries, W, red_team_target=RED)


def test_a_claim_contested_in_one_copy_is_contested_in_all() -> None:
    # Audit A5: a side's points are its distinct claims, so a claim repeated word for word is
    # one claim: an attack or a dispute of one copy holds against the repeat, and a concession
    # of one copy lifts the other side's dispute of every copy.
    attacked = (
        entry(1, OP, turn(BULL, claim("Cheap.", "x"))),
        entry(1, OP, turn(BEAR, claim("Thin.", "y"))),
        entry(2, R, turn(BULL, claim("cheap. ", "x"))),
        entry(2, R, turn(BEAR, claim("Thin.", "y"))),
        entry(3, C, turn(RED, claim("[C:BULL1.1] Crowded.", "x"))),
    )
    score = sc.score_entries(attacked, W, red_team_target=BULL)
    by = {c.label: c for c in score.claims}
    assert by["BULL2.1"].counts and not by["BULL2.1"].attacked  # the copy on its own
    assert (score.bull_points, score.bear_points) == (0, 1)
    disputed = (
        entry(1, OP, turn(BULL, claim("Cheap.", "x"))),
        entry(1, OP, turn(BEAR, claim("Thin.", "y"))),
        entry(2, R, turn(BULL, claim("Cheap.", "x"))),
        entry(2, R, turn(BEAR, claim("[C:BULL1.1] Not cheap.", "y"))),
    )
    assert sc.score_entries(disputed, W, red_team_target=None).bull_points == 0
    conceded = (
        *disputed,
        entry(3, C, turn(RED, claim("[C:BEAR2.1] Weak.", "x"))),
        entry(3, F, turn(BULL, claim("f", "x"))),
        entry(3, F, turn(BEAR, claim("g", "y"), concessions=["[C:BULL2.1] Fair."])),
    )
    assert sc.score_entries(conceded, W, red_team_target=BEAR).bull_points == 1
