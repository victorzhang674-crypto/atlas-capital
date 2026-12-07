"""Debate scoring (Stage 35): claim labels, references, the citation discount and the balance.

**Labels.** Every claim of a transcript has a label from its place: `BULL<round>.<n>`,
`BEAR<round>.<n>` (n 1-based within the turn) or `RED.<n>` (the one red-team critique). A
claim *contests* another by writing its tag `[C:<label>]` in its text; a concession names the
claim it concedes the same way.

**Citation discount.** A claim is *cited* when it keeps at least one evidence id after the
debate's validation (unknown ids are removed, `atlas.agents.debate.turns`). An uncited claim
weighs `strength * uncited_weight` (`agents.debate.uncited_weight`), never counts toward the
balance and contests nothing.

**Low-quality inputs** (Phase 4 checkpoint, Codex audit A8). `weak_ids` are the evidence ids of
inputs that failed their checks after the repair turn (`evidence.discounted_ids`). A claim whose
ids are all weak is scored as uncited: discounted, no point, contests nothing. A claim that also
cites a passed input stays cited. With no weak ids the scoring is exactly as before.

**Rounds are simultaneous.** Both sides of a round see only the rounds before it, so only a
claim or a concession of a *later round* acts on a claim; within a round neither side has the
last word (the bear speaks second in every round, and its final would otherwise stand
unanswerable while the bull's could be contested).

**Contests.** A side's claim is *contested* when a cited claim of a later round references it:

- one of the **other side's**, unless the other side also conceded the claim in a later round
  (a concession lifts the conceding side's own contest: it cannot both accept and dispute a
  point);
- one of the **red team's**, when the red team attacks that side (`red_team_target` is that side
  or `None`, both). The red team's attack stands even on a claim the other side conceded: a
  point both sides accept is exactly the consensus the red team is there to test (hidden
  assumptions, what is priced in, crowding). A red-team reference to the side it does not
  attack contests nothing (its turn check also refuses it).

**Points and balance.** A side's points are its distinct (same text, ignoring case, spacing and
reference tags) cited claims of the openings and rebuttals that are not contested. A claim
repeated word for word is one claim: the red team's attack on any copy, or the other side's
contest of any copy, holds against them all, and the other side's concession of any copy lifts
its contests of them all (else a side could escape a contest by repeating itself). A final
statement's claims are answers: they contest and concede, but score no point, because nothing
comes after them, so none of them could have been contested ("uncontested" means it stood up to
a later turn). `debate_balance = (bull - bear) / (bull + bear)`, 0 when both are 0.
"""

import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass

from atlas.agents.debate.evidence import discounted_ids
from atlas.core.types import (
    Claim,
    DebateEntry,
    DebatePhase,
    DebateRole,
    DebateTranscript,
    DebateTurn,
    debate_balance,
)

REFERENCE_RE = re.compile(r"\[C:((?:BULL|BEAR)[1-9][0-9]*\.[1-9][0-9]*|RED\.[1-9][0-9]*)\]")
"""A reference to a claim, `[C:<label>]`."""

_LABEL_ROUND = re.compile(r"^(?:BULL|BEAR)([1-9][0-9]*)\.")
_SPACES = re.compile(r"\s+")


def claim_label(speaker: DebateRole, round_: int, index: int) -> str:
    """The label of claim `index` (1-based) of `speaker`'s turn in round `round_`."""
    if round_ < 1 or index < 1:
        raise ValueError(f"round and index are 1-based, got {round_} and {index}")
    if speaker is DebateRole.RED_TEAM:
        return f"RED.{index}"
    return f"{speaker.value}{round_}.{index}"


def reference_tag(label: str) -> str:
    """The text that references the claim `label`: `[C:<label>]`."""
    return f"[C:{label}]"


def references(text: str) -> tuple[str, ...]:
    """The labels `text` references, first-seen order, each once."""
    return tuple(dict.fromkeys(REFERENCE_RE.findall(text)))


def turn_references(turn: DebateTurn) -> tuple[str, ...]:
    """The labels a turn's claims reference (not its concessions), each once."""
    return tuple(dict.fromkeys(ref for c in turn.claims for ref in references(c.text)))


def conceded_labels(turn: DebateTurn) -> tuple[str, ...]:
    """The labels a turn's concessions name, each once."""
    return tuple(dict.fromkeys(ref for c in turn.concessions for ref in references(c)))


def label_side(label: str) -> DebateRole:
    """Whose claim `label` is."""
    if label.startswith("RED."):
        return DebateRole.RED_TEAM
    return DebateRole.BULL if label.startswith("BULL") else DebateRole.BEAR


