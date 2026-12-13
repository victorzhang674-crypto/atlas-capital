"""The Fundamental Long/Short pod (Stage 38, plan D5-D7): Research Director theses into views.

The pod turns the thesis registry into a `PodProposal`. Code decides every number and every
rule; the PM model only chooses among what code allows (plan R6, R7):

- `build_slate` sorts the theses into **holds** (held names whose ACTIVE thesis points the way
  they are held), **forced exits** (held names that must close: no thesis, a finished thesis,
  a FLAT thesis, outside the universe or the mandate's sides, a flip that cannot open),
  **candidates** (ACTIVE non-FLAT theses that may open: in the universe, an allowed side,
  conviction at least `min_conviction_open`, written at most `max_open_age_days` sessions ago)
  and **ineligible** names with the reason;
- the PM model answers OPEN or SKIP for each candidate and HOLD or EXIT for each hold;
- `decide` applies the forced exits, the model's exits and opens (none on a `low_quality`
  answer or a failed run: fail safe means no new risk), the free slots under `max_names`
  (`select_opens`: same-sector long/short pairs first when `pair_within_sector`), and builds
  the views from the theses.

Units: a thesis' `exp_return` is the simple return over its horizon; a view's `exp_return` is
annualised with `sessions_per_year` (`annualised`); confidence = conviction x the trust of the
thesis' author (`confidence_of`), capped at 1; horizons are trading days; ages are sessions.
"""

import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING, Any, ClassVar, Literal

from atlas.agents.base import BaseAgent
from atlas.agents.context import AgentContext
from atlas.agents.evidence import EVIDENCE_ID_CHARS, TAG_RE
from atlas.agents.memory.retrieval import MemoryKind
from atlas.agents.pods.base import (
    Pod,
    PodBook,
    PodContext,
    PodPnL,
    ProposalReport,
    outlook_of,
    proposal_id_for,
)
from atlas.agents.pods.mandate import Clip, MandateRule
from atlas.agents.thesis.registry import ThesisRecord
from atlas.core.audit import AuditLog
from atlas.core.calendar import TradingCalendar
from atlas.core.config import AtlasConfig, PodConfig, PodMandate, PodPMConfig
from atlas.core.errors import ConfigError, DataError, LLMError
from atlas.core.logging import get_logger
from atlas.core.types import (
    Direction,
    Evidence,
    InvestmentThesis,
    PodProposal,
    ThesisStatus,
    View,
)
from atlas.core.types.base import AtlasModel, FrozenDict, NonEmptyStr
from atlas.core.types.instruments import Symbol
from atlas.llm import LLMGateway

if TYPE_CHECKING:
    from atlas.agents.pods.registry import PodFactory

_log = get_logger(__name__)

TRUST_AGENT = "research_director"
"""The agent whose trust scales a thesis' conviction (plan R1: the theses' author)."""

TOLERANCE = 1e-9
"""Slack on the open threshold for float rounding (a conviction of exactly the threshold
opens)."""

PMStatus = Literal["ok", "low_quality", "failed", "skipped"]
"""How the PM run went: `ok`; `low_quality` (checks still failing after the repair turn: no
opens); `failed` (an `LLMError`: no opens); `skipped` (nothing to decide: no LLM call)."""


# --- numbers -------------------------------------------------------------------------------------


def annualised(p50: float, horizon_days: int, *, sessions_per_year: int) -> float:
    """The annual simple return of the horizon return `p50` over `horizon_days` trading days:
    `(1 + p50) ** (sessions_per_year / horizon_days) - 1` (the `View` contract, plan R3).

    Raises `ValueError` when the horizon is not positive or the result is not a finite real
    number (an extreme p50 over a short horizon)."""
    if horizon_days <= 0:
        raise ValueError(f"the horizon must be positive, got {horizon_days} days")
    if not math.isfinite(p50) or p50 < -1:
        raise ValueError(f"a return of {p50} over {horizon_days} sessions cannot be annualised")
    try:
        rate = (1.0 + p50) ** (sessions_per_year / horizon_days) - 1.0
    except OverflowError:
        rate = math.inf
    if not math.isfinite(rate):
        raise ValueError(f"a return of {p50} over {horizon_days} sessions cannot be annualised")
    return rate


