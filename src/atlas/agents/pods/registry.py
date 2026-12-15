"""The pod registry (Stages 38-40, plan D8/D9): the enabled pods of `config/pods/*.yaml`.

`build_pods(config, factories)` makes one pod per enabled pod id that has a factory, in the
order of the config. A disabled pod is listed in `disabled`; an enabled pod with no factory is
listed in `unimplemented` and logged, not an error (none on the shipped config since Stage 40).
A factory is called with the pod id, its `PodConfig` and the whole `AtlasConfig`.
`default_factories` holds the factories of the five pods of spec §8: the Fundamental L/S pod
(Stage 38), the Global Macro and Event-Driven pods (Stage 40), whose PM agents need the LLM
gateway, and the deterministic Systematic Factor and Stat-Arb pods (Stage 39; no gateway).
"""

from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from atlas.agents.pods.base import Pod
from atlas.core.config import AtlasConfig, PodConfig
from atlas.core.errors import ConfigError
from atlas.core.logging import get_logger
from atlas.core.types.base import FrozenDict

if TYPE_CHECKING:
    from atlas.orchestration.light_research import LightResearchGraph

_log = get_logger(__name__)

PodFactory = Callable[[str, PodConfig, AtlasConfig], Pod]
"""Builds the pod with the given id from its config."""


@dataclass(frozen=True)
class PodRegistry:
    """The pods built from a config: `pods` (pod id -> `Pod`, config order), the ids that are
    switched off (`disabled`) and the enabled ids no factory builds yet (`unimplemented`)."""

    pods: Mapping[str, Pod]
    disabled: tuple[str, ...] = ()
    unimplemented: tuple[str, ...] = ()

    def __iter__(self) -> Iterator[Pod]:
        return iter(self.pods.values())

    def __len__(self) -> int:
        return len(self.pods)

    def __contains__(self, pod_id: object) -> bool:
        return pod_id in self.pods

    def get(self, pod_id: str) -> Pod:
        """The pod `pod_id`; `KeyError` naming the known ones when it is not built."""
        try:
            return self.pods[pod_id]
        except KeyError:
            raise KeyError(f"no pod {pod_id!r}; built: {sorted(self.pods)}") from None


def build_pods(config: AtlasConfig, factories: Mapping[str, PodFactory]) -> PodRegistry:
    """The registry of `config`'s enabled pods that `factories` can build (module docstring)."""
    pods: dict[str, Pod] = {}
    disabled: list[str] = []
    unimplemented: list[str] = []
    for pod_id, pod_config in config.pods.items():
        if not pod_config.enabled:
            disabled.append(pod_id)
            continue
        factory = factories.get(pod_id)
        if factory is None:
            unimplemented.append(pod_id)
            continue
        pod = factory(pod_id, pod_config, config)
        if pod.pod_id != pod_id:
            raise ConfigError(f"the factory of pod {pod_id!r} built pod {pod.pod_id!r}")
        pods[pod_id] = pod
    if unimplemented:
        _log.warning("pods.unimplemented", pods=unimplemented)
    _log.info("pods.built", pods=list(pods), disabled=disabled)
    return PodRegistry(
        pods=FrozenDict(pods), disabled=tuple(disabled), unimplemented=tuple(unimplemented)
    )


def default_factories(
    gateway: Any,
    *,
    light: "LightResearchGraph | None" = None,
    shortability: Callable[[str], bool] | None = None,
    **agent_kwargs: Any,
) -> dict[str, PodFactory]:
    """The factories of the five pods. The PM agents of the Fundamental L/S (Stage 38), Global
    Macro and Event-Driven pods (Stage 40) run on `gateway` with `agent_kwargs` (traces, audit,
    clock, memory...); the Event-Driven pod also gets the lightweight research path `light` (the
    orchestration builds it on its lake with `light_research_team`; without one it lists no
    pre-event name) and the borrow check `shortability` (symbol -> borrow confirmed?; default:
    never confirmed). The Systematic Factor and Stat-Arb pods (Stage 39) are deterministic, with
    the same `audit`. Every pod starts from a fresh state (no IC seed, empty journal, no pair or
    event book: the orchestration restores a saved state, Stage 55)."""
    from atlas.agents.pods.event_driven import event_driven_factory
    from atlas.agents.pods.fundamental_ls import fundamental_ls_factory
    from atlas.agents.pods.global_macro import global_macro_factory
    from atlas.agents.pods.statarb import statarb_factory
    from atlas.agents.pods.systematic import systematic_factory

    audit = agent_kwargs.get("audit")
    return {
        "fundamental_ls": fundamental_ls_factory(gateway, **agent_kwargs),
        "systematic": systematic_factory(audit=audit),
        "statarb": statarb_factory(audit=audit),
        "global_macro": global_macro_factory(gateway, **agent_kwargs),
        "event_driven": event_driven_factory(
            gateway, light=light, shortability=shortability, **agent_kwargs
        ),
    }


__all__ = ["PodFactory", "PodRegistry", "build_pods", "default_factories"]
