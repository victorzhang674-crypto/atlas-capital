"""Stage 40 Task 6: the Event-Driven pod's rules and its event book (plan R2-R6, R15, R16, D7).

Pure functions on plain data: the reaction sessions of an earnings event (BMO / AMC / unknown,
weekends and holidays, the margin of an estimated date), the pre-event and post-event
candidates (windows, universe, live trades, decided once, ranking, caps), the dated hard exits
of each trade kind, the forced exits of a decision, sizing, the decision from the PM's answer,
and the event book (serialised round trip, fingerprint, trimming)."""

import json
import math
from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any

import pandas as pd
import pytest

from atlas.agents.pods.event_driven import (
    EventAction,
    EventBook,
    EventDecision,
    EventDraft,
    EventSide,
    EventSlate,
    EventTrade,
    PostCandidate,
    PreCandidate,
    TradeKind,
    UpcomingEvent,
    decide_events,
    drift_exit_by,
    earliest_reaction,
    event_book_fingerprint,
    forced_exits,
    last_session_before_reaction,
    latest_reaction,
    post_event_candidates,
    post_key,
    pre_event_candidates,
    sessions_ahead,
    size_of,
    upcoming_earnings,
)
from atlas.agents.pods.mandate import MandateRule
from atlas.core.calendar import TradingCalendar
from atlas.core.config import AlphaPEADConfig, EventDrivenPodConfig, PodMandate
from atlas.core.errors import ConfigError
from atlas.quant.alpha.pead import LatestReaction

CAL = TradingCalendar()
CFG = EventDrivenPodConfig()
PEAD = AlphaPEADConfig()
FP = event_book_fingerprint(CFG, PEAD)
MANDATE = PodMandate(max_names=40, max_gross=0.20, max_weight=0.015)
DAY = date(2024, 3, 14)  # a Thursday
MEMBERS = frozenset({"AAA", "BBB", "CCC", "DDD", "EEE", "FFF", "GGG", "HHH", "III", "JJJ"})


def ev(symbol: str, day: date, tod: str = "BMO", source: str = "yahoo") -> UpcomingEvent:
    return UpcomingEvent(symbol=symbol, event_date=day, time_of_day=tod, source=source)


def after(n: int, day: date = DAY) -> date:
    return CAL.offset(day, n)


# --- reaction sessions ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("event_date", "tod", "earliest", "latest"),
    [
        (date(2024, 3, 14), "BMO", date(2024, 3, 14), date(2024, 3, 14)),
        (date(2024, 3, 14), "AMC", date(2024, 3, 15), date(2024, 3, 15)),
        (date(2024, 3, 14), "unknown", date(2024, 3, 14), date(2024, 3, 15)),
        # a Friday after the close reacts on Monday
        (date(2024, 3, 15), "AMC", date(2024, 3, 18), date(2024, 3, 18)),
        # a weekend date reacts on the next session whatever its time
        (date(2024, 3, 16), "unknown", date(2024, 3, 18), date(2024, 3, 18)),
        (date(2024, 3, 16), "BMO", date(2024, 3, 18), date(2024, 3, 18)),
        # Thursday 28 March 2024 after the close: Good Friday is a holiday, so Monday 1 April
        (date(2024, 3, 28), "AMC", date(2024, 4, 1), date(2024, 4, 1)),
        (date(2024, 3, 29), "unknown", date(2024, 4, 1), date(2024, 4, 1)),
    ],
)
def test_reaction_sessions(event_date: date, tod: str, earliest: date, latest: date) -> None:
    event = ev("AAA", event_date, tod)
    assert earliest_reaction(event, CAL, margin=3) == earliest  # a scheduled date: no margin
    assert latest_reaction(event, CAL, margin=3) == latest
    assert last_session_before_reaction(event, CAL, margin=3) == CAL.prev_session(earliest)


def test_an_estimated_date_gets_the_margin_on_each_side() -> None:
    event = ev("AAA", date(2024, 3, 28), "AMC", source="estimated")
    assert event.estimated
    assert earliest_reaction(event, CAL, margin=3) == CAL.offset(date(2024, 4, 1), -3)
    assert latest_reaction(event, CAL, margin=3) == CAL.offset(date(2024, 4, 1), 3)
    assert last_session_before_reaction(event, CAL, margin=3) == CAL.offset(date(2024, 4, 1), -4)
    assert earliest_reaction(event, CAL, margin=0) == date(2024, 4, 1)