def confidence_of(conviction: float, trust: float) -> float:
    """View confidence = conviction x trust, capped at 1 (plan R1)."""
    return min(1.0, conviction * trust)


def view_from_thesis(thesis: InvestmentThesis, trust: float, *, sessions_per_year: int) -> View:
    """The view a thesis gives: direction and size of the return from its p50, annualised;
    confidence from its conviction and `trust`; its horizon (the mandate clips it later)."""
    return View(
        ticker=thesis.ticker,
        exp_return=annualised(
            thesis.exp_return.p50, thesis.horizon_days, sessions_per_year=sessions_per_year
        ),
        confidence=confidence_of(thesis.conviction, trust),
        horizon_days=thesis.horizon_days,
    )


# --- the slate -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class Candidate:
    """An ACTIVE non-FLAT thesis the pod may open: its `record`, the view `confidence`, the
    name's `sector` (None when unknown), the thesis' `age` in sessions, and `flip` (the name is
    held the other way)."""

    record: ThesisRecord
    confidence: float
    sector: str | None
    age: int
    flip: bool = False

    @property
    def ticker(self) -> str:
        """The thesis' ticker."""
        return self.record.thesis.ticker

    @property
    def side(self) -> int:
        """+1 for a long thesis, -1 for a short one."""
        return self.record.thesis.direction.sign


@dataclass(frozen=True)
class Hold:
    """A held name whose ACTIVE thesis points the way it is held: the thesis `record`, the
    book `weight` (signed fraction of NAV), the view `confidence` and the `sector`."""

    record: ThesisRecord
    weight: float
    confidence: float
    sector: str | None

    @property
    def ticker(self) -> str:
        """The held ticker."""
        return self.record.thesis.ticker

    @property
    def side(self) -> int:
        """+1 when held long, -1 short."""
        return 1 if self.weight > 0 else -1


@dataclass(frozen=True)
class Slate:
    """What a decision starts from (plan D5): `holds`, `forced_exits` (ticker -> reason),
    `candidates` (strongest confidence first, ties by ticker) and `ineligible` (ticker ->
    why it cannot open)."""

    holds: tuple[Hold, ...] = ()
    forced_exits: Mapping[str, str] = field(default_factory=lambda: FrozenDict({}))
    candidates: tuple[Candidate, ...] = ()
    ineligible: Mapping[str, str] = field(default_factory=lambda: FrozenDict({}))


def _side_allowed(sign: int, mandate: PodMandate) -> bool:
    return mandate.long_allowed if sign > 0 else mandate.short_allowed


def _annualisation_problem(thesis: InvestmentThesis, sessions_per_year: int) -> str | None:
    try:
        annualised(thesis.exp_return.p50, thesis.horizon_days, sessions_per_year=sessions_per_year)
    except ValueError as exc:
        return str(exc)
    return None


def _open_problem(
    record: ThesisRecord,
    *,
    age: int,
    cfg: PodPMConfig,
    mandate: PodMandate,
    universe: frozenset[str],
    sessions_per_year: int,
) -> str | None:
    """Why the ACTIVE non-FLAT thesis of `record` cannot open, or None when it can."""
    thesis = record.thesis
    if thesis.ticker not in universe:
        return "outside the pod universe"
    if not _side_allowed(thesis.direction.sign, mandate):
        return f"{thesis.direction.value} not allowed by the mandate"
    if thesis.conviction < cfg.min_conviction_open - TOLERANCE:
        return f"conviction {thesis.conviction} below the open threshold {cfg.min_conviction_open}"
    if age > cfg.max_open_age_days:
        return f"thesis {age} sessions old, over {cfg.max_open_age_days}"
    return _annualisation_problem(thesis, sessions_per_year)


