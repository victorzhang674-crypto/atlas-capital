"""Stages 38-39: the public API of `atlas.agents.pods` and its docs page."""

import ast
from pathlib import Path

import atlas.agents.pods as pods
from atlas.agents.pods.mandate import MandateRule
from atlas.agents.pods.statarb import PairEventKind
from atlas.agents.pods.systematic import ExitReason
from atlas.core.config import PodMandate, PodPMConfig, StatArbPodConfig, SystematicPodConfig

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

PUBLIC = STAGE_38 | STAGE_39

PODS_DIR = Path(pods.__file__).resolve().parent


def test_public_api() -> None:
    assert set(pods.__all__) == PUBLIC
    assert len(pods.__all__) == len(set(pods.__all__))
    for name in PUBLIC:
        assert getattr(pods, name) is not None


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
    ):
        assert needle in text, needle
    for model in (PodMandate, PodPMConfig, SystematicPodConfig, StatArbPodConfig):
        for key in model.model_fields:
            assert f"`{key}`" in text, key
    for rule in MandateRule:
        assert f"`{rule.value}`" in text, rule
    for reason in ExitReason:
        assert f"`{reason.value}`" in text, reason
    for kind in PairEventKind:
        assert f"`{kind.value}`" in text, kind
