"""The Global Macro pod (Stage 40, plan R9-R14, D4-D5): macro views and trend into ETF views.

The pod's universe is the `macro_etfs` list. Code decides every number and every rule; the PM
model (deep tier) only chooses a side, a conviction and a hedge flag per ETF (spec §3
principle 1):

- `build_macro_slate` lists every ETF of the universe that can be sized (a positive annualised
  vol, Stage 15 `quant.alpha.tsmom.vol_feature`) with its Stage 22 TSMOM trend (blend `b` in
  [-1, 1] and the trend's own expected return), the macro economist's view on it (only from an
  outlook that passed its checks: Codex A8), the pod's held side and, for a listed hedge, its
  correlation to the fund benchmark (`hedge_correlations`); an ETF without a vol is
  `ineligible` (a held one is a forced exit);
- the PM answers LONG, SHORT or NONE with a conviction in [0, 1] and a `hedge` flag per ETF;
- `decide_macro` turns the answer into views (`macro_view`: `exp_return = side x
  sharpe_prior x vol x conviction`, the TSMOM prior, so a full-conviction view equals a
  unanimous trend; `confidence = conviction x trust`, capped at 1; `horizon_days =
  view_horizon_days`) and enforces the **trend-conflict rule**: a view against a strong trend
  (`|b| >= strong_trend`) needs a conviction of at least `against_trend_min_conviction`, or it
  is dropped (a `pod_rule` clip; a held ETF then exits). A hedge flag stands only on a listed
  hedge whose correlation to the benchmark is at most `hedge_max_corr`; the proposal carries
  the note. NONE on a held ETF exits it.
- **Fail safe** (R13): when the PM failed or its answer stayed `low_quality`, nothing new
  opens; a held ETF keeps a view only where its trend points the way it is held (the trend's
  own numbers: TSMOM `exp_return`, confidence `|b|`), else it exits; the NONE answers of a
  `low_quality` answer still exit (exits add no risk).

Units: `vol` and every `exp_return` are annualised fractions; weights are fractions of NAV;
horizons are trading days; correlations are of simple daily returns.
"""

import math
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from enum import StrEnum
from typing import TYPE_CHECKING, Any, ClassVar, Literal

import numpy as np
import pandas as pd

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
from atlas.core.audit import AuditLog
from atlas.core.config import AlphaTSMOMConfig, AtlasConfig, GlobalMacroPodConfig, PodConfig
from atlas.core.errors import ConfigError, DataError, LLMError
from atlas.core.logging import get_logger
from atlas.core.types import AssetView, Evidence, MacroOutlook, PodProposal, View
from atlas.core.types.base import AtlasModel, FrozenDict, NonEmptyStr, UnitInterval
from atlas.core.types.instruments import Symbol
from atlas.data.view import DataView
from atlas.llm import LLMGateway
from atlas.quant.alpha.tsmom import TSMOMModel
from atlas.quant.features import compute_features
from atlas.quant.regime import regime_at
from atlas.quant.regime.state import RegimeState

if TYPE_CHECKING:
    from atlas.agents.pods.registry import PodFactory

_log = get_logger(__name__)

TOLERANCE = 1e-9
"""Slack on the trend and conviction thresholds for float rounding (a blend or a conviction of
exactly the threshold counts as reaching it)."""

MIN_CORR_COVERAGE = 0.8
"""The least share of the correlation window's sessions with both returns present for a
hedge's correlation to be computed (fewer: unknown, so the hedge flag cannot stand)."""

MacroStatus = Literal["ok", "low_quality", "failed", "skipped"]
"""How the PM run went (as the Fundamental L/S pod's `PMStatus`): `ok`; `low_quality` (checks
still failing after the repair turn); `failed` (an `LLMError`); `skipped` (no ETF to decide)."""


# --- the slate ------------------------------------------------------------------------------


@dataclass(frozen=True)
class TrendRow:
    """An ETF's Stage 22 TSMOM trend: `blend` (b, the mean sign of the lookback returns, in
    [-1, 1]) and `exp_return` (the trend's own annualised expected return, `sharpe_prior x vol
    x b`)."""

    blend: float
    exp_return: float

    @property
    def side(self) -> int:
        """+1 for an up trend, -1 for a down trend, 0 for none."""
        return (self.blend > 0) - (self.blend < 0)

    @property
    def strength(self) -> float:
        """|b|: the agreement of the lookbacks."""
        return abs(self.blend)