def build_slate(
    book: PodBook,
    active: Sequence[ThesisRecord],
    current: Mapping[str, ThesisRecord | None],
    *,
    age_of: Callable[[date], int],
    cfg: PodPMConfig,
    mandate: PodMandate,
    universe: frozenset[str],
    sectors: Mapping[str, str | None],
    trust: float,
    sessions_per_year: int,
) -> Slate:
    """Sort the theses into holds, forced exits, candidates and ineligible names (plan R6, D5).

    `active`: the registry's ACTIVE theses on the decision day; `current`: each held name's
    current thesis record (None: no thesis); `age_of(thesis_day)`: sessions from a thesis'
    day to the decision day. A held name is checked in this order: outside the universe, a
    side the mandate does not allow, no thesis, a thesis not ACTIVE, a FLAT thesis, a return
    that cannot be annualised (each a forced exit); the same direction (a hold); else a flip
    (a candidate when it may open, otherwise a forced exit)."""
    holds: list[Hold] = []
    forced: dict[str, str] = {}
    candidates: list[Candidate] = []
    ineligible: dict[str, str] = {}

    def consider(record: ThesisRecord, *, flip: bool) -> str | None:
        age = age_of(record.thesis.as_of)
        problem = _open_problem(
            record,
            age=age,
            cfg=cfg,
            mandate=mandate,
            universe=universe,
            sessions_per_year=sessions_per_year,
        )
        if problem is None:
            confidence = confidence_of(record.thesis.conviction, trust)
            sector = sectors.get(record.thesis.ticker)
            candidates.append(Candidate(record, confidence, sector, age, flip))
        return problem

    for symbol in sorted(book.held):
        side = book.side(symbol)
        record = current.get(symbol)
        if symbol not in universe:
            forced[symbol] = "outside the pod universe"
        elif not _side_allowed(side, mandate):
            held = "long" if side > 0 else "short"
            forced[symbol] = f"held {held}, which the mandate does not allow"
        elif record is None:
            forced[symbol] = "no thesis"
        elif record.status is not ThesisStatus.ACTIVE:
            forced[symbol] = f"thesis {record.status.value}"
        elif record.thesis.direction is Direction.FLAT:
            forced[symbol] = "thesis is FLAT"
        elif (problem := _annualisation_problem(record.thesis, sessions_per_year)) is not None:
            forced[symbol] = problem
        elif record.thesis.direction.sign == side:
            confidence = confidence_of(record.thesis.conviction, trust)
            holds.append(Hold(record, book.weights[symbol], confidence, sectors.get(symbol)))
        else:
            problem = consider(record, flip=True)
            if problem is not None:
                direction = record.thesis.direction.value
                forced[symbol] = f"thesis flipped to {direction}; cannot open: {problem}"
    for record in active:
        symbol = record.thesis.ticker
        if symbol in book.held:
            continue
        if record.thesis.direction is Direction.FLAT:
            ineligible[symbol] = "thesis is FLAT"
            continue
        problem = consider(record, flip=False)
        if problem is not None:
            ineligible[symbol] = problem
    candidates.sort(key=lambda c: (-c.confidence, c.ticker))
    return Slate(
        holds=tuple(holds),
        forced_exits=FrozenDict(forced),
        candidates=tuple(candidates),
        ineligible=FrozenDict(ineligible),
    )


# --- opening within the slots --------------------------------------------------------------------


def select_opens(
    chosen: Sequence[Candidate], holds: Sequence[Hold], *, slots: int, pair: bool
) -> tuple[tuple[Candidate, ...], tuple[Candidate, ...]]:
    """The chosen candidates that open, and those left out, when only `slots` names fit.

    When all fit, all open (strongest first). Otherwise, with `pair` on (plan D5, to reduce
    beta) units go in this order: same-sector long/short pairs among the chosen (the k-th
    strongest long with the k-th strongest short of a sector) and single names that hedge a
    hold of the opposite side in their sector first, ranked by their (weaker) confidence;
    then the other single names by confidence; ties by ticker. A pair opens only when both
    names fit. With `pair` off, the strongest names open. A name with no known sector never
    pairs."""
    ranked = sorted(chosen, key=lambda c: (-c.confidence, c.ticker))
    if len(ranked) <= slots:
        return tuple(ranked), ()
    units: list[tuple[int, float, str, tuple[Candidate, ...]]] = []
    if pair:
        paired: set[str] = set()
        for sector in sorted({c.sector for c in ranked if c.sector is not None}):
            longs = [c for c in ranked if c.sector == sector and c.side > 0]
            shorts = [c for c in ranked if c.sector == sector and c.side < 0]
            for long, short in zip(longs, shorts, strict=False):
                weaker = min(long.confidence, short.confidence)
                units.append((0, -weaker, min(long.ticker, short.ticker), (long, short)))
                paired |= {long.ticker, short.ticker}
        for c in ranked:
            if c.ticker in paired:
                continue
            hedges = c.sector is not None and any(
                h.sector == c.sector and h.side == -c.side for h in holds
            )
            units.append((0 if hedges else 1, -c.confidence, c.ticker, (c,)))
    else:
        units = [(1, -c.confidence, c.ticker, (c,)) for c in ranked]
    units.sort(key=lambda u: (u[0], u[1], u[2]))
    opened: list[Candidate] = []
    left = slots
    for *_, members in units:
        if len(members) <= left:
            opened.extend(members)
            left -= len(members)
    names = {c.ticker for c in opened}
    return tuple(opened), tuple(c for c in ranked if c.ticker not in names)


