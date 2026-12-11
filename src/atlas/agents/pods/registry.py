"""The pod registry (Stage 38, plan D6): the pods of `config/pods/*.yaml`, built by the
factories given.

Only enabled pods are built; disabled ones are listed in `disabled`. An enabled pod without a
factory is an error naming it, never skipped silently: a caller that wants a subset (while the
other pods' stages are not built yet) says so with `only`.
"""

from collections.abc import Callable, Iterator, Mapping, Sequence

from atlas.agents.pods.base import Pod, PodContext
from atlas.core.config import AtlasConfig
from atlas.core.errors import PodError
from atlas.core.types import PodProposal

PodFactory = Callable[[str, AtlasConfig], Pod]
"""Builds the pod `pod_id` from the fund config (its `pods[pod_id]` and `limits`)."""


class PodRegistry:
    """The enabled pods, in config order."""

    def __init__(self, pods: Sequence[Pod], disabled: Sequence[str] = ()) -> None:
        self._pods = {pod.pod_id: pod for pod in pods}
        self._disabled = tuple(disabled)

    @classmethod
    def from_config(
        cls,
        config: AtlasConfig,
        factories: Mapping[str, PodFactory],
        *,
        only: Sequence[str] | None = None,
    ) -> "PodRegistry":
        """Build every enabled pod of `config.pods` (or of `only`, which must name pods of
        the config) with its factory."""
        if only is not None:
            unknown = [p for p in only if p not in config.pods]
            if unknown:
                raise PodError(f"unknown pods in only: {', '.join(unknown)}")
        pods: list[Pod] = []
        disabled: list[str] = []
        for pod_id, pod_config in config.pods.items():
            if only is not None and pod_id not in only:
                continue
            if not pod_config.enabled:
                disabled.append(pod_id)
                continue
            factory = factories.get(pod_id)
            if factory is None:
                raise PodError(f"pod {pod_id} is enabled but has no implementation (factory)")
            pod = factory(pod_id, config)
            if pod.pod_id != pod_id:
                raise PodError(f"the factory for {pod_id} built pod {pod.pod_id}")
            pods.append(pod)
        return cls(pods, disabled)

    @property
    def ids(self) -> tuple[str, ...]:
        """The built pods' ids, in config order."""
        return tuple(self._pods)

    @property
    def disabled(self) -> tuple[str, ...]:
        """The pods switched off in config."""
        return self._disabled

    def __getitem__(self, pod_id: str) -> Pod:
        try:
            return self._pods[pod_id]
        except KeyError:
            raise KeyError(f"no enabled pod {pod_id!r}") from None

    def __contains__(self, pod_id: object) -> bool:
        return pod_id in self._pods

    def __iter__(self) -> Iterator[Pod]:
        return iter(self._pods.values())

    def __len__(self) -> int:
        return len(self._pods)

    def propose_all(self, ctx: PodContext) -> dict[str, PodProposal]:
        """Every pod's proposal for `ctx.as_of`, by pod id."""
        return {pod.pod_id: pod.propose(ctx) for pod in self}
