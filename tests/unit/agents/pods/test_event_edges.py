"""Stage 40 Task 10 (mutation testing, part 7): edge cases of the Event-Driven rules that the
mutants of `event_driven.py` showed untested. Pure functions on plain data: the tie rule of
`upcoming_earnings`, the exact messages and bounds of `EventTrade`, the pinned book fingerprint,
a book's ordering and immutability, the candidates' boundaries (a zero move, a full CAR, no decay,
estimated dates, names after a skipped one), the forced exits' exact reasons, and every text,
rule and boundary of `decide_events` (room in the mandate, SKIP with a conviction, a missing
decision, borrow flags, the rationale)."""

import math
import re
from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any

import pandas as pd
import pytest

from atlas.agents.pods.base import proposal_id_for
from atlas.agents.pods.event_driven import (
    TOLERANCE,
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
    post_event_candidates,
    pre_event_candidates,
    size_of,
    upcoming_earnings,
)
from atlas.agents.pods.mandate import GROSS_TOLERANCE, MandateRule
from atlas.core.calendar import TradingCalendar
from atlas.core.config import AlphaPEADConfig, EventDrivenPodConfig, PodMandate
from atlas.core.types.base import FrozenDict
from atlas.data.events import EVENT_COLUMNS
from atlas.quant.alpha.pead import LatestReaction

CAL = TradingCalendar()
CFG = EventDrivenPodConfig()
PEAD = AlphaPEADConfig()
FP = event_book_fingerprint(CFG, PEAD)
MANDATE = PodMandate(max_names=40, max_gross=0.20, max_weight=0.015)
DAY = date(2024, 3, 14)  # a Thursday
MEMBERS = frozenset({"AAA", "BBB", "CCC", "DDD"})


def _after(n: int, day: date = DAY) -> date:
    return CAL.offset(day, n)


def _ev(symbol: str, day: date, tod: str = "BMO", source: str = "yahoo") -> UpcomingEvent:
    return UpcomingEvent(symbol=symbol, event_date=day, time_of_day=tod, source=source)


def _trade(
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
        exit_by=exit_by if exit_by is not None else _after(5, opened),
        key=f"{symbol}|{kind.value}|{opened}",
        conviction=0.8,
        borrow_confirmed=confirmed,
    )


def _book(*trades: EventTrade, day: date | None = None, **fields: Any) -> EventBook:
    return EventBook(FP, day, {t.symbol: t for t in trades}, **fields)


# --- upcoming events -----------------------------------------------------------------------------


def test_of_two_earnings_rows_on_the_same_date_the_first_is_kept() -> None:
    rows = [
        {"symbol": "AAA", "event_type": "earnings", "event_date": date(2024, 3, 20)}
        | {"time_of_day": "BMO", "source": "yahoo"},
        {"symbol": "AAA", "event_type": "earnings", "event_date": date(2024, 3, 20)}
        | {"time_of_day": "AMC", "source": "estimated"},
    ]
    frame = pd.DataFrame(rows).reindex(columns=list(EVENT_COLUMNS))
    assert upcoming_earnings(frame) == {"AAA": _ev("AAA", date(2024, 3, 20), "BMO", "yahoo")}


# --- the event trade and the book ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"symbol": ""}, "an event trade needs a symbol and an event key"),
        ({"key": ""}, "an event trade needs a symbol and an event key"),
        ({"weight": "0.004"}, "AAA: weight must be a number, got '0.004'"),
        ({"weight": 0.0}, "AAA: weight must be finite, non-zero and within ±1"),
        ({"weight": 1.5}, "AAA: weight must be finite, non-zero and within ±1"),
        ({"conviction": 1.5}, "AAA: conviction must be in [0, 1], got 1.5"),
        ({"exit_by": DAY}, "AAA: exit_by 2024-03-14 is not after 2024-03-14"),
    ],
)
def test_an_event_trade_names_what_is_wrong(fields: dict[str, Any], message: str) -> None:
    base: dict[str, Any] = {
        "symbol": "AAA",
        "kind": TradeKind.PRE,
        "weight": 0.004,
        "opened": DAY,
        "exit_by": _after(3),
        "key": "AAA|pre|2024-03-19",
        "conviction": 0.8,
    }
    with pytest.raises(ValueError, match=f"^{re.escape(message)}$"):
        EventTrade(**(base | fields))


