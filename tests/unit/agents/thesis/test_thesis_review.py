"""Stage 36 Task 6: the daily evaluation of a thesis and its review triggers (plan D4)."""

import math
from datetime import date

import pytest
from agent_helpers import StepClock
from thesis_helpers import DAY, T0, make_thesis, thesis_id

from atlas.agents.thesis.kill_criteria import KillContext, Status
from atlas.agents.thesis.registry import ThesisRecord, ThesisRegistry
from atlas.agents.thesis.review import (
    ReviewAction,
    evaluate_daily,
    initial_review_due,
    review,
    thesis_sigma,
)
from atlas.core.calendar import TradingCalendar
from atlas.core.config import DirectorConfig
from atlas.core.types import Direction, ReturnDistribution, ThesisStatus

CAL = TradingCalendar()
CONFIG = DirectorConfig()
ENTRY = 190.0
# Thesis p10 -0.05, p90 0.12: sigma = 0.17 / (2 * 1.2815515655446004) = 0.066326; 2 sigma = 0.13265.
TWO_SIGMA = 2 * 0.17 / (2 * 1.2815515655446004)


def record(**overrides: object) -> ThesisRecord:
    reg = ThesisRegistry(clock=StepClock(T0))
    return reg.publish(
        make_thesis(**overrides),
        entry_price=ENTRY,
        entry_day=DAY,
        review_due=None,
        run_id=None,
    )


def context(
    day: date,
    *,
    close: float | None = ENTRY,
    events: set[str] | None = frozenset(),  # type: ignore[assignment]
    direction: Direction = Direction.LONG,
    seen: list[date] | None = None,
    metrics: dict[str, float] | None = None,
) -> KillContext:
    def events_since(since: date) -> set[str] | None:
        if seen is not None:
            seen.append(since)
        return events

    return KillContext(
        day=day,
        direction=direction,
        entry_price=ENTRY,
        entry_day=DAY,
        last_close=lambda: close,
        metric=lambda name: (metrics or {}).get(name),
        events_since=events_since,
    )


def run(rec: ThesisRecord, ctx: KillContext):
    return review(rec, ctx, config=CONFIG, calendar=CAL)


DAY_10 = CAL.offset(DAY, 10)


def test_a_quiet_day_needs_nothing() -> None:
    report = run(record(), context(DAY_10, close=195.0))
    assert report.action is ReviewAction.NONE
    assert report.reasons == ()
    assert report.age_days == 10
    assert report.move == pytest.approx(195.0 / ENTRY - 1)
    assert report.sigma == pytest.approx(0.17 / (2 * 1.2815515655446004))
    assert [r.status for r in report.results] == [Status.CLEAR, Status.CLEAR]
    assert report.thesis_id == thesis_id(1)
    assert (report.ticker, report.day) == ("AAPL", DAY_10)


def test_a_hit_kill_criterion_invalidates() -> None:
    report = run(record(), context(DAY_10, close=149.0))  # price_below(150)
    assert report.action is ReviewAction.INVALIDATE
    assert report.reasons == ("kill_criterion",)
    assert "price_below(150)" in report.detail


def test_the_drawdown_criterion_invalidates() -> None:
    report = run(record(), context(DAY_10, close=ENTRY * 0.88))  # -12%, price above 150
    assert report.action is ReviewAction.INVALIDATE
    assert "drawdown_from_entry(0.12)" in report.detail


def test_a_kill_beats_an_expiry_and_a_review() -> None:
    late = CAL.offset(DAY, 41)
    report = run(record(), context(late, close=140.0, events={"earnings"}))
    assert report.action is ReviewAction.INVALIDATE


def test_a_thesis_expires_after_its_horizon_not_on_it() -> None:
    on_horizon = run(record(), context(CAL.offset(DAY, 40)))
    after = run(record(), context(CAL.offset(DAY, 41)))
    assert (on_horizon.action, on_horizon.age_days) == (ReviewAction.NONE, 40)
    assert (after.action, after.age_days) == (ReviewAction.EXPIRE, 41)
    assert after.reasons == ("expired",)


