"""The Fundamental Long/Short pod (Stage 38, plan D5–D7): LLM theses into views.

DRAFT (part 1, never run). See plan.md R1–R8, D5–D7. Pieces:

- pure rules: `annualised`, `confidence_of`, `view_from_thesis`, `build_slate`, `select_opens`,
  `decide` (forced exits, the model's choices, max names, pairing, fail-safe statuses);
- `PMDecision` / `PMDraft`: what the PM model writes (choices only, no numbers);
- `FundamentalPM(BaseAgent[PMDraft])`: deep tier, no tools, prompt `pod_fundamental_ls.j2`;
- `FundamentalLSPod(Pod)`: reads the registry point in time, builds the slate, calls the PM only
  when there is something to decide, decides.
"""

import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, timedelta
from enum import StrEnum
from typing import Any, ClassVar, Literal

from atlas.agents.base import BaseAgent
from atlas.agents.context import AgentContext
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
from atlas.core.calendar import TradingCalendar
from atlas.core.config import AtlasConfig, PodConfig, PodMandate, PodPMConfig
from atlas.core.errors import ConfigError, DataError, LLMError
from atlas.core.logging import get_logger
from atlas.core.types import Direction, Evidence, InvestmentThesis, PodProposal, ThesisStatus, View
from atlas.core.types.base import AtlasModel, NonEmptyStr
from atlas.core.types.instruments import Symbol

_log = get_logger(__name__)

TRADING_DAYS_PER_YEAR = 252  # TODO(part 2): read from config if a key exists (grep found none)
TRUST_AGENT = "research_director"
"""Whose trust scales a thesis' conviction (R1)."""
MEMORY_QUERY = "fundamental long/short pod decisions: which theses to open, hold or exit"
RECALLED: tuple[MemoryKind, ...] = ("lesson", "episode")
TOLERANCE = 1e-9
PMStatus = Literal["ok", "low_quality", "failed", "skipped"]


def annualised(p50: float, horizon_days: int) -> float:
    """The annual simple return of a horizon return `p50` over `horizon_days` trading days:
    `(1 + p50) ** (252 / horizon_days) - 1` (the `View` contract's formula, R3)."""
    return (1.0 + p50) ** (TRADING_DAYS_PER_YEAR / horizon_days) - 1.0


def confidence_of(conviction: float, trust: float) -> float:
    """View confidence = conviction x trust, capped at 1 (R1)."""
    return min(1.0, conviction * trust)


def view_from_thesis(thesis: InvestmentThesis, trust: float) -> View:
    return View(
        ticker=thesis.ticker,
        exp_return=annualised(thesis.exp_return.p50, thesis.horizon_days),
        confidence=confidence_of(thesis.conviction, trust),
        horizon_days=thesis.horizon_days,
    )


@dataclass(frozen=True)
class Candidate:
    """An ACTIVE non-FLAT thesis the pod may open (`flip`: on a name held the other way)."""

    record: ThesisRecord
    confidence: float
    sector: str | None
    age: int
    flip: bool = False

    @property
    def ticker(self) -> str:
        return self.record.thesis.ticker

    @property
    def side(self) -> int:
        return self.record.thesis.direction.sign


@dataclass(frozen=True)
class Hold:
    """A held name whose ACTIVE thesis points the way it is held."""

    record: ThesisRecord
    weight: float
    confidence: float
    sector: str | None

    @property
    def ticker(self) -> str:
        return self.record.thesis.ticker

    @property
    def side(self) -> int:
        return 1 if self.weight > 0 else -1


@dataclass(frozen=True)
class Slate:
    holds: tuple[Hold, ...] = ()
    forced_exits: Mapping[str, str] = field(default_factory=dict)
    candidates: tuple[Candidate, ...] = ()
    ineligible: Mapping[str, str] = field(default_factory=dict)


