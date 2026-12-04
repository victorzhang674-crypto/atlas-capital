"""Debate transcripts as text (Stage 35, plan D7).

`prompt_transcript` is what the debaters read: every turn shown to them with its claim labels,
strengths and citations. `render_transcript` is the Markdown a report shows: the score, then each
turn with its labels, strengths, citations (an uncited claim is marked as discounted),
concessions, questions and the evidence ids the validation removed.
"""

from collections.abc import Sequence

from atlas.agents.debate.scoring import entry_labels, is_cited
from atlas.core.types import DebateEntry, DebateRole, DebateTranscript

NO_TURNS = "(no turns yet)"
"""What `prompt_transcript` gives before the first turn."""


def _heading(entry: DebateEntry) -> str:
    return f"Round {entry.round}, {entry.turn.speaker.value} ({entry.phase.value.lower()})"


def prompt_transcript(entries: Sequence[DebateEntry]) -> str:
    """The turns as plain text with claim labels (`NO_TURNS` when there are none)."""
    if not entries:
        return NO_TURNS
    lines: list[str] = []
    for entry in entries:
        lines.append(f"{_heading(entry)}:")
        for label, claim in zip(entry_labels(entry), entry.turn.claims, strict=True):
            cites = ", ".join(claim.evidence_ids) or "nothing"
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
    for entry in t.entries:
        note = (
            " (low quality: checks still failing after the repair turn)"
            if entry.low_quality
            else ""
        )
        title = f"Round {entry.round}: {_SPEAKERS[entry.turn.speaker]}, "
        out += ["", f"### {title}{entry.phase.value.lower()}{note}", ""]
        for label, claim in zip(entry_labels(entry), entry.turn.claims, strict=True):
            cites = (
                f"cites {_ids(claim.evidence_ids)}"
                if is_cited(claim)
                else "**uncited, discounted**"
            )
            out.append(f"- **{label}** (strength {claim.strength:.2f}; {cites}): {claim.text}")
        out += [f"- Concedes: {c}" for c in entry.turn.concessions]
        out += [f"- Asks: {q}" for q in entry.turn.questions_for_other_side]
        if entry.dropped_ids:
            out.append(f"- Unknown evidence ids removed: {_ids(entry.dropped_ids)}")
    return "\n".join(out) + "\n"


__all__ = ["NO_TURNS", "prompt_transcript", "render_transcript"]
