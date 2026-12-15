"""Stages 38-40: the public API of `atlas.agents.pods` and its docs page."""

import ast
import importlib
from pathlib import Path

import pytest

import atlas.agents.pods as pods
from atlas.agents.pods.event_driven import EventAction, EventSide, TradeKind
from atlas.agents.pods.global_macro import MacroAction
from atlas.agents.pods.mandate import MandateRule
from atlas.agents.pods.statarb import PairEventKind
from atlas.agents.pods.systematic import ExitReason
from atlas.core.config import (
    EventDrivenPodConfig,
    GlobalMacroPodConfig,
    PodMandate,
    PodPMConfig,
    StatArbPodConfig,
    SystematicPodConfig,
)

STAGE_38 = {
    # base
    "OutlookLike",
    "Pod",
    "PodBook",
    "PodContext",
    "PodPnL",
    "PodPnLTracker",
    "ProposalReport",
    "outlook_of",
    "proposal_id_for",
    # mandate
    "Clip",
    "MandateResult",
    "MandateRule",
    "apply_mandate",
    "mandate_violations",
    # registry
    "PodFactory",
    "PodRegistry",
    "build_pods",
    "default_factories",
    # Fundamental L/S
    "FundamentalLSPod",
    "FundamentalPM",
    "PMAction",
    "PMDecision",
    "PMDraft",
    "fundamental_ls_factory",
}

STAGE_39 = {
    # Systematic Factor
    "ExitReason",
    "Selection",
    "SignalJournal",
    "SystematicFactorPod",
    "merge_ic",
    "select_book",
    "sector_quotas",
    "systematic_factory",
    # Stat-Arb
    "LivePair",
    "PairBook",
    "PairEvent",
    "PairEventKind",
    "StatArbPod",
    "advance",
    "replay",
    "statarb_factory",
}

STAGE_40 = {
    # Global Macro
    "GlobalMacroPM",
    "GlobalMacroPod",
    "MacroAction",
    "MacroDecision",
    "MacroDraft",
    "global_macro_factory",
    # Event-Driven
    "EventAction",
    "EventBook",
    "EventDecision",
    "EventDraft",
    "EventDrivenPod",
    "EventPM",
    "EventSide",
    "EventTrade",
    "TradeKind",
    "event_driven_factory",
}

PUBLIC = STAGE_38 | STAGE_39 | STAGE_40

MODULES = (
    "base",
    "event_driven",
    "fundamental_ls",
    "global_macro",
    "mandate",
    "registry",
    "statarb",
    "systematic",
)

PODS_DIR = Path(pods.__file__).resolve().parent


def test_public_api() -> None:
    assert set(pods.__all__) == PUBLIC
    assert len(pods.__all__) == len(set(pods.__all__))
    for name in PUBLIC:
        assert getattr(pods, name) is not None


@pytest.mark.parametrize("name", MODULES)
def test_every_module_lists_its_api(name: str) -> None:
    """Each pod module names its public API in `__all__`; every name exists, none twice."""
    module = importlib.import_module(f"atlas.agents.pods.{name}")
    names = module.__all__
    assert len(names) == len(set(names)), name
    for item in names:
        assert getattr(module, item) is not None, item


def test_every_module_is_listed() -> None:
    assert {p.stem for p in PODS_DIR.glob("*.py")} - {"__init__"} == set(MODULES)


def test_every_module_has_a_docstring() -> None:
    for path in sorted(PODS_DIR.rglob("*.py")):
        assert ast.get_docstring(ast.parse(path.read_text())), path


def test_the_pods_page_explains_the_stage(repo_root: Path) -> None:
    text = (repo_root / "docs" / "pods.md").read_text()
    for heading in (
        "## A pod",
        "## The mandate",
        "## The registry",
        "## The Fundamental L/S pod",
        "## The open threshold",
        "## The Systematic Factor pod",
        "## The signal journal",
        "## The Stat-Arb pod",
        "## The pair book",
        "## The Global Macro pod",
        "## The trend-conflict rule",
        "## Hedges",
        "## The Event-Driven pod",
        "## Hard exits",
        "## The event book",
        "## Testing",
        "## Left to later stages",
    ):
        assert heading in text, heading
    for needle in (
        *sorted(PUBLIC),
        "PodProposal",
        "exits",
        "config/pods/",
        "INVALIDATED",
        "FLAT",
        "low_quality",
        "sessions_per_year",
        "research_director",
        "POD_RULE",
        "PROPOSAL",
        "0.40",
        "test_fundamental_pod_fixture.py",
        "test_fundamental_scenarios.py",
        # Stage 39
        "ic_seed",
        "pairs_backtest",
        "warmup_months",
        "residual",
        "dollar-neutral",
        "in-sample",
        "test_statarb_engine.py",
        "test_systematic_pod.py",
        "test_statarb_pod.py",
        # Stage 40
        "target_weights",
        "views",
        "MacroOutlook",
        "TSMOM",
        "regime",
        "correlation",
        "conviction",
        "0.7",
        "1.5%",
        "exit_by",
        "shortability",
        "light_research",
        "LightResearchGraph",
        "BMO",
        "AMC",
        "estimated",
        "PEAD",
        "triggers",
        "to_dict",
        "test_global_macro_pod.py",
        "test_event_pod.py",
        "test_event_exits_trigger_at_horizon",
    ):
        assert needle in text, needle
    for model in (
        PodMandate,
        PodPMConfig,
        SystematicPodConfig,
        StatArbPodConfig,
        GlobalMacroPodConfig,
        EventDrivenPodConfig,
    ):
        for key in model.model_fields:
            assert f"`{key}`" in text, key
    for rule in MandateRule:
        assert f"`{rule.value}`" in text, rule
    for reason in ExitReason:
        assert f"`{reason.value}`" in text, reason
    for kind in PairEventKind:
        assert f"`{kind.value}`" in text, kind
    for enum in (MacroAction, EventAction, EventSide, TradeKind):
        for member in enum:
            assert f"`{member.value}`" in text, member