def test_an_event_trade_takes_its_bounds_and_a_kind_by_value() -> None:
    full = EventTrade(
        symbol="AAA",
        kind="post",  # type: ignore[arg-type]
        weight=1.0,
        opened=DAY,
        exit_by=_after(1),
        key="AAA|post",
        conviction=0.0,
    )
    assert full.kind is TradeKind.POST
    assert full.to_dict()["kind"] == "post"
    assert _trade(weight=-1.0).side == -1


def test_the_size_rule_names_a_bad_side() -> None:
    with pytest.raises(ValueError, match=r"^side must be \+1 or -1, got 0$"):
        size_of(TradeKind.PRE, 0, 0.8, CFG)


def test_the_book_fingerprint_is_pinned() -> None:
    # A saved book carries it: a change of the formula would refuse every saved book.
    assert FP == "1718b1da37b073ddde3b29c78c18a276"
    other = event_book_fingerprint(CFG.model_copy(update={"news_limit": 9}), PEAD)
    assert other != FP and len(other) == 32
    assert event_book_fingerprint(CFG, PEAD.model_copy(update={"car_full": 0.04})) != FP


def test_a_book_orders_and_freezes_what_it_is_given() -> None:
    b = EventBook(
        FP,
        DAY,
        {"BBB": _trade("BBB"), "AAA": _trade("AAA")},
        pre_decided={"BBB": DAY, "AAA": DAY},
        post_decided={"BBB|x": DAY, "AAA|x": DAY},
    )
    assert list(b.trades) == ["AAA", "BBB"]
    assert list(b.pre_decided) == ["AAA", "BBB"]
    assert list(b.post_decided) == ["AAA|x", "BBB|x"]
    for mapping in (b.trades, b.pre_decided, b.post_decided):
        assert isinstance(mapping, FrozenDict)


def test_an_empty_book_round_trips() -> None:
    empty = EventBook.empty(FP)
    assert empty.to_dict() == {
        "fingerprint": FP,
        "day": None,
        "trades": [],
        "pre_decided": {},
        "post_decided": {},
    }
    assert EventBook.from_dict(empty.to_dict()) == empty


def test_a_slate_orders_and_freezes_its_maps() -> None:
    slate = EventSlate(
        day=DAY,
        forced_exits={"BBB": "b", "AAA": "a"},
        research_failed={"DDD": "d", "CCC": "c"},
    )
    assert list(slate.forced_exits) == ["AAA", "BBB"]
    assert list(slate.research_failed) == ["CCC", "DDD"]
    assert isinstance(slate.forced_exits, FrozenDict)
    assert isinstance(slate.research_failed, FrozenDict)


# --- candidates ----------------------------------------------------------------------------------


def _pre(
    events: Mapping[str, UpcomingEvent],
    *,
    cars: Mapping[str, Sequence[float]] | None = None,
    b: EventBook | None = None,
) -> tuple[PreCandidate, ...]:
    table = dict(cars or {})
    return pre_event_candidates(
        DAY,
        events,
        members=MEMBERS,
        book=b if b is not None else EventBook.empty(FP),
        cars_of=lambda s: table.get(s, ()),
        shortable_of=lambda s: True,
        borrow_of=lambda s: False,
        calendar=CAL,
        cfg=CFG,
    )


