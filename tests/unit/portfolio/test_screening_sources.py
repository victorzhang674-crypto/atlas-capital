"""The screen's sources (Stage 37, plan D7): holdings from the thesis registry read point in
time, alpha extremes, earnings, unusual moves and news spikes from a `DataView`."""

from datetime import date

import pandas as pd
import pytest
from screening_world import AS_OF, STOCKS, ScreeningWorld, build_screening_world
from ulid import ULID

from atlas.agents.thesis import ThesisRegistry
from atlas.core.calendar import TradingCalendar
from atlas.core.clock import SimClock
from atlas.core.config import ScreeningConfig
from atlas.core.types import (
    Direction,
    InvestmentThesis,
    ReturnDistribution,
    ScreenSource,
    ThesisStatus,
)
from atlas.portfolio.screening import (
    alpha_reasons,
    earnings_reasons,
    holding_reasons,
    move_reasons,
    move_z,
    news_reasons,
    news_spikes,
    unusual_moves,
)

CONFIG = ScreeningConfig()
CAL = TradingCalendar()
DAY = AS_OF


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> ScreeningWorld:
    return build_screening_world(tmp_path_factory.mktemp("screening-world"))


# --- holdings from the registry ------------------------------------------------------------


def _thesis_id(ticker: str, n: int) -> str:
    seed = int.from_bytes(ticker.encode(), "big") * 100 + n
    return f"th_{ULID.from_bytes(seed.to_bytes(16, 'big'))}"


def thesis(ticker: str, as_of: date, n: int = 0) -> InvestmentThesis:
    return InvestmentThesis(
        id=_thesis_id(ticker, n),
        ticker=ticker,
        as_of=as_of,
        direction=Direction.LONG,
        exp_return=ReturnDistribution(p10=-0.05, p50=0.03, p90=0.10),
        horizon_days=60,
        conviction=0.5,
        kill_criteria=("price_below(10)",),
        evidence=("rpt:a", "rpt:b", "rpt:c"),
    )


def registry_with_states() -> ThesisRegistry:
    """AAA: review row (trigger); BBB: invalidated; CCC: review due 04-30; DDD: due later;
    EEE: researched today; FFF: a version 30 sessions old; GGG: rows after the day only."""
    reg = ThesisRegistry(clock=SimClock(DAY))
    old = CAL.offset(DAY, -10)
    for t in ("AAA", "BBB", "CCC", "DDD"):
        reg.publish(
            thesis(t, old), entry_price=100, entry_day=old, review_due=date(2024, 6, 1), run_id="r"
        )
    reg.set_review(
        reg.current("AAA").thesis.id,
        due=CAL.offset(DAY, -1),
        reason="move_2sigma",
        day=CAL.offset(DAY, -1),
    )
    reg.transition(
        reg.current("BBB").thesis.id,
        ThesisStatus.INVALIDATED,
        day=CAL.offset(DAY, -2),
        reason="price_below(10)",
    )
    # CCC: a second version, published with a review due before the day
    reg.publish(
        thesis("CCC", CAL.offset(DAY, -5), 1),
        entry_price=100,
        entry_day=old,
        review_due=CAL.offset(DAY, -1),
        run_id="r",
    )
    reg.publish(
        thesis("EEE", DAY), entry_price=100, entry_day=DAY, review_due=date(2024, 6, 1), run_id="r"
    )
    far = CAL.offset(DAY, -30)
    reg.publish(
        thesis("FFF", far), entry_price=100, entry_day=far, review_due=date(2024, 8, 1), run_id="r"
    )
    later = CAL.offset(DAY, 3)
    reg.publish(
        thesis("GGG", later),
        entry_price=100,
        entry_day=later,
        review_due=date(2024, 8, 1),
        run_id="r",
    )
    # DDD: a later invalidation that the day must not see
    reg.transition(
        reg.current("DDD").thesis.id, ThesisStatus.INVALIDATED, day=later, reason="later"
    )
    return reg


def test_holdings_states_are_read_from_the_registry_point_in_time() -> None:
    scan = holding_reasons(
        registry_with_states(),
        ["AAA", "BBB", "CCC", "DDD", "EEE", "FFF", "GGG", "HHH"],
        day=DAY,
        cycle=20,
        calendar=CAL,
    )
    got = {(s, r.source): r for s, r in scan.reasons}
    assert got[("AAA", ScreenSource.THESIS_TRIGGER)].detail == "review (move_2sigma) on 2024-04-30"
    assert got[("BBB", ScreenSource.THESIS_TRIGGER)].detail == "thesis INVALIDATED on 2024-04-29"
    assert got[("CCC", ScreenSource.REVIEW_DUE)].detail == "review due 2024-04-30"
    assert scan.researched_today == frozenset({"EEE"})
    assert scan.ages["AAA"] == 10 and scan.ages["CCC"] == 5 and scan.ages["FFF"] == 30
    assert scan.ages["GGG"] is None and scan.ages["HHH"] is None  # nothing known by the day
    assert scan.ages["DDD"] == 10
    sources = {(s, r.source) for s, r in scan.reasons}
    assert ("DDD", ScreenSource.THESIS_TRIGGER) not in sources  # its invalidation is later
    assert not any(s == "DDD" and r.source is ScreenSource.REVIEW_DUE for s, r in scan.reasons)
    # rotation: FFF overdue (30 >= 20), GGG and HHH never researched (as of the day)
    rotation = {s for s, r in scan.reasons if r.source is ScreenSource.ROTATION}
    assert {"FFF", "GGG", "HHH"} <= rotation
    assert "EEE" not in {s for s, _ in scan.reasons}


