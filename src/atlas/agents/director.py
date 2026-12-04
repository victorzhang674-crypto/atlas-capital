"""`ResearchDirector`: the agent that writes the investment thesis (Stage 36, plan D6).

A deep-tier `BaseAgent[DirectorDraft]` with no tools. Inputs (`REQUIRED_INPUTS` and options):

- `symbol`; `reports`: roster name → `AnalystReport`; `debate`: the `DebateTranscript` of the
  day (its ticker and day must be the run's);
- `outlook` (optional): the day's `MacroOutlook`;
- `prior` (optional): the ACTIVE `ThesisRecord` being revised, and `review`: its `ReviewReport`
  of the day (only with a prior).

The evidence the Director may cite is the debate's (`debate_evidence`: `rpt:...` items from the
reports and the outlook). `prepare` computes, once per run, that evidence, the last close (the
unit of price levels: with a prior thesis, in the entry's share basis, which is how kill
criteria are evaluated) and the metric catalog. The Director recalls up to
`agents.director.memory_k` lessons and its own past episodes on the symbol (Stage 27, point in
time). `check_output` applies `director_problems` (one repair turn; problems left make the
thesis `low_quality`, conviction capped as in Stage 26).
"""

from collections.abc import Mapping, Sequence
from typing import Any, ClassVar

from atlas.agents.base import BaseAgent
from atlas.agents.context import AgentContext
from atlas.agents.debate.evidence import debate_evidence
from atlas.agents.debate.render import prompt_transcript
from atlas.agents.memory.retrieval import MemoryKind
from atlas.agents.thesis.checks import director_problems
from atlas.agents.thesis.context import kill_context, latest_close, metric_catalog
from atlas.agents.thesis.draft import DirectorDraft
from atlas.agents.thesis.registry import ThesisRecord
from atlas.agents.thesis.review import ReviewReport
from atlas.core.errors import ConfigError
from atlas.core.types import AnalystReport, DebateTranscript, Evidence, MacroOutlook, ThesisStatus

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
    return f"{head}\n{prompt_transcript(debate.entries)}"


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
            reports, ctx.as_of, symbol=symbol, outlook=outlook, sector=sector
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
    "debate_text",
    "describe_prior",
]