def test_the_session_before_a_bmo_reaction_skips_the_holiday() -> None:
    event = ev("AAA", date(2024, 4, 1), "BMO")
    assert last_session_before_reaction(event, CAL, margin=0) == date(2024, 3, 28)


def test_an_unknown_time_of_day_is_refused() -> None:
    with pytest.raises(ValueError, match="time_of_day"):
        ev("AAA", DAY, "noon")


@pytest.mark.parametrize(
    ("target", "expected"),
    [(DAY, 0), (date(2024, 3, 13), 0), (date(2024, 3, 15), 1), (date(2024, 3, 18), 2)],
)
def test_sessions_ahead(target: date, expected: int) -> None:
    assert sessions_ahead(CAL, DAY, target) == expected


def test_upcoming_earnings_keeps_the_first_earnings_event_of_each_symbol() -> None:
    frame = pd.DataFrame(
        {
            "event_id": ["m1", "a1", "a2", "b1", "b2", "c1"],
            "symbol": [None, "AAA", "AAA", "BBB", "BBB", "CCC"],
            "event_type": ["fomc", "earnings", "earnings", "earnings", "earnings", "dividend"],
            "event_date": [
                DAY,
                date(2024, 3, 20),
                date(2024, 3, 18),  # earlier, after a later row: it replaces it
                date(2024, 3, 19),
                date(2024, 6, 18),  # later, after an earlier row: it is ignored
                DAY,
            ],
            "event_time": [pd.NaT] * 6,
            "time_of_day": ["unknown", "BMO", None, "AMC", "BMO", "unknown"],
            "source": ["fed", "yahoo", "estimated", "yahoo", "estimated", "derived"],
        }
    )
    got = upcoming_earnings(frame)
    assert tuple(got) == ("AAA", "BBB")
    assert got["AAA"] == ev("AAA", date(2024, 3, 18), "unknown", "estimated")
    assert got["BBB"] == ev("BBB", date(2024, 3, 19), "AMC")
    assert upcoming_earnings(frame.iloc[:0]) == {}
    assert tuple(upcoming_earnings(frame, symbols={"BBB"})) == ("BBB",)


# --- the event book ---------------------------------------------------------------------------


def trade(
    symbol: str = "AAA",
    *,
    kind: TradeKind = TradeKind.PRE,
    weight: float = 0.004,
    opened: date = DAY,
    exit_by: date | None = None,
    confirmed: bool = False,
) -> EventTrade:
    return EventTrade(
        symbol=symbol,
        kind=kind,
        weight=weight,
        opened=opened,
        exit_by=exit_by if exit_by is not None else after(5, opened),
        key=f"{symbol}|{kind.value}|{opened}",
        conviction=0.8,
        borrow_confirmed=confirmed,
    )


def book(*trades: EventTrade, day: date | None = None, **fields: Any) -> EventBook:
    return EventBook(FP, day, {t.symbol: t for t in trades}, **fields)


def test_an_event_book_round_trips_through_json() -> None:
    b = book(
        trade("AAA", weight=0.004),
        trade("BBB", kind=TradeKind.POST, weight=-0.012, confirmed=True),
        day=DAY,
        pre_decided={"AAA": DAY, "CCC": date(2024, 3, 12)},
        post_decided={post_key("BBB", date(2024, 3, 8)): date(2024, 3, 8)},
    )
    restored = EventBook.from_dict(json.loads(json.dumps(b.to_dict())))
    assert restored == b and restored.to_dict() == b.to_dict()
    assert tuple(restored.trades) == ("AAA", "BBB")
    assert restored.trades["BBB"].side == -1 and restored.trades["AAA"].side == 1
    assert math.isclose(restored.gross, 0.016)
    assert EventBook.empty(FP) == EventBook(FP)


