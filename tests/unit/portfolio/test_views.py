"""Stage 41 Task 5: collecting the pods' views for Black-Litterman (plan D2; R1, R5, R9, R12)."""

import math
from collections.abc import Mapping, Sequence
from datetime import date, timedelta

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from atlas.agents.pods.base import proposal_id_for
from atlas.core.calendar import TradingCalendar
from atlas.core.config import AtlasConfig, BlackLittermanConfig
from atlas.core.errors import LookAheadError
from atlas.core.types import PodProposal, View
from atlas.portfolio.views import (
    DroppedView,
    PlacedView,
    ViewBasis,
    ViewSet,
    arithmetic_annual,
    collect_views,
    effective_confidence,
    horizon_factor,
)

AS_OF = date(2024, 3, 18)  # a Monday
CFG = AtlasConfig()
BL = BlackLittermanConfig()
CAL = TradingCalendar(config=CFG.calendar)
P = 252


def view(ticker: str, r: float, c: float, h: int = 21) -> View:
    return View(ticker=ticker, exp_return=r, confidence=c, horizon_days=h)


def proposal(
    pod: str,
    views: Sequence[View] = (),
    *,
    day: date = AS_OF,
    weights: Mapping[str, float] | None = None,
    exits: Sequence[str] = (),
) -> PodProposal:
    return PodProposal(
        id=proposal_id_for(pod, day),
        pod=pod,
        as_of=day,
        views=tuple(views),
        target_weights=weights,
        exits=tuple(exits),
        rationale="test",
    )


def collect(
    proposals: Sequence[PodProposal],
    *,
    trust: Mapping[str, float] | None = None,
    config: BlackLittermanConfig = BL,
    as_of: date = AS_OF,
) -> ViewSet:
    return collect_views(
        proposals,
        as_of=as_of,
        pods=CFG.pods,
        trust=trust,
        config=config,
        calendar=CAL,
        sessions_per_year=P,
    )


# --- arithmetic_annual (R1) ---------------------------------------------------------------------


@pytest.mark.parametrize("h", [1, 5, 21, 63, 252])
@pytest.mark.parametrize("r", [0.02, -0.03, 0.10])
def test_arithmetic_annual_recovers_the_horizon_return_and_annualises_it_linearly(
    h: int, r: float
) -> None:
    annual_compounded = (1 + r) ** (P / h) - 1
    assert arithmetic_annual(annual_compounded, h, sessions_per_year=P) == pytest.approx(
        (P / h) * r, rel=1e-12
    )


def test_arithmetic_annual_is_the_identity_at_a_full_year() -> None:
    assert arithmetic_annual(0.07, P, sessions_per_year=P) == pytest.approx(0.07, abs=1e-15)


def test_arithmetic_annual_example_five_percent_in_21_sessions() -> None:
    assert arithmetic_annual(1.05**12 - 1, 21, sessions_per_year=P) == pytest.approx(0.60)


def test_arithmetic_annual_is_odd_in_the_horizon_return() -> None:
    up = arithmetic_annual(1.04 ** (P / 21) - 1, 21, sessions_per_year=P)
    down = arithmetic_annual(0.96 ** (P / 21) - 1, 21, sessions_per_year=P)
    assert up == pytest.approx(-down, rel=1e-12)


@pytest.mark.parametrize("bad", [-1.0001, -2.0, math.nan, math.inf])
def test_arithmetic_annual_refuses_a_return_below_minus_one_or_non_finite(bad: float) -> None:
    with pytest.raises(ValueError, match="exp_return"):
        arithmetic_annual(bad, 21, sessions_per_year=P)


@pytest.mark.parametrize("h", [0, -3])
def test_arithmetic_annual_refuses_a_bad_horizon(h: int) -> None:
    with pytest.raises(ValueError, match="horizon"):
        arithmetic_annual(0.1, h, sessions_per_year=P)


def test_arithmetic_annual_refuses_bad_sessions_per_year() -> None:
    with pytest.raises(ValueError, match="sessions_per_year"):
        arithmetic_annual(0.1, 21, sessions_per_year=0)


def test_a_total_loss_gives_minus_the_annualised_horizon_loss() -> None:
    assert arithmetic_annual(-1.0, 21, sessions_per_year=P) == pytest.approx(-P / 21)


# --- effective_confidence (R5) ------------------------------------------------------------------


@pytest.mark.parametrize("c, t", [(0.3, 1.0), (0.3, 2.0), (0.5, 0.4), (0.9, 1.0)])
def test_effective_confidence_is_linear_in_trust_below_the_cap(c: float, t: float) -> None:
    assert effective_confidence(c, t, max_confidence=0.95) == pytest.approx(min(0.95, t * c))


