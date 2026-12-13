"""Strategy pods (Stage 38, spec §8): the pod framework and the Fundamental L/S pod.

`base` holds the `Pod` (mandate, risk budget, rebalance schedule, its own `PodBook` and P&L
tracker; `propose(ctx) -> PodProposal`) and the `PodContext` it proposes from; `mandate` clips a
proposal to the pod's mandate and logs every clip (`apply_mandate`, `mandate_violations`);
`registry` builds the enabled pods of `config/pods/*.yaml` (`build_pods`); `fundamental_ls`
is the Fundamental Long/Short pod, whose PM agent turns Research Director theses into views.
"""

from atlas.agents.pods.base import (
    OutlookLike,
    Pod,
    PodBook,
    PodContext,
    PodPnL,
    PodPnLTracker,
    ProposalReport,
    outlook_of,
    proposal_id_for,
)
from atlas.agents.pods.fundamental_ls import (
    FundamentalLSPod,
    FundamentalPM,
    PMAction,
    PMDecision,
    PMDraft,
    fundamental_ls_factory,
)
from atlas.agents.pods.mandate import (
    Clip,
    MandateResult,
    MandateRule,
    apply_mandate,
    mandate_violations,
)
from atlas.agents.pods.registry import (
    PodFactory,
    PodRegistry,
    build_pods,
    default_factories,
)

__all__ = [
    "Clip",
    "FundamentalLSPod",
    "FundamentalPM",
    "MandateResult",
    "MandateRule",
    "OutlookLike",
    "PMAction",
    "PMDecision",
    "PMDraft",
    "Pod",
    "PodBook",
    "PodContext",
    "PodFactory",
    "PodPnL",
    "PodPnLTracker",
    "PodRegistry",
    "ProposalReport",
    "apply_mandate",
    "build_pods",
    "default_factories",
    "fundamental_ls_factory",
    "mandate_violations",
    "outlook_of",
    "proposal_id_for",
]
