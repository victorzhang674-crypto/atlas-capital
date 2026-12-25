"""Portfolio decision contracts: views, pod proposals, capital allocation, target portfolios,
risk decisions and compliance results.

Weights are fractions of NAV (0.05 = 5%; shorts negative). Expected returns are simple and
annualised unless a field says otherwise; horizons are in trading days.
"""

import math
from collections.abc import Iterable, Mapping
from datetime import date
from enum import StrEnum
from itertools import pairwise
from typing import Annotated, Self

from pydantic import AfterValidator, BeforeValidator, Field, WrapSerializer, model_validator

from atlas.core.types.base import (
    AtlasModel,
    NameMap,
    NonEmptyStr,
    Real,
    UnitInterval,
    freeze,
    reject_bool,
    thaw,
)
from atlas.core.types.ids import OrderId, ProposalId
from atlas.core.types.instruments import Symbol, SymbolWeights, _unique_symbol_keys
from atlas.core.types.research import HorizonDays
from atlas.core.types.trading import Order

_SUM_TOLERANCE = 1e-9
"""Numerical tolerance, not a business threshold: the largest absolute gap, in the unit of `mu`
(a fraction per year, 1e-9 = 1e-7 percentage points), allowed between `mu` and the sum of a
symbol's source contributions (and between 1 and a weight vector's sum)."""
_Fraction = Annotated[float, Field(ge=0, le=1)]


class View(AtlasModel):
    """A pod's expected return on `ticker`: `exp_return` is the annualised simple return,
    `confidence` in [0, 1], over `horizon_days` trading days.

    Not the same unit as `InvestmentThesis.exp_return` (a distribution of the simple return
    over the whole horizon, spec §7 uses one name for both): a horizon return `r` becomes
    `(1 + r) ** (252 / horizon_days) - 1` here, where 252 is the configured sessions per year
    (`quant.features.sessions_per_year`).
    """

    ticker: Symbol
    exp_return: Real
    confidence: UnitInterval
    horizon_days: HorizonDays


class PodProposal(AtlasModel):
    """What a pod wants to hold on `as_of`: views for the optimiser and/or direct
    `target_weights` (fractions of NAV; the stat-arb pod sends weights instead of views),
    and `exits`, the names it wants at zero.

    Views and weights together state the whole book the pod wants: a held name that is in
    neither is closed, and `exits` names those closes explicitly. A ticker appears at most
    once in the views and at most once in the exits, and never in both, nor in both the
    target weights and the exits.
    """

    id: ProposalId
    pod: NonEmptyStr
    as_of: date
    views: tuple[View, ...] = ()
    target_weights: SymbolWeights | None = None
    exits: tuple[Symbol, ...] = ()
    rationale: NonEmptyStr

    @model_validator(mode="after")
    def _tickers_are_consistent(self) -> Self:
        viewed = _first_duplicate(view.ticker for view in self.views)
        if viewed is not None:
            raise ValueError(f"views name {viewed} more than once")
        exited = _first_duplicate(self.exits)
        if exited is not None:
            raise ValueError(f"exits name {exited} more than once")
        exits = set(self.exits)
        both = sorted(exits.intersection(view.ticker for view in self.views))
        if both:
            raise ValueError(f"both a view and an exit: {', '.join(both)}")
        weighted = sorted(exits.intersection(self.target_weights or ()))
        if weighted:
            raise ValueError(f"both a target weight and an exit: {', '.join(weighted)}")
        return self


def _first_duplicate(symbols: Iterable[str]) -> str | None:
    """The first symbol that occurs a second time, or None."""
    seen: set[str] = set()
    for symbol in symbols:
        if symbol in seen:
            return symbol
        seen.add(symbol)
    return None


class CapitalAllocation(AtlasModel):
    """The CIO's split of the fund across pods: `pod_weights` (capital) and `risk_budgets`
    (risk), each a fraction in [0, 1] per pod, each summing to 1, over the same pods (pod
    names unique ignoring case)."""

    as_of: date
    pod_weights: NameMap[_Fraction]
    risk_budgets: NameMap[_Fraction]
    rationale: NonEmptyStr

    @model_validator(mode="after")
    def _budgets_add_up(self) -> Self:
        for name in ("pod_weights", "risk_budgets"):
            total = math.fsum(getattr(self, name).values())
            if abs(total - 1.0) > _SUM_TOLERANCE:
                raise ValueError(f"{name} must sum to 1, got {total}")
        if set(self.pod_weights) != set(self.risk_budgets):
            raise ValueError("pod_weights and risk_budgets must name the same pods")
        return self


