"""Stage 38 Task 5 (plan D4): the mandate validator. Every rule clips and logs; the result
always satisfies the mandate (a hypothesis property) and applying it again changes nothing."""

from datetime import date
from typing import Any

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from atlas.agents.pods.base import PodBook
from atlas.agents.pods.mandate import (
    GROSS_TOLERANCE,
    Clip,
    MandateRule,
    apply_mandate,
    mandate_violations,
)
from atlas.core.config import PodMandate
from atlas.core.types import IdPrefix, PodProposal, View, new_id

DAY = date(2024, 5, 1)
MEMBERS = frozenset({"AAPL", "MSFT", "NVDA", "JPM", "BAC", "XOM", "CVX", "PFE"})
OUTSIDE = ("ZZZ", "YYY")
EMPTY = PodBook.empty("p", DAY)


def _view(ticker: str, exp_return: float = 0.2, confidence: float = 0.5, horizon: int = 63) -> View:
    return View(ticker=ticker, exp_return=exp_return, confidence=confidence, horizon_days=horizon)


def _proposal(
    views: tuple[View, ...] = (),
    weights: dict[str, float] | None = None,
    exits: tuple[str, ...] = (),
) -> PodProposal:
    return PodProposal(
        id=new_id(IdPrefix.PROPOSAL),
        pod="p",
        as_of=DAY,
        views=views,
        target_weights=weights,
        exits=exits,
        rationale="r",
    )


def _apply(proposal: PodProposal, mandate: PodMandate | None = None, book: PodBook = EMPTY) -> Any:
    return apply_mandate(proposal, mandate or PodMandate(), universe=MEMBERS, book=book)


def _rules(result: Any) -> list[tuple[str, MandateRule]]:
    return [(c.ticker, c.rule) for c in result.clips]


def test_a_valid_proposal_comes_back_unchanged() -> None:
    book = PodBook("p", DAY, {"JPM": 0.02, "XOM": -0.01})
    proposal = _proposal((_view("AAPL"), _view("JPM", 0.1)), exits=("XOM",))
    result = _apply(proposal, book=book)
    assert result.proposal == proposal
    assert result.clips == ()


def test_rule_1_universe() -> None:
    result = _apply(_proposal((_view("ZZZ"), _view("AAPL")), {"YYY": 0.01, "MSFT": 0.02}))
    assert [v.ticker for v in result.proposal.views] == ["AAPL"]
    assert dict(result.proposal.target_weights) == {"MSFT": 0.02}
    assert _rules(result) == [("ZZZ", MandateRule.UNIVERSE), ("YYY", MandateRule.UNIVERSE)]
    assert "outside the pod universe" in result.clips[0].detail


def test_rule_2_side() -> None:
    long_only = PodMandate(short_allowed=False)
    result = _apply(
        _proposal((_view("AAPL", -0.2), _view("MSFT", 0.0), _view("JPM", 0.1)), {"XOM": -0.01}),
        long_only,
    )
    assert [v.ticker for v in result.proposal.views] == ["MSFT", "JPM"]  # a zero view has no side
    assert dict(result.proposal.target_weights) == {}
    assert _rules(result) == [("AAPL", MandateRule.SIDE), ("XOM", MandateRule.SIDE)]
    assert result.clips[0].detail == "short views are not allowed"
    short_only = PodMandate(long_allowed=False)
    result = _apply(_proposal((_view("AAPL", 0.2),)), short_only)
    assert result.proposal.views == () and result.clips[0].detail == "long views are not allowed"


def test_rule_3_horizon_keeps_the_annual_return() -> None:
    band = PodMandate(min_horizon_days=21, max_horizon_days=126)
    result = _apply(
        _proposal((_view("AAPL", 0.3, horizon=5), _view("MSFT", -0.1, horizon=252), _view("JPM"))),
        band,
    )
    views = {v.ticker: v for v in result.proposal.views}
    assert (views["AAPL"].horizon_days, views["AAPL"].exp_return) == (21, 0.3)
    assert (views["MSFT"].horizon_days, views["MSFT"].exp_return) == (126, -0.1)
    assert views["JPM"].horizon_days == 63
    assert _rules(result) == [("AAPL", MandateRule.HORIZON), ("MSFT", MandateRule.HORIZON)]
    assert result.clips[0].detail == "horizon 5 outside 21-126 trading days, set to 21"