def test_a_name_whose_reactions_never_moved_ranks_after_one_that_moved() -> None:
    events = {"AAA": _ev("AAA", _after(3)), "BBB": _ev("BBB", _after(3))}
    found = _pre(events, cars={"AAA": (0.0, 0.0), "BBB": (0.02,)})
    assert [c.symbol for c in found] == ["BBB", "AAA"]
    assert [c.move for c in found] == [0.02, 0.0]


def test_a_pre_event_candidate_carries_its_earliest_reaction() -> None:
    events = {
        "AAA": _ev("AAA", _after(3), "AMC"),
        "BBB": _ev("BBB", _after(6), "BMO", "estimated"),
    }
    found = {c.symbol: c for c in _pre(events)}
    assert found["AAA"].earliest == _after(4)  # AMC: the next session
    assert found["BBB"].earliest == _after(3)  # estimated: 3 sessions of margin before
    assert found["BBB"].earliest == earliest_reaction(events["BBB"], CAL, margin=3)


def test_a_drift_short_exits_before_an_estimated_next_earnings_with_its_margin() -> None:
    nxt = _ev("AAA", _after(10), "BMO", "estimated")
    got = drift_exit_by(DAY, CAL.offset(DAY, -1), -1, False, nxt, CAL, CFG)
    assert got == _after(6)  # earliest reaction _after(7) (3 sessions of margin), out before it


def _reaction(age: int, car: float) -> LatestReaction:
    return LatestReaction(CAL.offset(DAY, -(age + 1)), car, age)


def _post(
    reactions: Mapping[str, LatestReaction],
    *,
    b: EventBook | None = None,
    events: Mapping[str, UpcomingEvent] | None = None,
    borrow: frozenset[str] = frozenset(),
    cfg: EventDrivenPodConfig = CFG,
    pead: AlphaPEADConfig = PEAD,
) -> tuple[PostCandidate, ...]:
    return post_event_candidates(
        DAY,
        MEMBERS,
        book=b if b is not None else EventBook.empty(FP),
        reaction_of=lambda s: reactions.get(s),
        events=events or {},
        shortable_of=lambda s: True,
        borrow_of=lambda s: s in borrow,
        calendar=CAL,
        cfg=cfg,
        pead=pead,
    )


def test_names_after_a_held_or_decided_name_are_still_candidates() -> None:
    fresh = _reaction(0, 0.05)
    held = _book(_trade("AAA"))
    assert [c.symbol for c in _post({"AAA": fresh, "BBB": fresh}, b=held)] == ["BBB"]
    decided = EventBook(FP, None, post_decided={f"AAA|{fresh.window_end.isoformat()}": DAY})
    assert [c.symbol for c in _post({"AAA": fresh, "BBB": fresh}, b=decided)] == ["BBB"]


def test_a_name_after_one_whose_drift_would_exit_today_is_still_a_candidate() -> None:
    # AAA: a drift short with unconfirmed borrow, earnings tomorrow before the open: its exit
    # would be today, so no trade; BBB, after it, is a candidate.
    events = {"AAA": _ev("AAA", _after(1), "BMO")}
    found = _post({"AAA": _reaction(0, -0.05), "BBB": _reaction(0, 0.05)}, events=events)
    assert [c.symbol for c in found] == ["BBB"]


def test_a_full_car_and_beyond_give_the_decay_as_confidence() -> None:
    found = {c.symbol: c for c in _post({"AAA": _reaction(6, 1.0), "BBB": _reaction(6, 0.20)})}
    assert found["AAA"].confidence == pytest.approx(0.9)  # 1 - 6 / 60, the CAR capped at 1
    assert found["BBB"].confidence == pytest.approx(0.9)


def test_a_fully_decayed_reaction_is_no_candidate_even_with_no_confidence_floor() -> None:
    pead = PEAD.model_copy(update={"decay_sessions": 10})
    cfg = CFG.model_copy(update={"min_pead_confidence": 0.0})
    found = _post({"AAA": _reaction(10, 0.05), "BBB": _reaction(9, 0.05)}, cfg=cfg, pead=pead)
    assert [c.symbol for c in found] == ["BBB"]