# --- the PM's answer -----------------------------------------------------------------------------


class PMAction(StrEnum):
    """A PM choice: OPEN or SKIP for a candidate, HOLD or EXIT for a held name."""

    OPEN = "OPEN"
    SKIP = "SKIP"
    HOLD = "HOLD"
    EXIT = "EXIT"


class PMDecision(AtlasModel):
    """One choice on one listed name, with a reason and the ids of the evidence it rests on."""

    ticker: Symbol
    action: PMAction
    reason: NonEmptyStr
    evidence_ids: tuple[NonEmptyStr, ...]


class PMDraft(AtlasModel):
    """The PM's answer: one decision per listed name, and the book-level rationale. It carries
    no numbers: directions, returns, confidences and horizons come from the theses (R7)."""

    decisions: tuple[PMDecision, ...] = ()
    rationale: NonEmptyStr


# --- the decision --------------------------------------------------------------------------------


def _clip_text(text: str, limit: int) -> str:
    """`text` cut to at most `limit` characters, ending in an ellipsis when cut (a PM answer
    that failed its checks may carry a rationale over `rationale_max_chars`)."""
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def decide(
    pod_id: str,
    day: date,
    slate: Slate,
    draft: PMDraft | None,
    *,
    status: PMStatus,
    mandate: PodMandate,
    cfg: PodPMConfig,
    trust: float,
    sessions_per_year: int,
) -> tuple[PodProposal, tuple[Clip, ...]]:
    """The proposal from `slate` and the PM's `draft` (plan R6, R7, D5), and the pod-rule clips
    (chosen opens that found no slot).

    Forced exits always stand. A hold the PM marks EXIT exits (also on a `low_quality`
    answer: exits add no risk); every other hold is kept. Candidates the PM marks OPEN open
    only when `status` is `ok`, within the slots `max_names` leaves after the kept holds. A
    flip that does not open exits. The first decision on a name counts; a decision on a name
    not listed, or of the wrong kind, changes nothing. The PM's rationale is kept up to
    `rationale_max_chars` characters (audit A1: also on a `low_quality` answer)."""
    decisions: dict[str, PMDecision] = {}
    for decision in draft.decisions if draft is not None else ():
        decisions.setdefault(decision.ticker, decision)
    exits = dict(slate.forced_exits)
    kept: list[Hold] = []
    for hold in slate.holds:
        choice = decisions.get(hold.ticker)
        if choice is not None and choice.action is PMAction.EXIT:
            exits[hold.ticker] = f"PM: {choice.reason}"
        else:
            kept.append(hold)
    chosen = [
        c
        for c in slate.candidates
        if status == "ok"
        and (d := decisions.get(c.ticker)) is not None
        and d.action is PMAction.OPEN
    ]
    slots = max(0, mandate.max_names - len(kept))
    opened, left_out = select_opens(chosen, kept, slots=slots, pair=cfg.pair_within_sector)
    clips = tuple(
        Clip(
            c.ticker,
            MandateRule.POD_RULE,
            f"chosen to open but no slot left ({mandate.max_names} names)",
        )
        for c in left_out
    )
    opened_names = {c.ticker for c in opened}
    for c in slate.candidates:
        if c.flip and c.ticker not in opened_names:
            direction = c.record.thesis.direction.value
            exits[c.ticker] = f"thesis flipped to {direction}; not opened"
    records = [h.record for h in kept] + [c.record for c in opened]
    views = [
        view_from_thesis(record.thesis, trust, sessions_per_year=sessions_per_year)
        for record in records
    ]
    parts = (
        [_clip_text(draft.rationale.strip(), cfg.rationale_max_chars)]
        if draft is not None
        else [f"PM {status}: no new positions."]
    )
    if exits:
        parts.append("Exits: " + "; ".join(f"{t} ({r})" for t, r in sorted(exits.items())))
    if opened:
        parts.append("Opened: " + ", ".join(c.ticker for c in opened))
    proposal = PodProposal(
        id=proposal_id_for(pod_id, day),
        pod=pod_id,
        as_of=day,
        views=tuple(sorted(views, key=lambda v: v.ticker)),
        exits=tuple(sorted(exits)),
        rationale="\n".join(parts),
    )
    return proposal, clips