def test_rule_4_max_names_drops_view_only_names_by_confidence_then_ticker() -> None:
    three = PodMandate(max_names=3)
    views = (
        _view("AAPL", confidence=0.9),
        _view("MSFT", confidence=0.4),
        _view("NVDA", confidence=0.4),
        _view("JPM", confidence=0.8),
        _view("BAC", confidence=0.1),
    )
    result = _apply(_proposal(views), three)
    assert [v.ticker for v in result.proposal.views] == ["AAPL", "MSFT", "JPM"]
    # BAC (lowest), then of MSFT / NVDA at 0.4 the later ticker (NVDA) first.
    assert _rules(result) == [("BAC", MandateRule.MAX_NAMES), ("NVDA", MandateRule.MAX_NAMES)]
    assert result.clips[0].detail == "more than 3 names"


def test_rule_4_max_names_then_drops_the_smallest_weights() -> None:
    two = PodMandate(max_names=2)
    result = _apply(
        _proposal((_view("AAPL", confidence=1.0),), {"MSFT": 0.05, "JPM": -0.01, "XOM": 0.02}), two
    )
    assert [v.ticker for v in result.proposal.views] == []
    assert dict(result.proposal.target_weights) == {"MSFT": 0.05, "XOM": 0.02}
    assert _rules(result) == [("AAPL", MandateRule.MAX_NAMES), ("JPM", MandateRule.MAX_NAMES)]


def test_rule_5_max_gross_scales_every_weight() -> None:
    capped = PodMandate(max_gross=0.10)
    result = _apply(_proposal(weights={"MSFT": 0.15, "JPM": -0.05}), capped)
    weights = dict(result.proposal.target_weights)
    assert weights == {"MSFT": pytest.approx(0.075), "JPM": pytest.approx(-0.025)}
    assert _rules(result) == [("*", MandateRule.MAX_GROSS)]
    assert result.clips[0].detail.startswith("gross 0.2000 over 0.1000: weights scaled by 0.500000")


def test_rule_6_exits_of_names_not_held_are_dropped() -> None:
    book = PodBook("p", DAY, {"XOM": 0.01})
    result = _apply(_proposal(exits=("XOM", "JPM")), book=book)
    assert result.proposal.exits == ("XOM",)
    assert _rules(result) == [("JPM", MandateRule.NOT_HELD)]


def test_rule_7_held_names_the_mandate_drops_are_exited() -> None:
    book = PodBook("p", DAY, {"AAPL": -0.02, "ZZZ": 0.01, "MSFT": 0.01, "JPM": 0.03, "BAC": 0.01})
    mandate = PodMandate(short_allowed=False, max_names=1)
    views = (_view("AAPL", -0.2), _view("MSFT", confidence=0.2), _view("JPM", confidence=0.9))
    result = _apply(_proposal(views), mandate, book)
    assert [v.ticker for v in result.proposal.views] == ["JPM"]
    assert result.proposal.exits == ("AAPL", "BAC", "MSFT", "ZZZ")
    added = {c.ticker: c.detail for c in result.clips if c.rule is MandateRule.EXIT_ADDED}
    assert added == {
        "AAPL": "held name dropped by rule side",
        "BAC": "held name neither kept nor exited",
        "MSFT": "held name dropped by rule max_names",
        "ZZZ": "held name outside the pod universe",
    }


def test_held_names_in_the_proposal_are_not_exited() -> None:
    book = PodBook("p", DAY, {"AAPL": 0.02, "MSFT": 0.01})
    result = _apply(_proposal((_view("AAPL"),), {"MSFT": 0.01}), book=book)
    assert result.proposal.exits == () and result.clips == ()


def test_target_weights_stay_none_when_none_were_sent() -> None:
    result = _apply(_proposal((_view("ZZZ"),)))
    assert result.proposal.target_weights is None


def test_violations_name_each_breach() -> None:
    book = PodBook("p", DAY, {"ZZZ": 0.01})
    mandate = PodMandate(short_allowed=False, max_names=1, max_gross=0.01, min_horizon_days=21)
    proposal = _proposal((_view("YYY", -0.1, horizon=5),), {"MSFT": 0.02}, exits=("JPM",))
    problems = mandate_violations(proposal, mandate, universe=MEMBERS, book=book)
    assert problems == (
        "view on YYY outside the universe",
        "view on YYY on a side not allowed",
        "view on YYY with horizon 5",
        "2 names, over 1",
        "gross 0.02 over 0.01",
        "exit of JPM, which is not held",
        "held ZZZ is neither kept nor exited",
    )
    clipped = apply_mandate(proposal, mandate, universe=MEMBERS, book=book).proposal
    assert mandate_violations(clipped, mandate, universe=MEMBERS, book=book) == ()


def test_clip_as_dict() -> None:
    assert Clip("AAPL", MandateRule.SIDE, "x").as_dict() == {
        "ticker": "AAPL",
        "rule": "side",
        "detail": "x",
    }


