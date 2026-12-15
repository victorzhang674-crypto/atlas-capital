"""Stage 40 Task 3 (plan R9-R13, D4): the Global Macro pod's pure rules. The slate, the hedge
correlations, the trend-conflict rule, the views computed by code and the fail-safe path."""

import math
from datetime import date
from typing import Any

import numpy as np
import pandas as pd
import pytest

from atlas.agents.pods.base import PodBook
from atlas.agents.pods.global_macro import (
    MacroAction,
    MacroDecision,
    MacroDraft,
    MacroItem,
    MacroSlate,
    TrendRow,
    against_strong_trend,
    build_macro_slate,
    decide_macro,
    hedge_correlations,
    macro_view,
)
from atlas.agents.pods.mandate import MandateRule, apply_mandate, mandate_violations
from atlas.core.config import GlobalMacroPodConfig, PodMandate
from atlas.core.types import AssetView, Direction, MacroOutlook

DAY = date(2024, 5, 1)
POD = "global_macro"
CFG = GlobalMacroPodConfig()
MANDATE = PodMandate(max_names=30, max_gross=0.40, min_horizon_days=21, max_horizon_days=126)
SHARPE = 0.3
MEMBERS = ("SPY", "TLT", "GLD", "UUP", "XLE", "EEM")


def _outlook(*views: AssetView) -> MacroOutlook:
    return MacroOutlook(
        as_of=DAY,
        regime_summary="Late cycle.",
        growth="Slowing.",
        inflation="Sticky.",
        policy="On hold.",
        credit="Tight spreads.",
        risks=("A recession.",),
        asset_views=views,
        sector_tilts={"Energy": 0.2},
        risk_appetite=0.5,
        evidence=("macro:series:CPI",),
    )


def _av(etf: str, direction: Direction = Direction.LONG, conviction: float = 0.6) -> AssetView:
    return AssetView(etf=etf, direction=direction, conviction=conviction, horizon_days=63)


def _trend(blend: float, vol: float = 0.15) -> TrendRow:
    return TrendRow(blend=blend, exp_return=SHARPE * vol * blend)


def _slate(**kwargs: Any) -> MacroSlate:
    fields: dict[str, Any] = {
        "members": MEMBERS,
        "book": PodBook.empty(POD, DAY),
        "trends": {t: _trend(0.25) for t in MEMBERS},
        "vols": dict.fromkeys(MEMBERS, 0.15),
        "outlook": None,
        "outlook_low_quality": False,
        "hedges": CFG.hedges,
        "hedge_corrs": {"TLT": -0.31, "GLD": 0.05, "UUP": -0.2},
        "cfg": CFG,
    }
    fields.update(kwargs)
    return build_macro_slate(**fields)


def _d(
    etf: str,
    action: MacroAction = MacroAction.LONG,
    conviction: float = 0.8,
    *,
    hedge: bool = False,
    reason: str = "Because.",
) -> MacroDecision:
    return MacroDecision(
        etf=etf,
        action=action,
        conviction=conviction,
        hedge=hedge,
        reason=reason,
        evidence_ids=(f"trend:{etf}",),
    )


def _decide(slate: MacroSlate, *decisions: MacroDecision, status: str = "ok", **kw: Any) -> Any:
    draft = (
        MacroDraft(decisions=decisions, rationale="The book [E:pod:pnl].") if decisions else None
    )
    if status == "ok" and draft is None:
        draft = MacroDraft(decisions=(), rationale="Nothing to do.")
    return decide_macro(
        POD,
        DAY,
        slate,
        kw.pop("draft", draft),
        status=status,
        cfg=kw.pop("cfg", CFG),
        trust=kw.pop("trust", 1.0),
        sharpe_prior=SHARPE,
    )


# --- the slate ----------------------------------------------------------------------------------


def test_slate_lists_every_member_with_a_vol_and_marks_the_rest_ineligible() -> None:
    vols = dict.fromkeys(MEMBERS, 0.15) | {"EEM": float("nan"), "XLE": 0.0}
    del vols["UUP"]
    slate = _slate(vols=vols)
    assert [i.ticker for i in slate.items] == ["GLD", "SPY", "TLT"]
    assert dict(slate.ineligible) == {
        "EEM": "no volatility: cannot be sized",
        "UUP": "no volatility: cannot be sized",
        "XLE": "no volatility: cannot be sized",
    }