def _open_problem(
    record: ThesisRecord, *, age: int, cfg: PodPMConfig, mandate: PodMandate, universe: frozenset[str]
) -> str | None:
    t = record.thesis
    if t.ticker not in universe:
        return "outside the pod universe"
    if (t.direction is Direction.LONG and not mandate.long_allowed) or (
        t.direction is Direction.SHORT and not mandate.short_allowed
    ):
        return f"{t.direction.value} not allowed by the mandate"
    if t.conviction < cfg.min_conviction_open - TOLERANCE:
        return f"conviction {t.conviction:.2f} below {cfg.min_conviction_open:.2f}"
    if age > cfg.max_open_age_days:
        return f"thesis {age} sessions old, over {cfg.max_open_age_days}"
    return None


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
) -> Slate:
    """Holds, forced exits, candidates and ineligible names (R6, D5)."""
    holds: list[Hold] = []
    forced: dict[str, str] = {}
    candidates: list[Candidate] = []
    ineligible: dict[str, str] = {}

    def consider(record: ThesisRecord, *, flip: bool) -> str | None:
        age = age_of(record.thesis.as_of)
        problem = _open_problem(record, age=age, cfg=cfg, mandate=mandate, universe=universe)
        if problem is None:
            candidates.append(
                Candidate(
                    record,
                    confidence_of(record.thesis.conviction, trust),
                    sectors.get(record.thesis.ticker),
                    age,
                    flip,
                )
            )
        return problem

    for symbol in sorted(book.held):
        record = current.get(symbol)
        side = book.side(symbol)
        if record is None:
            forced[symbol] = "no thesis"
        elif record.status is not ThesisStatus.ACTIVE:
            forced[symbol] = f"thesis {record.status.value}"
        elif record.thesis.direction is Direction.FLAT:
            forced[symbol] = "thesis is FLAT"
        elif record.thesis.direction.sign == side:
            holds.append(
                Hold(record, book.weights[symbol], confidence_of(record.thesis.conviction, trust),
                     sectors.get(symbol))
            )  # fmt: skip
        else:
            problem = consider(record, flip=True)
            if problem is not None:
                forced[symbol] = f"thesis flipped to {record.thesis.direction.value}; cannot open: {problem}"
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
    return Slate(tuple(holds), forced, tuple(candidates), ineligible)


def select_opens(
    chosen: Sequence[Candidate], holds: Sequence[Hold], *, slots: int, pair: bool
) -> tuple[tuple[Candidate, ...], tuple[Candidate, ...]]:
    """(opened, left out) when only `slots` names fit (D5: pairs first when `pair`)."""
    ranked = sorted(chosen, key=lambda c: (-c.confidence, c.ticker))
    if len(ranked) <= slots:
        return tuple(ranked), ()
    units: list[tuple[int, float, str, tuple[Candidate, ...]]] = []
    if pair:
        paired: set[str] = set()
        sectors = sorted({c.sector for c in ranked if c.sector is not None})
        for sector in sectors:
            longs = [c for c in ranked if c.sector == sector and c.side > 0]
            shorts = [c for c in ranked if c.sector == sector and c.side < 0]
            for lo, sh in zip(longs, shorts, strict=False):
                units.append((0, -min(lo.confidence, sh.confidence), min(lo.ticker, sh.ticker), (lo, sh)))
                paired |= {lo.ticker, sh.ticker}
        for c in ranked:
            if c.ticker in paired:
                continue
            hedged = any(h.sector == c.sector and h.side == -c.side for h in holds if c.sector)
            units.append((0 if hedged else 1, -c.confidence, c.ticker, (c,)))
    else:
        units = [(1, -c.confidence, c.ticker, (c,)) for c in ranked]
    units.sort(key=lambda u: (u[0], u[1], u[2]))
    opened: list[Candidate] = []
    left = slots
    for unit in units:
        if len(unit[3]) <= left:
            opened.extend(unit[3])
            left -= len(unit[3])
    names = {c.ticker for c in opened}
    return tuple(opened), tuple(c for c in ranked if c.ticker not in names)


class PMAction(StrEnum):
    OPEN = "OPEN"
    SKIP = "SKIP"
    HOLD = "HOLD"
    EXIT = "EXIT"