def test_an_event_book_refuses_another_fingerprint() -> None:
    other = event_book_fingerprint(EventDrivenPodConfig(drift_horizon_sessions=10), PEAD)
    assert other != FP
    assert event_book_fingerprint(CFG, AlphaPEADConfig(decay_sessions=40)) != FP
    with pytest.raises(ConfigError, match="other settings"):
        EventBook.empty(FP).require(other)
    EventBook.empty(FP).require(FP)


@pytest.mark.parametrize(
    "fields",
    [
        {"weight": 0.0},
        {"weight": True},
        {"weight": float("nan")},
        {"weight": 1.5},
        {"conviction": 1.2},
        {"exit_by": DAY},
        {"symbol": ""},
    ],
)
def test_an_event_trade_is_checked(fields: dict[str, Any]) -> None:
    base: dict[str, Any] = {
        "symbol": "AAA",
        "kind": TradeKind.PRE,
        "weight": 0.004,
        "opened": DAY,
        "exit_by": after(3),
        "key": "AAA|pre",
        "conviction": 0.8,
    }
    with pytest.raises(ValueError):
        EventTrade(**{**base, **fields})


def test_an_event_book_keys_trades_by_their_symbol() -> None:
    with pytest.raises(ValueError, match="keyed"):
        EventBook(FP, DAY, {"BBB": trade("AAA")})


# --- pre-event candidates ---------------------------------------------------------------------


def no_cars(symbol: str) -> Sequence[float]:
    return ()


def pre(
    events: Mapping[str, UpcomingEvent],
    *,
    b: EventBook | None = None,
    cars: Mapping[str, Sequence[float]] | None = None,
    shortable: frozenset[str] = MEMBERS,
    borrow: frozenset[str] = frozenset(),
    cfg: EventDrivenPodConfig = CFG,
    members: frozenset[str] = MEMBERS,
    day: date = DAY,
) -> tuple[PreCandidate, ...]:
    table = dict(cars or {})
    return pre_event_candidates(
        day,
        events,
        members=members,
        book=b if b is not None else EventBook.empty(FP),
        cars_of=lambda s: table.get(s, ()),
        shortable_of=lambda s: s in shortable,
        borrow_of=lambda s: s in borrow,
        calendar=CAL,
        cfg=cfg,
    )


def test_the_pre_event_window_is_1_to_10_sessions_ahead() -> None:
    events = {
        "AAA": ev("AAA", DAY, "BMO"),  # reacts today: too late
        "BBB": ev("BBB", DAY, "AMC"),  # reacts tomorrow: 1 ahead
        "CCC": ev("CCC", after(10), "BMO"),  # 10 ahead
        "DDD": ev("DDD", after(11), "BMO"),  # 11 ahead: not yet
        "EEE": ev("EEE", after(10), "AMC"),  # reacts 11 ahead
    }
    got = {c.symbol: c.ahead for c in pre(events)}
    assert got == {"BBB": 1, "CCC": 10}


def test_an_estimated_date_enters_the_window_by_its_earliest_reaction() -> None:
    events = {"AAA": ev("AAA", after(13), "BMO", source="estimated")}
    (c,) = pre(events)
    assert c.ahead == 10 and c.event.estimated
    assert c.exit_long == after(16)
    assert c.exit_short == after(9)  # the session before the earliest plausible reaction


def test_pre_event_candidates_need_a_member_without_a_live_trade() -> None:
    events = {s: ev(s, after(3)) for s in ("AAA", "BBB", "ZZZ")}
    got = pre(events, b=book(trade("BBB")))
    assert [c.symbol for c in got] == ["AAA"]


def test_a_pre_event_decision_blocks_the_name_for_its_span() -> None:
    span = CFG.pre_event_sessions + 2 * CFG.estimate_margin_sessions  # 16 sessions
    events = {"AAA": ev("AAA", after(3))}
    decided_last = book(pre_decided={"AAA": CAL.offset(DAY, -span)})
    assert pre(events, b=decided_last) == ()
    decided_before = book(pre_decided={"AAA": CAL.offset(DAY, -span - 1)})
    assert [c.symbol for c in pre(events, b=decided_before)] == ["AAA"]


