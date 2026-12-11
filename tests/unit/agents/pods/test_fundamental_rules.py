"""Stage 38 task 5: the Fundamental L/S pod's deterministic rules (plan D3, D4) on synthetic
LONG, SHORT, FLAT and INVALIDATED theses (brief note 2)."""

import math
from collections.abc import Collection, Mapping

import pytest
from pod_helpers import thesis
from structlog.testing import capture_logs

from atlas.agents.pods import PodBook
from atlas.agents.pods.fundamental_ls import RuleOutcome, apply_rules, eligible_opens, thesis_view
from atlas.core.config import OpenRules, PodMandate
from atlas.core.types import InvestmentThesis

RULES = OpenRules(min_conviction=0.5, pair_within_sector=True, agent_trust=0.8)
MANDATE = PodMandate(max_names=4, min_horizon_days=21, max_horizon_days=126)
SECTORS = {"AAA": "Tech", "BBB": "Tech", "CCC": "Energy", "DDD": "Energy", "EEE": "Health",
           "FFF": "Health", "GGG": "Utilities"}  # fmt: skip


def _run(
    theses: list[InvestmentThesis],
    *,
    book: Mapping[str, float] | None = None,
    opens: Collection[str] | None = None,
    exits: Collection[str] = (),
    rules: OpenRules = RULES,
    mandate: PodMandate = MANDATE,
) -> RuleOutcome:
    by_ticker = {t.ticker: t for t in theses}
    chosen = eligible_opens(by_ticker, PodBook(book), rules, mandate) if opens is None else opens
    return apply_rules(theses=by_ticker, book=PodBook(book), opens=chosen, exits=exits,
                       rules=rules, mandate=mandate, sector=SECTORS.get)  # fmt: skip


def _actions(outcome: RuleOutcome) -> dict[str, str]:
    return {d.ticker: d.action for d in outcome.decisions}


# --- view numbers come from the thesis -----------------------------------------------------


def test_view_numbers_are_computed_from_the_thesis() -> None:
    view = thesis_view(thesis("AAA", "SHORT", 0.7, p50=-0.05, horizon=42), trust=0.8)
    assert view.ticker == "AAA"
    assert math.isclose(view.exp_return, (1 - 0.05) ** (252 / 42) - 1)  # annualised p50
    assert math.isclose(view.confidence, 0.7 * 0.8)  # conviction x trust
    assert view.horizon_days == 42


# --- opening -------------------------------------------------------------------------------


def test_a_short_above_the_threshold_opens_and_below_does_not() -> None:
    outcome = _run([thesis("AAA", "SHORT", 0.6), thesis("CCC", "SHORT", 0.45)])
    assert [v.ticker for v in outcome.views] == ["AAA"]
    assert outcome.views[0].exp_return < 0
    assert _actions(outcome) == {"AAA": "open", "CCC": "skip"}


def test_exactly_at_the_threshold_opens() -> None:
    assert _actions(_run([thesis("AAA", "LONG", 0.5)])) == {"AAA": "open"}


def test_a_flat_thesis_opens_nothing() -> None:
    outcome = _run([thesis("AAA", "FLAT", 0.9)])
    assert outcome.views == () and _actions(outcome) == {"AAA": "skip"}
    assert eligible_opens({"AAA": thesis("AAA", "FLAT", 0.9)}, PodBook(), RULES, MANDATE) == ()


def test_inactive_theses_never_open() -> None:
    theses = [thesis("AAA", "LONG", 0.9, status=s) for s in ("INVALIDATED",)]
    theses += [
        thesis("CCC", "LONG", 0.9, status="EXPIRED"),
        thesis("EEE", "LONG", 0.9, status="CLOSED"),
    ]
    outcome = _run(theses, opens=["AAA", "CCC", "EEE"])
    assert outcome.views == ()
    assert set(_actions(outcome).values()) == {"skip"}


def test_the_pm_chooses_among_eligible_theses() -> None:
    outcome = _run([thesis("AAA", "LONG", 0.7), thesis("CCC", "LONG", 0.8)], opens=["CCC"])
    assert [v.ticker for v in outcome.views] == ["CCC"]
    assert _actions(outcome) == {"AAA": "skip", "CCC": "open"}


def test_the_pm_cannot_open_an_ineligible_name() -> None:
    outcome = _run([thesis("AAA", "LONG", 0.3)], opens=["AAA", "ZZZ"])
    assert outcome.views == ()
    assert _actions(outcome) == {"AAA": "skip", "ZZZ": "skip"}


def test_a_long_only_mandate_drops_short_opens() -> None:
    mandate = MANDATE.model_copy(update={"short_allowed": False})
    outcome = _run([thesis("AAA", "SHORT", 0.9), thesis("CCC", "LONG", 0.9)], mandate=mandate,
                   opens=["AAA", "CCC"])  # fmt: skip
    assert [v.ticker for v in outcome.views] == ["CCC"]
    reasons = {d.ticker: d.reason for d in outcome.decisions}
    assert "mandate" in reasons["AAA"]


# --- held names ----------------------------------------------------------------------------


@pytest.mark.parametrize("status", ["INVALIDATED", "EXPIRED", "CLOSED"])
def test_a_held_name_whose_thesis_is_finished_always_exits(status: str) -> None:
    outcome = _run([thesis("AAA", "LONG", 0.9, status=status)], book={"AAA": 0.03})
    assert outcome.exits == ("AAA",) and outcome.views == ()
    assert _actions(outcome) == {"AAA": "exit"}