# --- the PM agent --------------------------------------------------------------------------------


MEMORY_QUERY = "fundamental long/short pod decisions: which theses to open, hold or exit"
"""What the PM recalls lessons and its own episodes by."""

RECALLED: tuple[MemoryKind, ...] = ("lesson", "episode")
REQUIRED_INPUTS = ("slate", "book", "mandate", "settings")
NOTE_MAX_CHARS = 600
"""The longest part of a thesis note shown to the PM."""

_SLUG = re.compile(rf"[^{EVIDENCE_ID_CHARS}]+")
_NOTE_TAG = re.compile(rf"\s*{TAG_RE.pattern}")


def _slug(text: str) -> str:
    return _SLUG.sub("_", text.strip()).strip("_") or "unknown"


def thesis_evidence_id(record: ThesisRecord) -> str:
    """The evidence id of a thesis version: `thesis:<id>:v<version>`."""
    return f"thesis:{record.thesis.id}:v{record.version}"


def _thesis_text(record: ThesisRecord) -> str:
    thesis = record.thesis
    q = thesis.exp_return
    # The Director's [E:...] tags cite report items the PM is not shown: drop them.
    note = " ".join(_NOTE_TAG.sub("", record.note).split())[:NOTE_MAX_CHARS]
    catalysts = "; ".join(c.description for c in thesis.catalysts) or "none"
    return (
        f"Thesis on {thesis.ticker} (version {record.version}, written "
        f"{thesis.as_of.isoformat()}): {thesis.direction.value}, conviction "
        f"{thesis.conviction:.2f}; return over {thesis.horizon_days} sessions p10 {q.p10:+.3f}, "
        f"p50 {q.p50:+.3f}, p90 {q.p90:+.3f}; catalysts: {catalysts}; kill criteria: "
        f"{'; '.join(thesis.kill_criteria)}. Rationale: {note}"
    )