def test_slate_items_carry_trend_held_side_and_the_economists_view() -> None:
    book = PodBook(POD, DAY, {"TLT": 0.05, "XLE": -0.02})
    outlook = _outlook(_av("TLT", Direction.SHORT, 0.7), _av("SPY"), _av("QQQ"))
    trends = {"SPY": _trend(0.75), "TLT": _trend(-1.0, 0.2)}
    slate = _slate(book=book, outlook=outlook, trends=trends)
    items = {i.ticker: i for i in slate.items}
    assert items["TLT"].held == 0.05 and items["TLT"].held_side == 1
    assert items["XLE"].held_side == -1
    assert items["SPY"].held_side == 0
    assert items["TLT"].trend == trends["TLT"]
    assert items["GLD"].trend is None
    assert items["TLT"].economist == _av("TLT", Direction.SHORT, 0.7)
    assert items["GLD"].economist is None
    assert items["SPY"].vol == 0.15


def test_a_failed_outlook_shows_no_economist_view() -> None:
    slate = _slate(outlook=_outlook(_av("SPY")), outlook_low_quality=True)
    assert all(i.economist is None for i in slate.items)
    assert slate.outlook_low_quality is True


def test_the_first_economist_view_of_an_etf_counts() -> None:
    slate = _slate(outlook=_outlook(_av("SPY", conviction=0.9), _av("SPY", Direction.SHORT)))
    spy = next(i for i in slate.items if i.ticker == "SPY")
    assert spy.economist is not None and spy.economist.conviction == 0.9


def test_hedge_flags_stand_only_with_a_low_correlation() -> None:
    slate = _slate(hedge_corrs={"TLT": -0.31, "GLD": 0.05, "UUP": None})
    items = {i.ticker: i for i in slate.items}
    assert (items["TLT"].hedge, items["TLT"].hedge_allowed) == (True, True)
    assert (items["GLD"].hedge, items["GLD"].hedge_allowed) == (True, False)
    assert (items["UUP"].hedge, items["UUP"].hedge_allowed) == (True, False)
    assert (items["SPY"].hedge, items["SPY"].hedge_allowed) == (False, False)
    assert items["TLT"].hedge_corr == -0.31 and items["UUP"].hedge_corr is None
    at_bound = _slate(hedge_corrs={"TLT": 0.0})
    assert next(i for i in at_bound.items if i.ticker == "TLT").hedge_allowed is True


# --- hedge correlations ---------------------------------------------------------------------------


def _returns(n: int, seed: int = 7) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    spy = rng.normal(0, 0.01, n)
    noise = rng.normal(0, 0.01, n)
    idx = pd.bdate_range("2023-01-02", periods=n).date
    return pd.DataFrame(
        {"SPY": spy, "TLT": -0.5 * spy + 0.5 * noise, "GLD": noise, "UUP": spy}, index=idx
    )


def test_hedge_correlations_over_the_last_window() -> None:
    frame = _returns(300)
    got = hedge_correlations(frame, benchmark="SPY", hedges=("TLT", "GLD", "UUP"), window=126)
    tail = frame.tail(126)
    for h in ("TLT", "GLD", "UUP"):
        assert got[h] == pytest.approx(float(np.corrcoef(tail["SPY"], tail[h])[0, 1]))
    assert got["UUP"] == pytest.approx(1.0)
    assert got["TLT"] < 0


def test_hedge_correlations_need_enough_paired_sessions() -> None:
    frame = _returns(126)
    frame.loc[frame.index[:26], "GLD"] = np.nan  # 100 of 126 pairs: below 80%
    frame.loc[frame.index[:25], "TLT"] = np.nan  # 101 of 126: enough
    got = hedge_correlations(frame, benchmark="SPY", hedges=("TLT", "GLD"), window=126)
    assert got["GLD"] is None
    assert got["TLT"] is not None and math.isfinite(got["TLT"])
    short = hedge_correlations(_returns(50), benchmark="SPY", hedges=("TLT",), window=126)
    assert short["TLT"] is None


def test_hedge_correlations_of_a_flat_series_or_a_missing_column_are_none() -> None:
    frame = _returns(130)
    frame["GLD"] = 0.0
    got = hedge_correlations(frame, benchmark="SPY", hedges=("GLD", "UUP", "XXX"), window=126)
    assert got["GLD"] is None
    assert got["XXX"] is None
    assert got["UUP"] == pytest.approx(1.0)
    no_bench = hedge_correlations(
        frame.drop(columns="SPY"), benchmark="SPY", hedges=("TLT",), window=126
    )
    assert no_bench == {"TLT": None}