def test_a_confidence_exactly_at_the_shifted_floor_is_a_candidate() -> None:
    # With `car_full` 1 and a fresh reaction the confidence is |CAR| itself: exactly at
    # `min_pead_confidence - TOLERANCE` it is kept, one float below it is not (mutation run 2:
    # `post_event_candidates` `<` for `<=`).
    pead = PEAD.model_copy(update={"car_full": 1.0})
    at = CFG.min_pead_confidence - TOLERANCE
    below = math.nextafter(at, 0.0)
    found = _post({"AAA": _reaction(0, at), "BBB": _reaction(0, -below)}, pead=pead)
    assert [(c.symbol, c.confidence) for c in found] == [("AAA", at)]


def test_a_confirmed_drift_short_carries_its_borrow() -> None:
    (c,) = _post({"AAA": _reaction(0, -0.05)}, borrow=frozenset({"AAA"}))
    assert c.borrow_confirmed is True


# --- forced exits --------------------------------------------------------------------------------


def test_forced_exits_give_their_exact_reasons_and_the_estimate_margin() -> None:
    b = _book(
        _trade("AAA", opened=_after(-5), exit_by=DAY),
        _trade("BBB", opened=_after(-9), exit_by=_after(-2), kind=TradeKind.POST),
        _trade("CCC", weight=-0.004, exit_by=_after(9)),
        _trade("DDD", weight=-0.004, exit_by=_after(9)),
    )
    # CCC: an estimated date 3 sessions ahead may already react today (3 sessions of margin).
    events = {"CCC": _ev("CCC", _after(3), "BMO", "estimated")}
    got = forced_exits(
        b,
        DAY,
        events,
        shortable_of=lambda s: s != "DDD",
        borrow_of=lambda s: False,
        calendar=CAL,
        cfg=CFG,
    )
    assert got == {
        "AAA": "hard exit 2024-03-14 (pre-event)",
        "BBB": "overdue: hard exit was 2024-03-12",
        "CCC": "short with unconfirmed borrow: earnings reaction from 2024-03-14",
        "DDD": "short of a name no longer shortable",
    }


# --- the decision --------------------------------------------------------------------------------


def _pre_c(symbol: str, *, short: date | None = None, ahead: int = 3) -> PreCandidate:
    return PreCandidate(
        event=_ev(symbol, _after(ahead)),
        ahead=ahead,
        move=0.05,
        reactions=4,
        exit_long=_after(ahead),
        exit_short=short,
        borrow_confirmed=False,
    )


def _post_c(symbol: str, car: float = 0.05, *, confirmed: bool = False) -> PostCandidate:
    return PostCandidate(
        symbol=symbol,
        window_end=CAL.offset(DAY, -1),
        car=car,
        age=0,
        confidence=1.0,
        exit_by=_after(21),
        borrow_confirmed=confirmed,
    )


def _dec(
    ticker: str, action: EventAction, side: EventSide | None = None, conviction: float = 0.0
) -> EventDecision:
    return EventDecision(
        ticker=ticker,
        action=action,
        side=side,
        conviction=conviction,
        reason="because",
        evidence_ids=(f"event:{ticker}",),
    )


def _decide(
    slate: EventSlate,
    *decisions: EventDecision,
    b: EventBook | None = None,
    mandate: PodMandate = MANDATE,
    rationale: str = "r",
    cfg: EventDrivenPodConfig = CFG,
) -> Any:
    return decide_events(
        "event_driven",
        slate,
        b if b is not None else EventBook.empty(FP),
        EventDraft(decisions=decisions, rationale=rationale),
        status="ok",
        cfg=cfg,
        mandate=mandate,
        calendar=CAL,
    )


