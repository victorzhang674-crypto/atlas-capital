"""`ResearchDirector`: the agent that writes the investment thesis (Stage 36, plan D6).

A deep-tier `BaseAgent[DirectorDraft]` with no tools. Inputs (`REQUIRED_INPUTS` and options):

- `symbol`; `reports`: roster name → `AnalystReport`; `debate`: the `DebateTranscript` of the
  day (its ticker and day must be the run's);
- `outlook` (optional): the day's `MacroOutlook`;
- `prior` (optional): the ACTIVE `ThesisRecord` being revised, and `review`: its `ReviewReport`
  of the day (only with a prior).

The evidence the Director may cite is the debate's (`debate_evidence`: `rpt:...` items from the
reports and the outlook). Inputs the debate discounted (`DebateTranscript.discounted_inputs`:
they failed their checks after the repair turn) are flagged on their evidence items and named in
the debate's score line; their weight in the balance, and so in the conviction cap, is already
discounted (Phase 4 checkpoint, Codex audit A8). With none discounted the prompt is unchanged.
`prepare` computes, once per run, that evidence, the last close (the unit of price levels: with a
prior thesis, in the entry's share basis, which is how kill criteria are evaluated) and the metric
catalog. The Director recalls up to `agents.director.memory_k` lessons and its own past episodes on
the symbol (Stage 27, point in time). `check_output` applies `director_problems` (one repair turn;
problems left make the thesis `low_quality`, conviction capped as in Stage 26).
"""

import hashlib
from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any, ClassVar

from ulid import ULID

from atlas.agents.base import BaseAgent
from atlas.agents.context import AgentContext
from atlas.agents.debate.evidence import debate_evidence
from atlas.agents.debate.render import prompt_transcript
from atlas.agents.debate.scoring import transcript_discounted_ids
from atlas.agents.memory.retrieval import MemoryKind
from atlas.agents.thesis.checks import director_problems
from atlas.agents.thesis.context import kill_context, latest_close, metric_catalog
from atlas.agents.thesis.draft import DirectorDraft
from atlas.agents.thesis.kill_criteria import parse_criterion
from atlas.agents.thesis.registry import ThesisRecord
from atlas.agents.thesis.review import ReviewReport
from atlas.core.errors import ConfigError
from atlas.core.types import (
    AnalystReport,
    Claim,
    DebatePhase,
    DebateRole,
    DebateTranscript,
    Evidence,
    IdPrefix,
    InvestmentThesis,
    MacroOutlook,
    ThesisStatus,
)

MEMORY_QUERY = "investment thesis on {symbol}: direction, conviction, kill criteria, the debate"
"""What the Director asks its memory for."""

RECALLED: tuple[MemoryKind, ...] = ("lesson", "episode")
"""What the Director recalls: lessons and its own past episodes (brief)."""

REQUIRED_INPUTS = ("symbol", "reports", "debate")
"""Inputs every run needs (a missing one is a `ConfigError` before any LLM call)."""

_RED_TARGET = {None: "both sides", "BULL": "the bull", "BEAR": "the bear"}


def debate_text(debate: DebateTranscript) -> str:
    """The debate as the Director reads it: the score line, then every turn with its claim
    labels (`prompt_transcript`)."""
    target = _RED_TARGET[debate.red_team_target.value if debate.red_team_target else None]
    head = (
        f"Balance {debate.balance:+.2f} (positive favours the bull): bull {debate.bull_points}, "
        f"bear {debate.bear_points} cited claims left uncontested; the red team attacked {target}."
    )
    if debate.early_stop_round is not None:
        head += f" The exchange stopped early after round {debate.early_stop_round}."
    low = sum(e.low_quality for e in debate.entries)
    if low:
        head += f" {low} turn(s) failed their checks (low quality)."
    if debate.discounted_inputs:
        head += (
            f" Inputs of low quality (checks still failing after the repair turn), discounted: "
            f"{', '.join(debate.discounted_inputs)}; claims resting only on them scored no point."
        )
    weak = transcript_discounted_ids(debate)
    return f"{head}\n{prompt_transcript(debate.entries, weak)}"