def pm_evidence(
    slate: Slate,
    book: PodBook,
    *,
    outlook: object,
    pnl: PodPnL | None,
    stamp: datetime,
) -> tuple[list[Evidence], bool]:
    """The evidence the PM is shown (plan D6), all stamped `stamp`, and whether the outlook was
    `low_quality` (its tilts are then withheld, R5)."""
    items: list[Evidence] = []
    for record in [h.record for h in slate.holds] + [c.record for c in slate.candidates]:
        items.append(
            Evidence(
                id=thesis_evidence_id(record),
                source="thesis_registry",
                as_of=stamp,
                text=_thesis_text(record),
            )
        )
    for symbol, weight in book.weights.items():
        side = "long" if weight > 0 else "short"
        items.append(
            Evidence(
                id=f"book:{symbol}",
                source="pod_book",
                as_of=stamp,
                text=f"The pod holds {symbol} {side} at {abs(weight):.2%} of NAV.",
            )
        )
    macro, low_quality = outlook_of(outlook)
    if macro is not None and low_quality:
        items.append(
            Evidence(
                id="macro:outlook",
                source="macro_outlook",
                as_of=stamp,
                text=(
                    "The macro outlook of the day failed its checks: its sector tilts and asset "
                    "views are withheld. Its regime summary, unreliable: "
                    f"{macro.regime_summary}"
                ),
            )
        )
    elif macro is not None:
        items.append(
            Evidence(
                id="macro:outlook",
                source="macro_outlook",
                as_of=stamp,
                text=(
                    f"Macro outlook: {macro.regime_summary} Risk appetite "
                    f"{macro.risk_appetite:.2f}."
                ),
            )
        )
        for sector, tilt in sorted(macro.sector_tilts.items()):
            items.append(
                Evidence(
                    id=f"macro:tilt:{_slug(sector)}",
                    source="macro_outlook",
                    as_of=stamp,
                    text=f"Macro sector tilt for {sector}: {tilt:+.2f} (-1 to +1).",
                )
            )
    pnl_text = (
        "The pod has no P&L history yet."
        if pnl is None
        else (
            f"Pod P&L since inception {pnl.pnl:,.0f}; drawdown from its high-water mark "
            f"{pnl.drawdown:.1%}."
        )
    )
    items.append(Evidence(id="pod:pnl", source="pod_pnl", as_of=stamp, text=pnl_text))
    return items, low_quality


def pm_problems(output: PMDraft, slate: Slate, settings: PodPMConfig) -> list[str]:
    """What is wrong with the PM's answer (each a sentence the model can act on): a name not
    listed, a name decided twice, the wrong kind of action, a listed name left out, a decision
    that does not cite its own thesis, a rationale over the limit."""
    kinds = {c.ticker: "candidate" for c in slate.candidates} | {
        h.ticker: "holding" for h in slate.holds
    }
    own = {c.ticker: thesis_evidence_id(c.record) for c in slate.candidates} | {
        h.ticker: thesis_evidence_id(h.record) for h in slate.holds
    }
    allowed = {
        "candidate": (PMAction.OPEN, PMAction.SKIP),
        "holding": (PMAction.HOLD, PMAction.EXIT),
    }
    problems: list[str] = []
    seen: set[str] = set()
    for d in output.decisions:
        if d.ticker not in kinds:
            problems.append(
                f"{d.ticker} is not a listed candidate or holding; decide only on listed names."
            )
            continue
        if d.ticker in seen:
            problems.append(f"{d.ticker} is decided more than once; give one decision per name.")
            continue
        seen.add(d.ticker)
        kind = kinds[d.ticker]
        if d.action not in allowed[kind]:
            options = " or ".join(a.value for a in allowed[kind])
            problems.append(f"{d.ticker} is a {kind}: its action must be {options}.")
        if own[d.ticker] not in d.evidence_ids:
            problems.append(f"The decision on {d.ticker} must cite its thesis, {own[d.ticker]}.")
    missing = sorted(set(kinds) - seen)
    if missing:
        problems.append("Decide on every listed name; missing: " + ", ".join(missing) + ".")
    if len(output.rationale) > settings.rationale_max_chars:
        problems.append(f"The rationale is longer than {settings.rationale_max_chars} characters.")
    return problems


