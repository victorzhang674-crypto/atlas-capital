"""Debate turn checks (Stage 35, plan D4).

`turn_problems` lists what is wrong with a debater's turn beyond its citations (which
`BaseAgent`'s citation check covers): each problem is one sentence the model gets in the repair
turn; problems left after it make the turn `low_quality`. `validate_turn` then makes the turn
the transcript keeps, deterministically: the debater's own role as speaker, at most
`max_claims` claims (the strongest, in their order), and only evidence ids the debate showed
(the others are returned as dropped; a claim left with none is uncited and discounted).
"""

from collections.abc import Collection

from atlas.agents.debate.scoring import conceded_labels, label_side, references, turn_references
from atlas.core.types import DebatePhase, DebateRole, DebateTurn


def turn_problems(
    turn: DebateTurn,
    *,
    role: DebateRole,
    phase: DebatePhase,
    visible: Collection[str],
    max_claims: int,
    target: DebateRole | None = None,
) -> tuple[str, ...]:
    """The problems of `role`'s `turn` in `phase`, `visible` being the claim labels shown in
    the transcript so far (the rounds before this one; empty for an opening) and `target` the
    side the red team attacks (`None`: both; read for the red team only, which may contest
    only that side's claims). Every turn makes at least one claim: Stage 26's citation check
    refuses an output that cites nothing, so a turn that only concedes still argues one
    point."""
    problems: list[str] = []
    if turn.speaker is not role:
        problems.append(f"speaker must be {role.value}, not {turn.speaker.value}.")
    if len(turn.claims) > max_claims:
        problems.append(
            f"Make at most {max_claims} claims (you made {len(turn.claims)}): keep the strongest."
        )
    if not turn.claims:
        problems.append("Make at least one claim.")
    if role is DebateRole.RED_TEAM and turn.concessions:
        problems.append("The red team concedes nothing: leave concessions empty.")
    named = (*turn_references(turn), *conceded_labels(turn))
    if phase is DebatePhase.OPENING and (named or turn.concessions):
        problems.append(
            "An opening statement sees no other turn: no concessions and no [C:...] references."
        )
        return tuple(problems)
    for label in dict.fromkeys(named):
        if label not in visible:
            problems.append(f"[C:{label}] names no claim shown in the transcript.")
        elif label_side(label) is role:
            problems.append(
                f"[C:{label}] is your own claim: reference only the other side's claims."
            )
        elif role is DebateRole.RED_TEAM and target is not None and label_side(label) is not target:
            problems.append(
                f"[C:{label}] is not the {target.value.lower()}'s claim: attack only the side "
                f"that is ahead, the {target.value.lower()}."
            )
    for i, concession in enumerate(turn.concessions, start=1):
        if not references(concession):
            problems.append(
                f"Concession {i} must name the claim it concedes with its tag [C:<label>]."
            )
    return tuple(problems)


def validate_turn(
    turn: DebateTurn, *, role: DebateRole, known_ids: Collection[str], max_claims: int
) -> tuple[DebateTurn, tuple[str, ...]]:
    """The turn the transcript keeps (module docstring) and the evidence ids dropped from its
    claims because the debate never showed them (first-seen order, each once)."""
    order = sorted(range(len(turn.claims)), key=lambda i: -turn.claims[i].strength)
    kept = sorted(order[:max_claims])
    dropped: dict[str, None] = {}
    claims = []
    for i in kept:
        claim = turn.claims[i]
        ids = tuple(e for e in claim.evidence_ids if e in known_ids)
        dropped.update(dict.fromkeys(e for e in claim.evidence_ids if e not in known_ids))
        claims.append(
            claim if ids == claim.evidence_ids else claim.model_copy(update={"evidence_ids": ids})
        )
    return turn.model_copy(update={"speaker": role, "claims": tuple(claims)}), tuple(dropped)


__all__ = ["turn_problems", "validate_turn"]