@dataclass(frozen=True)
class MacroItem:
    """One ETF the PM decides on: its annualised `vol` (> 0), its `trend` (None without a
    TSMOM row), the macro economist's view on it (`economist`; None when there is none or the
    outlook failed its checks), the pod's `held` weight (0 when not held), whether it is a
    listed `hedge`, its correlation of daily returns to the benchmark (`hedge_corr`, hedges
    only; None when unknown) and whether a hedge flag may stand (`hedge_allowed`)."""

    ticker: str
    vol: float
    trend: TrendRow | None = None
    economist: AssetView | None = None
    held: float = 0.0
    hedge: bool = False
    hedge_corr: float | None = None
    hedge_allowed: bool = False

    @property
    def held_side(self) -> int:
        """+1 when held long, -1 short, 0 when not held."""
        return (self.held > 0) - (self.held < 0)


@dataclass(frozen=True)
class MacroSlate:
    """What a decision starts from: the decidable `items` (by ticker), the `ineligible` ETFs
    (ticker -> why; a held one is a forced exit), the held ones among them (`forced_exits`),
    whether the outlook failed its checks (`outlook_low_quality`) and the hedge correlation
    window and bound the notes quote."""

    items: tuple[MacroItem, ...] = ()
    ineligible: Mapping[str, str] = field(default_factory=lambda: FrozenDict({}))
    forced_exits: Mapping[str, str] = field(default_factory=lambda: FrozenDict({}))
    outlook_low_quality: bool = False
    hedge_corr_window: int = 0
    hedge_max_corr: float = 0.0

    def item(self, ticker: str) -> MacroItem | None:
        """The item of `ticker`, or None when it is not on the slate."""
        return next((i for i in self.items if i.ticker == ticker), None)


NO_VOL = "no volatility: cannot be sized"


def build_macro_slate(
    *,
    members: Collection[str],
    book: PodBook,
    trends: Mapping[str, TrendRow],
    vols: Mapping[str, float],
    outlook: MacroOutlook | None,
    outlook_low_quality: bool,
    hedges: Collection[str],
    hedge_corrs: Mapping[str, float | None],
    cfg: GlobalMacroPodConfig,
) -> MacroSlate:
    """The slate of the universe `members` (module docstring): an ETF is listed when its vol
    is finite and positive, else ineligible; the economist's first view on each ETF is shown
    unless the outlook failed its checks; listed `hedges` carry their correlation."""
    views: dict[str, AssetView] = {}
    if outlook is not None and not outlook_low_quality:
        for view in outlook.asset_views:
            views.setdefault(view.etf, view)
    hedge_set = frozenset(hedges)
    items: list[MacroItem] = []
    ineligible: dict[str, str] = {}
    for ticker in sorted(set(members)):
        vol = vols.get(ticker)
        if vol is None or not math.isfinite(vol) or vol <= 0:
            ineligible[ticker] = NO_VOL
            continue
        is_hedge = ticker in hedge_set
        corr = hedge_corrs.get(ticker) if is_hedge else None
        items.append(
            MacroItem(
                ticker=ticker,
                vol=float(vol),
                trend=trends.get(ticker),
                economist=views.get(ticker),
                held=book.weights.get(ticker, 0.0),
                hedge=is_hedge,
                hedge_corr=corr,
                hedge_allowed=is_hedge
                and corr is not None
                and corr <= cfg.hedge_max_corr + TOLERANCE,
            )
        )
    forced = {t: r for t, r in ineligible.items() if t in book.held}
    return MacroSlate(
        items=tuple(items),
        ineligible=FrozenDict(ineligible),
        forced_exits=FrozenDict(forced),
        outlook_low_quality=outlook_low_quality,
        hedge_corr_window=cfg.hedge_corr_window,
        hedge_max_corr=cfg.hedge_max_corr,
    )


