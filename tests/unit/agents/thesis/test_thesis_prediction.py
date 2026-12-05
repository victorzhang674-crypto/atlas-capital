"""`thesis_prediction`: the Director's thesis as a scored `Prediction` (Stage 36, plan D8).

The confidence is the probability that the direction is right implied by the stated
quantiles: a piecewise-linear CDF through (p10, .10), (p50, .50), (p90, .90), tails extended
with the neighbouring segment's slope and bounded to [0, 1]; the confidence is then clipped to
[.02, .98]. Every expectation below is computed by hand.
"""

from datetime import UTC, datetime

import pytest
from tests.unit.agents.thesis.thesis_helpers import make_thesis

from atlas.agents.thesis.prediction import (
    CONFIDENCE_MAX,
    CONFIDENCE_MIN,
    implied_cdf,
    prediction_id_for,
    thesis_prediction,
)
from atlas.core.types import Direction, ReturnDistribution

MADE = datetime(2024, 5, 1, 12, 0, tzinfo=UTC)
DIST = ReturnDistribution(p10=-0.05, p50=0.04, p90=0.15)


def test_cdf_hits_the_three_knots() -> None:
    assert implied_cdf(DIST, -0.05) == pytest.approx(0.10)
    assert implied_cdf(DIST, 0.04) == pytest.approx(0.50)
    assert implied_cdf(DIST, 0.15) == pytest.approx(0.90)


def test_cdf_interpolates_linearly_between_knots() -> None:
    # slope of the lower segment: 0.4 / 0.09; at 0.0: 0.1 + 0.05 * 0.4 / 0.09
    assert implied_cdf(DIST, 0.0) == pytest.approx(0.1 + 0.05 * 0.4 / 0.09)
    # upper segment slope 0.4 / 0.11; at 0.10: 0.5 + 0.06 * 0.4 / 0.11
    assert implied_cdf(DIST, 0.10) == pytest.approx(0.5 + 0.06 * 0.4 / 0.11)


def test_cdf_tails_follow_the_neighbouring_slope_and_stay_in_the_unit_interval() -> None:
    d = ReturnDistribution(p10=-0.20, p50=0.0, p90=0.20)  # slope 2 per unit on both sides
    assert implied_cdf(d, -0.25) == pytest.approx(0.0)  # 0.10 - 0.05 * 2 = 0
    assert implied_cdf(d, -0.30) == pytest.approx(0.0)  # would be negative
    assert implied_cdf(d, -0.22) == pytest.approx(0.10 - 0.02 * 2.0)
    assert implied_cdf(d, 0.22) == pytest.approx(0.90 + 0.02 * 2.0)
    assert implied_cdf(d, 0.30) == pytest.approx(1.0)  # would exceed 1


def test_cdf_is_monotone() -> None:
    xs = [x / 100 for x in range(-60, 61)]
    values = [implied_cdf(DIST, x) for x in xs]
    assert values == sorted(values)


def test_cdf_with_a_point_mass_is_a_step_that_includes_the_mass() -> None:
    d = ReturnDistribution(p10=0.0, p50=0.0, p90=0.1)
    assert implied_cdf(d, -0.01) == pytest.approx(0.0)
    assert implied_cdf(d, 0.0) == pytest.approx(0.5)  # right-continuous: F(0) = P(r <= 0)
    flat_all = ReturnDistribution(p10=0.02, p50=0.02, p90=0.02)
    assert implied_cdf(flat_all, 0.019) == pytest.approx(0.0)
    assert implied_cdf(flat_all, 0.02) == pytest.approx(1.0)


def _pred(direction: Direction, dist: ReturnDistribution = DIST, edge: float = 0.005):  # type: ignore[no-untyped-def]
    thesis = make_thesis(direction=direction, exp_return=dist)
    return thesis_prediction(thesis, MADE, version=1, edge_band=edge)


def test_long_confidence_is_the_probability_of_a_positive_return() -> None:
    p = _pred(Direction.LONG)
    assert p.forecast.confidence == pytest.approx(1 - (0.1 + 0.05 * 0.4 / 0.09))


def test_short_confidence_is_the_probability_of_a_negative_return() -> None:
    d = ReturnDistribution(p10=-0.15, p50=-0.04, p90=0.05)
    p = _pred(Direction.SHORT, d)
    assert p.forecast.confidence == pytest.approx(0.5 + 0.04 * 0.4 / 0.09)


def test_flat_confidence_is_the_probability_inside_the_edge_band() -> None:
    d = ReturnDistribution(p10=-0.05, p50=0.0, p90=0.05)
    p = _pred(Direction.FLAT, d, edge=0.005)
    # F(+0.005) - F(-0.005) = 2 * 0.005 * 0.4 / 0.05
    assert p.forecast.confidence == pytest.approx(0.08)


def test_confidence_is_clipped_to_the_open_interval() -> None:
    d = ReturnDistribution(p10=0.02, p50=0.05, p90=0.10)
    assert _pred(Direction.LONG, d).forecast.confidence == pytest.approx(CONFIDENCE_MAX)
    assert _pred(Direction.SHORT, d).forecast.confidence == pytest.approx(CONFIDENCE_MIN)
    narrow = ReturnDistribution(p10=0.0, p50=0.0, p90=0.0)
    assert _pred(Direction.FLAT, narrow).forecast.confidence == pytest.approx(CONFIDENCE_MAX)


def test_prediction_carries_the_thesis_fields() -> None:
    thesis = make_thesis(horizon_days=33)
    p = thesis_prediction(thesis, MADE, version=1, edge_band=0.005)
    assert p.source_agent == "research_director"
    assert p.made_at == MADE
    assert p.target == "AAPL"
    assert p.horizon_days == 33
    assert p.forecast.direction is Direction.LONG
    assert p.forecast.returns == thesis.exp_return
    assert not p.is_settled


def test_prediction_id_is_deterministic_per_thesis_and_version() -> None:
    thesis = make_thesis()
    a = prediction_id_for(thesis.id, 1)
    assert a == prediction_id_for(thesis.id, 1)
    assert a != prediction_id_for(thesis.id, 2)
    assert a != prediction_id_for(make_thesis(id=make_thesis().id.replace("0", "1", 1)).id, 1)
    assert a.startswith("pred_")
    assert thesis_prediction(thesis, MADE, version=1, edge_band=0.005).id == a
    assert thesis_prediction(thesis, MADE, version=2, edge_band=0.005).id != a


def test_the_upper_tail_uses_the_upper_segment_slope_when_the_median_is_not_zero() -> None:
    # Stage 36 Task 14 (mutation survivor): with p50 = 0 a slope over p90 + p50 equals the
    # right one over p90 - p50; DIST's p50 is 0.04. Upper slope 0.4 / 0.11.
    assert implied_cdf(DIST, 0.17) == pytest.approx(0.90 + 0.02 * 0.4 / 0.11)