def test_pre_event_ranking_and_cap() -> None:
    events = {
        "AAA": ev("AAA", after(5)),
        "BBB": ev("BBB", after(2)),
        "CCC": ev("CCC", after(2)),
        "DDD": ev("DDD", after(1)),
        "EEE": ev("EEE", after(4)),
    }
    cars = {
        "AAA": [0.08, -0.02],  # mean |CAR| 0.05
        "BBB": [0.05, float("nan")],  # 0.05 over one finite reaction
        "CCC": [-0.05],  # 0.05
        "EEE": [0.01],
    }
    got = pre(events, cars=cars)
    # biggest movers first; ties by the nearer event, then ticker; no history last
    assert [c.symbol for c in got] == ["BBB", "CCC", "AAA", "EEE", "DDD"]
    assert got[0].move == pytest.approx(0.05) and got[0].reactions == 1
    assert got[-1].move is None and got[-1].reactions == 0
    capped = pre(events, cars=cars, cfg=EventDrivenPodConfig(max_pre_event_names=2))
    assert [c.symbol for c in capped] == ["BBB", "CCC"]


def test_pre_event_exits_per_side_and_shortability() -> None:
    events = {s: ev(s, after(3), "AMC") for s in ("AAA", "BBB", "CCC")}
    got = {
        c.symbol: c
        for c in pre(events, shortable=frozenset({"AAA", "BBB"}), borrow=frozenset({"BBB"}))
    }
    reaction = after(4)
    assert all(c.exit_long == reaction for c in got.values())
    assert got["AAA"].exit_short == after(3) and not got["AAA"].borrow_confirmed
    assert got["BBB"].exit_short == reaction and got["BBB"].borrow_confirmed
    assert got["CCC"].exit_short is None  # never shorted


def test_a_short_that_would_exit_today_is_no_short() -> None:
    # reacts tomorrow (AMC today): an uncertain-borrow short would have to exit today
    (c,) = pre({"AAA": ev("AAA", DAY, "AMC")})
    assert c.exit_long == after(1) and c.exit_short is None


# --- post-event candidates and drift exits ---------------------------------------------------


def reaction(window_end: date, car: float) -> LatestReaction:
    age = max(len(CAL.sessions(window_end, DAY)) - 2, 0)
    return LatestReaction(window_end, car, age)


def post(
    reactions: Mapping[str, LatestReaction | None],
    *,
    b: EventBook | None = None,
    events: Mapping[str, UpcomingEvent] | None = None,
    shortable: frozenset[str] = MEMBERS,
    borrow: frozenset[str] = frozenset(),
    cfg: EventDrivenPodConfig = CFG,
    members: frozenset[str] = MEMBERS,
) -> tuple[PostCandidate, ...]:
    return post_event_candidates(
        DAY,
        members,
        book=b if b is not None else EventBook.empty(FP),
        reaction_of=lambda s: reactions.get(s),
        events=events or {},
        shortable_of=lambda s: s in shortable,
        borrow_of=lambda s: s in borrow,
        calendar=CAL,
        cfg=cfg,
        pead=PEAD,
    )


def test_a_live_pead_signal_is_a_post_event_candidate() -> None:
    end = CAL.offset(DAY, -1)  # the window closed yesterday: age 0, decay 1
    (c,) = post({"AAA": reaction(end, 0.04)})
    assert (c.symbol, c.side, c.age, c.window_end) == ("AAA", 1, 0, end)
    assert c.confidence == pytest.approx(0.04 / PEAD.car_full)
    assert c.key == post_key("AAA", end)
    assert c.exit_by == after(CFG.drift_horizon_sessions)


def test_post_event_filters() -> None:
    end = CAL.offset(DAY, -1)
    old = CAL.offset(DAY, -49)  # age 48: decay 1 - 48/60 = 0.2
    reactions = {
        "AAA": reaction(end, 0.009),  # confidence 0.18 < 0.2
        "BBB": reaction(end, 0.01),  # 0.2: at the bound
        "CCC": reaction(end, 0.0),  # no direction
        "DDD": reaction(end, float("nan")),
        "EEE": reaction(old, 0.10),  # confidence 0.2 * 1 = 0.2
        "FFF": reaction(CAL.offset(DAY, -62), 0.10),  # decay 0
        "GGG": reaction(end, 0.05),  # decided already
        "HHH": reaction(end, 0.05),  # live trade
        "ZZZ": reaction(end, 0.05),  # not a member
        "III": None,
    }
    b = book(trade("HHH"), post_decided={post_key("GGG", end): end})
    got = [c.symbol for c in post(reactions, b=b)]
    assert sorted(got) == ["BBB", "EEE"]


