"""Stage 37 Task 9: the public API of `atlas.portfolio` and its documentation."""

import atlas.portfolio as portfolio
from atlas.portfolio import screening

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


def test_public_api() -> None:
    assert set(portfolio.__all__) == STAGE_37
    for name in STAGE_37:
        assert getattr(portfolio, name) is getattr(screening, name)


def test_every_public_function_has_a_docstring() -> None:
    for name in STAGE_37:
        obj = getattr(portfolio, name)
        if callable(obj) and not isinstance(obj, str):
            assert (obj.__doc__ or "").strip(), name


def test_the_module_docstring_states_the_rules() -> None:
    doc = screening.__doc__ or ""
    for heading in ("**Sources**", "**Priority**", "**Selection**", "**Rotation**", "**Cost**"):
        assert heading in doc
    assert "Proof" in doc
