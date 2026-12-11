"""Strategy pods (Stage 38, spec §8): the pod base and registry, the mandate validator, and
the Fundamental Long/Short pod."""

from atlas.agents.pods.base import PnLSource, Pod, PodBook, PodContext, PodPnL, PodPnLTracker
from atlas.agents.pods.mandate import Clip, ClipKind, clip_proposal
from atlas.agents.pods.registry import PodFactory, PodRegistry

__all__ = [
    "Clip",
    "ClipKind",
    "PnLSource",
    "Pod",
    "PodBook",
    "PodContext",
    "PodFactory",
    "PodPnL",
    "PodPnLTracker",
    "PodRegistry",
    "clip_proposal",
]
