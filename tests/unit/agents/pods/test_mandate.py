"""Stage 38 task 4: the mandate validator clips proposals and logs each clip (plan D5)."""

import math
from datetime import date

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from structlog.testing import capture_logs

from atlas.agents.pods import Clip, clip_proposal
from atlas.core.config import PodMandate
from atlas.core.types import PodProposal, View

DAY = date(2026, 11, 24)
MEMBERS = ("AAA", "BBB", "CCC", "DDD", "EEE")
MANDATE = PodMandate(max_names=3, max_gross=1.0, min_horizon_days=21, max_horizon_days=126)


def _view(ticker: str, exp_return: float, confidence: float = 0.6, horizon: int = 63) -> View:
    return View(ticker=ticker, exp_return=exp_return, confidence=confidence, horizon_days=horizon)


def _proposal(*views: View, weights: dict[str, float] | None = None) -> PodProposal:
    return PodProposal(id="prop_01JTEST0000000000000000000", pod="fundamental_ls", as_of=DAY,
                       views=views, target_weights=weights, rationale="test")  # fmt: skip


def _clip(proposal: PodProposal, mandate: PodMandate = MANDATE, max_gross: float = 2.0,
          members: tuple[str, ...] = MEMBERS) -> tuple[PodProposal, tuple[Clip, ...]]:  # fmt: skip
    return clip_proposal(proposal, mandate, members=members, max_gross=max_gross)


def test_a_proposal_inside_the_mandate_is_returned_unchanged() -> None:
    proposal = _proposal(_view("AAA", 0.1), _view("BBB", -0.1), weights={"CCC": 0.2})
    clipped, clips = _clip(proposal)
    assert clipped == proposal and clips == ()


def test_names_outside_the_universe_on_the_day_are_removed() -> None:
    clipped, clips = _clip(_proposal(_view("AAA", 0.1), _view("ZZZ", 0.1), weights={"YYY": 0.1}))
    assert [v.ticker for v in clipped.views] == ["AAA"]
    assert clipped.target_weights == {}
    assert {(c.ticker, c.kind) for c in clips} == {("ZZZ", "universe"), ("YYY", "universe")}


def test_shorts_are_removed_from_a_long_only_pod() -> None:
    mandate = MANDATE.model_copy(update={"short_allowed": False})
    clipped, clips = _clip(_proposal(_view("AAA", 0.1), _view("BBB", -0.1),
                                     weights={"CCC": -0.1, "DDD": 0.1}), mandate)  # fmt: skip
    assert [v.ticker for v in clipped.views] == ["AAA"]
    assert dict(clipped.target_weights or {}) == {"DDD": 0.1}
    assert {(c.ticker, c.kind) for c in clips} == {("BBB", "side"), ("CCC", "side")}


def test_longs_are_removed_from_a_short_only_pod() -> None:
    mandate = MANDATE.model_copy(update={"long_allowed": False})
    clipped, clips = _clip(_proposal(_view("AAA", 0.1), _view("BBB", -0.1)), mandate)
    assert [v.ticker for v in clipped.views] == ["BBB"]
    assert [(c.ticker, c.kind) for c in clips] == [("AAA", "side")]


def test_a_zero_return_view_takes_no_side_and_stays() -> None:
    mandate = MANDATE.model_copy(update={"short_allowed": False})
    clipped, clips = _clip(_proposal(_view("AAA", 0.0)), mandate)
    assert len(clipped.views) == 1 and clips == ()


def test_too_many_names_drops_the_lowest_confidence() -> None:
    views = (_view("AAA", 0.1, 0.9), _view("BBB", 0.1, 0.5), _view("CCC", 0.1, 0.7),
             _view("DDD", -0.1, 0.5), _view("EEE", 0.1, 0.8))  # fmt: skip
    clipped, clips = _clip(_proposal(*views))
    assert [v.ticker for v in clipped.views] == ["AAA", "CCC", "EEE"]  # original order kept
    assert sorted((c.ticker, c.kind) for c in clips) == [("BBB", "max_names"), ("DDD", "max_names")]


def test_name_cap_counts_views_and_weights_together() -> None:
    clipped, clips = _clip(_proposal(_view("AAA", 0.1, 0.9), _view("BBB", 0.1, 0.8),
                                     weights={"BBB": 0.1, "CCC": 0.3, "DDD": -0.1}))  # fmt: skip
    names = {v.ticker for v in clipped.views} | set(clipped.target_weights or {})
    assert names == {"AAA", "BBB", "CCC"}  # views first, then the largest |weight|
    assert [(c.ticker, c.kind) for c in clips] == [("DDD", "max_names")]


