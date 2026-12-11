"""The mandate validator (Stage 38, plan D5): `clip_proposal` removes or bounds whatever in a
`PodProposal` lies outside the pod's `PodMandate`, and logs each clip.

Units: view `exp_return` is annualised simple return (its sign is the side: > 0 long, < 0
short, 0 no side); `target_weights` are fractions of fund NAV (shorts negative); horizons are
trading days.

Order of the clips (each is pure and the result is idempotent):

1. **universe:** a view or weight on a name that is not a member of the pod's universe on the
   proposal's day (`members`, point in time) is removed;
2. **side:** a long (positive return or weight) in a pod with `long_allowed: false`, or a short
   in one with `short_allowed: false`, is removed;
3. **duplicate:** of several views on one name, the most confident is kept (ties: the first);
4. **horizon:** a view horizon outside `min_horizon_days..max_horizon_days` is clipped into it;
5. **max_names:** names are ranked, views first by confidence (descending), then the names
   only in `target_weights` by |weight| (descending), ties by symbol; names past
   `max_names` are removed from both;
6. **gross:** `target_weights` whose sum of |weights| is above `min(mandate.max_gross,
   max_gross)` are scaled down proportionally (the second cap is the fund's
   `limits.max_gross`).
"""

import math
from collections.abc import Collection
from dataclasses import dataclass
from typing import Literal

from atlas.core.config import PodMandate
from atlas.core.logging import get_logger
from atlas.core.types import PodProposal, View

_log = get_logger(__name__)

ClipKind = Literal["universe", "side", "duplicate", "horizon", "max_names", "gross"]

_GROSS_TOLERANCE = 1e-12


@dataclass(frozen=True)
class Clip:
    """One change the mandate made to a proposal: the pod, the name (None for the gross
    scaling, which applies to all weights), the kind and a one-line detail."""

    pod: str
    ticker: str | None
    kind: ClipKind
    detail: str


def _side_allowed(value: float, mandate: PodMandate) -> bool:
    if value > 0:
        return mandate.long_allowed
    if value < 0:
        return mandate.short_allowed
    return True


def _side(value: float) -> str:
    return "long" if value > 0 else "short"


def clip_proposal(
    proposal: PodProposal,
    mandate: PodMandate,
    *,
    members: Collection[str],
    max_gross: float,
) -> tuple[PodProposal, tuple[Clip, ...]]:
    """`proposal` within `mandate`, and the clips made (empty when it was inside already).

    `members` is the pod universe's membership on `proposal.as_of`; `max_gross` is the fund's
    gross limit (`limits.max_gross`), applied together with `mandate.max_gross`."""
    pod = proposal.pod
    universe = set(members)
    clips: list[Clip] = []

    def clip(ticker: str | None, kind: ClipKind, detail: str) -> None:
        clips.append(Clip(pod=pod, ticker=ticker, kind=kind, detail=detail))

    views: list[View] = []
    for view in proposal.views:
        if view.ticker not in universe:
            clip(view.ticker, "universe", f"not in universe on {proposal.as_of}")
        elif not _side_allowed(view.exp_return, mandate):
            clip(view.ticker, "side", f"{_side(view.exp_return)} view not allowed by the mandate")
        else:
            views.append(view)
    weights: dict[str, float] | None = None
    if proposal.target_weights is not None:
        weights = {}
        for ticker, weight in proposal.target_weights.items():
            if ticker not in universe:
                clip(ticker, "universe", f"not in universe on {proposal.as_of}")
            elif not _side_allowed(weight, mandate):
                clip(ticker, "side", f"{_side(weight)} weight not allowed by the mandate")
            else:
                weights[ticker] = weight

    best: dict[str, int] = {}
    for i, view in enumerate(views):
        j = best.get(view.ticker)
        if j is None or view.confidence > views[j].confidence:
            best[view.ticker] = i
    if len(best) < len(views):
        for i, view in enumerate(views):
            if best[view.ticker] != i:
                clip(view.ticker, "duplicate", f"a more confident view on {view.ticker} is kept")
        views = [v for i, v in enumerate(views) if best[v.ticker] == i]

    low, high = mandate.min_horizon_days, mandate.max_horizon_days
    bounded: list[View] = []
    for view in views:
        horizon = min(max(view.horizon_days, low), high)
        if horizon != view.horizon_days:
            clip(view.ticker, "horizon", f"horizon {view.horizon_days} clipped to {horizon}")
            view = view.model_copy(update={"horizon_days": horizon})
        bounded.append(view)
    views = bounded

    ranked = [v.ticker for v in sorted(views, key=lambda v: (-v.confidence, v.ticker))]
    if weights:
        seen, sizes = set(ranked), weights
        ranked += sorted((t for t in sizes if t not in seen), key=lambda t: (-abs(sizes[t]), t))
    keep = set(ranked[: mandate.max_names])
    for ticker in ranked[mandate.max_names :]:
        clip(ticker, "max_names", f"beyond the {mandate.max_names} names the mandate allows")
    views = [v for v in views if v.ticker in keep]
    if weights is not None:
        weights = {t: w for t, w in weights.items() if t in keep}

    if weights:
        cap = min(mandate.max_gross, max_gross)
        gross = math.fsum(abs(w) for w in weights.values())
        if gross > cap + _GROSS_TOLERANCE:
            factor = cap / gross
            weights = {t: w * factor for t, w in weights.items()}
            clip(None, "gross", f"gross {gross:.4f} scaled to {cap:.4f}")

    if not clips:
        return proposal, ()
    for c in clips:
        _log.info("pod.mandate.clip", pod=c.pod, ticker=c.ticker, kind=c.kind, detail=c.detail)
    clipped = PodProposal.model_validate(
        {
            **proposal.model_dump(),
            "views": [v.model_dump() for v in views],
            "target_weights": weights,
        }
    )
    return clipped, tuple(clips)