def test_a_full_confidence_view_of_a_low_trust_pod() -> None:
    assert effective_confidence(1.0, 0.2, max_confidence=0.95) == pytest.approx(0.2)


def test_a_full_confidence_view_is_capped_below_one() -> None:
    assert effective_confidence(1.0, 1.0, max_confidence=0.95) == 0.95
    assert effective_confidence(0.5, 10.0, max_confidence=0.95) == 0.95


def test_zero_trust_gives_zero_effective_confidence_not_nan() -> None:
    assert effective_confidence(1.0, 0.0, max_confidence=0.95) == 0.0
    assert effective_confidence(0.0, 1.0, max_confidence=0.95) == 0.0


# --- horizon_factor (R9) ------------------------------------------------------------------------


@pytest.mark.parametrize(
    "h, expected", [(1, 0.2), (2, 0.4), (4, 0.8), (5, 1.0), (21, 1.0), (252, 1.0)]
)
def test_horizon_factor(h: int, expected: float) -> None:
    assert horizon_factor(h, 5) == pytest.approx(expected)


def test_horizon_factor_refuses_a_bad_short_horizon() -> None:
    with pytest.raises(ValueError, match="short"):
        horizon_factor(5, 0)


# --- collect_views: flattening, basis, units ----------------------------------------------------


def test_views_are_flattened_by_pod_name_then_proposal_order() -> None:
    out = collect(
        [
            proposal("systematic", [view("B", 0.1, 0.5), view("A", 0.1, 0.5)]),
            proposal("global_macro", [view("SPY", 0.1, 0.5)]),
            proposal("fundamental_ls", [view("Z", 0.1, 0.5), view("Y", 0.1, 0.5)]),
        ]
    )
    assert [(v.pod, v.ticker) for v in out.rows] == [
        ("fundamental_ls", "Z"),
        ("fundamental_ls", "Y"),
        ("global_macro", "SPY"),
        ("systematic", "B"),
        ("systematic", "A"),
    ]


def test_the_basis_comes_from_the_pods_config() -> None:
    out = collect(
        [
            proposal("fundamental_ls", [view("A", 0.1, 0.5)]),
            proposal("global_macro", [view("SPY", 0.1, 0.5)]),
            proposal("systematic", [view("B", 0.1, 0.5)]),
        ]
    )
    assert {v.pod: v.basis for v in out.rows} == {
        "fundamental_ls": ViewBasis.TOTAL,
        "global_macro": ViewBasis.EXCESS,
        "systematic": ViewBasis.SECTOR_RELATIVE,
    }


def test_a_placed_view_carries_its_numbers() -> None:
    out = collect([proposal("global_macro", [view("SPY", 1.05**12 - 1, 0.4, 21)])])
    (v,) = out.rows
    assert isinstance(v, PlacedView)
    assert v.q_raw == pytest.approx(1.05**12 - 1)
    assert v.q_arith == pytest.approx(0.60)
    assert v.q_clipped == pytest.approx(0.50)  # clipped at max_abs_mu
    assert v.clipped is True
    assert v.confidence_raw == 0.4 and v.trust == 1.0
    assert v.confidence == pytest.approx(0.4) and v.capped is False
    assert v.horizon_days == 21 and v.horizon_factor == 1.0
    assert v.sessions_elapsed == 0


def test_the_q_clip_is_symmetric_and_listed_per_view() -> None:
    out = collect(
        [
            proposal(
                "global_macro",
                [view("UP", 5.0, 0.5), view("DN", -0.95, 0.5), view("OK", 0.10, 0.5)],
            )
        ]
    )
    by = {v.ticker: v for v in out.rows}
    assert by["UP"].q_clipped == 0.50 and by["UP"].clipped
    assert by["DN"].q_clipped == -0.50 and by["DN"].clipped
    assert not by["OK"].clipped and by["OK"].q_clipped == by["OK"].q_arith


def test_a_capped_view_is_listed_with_its_raw_and_effective_confidence() -> None:
    out = collect([proposal("global_macro", [view("SPY", 0.1, 1.0), view("QQQ", 0.1, 0.5)])])
    assert [v.ticker for v in out.capped] == ["SPY"]
    (capped,) = out.capped
    assert capped.confidence_raw == 1.0 and capped.confidence == 0.95


def test_the_short_horizon_factor_is_carried() -> None:
    out = collect([proposal("global_macro", [view("SPY", 0.1, 0.5, 2)])])
    assert out.rows[0].horizon_factor == pytest.approx(0.4)


def test_target_weights_and_exits_are_ignored_and_listed() -> None:
    out = collect(
        [
            proposal("statarb", weights={"A": 0.01, "B": -0.01}),
            proposal("event_driven", exits=["C"]),
            proposal("global_macro", [view("SPY", 0.1, 0.5)]),
        ]
    )
    assert [v.pod for v in out.rows] == ["global_macro"]
    assert out.weight_pods == ("statarb",)
    assert out.exit_pods == ("event_driven",)