class PMDecision(AtlasModel):
    """One choice: OPEN or SKIP for a candidate, HOLD or EXIT for a held name, with a reason
    and the ids of the evidence it rests on."""

    ticker: Symbol
    action: PMAction
    reason: NonEmptyStr
    evidence_ids: tuple[NonEmptyStr, ...]


class PMDraft(AtlasModel):
    """The PM's answer: one decision per listed name, and the book-level rationale."""

    decisions: tuple[PMDecision, ...] = ()
    rationale: NonEmptyStr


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
) -> tuple[PodProposal, tuple[Clip, ...]]:
    """The proposal from the slate and the PM's choices (R6, R7, D5)."""
    decisions: dict[str, PMDecision] = {}
    for d in draft.decisions if draft else ():
        decisions.setdefault(d.ticker, d)
    exits = dict(slate.forced_exits)
    kept: list[Hold] = []
    for hold in slate.holds:
        d = decisions.get(hold.ticker)
        if d is not None and d.action is PMAction.EXIT:
            exits[hold.ticker] = f"PM: {d.reason}"
        else:
            kept.append(hold)
    chosen = (
        [c for c in slate.candidates if (d := decisions.get(c.ticker)) and d.action is PMAction.OPEN]
        if status == "ok"
        else []
    )
    slots = max(0, mandate.max_names - len(kept))
    opened, left_out = select_opens(chosen, kept, slots=slots, pair=cfg.pair_within_sector)
    clips = tuple(
        Clip(c.ticker, MandateRule.POD_RULE, f"chosen to open but no slot left ({mandate.max_names} names)")
        for c in left_out
    )
    opened_names = {c.ticker for c in opened}
    for c in slate.candidates:
        if c.flip and c.ticker not in opened_names:
            exits[c.ticker] = f"thesis flipped to {c.record.thesis.direction.value}; not opened"
    views = [view_from_thesis(h.record.thesis, trust) for h in kept]
    views += [view_from_thesis(c.record.thesis, trust) for c in opened]
    parts = [draft.rationale.strip()] if draft else [f"PM {status}: no new positions."]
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


_SLUG = re.compile(r"[^A-Za-z0-9_.:/\-]+")


def _slug(text: str) -> str:
    return _SLUG.sub("_", text.strip()).strip("_") or "unknown"


def thesis_evidence_id(record: ThesisRecord) -> str:
    return f"thesis:{record.thesis.id}:v{record.version}"


# --- the PM agent (DRAFT: prompt file `pod_fundamental_ls.j2` still to write) -----------------