def describe_prior(record: ThesisRecord, review: ReviewReport | None) -> str:
    """The prior thesis (and today's review of it) as text for the prompt."""
    t = record.thesis
    d = t.exp_return
    lines = [
        f"{t.id}, version {record.version}, {t.direction.value}, written {t.as_of.isoformat()}, "
        f"entered {record.entry_day.isoformat()} at {record.entry_price:.2f}; "
        f"return over {t.horizon_days} sessions p10 {d.p10:+.3f}, p50 {d.p50:+.3f}, "
        f"p90 {d.p90:+.3f}; conviction {t.conviction:.2f}.",
        "Kill criteria: " + "; ".join(t.kill_criteria),
        "Evidence: " + ", ".join(t.evidence),
    ]
    if t.catalysts:
        lines.append(
            "Catalysts: "
            + "; ".join(
                f"{c.description} ({c.expected_date.isoformat() if c.expected_date else 'undated'})"
                for c in t.catalysts
            )
        )
    if review is not None:
        reasons = ", ".join(review.reasons) or "no trigger"
        lines.append(
            f"Review on {review.day.isoformat()}: {review.action.value} ({reasons}); "
            f"{review.age_days} sessions old"
            + (f", price move since entry {review.move:+.1%}" if review.move is not None else "")
            + (f"; {review.detail}" if review.detail else "")
        )
        lines.extend(f"  {r.criterion.text}: {r.status.value} ({r.reason})" for r in review.results)
    return "\n".join(lines)


def thesis_id_for(symbol: str, as_of: date) -> str:
    """The id a fresh thesis on `symbol` for `as_of` gets (the registry replaces it with the
    running thesis' id on a revision): a digest, so a replay writes the same id."""
    raw = hashlib.blake2b(f"thesis|{symbol}|{as_of}".encode(), digest_size=16).digest()
    return f"{IdPrefix.THESIS}_{ULID.from_bytes(raw)}"


def episode_id_for(thesis_id: str, version: int) -> str:
    """The id of the memory episode recorded for `version` of thesis `thesis_id`: a digest, so
    a run resumed after a crash can tell whether the episode was written (audit A1)."""
    raw = hashlib.blake2b(f"episode|{thesis_id}|{version}".encode(), digest_size=16).digest()
    return f"{IdPrefix.EPISODE}_{ULID.from_bytes(raw)}"


def build_thesis(draft: DirectorDraft, *, symbol: str, as_of: date) -> InvestmentThesis:
    """The ACTIVE `InvestmentThesis` of `draft`: the identity (`id`, `ticker`, `as_of`,
    `status`) is the code's, never the model's, and the kill criteria are stored in their
    canonical form (`price_below(150.0)` becomes `price_below(150)`)."""
    return InvestmentThesis(
        id=thesis_id_for(symbol, as_of),
        ticker=symbol,
        as_of=as_of,
        direction=draft.direction,
        exp_return=draft.exp_return,
        horizon_days=draft.horizon_days,
        conviction=draft.conviction,
        catalysts=draft.catalysts,
        kill_criteria=tuple(parse_criterion(text).text for text in draft.kill_criteria),
        evidence=tuple(dict.fromkeys(draft.evidence)),
    )


def publication_note(draft: DirectorDraft) -> str:
    """The free text stored with a published thesis (the contract has no rationale field): the
    rationale, then the divergence note and the changes from the prior thesis when present."""
    parts = [draft.rationale.strip()]
    if draft.divergence_note.strip():
        parts.append(f"Divergence from the debate: {draft.divergence_note.strip()}")
    if draft.changes_from_prior.strip():
        parts.append(f"Changes from the prior thesis: {draft.changes_from_prior.strip()}")
    return "\n\n".join(parts)


_CLIP = 160


def _clip(text: str) -> str:
    one = " ".join(text.split())
    return one if len(one) <= _CLIP else one[: _CLIP - 1].rstrip() + "…"


def _strongest(debate: DebateTranscript, role: DebateRole) -> Claim | None:
    best: Claim | None = None
    for entry in debate.entries:
        if entry.turn.speaker is not role or entry.phase not in (
            DebatePhase.OPENING,
            DebatePhase.REBUTTAL,
        ):
            continue
        for claim in entry.turn.claims:
            if best is None or claim.strength > best.strength:
                best = claim
    return best


def debate_digest(debate: DebateTranscript) -> str:
    """The debate in a few sentences: the situation the Director's memory episode records
    (balance and points, what the red team attacked, each side's strongest claim)."""
    target = _RED_TARGET[debate.red_team_target.value if debate.red_team_target else None]
    parts = [
        f"Debate on {debate.ticker} {debate.as_of.isoformat()}: balance {debate.balance:+.2f} "
        f"(bull {debate.bull_points} points, bear {debate.bear_points}); the red team attacked "
        f"{target}."
    ]
    for role in (DebateRole.BULL, DebateRole.BEAR):
        claim = _strongest(debate, role)
        if claim is not None:
            parts.append(f"{role.value.title()} strongest: {_clip(claim.text)}")
    critique = next((e for e in debate.entries if e.phase is DebatePhase.CRITIQUE), None)
    if critique is not None and critique.turn.claims:
        parts.append(f"Red team: {_clip(critique.turn.claims[0].text)}")
    return " ".join(parts)