class TargetPortfolio(AtlasModel):
    """The book the fund wants to hold on `as_of`, in fractions of NAV.

    `hedges` (index/sector ETF overlays) are kept apart from `weights` but are part of the
    book: every helper works on `weights + hedges`. `expected_vol` is the annualised ex-ante
    volatility (fraction); `expected_beta` the ex-ante beta to the benchmark.
    """

    as_of: date
    weights: SymbolWeights
    hedges: SymbolWeights = Field(default_factory=dict, validate_default=True)
    expected_vol: Annotated[float, Field(ge=0)] | None = None
    expected_beta: float | None = None

    def book(self) -> dict[str, float]:
        """Total weight per symbol: `weights` plus `hedges` (fractions of NAV)."""
        total = dict(self.weights)
        for symbol, weight in self.hedges.items():
            total[symbol] = total.get(symbol, 0.0) + weight
        return total

    def gross(self) -> float:
        """Gross exposure Σ|w| of the whole book, as a fraction of NAV."""
        return math.fsum(abs(w) for w in self.book().values())

    def net(self) -> float:
        """Net exposure Σw of the whole book, as a fraction of NAV."""
        return math.fsum(self.book().values())

    def long_leg(self) -> dict[str, float]:
        """Symbols with a positive total weight."""
        return {s: w for s, w in self.book().items() if w > 0}

    def short_leg(self) -> dict[str, float]:
        """Symbols with a negative total weight (values stay negative)."""
        return {s: w for s, w in self.book().items() if w < 0}

    def diff(self, other: "TargetPortfolio") -> dict[str, float]:
        """Weight change per symbol to go from `other` to this book (`self - other`), over
        both books' symbols; unchanged symbols are left out."""
        mine, theirs = self.book(), other.book()
        changes = {s: mine.get(s, 0.0) - theirs.get(s, 0.0) for s in mine.keys() | theirs.keys()}
        return {s: d for s, d in changes.items() if d != 0.0}


class RiskStatus(StrEnum):
    """The risk engine's verdict on a target portfolio."""

    APPROVE = "APPROVE"
    RESIZE = "RESIZE"
    REJECT = "REJECT"


class Breach(AtlasModel):
    """One hard limit the proposal breaks: the measured `value` against its `threshold`, in
    the limit's own units (see `LimitsConfig`)."""

    limit: NonEmptyStr
    value: float
    threshold: float
    detail: str = ""


class RiskDecision(AtlasModel):
    """The risk engine's answer: `adjusted_weights` (fractions of NAV) is the book it allows;
    `breaches` lists the limits that forced a resize or rejection (an APPROVE has none);
    `metrics` holds the computed risk numbers by name."""

    status: RiskStatus
    adjusted_weights: SymbolWeights
    breaches: tuple[Breach, ...] = ()
    metrics: NameMap[float] = Field(default_factory=dict, validate_default=True)

    @model_validator(mode="after")
    def _approve_has_no_breach(self) -> Self:
        if self.status is RiskStatus.APPROVE and self.breaches:
            raise ValueError("an APPROVE decision cannot carry breaches")
        return self


class OptimizerStatus(StrEnum):
    """The outcome of a fund optimisation (Stage 42): every limit met, met after relaxing a soft
    limit, or no solution, so the current book is kept."""

    OPTIMAL = "OPTIMAL"
    RELAXED = "RELAXED"
    KEPT_BOOK = "KEPT_BOOK"


class PodStatus(StrEnum):
    """What the optimiser did with one pod's proposal (Stage 42): sized from its views, took
    its weights (as given or scaled down), let its standing request stand (not due), went flat,
    held its book (and why), closed it for a zero budget, or kept it because every solver
    failed."""

    OPTIMIZED = "OPTIMIZED"
    WEIGHTS = "WEIGHTS"
    WEIGHTS_SCALED = "WEIGHTS_SCALED"
    STANDING = "STANDING"
    FLAT = "FLAT"
    HELD_NO_PROPOSAL = "HELD_NO_PROPOSAL"
    HELD_MIXED_PROPOSAL = "HELD_MIXED_PROPOSAL"
    HELD_STALE_WEIGHTS = "HELD_STALE_WEIGHTS"
    HELD_NO_USABLE_VIEW = "HELD_NO_USABLE_VIEW"
    ZERO_BUDGET = "ZERO_BUDGET"
    KEPT_SOLVER_FAILED = "KEPT_SOLVER_FAILED"