def test_duplicate_views_keep_the_most_confident() -> None:
    clipped, clips = _clip(_proposal(_view("AAA", 0.1, 0.4), _view("AAA", 0.2, 0.7)))
    assert [(v.ticker, v.confidence) for v in clipped.views] == [("AAA", 0.7)]
    assert [(c.ticker, c.kind) for c in clips] == [("AAA", "duplicate")]


@pytest.mark.parametrize(("horizon", "clipped_to"), [(5, 21), (200, 126)])
def test_horizons_are_clipped_into_range(horizon: int, clipped_to: int) -> None:
    clipped, clips = _clip(_proposal(_view("AAA", 0.1, horizon=horizon)))
    assert clipped.views[0].horizon_days == clipped_to
    assert [(c.ticker, c.kind) for c in clips] == [("AAA", "horizon")]


def test_gross_above_the_cap_is_scaled_down() -> None:
    clipped, clips = _clip(_proposal(weights={"AAA": 0.9, "BBB": -0.6}))  # gross 1.5 > 1.0
    weights = dict(clipped.target_weights or {})
    assert math.isclose(sum(abs(w) for w in weights.values()), 1.0)
    assert math.isclose(weights["AAA"] / weights["BBB"], 0.9 / -0.6)
    assert [(c.ticker, c.kind) for c in clips] == [(None, "gross")]


def test_the_fund_gross_limit_caps_a_looser_pod_mandate() -> None:
    clipped, _ = _clip(_proposal(weights={"AAA": 0.6}), max_gross=0.5)
    assert math.isclose(dict(clipped.target_weights or {})["AAA"], 0.5)


def test_every_clip_is_logged() -> None:
    with capture_logs() as logs:
        _clip(_proposal(_view("ZZZ", 0.1), _view("AAA", 0.1, horizon=5)))
    clips = [e for e in logs if e["event"] == "pod.mandate.clip"]
    assert {(e["pod"], e["ticker"], e["kind"]) for e in clips} == {
        ("fundamental_ls", "ZZZ", "universe"), ("fundamental_ls", "AAA", "horizon")}  # fmt: skip
    assert all(e["detail"] for e in clips)


_tickers = st.sampled_from((*MEMBERS, "ZZZ", "YYY"))
_views = st.builds(
    View,
    ticker=_tickers,
    exp_return=st.floats(-2, 2, allow_nan=False),
    confidence=st.floats(0, 1),
    horizon_days=st.integers(1, 400),
)
_mandates = st.builds(
    PodMandate,
    long_allowed=st.booleans(),
    short_allowed=st.just(True),
    max_names=st.integers(1, 6),
    max_gross=st.floats(0.05, 3.0),
    min_horizon_days=st.integers(1, 30),
    max_horizon_days=st.integers(30, 300),
)


@settings(max_examples=300, deadline=None)
@given(
    views=st.lists(_views, max_size=8),
    weights=st.none()
    | st.dictionaries(_tickers, st.floats(-1.5, 1.5, allow_nan=False), max_size=6),
    mandate=_mandates,
    flip=st.booleans(),
)
def test_a_clipped_proposal_always_satisfies_the_mandate(
    views: list[View], weights: dict[str, float] | None, mandate: PodMandate, flip: bool
) -> None:
    if flip:  # also cover short-only mandates
        mandate = mandate.model_copy(update={"long_allowed": True, "short_allowed": False})
    clipped, _ = _clip(_proposal(*views, weights=weights), mandate, max_gross=2.0)
    w = dict(clipped.target_weights or {})
    names = [v.ticker for v in clipped.views]
    assert len(names) == len(set(names))
    assert len(set(names) | set(w)) <= mandate.max_names
    assert set(names) | set(w) <= set(MEMBERS)
    for v in clipped.views:
        assert mandate.min_horizon_days <= v.horizon_days <= mandate.max_horizon_days
        assert mandate.long_allowed or v.exp_return <= 0
        assert mandate.short_allowed or v.exp_return >= 0
    for x in w.values():
        assert mandate.long_allowed or x <= 0
        assert mandate.short_allowed or x >= 0
    assert sum(abs(x) for x in w.values()) <= min(mandate.max_gross, 2.0) + 1e-9
    clipped_again, clips_again = _clip(clipped, mandate, max_gross=2.0)
    assert clipped_again == clipped and clips_again == ()  # idempotent