def test_a_held_name_without_a_thesis_exits() -> None:
    outcome = _run([], book={"AAA": -0.02})
    assert outcome.exits == ("AAA",)


def test_a_held_name_whose_thesis_turned_flat_exits() -> None:
    outcome = _run([thesis("AAA", "FLAT", 0.4)], book={"AAA": 0.03})
    assert outcome.exits == ("AAA",)
    assert "FLAT" in outcome.decisions[0].reason


def test_a_held_name_below_the_threshold_with_an_active_thesis_is_kept() -> None:
    outcome = _run([thesis("AAA", "LONG", 0.3)], book={"AAA": 0.03})
    assert [v.ticker for v in outcome.views] == ["AAA"] and outcome.exits == ()
    assert _actions(outcome) == {"AAA": "hold"}


def test_the_pm_may_exit_a_held_name() -> None:
    outcome = _run([thesis("AAA", "LONG", 0.8)], book={"AAA": 0.03}, exits=["AAA"])
    assert outcome.exits == ("AAA",) and outcome.views == ()


def test_the_pm_cannot_exit_what_is_not_held() -> None:
    outcome = _run([thesis("AAA", "LONG", 0.8)], exits=["AAA"])
    assert outcome.exits == ()
    assert _actions(outcome) == {"AAA": "open"}


def test_a_held_name_whose_thesis_flipped_reopens_only_above_the_threshold() -> None:
    above = _run([thesis("AAA", "SHORT", 0.7)], book={"AAA": 0.03}, opens=["AAA"])
    assert above.exits == () and above.views[0].exp_return < 0
    assert _actions(above) == {"AAA": "flip"}
    below = _run([thesis("AAA", "SHORT", 0.3)], book={"AAA": 0.03}, opens=[])
    assert below.exits == ("AAA",) and below.views == ()


def test_a_held_short_in_a_now_long_only_pod_exits() -> None:
    mandate = MANDATE.model_copy(update={"short_allowed": False})
    outcome = _run([thesis("AAA", "SHORT", 0.8)], book={"AAA": -0.03}, mandate=mandate)
    assert outcome.exits == ("AAA",)


# --- the name cap and pairing ----------------------------------------------------------------


def test_max_names_keeps_holds_first_then_the_highest_conviction() -> None:
    theses = [thesis("AAA", "LONG", 0.3), thesis("BBB", "LONG", 0.9), thesis("CCC", "LONG", 0.6),
              thesis("EEE", "LONG", 0.8), thesis("GGG", "LONG", 0.7)]  # fmt: skip
    outcome = _run(theses, book={"AAA": 0.02}, mandate=MANDATE.model_copy(update={"max_names": 3}))
    assert sorted(v.ticker for v in outcome.views) == ["AAA", "BBB", "EEE"]
    reasons = {d.ticker: d.reason for d in outcome.decisions}
    assert "max_names" in reasons["GGG"] and "max_names" in reasons["CCC"]


def test_pairing_breaks_a_conviction_tie_in_favour_of_a_sector_pair() -> None:
    # Two slots; DDD (short, Energy) pairs with CCC (long, Energy); BBB (Tech, no partner)
    # ties with DDD at 0.6 and comes first by symbol.
    theses = [thesis("CCC", "LONG", 0.7), thesis("DDD", "SHORT", 0.6), thesis("BBB", "LONG", 0.6)]
    outcome = _run(theses, mandate=MANDATE.model_copy(update={"max_names": 2}))
    assert sorted(v.ticker for v in outcome.views) == ["CCC", "DDD"]
    unpaired = _run(theses, rules=RULES.model_copy(update={"pair_within_sector": False}),
                    mandate=MANDATE.model_copy(update={"max_names": 2}))  # fmt: skip
    assert sorted(v.ticker for v in unpaired.views) == ["BBB", "CCC"]  # tie broken by symbol


def test_pairing_counts_a_held_position_as_the_partner() -> None:
    theses = [thesis("AAA", "LONG", 0.5), thesis("BBB", "SHORT", 0.6), thesis("EEE", "LONG", 0.6)]
    outcome = _run(theses, book={"AAA": 0.02}, mandate=MANDATE.model_copy(update={"max_names": 2}))
    assert sorted(v.ticker for v in outcome.views) == ["AAA", "BBB"]  # BBB pairs the held AAA


def test_pairing_never_opens_below_the_threshold() -> None:
    theses = [thesis("CCC", "LONG", 0.7), thesis("DDD", "SHORT", 0.4)]
    assert [v.ticker for v in _run(theses).views] == ["CCC"]


# --- logging -------------------------------------------------------------------------------


def test_every_decision_is_logged() -> None:
    with capture_logs() as logs:
        outcome = _run([thesis("AAA", "LONG", 0.9), thesis("CCC", "LONG", 0.1)],
                       book={"EEE": 0.02})  # fmt: skip
    events = [e for e in logs if e["event"] == "pod.rule"]
    assert {(e["ticker"], e["action"]) for e in events} == {
        (d.ticker, d.action) for d in outcome.decisions}  # fmt: skip
    assert {d.ticker for d in outcome.decisions} == {"AAA", "CCC", "EEE"}
    assert all(e["reason"] for e in events)