class Relaxation(AtlasModel):
    """One soft limit the optimiser had to loosen: `constraint` (the family name), its true
    `limit` and `relaxed_to`, the limit actually enforced, in the limit's own units."""

    constraint: NonEmptyStr
    limit: Real
    relaxed_to: Real

    @model_validator(mode="after")
    def _loosened(self) -> Self:
        if self.relaxed_to <= self.limit:
            raise ValueError(f"relaxed_to ({self.relaxed_to}) must exceed limit ({self.limit})")
        return self


_NonNegative = Annotated[Real, Field(ge=0)]


class OptimizerReport(AtlasModel):
    """How the optimiser reached its `TargetPortfolio` (Stage 42). Weights are fractions of NAV
    (shorts negative); volatilities are annualised fractions.

    Fund: `binding_constraints` (the limits at their bound), `ex_ante_vol` and `beta` of the
    final book (None only for a KEPT_BOOK holding a name the risk model does not know),
    `relaxations`, `fund_target_vol` (the annual vol the fund book was held to), `risk_scalar`
    (the regime's multiplier), `gross`, `net`,
    `turnover` (Sum|w - w0|), `solver` (None when no solve was needed), `solver_attempts`,
    and the risk model's date and age in trading sessions.

    Pods, keyed by pod name: `pod_status`, `pod_books` (level-1 books), `pod_targets` (each
    pod's share of the fund book), `pod_vols`, `pod_vol_budgets`, `pod_risk_aversion`
    (lambda, per unit of variance) and `dust_gross` (gross lost to dust).

    `pod_books` is what a pod asked for, except where it asked for nothing: for the `HELD_*`
    statuses and `KEPT_SOLVER_FAILED` it is what the pod holds, not a request.

    For a `KEPT_BOOK` report, `pod_status`, `pod_books`, `pod_vols` and the vol targets describe
    what was asked, not the kept book (`pod_targets`); `pod_vols` belongs to `pod_books`, never
    to `pod_targets`.

    `closed`: {reason: names closed}, per pod: the names a pod held that it closes; the fund may
    still hold a listed name through another pod. `dust`: names dropped as dust and absent from
    the book; `dust_kept`: names below the minimum that could not be dropped; `alerts`:
    messages.
    """

    status: OptimizerStatus
    binding_constraints: tuple[NonEmptyStr, ...] = ()
    ex_ante_vol: _NonNegative | None
    beta: Real | None
    relaxations: tuple[Relaxation, ...] = ()
    as_of: date
    fund_target_vol: Annotated[Real, Field(gt=0)]
    risk_scalar: Annotated[Real, Field(gt=0, le=1)]
    gross: _NonNegative
    net: Real
    turnover: _NonNegative
    solver: NonEmptyStr | None
    solver_attempts: tuple[NonEmptyStr, ...] = ()
    model_as_of: date
    model_age_sessions: Annotated[int, BeforeValidator(reject_bool), Field(ge=0)]
    pod_status: NameMap[PodStatus] = Field(default_factory=dict, validate_default=True)
    pod_books: NameMap[SymbolWeights] = Field(default_factory=dict, validate_default=True)
    pod_targets: NameMap[SymbolWeights] = Field(default_factory=dict, validate_default=True)
    pod_vols: NameMap[_NonNegative] = Field(default_factory=dict, validate_default=True)
    pod_vol_budgets: NameMap[_NonNegative] = Field(default_factory=dict, validate_default=True)
    pod_risk_aversion: NameMap[_NonNegative] = Field(default_factory=dict, validate_default=True)
    dust_gross: NameMap[_NonNegative] = Field(default_factory=dict, validate_default=True)
    closed: NameMap[tuple[Symbol, ...]] = Field(default_factory=dict, validate_default=True)
    dust: tuple[Symbol, ...] = ()
    dust_kept: tuple[Symbol, ...] = ()
    alerts: tuple[NonEmptyStr, ...] = ()

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.status is OptimizerStatus.OPTIMAL and self.relaxations:
            raise ValueError("an OPTIMAL report cannot carry relaxations")
        if self.status is OptimizerStatus.RELAXED and not self.relaxations:
            raise ValueError("a RELAXED report needs at least one relaxation")
        kept = self.status is OptimizerStatus.KEPT_BOOK
        if kept and not self.alerts:
            raise ValueError("a KEPT_BOOK report needs at least one alert")
        if not kept and (self.ex_ante_vol is None or self.beta is None):
            raise ValueError("only a KEPT_BOOK report may lack ex_ante_vol or beta")
        return self