# --- alpha ----------------------------------------------------------------------------------


def alpha_frame(n: int) -> pd.DataFrame:
    symbols = [f"A{k:03d}" for k in range(n)]
    return pd.DataFrame(
        {"score": [float(k) for k in range(n)], "exp_return_ann": 0.01, "confidence": 0.5},
        index=pd.Index(symbols, name="symbol"),
    )


def test_alpha_extremes_are_the_top_and_bottom_deciles() -> None:
    reasons = alpha_reasons(alpha_frame(35), CONFIG)  # ⌊3.5⌋ = 3 a side
    assert sorted(reasons) == ["A000", "A001", "A002", "A032", "A033", "A034"]
    assert reasons["A000"].score == pytest.approx(2 * abs(0.5 / 35 - 0.5))
    assert reasons["A034"].score == pytest.approx(2 * abs(34.5 / 35 - 0.5))
    assert reasons["A002"].detail == "bottom 0.1 of 35: score +2.00"
    assert reasons["A034"].detail == "top 0.1 of 35: score +34.00"


def test_too_few_scored_names_give_no_alpha_candidates() -> None:
    assert alpha_reasons(alpha_frame(19), CONFIG) == {}
    assert len(alpha_reasons(alpha_frame(20), CONFIG)) == 4


def test_alpha_ties_are_ranked_by_symbol() -> None:
    frame = alpha_frame(20).assign(score=0.0)
    assert sorted(alpha_reasons(frame, CONFIG)) == ["A000", "A001", "A018", "A019"]


def test_a_broken_alpha_frame_is_refused() -> None:
    with pytest.raises(ValueError, match="alpha frame"):
        alpha_reasons(alpha_frame(30).rename_axis("ticker"), CONFIG)


# --- earnings -------------------------------------------------------------------------------


def test_earnings_in_the_window_score_by_closeness(world: ScreeningWorld) -> None:
    reasons = earnings_reasons(world.view(), list(STOCKS), CONFIG)
    assert sorted(reasons) == ["S03", "S04", "S09"]
    assert reasons["S09"].score == pytest.approx(1.0)  # today, after the cutoff
    assert reasons["S03"].score == pytest.approx(1 - 2 / 11)
    assert reasons["S04"].score == pytest.approx(1 - 10 / 11)
    assert reasons["S03"].detail == "earnings 2024-05-03 (2 days)"


def test_earnings_known_only_after_the_cutoff_are_invisible(world: ScreeningWorld) -> None:
    assert earnings_reasons(world.view("dirty"), list(STOCKS), CONFIG) == earnings_reasons(
        world.view(), list(STOCKS), CONFIG
    )


# --- moves ----------------------------------------------------------------------------------


def test_an_idiosyncratic_jump_is_unusual(world: ScreeningWorld) -> None:
    reasons = move_reasons(world.view(), list(STOCKS), CONFIG)
    assert set(reasons) == {"S07", "S08"}
    assert reasons["S07"].detail.startswith("move z +")
    assert reasons["S08"].detail.startswith("move z -")
    assert reasons["S07"].detail.endswith("on 2024-04-30")
    assert 0 < reasons["S08"].score <= 1


def test_a_market_wide_move_is_not_unusual(world: ScreeningWorld) -> None:
    assert move_reasons(world.view("shock"), list(STOCKS), CONFIG) == {}


def test_the_decision_day_s_own_bar_is_never_read(world: ScreeningWorld) -> None:
    clean = move_reasons(world.view(), list(STOCKS), CONFIG)
    assert move_reasons(world.view("dirty"), list(STOCKS), CONFIG) == clean
    assert "S20" not in clean


def _returns(last: list[float], n_hist: int = 60) -> pd.DataFrame:
    import numpy as np

    rng = np.random.default_rng(1)
    hist = rng.normal(0.0, 0.01, (n_hist, len(last)))
    hist = (hist - hist.mean(axis=0)) / hist.std(axis=0, ddof=1) * 0.01
    data = np.vstack([hist, last])
    return pd.DataFrame(data, columns=[f"X{k}" for k in range(len(last))])