# --- the trend-conflict rule ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("side", "blend", "expected"),
    [
        (1, -0.5, True),  # exactly strong, against
        (1, -0.4999, False),  # not strong
        (-1, 0.75, True),
        (-1, -0.75, False),  # with the trend
        (1, 0.0, False),
        (1, None, False),  # no trend row: no strong trend
        (0, -1.0, False),  # no side
    ],
)
def test_against_strong_trend(side: int, blend: float | None, expected: bool) -> None:
    trend = None if blend is None else _trend(blend)
    assert against_strong_trend(side, trend, strong=0.5) is expected


def test_a_view_against_a_strong_trend_needs_the_conviction() -> None:
    slate = _slate(trends={"SPY": _trend(-0.75), "TLT": _trend(1.0), "GLD": _trend(-0.5)})
    proposal, clips, _ = _decide(
        slate,
        _d("SPY", MacroAction.LONG, 0.6),  # against, too weak: dropped
        _d("TLT", MacroAction.SHORT, 0.7),  # against, exactly 0.7: kept
        _d("GLD", MacroAction.LONG, 0.75),  # against, kept
    )
    assert [v.ticker for v in proposal.views] == ["GLD", "TLT"]
    assert [(c.ticker, c.rule) for c in clips] == [("SPY", MandateRule.POD_RULE)]
    assert clips[0].detail == (
        "long view against a strong trend (blend -0.75) needs conviction >= 0.70, got 0.60: dropped"
    )
    assert "Against the trend, dropped: SPY" in proposal.rationale


def test_a_weak_trend_never_blocks_a_view() -> None:
    slate = _slate(trends={"SPY": _trend(-0.25)})
    proposal, clips, _ = _decide(slate, _d("SPY", MacroAction.LONG, 0.1))
    assert [v.ticker for v in proposal.views] == ["SPY"] and clips == ()


def test_a_held_etf_whose_view_breaks_the_rule_exits() -> None:
    book = PodBook(POD, DAY, {"SPY": 0.05})
    slate = _slate(book=book, trends={"SPY": _trend(-1.0)})
    proposal, clips, _ = _decide(slate, _d("SPY", MacroAction.LONG, 0.5))
    assert proposal.views == () and proposal.exits == ("SPY",)
    assert clips[0].rule is MandateRule.POD_RULE


# --- the views --------------------------------------------------------------------------------


def test_macro_view_numbers() -> None:
    v = macro_view(
        "SPY", side=-1, conviction=0.8, vol=0.2, trust=1.5, horizon_days=63, sharpe_prior=0.3
    )
    assert v.ticker == "SPY"
    assert v.exp_return == pytest.approx(-1 * 0.3 * 0.2 * 0.8)
    assert v.confidence == 1.0  # 0.8 x 1.5 capped
    assert v.horizon_days == 63
    w = macro_view(
        "SPY", side=1, conviction=0.5, vol=0.1, trust=0.8, horizon_days=21, sharpe_prior=0.3
    )
    assert (w.exp_return, w.confidence, w.horizon_days) == (
        pytest.approx(0.015),
        pytest.approx(0.4),
        21,
    )


def test_decide_builds_views_from_the_pm_choices() -> None:
    slate = _slate()
    proposal, clips, details = _decide(
        slate,
        _d("SPY", MacroAction.LONG, 0.8),
        _d("EEM", MacroAction.SHORT, 0.5),
        _d("XLE", MacroAction.NONE, 0.0),
        trust=0.5,
    )
    views = {v.ticker: v for v in proposal.views}
    assert set(views) == {"EEM", "SPY"}
    assert views["SPY"].exp_return == pytest.approx(SHARPE * 0.15 * 0.8)
    assert views["EEM"].exp_return == pytest.approx(-SHARPE * 0.15 * 0.5)
    assert views["SPY"].confidence == pytest.approx(0.4)
    assert views["SPY"].horizon_days == CFG.view_horizon_days
    assert proposal.exits == () and clips == ()
    assert proposal.id.startswith("prop_") and proposal.pod == POD and proposal.as_of == DAY
    assert proposal.target_weights is None
    assert details["against_trend"] == []


def test_a_zero_conviction_long_is_no_view() -> None:
    proposal, _, _ = _decide(_slate(), _d("SPY", MacroAction.LONG, 0.0))
    assert proposal.views == ()