class Severity(StrEnum):
    """How a compliance rule hit is handled: BLOCK stops the order, WARN only records it."""

    BLOCK = "BLOCK"
    WARN = "WARN"


class Violation(AtlasModel):
    """One compliance rule hit, optionally naming the symbol and order it concerns."""

    rule: NonEmptyStr
    severity: Severity
    message: NonEmptyStr
    symbol: Symbol | None = None
    order_id: OrderId | None = None


class ComplianceResult(AtlasModel):
    """The pre-trade compliance outcome: orders allowed through, blocking violations and
    warnings (fields per Stage 48)."""

    approved_orders: tuple[Order, ...] = ()
    blocked: tuple[Violation, ...] = ()
    warnings: tuple[Violation, ...] = ()

    @model_validator(mode="after")
    def _severity_buckets(self) -> Self:
        if any(v.severity is not Severity.BLOCK for v in self.blocked):
            raise ValueError("blocked may only hold BLOCK violations")
        if any(v.severity is not Severity.WARN for v in self.warnings):
            raise ValueError("warnings may only hold WARN violations")
        return self

    @property
    def passed(self) -> bool:
        """True when nothing was blocked."""
        return not self.blocked


class ScreenSource(StrEnum):
    """Why the screen (Stage 37) put a name in the research queue: a holding whose thesis
    fired a trigger, a holding due for its scheduled review, a holding due by rotation, a
    multi-factor alpha extreme, an upcoming earnings report, an unusual move, a news spike."""

    THESIS_TRIGGER = "thesis_trigger"
    REVIEW_DUE = "review_due"
    ROTATION = "rotation"
    ALPHA_EXTREME = "alpha_extreme"
    EARNINGS = "earnings"
    UNUSUAL_MOVE = "unusual_move"
    NEWS_SPIKE = "news_spike"


class QueueReason(AtlasModel):
    """One source's part of a queued name's priority: `score` in [0, 1] (how strongly the
    source points at the name) and a human `detail` (e.g. `z +3.4`)."""

    source: ScreenSource
    score: UnitInterval
    detail: str = ""


_COST_TOLERANCE = 1e-9
"""Float slack (USD) of the budget rule: `n x cost` may exceed the budget by rounding only."""


class QueueItem(AtlasModel):
    """One name for deep research: its `reasons` (one per source, at least one), its
    `priority` (the weighted sum of the reasons' scores, >= 0) and whether it is `mandatory`
    (queued before every optional name, whatever its priority)."""

    symbol: Symbol
    reasons: Annotated[tuple[QueueReason, ...], Field(min_length=1)]
    priority: Annotated[Real, Field(ge=0)]
    mandatory: bool

    @model_validator(mode="after")
    def _one_reason_per_source(self) -> Self:
        seen: set[ScreenSource] = set()
        for r in self.reasons:
            if r.source in seen:
                raise ValueError(f"source {r.source.value} appears twice")
            seen.add(r.source)
        return self

    @property
    def sources(self) -> tuple[ScreenSource, ...]:
        """The sources of the reasons, in order."""
        return tuple(r.source for r in self.reasons)


def _key(item: QueueItem) -> tuple[float, str]:
    """An item's place in priority order: priority descending, ties by symbol."""
    return -item.priority, item.symbol


def _ranked(items: tuple[QueueItem, ...]) -> bool:
    return all(_key(a) < _key(b) for a, b in pairwise(items))