def test_move_z_is_the_residual_over_its_own_sigma() -> None:
    config = CONFIG.model_copy(update={"move_min_names": 100})  # raw returns: no market
    z = move_z(_returns([0.03, -0.01]), config)
    assert z["X0"] == pytest.approx(3.0)
    assert z["X1"] == pytest.approx(-1.0)


def test_a_move_of_exactly_move_z_is_not_beyond_it() -> None:
    z = pd.Series({"AT": 3.0, "BEYOND": 3.0001, "DOWN": -3.5, "SMALL": 1.0, "HUGE": -9.0})
    reasons = unusual_moves(z, CONFIG, date(2024, 4, 30))
    assert sorted(reasons) == ["BEYOND", "DOWN", "HUGE"]
    assert reasons["DOWN"].score == pytest.approx(3.5 / 6.0)
    assert reasons["HUGE"].score == 1.0  # capped at z_full
    assert reasons["DOWN"].detail == "move z -3.5 on 2024-04-30"


def test_too_short_a_history_or_no_last_return_gives_no_z() -> None:
    frame = _returns([0.05, float("nan")], n_hist=39)
    assert move_z(frame, CONFIG).empty  # 39 < move_min_obs 40, and X1 has no last return
    raw = CONFIG.model_copy(update={"move_min_names": 100})
    assert list(move_z(_returns([0.05, float("nan")], n_hist=40), raw).index) == ["X0"]


def test_the_market_move_is_the_cross_sectional_median() -> None:
    # 12 names: the median last return (+2%) is the market; X0 is +5%, so its residual is +3%
    last = [0.05] + [0.02] * 11
    z = move_z(_returns(last), CONFIG)  # move_min_names 10 <= 12: adjusted
    assert z["X0"] == pytest.approx(0.03 / 0.01, rel=0.05)
    assert abs(z["X5"]) < 0.5


# --- news -----------------------------------------------------------------------------------


def test_a_news_burst_is_a_spike_and_busy_or_thin_names_are_not(world: ScreeningWorld) -> None:
    reasons = news_reasons(world.view(), list(STOCKS), CONFIG)
    assert set(reasons) == {"S11"}
    # 9 articles against 1 a day: z = (9 - 1) / 1 = 8, score min(8 / 6, 1) = 1
    assert reasons["S11"].detail == "9 articles in 24 h vs 1.0 a day (z +8.0)"
    assert reasons["S11"].score == 1.0


def test_articles_after_the_cutoff_are_not_counted(world: ScreeningWorld) -> None:
    assert news_reasons(world.view("dirty"), list(STOCKS), CONFIG) == news_reasons(
        world.view(), list(STOCKS), CONFIG
    )


def test_news_spikes_need_both_the_z_and_the_article_count() -> None:
    volume = pd.DataFrame(
        [
            [9, *[1] * 19],  # z = (9 - 1) / 1 = 8 > 3, 9 >= 5
            [4, *[0] * 19],  # z = 4 > 3, but 4 < news_min_articles
            [8, *[6] * 19],  # z = 2 / sqrt(6) < 3: busy, not a spike
            [5, *[0] * 19],  # z = (5 - 0) / sqrt(max(0, 1)) = 5 > 3 and 5 >= 5
            [0] * 20,
        ],
        index=pd.Index(["SPK", "THIN", "BUSY", "NEW", "NONE"], name="symbol"),
        columns=range(20),
    )
    reasons = news_spikes(volume, CONFIG)
    assert sorted(reasons) == ["NEW", "SPK"]
    assert reasons["NEW"].score == pytest.approx(5 / 6)
    assert reasons["NEW"].detail == "5 articles in 24 h vs 0.0 a day (z +5.0)"


def test_a_spike_exactly_at_news_z_is_not_beyond_it() -> None:
    volume = pd.DataFrame(
        [[5, *[2] * 19]],  # mu 2: z = 3 / sqrt(2) = 2.12; and [7, 2...]: z = 5 / 1.41 = 3.54
        index=pd.Index(["AAA"], name="symbol"),
        columns=range(20),
    )
    assert news_spikes(volume, CONFIG) == {}
    exact = pd.DataFrame(
        [[5, *[0.0] * 19]], index=pd.Index(["AAA"], name="symbol"), columns=range(20)
    )
    assert news_spikes(exact, CONFIG.model_copy(update={"news_z": 5.0, "z_full": 6.0})) == {}


def test_a_zero_earnings_window_means_today_only(world: ScreeningWorld) -> None:
    config = CONFIG.model_copy(update={"earnings_window_days": 0})
    reasons = earnings_reasons(world.view(), list(STOCKS), config)
    assert sorted(reasons) == ["S09"]
    assert reasons["S09"].score == 1.0