def test_a_zero_conviction_view_on_a_held_etf_exits_it() -> None:
    book = PodBook(POD, DAY, {"SPY": 0.05, "TLT": -0.02})
    proposal, clips, _ = _decide(
        _slate(book=book),
        _d("SPY", MacroAction.LONG, 0.0, reason="No edge left."),
        _d("TLT", MacroAction.SHORT, 0.0, reason="Done."),
    )
    assert proposal.views == () and proposal.exits == ("SPY", "TLT") and clips == ()
    assert "SPY (PM: No edge left.)" in proposal.rationale


def test_none_on_a_held_etf_exits_it() -> None:
    book = PodBook(POD, DAY, {"TLT": 0.05, "GLD": -0.02})
    proposal, _, _ = _decide(
        _slate(book=book),
        _d("TLT", MacroAction.NONE, 0.0, reason="Duration risk."),
        _d("GLD", MacroAction.SHORT, 0.6),
    )
    assert proposal.exits == ("TLT",)
    assert [v.ticker for v in proposal.views] == ["GLD"]
    assert "TLT (PM: Duration risk.)" in proposal.rationale


def test_a_flip_is_a_view_on_the_other_side() -> None:
    book = PodBook(POD, DAY, {"SPY": 0.05})
    proposal, _, _ = _decide(_slate(book=book), _d("SPY", MacroAction.SHORT, 0.6))
    assert proposal.views[0].exp_return < 0 and proposal.exits == ()


def test_the_first_decision_per_etf_counts() -> None:
    proposal, _, _ = _decide(
        _slate(), _d("SPY", MacroAction.LONG, 0.8), _d("SPY", MacroAction.SHORT, 0.9)
    )
    assert len(proposal.views) == 1 and proposal.views[0].exp_return > 0


def test_a_decision_on_an_unlisted_etf_changes_nothing() -> None:
    proposal, _, _ = _decide(_slate(), _d("QQQ", MacroAction.LONG, 0.9))
    assert proposal.views == ()


def test_hedges_carry_the_correlation_note() -> None:
    proposal, clips, details = _decide(
        _slate(),
        _d("TLT", MacroAction.LONG, 0.6, hedge=True),
        _d("GLD", MacroAction.LONG, 0.6, hedge=True),  # corr +0.05: the flag is dropped
        _d("SPY", MacroAction.LONG, 0.6, hedge=True),  # not a listed hedge
    )
    assert [v.ticker for v in proposal.views] == ["GLD", "SPY", "TLT"]  # the views stand
    assert details["hedges"] == {"TLT": -0.31}
    assert "hedge TLT: 126-session correlation to the benchmark -0.31" in proposal.rationale
    assert [(c.ticker, c.rule) for c in clips] == [
        ("GLD", MandateRule.POD_RULE),
        ("SPY", MandateRule.POD_RULE),
    ]
    assert clips[0].detail == "hedge flag dropped: correlation to the benchmark +0.05 above 0.00"
    assert clips[1].detail == "hedge flag dropped: not a listed hedge"


def test_a_hedge_with_no_correlation_loses_its_flag() -> None:
    _, clips, details = _decide(
        _slate(hedge_corrs={"TLT": None}), _d("TLT", MacroAction.LONG, 0.6, hedge=True)
    )
    assert details["hedges"] == {}
    assert clips[0].detail == "hedge flag dropped: no correlation to the benchmark"


def test_hedge_views_obey_the_trend_rule() -> None:
    slate = _slate(trends={"TLT": _trend(-1.0)})
    proposal, clips, details = _decide(slate, _d("TLT", MacroAction.LONG, 0.6, hedge=True))
    assert proposal.views == () and details["hedges"] == {}
    assert clips[0].detail.startswith("long view against a strong trend")


def test_held_etfs_outside_the_slate_are_left_to_the_mandate() -> None:
    # XLE held but ineligible (no vol) is a forced exit; QQQ held outside the members is the
    # mandate's (rule 7).
    vols = dict.fromkeys(MEMBERS, 0.15)
    del vols["XLE"]
    book = PodBook(POD, DAY, {"XLE": 0.02, "QQQ": 0.01})
    slate = _slate(book=book, vols=vols)
    proposal, _, _ = _decide(slate)
    assert proposal.exits == ("XLE",)
    assert "XLE (no volatility: cannot be sized)" in proposal.rationale
    clipped = apply_mandate(proposal, MANDATE, universe=MEMBERS, book=book)
    assert clipped.proposal.exits == ("XLE", "QQQ")
    assert mandate_violations(clipped.proposal, MANDATE, universe=MEMBERS, book=book) == ()


