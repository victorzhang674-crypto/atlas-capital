"""Debate transcripts as text (Stage 35, plan D7).

`prompt_transcript` is what the debaters read: every turn shown to them with its claim labels,
strengths and citations (a claim citing only low-quality inputs is marked as discounted).
`render_transcript` is the Markdown a report shows: the score and the discounted inputs, then each
turn with its labels, strengths, citations (an uncited claim, or one citing only low-quality
inputs, is marked as discounted), concessions, questions and the evidence ids the validation
removed.
"""

from collections.abc import Collection, Sequence

from atlas.agents.debate.scoring import entry_labels, is_cited, transcript_discounted_ids
from atlas.core.types import DebateEntry, DebateRole, DebateTranscript

NO_TURNS = "(no turns yet)"
"""What `prompt_transcript` gives before the first turn."""


def _heading(entry: DebateEntry) -> str:
    return f"Round {entry.round}, {entry.turn.speaker.value} ({entry.phase.value.lower()})"


DISCOUNTED = "discounted: cites only low-quality inputs"
"""What `prompt_transcript` adds to a claim whose ids are all of low-quality inputs."""


def prompt_transcript(
    entries: Sequence[DebateEntry], weak_ids: Collection[str] = frozenset()
) -> str:
    """The turns as plain text with claim labels (`NO_TURNS` when there are none); a claim
    whose evidence ids are all in `weak_ids` is marked `DISCOUNTED`."""
    if not entries:
        return NO_TURNS
    lines: list[str] = []
    for entry in entries:
        lines.append(f"{_heading(entry)}:")
        for label, claim in zip(entry_labels(entry), entry.turn.claims, strict=True):
            cites = ", ".join(claim.evidence_ids) or "nothing"
            if claim.evidence_ids and not is_cited(claim, weak_ids):
                cites += f"; {DISCOUNTED}"
            lines.append(f"  {label} [strength {claim.strength}; cites {cites}]: {claim.text}")
        lines.extend(f"  Concedes: {c}" for c in entry.turn.concessions)
        lines.extend(f"  Asks: {q}" for q in entry.turn.questions_for_other_side)
    return "\n".join(lines)


_SPEAKERS = {DebateRole.BULL: "Bull", DebateRole.BEAR: "Bear", DebateRole.RED_TEAM: "Red team"}
_TARGETS = {None: "both sides", DebateRole.BULL: "the bull", DebateRole.BEAR: "the bear"}


def _ids(ids: Sequence[str]) -> str:
    return ", ".join(f"`{i}`" for i in ids)


def render_transcript(transcript: DebateTranscript) -> str:
    """The transcript as Markdown for reports (module docstring)."""
    t = transcript
    headline = (
        f"Balance {t.balance:+.2f} (points: bull {t.bull_points}, bear {t.bear_points}, "
        "cited opening and rebuttal claims left uncontested); "
        f"the red team attacked {_TARGETS[t.red_team_target]}"
    )
    if t.early_stop_round is not None:
        headline += f"; the exchange stopped early after round {t.early_stop_round}"
    out = [f"## Debate on {t.ticker}, {t.as_of.isoformat()}", "", headline + "."]
    if t.discounted_inputs:
        out += [
            "",
            "Discounted inputs (low quality: checks still failing after the repair turn; "
            "claims resting only on them score like uncited claims): "
            f"{', '.join(t.discounted_inputs)}.",
        ]
    weak = transcript_discounted_ids(t)
    for entry in t.entries:
        note = (
            " (low quality: checks still failing after the repair turn)"
            if entry.low_quality
            else ""
        )
        title = f"Round {entry.round}: {_SPEAKERS[entry.turn.speaker]}, "
        out += ["", f"### {title}{entry.phase.value.lower()}{note}", ""]
        for label, claim in zip(entry_labels(entry), entry.turn.claims, strict=True):
            if is_cited(claim, weak):
                cites = f"cites {_ids(claim.evidence_ids)}"
            elif is_cited(claim):
                cites = "cites only low-quality inputs, discounted"
            else:
                cites = "**uncited, discounted**"
            out.append(f"- **{label}** (strength {claim.strength:.2f}; {cites}): {claim.text}")
        out += [f"- Concedes: {c}" for c in entry.turn.concessions]
        out += [f"- Asks: {q}" for q in entry.turn.questions_for_other_side]
        if entry.dropped_ids:
            out.append(f"- Unknown evidence ids removed: {_ids(entry.dropped_ids)}")
    return "\n".join(out) + "\n"


__all__ = ["DISCOUNTED", "NO_TURNS", "prompt_transcript", "render_transcript"]
