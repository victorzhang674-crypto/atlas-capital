"""The debate protocol (Stage 35): a deterministic state machine around three LLM debaters.

Rounds (`agents.debate`):

1. **Openings** (round 1): the bull, then the bear, each seeing no other turn.
2. **Rebuttals** (rounds 2..`max_rounds`): each side answers the turns of the rounds before
   (both see the same transcript, so neither has the last word within a round). After each
   rebuttal round with rounds still to go, the exchange **stops early** when each side
   concedes every key point of the other side's previous turn (`scoring.converged`).
3. **Critique**: the red team attacks the side ahead after the exchange
   (`scoring.winning_side`; level → both); its turn may contest only that side's claims.
4. **Finals** (the next round): the bull and the bear answer everything, the critique
   included; their claims contest and concede but score no point (`scoring`).

Each turn is checked (`turns.turn_problems`, one repair turn) and validated
(`turns.validate_turn`: own role as speaker, the strongest `max_claims` claims, unknown evidence
ids removed) before the next speaker sees it. The transcript's balance is the scoring of its
entries (`scoring.score_entries`).

**Low-quality inputs** (Phase 4 checkpoint, Codex audit A8): the reports (or `macro`, the
outlook) named in `low_quality` failed their checks after the repair turn. Their summary item
says so (`evidence.LOW_QUALITY_NOTE`), the transcript shown to the debaters marks claims resting
only on them, and the scoring treats such claims as uncited (`scoring`); the transcript lists the
inputs as `discounted_inputs`. With none flagged every prompt is as before.

A debater that fails (an `LLMError`, a bug) fails the whole debate: no partial transcript is
returned or stored (fail safe: the symbol gets no thesis).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from atlas.agents.base import AgentOutput
from atlas.agents.context import AgentContext
from atlas.agents.debate.bear import BearDebater
from atlas.agents.debate.bull import BullDebater
from atlas.agents.debate.debater import Debater
from atlas.agents.debate.evidence import MACRO, debate_evidence, discounted_ids
from atlas.agents.debate.red_team import RedTeam
from atlas.agents.debate.render import prompt_transcript
from atlas.agents.debate.scoring import (
    converged,
    entry_labels,
    opponent,
    score_entries,
    winning_side,
)
from atlas.agents.debate.store import DebateStore
from atlas.agents.debate.turns import validate_turn
from atlas.agents.memory.retrieval import AgentMemory
from atlas.agents.prompting import PromptRegistry
from atlas.agents.trace import TraceStore
from atlas.core.audit import AuditLog
from atlas.core.clock import Clock
from atlas.core.config import AtlasConfig, DebateConfig
from atlas.core.logging import get_logger
from atlas.core.types import (
    AnalystReport,
    DebateEntry,
    DebatePhase,
    DebateRole,
    DebateTranscript,
    DebateTurn,
    Evidence,
    MacroOutlook,
)
from atlas.data.view import DataView
from atlas.llm.gateway import LLMGateway

_log = get_logger(__name__)


@dataclass(frozen=True)
class DebateResult:
    """A finished debate: the `transcript` and the debaters' run outputs in speaking order."""

    transcript: DebateTranscript
    outputs: tuple[AgentOutput[DebateTurn], ...]

    @property
    def cost_usd(self) -> float:
        """USD spent by the debate's LLM calls (0 for cache hits)."""
        return sum(out.cost_usd for out in self.outputs)


@dataclass
class _Debate:
    """The state of one debate in progress."""

    view: DataView
    symbol: str
    evidence: tuple[Evidence, ...]
    memory: AgentMemory | None
    entries: list[DebateEntry]
    outputs: list[AgentOutput[DebateTurn]]
    weak_ids: frozenset[str] = frozenset()
    target: DebateRole | None = None