# --- the property: the result always satisfies the mandate ---------------------------------------

POOL = sorted(MEMBERS) + list(OUTSIDE)


@st.composite
def _cases(draw: st.DrawFn) -> tuple[PodProposal, PodMandate, PodBook]:
    sides = draw(st.sampled_from([(True, True), (True, False), (False, True)]))
    low = draw(st.integers(1, 504))
    mandate = PodMandate(
        long_allowed=sides[0],
        short_allowed=sides[1],
        max_names=draw(st.integers(1, 6)),
        max_gross=draw(st.floats(0.01, 4.0)),
        min_horizon_days=low,
        max_horizon_days=draw(st.integers(low, 504)),
        max_weight=draw(st.one_of(st.none(), st.floats(0.001, 1.0))),
    )
    names = draw(st.permutations(POOL))
    n_views, n_weights = draw(st.integers(0, 6)), draw(st.integers(0, 4))
    view_names = names[:n_views]
    weight_names = draw(st.lists(st.sampled_from(POOL), max_size=n_weights, unique=True))
    real = st.floats(-1.0, 1.0, allow_nan=False)
    views = tuple(
        View(
            ticker=t,
            exp_return=draw(real),
            confidence=draw(st.floats(0.0, 1.0)),
            horizon_days=draw(st.integers(1, 504)),
        )
        for t in view_names
    )
    weights = {t: draw(real.filter(lambda w: w != 0)) for t in weight_names}
    send_weights = draw(st.booleans())
    held = draw(st.lists(st.sampled_from(POOL), max_size=6, unique=True))
    book = PodBook("p", DAY, {t: draw(real.filter(lambda w: w != 0)) for t in held})
    listed = set(view_names) | (set(weight_names) if send_weights else set())
    exits = tuple(
        draw(
            st.lists(
                st.sampled_from([t for t in POOL if t not in listed] or ["AAPL"]),
                max_size=4,
                unique=True,
            )
        )
    )
    exits = tuple(t for t in exits if t not in listed)
    proposal = _proposal(views, weights if send_weights else None, exits)
    return proposal, mandate, book