def test_post_event_ranking_and_cap() -> None:
    end = CAL.offset(DAY, -1)
    reactions = {
        "AAA": reaction(end, 0.02),
        "BBB": reaction(end, -0.05),
        "CCC": reaction(end, 0.05),
    }
    got = post(reactions)
    assert [c.symbol for c in got] == ["BBB", "CCC", "AAA"]  # confidence, then ticker
    assert got[0].side == -1
    capped = post(reactions, cfg=EventDrivenPodConfig(max_post_event_names=1))
    assert [c.symbol for c in capped] == ["BBB"]


def test_a_drift_short_needs_a_shortable_name() -> None:
    end = CAL.offset(DAY, -1)
    assert post({"AAA": reaction(end, -0.05)}, shortable=frozenset()) == ()
    assert len(post({"AAA": reaction(end, 0.05)}, shortable=frozenset())) == 1  # a long is fine


def test_the_drift_exit_is_capped_by_the_post_event_window() -> None:
    old = CAL.offset(DAY, -49)
    (c,) = post({"AAA": reaction(old, 0.10)})
    assert c.exit_by == CAL.offset(old, CFG.post_event_sessions) == after(11)  # not 21
    assert drift_exit_by(DAY, old, 1, False, None, CAL, CFG) == CAL.offset(old, 60)


def test_a_drift_short_with_uncertain_borrow_exits_before_the_next_earnings() -> None:
    end = CAL.offset(DAY, -1)
    nxt = {"AAA": ev("AAA", after(8), "BMO")}
    (short,) = post({"AAA": reaction(end, -0.05)}, events=nxt)
    assert short.exit_by == after(7)
    (confirmed,) = post({"AAA": reaction(end, -0.05)}, events=nxt, borrow=frozenset({"AAA"}))
    assert confirmed.exit_by == after(21)
    (long,) = post({"AAA": reaction(end, 0.05)}, events=nxt)
    assert long.exit_by == after(21)
    # earnings tomorrow: the short could not be held at all
    soon = {"AAA": ev("AAA", after(1), "BMO")}
    assert post({"AAA": reaction(end, -0.05)}, events=soon) == ()


# --- forced exits -----------------------------------------------------------------------------


def test_forced_exits() -> None:
    b = book(
        trade("AAA", opened=after(-5), exit_by=DAY),  # at its hard exit
        trade("BBB", opened=after(-9), exit_by=after(-2)),  # overdue (skipped days)
        trade("CCC", weight=-0.004, exit_by=after(9)),  # short, earnings ahead
        trade("DDD", weight=-0.004, exit_by=after(9), confirmed=True),  # borrow confirmed
        trade("EEE", weight=0.004, exit_by=after(9)),  # a long through earnings is fine
        trade("FFF", weight=-0.004, exit_by=after(9)),  # no longer shortable
        trade("GGG", weight=-0.004, exit_by=after(9)),  # short, earnings later
    )
    events = {
        "CCC": ev("CCC", DAY, "AMC"),
        "DDD": ev("DDD", DAY, "AMC"),
        "EEE": ev("EEE", DAY, "AMC"),
        "GGG": ev("GGG", after(5), "BMO"),
    }
    got = forced_exits(
        b,
        DAY,
        events,
        shortable_of=lambda s: s != "FFF",
        borrow_of=lambda s: s == "DDD",
        calendar=CAL,
        cfg=CFG,
    )
    assert sorted(got) == ["AAA", "BBB", "CCC", "FFF"]
    assert "hard exit" in got["AAA"] and "overdue" in got["BBB"]
    assert "earnings" in got["CCC"] and "shortable" in got["FFF"]


def test_size_of() -> None:
    assert size_of(TradeKind.PRE, 1, 0.8, CFG) == pytest.approx(0.004)
    assert size_of(TradeKind.POST, -1, 1.0, CFG) == pytest.approx(-0.015)
    with pytest.raises(ValueError):
        size_of(TradeKind.POST, 0, 1.0, CFG)