def test_no_open_beyond_the_mandates_names() -> None:
    b = _book(_trade("BBB", opened=_after(-1)), day=_after(-1))
    slate = EventSlate(day=DAY, pre=(_pre_c("AAA"),))
    out = _decide(
        slate,
        _dec("AAA", EventAction.OPEN, EventSide.LONG, 0.8),
        _dec("BBB", EventAction.HOLD),
        b=b,
        mandate=PodMandate(max_names=1, max_gross=0.20, max_weight=0.015),
    )
    assert out.proposal.target_weights == {"BBB": 0.004}
    (clip,) = out.clips
    assert (clip.ticker, clip.rule) == ("AAA", MandateRule.POD_RULE)
    assert clip.detail == "no room in the mandate (1 names, gross 0.200): not opened"


def test_an_open_that_fills_the_gross_exactly_is_allowed() -> None:
    b = _book(_trade("BBB", weight=0.005, opened=_after(-1)), day=_after(-1))
    slate = EventSlate(day=DAY, pre=(_pre_c("AAA"),))
    out = _decide(
        slate,
        _dec("AAA", EventAction.OPEN, EventSide.LONG, 0.8),
        _dec("BBB", EventAction.HOLD),
        b=b,
        mandate=PodMandate(max_names=40, max_gross=0.009, max_weight=0.015),
    )
    assert out.proposal.target_weights == pytest.approx({"AAA": 0.004, "BBB": 0.005})
    assert out.clips == ()
    assert out.details["gross"] == pytest.approx(0.009)


def test_an_open_exactly_at_the_gross_bound_plus_its_tolerance_is_allowed() -> None:
    # An empty book and a full-conviction pre-event open of 0.005: the mandate's gross is set
    # so that `max_gross + GROSS_TOLERANCE` is exactly the weight (mutation run 2: `room`'s
    # `<=` for `<`).
    weight = CFG.pre_event_max_weight
    max_gross = weight - GROSS_TOLERANCE
    assert max_gross + GROSS_TOLERANCE == weight
    out = _decide(
        EventSlate(day=DAY, pre=(_pre_c("AAA"),)),
        _dec("AAA", EventAction.OPEN, EventSide.LONG, 1.0),
        mandate=PodMandate(max_names=40, max_gross=max_gross, max_weight=max_gross),
    )
    assert out.proposal.target_weights == {"AAA": weight}
    assert out.clips == ()


def test_a_conviction_exactly_at_the_shifted_floor_opens() -> None:
    # `min_conviction_open - TOLERANCE` opens, one float below does not (mutation run 2:
    # `try_open`'s `<` for `<=`).
    at = CFG.min_conviction_open - TOLERANCE
    below = math.nextafter(at, 0.0)
    out = _decide(
        EventSlate(day=DAY, pre=(_pre_c("AAA"), _pre_c("BBB"))),
        _dec("AAA", EventAction.OPEN, EventSide.LONG, at),
        _dec("BBB", EventAction.OPEN, EventSide.LONG, below),
    )
    assert out.proposal.target_weights == pytest.approx({"AAA": CFG.pre_event_max_weight * at})
    assert [(c.ticker, c.rule) for c in out.clips] == [("BBB", MandateRule.POD_RULE)]


def test_the_refusals_give_their_exact_reasons() -> None:
    slate = EventSlate(
        day=DAY,
        pre=(_pre_c("AAA"), _pre_c("BBB"), _pre_c("CCC", short=DAY), _pre_c("EEE")),
        post=(_post_c("DDD"), _post_c("FFF", car=-0.05)),
    )
    out = _decide(
        slate,
        _dec("AAA", EventAction.OPEN, EventSide.LONG, 0.49),
        _dec("BBB", EventAction.OPEN, EventSide.SHORT, 0.9),
        _dec("CCC", EventAction.OPEN, EventSide.SHORT, 0.9),  # its short would exit today
        _dec("DDD", EventAction.OPEN, EventSide.SHORT, 0.9),
        _dec("EEE", EventAction.OPEN, None, 0.9),
        _dec("FFF", EventAction.OPEN, EventSide.LONG, 0.9),
    )
    assert out.proposal.target_weights == {}
    assert all(c.rule is MandateRule.POD_RULE for c in out.clips)
    no_short = "no short through earnings with unconfirmed borrow (or not shortable): not opened"
    assert {c.ticker: c.detail for c in out.clips} == {
        "AAA": "conviction 0.49 below 0.50: not opened",
        "BBB": no_short,
        "CCC": no_short,
        "DDD": "drift trade against the PEAD direction (long): not opened",
        "EEE": "a pre-event open needs a side: not opened",
        "FFF": "drift trade against the PEAD direction (short): not opened",
    }