class FundamentalPM(BaseAgent[PMDraft]):
    """The Fundamental L/S PM (deep tier, no tools): chooses among the slate (R7).

    Inputs: `slate` (Slate), `book` (PodBook), `pnl` (PodPnL | None), `outlook` (value or
    None), `pod_id` (str), `mandate` (PodMandate), `settings` (PodPMConfig)."""

    name = "fundamental_ls_pm"
    tier = "deep"
    output_schema = PMDraft
    prompt_template = "pod_fundamental_ls.j2"
    tools: ClassVar[tuple[str, ...]] = ()

    def prepare(self, ctx: AgentContext) -> AgentContext:
        missing = [k for k in ("slate", "book", "pod_id", "mandate", "settings") if k not in ctx.inputs]
        if missing:
            raise ConfigError(f"{self.name} needs inputs {missing}")
        stamp = ctx.as_of.cutoff - timedelta(microseconds=1)
        slate: Slate = ctx.inputs["slate"]
        book: PodBook = ctx.inputs["book"]
        items: list[Evidence] = []
        records = [h.record for h in slate.holds] + [c.record for c in slate.candidates]
        for r in records:
            t = r.thesis
            d = t.exp_return
            text = (
                f"Thesis on {t.ticker} (version {r.version}, written {t.as_of.isoformat()}): "
                f"{t.direction.value}, conviction {t.conviction:.2f}; return over {t.horizon_days} "
                f"sessions p10 {d.p10:+.3f}, p50 {d.p50:+.3f}, p90 {d.p90:+.3f}; kill criteria: "
                + "; ".join(t.kill_criteria) + f". Rationale: {r.note[:600]}"
            )
            items.append(Evidence(id=thesis_evidence_id(r), source="thesis_registry", as_of=stamp, text=text))
        for symbol, weight in book.weights.items():
            items.append(Evidence(id=f"book:{symbol}", source="pod_book", as_of=stamp,
                                  text=f"The pod holds {symbol} {'long' if weight > 0 else 'short'} at {abs(weight):.2%} of NAV."))  # fmt: skip
        outlook, low = outlook_of(ctx.inputs.get("outlook"))
        if outlook is not None:
            if low:
                items.append(Evidence(id="macro:outlook", source="macro_outlook", as_of=stamp,
                    text="The macro outlook of the day failed its checks (low quality): its sector "
                         "tilts and asset views are withheld. Its regime summary, unreliable: "
                         + outlook.regime_summary))  # fmt: skip
            else:
                items.append(Evidence(id="macro:outlook", source="macro_outlook", as_of=stamp,
                    text=f"Macro outlook: {outlook.regime_summary} Risk appetite {outlook.risk_appetite:.2f}."))  # fmt: skip
                for sector, tilt in sorted(outlook.sector_tilts.items()):
                    items.append(Evidence(id=f"macro:tilt:{_slug(sector)}", source="macro_outlook",
                        as_of=stamp, text=f"Macro sector tilt for {sector}: {tilt:+.2f} (-1 to +1)."))  # fmt: skip
        pnl: PodPnL | None = ctx.inputs.get("pnl")
        pnl_text = (
            "The pod has no P&L history yet."
            if pnl is None
            else f"Pod P&L since inception {pnl.pnl:,.0f}; drawdown from its high-water mark {pnl.drawdown:.1%}."
        )
        items.append(Evidence(id="pod:pnl", source="pod_pnl", as_of=stamp, text=pnl_text))
        return AgentContext(ctx.view, run_id=ctx.run_id, memory=ctx.memory,
                            inputs={**ctx.inputs, "evidence": items, "outlook_low_quality": low})  # fmt: skip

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
        return {
            "candidates": [
                {"ticker": c.ticker, "direction": c.record.thesis.direction.value,
                 "conviction": c.record.thesis.conviction, "sector": c.sector or "unknown",
                 "flip": c.flip, "evidence_id": thesis_evidence_id(c.record)}
                for c in slate.candidates
            ],  # fmt: skip
            "holds": [
                {"ticker": h.ticker, "side": "long" if h.side > 0 else "short",
                 "weight": abs(h.weight), "conviction": h.record.thesis.conviction,
                 "sector": h.sector or "unknown", "evidence_id": thesis_evidence_id(h.record)}
                for h in slate.holds
            ],  # fmt: skip
            "forced_exits": sorted(slate.forced_exits.items()),
            "max_names": mandate.max_names,
            "slots": max(0, mandate.max_names - len(slate.holds)),
            "settings": settings.model_dump(),
            "outlook_low_quality": ctx.inputs["outlook_low_quality"],
            "memories": memories,
        }

    def check_output(self, ctx: AgentContext, output: PMDraft) -> Sequence[str]:
        slate: Slate = ctx.inputs["slate"]
        settings: PodPMConfig = ctx.inputs["settings"]
        kinds = {c.ticker: "candidate" for c in slate.candidates} | {h.ticker: "hold" for h in slate.holds}
        allowed = {"candidate": (PMAction.OPEN, PMAction.SKIP), "hold": (PMAction.HOLD, PMAction.EXIT)}
        problems: list[str] = []
        seen: set[str] = set()
        for d in output.decisions:
            if d.ticker not in kinds:
                problems.append(f"{d.ticker} is not a listed candidate or holding; decide only on listed names.")
            elif d.ticker in seen:
                problems.append(f"{d.ticker} is decided more than once; give one decision per name.")
            elif d.action not in allowed[kinds[d.ticker]]:
                options = " or ".join(a.value for a in allowed[kinds[d.ticker]])
                problems.append(f"{d.ticker} is a {kinds[d.ticker]}: its action must be {options}.")
            seen.add(d.ticker)
        missing = sorted(set(kinds) - seen)
        if missing:
            problems.append("Decide on every listed name; missing: " + ", ".join(missing) + ".")
        if len(output.rationale) > settings.rationale_max_chars:
            problems.append(f"The rationale is longer than {settings.rationale_max_chars} characters.")
        return problems