class FundamentalPM(BaseAgent[PMDraft]):
    """The Fundamental L/S PM (deep tier, no tools, prompt `pod_fundamental_ls.j2`): chooses
    among the slate (plan D6, R7).

    Inputs: `slate` (`Slate`), `book` (`PodBook`), `mandate` (`PodMandate`), `settings`
    (`PodPMConfig`), and optionally `pnl` (`PodPnL`) and `outlook` (a `MacroOutlook` or a
    result with `output` and `low_quality`)."""

    name = "fundamental_ls_pm"
    tier = "deep"
    output_schema = PMDraft
    prompt_template = "pod_fundamental_ls.j2"
    tools: ClassVar[tuple[str, ...]] = ()

    @property
    def audit(self) -> AuditLog | None:
        """Where the agent's `AGENT_REPORT` events go (None: not recorded)."""
        return self._audit

    def prepare(self, ctx: AgentContext) -> AgentContext:
        missing = [key for key in REQUIRED_INPUTS if key not in ctx.inputs]
        if missing:
            raise ConfigError(f"{self.name} needs inputs {missing}")
        evidence, low_quality = pm_evidence(
            ctx.inputs["slate"],
            ctx.inputs["book"],
            outlook=ctx.inputs.get("outlook"),
            pnl=ctx.inputs.get("pnl"),
            stamp=ctx.as_of.cutoff - timedelta(microseconds=1),
        )
        extra = {"evidence": evidence, "outlook_low_quality": low_quality}
        return AgentContext(
            ctx.view, run_id=ctx.run_id, memory=ctx.memory, inputs={**ctx.inputs, **extra}
        )

    def gather(self, ctx: AgentContext) -> Sequence[Evidence]:
        return tuple(ctx.inputs["evidence"])

    def prompt_inputs(self, ctx: AgentContext) -> Mapping[str, Any]:
        settings: PodPMConfig = ctx.inputs["settings"]
        slate: Slate = ctx.inputs["slate"]
        mandate: PodMandate = ctx.inputs["mandate"]
        memories = (
            ctx.recall(self.name, MEMORY_QUERY, settings.memory_k, kinds=RECALLED)
            if settings.memory_k
            else []
        )
        candidates = [
            {
                "ticker": c.ticker,
                "direction": c.record.thesis.direction.value,
                "conviction": c.record.thesis.conviction,
                "sector": c.sector or "unknown",
                "age": c.age,
                "flip": c.flip,
                "evidence_id": thesis_evidence_id(c.record),
            }
            for c in slate.candidates
        ]
        holds = [
            {
                "ticker": h.ticker,
                "side": "long" if h.side > 0 else "short",
                "weight": abs(h.weight),
                "direction": h.record.thesis.direction.value,
                "conviction": h.record.thesis.conviction,
                "sector": h.sector or "unknown",
                "evidence_id": thesis_evidence_id(h.record),
            }
            for h in slate.holds
        ]
        return {
            "candidates": candidates,
            "holds": holds,
            "forced_exits": sorted(slate.forced_exits.items()),
            "max_names": mandate.max_names,
            "slots": max(0, mandate.max_names - len(slate.holds)),
            "pair": settings.pair_within_sector,
            "rationale_max_chars": settings.rationale_max_chars,
            "outlook_low_quality": ctx.inputs["outlook_low_quality"],
            "memories": memories,
        }

    def check_output(self, ctx: AgentContext, output: PMDraft) -> Sequence[str]:
        return pm_problems(output, ctx.inputs["slate"], ctx.inputs["settings"])


# --- the pod -------------------------------------------------------------------------------------