def hedge_correlations(
    returns: pd.DataFrame, *, benchmark: str, hedges: Collection[str], window: int
) -> dict[str, float | None]:
    """Each hedge's correlation of simple daily returns with `benchmark` over the last
    `window` rows of `returns` (index day, one column per symbol): the sessions where both
    returns are present, at least `MIN_CORR_COVERAGE x window` of them; None when there are
    fewer, a column is missing or either series is flat."""
    out: dict[str, float | None] = {}
    tail = returns.tail(window)
    for hedge in hedges:
        if benchmark not in tail.columns or hedge not in tail.columns:
            out[hedge] = None
            continue
        pair = tail[[benchmark, hedge]].astype("float64").dropna()
        if len(tail) < window or len(pair) < MIN_CORR_COVERAGE * window:
            out[hedge] = None
            continue
        if pair[benchmark].std() == 0 or pair[hedge].std() == 0:
            out[hedge] = None
            continue
        corr = float(pair[benchmark].corr(pair[hedge]))
        out[hedge] = corr if math.isfinite(corr) else None
    return out


# --- the rules ------------------------------------------------------------------------------


def against_strong_trend(side: int, trend: TrendRow | None, *, strong: float) -> bool:
    """Whether a view on `side` (+1 long, -1 short) goes against a strong trend: the trend's
    |b| is at least `strong` and points the other way. No trend row is no strong trend."""
    if side == 0 or trend is None:
        return False
    return trend.strength >= strong - TOLERANCE and trend.side == -side


def macro_view(
    ticker: str,
    *,
    side: int,
    conviction: float,
    vol: float,
    trust: float,
    horizon_days: int,
    sharpe_prior: float,
) -> View:
    """The view the PM's choice gives (plan R10): `exp_return = side x sharpe_prior x vol x
    conviction` (annualised), `confidence = conviction x trust` capped at 1, `horizon_days`."""
    return View(
        ticker=ticker,
        exp_return=side * sharpe_prior * vol * conviction,
        confidence=min(1.0, conviction * trust),
        horizon_days=horizon_days,
    )


def trend_view(item: MacroItem, *, horizon_days: int) -> View:
    """The fail-safe view of a held ETF its trend supports (plan R13): the trend's own
    expected return and |b| as the confidence."""
    assert item.trend is not None
    return View(
        ticker=item.ticker,
        exp_return=item.trend.exp_return,
        confidence=min(1.0, item.trend.strength),
        horizon_days=horizon_days,
    )


# --- the PM's answer -----------------------------------------------------------------------------


class MacroAction(StrEnum):
    """The PM's choice on one ETF: a LONG or SHORT view, or NONE (no view; exits a held ETF)."""

    LONG = "LONG"
    SHORT = "SHORT"
    NONE = "NONE"

    @property
    def side(self) -> int:
        """+1, -1 or 0."""
        return {"LONG": 1, "SHORT": -1, "NONE": 0}[self.value]


class MacroDecision(AtlasModel):
    """One choice on one listed ETF: the action, a conviction in [0, 1] (0 with NONE), whether
    the PM means it as a hedge of the fund's equity risk, a reason and the evidence ids."""

    etf: Symbol
    action: MacroAction
    conviction: UnitInterval
    hedge: bool = False
    reason: NonEmptyStr
    evidence_ids: tuple[NonEmptyStr, ...]


class MacroDraft(AtlasModel):
    """The PM's answer: one decision per listed ETF, and the book-level rationale. It carries
    no return or size: code computes them (plan R10)."""

    decisions: tuple[MacroDecision, ...] = ()
    rationale: NonEmptyStr


# --- the decision --------------------------------------------------------------------------------