class DebateProtocol:
    """Runs debates (module docstring). The keyword arguments are passed to the three
    debaters (`BaseAgent`); `store`, when given, keeps every finished transcript (a failed
    debate stores nothing)."""

    def __init__(
        self,
        gateway: LLMGateway,
        *,
        config: AtlasConfig | None = None,
        prompts: PromptRegistry | None = None,
        traces: TraceStore | None = None,
        audit: AuditLog | None = None,
        clock: Clock | None = None,
        store: DebateStore | None = None,
    ) -> None:
        config = config or AtlasConfig()
        self._settings: DebateConfig = config.agents.debate
        self.bull = BullDebater(
            gateway, config=config, prompts=prompts, traces=traces, audit=audit, clock=clock
        )
        self.bear = BearDebater(
            gateway, config=config, prompts=prompts, traces=traces, audit=audit, clock=clock
        )
        self.red_team = RedTeam(
            gateway, config=config, prompts=prompts, traces=traces, audit=audit, clock=clock
        )
        self._store = store

    @property
    def settings(self) -> DebateConfig:
        """The debate settings (`agents.debate`)."""
        return self._settings

    def run(
        self,
        view: DataView,
        symbol: str,
        reports: Mapping[str, AnalystReport],
        *,
        outlook: MacroOutlook | None = None,
        memory: AgentMemory | None = None,
        low_quality: frozenset[str] = frozenset(),
    ) -> DebateResult:
        """Debate `symbol` at `view`'s decision from `reports` (roster name → report) and the
        day's `outlook` (optional); `low_quality` names the inputs that failed their checks
        (module docstring). Raises what stopped a debater."""
        sector = view.instrument(symbol).sector if outlook is not None else None
        evidence = debate_evidence(
            reports,
            view.as_of,
            symbol=symbol,
            outlook=outlook,
            sector=sector,
            low_quality=low_quality,
        )
        discounted = tuple(name for name in (*reports, MACRO) if name in low_quality)
        weak = discounted_ids((e.id for e in evidence), discounted)
        state = _Debate(view, symbol, evidence, memory, entries=[], outputs=[], weak_ids=weak)
        settings = self._settings
        early: int | None = None
        previous: tuple[DebateEntry, DebateEntry] | None = None
        rounds = 0
        for rnd in range(1, settings.max_rounds + 1):
            rounds = rnd
            phase = DebatePhase.OPENING if rnd == 1 else DebatePhase.REBUTTAL
            shown = tuple(state.entries)
            pair = (
                self._turn(state, self.bull, phase, rnd, shown),
                self._turn(state, self.bear, phase, rnd, shown),
            )
            state.entries.extend(pair)
            if (
                previous is not None
                and rnd < settings.max_rounds
                and converged(previous, pair, settings.key_points, settings.uncited_weight, weak)
            ):
                early = rnd
                break
            previous = pair
        target = winning_side(
            score_entries(
                state.entries, settings.uncited_weight, red_team_target=None, weak_ids=weak
            )
        )
        state.target = target
        final = rounds + 1
        state.entries.append(
            self._turn(
                state, self.red_team, DebatePhase.CRITIQUE, final, tuple(state.entries), target
            )
        )
        shown = tuple(state.entries)
        for debater in (self.bull, self.bear):
            state.entries.append(self._turn(state, debater, DebatePhase.FINAL, final, shown))
        score = score_entries(
            state.entries, settings.uncited_weight, red_team_target=target, weak_ids=weak
        )
        transcript = DebateTranscript(
            ticker=symbol,
            as_of=view.day,
            entries=tuple(state.entries),
            red_team_target=target,
            early_stop_round=early,
            bull_points=score.bull_points,
            bear_points=score.bear_points,
            balance=score.balance,
            evidence=tuple(e.id for e in evidence),
            discounted_inputs=discounted,
        )
        if self._store is not None:
            self._store.save(transcript, run_id=state.outputs[-1].trace.run_id)
        _log.info(
            "debate.done",
            symbol=symbol,
            as_of=view.day.isoformat(),
            turns=len(transcript.entries),
            balance=transcript.balance,
            red_team_target=None if target is None else target.value,
            early_stop_round=early,
            low_quality=sum(e.low_quality for e in transcript.entries),
            discounted_inputs=list(discounted),
        )
        return DebateResult(transcript=transcript, outputs=tuple(state.outputs))

    def _turn(
        self,
        state: _Debate,
        debater: Debater,
        phase: DebatePhase,
        rnd: int,
        shown: Sequence[DebateEntry],
        target: DebateRole | None = None,
    ) -> DebateEntry:
        inputs = {
            "symbol": state.symbol,
            "phase": phase,
            "round": rnd,
            "evidence": state.evidence,
            "transcript": prompt_transcript(shown, state.weak_ids),
            "visible": tuple(label for entry in shown for label in entry_labels(entry)),
            "questions": _questions_for(debater.role, shown, state.target),
        }
        if debater.role is DebateRole.RED_TEAM:
            inputs["target"] = target
        out = debater.run(AgentContext(state.view, memory=state.memory, inputs=inputs))
        state.outputs.append(out)
        turn, dropped = validate_turn(
            out.output,
            role=debater.role,
            known_ids={e.id for e in state.evidence},
            max_claims=self._settings.max_claims,
        )
        return DebateEntry(
            round=rnd, phase=phase, turn=turn, low_quality=out.low_quality, dropped_ids=dropped
        )


def _questions_for(
    role: DebateRole, shown: Sequence[DebateEntry], target: DebateRole | None
) -> tuple[str, ...]:
    """The questions put to `role`: those of the other side's latest turn shown, then the red
    team's when its critique attacked `role` or both sides. The red team answers none."""
    if role is DebateRole.RED_TEAM:
        return ()
    latest: dict[DebateRole, DebateEntry] = {}
    for entry in shown:
        latest[entry.turn.speaker] = entry
    asked: list[str] = []
    rival = latest.get(opponent(role))
    if rival is not None:
        asked.extend(rival.turn.questions_for_other_side)
    critique = latest.get(DebateRole.RED_TEAM)
    if critique is not None and target in (role, None):
        asked.extend(critique.turn.questions_for_other_side)
    return tuple(asked)


__all__ = ["DebateProtocol", "DebateResult"]