def test_an_expiry_beats_a_review() -> None:
    report = run(record(), context(CAL.offset(DAY, 41), events={"earnings"}))
    assert report.action is ReviewAction.EXPIRE


def test_earnings_since_the_version_make_it_due() -> None:
    seen: list[date] = []
    report = run(record(), context(DAY_10, events={"earnings"}, seen=seen))
    assert report.action is ReviewAction.REVIEW
    assert report.reasons == ("earnings",)
    assert seen == [DAY]  # events are read since the version's day
    assert run(record(), context(DAY_10, events={"fomc"})).action is ReviewAction.NONE


def test_events_are_counted_from_the_version_not_the_entry() -> None:
    reg = ThesisRegistry(clock=StepClock(T0))
    reg.publish(make_thesis(), entry_price=ENTRY, entry_day=DAY, review_due=None, run_id=None)
    revised_day = date(2024, 5, 20)
    second = reg.publish(
        make_thesis(id=thesis_id(2), as_of=revised_day),
        entry_price=999.0,
        entry_day=revised_day,
        review_due=None,
        run_id=None,
    )
    seen: list[date] = []
    review(second, context(CAL.offset(revised_day, 3), seen=seen), config=CONFIG, calendar=CAL)
    assert seen == [revised_day]


@pytest.mark.parametrize(
    ("move", "due"),
    [
        (TWO_SIGMA - 0.0002, False),
        (TWO_SIGMA + 0.0002, True),
        (-(TWO_SIGMA - 0.0002), False),
        (-(TWO_SIGMA + 0.0002), True),
        (0.0, False),
    ],
)
def test_a_move_beyond_two_sigma_makes_it_due(move: float, due: bool) -> None:
    # price_below(150) and the 12% drawdown stay clear: a +13.3% / -13.3% move (the drawdown is
    # measured on the thesis direction, so the short side uses a SHORT thesis below).
    thesis_kwargs = {"kill_criteria": ("price_below(100)",)}
    report = run(record(**thesis_kwargs), context(DAY_10, close=ENTRY * (1 + move)))
    assert (report.action is ReviewAction.REVIEW) is due
    if due:
        assert report.reasons == ("move_2sigma",)


def test_the_two_sigma_comes_from_the_thesis_own_distribution() -> None:
    wide = record(
        exp_return=ReturnDistribution(p10=-0.20, p50=0.05, p90=0.30),
        kill_criteria=("price_below(50)",),
    )
    # sigma = 0.5 / 2.563 = 0.195; 2 sigma = 0.39: a +20% move is nothing here.
    assert run(wide, context(DAY_10, close=ENTRY * 1.20)).action is ReviewAction.NONE
    assert run(wide, context(DAY_10, close=ENTRY * 1.41)).action is ReviewAction.REVIEW


def test_the_sigma_threshold_is_configurable() -> None:
    rec = record(kill_criteria=("price_below(100)",))
    strict = DirectorConfig(review_sigmas=1.0)
    out = review(rec, context(DAY_10, close=ENTRY * 1.08), config=strict, calendar=CAL)
    assert out.action is ReviewAction.REVIEW  # 1 sigma = 6.6%
    assert run(rec, context(DAY_10, close=ENTRY * 1.08)).action is ReviewAction.NONE


def test_an_unknown_criterion_is_a_review_trigger() -> None:
    report = run(record(), context(DAY_10, close=None))
    assert report.action is ReviewAction.REVIEW
    assert report.reasons == ("unknown_criterion",)
    assert report.move is None
    assert all(r.status is Status.UNKNOWN for r in report.results)


def test_reasons_come_in_a_fixed_order() -> None:
    report = run(
        record(kill_criteria=("metric_below(gross_margin, 0.1)",)),
        context(DAY_10, close=ENTRY * 1.2, events={"earnings"}),
    )
    assert report.reasons == ("earnings", "move_2sigma", "unknown_criterion")