def label_round(label: str) -> int | None:
    """The round of a bull or bear label (`None` for the red team's, which carry none)."""
    match = _LABEL_ROUND.match(label)
    return None if match is None else int(match.group(1))


def opponent(side: DebateRole) -> DebateRole:
    """The other side of a debater (`ValueError` for the red team, which takes no side)."""
    if side is DebateRole.RED_TEAM:
        raise ValueError("the red team has no opponent side")
    return DebateRole.BEAR if side is DebateRole.BULL else DebateRole.BULL


def entry_labels(entry: DebateEntry) -> tuple[str, ...]:
    """The labels of an entry's claims, in order."""
    return tuple(
        claim_label(entry.turn.speaker, entry.round, i)
        for i in range(1, len(entry.turn.claims) + 1)
    )


_NONE: frozenset[str] = frozenset()


def is_cited(claim: Claim, weak_ids: Collection[str] = _NONE) -> bool:
    """Whether `claim` cites at least one evidence id that is not in `weak_ids` (module
    docstring)."""
    return any(i not in weak_ids for i in claim.evidence_ids)


def effective_strength(
    claim: Claim, uncited_weight: float, weak_ids: Collection[str] = _NONE
) -> float:
    """`claim.strength` (in [0, 1]), times `uncited_weight` when the claim is uncited (or
    cites only `weak_ids`)."""
    return claim.strength if is_cited(claim, weak_ids) else claim.strength * uncited_weight


def transcript_discounted_ids(transcript: DebateTranscript) -> frozenset[str]:
    """The weak ids of a stored transcript: its evidence items of its `discounted_inputs`."""
    return discounted_ids(transcript.evidence, transcript.discounted_inputs)


def _normalised(text: str) -> str:
    return _SPACES.sub(" ", REFERENCE_RE.sub(" ", text)).strip().casefold()


@dataclass(frozen=True)
class ScoredClaim:
    """One claim with its label, phase and how it scored: `cited`, its `effective_strength`,
    the labels of the later-round cited claims that contest it (`contested_by`: the other
    side's, and the red team's when it attacks this side) and whether the other side
    `conceded` it in a later round."""

    label: str
    speaker: DebateRole
    round: int
    phase: DebatePhase
    claim: Claim
    cited: bool
    effective_strength: float
    contested_by: tuple[str, ...]
    conceded: bool

    @property
    def attacked(self) -> bool:
        """Whether the red team contests the claim (a concession does not lift it)."""
        return any(label_side(by) is DebateRole.RED_TEAM for by in self.contested_by)

    @property
    def disputed(self) -> bool:
        """Whether the other side contests the claim and did not concede it."""
        return not self.conceded and any(
            label_side(by) is not DebateRole.RED_TEAM for by in self.contested_by
        )

    @property
    def counts(self) -> bool:
        """Whether this claim, on its own, is a point for its side: a cited bull or bear claim
        of an opening or a rebuttal that neither the red team contests nor the other side
        disputes. A side's points group the copies of one claim (module docstring)."""
        return (
            self.speaker is not DebateRole.RED_TEAM
            and self.phase is not DebatePhase.FINAL
            and self.cited
            and not self.attacked
            and not self.disputed
        )


@dataclass(frozen=True)
class DebateScore:
    """The scored claims of a transcript, in transcript order, and each side's points."""

    claims: tuple[ScoredClaim, ...]
    bull_points: int
    bear_points: int

    @property
    def balance(self) -> float:
        """`debate_balance(bull_points, bear_points)`, in [-1, 1]."""
        return debate_balance(self.bull_points, self.bear_points)

    def strength(self, side: DebateRole) -> float:
        """The summed effective strength of `side`'s claims."""
        return sum(c.effective_strength for c in self.claims if c.speaker is side)