# --- the decision -----------------------------------------------------------------------------


def pre_c(symbol: str, *, short: date | None = None, ahead: int = 3) -> PreCandidate:
    event = ev(symbol, after(ahead))
    return PreCandidate(
        event=event,
        ahead=ahead,
        move=0.05,
        reactions=4,
        exit_long=after(ahead),
        exit_short=short,
        borrow_confirmed=False,
    )


def post_c(symbol: str, car: float = 0.05) -> PostCandidate:
    end = CAL.offset(DAY, -1)
    return PostCandidate(
        symbol=symbol,
        window_end=end,
        car=car,
        age=0,
        confidence=1.0,
        exit_by=after(21),
        borrow_confirmed=False,
    )


def dec(
    ticker: str,
    action: EventAction,
    side: EventSide | None = None,
    conviction: float = 0.0,
) -> EventDecision:
    return EventDecision(
        ticker=ticker,
        action=action,
        side=side,
        conviction=conviction,
        reason="because",
        evidence_ids=(f"event:{ticker}",),
    )


def decide(
    slate: EventSlate,
    draft: EventDraft | None,
    *,
    b: EventBook | None = None,
    status: str = "ok",
    held: frozenset[str] = frozenset(),
    mandate: PodMandate = MANDATE,
) -> Any:
    return decide_events(
        "event_driven",
        slate,
        b if b is not None else EventBook.empty(FP),
        draft,
        status=status,
        cfg=CFG,
        mandate=mandate,
        calendar=CAL,
        held=held,
    )


def test_opens_are_sized_by_the_rule_and_recorded() -> None:
    slate = EventSlate(
        day=DAY,
        pre=(pre_c("AAA"), pre_c("BBB", short=after(2))),
        post=(post_c("CCC"), post_c("DDD", car=-0.05)),
    )
    draft = EventDraft(
        decisions=(
            dec("AAA", EventAction.OPEN, EventSide.LONG, 0.8),
            dec("BBB", EventAction.OPEN, EventSide.SHORT, 1.0),
            dec("CCC", EventAction.OPEN, EventSide.LONG, 0.6),
            dec("DDD", EventAction.SKIP),
        ),
        rationale="earnings book",
    )
    out = decide(slate, draft)
    weights = out.proposal.target_weights
    assert weights == pytest.approx({"AAA": 0.004, "BBB": -0.005, "CCC": 0.009})
    assert all(abs(w) <= 0.015 for w in weights.values())
    assert out.proposal.views == () and out.proposal.exits == ()
    assert out.book.day == DAY
    assert out.book.trades["AAA"].exit_by == after(3)
    assert out.book.trades["BBB"].exit_by == after(2)
    assert out.book.trades["CCC"].exit_by == after(21)
    assert out.book.trades["CCC"].kind is TradeKind.POST
    assert out.book.pre_decided == {"AAA": DAY, "BBB": DAY}
    assert set(out.book.post_decided) == {
        post_key("CCC", post_c("CCC").window_end),
        post_key("DDD", post_c("DDD").window_end),
    }
    assert out.details["opened"] == ["AAA", "BBB", "CCC"]
    assert "earnings book" in out.proposal.rationale


def test_rules_that_refuse_an_open() -> None:
    slate = EventSlate(
        day=DAY,
        pre=(pre_c("AAA"), pre_c("BBB"), pre_c("EEE")),
        post=(post_c("CCC"), post_c("DDD")),
    )
    draft = EventDraft(
        decisions=(
            dec("AAA", EventAction.OPEN, EventSide.LONG, 0.49),  # below 0.5
            dec("BBB", EventAction.OPEN, EventSide.SHORT, 0.9),  # no short exit
            dec("CCC", EventAction.OPEN, EventSide.SHORT, 0.9),  # against the PEAD
            dec("DDD", EventAction.OPEN, None, 0.9),  # drift side defaults to PEAD
            dec("EEE", EventAction.OPEN, None, 0.9),  # a pre open needs a side
        ),
        rationale="r",
    )
    out = decide(slate, draft)
    assert out.proposal.target_weights == pytest.approx({"DDD": 0.0135})
    rules = {c.ticker: c for c in out.clips}
    assert set(rules) == {"AAA", "BBB", "CCC", "EEE"}
    assert all(c.rule is MandateRule.POD_RULE for c in out.clips)
    assert "conviction" in rules["AAA"].detail and "short" in rules["BBB"].detail
    assert "PEAD" in rules["CCC"].detail and "side" in rules["EEE"].detail


