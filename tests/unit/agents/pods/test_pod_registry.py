"""Stage 38 Task 6 (plan D8): the pod registry built from `config/pods/*.yaml`."""

import shutil
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
from pm_helpers import AGENT, POD, decision, draft
from pod_world import DAY, make_thesis, registry_with, view_of
from structlog.testing import capture_logs

from atlas.agents.pods.base import Pod, PodContext, ProposalReport
from atlas.agents.pods.fundamental_ls import FundamentalLSPod, PMAction
from atlas.agents.pods.registry import PodRegistry, build_pods, default_factories
from atlas.agents.pods.statarb import PairBook, StatArbPod, book_fingerprint, statarb_factory
from atlas.agents.pods.systematic import (
    SignalJournal,
    SystematicFactorPod,
    journal_fingerprint,
    systematic_factory,
)
from atlas.core.audit import AuditLog
from atlas.core.config import AtlasConfig, PodConfig, load_config
from atlas.core.errors import ConfigError
from atlas.core.run_context import run_context
from atlas.core.storage import Lake
from atlas.core.types import Direction
from atlas.llm import LLMGateway
from atlas.llm.providers.fake import FakeLLM


class StubPod(Pod):
    def draft(self, ctx: PodContext) -> ProposalReport:  # pragma: no cover - never proposes
        raise AssertionError("not called")


def _repo_config(repo_root: Path, tmp_path: Path, **overrides: Any) -> AtlasConfig:
    target = tmp_path / "repo" / "config"
    shutil.copytree(repo_root / "config", target)
    return load_config("dev", overrides=overrides or None, config_dir=target)


def _recording(calls: list[tuple[str, PodConfig]]) -> Any:
    def factory(pod_id: str, config: PodConfig, atlas: AtlasConfig) -> Pod:
        assert isinstance(atlas, AtlasConfig)
        calls.append((pod_id, config))
        return StubPod(pod_id, config)

    return factory


def test_the_shipped_config_builds_the_three_built_pods(repo_root: Path, tmp_path: Path) -> None:
    """Stage 39: the Systematic and Stat-Arb pods join the Fundamental L/S pod; the Global Macro
    and Event-Driven pods wait for Stage 40."""
    cfg = _repo_config(repo_root, tmp_path)
    registry = build_pods(cfg, default_factories(LLMGateway(FakeLLM(), cfg)))
    assert list(registry.pods) == ["fundamental_ls", "statarb", "systematic"]
    assert isinstance(registry.get("fundamental_ls"), FundamentalLSPod)
    assert isinstance(registry.get("statarb"), StatArbPod)
    assert isinstance(registry.get("systematic"), SystematicFactorPod)
    # The config's order: the pod files load in name order.
    assert list(cfg.pods) == sorted(cfg.pods)
    assert registry.unimplemented == ("event_driven", "global_macro")
    assert registry.disabled == ()
    assert len(registry) == 3 and "statarb" in registry and "global_macro" not in registry
    assert [p.pod_id for p in registry] == ["fundamental_ls", "statarb", "systematic"]


def test_factories_get_the_pod_id_and_its_config_in_config_order() -> None:
    cfg = AtlasConfig()
    calls: list[tuple[str, PodConfig]] = []
    factory = _recording(calls)
    registry = build_pods(cfg, {"event_driven": factory, "systematic": factory, "statarb": factory})
    assert [c[0] for c in calls] == ["systematic", "statarb", "event_driven"]
    assert [c[1] for c in calls] == [cfg.pods[p] for p in ("systematic", "statarb", "event_driven")]
    assert list(registry.pods) == ["systematic", "statarb", "event_driven"]
    assert registry.unimplemented == ("fundamental_ls", "global_macro")


def test_with_a_factory_for_every_pod_nothing_is_unimplemented() -> None:
    cfg = AtlasConfig()
    calls: list[tuple[str, PodConfig]] = []
    factory = _recording(calls)
    with capture_logs() as logs:
        registry = build_pods(cfg, dict.fromkeys(cfg.pods, factory))
    assert list(registry.pods) == list(cfg.pods)
    assert registry.unimplemented == () and registry.disabled == ()
    assert [e["event"] for e in logs] == ["pods.built"]


def test_a_disabled_pod_is_listed_and_not_built(repo_root: Path, tmp_path: Path) -> None:
    cfg = _repo_config(repo_root, tmp_path, pods={"statarb": {"enabled": False}})
    calls: list[tuple[str, PodConfig]] = []
    registry = build_pods(cfg, {"statarb": _recording(calls), "systematic": _recording(calls)})
    assert registry.disabled == ("statarb",)
    assert list(registry.pods) == ["systematic"]
    assert [c[0] for c in calls] == ["systematic"]


def test_a_profile_can_switch_the_fundamental_pod_off(repo_root: Path, tmp_path: Path) -> None:
    cfg = _repo_config(repo_root, tmp_path, pods={"fundamental_ls": {"enabled": False}})
    registry = build_pods(cfg, default_factories(LLMGateway(FakeLLM(), cfg)))
    # Stage 39: the two quant pods are still built.
    assert list(registry.pods) == ["statarb", "systematic"]
    assert registry.disabled == ("fundamental_ls",)


def test_the_fundamental_pod_needs_a_pm_section() -> None:
    pods = dict(AtlasConfig().pods)
    pods["fundamental_ls"] = pods["fundamental_ls"].model_copy(update={"pm": None})
    cfg = AtlasConfig(pods=pods)
    with pytest.raises(ConfigError, match="needs a `pm` section"):
        build_pods(cfg, default_factories(LLMGateway(FakeLLM(), cfg)))