def test_a_skip_with_a_conviction_and_a_missing_decision_open_nothing() -> None:
    slate = EventSlate(
        day=DAY,
        pre=(_pre_c("AAA"), _pre_c("BBB")),
        post=(_post_c("CCC"), _post_c("DDD")),
    )
    out = _decide(
        slate,
        _dec("AAA", EventAction.SKIP, EventSide.LONG, 0.9),
        _dec("CCC", EventAction.SKIP, EventSide.LONG, 0.9),
    )  # BBB and DDD undecided
    assert out.proposal.target_weights == {} and out.clips == ()


def test_a_pre_event_name_without_a_side_does_not_stop_the_next_one() -> None:
    slate = EventSlate(day=DAY, pre=(_pre_c("AAA"), _pre_c("BBB")))
    out = _decide(
        slate,
        _dec("AAA", EventAction.OPEN, None, 0.9),
        _dec("BBB", EventAction.OPEN, EventSide.LONG, 0.8),
    )
    assert out.proposal.target_weights == pytest.approx({"BBB": 0.004})


def test_only_a_short_records_a_confirmed_borrow() -> None:
    slate = EventSlate(
        day=DAY,
        post=(_post_c("AAA", confirmed=True), _post_c("BBB", -0.05, confirmed=True)),
    )
    out = _decide(
        slate,
        _dec("AAA", EventAction.OPEN, None, 0.8),
        _dec("BBB", EventAction.OPEN, None, 0.8),
    )
    assert out.book.trades["AAA"].borrow_confirmed is False
    assert out.book.trades["BBB"].borrow_confirmed is True


def test_the_rationale_and_the_proposal_id() -> None:
    b = _book(
        _trade("XXX", opened=_after(-2)),
        _trade("YYY", opened=_after(-2)),
        day=_after(-1),
    )
    slate = EventSlate(
        day=DAY,
        pre=(_pre_c("AAA"), _pre_c("BBB")),
        research_failed={"CCC": "news_analyst: DataError: x", "DDD": "failed"},
    )
    out = _decide(
        slate,
        _dec("AAA", EventAction.OPEN, EventSide.LONG, 0.8),
        _dec("BBB", EventAction.OPEN, EventSide.LONG, 1.0),
        _dec("XXX", EventAction.EXIT),
        _dec("YYY", EventAction.EXIT),
        b=b,
        rationale="  Two setups.  ",
    )
    assert out.proposal.id == proposal_id_for("event_driven", DAY)
    assert out.proposal.rationale == (
        "Two setups.\n"
        "Opened: AAA pre +0.0040 until 2024-03-19; BBB pre +0.0050 until 2024-03-19\n"
        "Closed: XXX (PM: because); YYY (PM: because)\n"
        "Research failed: CCC, DDD"
    )
    assert out.details["gross"] == pytest.approx(0.009)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("a" * 1500, "a" * 1500),  # exactly the limit: kept
        ("a" * 1501, "a" * 1499 + "…"),
        ("a" * 1498 + " " + "bb", "a" * 1498 + "…"),  # the cut ends in a space: stripped
    ],
)
def test_the_pms_rationale_is_clipped_at_the_limit(text: str, expected: str) -> None:
    out = _decide(EventSlate(day=DAY), rationale=text)
    assert out.proposal.rationale == expected