def test_a_conviction_at_the_threshold_opens() -> None:
    slate = EventSlate(day=DAY, pre=(pre_c("AAA"),))
    draft = EventDraft(
        decisions=(dec("AAA", EventAction.OPEN, EventSide.LONG, 0.5),), rationale="r"
    )
    assert decide(slate, draft).proposal.target_weights == pytest.approx({"AAA": 0.0025})


def test_live_trades_hold_exit_and_forced_exits() -> None:
    b = book(
        trade("AAA", opened=after(-3)),
        trade("BBB", opened=after(-3)),
        trade("CCC", opened=after(-3)),
        trade("DDD", opened=after(-3)),
        day=after(-1),
    )
    slate = EventSlate(day=DAY, forced_exits={"DDD": "hard exit"})
    draft = EventDraft(
        decisions=(
            dec("AAA", EventAction.HOLD),
            dec("BBB", EventAction.EXIT),
            dec("DDD", EventAction.HOLD),  # the forced exit wins
        ),
        rationale="r",
    )
    out = decide(slate, draft, b=b, held=frozenset({"AAA", "BBB", "CCC", "DDD", "XXX"}))
    assert set(out.proposal.target_weights) == {"AAA", "CCC"}  # CCC undecided: kept
    assert out.proposal.exits == ("BBB", "DDD", "XXX")
    assert set(out.details["closed"]) == {"BBB", "DDD"}
    assert set(out.book.trades) == {"AAA", "CCC"}


@pytest.mark.parametrize("status", ["low_quality", "failed"])
def test_a_pm_that_is_not_ok_opens_nothing_but_exits_stand(status: str) -> None:
    b = book(trade("AAA", opened=after(-3)), trade("BBB", opened=after(-3)), day=after(-1))
    slate = EventSlate(
        day=DAY,
        pre=(pre_c("CCC"),),
        post=(post_c("DDD"),),
        forced_exits={"AAA": "hard exit"},
        research_failed={"EEE": "news_analyst: DataError"},
    )
    draft = (
        EventDraft(
            decisions=(
                dec("BBB", EventAction.EXIT),
                dec("CCC", EventAction.OPEN, EventSide.LONG, 1.0),
                dec("DDD", EventAction.OPEN, EventSide.LONG, 1.0),
            ),
            rationale="r",
        )
        if status == "low_quality"
        else None
    )
    out = decide(slate, draft, b=b, status=status, held=frozenset({"AAA", "BBB"}))
    assert out.proposal.target_weights == ({"BBB": 0.004} if status == "failed" else {})
    if status == "failed":
        assert out.proposal.exits == ("AAA",)
        assert set(out.book.trades) == {"BBB"}
        # nothing was decided, so the candidates come back next time; failed research is final
        assert out.book.pre_decided == {"EEE": DAY} and out.book.post_decided == {}
    else:
        assert out.proposal.exits == ("AAA", "BBB")
        assert out.book.trades == {}
        assert out.book.pre_decided == {"CCC": DAY, "EEE": DAY}
        assert set(out.book.post_decided) == {post_key("DDD", post_c("DDD").window_end)}
    assert f"PM {status}" in out.proposal.rationale