@settings(max_examples=400, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(_cases())
def test_the_result_always_satisfies_the_mandate(
    case: tuple[PodProposal, PodMandate, PodBook],
) -> None:
    proposal, mandate, book = case
    result = apply_mandate(proposal, mandate, universe=MEMBERS, book=book)
    assert mandate_violations(result.proposal, mandate, universe=MEMBERS, book=book) == ()
    again = apply_mandate(result.proposal, mandate, universe=MEMBERS, book=book)
    assert again.proposal == result.proposal
    assert again.clips == ()
    # Clipping never adds a view or a weight and never changes a view's return or confidence.
    before = {v.ticker: v for v in proposal.views}
    for view in result.proposal.views:
        assert (view.exp_return, view.confidence) == (
            before[view.ticker].exp_return,
            before[view.ticker].confidence,
        )
    assert set(result.proposal.target_weights or {}) <= set(proposal.target_weights or {})
    # Every held name ends kept or exited; nothing not held is exited.
    kept = {v.ticker for v in result.proposal.views} | set(result.proposal.target_weights or {})
    assert set(book.held) <= kept | set(result.proposal.exits)
    assert set(result.proposal.exits) <= set(book.held)
    if mandate_violations(proposal, mandate, universe=MEMBERS, book=book) == ():
        assert result.proposal == proposal and result.clips == ()


# --- from the mutation run (Task 10) -------------------------------------------------------------


def test_a_zero_view_has_no_side_under_a_short_only_mandate() -> None:
    short_only = PodMandate(long_allowed=False)
    result = _apply(
        _proposal((_view("MSFT", 0.0), _view("AAPL", 0.1), _view("JPM", -0.1))), short_only
    )
    assert [v.ticker for v in result.proposal.views] == ["MSFT", "JPM"]
    assert [c.as_dict() for c in result.clips] == [
        {"ticker": "AAPL", "rule": "side", "detail": "long views are not allowed"}
    ]


def test_each_clip_says_what_it_changed() -> None:
    long_only = PodMandate(short_allowed=False)
    book = PodBook("p", DAY, {"JPM": 0.02})
    proposal = _proposal((_view("ZZZ"),), {"YYY": 0.01, "XOM": -0.01, "JPM": 0.02}, exits=("PFE",))
    result = _apply(proposal, long_only, book=book)
    assert [c.as_dict() for c in result.clips] == [
        {"ticker": "ZZZ", "rule": "universe", "detail": "view on a name outside the pod universe"},
        {"ticker": "YYY", "rule": "universe", "detail": "target weight outside the pod universe"},
        {"ticker": "XOM", "rule": "side", "detail": "short weights are not allowed"},
        {"ticker": "PFE", "rule": "not_held", "detail": "exit of a name the pod does not hold"},
    ]


def test_max_names_drops_the_smallest_weights_first() -> None:
    weights = {"AAPL": 0.01, "MSFT": 0.03, "NVDA": -0.02, "JPM": 0.04}
    result = _apply(_proposal(weights=weights), PodMandate(max_names=2))
    assert dict(result.proposal.target_weights) == {"MSFT": 0.03, "JPM": 0.04}
    assert _rules(result) == [("AAPL", MandateRule.MAX_NAMES), ("NVDA", MandateRule.MAX_NAMES)]


def test_a_gross_exactly_at_the_tolerance_is_inside_the_mandate() -> None:
    mandate = PodMandate(max_gross=0.5)
    at = 0.5 + GROSS_TOLERANCE
    result = _apply(_proposal(weights={"AAPL": at}), mandate)
    assert dict(result.proposal.target_weights) == {"AAPL": at}
    assert result.clips == ()
    assert mandate_violations(result.proposal, mandate, universe=MEMBERS, book=EMPTY) == ()


def test_violations_name_each_problem() -> None:
    proposal = _proposal(weights={"ZZZ": 0.01, "XOM": -0.01})
    problems = mandate_violations(
        proposal, PodMandate(short_allowed=False), universe=MEMBERS, book=EMPTY
    )
    assert problems == ("weight on ZZZ outside the universe", "weight on XOM on a side not allowed")


# --- Stage 40 (plan D2): the per-name cap `max_weight` -------------------------------------------


def test_max_weight_sets_a_weight_beyond_the_cap_to_the_bound() -> None:
    mandate = PodMandate(max_weight=0.015)
    proposal = _proposal(weights={"AAPL": 0.02, "JPM": -0.03, "XOM": 0.015, "PFE": -0.01})
    result = _apply(proposal, mandate)
    assert result.proposal.target_weights == {
        "AAPL": 0.015,
        "JPM": -0.015,
        "XOM": 0.015,
        "PFE": -0.01,
    }
    assert _rules(result) == [("AAPL", MandateRule.MAX_WEIGHT), ("JPM", MandateRule.MAX_WEIGHT)]
    assert (
        result.clips[0].detail
        == "weight 0.020000 beyond the per-name cap 0.015000: set to 0.015000"
    )
    assert (
        result.clips[1].detail
        == "weight -0.030000 beyond the per-name cap 0.015000: set to -0.015000"
    )
    assert mandate_violations(result.proposal, mandate, universe=MEMBERS, book=EMPTY) == ()


def test_max_weight_none_leaves_every_weight() -> None:
    proposal = _proposal(weights={"AAPL": 0.9, "JPM": -0.5})
    result = _apply(proposal, PodMandate(max_gross=4.0))
    assert result.proposal == proposal and result.clips == ()


def test_max_weight_applies_before_max_names_and_max_gross() -> None:
    # Capped first, all three weigh 0.1: max_names drops the later ticker of the tie (XOM), not
    # JPM (the smallest before the cap); the two left are scaled to the 0.1 gross.
    mandate = PodMandate(max_weight=0.1, max_names=2, max_gross=0.1)
    proposal = _proposal(weights={"AAPL": 0.5, "JPM": 0.12, "XOM": -0.3})
    result = _apply(proposal, mandate)
    assert result.proposal.target_weights == {
        "AAPL": pytest.approx(0.05),
        "JPM": pytest.approx(0.05),
    }
    assert _rules(result) == [
        ("AAPL", MandateRule.MAX_WEIGHT),
        ("JPM", MandateRule.MAX_WEIGHT),
        ("XOM", MandateRule.MAX_WEIGHT),
        ("XOM", MandateRule.MAX_NAMES),
        ("*", MandateRule.MAX_GROSS),
    ]


def test_max_weight_does_not_touch_views() -> None:
    proposal = _proposal((_view("AAPL", 0.9, 1.0),))
    result = _apply(proposal, PodMandate(max_weight=0.01))
    assert result.proposal == proposal and result.clips == ()


def test_violations_name_a_weight_beyond_the_cap() -> None:
    mandate = PodMandate(max_weight=0.015)
    proposal = _proposal(weights={"AAPL": 0.0151, "JPM": -0.015})
    assert mandate_violations(proposal, mandate, universe=MEMBERS, book=EMPTY) == (
        "weight on AAPL beyond the per-name cap 0.015",
    )
