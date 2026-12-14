"""The mandate validator (Stage 38, plan D4): a pod's proposal clipped to its mandate.

`apply_mandate(proposal, mandate, universe=..., book=...)` returns the proposal inside the
mandate and one `Clip` per change, applied in this order:

1. a view or a target weight on a name outside the pod's universe is dropped (`universe`);
2. a view or weight on a side the mandate does not allow is dropped (`side`; a view's side is
   the sign of its `exp_return`, a weight's its sign; a zero view has no side);
3. a view whose horizon lies outside `[min_horizon_days, max_horizon_days]` gets the nearest
   bound, its annual `exp_return` unchanged (`horizon`); a target weight beyond
   `±max_weight` (when the mandate sets one, Stage 40) is set to the bound (`max_weight`);
4. names beyond `max_names` (views and weights together) are dropped (`max_names`): view-only
   names first, lowest confidence first, then names with a target weight, smallest |weight|
   first; on a tie the later ticker goes first;
5. target weights whose gross exceeds `max_gross` are all scaled by `max_gross / gross`
   (`max_gross`, ticker `*`);
6. an exit of a name the book does not hold is dropped (`not_held`);
7. every held name that ends with neither a view nor a weight and is not already an exit is
   added to the exits (`exit_added`), with the reason: dropped by rule 1, 2 or 4, held outside
   the universe, or simply neither kept nor exited. Views and weights state the whole book the
   pod wants, so the exits name every close explicitly. The proposal's own exits keep their
   order; added ones follow in ticker order.

`mandate_violations` lists what breaks the mandate in a proposal (empty: it satisfies it);
`mandate_violations(apply_mandate(p, ...).proposal, ...)` is always empty (tested as a
property). Applying twice changes nothing more.
"""

import math
from collections.abc import Collection
from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Any

from atlas.core.config import PodMandate
from atlas.core.types import PodProposal, View

if TYPE_CHECKING:
    from atlas.agents.pods.base import PodBook

GROSS_TOLERANCE = 1e-9
"""Slack on `max_gross` for float rounding after scaling."""


class MandateRule(StrEnum):
    """Why a proposal was clipped."""

    UNIVERSE = "universe"
    SIDE = "side"
    HORIZON = "horizon"
    MAX_WEIGHT = "max_weight"
    MAX_NAMES = "max_names"
    MAX_GROSS = "max_gross"
    NOT_HELD = "not_held"
    EXIT_ADDED = "exit_added"
    # Pod rules (not the mandate's) reported the same way by the pods themselves:
    POD_RULE = "pod_rule"


@dataclass(frozen=True)
class Clip:
    """One change made to a proposal: the `ticker` (`*` for the whole book), the `rule` and a
    short `detail`."""

    ticker: str
    rule: MandateRule
    detail: str

    def as_dict(self) -> dict[str, Any]:
        """The clip as plain JSON values."""
        return {"ticker": self.ticker, "rule": self.rule.value, "detail": self.detail}


@dataclass(frozen=True)
class MandateResult:
    """The proposal inside the mandate and the clips that made it so."""

    proposal: PodProposal
    clips: tuple[Clip, ...]


def _side(value: float) -> int:
    return (value > 0) - (value < 0)


def _side_allowed(side: int, mandate: PodMandate) -> bool:
    return (side > 0 and mandate.long_allowed) or (side < 0 and mandate.short_allowed) or side == 0


def _side_name(side: int) -> str:
    return "long" if side > 0 else "short"