def test_a_short_thesis_is_hit_by_a_rise() -> None:
    short = record(
        direction=Direction.SHORT,
        exp_return=ReturnDistribution(p10=-0.12, p50=-0.04, p90=0.05),
        kill_criteria=("price_above(220)", "drawdown_from_entry(0.1)"),
    )
    ctx = context(DAY_10, close=ENTRY * 1.10, direction=Direction.SHORT)
    assert run(short, ctx).action is ReviewAction.INVALIDATE


def test_the_move_is_nan_safe() -> None:
    report = run(record(), context(DAY_10, close=math.nan))
    assert report.move is None


# --- the first review date ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("earnings", "expected"),
    [
        (date(2024, 5, 30), date(2024, 5, 30)),  # before the horizon ends
        (None, CAL.offset(DAY, 40)),  # none known: the horizon end
        (date(2025, 1, 1), CAL.offset(DAY, 40)),  # after the horizon ends
        (DAY, CAL.offset(DAY, 40)),  # not after the as-of
        (date(2024, 4, 1), CAL.offset(DAY, 40)),  # already past
    ],
)
def test_the_first_review_is_the_earlier_of_earnings_and_the_horizon(
    earnings: date | None, expected: date
) -> None:
    assert initial_review_due(DAY, 40, earnings, CAL) == expected


# --- the daily run -------------------------------------------------------------------------------


def make_registry() -> ThesisRegistry:
    reg = ThesisRegistry(clock=StepClock(T0))
    for n, (ticker, crit) in enumerate(
        [("AAPL", "price_below(150)"), ("MSFT", "price_below(300)"), ("NVDA", "price_below(100)")]
    ):
        reg.publish(
            make_thesis(id=thesis_id(n + 1), ticker=ticker, kill_criteria=(crit,)),
            entry_price=ENTRY,
            entry_day=DAY,
            review_due=None,
            run_id=None,
        )
    return reg


def contexts(closes: dict[str, float | None], events: set[str] | None = None):
    def build(rec: ThesisRecord) -> KillContext:
        return context(
            DAY_10,
            close=closes[rec.thesis.ticker],
            events=events or set(),  # type: ignore[arg-type]
        )

    return build


def daily(reg: ThesisRegistry, build, day: date = DAY_10):
    return evaluate_daily(reg, day=day, context_for=build, config=CONFIG, calendar=CAL)


def test_the_daily_run_applies_the_transitions() -> None:
    reg = make_registry()
    reports = daily(reg, contexts({"AAPL": 140.0, "MSFT": 190.0, "NVDA": 191.0}))
    assert [r.ticker for r in reports] == ["AAPL", "MSFT", "NVDA"]  # by ticker
    assert [r.action for r in reports] == [
        ReviewAction.INVALIDATE,  # AAPL below 150
        ReviewAction.INVALIDATE,  # MSFT below 300 (the price is 190)
        ReviewAction.NONE,
    ]
    assert reg.get(thesis_id(1)).status is ThesisStatus.INVALIDATED  # type: ignore[union-attr]
    assert reg.get(thesis_id(2)).status is ThesisStatus.INVALIDATED  # type: ignore[union-attr]
    assert reg.get(thesis_id(3)).status is ThesisStatus.ACTIVE  # type: ignore[union-attr]
    assert reg.get(thesis_id(1)).day == DAY_10  # type: ignore[union-attr]
    assert "price_below(150)" in reg.get(thesis_id(1)).note  # type: ignore[union-attr]


def test_the_daily_run_expires_old_theses() -> None:
    reg = make_registry()
    late = CAL.offset(DAY, 45)

    closes = {"AAPL": 195.0, "MSFT": 400.0, "NVDA": 195.0}  # no kill criterion is near

    def build(rec: ThesisRecord) -> KillContext:
        return context(late, close=closes[rec.thesis.ticker])

    reports = daily(reg, build, late)
    assert {r.action for r in reports} == {ReviewAction.EXPIRE}
    assert reg.active() == ()
    assert reg.get(thesis_id(1)).status is ThesisStatus.EXPIRED  # type: ignore[union-attr]
    expired = reg.get(thesis_id(1))
    assert expired is not None and expired.day == late  # the row is the day's decision
    assert expired.note == "45 sessions old, beyond its 40-session horizon"