def score_entries(
    entries: Sequence[DebateEntry],
    uncited_weight: float,
    *,
    red_team_target: DebateRole | None,
    weak_ids: Collection[str] = _NONE,
) -> DebateScore:
    """Score a transcript's entries (module docstring); `red_team_target` is the side the red
    team attacked (`None`: both; the transcript's `red_team_target`); `weak_ids` the ids of
    low-quality inputs (none by default; a stored transcript's: `transcript_discounted_ids`)."""
    if red_team_target is DebateRole.RED_TEAM:
        raise ValueError("red_team_target must be BULL, BEAR or None (both)")
    labelled = [
        (entry.round, entry.phase, label, entry.turn.speaker, claim)
        for entry in entries
        for label, claim in zip(entry_labels(entry), entry.turn.claims, strict=True)
    ]
    scored: list[ScoredClaim] = []
    for rnd, phase, label, speaker, claim in labelled:
        contested: tuple[str, ...] = ()
        conceded = False
        if speaker is not DebateRole.RED_TEAM:
            rival = opponent(speaker)
            attackable = red_team_target in (None, speaker)
            contested = tuple(
                later_label
                for later_round, _, later_label, later_speaker, later_claim in labelled
                if later_round > rnd
                and (
                    later_speaker is rival or (later_speaker is DebateRole.RED_TEAM and attackable)
                )
                and is_cited(later_claim, weak_ids)
                and label in references(later_claim.text)
            )
            conceded = any(
                entry.round > rnd
                and entry.turn.speaker is rival
                and label in conceded_labels(entry.turn)
                for entry in entries
            )
        scored.append(
            ScoredClaim(
                label=label,
                speaker=speaker,
                round=rnd,
                phase=phase,
                claim=claim,
                cited=is_cited(claim, weak_ids),
                effective_strength=effective_strength(claim, uncited_weight, weak_ids),
                contested_by=contested,
                conceded=conceded,
            )
        )
    copies: dict[tuple[DebateRole, str], list[ScoredClaim]] = {}
    for item in scored:
        if item.speaker is not DebateRole.RED_TEAM:
            copies.setdefault((item.speaker, _normalised(item.claim.text)), []).append(item)
    points = {DebateRole.BULL: 0, DebateRole.BEAR: 0}
    for (side, _), group in copies.items():
        if _point(group):
            points[side] += 1
    return DebateScore(
        claims=tuple(scored),
        bull_points=points[DebateRole.BULL],
        bear_points=points[DebateRole.BEAR],
    )


def _point(copies: Sequence[ScoredClaim]) -> bool:
    """Whether the copies of one claim make a point (module docstring): one of them is a cited
    opening or rebuttal claim, no copy is attacked by the red team, and the other side
    contests no copy or conceded one."""
    if not any(c.cited and c.phase is not DebatePhase.FINAL for c in copies):
        return False
    if any(c.attacked for c in copies):
        return False
    conceded = any(c.conceded for c in copies)
    rival = any(label_side(by) is not DebateRole.RED_TEAM for c in copies for by in c.contested_by)
    return conceded or not rival


def winning_side(score: DebateScore) -> DebateRole | None:
    """The side ahead: the sign of the balance; level → the larger summed effective strength;
    still level → `None` (the red team attacks both)."""
    if score.bull_points != score.bear_points:
        return DebateRole.BULL if score.bull_points > score.bear_points else DebateRole.BEAR
    bull, bear = score.strength(DebateRole.BULL), score.strength(DebateRole.BEAR)
    if bull == bear:
        return None
    return DebateRole.BULL if bull > bear else DebateRole.BEAR


def key_points(
    entry: DebateEntry, k: int, uncited_weight: float, weak_ids: Collection[str] = _NONE
) -> tuple[str, ...]:
    """The labels of an entry's `k` strongest claims by effective strength (earlier first on
    ties), in label order."""
    labels = entry_labels(entry)
    ranked = sorted(
        range(len(labels)),
        key=lambda i: -effective_strength(entry.turn.claims[i], uncited_weight, weak_ids),
    )
    return tuple(labels[i] for i in sorted(ranked[:k]))


def concedes_all(turn: DebateTurn, labels: Collection[str]) -> bool:
    """Whether `turn` concedes every one of `labels` (`False` when there are none)."""
    return bool(labels) and set(labels) <= set(conceded_labels(turn))


def converged(
    previous: tuple[DebateEntry, DebateEntry],
    current: tuple[DebateEntry, DebateEntry],
    k: int,
    uncited_weight: float,
    weak_ids: Collection[str] = _NONE,
) -> bool:
    """Early stop (plan D5): in `current` (bull, bear) each side concedes every key point of
    the other side's turn in `previous` (bull, bear). A side with no claims has no key points,
    so it never converges."""
    (bull_before, bear_before), (bull_now, bear_now) = previous, current
    return concedes_all(
        bull_now.turn, key_points(bear_before, k, uncited_weight, weak_ids)
    ) and concedes_all(bear_now.turn, key_points(bull_before, k, uncited_weight, weak_ids))


__all__ = [
    "REFERENCE_RE",
    "DebateScore",
    "ScoredClaim",
    "claim_label",
    "conceded_labels",
    "concedes_all",
    "converged",
    "effective_strength",
    "entry_labels",
    "is_cited",
    "key_points",
    "label_round",
    "label_side",
    "opponent",
    "reference_tag",
    "references",
    "score_entries",
    "transcript_discounted_ids",
    "turn_references",
    "winning_side",
]