class FundamentalLSPod(Pod):
    """The Fundamental Long/Short pod (plan D7): reads the thesis registry point in time,
    builds the slate, calls its PM only when there is something to decide (a candidate or a
    hold), and decides. Its report's details carry the PM status (`ok`, `low_quality`,
    `failed`, `skipped`), the PM error, the trust used, the forced exits, the candidates and
    the ineligible names. A failed PM run (`LLMError`, a spent budget included) opens nothing
    and is logged; any other exception propagates."""

    def __init__(
        self,
        pod_id: str,
        config: PodConfig,
        pm: FundamentalPM,
        *,
        calendar: TradingCalendar,
        sessions_per_year: int,
        **kwargs: Any,
    ) -> None:
        if config.pm is None:
            raise ConfigError(f"pod {pod_id!r} needs a `pm` section (PodPMConfig)")
        if isinstance(sessions_per_year, bool) or sessions_per_year < 1:
            raise ValueError(f"sessions_per_year must be at least 1, got {sessions_per_year}")
        super().__init__(pod_id, config, **kwargs)
        self._pm = pm
        self._calendar = calendar
        self._settings = config.pm
        self._sessions_per_year = sessions_per_year

    @property
    def settings(self) -> PodPMConfig:
        """The PM settings (`pods.<id>.pm`)."""
        return self._settings

    @property
    def pm(self) -> FundamentalPM:
        """The pod's PM agent."""
        return self._pm

    @property
    def sessions_per_year(self) -> int:
        """Sessions per year used to annualise thesis returns."""
        return self._sessions_per_year

    def _age(self, written: date, day: date) -> int:
        """Sessions from a thesis written on `written` to `day` (0 on the day itself)."""
        if written >= day:
            return 0
        return len(self._calendar.sessions(written + timedelta(days=1), day))

    def draft(self, ctx: PodContext) -> ProposalReport:
        if ctx.registry is None:
            raise ConfigError(f"{self.pod_id}: the Fundamental L/S pod needs a thesis registry")
        day = ctx.day
        book = self.book_on(day)
        active = ctx.registry.active(as_of=day)
        current = {symbol: ctx.registry.current(symbol, as_of=day) for symbol in book.held}
        symbols = {record.thesis.ticker for record in active} | set(book.held)
        trust = ctx.trust.get(TRUST_AGENT, self.settings.default_trust)
        slate = build_slate(
            book,
            active,
            current,
            age_of=lambda written: self._age(written, day),
            cfg=self.settings,
            mandate=self.mandate,
            universe=self.universe_members(ctx),
            sectors={symbol: _sector(ctx, symbol) for symbol in sorted(symbols)},
            trust=trust,
            sessions_per_year=self._sessions_per_year,
        )
        status: PMStatus = "skipped"
        answer: PMDraft | None = None
        error: str | None = None
        if slate.candidates or slate.holds:
            inputs = {
                "slate": slate,
                "book": book,
                "pnl": self.pnl(),
                "outlook": ctx.outlook,
                "mandate": self.mandate,
                "settings": self.settings,
            }
            agent_ctx = AgentContext(ctx.view, run_id=ctx.run_id, memory=ctx.memory, inputs=inputs)
            try:
                out = self._pm.run(agent_ctx)
            except LLMError as exc:  # fail safe (R7): no new risk; forced exits still stand
                status, error = "failed", str(exc)
                _log.error("pod.pm_failed", pod=self.pod_id, as_of=day.isoformat(), error=error)
            else:
                answer = out.output
                status = "low_quality" if out.low_quality else "ok"
        proposal, clips = decide(
            self.pod_id,
            day,
            slate,
            answer,
            status=status,
            mandate=self.mandate,
            cfg=self.settings,
            trust=trust,
            sessions_per_year=self._sessions_per_year,
        )
        details = {
            "pm_status": status,
            "pm_error": error,
            "trust": trust,
            "forced_exits": dict(slate.forced_exits),
            "candidates": [c.ticker for c in slate.candidates],
            "ineligible": dict(slate.ineligible),
        }
        return ProposalReport(proposal=proposal, clips=clips, details=details)


def _sector(ctx: PodContext, symbol: str) -> str | None:
    """The GICS sector of `symbol` through the view (None when it is not known)."""
    try:
        return ctx.view.sector(symbol)
    except DataError:
        return None


def fundamental_ls_factory(gateway: LLMGateway, **agent_kwargs: Any) -> "PodFactory":
    """A `PodFactory` for the Fundamental L/S pod: its PM on `gateway` with `agent_kwargs`
    (traces, audit, clock, prompts), the pod recording its proposals in the same `audit`, and
    `quant.features.sessions_per_year` to annualise."""

    def build(pod_id: str, config: PodConfig, atlas: AtlasConfig) -> Pod:
        pm = FundamentalPM(gateway, config=atlas, **agent_kwargs)
        return FundamentalLSPod(
            pod_id,
            config,
            pm,
            calendar=TradingCalendar(config=atlas.calendar),
            sessions_per_year=atlas.quant.features.sessions_per_year,
            audit=agent_kwargs.get("audit"),
        )

    return build


__all__ = [
    "MEMORY_QUERY",
    "TRUST_AGENT",
    "Candidate",
    "FundamentalLSPod",
    "FundamentalPM",
    "Hold",
    "PMAction",
    "PMDecision",
    "PMDraft",
    "PMStatus",
    "Slate",
    "annualised",
    "build_slate",
    "confidence_of",
    "decide",
    "fundamental_ls_factory",
    "pm_evidence",
    "pm_problems",
    "select_opens",
    "thesis_evidence_id",
    "view_from_thesis",
]