class FundamentalLSPod(Pod):
    """The Fundamental Long/Short pod (D7)."""

    def __init__(
        self,
        pod_id: str,
        config: PodConfig,
        pm: FundamentalPM,
        *,
        calendar: TradingCalendar,
        **kwargs: Any,
    ) -> None:
        if config.pm is None:
            raise ConfigError(f"pod {pod_id!r} needs a `pm` section (PodPMConfig)")
        super().__init__(pod_id, config, **kwargs)
        self._pm = pm
        self._calendar = calendar

    @property
    def settings(self) -> PodPMConfig:
        assert self.config.pm is not None
        return self.config.pm

    def draft(self, ctx: PodContext) -> ProposalReport:
        if ctx.registry is None:
            raise ConfigError(f"{self.pod_id}: the Fundamental L/S pod needs a thesis registry")
        day = ctx.day
        book = self.book_on(day)
        universe = self.universe_members(ctx)
        active = ctx.registry.active(as_of=day)
        current = {s: ctx.registry.current(s, as_of=day) for s in book.held}
        symbols = {r.thesis.ticker for r in active} | set(book.held)
        sectors = {s: _sector(ctx, s) for s in symbols}
        trust = ctx.trust.get(TRUST_AGENT, self.settings.default_trust)

        def age_of(written: date) -> int:
            return len(self._calendar.sessions(written + timedelta(days=1), day)) if written < day else 0

        slate = build_slate(book, active, current, age_of=age_of, cfg=self.settings,
                            mandate=self.mandate, universe=universe, sectors=sectors, trust=trust)  # fmt: skip
        status: PMStatus = "skipped"
        draft: PMDraft | None = None
        error: str | None = None
        if slate.candidates or slate.holds:
            inputs = {"slate": slate, "book": book, "pnl": self.pnl(), "outlook": ctx.outlook,
                      "pod_id": self.pod_id, "mandate": self.mandate, "settings": self.settings}  # fmt: skip
            try:
                out = self._pm.run(AgentContext(ctx.view, run_id=ctx.run_id, memory=ctx.memory, inputs=inputs))
            except LLMError as exc:  # fail safe (R7): no new risk, forced exits still stand
                status, error = "failed", str(exc)
                _log.error("pod.pm_failed", pod=self.pod_id, as_of=day.isoformat(), error=error)
            else:
                draft = out.output
                status = "low_quality" if out.low_quality else "ok"
        proposal, clips = decide(self.pod_id, day, slate, draft, status=status,
                                 mandate=self.mandate, cfg=self.settings, trust=trust)  # fmt: skip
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
    try:
        return ctx.view.sector(symbol)
    except DataError:
        return None


def fundamental_ls_factory(gateway: Any, **agent_kwargs: Any) -> Callable[[str, PodConfig, AtlasConfig], Pod]:
    """A `PodFactory` for the Fundamental L/S pod with its PM on `gateway`."""

    def build(pod_id: str, config: PodConfig, atlas: AtlasConfig) -> Pod:
        pm = FundamentalPM(gateway, config=atlas, **agent_kwargs)
        return FundamentalLSPod(pod_id, config, pm, calendar=TradingCalendar(config=atlas.calendar))

    return build


__all__ = [
    "Candidate", "FundamentalLSPod", "FundamentalPM", "Hold", "PMAction", "PMDecision",
    "PMDraft", "Slate", "annualised", "build_slate", "confidence_of", "decide",
    "fundamental_ls_factory", "select_opens", "view_from_thesis",
]  # fmt: skip
_ = math  # placeholder import (remove in part 2)