def test_a_factory_that_builds_another_pod_is_a_config_error() -> None:
    def wrong(pod_id: str, config: PodConfig, atlas: AtlasConfig) -> Pod:
        return StubPod("someone_else", config)

    with pytest.raises(ConfigError, match="built pod 'someone_else'"):
        build_pods(AtlasConfig(), {"systematic": wrong})


def test_get_names_the_known_pods() -> None:
    registry = PodRegistry(pods={})
    with pytest.raises(KeyError, match="no pod 'x'; built: \\[\\]"):
        registry.get("x")


def test_the_fundamental_pod_is_built_with_the_configured_terms() -> None:
    cfg = AtlasConfig()
    pod = build_pods(cfg, default_factories(LLMGateway(FakeLLM(), cfg))).get("fundamental_ls")
    assert isinstance(pod, FundamentalLSPod)
    assert pod.config == cfg.pods["fundamental_ls"]
    assert pod.settings == cfg.pods["fundamental_ls"].pm
    assert pod.mandate.max_names == 30


# --- from the mutation run (Task 10) -------------------------------------------------------------


def test_the_build_is_logged(repo_root: Path, tmp_path: Path) -> None:
    cfg = _repo_config(repo_root, tmp_path, pods={"statarb": {"enabled": False}})
    with capture_logs() as logs:
        build_pods(cfg, {"systematic": _recording([])})
    assert logs == [
        {
            "event": "pods.unimplemented",
            "log_level": "warning",
            "pods": ["event_driven", "fundamental_ls", "global_macro"],
        },
        {
            "event": "pods.built",
            "log_level": "info",
            "pods": ["systematic"],
            "disabled": ["statarb"],
        },
    ]


def test_default_factories_pass_the_gateway_and_the_agent_arguments(
    pod_lake: Lake, tmp_path: Path
) -> None:
    cfg = AtlasConfig()
    registry = registry_with(make_thesis("XOM", Direction.SHORT, 0.7))
    fake = FakeLLM({AGENT: draft(decision(registry, "XOM", PMAction.OPEN))})
    audit = AuditLog(tmp_path / "audit.jsonl")
    pod = build_pods(cfg, default_factories(LLMGateway(fake, cfg), audit=audit)).get(POD)
    assert pod.audit is audit
    with run_context(as_of=DAY):
        proposal = pod.propose(PodContext(view_of(pod_lake), registry=registry))
    assert len(fake.calls) == 1
    assert [v.ticker for v in proposal.views] == ["XOM"]


# --- Stage 39 Task 8: the Systematic and Stat-Arb factories --------------------------------------


def test_the_quant_pods_are_built_with_the_configured_terms() -> None:
    cfg = AtlasConfig()
    registry = build_pods(cfg, default_factories(LLMGateway(FakeLLM(), cfg)))
    systematic = registry.get("systematic")
    assert isinstance(systematic, SystematicFactorPod)
    assert systematic.config == cfg.pods["systematic"]
    assert systematic.settings == cfg.pods["systematic"].systematic
    assert systematic.journal.fingerprint == journal_fingerprint(cfg)
    assert systematic.journal.days == ()
    statarb = registry.get("statarb")
    assert isinstance(statarb, StatArbPod)
    assert statarb.config == cfg.pods["statarb"]
    assert statarb.settings == cfg.pods["statarb"].statarb
    assert statarb.pair_book is None
    assert registry.unimplemented == ("global_macro", "event_driven")


def test_default_factories_give_the_quant_pods_the_audit_log(tmp_path: Path) -> None:
    cfg = AtlasConfig()
    audit = AuditLog(tmp_path / "audit.jsonl")
    registry = build_pods(cfg, default_factories(LLMGateway(FakeLLM(), cfg), audit=audit))
    assert registry.get("systematic").audit is audit
    assert registry.get("statarb").audit is audit
    plain = build_pods(cfg, default_factories(LLMGateway(FakeLLM(), cfg)))
    assert plain.get("systematic").audit is None and plain.get("statarb").audit is None


def test_the_quant_factories_need_no_gateway() -> None:
    cfg = AtlasConfig()
    registry = build_pods(cfg, {"systematic": systematic_factory(), "statarb": statarb_factory()})
    assert list(registry.pods) == ["systematic", "statarb"]
    assert registry.unimplemented == ("fundamental_ls", "global_macro", "event_driven")


def test_the_systematic_factory_passes_its_seed_and_state() -> None:
    cfg = AtlasConfig()
    seed = pd.DataFrame({"composite": [0.05]}, index=pd.DatetimeIndex(["2021-01-04"]))
    journal = SignalJournal.empty(journal_fingerprint(cfg))
    pod = systematic_factory(ic_seed=seed, journal=journal)(
        "systematic", cfg.pods["systematic"], cfg
    )
    assert isinstance(pod, SystematicFactorPod)
    assert pod.ic_seed is seed
    assert pod.journal is journal


def test_the_statarb_factory_passes_a_pair_book() -> None:
    cfg = AtlasConfig()
    book = PairBook.empty(book_fingerprint(cfg.quant.statarb))
    pod = statarb_factory(pair_book=book)("statarb", cfg.pods["statarb"], cfg)
    assert isinstance(pod, StatArbPod)
    assert pod.pair_book is book


def test_the_quant_factories_refuse_a_pod_without_its_section() -> None:
    cfg = AtlasConfig()
    with pytest.raises(ConfigError, match="needs a `systematic` section"):
        systematic_factory()(
            "systematic", cfg.pods["statarb"].model_copy(update={"statarb": None}), cfg
        )
    with pytest.raises(ConfigError, match="needs a `statarb` section"):
        statarb_factory()("statarb", cfg.pods["systematic"], cfg)
