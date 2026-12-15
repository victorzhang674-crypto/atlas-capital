"""Strategy pods (Stages 38-40, spec §8): the pod framework and the five pods.

`base` holds the `Pod` (mandate, risk budget, rebalance schedule, its own `PodBook` and P&L
tracker; `propose(ctx) -> PodProposal`) and the `PodContext` it proposes from; `mandate` clips a
proposal to the pod's mandate and logs every clip (`apply_mandate`, `mandate_violations`);
`registry` builds the enabled pods of `config/pods/*.yaml` (`build_pods`); `fundamental_ls`
is the Fundamental Long/Short pod, whose PM agent turns Research Director theses into views;
`systematic` is the Systematic Factor pod (the Stage 22 multi-factor alpha as views, with its
signal journal); `statarb` is the Stat-Arb pod (the Stage 23 pairs engine as target weights,
with its pair book); `global_macro` is the Global Macro pod (ETF views from the macro outlook
and the trend, with the trend-conflict rule and hedges); `event_driven` is the Event-Driven pod
(earnings trades as target weights with dated hard exits, with its event book).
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
from atlas.agents.pods.event_driven import (
    EventAction,
    EventBook,
    EventDecision,
    EventDraft,
    EventDrivenPod,
    EventPM,
    EventSide,
    EventTrade,
    TradeKind,
    event_driven_factory,
)
from atlas.agents.pods.fundamental_ls import (
    FundamentalLSPod,
    FundamentalPM,
    PMAction,
    PMDecision,
    PMDraft,
    fundamental_ls_factory,
)
from atlas.agents.pods.global_macro import (
    GlobalMacroPM,
    GlobalMacroPod,
    MacroAction,
    MacroDecision,
    MacroDraft,
    global_macro_factory,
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
from atlas.agents.pods.statarb import (
    LivePair,
    PairBook,
    PairEvent,
    PairEventKind,
    StatArbPod,
    advance,
    replay,
    statarb_factory,
)
from atlas.agents.pods.systematic import (
    ExitReason,
    Selection,
    SignalJournal,
    SystematicFactorPod,
    merge_ic,
    sector_quotas,
    select_book,
    systematic_factory,
)

__all__ = [
    "Clip",
    "EventAction",
    "EventBook",
    "EventDecision",
    "EventDraft",
    "EventDrivenPod",
    "EventPM",
    "EventSide",
    "EventTrade",
    "ExitReason",
    "FundamentalLSPod",
    "FundamentalPM",
    "GlobalMacroPM",
    "GlobalMacroPod",
    "LivePair",
    "MacroAction",
    "MacroDecision",
    "MacroDraft",
    "MandateResult",
    "MandateRule",
    "OutlookLike",
    "PMAction",
    "PMDecision",
    "PMDraft",
    "PairBook",
    "PairEvent",
    "PairEventKind",
    "Pod",
    "PodBook",
    "PodContext",
    "PodFactory",
    "PodPnL",
    "PodPnLTracker",
    "PodRegistry",
    "ProposalReport",
    "Selection",
    "SignalJournal",
    "StatArbPod",
    "SystematicFactorPod",
    "TradeKind",
    "advance",
    "apply_mandate",
    "build_pods",
    "default_factories",
    "event_driven_factory",
    "fundamental_ls_factory",
    "global_macro_factory",
    "mandate_violations",
    "merge_ic",
    "outlook_of",
    "proposal_id_for",
    "replay",
    "sector_quotas",
    "select_book",
    "statarb_factory",
    "systematic_factory",
]