def apply_mandate(
    proposal: PodProposal,
    mandate: PodMandate,
    *,
    universe: Collection[str],
    book: "PodBook",
) -> MandateResult:
    """`proposal` clipped to `mandate` (see the module docstring); `universe` holds the pod
    universe's members on the proposal's day, `book` the pod's current positions."""
    members = frozenset(universe)
    clips: list[Clip] = []
    dropped_held: dict[str, MandateRule] = {}
    views: list[View] = []
    weights: dict[str, float] = dict(proposal.target_weights or {})

    def drop(ticker: str, rule: MandateRule, detail: str) -> None:
        clips.append(Clip(ticker, rule, detail))
        if ticker in book.held:
            dropped_held.setdefault(ticker, rule)

    for view in proposal.views:
        side = _side(view.exp_return)
        if view.ticker not in members:
            drop(view.ticker, MandateRule.UNIVERSE, "view on a name outside the pod universe")
        elif not _side_allowed(side, mandate):
            drop(view.ticker, MandateRule.SIDE, f"{_side_name(side)} views are not allowed")
        else:
            views.append(view)
    for ticker in list(weights):
        side = _side(weights[ticker])
        if ticker not in members:
            del weights[ticker]
            drop(ticker, MandateRule.UNIVERSE, "target weight outside the pod universe")
        elif not _side_allowed(side, mandate):
            del weights[ticker]
            drop(ticker, MandateRule.SIDE, f"{_side_name(side)} weights are not allowed")

    low, high = mandate.min_horizon_days, mandate.max_horizon_days
    for i, view in enumerate(views):
        if not low <= view.horizon_days <= high:
            bound = min(max(view.horizon_days, low), high)
            views[i] = view.model_copy(update={"horizon_days": bound})
            clips.append(
                Clip(
                    view.ticker,
                    MandateRule.HORIZON,
                    f"horizon {view.horizon_days} outside {low}-{high} trading days, "
                    f"set to {bound}",
                )
            )

    cap = mandate.max_weight
    if cap is not None:
        for ticker, weight in weights.items():
            if abs(weight) > cap:
                capped = math.copysign(cap, weight)
                weights[ticker] = capped
                clips.append(
                    Clip(
                        ticker,
                        MandateRule.MAX_WEIGHT,
                        f"weight {weight:.6f} beyond the per-name cap {cap:.6f}: "
                        f"set to {capped:.6f}",
                    )
                )

    names = {v.ticker for v in views} | set(weights)
    excess = len(names) - mandate.max_names
    if excess > 0:
        view_only = sorted(
            (v for v in views if v.ticker not in weights),
            key=lambda v: (v.confidence, _desc(v.ticker)),
        )
        weighted = sorted(weights, key=lambda t: (abs(weights[t]), _desc(t)))
        order = [v.ticker for v in view_only] + weighted
        for ticker in order[:excess]:
            views = [v for v in views if v.ticker != ticker]
            weights.pop(ticker, None)
            drop(ticker, MandateRule.MAX_NAMES, f"more than {mandate.max_names} names")

    gross = math.fsum(abs(w) for w in weights.values())
    if gross > mandate.max_gross + GROSS_TOLERANCE:
        scale = mandate.max_gross / gross
        weights = {t: w * scale for t, w in weights.items()}
        clips.append(
            Clip(
                "*",
                MandateRule.MAX_GROSS,
                f"gross {gross:.4f} over {mandate.max_gross:.4f}: weights scaled by {scale:.6f}",
            )
        )

    exits: list[str] = []
    for ticker in proposal.exits:
        if ticker in book.held:
            exits.append(ticker)
        else:
            clips.append(Clip(ticker, MandateRule.NOT_HELD, "exit of a name the pod does not hold"))
    kept = {v.ticker for v in views} | set(weights)
    for ticker in sorted(book.held):
        if ticker in exits or ticker in kept:
            continue
        if ticker in dropped_held:
            reason = f"held name dropped by rule {dropped_held[ticker].value}"
        elif ticker not in members:
            reason = "held name outside the pod universe"
        else:
            reason = "held name neither kept nor exited"
        exits.append(ticker)
        clips.append(Clip(ticker, MandateRule.EXIT_ADDED, reason))

    # `AtlasModel.model_copy` validates the changed copy like a new proposal.
    clipped = proposal.model_copy(
        update={
            "views": tuple(views),
            "target_weights": weights if proposal.target_weights is not None else None,
            "exits": tuple(exits),
        }
    )
    return MandateResult(proposal=clipped, clips=tuple(clips))


def _desc(ticker: str) -> tuple[int, ...]:
    """A key that sorts tickers in reverse order (the later ticker first)."""
    return (*(-ord(c) for c in ticker), 0)


def mandate_violations(
    proposal: PodProposal,
    mandate: PodMandate,
    *,
    universe: Collection[str],
    book: "PodBook",
) -> tuple[str, ...]:
    """What in `proposal` breaks `mandate` (empty: it satisfies it)."""
    members = frozenset(universe)
    problems: list[str] = []
    weights = dict(proposal.target_weights or {})
    for view in proposal.views:
        if view.ticker not in members:
            problems.append(f"view on {view.ticker} outside the universe")
        if not _side_allowed(_side(view.exp_return), mandate):
            problems.append(f"view on {view.ticker} on a side not allowed")
        if not mandate.min_horizon_days <= view.horizon_days <= mandate.max_horizon_days:
            problems.append(f"view on {view.ticker} with horizon {view.horizon_days}")
    for ticker, weight in weights.items():
        if ticker not in members:
            problems.append(f"weight on {ticker} outside the universe")
        if not _side_allowed(_side(weight), mandate):
            problems.append(f"weight on {ticker} on a side not allowed")
        if mandate.max_weight is not None and abs(weight) > mandate.max_weight:
            problems.append(f"weight on {ticker} beyond the per-name cap {mandate.max_weight}")
    names = {v.ticker for v in proposal.views} | set(weights)
    if len(names) > mandate.max_names:
        problems.append(f"{len(names)} names, over {mandate.max_names}")
    gross = math.fsum(abs(w) for w in weights.values())
    if gross > mandate.max_gross + GROSS_TOLERANCE:
        problems.append(f"gross {gross} over {mandate.max_gross}")
    for ticker in proposal.exits:
        if ticker not in book.held:
            problems.append(f"exit of {ticker}, which is not held")
    for ticker in sorted(book.held - names):
        if ticker not in proposal.exits:
            problems.append(f"held {ticker} is neither kept nor exited")
    return tuple(problems)


__all__ = [
    "GROSS_TOLERANCE",
    "Clip",
    "MandateResult",
    "MandateRule",
    "apply_mandate",
    "mandate_violations",
]