class ResearchQueue(AtlasModel):
    """The names that get deep LLM research on `as_of` (spec §5 step 5), within the budget.

    `items` are researched: mandatory ones first, then optional ones, each group by priority
    (descending, ties by symbol). `deferred` are mandatory names the budget could not pay for
    (they keep their claim and come first the next day), each ranked below every queued
    mandatory name; no optional name is queued while one is deferred. `cost_per_name_usd` is
    the estimated cost of one name's research and `budget_usd` the day's research budget
    (USD): `len(items) x cost_per_name_usd <= budget_usd` always holds. `max_names` caps the
    queue's length with optional names: they fill at most `max_names` minus the mandatory
    items (mandatory names are never capped).
    `skipped_sources` were not screened (their data was missing), each named once.
    """

    as_of: date
    items: tuple[QueueItem, ...] = ()
    deferred: tuple[QueueItem, ...] = ()
    cost_per_name_usd: Annotated[Real, Field(gt=0)]
    budget_usd: Annotated[Real, Field(ge=0)]
    max_names: Annotated[int, BeforeValidator(reject_bool), Field(ge=0)]
    skipped_sources: tuple[ScreenSource, ...] = ()

    @model_validator(mode="after")
    def _rules(self) -> Self:
        seen: set[str] = set()
        for i in (*self.items, *self.deferred):
            if i.symbol in seen:
                raise ValueError(f"{i.symbol} is queued twice")
            seen.add(i.symbol)
        mandatory = tuple(i for i in self.items if i.mandatory)
        optional = tuple(i for i in self.items if not i.mandatory)
        if self.items[: len(mandatory)] != mandatory:
            raise ValueError("mandatory items come first")
        if not (_ranked(mandatory) and _ranked(optional)):
            raise ValueError("items must be in priority order (descending, ties by symbol)")
        for i in self.deferred:
            if not i.mandatory:
                raise ValueError(f"deferred item {i.symbol} is not mandatory")
        if not _ranked(self.deferred):
            raise ValueError(
                "deferred items must be in priority order (descending, ties by symbol)"
            )
        if self.deferred and optional:
            raise ValueError("an optional name is queued while mandatory names are deferred")
        if self.deferred and mandatory and _key(self.deferred[0]) < _key(mandatory[-1]):
            raise ValueError(
                f"deferred item {self.deferred[0].symbol} ranks above a queued mandatory item"
            )
        if len(set(self.skipped_sources)) != len(self.skipped_sources):
            twice = next(s for s in self.skipped_sources if self.skipped_sources.count(s) > 1)
            raise ValueError(f"skipped source {twice.value} appears twice")
        if len(optional) > max(self.max_names - len(mandatory), 0):
            raise ValueError(
                f"{len(optional)} optional names with {len(mandatory)} mandatory, over "
                f"max_names {self.max_names}"
            )
        cost = self.estimated_cost_usd
        if cost > self.budget_usd + _COST_TOLERANCE:
            raise ValueError(
                f"{len(self.items)} names at USD {self.cost_per_name_usd:g} each cost "
                f"USD {cost:g}, over the budget of USD {self.budget_usd:g}"
            )
        return self

    @property
    def symbols(self) -> tuple[str, ...]:
        """The queued symbols, in research order."""
        return tuple(i.symbol for i in self.items)

    @property
    def estimated_cost_usd(self) -> float:
        """The estimated cost of researching `items` (USD)."""
        return len(self.items) * self.cost_per_name_usd


_SymbolContributions = Annotated[
    Mapping[Symbol, NameMap[Real]],
    BeforeValidator(_unique_symbol_keys),
    AfterValidator(freeze),
    WrapSerializer(thaw),
]
"""Read-only `{symbol: {source: contribution}}` map; symbol keys are normalised and two keys
that normalise to one symbol are refused (as in `SymbolWeights`)."""


class ExpectedReturns(AtlasModel):
    """The expected returns of the Black-Litterman step on `as_of` (Stage 41).

    `mu`: the annual expected return per symbol (a simple annual rate, a fraction: 0.05 = 5%
    a year). `source_contributions`: per symbol, what drove `mu`, by source (`prior`,
    `momentum`, one entry per pod, `clip`); every symbol has a `prior` entry (0.0 when the
    prior is zero), and a symbol's sources add up to its `mu` within 1e-9. A pod's entry is
    that pod's share of the joint posterior `mu`, cross-pod coupling included (the other
    pods' views and the correlations between names move it); it is not a posterior computed
    from that pod's views alone.
    """

    as_of: date
    mu: SymbolWeights
    source_contributions: _SymbolContributions

    @model_validator(mode="after")
    def _sources_add_up(self) -> Self:
        if set(self.mu) != set(self.source_contributions):
            raise ValueError("mu and source_contributions must name the same symbols")
        for symbol, mu in self.mu.items():
            sources = self.source_contributions[symbol]
            if "prior" not in sources:
                raise ValueError(f"{symbol}: the contributions have no 'prior' entry")
            total = math.fsum(sources.values())
            if abs(total - mu) > _SUM_TOLERANCE:
                raise ValueError(f"{symbol}: contributions sum to {total}, mu is {mu}")
        return self