def test_no_proposals_gives_an_empty_set() -> None:
    out = collect([])
    assert out.rows == () and out.dropped == () and out.capped == ()
    assert out.weight_pods == () and out.exit_pods == ()


# --- trust (R5) ---------------------------------------------------------------------------------


def test_trust_scales_the_confidence_and_a_missing_pod_gets_the_default() -> None:
    out = collect(
        [
            proposal("fundamental_ls", [view("A", 0.1, 0.4)]),
            proposal("global_macro", [view("SPY", 0.1, 0.4)]),
        ],
        trust={"fundamental_ls": 0.5},
        config=BlackLittermanConfig(default_trust=2.0),
    )
    by = {v.pod: v for v in out.rows}
    assert by["fundamental_ls"].trust == 0.5 and by["fundamental_ls"].confidence == pytest.approx(
        0.2
    )
    assert by["global_macro"].trust == 2.0 and by["global_macro"].confidence == pytest.approx(0.8)


def test_zero_trust_drops_every_view_of_the_pod() -> None:
    out = collect(
        [proposal("global_macro", [view("SPY", 0.1, 1.0), view("QQQ", 0.1, 0.5)])],
        trust={"global_macro": 0.0},
    )
    assert out.rows == ()
    assert [(d.pod, d.ticker, d.reason) for d in out.dropped] == [
        ("global_macro", "SPY", "zero_confidence"),
        ("global_macro", "QQQ", "zero_confidence"),
    ]


def test_a_zero_confidence_view_is_dropped() -> None:
    out = collect([proposal("global_macro", [view("SPY", 0.1, 0.0)])])
    assert out.rows == ()
    assert out.dropped[0].reason == "zero_confidence"


def test_a_subnormal_confidence_is_dropped_as_negligible() -> None:
    out = collect([proposal("global_macro", [view("SPY", 0.1, 5e-324), view("QQQ", 0.1, 1e-9)])])
    assert out.rows == ()
    assert [d.reason for d in out.dropped] == ["negligible_confidence", "negligible_confidence"]


def test_the_confidence_at_the_minimum_is_kept() -> None:
    out = collect([proposal("global_macro", [view("SPY", 0.1, BL.min_confidence)])])
    assert len(out.rows) == 1


@pytest.mark.parametrize("bad", [-0.1, math.nan, math.inf])
def test_a_bad_trust_value_raises(bad: float) -> None:
    with pytest.raises(ValueError, match="trust"):
        collect([proposal("global_macro", [view("SPY", 0.1, 0.5)])], trust={"global_macro": bad})


def test_a_trust_key_that_names_no_configured_pod_raises() -> None:
    # e.g. an agent-keyed map such as PodContext.trust must not silently leave every pod at 1.0
    with pytest.raises(ValueError, match="research_director"):
        collect(
            [proposal("global_macro", [view("SPY", 0.1, 0.5)])],
            trust={"research_director": 0.5},
        )


# --- pod checks ---------------------------------------------------------------------------------


def test_a_duplicate_pod_raises() -> None:
    with pytest.raises(ValueError, match="more than one"):
        collect(
            [
                proposal("global_macro", [view("SPY", 0.1, 0.5)]),
                proposal("global_macro", [view("QQQ", 0.1, 0.5)], day=AS_OF - timedelta(days=3)),
            ]
        )


def test_an_unconfigured_pod_raises() -> None:
    with pytest.raises(ValueError, match="unknown_pod"):
        collect([proposal("unknown_pod", [view("SPY", 0.1, 0.5)])])


@pytest.mark.parametrize("name", ["prior", "Momentum", "CLIP"])
def test_reserved_pod_names_raise(name: str) -> None:
    with pytest.raises(ValueError, match="reserved"):
        collect([proposal(name, [view("SPY", 0.1, 0.5)])])


# --- time (R12) ---------------------------------------------------------------------------------


def test_a_proposal_from_the_future_raises() -> None:
    with pytest.raises(LookAheadError):
        collect([proposal("global_macro", [view("SPY", 0.1, 0.5)], day=AS_OF + timedelta(days=1))])


def test_a_proposal_of_the_decision_day_is_fine() -> None:
    out = collect([proposal("global_macro", [view("SPY", 0.1, 0.5)], day=AS_OF)])
    assert out.rows[0].sessions_elapsed == 0


def test_a_view_expires_when_the_sessions_elapsed_reach_its_horizon() -> None:
    day = CAL.offset(AS_OF, -3)  # 3 sessions elapsed
    out = collect(
        [proposal("global_macro", [view("A", 0.1, 0.5, 3), view("B", 0.1, 0.5, 4)], day=day)]
    )
    assert [v.ticker for v in out.rows] == ["B"]
    assert [(d.ticker, d.reason) for d in out.dropped] == [("A", "expired")]
    assert out.rows[0].sessions_elapsed == 3


