"""Stage 37 Task 9: the public API of `atlas.portfolio` and its documentation."""

from pathlib import Path

import atlas.portfolio as portfolio
from atlas.portfolio import black_litterman, screening, views

REPO_ROOT = Path(__file__).resolve().parents[3]

STAGE_37 = {
    "AUDIT_ACTOR",
    "CostEstimate",
    "HoldingScan",
    "alpha_reasons",
    "capacity",
    "day_budget_usd",
    "earnings_reasons",
    "estimate_cost_per_name",
    "holding_reasons",
    "merge_reasons",
    "move_reasons",
    "move_z",
    "news_reasons",
    "news_spikes",
    "priority",
    "rotation_quota",
    "rotation_reasons",
    "screen",
    "select_queue",
    "source_weights",
    "unusual_moves",
}

STAGE_41_BL = {
    "BLResult",
    "BLView",
    "Posterior",
    "bl_posterior",
    "equilibrium_prior",
    "expected_returns",
    "idzorek_omega",
    "market_betas",
    "market_weights",
    "momentum_tilt",
    "risk_aversion",
    "sectors_of",
}
STAGE_41_VIEWS = {
    "DroppedView",
    "PlacedView",
    "ViewBasis",
    "ViewSet",
    "arithmetic_annual",
    "collect_views",
    "effective_confidence",
    "horizon_factor",
}


def test_public_api() -> None:
    assert set(portfolio.__all__) == STAGE_37 | STAGE_41_BL | STAGE_41_VIEWS
    for name in STAGE_37:
        assert getattr(portfolio, name) is getattr(screening, name)
    for name in STAGE_41_BL:
        assert getattr(portfolio, name) is getattr(black_litterman, name)
    for name in STAGE_41_VIEWS:
        assert getattr(portfolio, name) is getattr(views, name)


def test_every_public_function_has_a_docstring() -> None:
    for name in portfolio.__all__:
        obj = getattr(portfolio, name)
        if callable(obj) and not isinstance(obj, str):
            assert (obj.__doc__ or "").strip(), name


def test_the_module_docstring_states_the_rules() -> None:
    doc = screening.__doc__ or ""
    for heading in ("**Sources**", "**Priority**", "**Selection**", "**Rotation**", "**Cost**"):
        assert heading in doc
    assert "Proof" in doc


def test_the_black_litterman_modules_state_their_units_and_rules() -> None:
    doc = black_litterman.__doc__ or ""
    for word in ("**Units.**", "**The maths**", "annual and arithmetic", "He and Litterman"):
        assert word in doc
    assert "What is dropped" in (views.__doc__ or "")


def test_the_black_litterman_page_explains_the_stage() -> None:
    page = (REPO_ROOT / "docs" / "black-litterman.md").read_text()
    for heading in (
        "# Black-Litterman",
        "## What it does",
        "## The maths",
        "## Units and return bases",
        "## What the prior is",
        "## View basis per pod",
        "## Confidence, trust and the cap",
        "## Guardrails",
        "## Correlated views",
        "## Cross-pod coupling",
        "## Failing safe",
        "## How to call it",
        "## Left to later stages",
    ):
        assert heading in page, heading
    for name in (
        "max_abs_mu",
        "max_confidence",
        "min_confidence",
        "short_horizon_days",
        "view_basis",
        "ExpectedReturns",
        "prior_only",
        "momentum_ic",
        "expected_returns",
        "views_by_pod",
        "source_contributions",
    ):
        assert name in page, name
    assert "without spillover from the other pods" not in page  # R10 corrected by D11


def test_the_pods_page_points_to_the_black_litterman_page() -> None:
    pods = (REPO_ROOT / "docs" / "pods.md").read_text()
    assert "black-litterman.md" in pods