def test_a_finished_thesis_is_not_evaluated_again() -> None:
    reg = make_registry()
    build = contexts({"AAPL": 140.0, "MSFT": 400.0, "NVDA": 191.0})
    first = daily(reg, build)
    second = daily(reg, build)
    assert [r.ticker for r in first] == ["AAPL", "MSFT", "NVDA"]
    assert [r.ticker for r in second] == ["MSFT", "NVDA"]
    assert len(reg.history(thesis_id(1))) == 2  # published, invalidated: once


def test_a_review_is_recorded_once_per_reason_set() -> None:
    reg = make_registry()
    build = contexts({"AAPL": 195.0, "MSFT": 195.0, "NVDA": 195.0}, events={"earnings"})
    daily(reg, build)
    rows = reg.history(thesis_id(1))
    assert [(r.event, r.review_reason, r.review_due) for r in rows] == [
        ("published", None, None),
        ("review", "earnings", DAY_10),
    ]
    daily(reg, build)  # the same day again
    daily(reg, build, CAL.offset(DAY_10, 1))  # the next day, nothing new
    assert len(reg.history(thesis_id(1))) == 2
    moved = contexts({"AAPL": ENTRY * 1.2, "MSFT": 195.0, "NVDA": 195.0}, events={"earnings"})
    daily(reg, moved, CAL.offset(DAY_10, 2))
    rows = reg.history(thesis_id(1))
    assert rows[-1].review_reason == "earnings,move_2sigma"
    assert len(rows) == 3


def test_the_daily_run_of_an_empty_registry_is_empty() -> None:
    assert daily(ThesisRegistry(clock=StepClock(T0)), contexts({})) == ()


def test_the_daily_run_can_be_limited_to_one_ticker() -> None:
    reg = make_registry()
    closes = {"AAPL": 100.0, "MSFT": 100.0, "NVDA": 100.0}  # every kill criterion is hit
    reports = evaluate_daily(
        reg,
        day=DAY_10,
        context_for=contexts(closes),
        config=CONFIG,
        calendar=CAL,
        ticker="AAPL",
    )
    assert [r.ticker for r in reports] == ["AAPL"]
    assert [r.thesis.ticker for r in reg.active()] == ["MSFT", "NVDA"]  # the others are untouched


# --- Stage 36 Task 14: mutation survivors (whole detail sentences, the strict 2-sigma edge) --


def test_each_action_gives_its_whole_detail() -> None:
    two_hits = run(
        record(kill_criteria=("price_below(150)", "price_below(160)")), context(DAY_10, close=140.0)
    )
    assert two_hits.detail == "price_below(150); price_below(160)"
    expired = run(record(), context(CAL.offset(DAY, 41)))
    assert expired.detail == "41 sessions old, beyond its 40-session horizon"
    due = run(
        record(kill_criteria=("metric_below(gross_margin, 0.1)", "metric_above(roe, 0.3)")),
        context(DAY_10, close=ENTRY * 1.2, events={"earnings"}),
    )
    assert due.detail == (
        "earnings reported since 2024-05-01; moved +20.0% since entry (sigma 6.6%); "
        "cannot check metric_below(gross_margin, 0.1), metric_above(roe, 0.3)"
    )
    assert run(record(), context(DAY_10, close=195.0)).detail == ""


def test_a_move_of_exactly_the_threshold_is_not_beyond_it() -> None:
    # review_sigmas chosen so that review_sigmas x sigma is exactly 0.125 in floating point,
    # and 213.75 / 190 - 1 is exactly 0.125 too: the move equals the threshold, which is not
    # "beyond" it.
    rec = record(kill_criteria=("price_below(100)",))
    config = DirectorConfig(review_sigmas=1.8846346552126478)
    assert config.review_sigmas * thesis_sigma(-0.05, 0.12) == 0.125
    out = review(rec, context(DAY_10, close=213.75), config=config, calendar=CAL)
    assert out.move == 0.125
    assert out.action is ReviewAction.NONE
    above = review(rec, context(DAY_10, close=213.76), config=config, calendar=CAL)
    assert above.action is ReviewAction.REVIEW