class ResearchDirector(BaseAgent[DirectorDraft]):
    """The Research Director (deep tier, no tools; see the module docstring)."""

    name = "research_director"
    tier = "deep"
    output_schema = DirectorDraft
    prompt_template = "director.j2"
    tools: ClassVar[tuple[str, ...]] = ()

    def prepare(self, ctx: AgentContext) -> AgentContext:
        missing = [key for key in REQUIRED_INPUTS if key not in ctx.inputs]
        if missing:
            raise ConfigError(f"{self.name} needs inputs {missing}")
        symbol = ctx.inputs["symbol"]
        debate = ctx.inputs["debate"]
        if not isinstance(debate, DebateTranscript):
            raise ConfigError(f"{self.name}: inputs['debate'] must be a DebateTranscript")
        if debate.ticker != symbol or debate.as_of != ctx.day:
            raise ConfigError(
                f"{self.name}: the debate is about ticker {debate.ticker} on "
                f"{debate.as_of.isoformat()}, not {symbol} on {ctx.day.isoformat()}"
            )
        reports: Mapping[str, AnalystReport] = ctx.inputs["reports"]
        outlook: MacroOutlook | None = ctx.inputs.get("outlook")
        prior: ThesisRecord | None = ctx.inputs.get("prior")
        review = ctx.inputs.get("review")
        if review is not None and prior is None:
            raise ConfigError(f"{self.name}: a review needs the prior thesis it reviews")
        if prior is not None and (
            prior.thesis.ticker != symbol or prior.status is not ThesisStatus.ACTIVE
        ):
            raise ConfigError(f"{self.name}: prior must be an ACTIVE thesis on {symbol}")
        view = ctx.view
        sector = view.instrument(symbol).sector if outlook is not None else None
        evidence = debate_evidence(
            reports,
            ctx.as_of,
            symbol=symbol,
            outlook=outlook,
            sector=sector,
            low_quality=frozenset(debate.discounted_inputs),
        )
        if prior is None:
            close = latest_close(view, symbol)
        else:
            known = kill_context(
                view,
                symbol,
                direction=prior.thesis.direction,
                entry_price=prior.entry_price,
                entry_day=prior.entry_day,
            ).last_close()
            if known is None:
                raise ConfigError(f"{self.name}: no close known for {symbol} on {ctx.day}")
            close = known
        extra: dict[str, Any] = {
            "evidence": evidence,
            "last_close": close,
            "metrics": metric_catalog(view, symbol),
        }
        return AgentContext(
            view, run_id=ctx.run_id, memory=ctx.memory, inputs={**ctx.inputs, **extra}
        )

    def gather(self, ctx: AgentContext) -> Sequence[Evidence]:
        return tuple(ctx.inputs["evidence"])

    def prompt_inputs(self, ctx: AgentContext) -> Mapping[str, Any]:
        symbol = str(ctx.inputs["symbol"])
        settings = self._settings.director
        memories = (
            ctx.recall(
                self.name,
                MEMORY_QUERY.format(symbol=symbol),
                settings.memory_k,
                symbol,
                kinds=RECALLED,
            )
            if settings.memory_k
            else []
        )
        prior: ThesisRecord | None = ctx.inputs.get("prior")
        return {
            "symbol": symbol,
            "debate_text": debate_text(ctx.inputs["debate"]),
            "last_close": ctx.inputs["last_close"],
            "metrics": ctx.inputs["metrics"],
            "limits": settings.model_dump(),
            "prior_text": describe_prior(prior, ctx.inputs.get("review")) if prior else "",
            "memories": memories,
        }

    def check_output(self, ctx: AgentContext, output: DirectorDraft) -> Sequence[str]:
        return director_problems(
            output,
            config=self._settings.director,
            balance=ctx.inputs["debate"].balance,
            last_close=ctx.inputs["last_close"],
            as_of=ctx.day,
            metrics=ctx.inputs["metrics"],
            has_prior=ctx.inputs.get("prior") is not None,
        )


__all__ = [
    "MEMORY_QUERY",
    "RECALLED",
    "REQUIRED_INPUTS",
    "ResearchDirector",
    "build_thesis",
    "debate_digest",
    "debate_text",
    "describe_prior",
    "episode_id_for",
    "publication_note",
    "thesis_id_for",
]
