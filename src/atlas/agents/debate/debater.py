"""`Debater`: what the bull, the bear and the red team share (Stage 35, plan D2).

A debater is a quick-tier `BaseAgent[DebateTurn]` with no tools. The protocol
(`atlas.agents.debate.protocol`) gives each run its inputs:

- `symbol` (the ticker), `phase` (`DebatePhase`), `round` (1-based);
- `evidence`: the debate's evidence items (`atlas.agents.debate.evidence`), shown up front;
- `transcript`: the debate so far as text with claim labels (`render.prompt_transcript`) and
  `visible`: those labels;
- `questions`: the questions put to this speaker; `target` (red team only): the side to
  attack (`None`: both).

The debater recalls up to `agents.debate.memory_k` lessons (Stage 27, point in time,
symbol-scoped) for "<role> debate on <symbol>". `check_output` applies `turn_problems`
(one repair turn with the citation problems; problems left make the turn `low_quality`);
`finalize` sets the speaker to the debater's role.
"""

from collections.abc import Mapping, Sequence
from typing import Any, ClassVar

from atlas.agents.base import BaseAgent
from atlas.agents.context import AgentContext
from atlas.agents.debate.turns import turn_problems
from atlas.agents.memory.retrieval import MemoryKind
from atlas.core.errors import ConfigError
from atlas.core.types import DebatePhase, DebateRole, DebateTurn, Evidence

MEMORY_QUERY = "{role} debate on {symbol}: claims, concessions and what decided it"
"""What a debater asks its memory for (lessons only)."""

PHASE_TEXT = {
    DebatePhase.OPENING: "opening statement",
    DebatePhase.REBUTTAL: "rebuttal",
    DebatePhase.CRITIQUE: "critique",
    DebatePhase.FINAL: "final statement",
}
"""How a phase is named in the prompt."""

LESSONS: tuple[MemoryKind, ...] = ("lesson",)
"""What a debater recalls: lessons only (brief: "each debater recalls lessons for similar
situations"); its own episodes are not written by Stage 35."""

REQUIRED_INPUTS = ("symbol", "phase", "round", "evidence", "transcript", "visible")
"""Inputs every debater run needs (a missing one is a `ConfigError` before any LLM call)."""


class Debater(BaseAgent[DebateTurn]):
    """Base class of the three debaters; subclasses set `name`, `role` and `prompt_template`."""

    role: ClassVar[DebateRole]
    tier = "quick"
    output_schema = DebateTurn
    tools: ClassVar[tuple[str, ...]] = ()

    def prepare(self, ctx: AgentContext) -> AgentContext:
        missing = [key for key in REQUIRED_INPUTS if key not in ctx.inputs]
        if missing:
            raise ConfigError(f"{self.name} needs inputs {missing}")
        if not isinstance(ctx.inputs["phase"], DebatePhase):
            raise ConfigError(f"{self.name}: inputs['phase'] must be a DebatePhase")
        if (ctx.inputs["phase"] is DebatePhase.CRITIQUE) != (self.role is DebateRole.RED_TEAM):
            phase = ctx.inputs["phase"].value.lower()
            raise ConfigError(f"{self.name} cannot speak in the {phase} phase")
        return ctx

    def gather(self, ctx: AgentContext) -> Sequence[Evidence]:
        return tuple(ctx.inputs["evidence"])

    def prompt_inputs(self, ctx: AgentContext) -> Mapping[str, Any]:
        symbol = str(ctx.inputs["symbol"])
        settings = self._settings.debate
        memories = (
            ctx.recall(
                self.name,
                MEMORY_QUERY.format(role=self.role.value.lower(), symbol=symbol),
                settings.memory_k,
                symbol,
                kinds=LESSONS,
            )
            if settings.memory_k
            else []
        )
        target = ctx.inputs.get("target")
        return {
            "symbol": symbol,
            "speaker": self.role.value,
            "phase_text": PHASE_TEXT[ctx.inputs["phase"]],
            "round": ctx.inputs["round"],
            "transcript": ctx.inputs["transcript"],
            "questions": tuple(ctx.inputs.get("questions", ())),
            "target_text": "both sides (the debate is level)"
            if target is None
            else f"the {target.value.lower()}, who is ahead",
            "max_claims": settings.max_claims,
            "memories": memories,
        }

    def check_output(self, ctx: AgentContext, output: DebateTurn) -> Sequence[str]:
        return turn_problems(
            output,
            role=self.role,
            phase=ctx.inputs["phase"],
            visible=ctx.inputs["visible"],
            max_claims=self._settings.debate.max_claims,
            target=ctx.inputs.get("target"),
        )

    def finalize(self, ctx: AgentContext, output: DebateTurn) -> DebateTurn:
        if output.speaker is self.role:
            return output
        return output.model_copy(update={"speaker": self.role})


__all__ = ["LESSONS", "MEMORY_QUERY", "PHASE_TEXT", "REQUIRED_INPUTS", "Debater"]