# --- fail safe (R13) ------------------------------------------------------------------------


@pytest.mark.parametrize("status", ["failed", "low_quality"])
def test_fail_safe_keeps_only_holds_the_trend_supports(status: str) -> None:
    book = PodBook(POD, DAY, {"SPY": 0.05, "TLT": -0.03, "GLD": 0.02, "EEM": 0.01})
    trends = {
        "SPY": _trend(0.5, 0.2),
        "TLT": _trend(-0.25),
        "GLD": _trend(-0.75),
        "EEM": _trend(0.0),
    }
    slate = _slate(book=book, trends=trends)
    draft = (
        MacroDraft(
            decisions=(_d("XLE", MacroAction.LONG, 0.9), _d("SPY", MacroAction.LONG, 0.9)),
            rationale="Bad answer.",
        )
        if status == "low_quality"
        else None
    )
    proposal, _, _ = _decide(slate, status=status, draft=draft)
    views = {v.ticker: v for v in proposal.views}
    assert set(views) == {"SPY", "TLT"}  # no open of XLE
    assert views["SPY"].exp_return == pytest.approx(trends["SPY"].exp_return)
    assert views["SPY"].confidence == 0.5
    assert views["TLT"].exp_return == pytest.approx(trends["TLT"].exp_return)
    assert views["TLT"].confidence == 0.25
    assert views["SPY"].horizon_days == CFG.view_horizon_days
    assert proposal.exits == ("EEM", "GLD")
    assert f"PM {status}" in proposal.rationale


def test_low_quality_exits_still_count() -> None:
    book = PodBook(POD, DAY, {"SPY": 0.05})
    slate = _slate(book=book, trends={"SPY": _trend(1.0)})
    draft = MacroDraft(decisions=(_d("SPY", MacroAction.NONE, 0.0),), rationale="x" * 2000)
    proposal, _, _ = _decide(slate, status="low_quality", draft=draft)
    assert proposal.exits == ("SPY",) and proposal.views == ()
    assert len(proposal.rationale.splitlines()[0]) == CFG.rationale_max_chars


def test_a_zero_conviction_view_of_a_low_quality_answer_still_exits() -> None:
    # A5: a LONG/SHORT at conviction 0 exits a held ETF when the answer is ok; it is an
    # exit-type answer, so it counts under low_quality too (exits add no risk), even where the
    # trend would keep the hold.
    book = PodBook(POD, DAY, {"SPY": 0.05, "GLD": 0.02})
    slate = _slate(book=book, trends={"SPY": _trend(1.0), "GLD": _trend(1.0)})
    draft = MacroDraft(
        decisions=(_d("SPY", MacroAction.LONG, 0.0, reason="No edge."),), rationale="x" * 2000
    )
    proposal, _, _ = _decide(slate, status="low_quality", draft=draft)
    assert proposal.exits == ("SPY",)
    assert [v.ticker for v in proposal.views] == ["GLD"]  # undecided: the trend keeps it
    assert "SPY (PM: No edge.)" in proposal.rationale


def test_an_ok_answer_that_leaves_a_hold_undecided_falls_back_to_the_trend() -> None:
    book = PodBook(POD, DAY, {"SPY": 0.05, "TLT": 0.02})
    slate = _slate(book=book, trends={"SPY": _trend(1.0), "TLT": _trend(-1.0)})
    proposal, _, _ = _decide(slate, _d("GLD", MacroAction.LONG, 0.6))
    assert [v.ticker for v in proposal.views] == ["GLD", "SPY"]
    assert proposal.exits == ("TLT",)


def test_skipped_with_no_items() -> None:
    slate = _slate(members=(), trends={}, vols={})
    proposal, clips, _ = _decide(slate, status="skipped", draft=None)
    assert proposal.views == () and proposal.exits == () and clips == ()
    assert proposal.rationale.startswith("PM skipped")


def test_macro_item_side_properties() -> None:
    item = MacroItem(ticker="SPY", vol=0.1, trend=_trend(-0.5))
    assert item.held_side == 0 and item.hedge is False and item.hedge_allowed is False
    assert TrendRow(blend=-0.5, exp_return=-0.01).side == -1
    assert TrendRow(blend=0.0, exp_return=0.0).side == 0
    assert TrendRow(blend=0.25, exp_return=0.01).strength == 0.25