def _clip_text(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _fail_safe(
    item: MacroItem, cfg: GlobalMacroPodConfig, status: str
) -> tuple[View | None, str | None]:
    """A held item's view under the fail-safe rule, or the reason it exits."""
    if item.trend is not None and item.trend.side == item.held_side:
        return trend_view(item, horizon_days=cfg.view_horizon_days), None
    return None, f"fail safe (PM {status}): the trend does not support the held side"


def decide_macro(
    pod_id: str,
    day: date,
    slate: MacroSlate,
    draft: MacroDraft | None,
    *,
    status: MacroStatus | str,
    cfg: GlobalMacroPodConfig,
    trust: float,
    sharpe_prior: float,
) -> tuple[PodProposal, tuple[Clip, ...], dict[str, Any]]:
    """The proposal from `slate` and the PM's `draft` (module docstring), the pod-rule clips
    (views dropped by the trend-conflict rule, hedge flags dropped) and the details (`hedges`:
    ticker -> correlation of the flags that stand; `against_trend`: the ETFs dropped by the
    rule). The first decision on an ETF counts; one on an ETF not listed changes nothing."""
    decisions: dict[str, MacroDecision] = {}
    for decision in draft.decisions if draft is not None else ():
        decisions.setdefault(decision.etf, decision)
    exits: dict[str, str] = dict(slate.forced_exits)
    views: list[View] = []
    clips: list[Clip] = []
    hedges: dict[str, float] = {}
    against: list[str] = []
    for item in slate.items:
        choice = decisions.get(item.ticker)
        if choice is not None and choice.action is MacroAction.NONE:
            if item.held_side:
                exits[item.ticker] = f"PM: {choice.reason}"
            continue
        if status != "ok" or choice is None:
            if item.held_side:
                view, reason = _fail_safe(item, cfg, status if status != "ok" else "undecided")
                if view is not None:
                    views.append(view)
                else:
                    exits[item.ticker] = str(reason)
            continue
        side = choice.action.side
        if choice.conviction <= 0:
            if item.held_side:
                exits[item.ticker] = f"PM: {choice.reason}"
            continue
        if (
            against_strong_trend(side, item.trend, strong=cfg.strong_trend)
            and choice.conviction < cfg.against_trend_min_conviction - TOLERANCE
        ):
            assert item.trend is not None
            name = "long" if side > 0 else "short"
            clips.append(
                Clip(
                    item.ticker,
                    MandateRule.POD_RULE,
                    f"{name} view against a strong trend (blend {item.trend.blend:+.2f}) needs "
                    f"conviction >= {cfg.against_trend_min_conviction:.2f}, got "
                    f"{choice.conviction:.2f}: dropped",
                )
            )
            against.append(item.ticker)
            if item.held_side:
                exits[item.ticker] = "view against a strong trend dropped"
            continue
        views.append(
            macro_view(
                item.ticker,
                side=side,
                conviction=choice.conviction,
                vol=item.vol,
                trust=trust,
                horizon_days=cfg.view_horizon_days,
                sharpe_prior=sharpe_prior,
            )
        )
        if choice.hedge:
            if item.hedge_allowed:
                assert item.hedge_corr is not None
                hedges[item.ticker] = item.hedge_corr
            else:
                clips.append(Clip(item.ticker, MandateRule.POD_RULE, _hedge_problem(item, slate)))
    parts: list[str] = []
    if draft is not None:
        parts.append(_clip_text(draft.rationale.strip(), cfg.rationale_max_chars))
    if status != "ok":
        parts.append(f"PM {status}: no new views; holds kept only where the trend supports them.")
    if hedges:
        parts.append(
            "Hedges: "
            + "; ".join(
                f"hedge {t}: {slate.hedge_corr_window}-session correlation to the benchmark "
                f"{c:+.2f}"
                for t, c in sorted(hedges.items())
            )
        )
    if against:
        parts.append("Against the trend, dropped: " + ", ".join(against))
    if exits:
        parts.append("Exits: " + "; ".join(f"{t} ({r})" for t, r in sorted(exits.items())))
    proposal = PodProposal(
        id=proposal_id_for(pod_id, day),
        pod=pod_id,
        as_of=day,
        views=tuple(sorted(views, key=lambda v: v.ticker)),
        exits=tuple(sorted(exits)),
        rationale="\n".join(parts) or "No views.",
    )
    details = {"hedges": dict(sorted(hedges.items())), "against_trend": against}
    return proposal, tuple(clips), details


def _hedge_problem(item: MacroItem, slate: MacroSlate) -> str:
    if not item.hedge:
        return "hedge flag dropped: not a listed hedge"
    if item.hedge_corr is None:
        return "hedge flag dropped: no correlation to the benchmark"
    return (
        f"hedge flag dropped: correlation to the benchmark {item.hedge_corr:+.2f} above "
        f"{slate.hedge_max_corr:.2f}"
    )


# --- the PM agent --------------------------------------------------------------------------------


MEMORY_QUERY = "global macro pod decisions: ETF views against trend, hedges, regime"
"""What the PM recalls lessons and its own episodes by."""

RECALLED: tuple[MemoryKind, ...] = ("lesson", "episode")
REQUIRED_INPUTS = ("slate", "book", "settings")


def trend_evidence_id(ticker: str) -> str:
    """The evidence id of an ETF's slate item: `trend:<ETF>`."""
    return f"trend:{ticker}"


def _trend_label(trend: TrendRow, strong: float) -> str:
    if trend.side == 0:
        return "flat"
    direction = "up" if trend.side > 0 else "down"
    strength = "strong" if trend.strength >= strong - TOLERANCE else "weak"
    return f"{strength} {direction}"


def _held_text(item: MacroItem) -> str:
    if not item.held_side:
        return "not held"
    side = "long" if item.held_side > 0 else "short"
    return f"held {side} at {abs(item.held):.2%} of NAV"


def _hedge_text(item: MacroItem, slate: MacroSlate) -> str:
    if item.hedge_corr is None:
        return " Listed hedge: correlation to the benchmark unknown (the hedge flag cannot stand)."
    verdict = (
        "the hedge flag may stand"
        if item.hedge_allowed
        else f"above {slate.hedge_max_corr:.2f}: the hedge flag cannot stand"
    )
    return (
        f" Listed hedge: correlation of daily returns to the benchmark over "
        f"{slate.hedge_corr_window} sessions {item.hedge_corr:+.2f} ({verdict})."
    )


def _item_text(item: MacroItem, slate: MacroSlate, strong: float) -> str:
    if item.trend is None:
        trend = f"{item.ticker}: no TSMOM trend (too short a history)"
    else:
        strength, _, direction = _trend_label(item.trend, strong).partition(" ")
        label = "flat" if item.trend.side == 0 else f"{direction}, {strength}"
        trend = (
            f"{item.ticker}: TSMOM trend blend {item.trend.blend:+.2f} ({label}); trend expected "
            f"return {item.trend.exp_return:+.2%} a year"
        )
    text = f"{trend}; annualised vol {item.vol:.1%}; {_held_text(item)}."
    if item.hedge:
        text += _hedge_text(item, slate)
    return text


def regime_text(regime: RegimeState | None, error: str | None) -> str:
    """The regime as one sentence (or why it is unavailable)."""
    if regime is None:
        return f"The regime is unavailable today: {error or 'not given'}."
    quadrant = regime.macro_quadrant or "unknown"
    stress = "on" if regime.stress_flag else "off"
    return (
        f"Regime on {regime.as_of.isoformat()} (data to {regime.data_date.isoformat()}): "
        f"volatility {regime.vol_regime}, trend {regime.trend_regime}, macro quadrant "
        f"{quadrant}, stress flag {stress}, risk scalar {regime.risk_scalar:.2f}."
    )


def macro_evidence(
    slate: MacroSlate,
    book: PodBook,
    *,
    outlook: object,
    regime: RegimeState | None,
    regime_error: str | None,
    pnl: PodPnL | None,
    stamp: datetime,
    strong_trend: float = 0.5,
) -> tuple[list[Evidence], bool]:
    """The evidence the PM is shown (plan R9), all stamped `stamp`, and whether the outlook
    failed its checks (its asset views are then withheld)."""

    def ev(eid: str, source: str, text: str) -> Evidence:
        return Evidence(id=eid, source=source, as_of=stamp, text=text)

    items = [
        ev(trend_evidence_id(i.ticker), "tsmom", _item_text(i, slate, strong_trend))
        for i in slate.items
    ]
    for item in slate.items:
        if item.economist is not None:
            v = item.economist
            items.append(
                ev(
                    f"macro:view:{item.ticker}",
                    "macro_outlook",
                    f"The macro economist's view on {item.ticker}: {v.direction.value}, "
                    f"conviction {v.conviction:.2f}, horizon {v.horizon_days} sessions.",
                )
            )
    for ticker, reason in sorted(slate.ineligible.items()):
        items.append(
            ev(f"ineligible:{ticker}", "pod_slate", f"{ticker} cannot be decided today: {reason}.")
        )
    macro, low_quality = outlook_of(outlook)
    if macro is not None and low_quality:
        items.append(
            ev(
                "macro:outlook",
                "macro_outlook",
                "The macro outlook of the day failed its checks: its asset views are withheld. "
                f"Its regime summary, unreliable: {macro.regime_summary}",
            )
        )
    elif macro is not None:
        items.append(
            ev(
                "macro:outlook",
                "macro_outlook",
                f"Macro outlook: {macro.regime_summary} Risk appetite {macro.risk_appetite:.2f}.",
            )
        )
    items.append(ev("regime", "regime", regime_text(regime, regime_error)))
    pnl_text = (
        "The pod has no P&L history yet."
        if pnl is None
        else (
            f"Pod P&L since inception {pnl.pnl:,.0f}; drawdown from its high-water mark "
            f"{pnl.drawdown:.1%}."
        )
    )
    items.append(ev("pod:pnl", "pod_pnl", pnl_text))
    del book  # the held sides are on the slate items
    return items, low_quality


def macro_problems(
    output: MacroDraft, slate: MacroSlate, settings: GlobalMacroPodConfig
) -> list[str]:
    """What is wrong with the PM's answer (each a sentence the model can act on): an ETF not
    listed, one decided twice, a listed ETF left out, a decision that does not cite its trend
    item, a hedge flag on an ETF that is not a listed hedge, a rationale over the limit."""
    listed = {i.ticker: i for i in slate.items}
    hedges = [h for h in settings.hedges if h in listed]
    problems: list[str] = []
    seen: set[str] = set()
    for d in output.decisions:
        if d.etf not in listed:
            problems.append(f"{d.etf} is not a listed ETF; decide only on listed ETFs.")
            continue
        if d.etf in seen:
            problems.append(f"{d.etf} is decided more than once; give one decision per ETF.")
            continue
        seen.add(d.etf)
        own = trend_evidence_id(d.etf)
        if own not in d.evidence_ids:
            problems.append(f"The decision on {d.etf} must cite its trend item, {own}.")
        if d.hedge and not listed[d.etf].hedge:
            problems.append(
                f"{d.etf} is not a listed hedge; set hedge only on {', '.join(hedges) or 'none'}."
            )
    missing = sorted(set(listed) - seen)
    if missing:
        problems.append("Decide on every listed ETF; missing: " + ", ".join(missing) + ".")
    if len(output.rationale) > settings.rationale_max_chars:
        problems.append(f"The rationale is longer than {settings.rationale_max_chars} characters.")
    return problems


class GlobalMacroPM(BaseAgent[MacroDraft]):
    """The Global Macro PM (deep tier, no tools, prompt `pod_global_macro.j2`): a side, a
    conviction and a hedge flag per listed ETF (plan D5).

    Inputs: `slate` (`MacroSlate`), `book` (`PodBook`), `settings` (`GlobalMacroPodConfig`),
    and optionally `regime` (`RegimeState`), `regime_error` (why it is missing), `pnl`
    (`PodPnL`) and `outlook` (a `MacroOutlook` or a result with `output` and `low_quality`)."""

    name = "global_macro_pm"
    tier = "deep"
    output_schema = MacroDraft
    prompt_template = "pod_global_macro.j2"
    tools: ClassVar[tuple[str, ...]] = ()

    @property
    def audit(self) -> AuditLog | None:
        """Where the agent's `AGENT_REPORT` events go (None: not recorded)."""
        return self._audit

    def prepare(self, ctx: AgentContext) -> AgentContext:
        missing = [key for key in REQUIRED_INPUTS if key not in ctx.inputs]
        if missing:
            raise ConfigError(f"{self.name} needs inputs {missing}")
        settings: GlobalMacroPodConfig = ctx.inputs["settings"]
        evidence, low_quality = macro_evidence(
            ctx.inputs["slate"],
            ctx.inputs["book"],
            outlook=ctx.inputs.get("outlook"),
            regime=ctx.inputs.get("regime"),
            regime_error=ctx.inputs.get("regime_error"),
            pnl=ctx.inputs.get("pnl"),
            stamp=ctx.as_of.cutoff - timedelta(microseconds=1),
            strong_trend=settings.strong_trend,
        )
        extra = {"evidence": evidence, "outlook_low_quality": low_quality}
        return AgentContext(
            ctx.view, run_id=ctx.run_id, memory=ctx.memory, inputs={**ctx.inputs, **extra}
        )

    def gather(self, ctx: AgentContext) -> Sequence[Evidence]:
        return tuple(ctx.inputs["evidence"])

    def prompt_inputs(self, ctx: AgentContext) -> Mapping[str, Any]:
        settings: GlobalMacroPodConfig = ctx.inputs["settings"]
        slate: MacroSlate = ctx.inputs["slate"]
        memories = (
            ctx.recall(self.name, MEMORY_QUERY, settings.memory_k, kinds=RECALLED)
            if settings.memory_k
            else []
        )
        rows = []
        for i in slate.items:
            parts = [
                "no trend"
                if i.trend is None
                else f"trend {i.trend.blend:+.2f} ({_trend_label(i.trend, settings.strong_trend)})",
                f"vol {i.vol:.1%}",
                "not held" if not i.held_side else f"held {'long' if i.held_side > 0 else 'short'}",
            ]
            if i.hedge:
                parts.append(
                    "listed hedge (flag may stand)"
                    if i.hedge_allowed
                    else "listed hedge (flag cannot stand)"
                )
            if i.economist is not None:
                parts.append(
                    f"economist {i.economist.direction.value} {i.economist.conviction:.2f}"
                )
            rows.append({"ticker": i.ticker, "text": ", ".join(parts)})
        return {
            "items": rows,
            "ineligible": sorted(slate.ineligible.items()),
            "strong_trend": settings.strong_trend,
            "min_conviction": settings.against_trend_min_conviction,
            "hedges": ", ".join(settings.hedges) or "none",
            "horizon": settings.view_horizon_days,
            "rationale_max_chars": settings.rationale_max_chars,
            "outlook_low_quality": ctx.inputs["outlook_low_quality"],
            "memories": memories,
        }

    def check_output(self, ctx: AgentContext, output: MacroDraft) -> Sequence[str]:
        return macro_problems(output, ctx.inputs["slate"], ctx.inputs["settings"])


# --- the pod -------------------------------------------------------------------------------------


def etf_trends(
    view: DataView, members: Sequence[str], tsmom: AlphaTSMOMConfig
) -> tuple[dict[str, TrendRow], dict[str, float]]:
    """The TSMOM trend rows of `members` (Stage 22 `TSMOMModel` on the pod's universe) and their
    annualised vols (`tsmom.vol_feature`; NaN when unknown)."""
    if not members:
        return {}, {}
    frame = TSMOMModel(config=tsmom).predict(view)
    trends = {
        str(t): TrendRow(
            blend=float(np.sign(row.score) * row.confidence), exp_return=float(row.exp_return_ann)
        )
        for t, row in frame.iterrows()
    }
    feats = compute_features(view, list(members), [tsmom.vol_feature], history=1)
    last = feats[tsmom.vol_feature].iloc[-1]
    vols = {t: float(last.get(t, math.nan)) for t in members}
    return trends, vols


class GlobalMacroPod(Pod):
    """The Global Macro pod (plan D5): reads the trend, vol and hedge correlations of its ETFs
    point in time, the day's outlook and regime, calls its PM when there is an ETF to decide,
    and decides (`decide_macro`). Its report's details carry the PM status and error, the trust
    used, the slate items (blend, vol, held weight), the ineligible ETFs, the hedges that stand,
    the ETFs dropped by the trend-conflict rule and the regime sentence. A failed PM run
    (`LLMError`, a spent budget included) opens nothing; any other exception propagates."""

    def __init__(
        self,
        pod_id: str,
        config: PodConfig,
        pm: GlobalMacroPM,
        *,
        universe_tickers: Collection[str] | None = None,
        **kwargs: Any,
    ) -> None:
        if config.global_macro is None:
            raise ConfigError(
                f"pod {pod_id!r} needs a `global_macro` section (GlobalMacroPodConfig)"
            )
        if universe_tickers is not None:
            outside = [h for h in config.global_macro.hedges if h not in set(universe_tickers)]
            if outside:
                raise ConfigError(
                    f"pod {pod_id!r}: hedges {outside} are not in the universe {config.universe!r}"
                )
        super().__init__(pod_id, config, **kwargs)
        self._pm = pm
        self._settings = config.global_macro

    @property
    def settings(self) -> GlobalMacroPodConfig:
        """The pod's rules (`pods.<id>.global_macro`)."""
        return self._settings

    @property
    def pm(self) -> GlobalMacroPM:
        """The pod's PM agent."""
        return self._pm

    def draft(self, ctx: PodContext) -> ProposalReport:
        cfg, view, day = self._settings, ctx.view, ctx.day
        book = self.book_on(day)
        members = sorted(self.universe_members(ctx))
        tsmom = view.config.quant.alpha.tsmom.model_copy(update={"universe": self.universe})
        trends, vols = etf_trends(view, members, tsmom)
        benchmark = view.config.fund.benchmark
        hedges = [h for h in cfg.hedges if h in members]
        corrs: dict[str, float | None] = {}
        if hedges:
            returns = view.returns([benchmark, *hedges], cfg.hedge_corr_window)
            corrs = hedge_correlations(
                returns, benchmark=benchmark, hedges=hedges, window=cfg.hedge_corr_window
            )
        outlook, low_quality = outlook_of(ctx.outlook)
        slate = build_macro_slate(
            members=members,
            book=book,
            trends=trends,
            vols=vols,
            outlook=outlook,
            outlook_low_quality=low_quality,
            hedges=cfg.hedges,
            hedge_corrs=corrs,
            cfg=cfg,
        )
        regime, regime_error = ctx.regime, None
        if regime is None:
            try:
                regime = regime_at(view)
            except DataError as exc:  # shown to the PM as unavailable (plan R14)
                regime_error = str(exc)
        trust = ctx.trust.get(self._pm.name, cfg.default_trust)
        status: MacroStatus = "skipped"
        answer: MacroDraft | None = None
        error: str | None = None
        if slate.items:
            inputs = {
                "slate": slate,
                "book": book,
                "settings": cfg,
                "regime": regime,
                "regime_error": regime_error,
                "pnl": self.pnl(),
                "outlook": ctx.outlook,
            }
            agent_ctx = AgentContext(view, run_id=ctx.run_id, memory=ctx.memory, inputs=inputs)
            try:
                out = self._pm.run(agent_ctx)
            except LLMError as exc:  # fail safe (R13): no new risk
                status, error = "failed", str(exc)
                _log.error("pod.pm_failed", pod=self.pod_id, as_of=day.isoformat(), error=error)
            else:
                answer = out.output
                status = "low_quality" if out.low_quality else "ok"
        proposal, clips, extra = decide_macro(
            self.pod_id,
            day,
            slate,
            answer,
            status=status,
            cfg=cfg,
            trust=trust,
            sharpe_prior=tsmom.sharpe_prior,
        )
        details = {
            "pm_status": status,
            "pm_error": error,
            "trust": trust,
            "items": {
                i.ticker: {
                    "blend": None if i.trend is None else i.trend.blend,
                    "vol": i.vol,
                    "held": i.held,
                }
                for i in slate.items
            },
            "ineligible": dict(slate.ineligible),
            "forced_exits": dict(slate.forced_exits),
            "regime": regime_text(regime, regime_error),
            **extra,
        }
        return ProposalReport(proposal=proposal, clips=clips, details=details)


def global_macro_factory(gateway: LLMGateway, **agent_kwargs: Any) -> "PodFactory":
    """A `PodFactory` for the Global Macro pod: its PM on `gateway` with `agent_kwargs` (traces,
    audit, clock, prompts), the pod recording its proposals in the same `audit`; a static
    universe's tickers are checked to hold every hedge."""

    def build(pod_id: str, config: PodConfig, atlas: AtlasConfig) -> Pod:
        pm = GlobalMacroPM(gateway, config=atlas, **agent_kwargs)
        universe = atlas.data.universes.get(config.universe)
        tickers = universe.tickers if universe is not None and universe.tickers else None
        return GlobalMacroPod(
            pod_id, config, pm, universe_tickers=tickers, audit=agent_kwargs.get("audit")
        )

    return build


__all__ = [
    "MEMORY_QUERY",
    "GlobalMacroPM",
    "GlobalMacroPod",
    "MacroAction",
    "MacroDecision",
    "MacroDraft",
    "MacroItem",
    "MacroSlate",
    "MacroStatus",
    "TrendRow",
    "against_strong_trend",
    "build_macro_slate",
    "decide_macro",
    "etf_trends",
    "global_macro_factory",
    "hedge_correlations",
    "macro_evidence",
    "macro_problems",
    "macro_view",
    "regime_text",
    "trend_evidence_id",
    "trend_view",
]