def test_opens_stop_when_the_mandate_has_no_room() -> None:
    small = PodMandate(max_names=2, max_gross=0.02, max_weight=0.015)
    b = book(trade("AAA", weight=0.004, opened=after(-3)), day=after(-1))
    slate = EventSlate(day=DAY, post=(post_c("BBB"), post_c("CCC"), post_c("DDD")))
    draft = EventDraft(
        decisions=(
            dec("BBB", EventAction.OPEN, EventSide.LONG, 1.0),  # gross 0.019: fits
            dec("CCC", EventAction.OPEN, EventSide.LONG, 0.5),  # third name
            dec("DDD", EventAction.OPEN, EventSide.LONG, 0.5),
        ),
        rationale="r",
    )
    out = decide(slate, draft, b=b, mandate=small)
    assert set(out.proposal.target_weights) == {"AAA", "BBB"}
    assert {c.ticker for c in out.clips} == {"CCC", "DDD"}
    assert all("room" in c.detail for c in out.clips)
    small_gross = PodMandate(max_names=10, max_gross=0.01, max_weight=0.015)
    out = decide(slate, draft, b=b, mandate=small_gross)
    assert set(out.proposal.target_weights) == {"AAA"}


def test_the_first_decision_counts_and_unknown_names_change_nothing() -> None:
    slate = EventSlate(day=DAY, pre=(pre_c("AAA"),))
    draft = EventDraft(
        decisions=(
            dec("AAA", EventAction.SKIP),
            dec("AAA", EventAction.OPEN, EventSide.LONG, 1.0),
            dec("ZZZ", EventAction.OPEN, EventSide.LONG, 1.0),
            dec("ZZZ", EventAction.EXIT),
        ),
        rationale="r",
    )
    out = decide(slate, draft)
    assert out.proposal.target_weights == {} and out.book.pre_decided == {"AAA": DAY}


def test_the_decision_trims_old_decided_events() -> None:
    span = CFG.pre_event_sessions + 2 * CFG.estimate_margin_sessions
    old_end = CAL.offset(DAY, -CFG.post_event_sessions - 1)
    live_end = CAL.offset(DAY, -CFG.post_event_sessions)
    b = book(
        day=after(-1),
        pre_decided={"AAA": CAL.offset(DAY, -span - 1), "BBB": CAL.offset(DAY, -span)},
        post_decided={post_key("CCC", old_end): old_end, post_key("DDD", live_end): live_end},
    )
    out = decide(EventSlate(day=DAY), None, b=b, status="failed")
    assert out.book.pre_decided == {"BBB": CAL.offset(DAY, -span)}
    assert out.book.post_decided == {post_key("DDD", live_end): live_end}


def test_the_decision_refuses_a_book_not_before_the_day() -> None:
    with pytest.raises(ValueError, match="before"):
        decide(EventSlate(day=DAY), None, b=book(day=DAY), status="failed")


def test_with_research_moves_failed_names_out_of_the_pre_list() -> None:
    slate = EventSlate(day=DAY, pre=(pre_c("AAA"), pre_c("BBB")))
    out = slate.with_research_failures({"BBB": "quant_analyst: DataError"})
    assert [c.symbol for c in out.pre] == ["AAA"]
    assert out.research_failed == {"BBB": "quant_analyst: DataError"}


def test_a_day_with_nothing_to_decide_is_skipped_without_a_pm_note() -> None:
    out = decide(EventSlate(day=DAY), None, b=book(day=after(-1)), status="skipped")
    assert out.proposal.target_weights == {} and out.details["status"] == "skipped"
    assert out.proposal.rationale == "No event trades."


def test_a_post_event_name_is_not_also_a_pre_event_name() -> None:
    events = {s: ev(s, after(3)) for s in ("AAA", "BBB")}
    got = pre_event_candidates(
        DAY,
        events,
        members=MEMBERS,
        book=EventBook.empty(FP),
        cars_of=lambda s: (),
        shortable_of=lambda s: True,
        borrow_of=lambda s: False,
        calendar=CAL,
        cfg=CFG,
        exclude={"BBB"},
    )
    assert [c.symbol for c in got] == ["AAA"]


def test_a_forced_exit_of_a_name_not_in_the_book_changes_nothing() -> None:
    b = book(trade("AAA", opened=after(-3)), day=after(-1))
    slate = EventSlate(day=DAY, forced_exits={"ZZZ": "hard exit"})
    draft = EventDraft(decisions=(dec("AAA", EventAction.HOLD),), rationale="r")
    out = decide(slate, draft, b=b)
    assert set(out.book.trades) == {"AAA"} and out.details["closed"] == {}
    assert out.proposal.exits == () and "Closed" not in out.proposal.rationale