def test_a_proposal_older_than_the_limit_is_stale_but_ten_sessions_are_accepted() -> None:
    old = CAL.offset(AS_OF, -11)
    ok = CAL.offset(AS_OF, -10)
    out = collect(
        [
            proposal("global_macro", [view("A", 0.1, 0.5, 63)], day=old),
            proposal("systematic", [view("B", 0.1, 0.5, 63)], day=ok),
        ]
    )
    assert [(v.pod, v.sessions_elapsed) for v in out.rows] == [("systematic", 10)]
    assert [(d.pod, d.ticker, d.reason) for d in out.dropped] == [("global_macro", "A", "stale")]


def test_an_older_proposal_within_both_limits_is_accepted() -> None:
    day = CAL.offset(AS_OF, -5)
    out = collect([proposal("global_macro", [view("SPY", 0.1, 0.5, 21)], day=day)])
    assert out.rows[0].sessions_elapsed == 5


def test_expired_wins_over_stale_and_over_confidence() -> None:
    day = CAL.offset(AS_OF, -12)
    out = collect([proposal("global_macro", [view("SPY", 0.1, 0.0, 5)], day=day)])
    assert [d.reason for d in out.dropped] == ["expired"]


def test_the_age_limits_come_from_the_config() -> None:
    day = CAL.offset(AS_OF, -3)
    out = collect(
        [proposal("global_macro", [view("SPY", 0.1, 0.5, 21)], day=day)],
        config=BlackLittermanConfig(max_proposal_age_sessions=2),
    )
    assert out.dropped[0].reason == "stale"


def test_dropped_views_are_dropped_view_records() -> None:
    out = collect([proposal("global_macro", [view("SPY", 0.1, 0.0)])])
    assert out.dropped == (DroppedView(pod="global_macro", ticker="SPY", reason="zero_confidence"),)


# --- properties ---------------------------------------------------------------------------------


@settings(derandomize=True, deadline=None, max_examples=60)
@given(
    r=st.floats(-0.9, 10.0, allow_nan=False, allow_subnormal=False),
    c=st.floats(1e-4, 1.0, allow_nan=False, allow_subnormal=False),
    t=st.floats(0.0, 10.0, allow_nan=False, allow_subnormal=False),
    h=st.integers(1, 252),
)
def test_collected_numbers_stay_inside_their_bounds(r: float, c: float, t: float, h: int) -> None:
    out = collect(
        [proposal("global_macro", [view("SPY", r, c, h)])],
        trust={"global_macro": t},
    )
    assert len(out.rows) + len(out.dropped) == 1
    for v in out.rows:
        assert abs(v.q_clipped) <= BL.max_abs_mu
        assert BL.min_confidence <= v.confidence <= BL.max_confidence
        assert 0.0 < v.horizon_factor <= 1.0


# --- Task 9: boundaries and messages that mutation testing showed were not pinned ----------------


def test_one_session_a_year_and_a_one_session_short_horizon_are_valid() -> None:
    assert arithmetic_annual(0.10, 1, sessions_per_year=1) == pytest.approx(0.10)
    with pytest.raises(ValueError, match="sessions_per_year must be >= 1"):
        arithmetic_annual(0.10, 1, sessions_per_year=0)
    assert horizon_factor(1, 1) == 1.0 and horizon_factor(5, 1) == 1.0
    with pytest.raises(ValueError, match="short_horizon_days must be >= 1"):
        horizon_factor(5, 0)


def test_a_proposal_dated_after_the_decision_day_is_refused_with_both_dates() -> None:
    late = proposal("fundamental_ls", [view("XOM", 0.1, 0.5)], day=AS_OF + timedelta(days=1))
    with pytest.raises(LookAheadError, match=r"is dated 2024-03-19, after the decision day"):
        collect([late])


def test_a_negligible_confidence_is_dropped_with_its_pod_and_ticker() -> None:
    out = collect([proposal("fundamental_ls", [view("XOM", 0.1, 1e-7)])])
    assert out.rows == ()
    assert out.dropped == (DroppedView("fundamental_ls", "XOM", "negligible_confidence"),)


def test_a_confidence_exactly_at_the_cap_is_not_capped() -> None:
    at = collect([proposal("fundamental_ls", [view("XOM", 0.1, BL.max_confidence)])])
    assert at.rows[0].confidence == BL.max_confidence and not at.rows[0].capped
    above = collect([proposal("fundamental_ls", [view("XOM", 0.1, 0.96)])])
    assert above.rows[0].confidence == BL.max_confidence and above.rows[0].capped
