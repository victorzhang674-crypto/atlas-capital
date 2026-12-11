"""Stage 38 task 3: the pod registry built from `config/pods/*.yaml` (plan D6)."""

from datetime import date

import pytest

from atlas.agents.pods import Pod, PodContext, PodRegistry
from atlas.core.config import AtlasConfig
from atlas.core.errors import PodError
from atlas.core.types import PodProposal


class _Stub(Pod):
    def _propose(self, ctx: PodContext) -> PodProposal:
        return PodProposal(id="prop_01JTEST0000000000000000000", pod=self.pod_id, as_of=ctx.as_of,
                           rationale="stub")  # fmt: skip


def _factory(pod_id: str, config: AtlasConfig) -> Pod:
    return _Stub(pod_id, config.pods[pod_id], fund_max_gross=config.limits.max_gross)


ALL = {
    k: _factory for k in ("fundamental_ls", "systematic", "statarb", "global_macro", "event_driven")
}


def test_registry_builds_enabled_pods_in_config_order() -> None:
    cfg = AtlasConfig()
    registry = PodRegistry.from_config(cfg, ALL)
    assert registry.ids == tuple(cfg.pods)
    assert registry.disabled == ()
    assert isinstance(registry["statarb"], _Stub) and registry["statarb"].pod_id == "statarb"
    assert "statarb" in registry and len(registry) == 5
    assert [p.pod_id for p in registry] == list(cfg.pods)


def test_disabled_pods_are_listed_but_not_built() -> None:
    pods = AtlasConfig().pods
    cfg = AtlasConfig(
        pods={**pods, "statarb": pods["statarb"].model_copy(update={"enabled": False})}
    )
    registry = PodRegistry.from_config(cfg, ALL)
    assert "statarb" not in registry
    assert registry.disabled == ("statarb",)
    with pytest.raises(KeyError, match="statarb"):
        registry["statarb"]


def test_an_enabled_pod_without_a_factory_is_an_error_naming_it() -> None:
    with pytest.raises(PodError, match=r"global_macro.*no implementation"):
        PodRegistry.from_config(
            AtlasConfig(), {k: v for k, v in ALL.items() if k != "global_macro"}
        )


def test_only_restricts_the_pods_built_explicitly() -> None:
    registry = PodRegistry.from_config(AtlasConfig(), {"fundamental_ls": _factory},
                                       only=("fundamental_ls",))  # fmt: skip
    assert registry.ids == ("fundamental_ls",)
    with pytest.raises(PodError, match="nope"):
        PodRegistry.from_config(AtlasConfig(), ALL, only=("nope",))


def test_factory_must_return_the_pod_it_was_asked_for() -> None:
    def wrong(pod_id: str, config: AtlasConfig) -> Pod:
        return _Stub("other", config.pods[pod_id], fund_max_gross=2.0)

    with pytest.raises(PodError, match="other"):
        PodRegistry.from_config(AtlasConfig(), {**ALL, "statarb": wrong})


def test_propose_all_runs_every_pod() -> None:
    registry = PodRegistry.from_config(AtlasConfig(), ALL)
    ctx = PodContext(as_of=date(2026, 11, 24), members=lambda _n: ())
    proposals = registry.propose_all(ctx)
    assert list(proposals) == list(registry.ids)
    assert all(p.as_of == date(2026, 11, 24) for p in proposals.values())
