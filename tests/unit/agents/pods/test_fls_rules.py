"""Stage 38 Task 7 (plan D5, R3-R8): the Fundamental L/S pod's deterministic rules."""

from datetime import date
from typing import Any

import pytest
from pod_world import DAY, finish, make_thesis, registry_with

from atlas.agents.pods.base import PodBook, proposal_id_for
from atlas.agents.pods.fundamental_ls import (
    TOLERANCE,
    Candidate,
    Hold,
    PMAction,
    PMDecision,
    PMDraft,
    Slate,
    annualised,
    build_slate,
    confidence_of,
    decide,
    select_opens,
    view_from_thesis,
)
from atlas.agents.pods.mandate import MandateRule
from atlas.agents.thesis.registry import ThesisRecord, ThesisRegistry
from atlas.core.config import PodMandate, PodPMConfig
from atlas.core.types import Direction, ThesisStatus

SPY = 252
MANDATE = PodMandate(max_names=30, max_gross=0.6, min_horizon_days=21, max_horizon_days=126)
CFG = PodPMConfig(min_conviction_open=0.55)
"""The rules are tested at the brief's 0.55; the calibrated value (0.40, config) is used in
the pod scenario tests."""
MEMBERS = frozenset({"AAPL", "MSFT", "NVDA", "JPM", "BAC", "XOM", "CVX", "PFE"})
SECTORS = {
    "AAPL": "Information Technology",
    "MSFT": "Information Technology",
    "NVDA": "Information Technology",
    "JPM": "Financials",
    "BAC": "Financials",
    "XOM": "Energy",
    "CVX": "Energy",
    "PFE": "Health Care",
    "ZZZ": "Utilities",
}


def _ages(day: date = DAY) -> Any:
    from atlas.core.calendar import TradingCalendar

    cal = TradingCalendar()
    return lambda written: len(cal.sessions(written, day)) - 1 if written < day else 0


def _slate(
    registry: ThesisRegistry,
    book: PodBook | None = None,
    *,
    cfg: PodPMConfig = CFG,
    mandate: PodMandate = MANDATE,
    trust: float = 1.0,
    day: date = DAY,
) -> Slate:
    book = book or PodBook.empty("fundamental_ls", day)
    return build_slate(
        book,
        registry.active(as_of=day),
        {s: registry.current(s, as_of=day) for s in book.held},
        age_of=_ages(day),
        cfg=cfg,
        mandate=mandate,
        universe=MEMBERS,
        sectors=SECTORS,
        trust=trust,
        sessions_per_year=SPY,
    )


def _record(
    ticker: str, direction: Direction = Direction.LONG, conviction: float = 0.6
) -> ThesisRecord:
    registry = registry_with(make_thesis(ticker, direction, conviction))
    record = registry.current(ticker)
    assert record is not None
    return record


def _cand(
    ticker: str, direction: Direction, confidence: float, sector: str | None = "S"
) -> Candidate:
    return Candidate(_record(ticker, direction, confidence), confidence, sector, 0)


def _hold(ticker: str, weight: float, sector: str | None = "S") -> Hold:
    direction = Direction.LONG if weight > 0 else Direction.SHORT
    return Hold(_record(ticker, direction), weight, 0.6, sector)


# --- numbers -------------------------------------------------------------------------------------


def test_annualised() -> None:
    assert annualised(0.05, 21, sessions_per_year=SPY) == pytest.approx(1.05**12 - 1)
    assert annualised(-0.05, 63, sessions_per_year=SPY) == pytest.approx(0.95**4 - 1)
    assert annualised(0.10, 252, sessions_per_year=SPY) == pytest.approx(0.10)
    assert annualised(0.0, 5, sessions_per_year=SPY) == 0.0
    assert annualised(-1.0, 21, sessions_per_year=SPY) == -1.0
    assert annualised(0.10, 126, sessions_per_year=250) == pytest.approx(1.1 ** (250 / 126) - 1)


def test_annualised_refuses_what_cannot_be_annualised() -> None:
    with pytest.raises(ValueError, match="cannot be annualised"):
        annualised(1e6, 1, sessions_per_year=SPY)
    with pytest.raises(ValueError, match="horizon"):
        annualised(0.1, 0, sessions_per_year=SPY)
    for p50 in (-1.01, float("nan"), float("inf")):
        with pytest.raises(ValueError, match="cannot be annualised"):
            annualised(p50, 21, sessions_per_year=SPY)


def test_confidence_is_conviction_times_trust_capped_at_one() -> None:
    assert confidence_of(0.6, 1.0) == 0.6
    assert confidence_of(0.6, 0.5) == pytest.approx(0.3)
    assert confidence_of(0.8, 1.5) == 1.0


def test_view_from_thesis_takes_every_number_from_the_thesis() -> None:
    thesis = make_thesis("XOM", Direction.SHORT, 0.7, p50=-0.06, horizon_days=63)
    view = view_from_thesis(thesis, 0.5, sessions_per_year=SPY)
    assert view.ticker == "XOM"
    assert view.exp_return == pytest.approx(0.94**4 - 1)
    assert view.confidence == pytest.approx(0.35)
    assert view.horizon_days == 63


# --- the slate -----------------------------------------------------------------------------------


def test_candidates_need_an_active_non_flat_thesis_over_the_threshold() -> None:
    registry = registry_with(
        make_thesis("AAPL", Direction.LONG, 0.55),  # exactly at the threshold: opens
        make_thesis("MSFT", Direction.LONG, 0.5499999),  # below
        make_thesis("XOM", Direction.SHORT, 0.80),
        make_thesis("JPM", Direction.FLAT, 0.90),
        make_thesis("ZZZ", Direction.LONG, 0.90),  # outside the universe
        make_thesis("BAC", Direction.LONG, 0.90, as_of=date(2024, 4, 23)),  # 6 sessions old
        make_thesis(
            "CVX", Direction.LONG, 0.90, as_of=date(2024, 4, 24)
        ),  # 5 sessions: still fresh
        make_thesis("PFE", Direction.SHORT, 0.90),
    )
    finish(registry, "PFE", ThesisStatus.INVALIDATED)
    slate = _slate(registry)
    assert [c.ticker for c in slate.candidates] == ["CVX", "XOM", "AAPL"]  # by confidence
    assert {c.ticker: c.age for c in slate.candidates} == {"CVX": 5, "XOM": 0, "AAPL": 0}
    assert dict(slate.ineligible) == {
        "MSFT": "conviction 0.5499999 below the open threshold 0.55",
        "JPM": "thesis is FLAT",
        "ZZZ": "outside the pod universe",
        "BAC": "thesis 6 sessions old, over 5",
    }
    assert slate.holds == () and dict(slate.forced_exits) == {}


def test_the_threshold_applies_to_conviction_before_trust() -> None:
    registry = registry_with(make_thesis("AAPL", Direction.LONG, 0.60))
    low_trust = _slate(registry, trust=0.5)
    assert [c.ticker for c in low_trust.candidates] == ["AAPL"]
    assert low_trust.candidates[0].confidence == pytest.approx(0.30)
    strict = _slate(registry, cfg=PodPMConfig(min_conviction_open=0.65))
    assert strict.candidates == () and "below the open threshold 0.65" in strict.ineligible["AAPL"]


def test_a_side_the_mandate_forbids_is_ineligible() -> None:
    registry = registry_with(make_thesis("XOM", Direction.SHORT, 0.9))
    slate = _slate(registry, mandate=PodMandate(short_allowed=False))
    assert dict(slate.ineligible) == {"XOM": "SHORT not allowed by the mandate"}


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        (ThesisStatus.INVALIDATED, "thesis INVALIDATED"),
        (ThesisStatus.EXPIRED, "thesis EXPIRED"),
        (ThesisStatus.CLOSED, "thesis CLOSED"),
    ],
)
def test_a_held_name_whose_thesis_finished_is_a_forced_exit(
    status: ThesisStatus, reason: str
) -> None:
    registry = registry_with(make_thesis("XOM", Direction.SHORT, 0.9))
    finish(registry, "XOM", status)
    slate = _slate(registry, PodBook("fundamental_ls", DAY, {"XOM": -0.02}))
    assert dict(slate.forced_exits) == {"XOM": reason}
    assert slate.holds == () and slate.candidates == ()


def test_held_names_without_a_thesis_flat_outside_or_forbidden_are_forced_exits() -> None:
    registry = registry_with(
        make_thesis("JPM", Direction.FLAT, 0.3),
        make_thesis("ZZZ", Direction.LONG, 0.9),
        make_thesis("XOM", Direction.SHORT, 0.9),
    )
    book = PodBook("fundamental_ls", DAY, {"JPM": 0.01, "AAPL": 0.02, "ZZZ": 0.01, "XOM": -0.01})
    slate = _slate(registry, book, mandate=PodMandate(short_allowed=False))
    assert dict(slate.forced_exits) == {
        "AAPL": "no thesis",
        "JPM": "thesis is FLAT",
        "XOM": "held short, which the mandate does not allow",
        "ZZZ": "outside the pod universe",
    }


def test_a_long_held_under_a_short_only_mandate_is_a_forced_exit() -> None:
    registry = registry_with(make_thesis("AAPL", Direction.LONG, 0.9))
    book = PodBook("fundamental_ls", DAY, {"AAPL": 0.02})
    slate = _slate(registry, book, mandate=PodMandate(long_allowed=False))
    assert dict(slate.forced_exits) == {"AAPL": "held long, which the mandate does not allow"}


def test_a_conviction_within_the_tolerance_of_the_threshold_opens() -> None:
    # From the mutation run (Task 10): the threshold allows a float error of TOLERANCE.
    edge = CFG.min_conviction_open - TOLERANCE
    registry = registry_with(make_thesis("AAPL", Direction.LONG, edge))
    slate = _slate(registry)
    assert [c.ticker for c in slate.candidates] == ["AAPL"] and dict(slate.ineligible) == {}


def test_a_name_not_held_is_a_candidate_that_is_no_flip() -> None:
    registry = registry_with(
        make_thesis("AAPL", Direction.LONG, 0.9), make_thesis("XOM", Direction.LONG, 0.9)
    )
    slate = _slate(registry, PodBook("fundamental_ls", DAY, {"XOM": -0.02}))
    assert {c.ticker: c.flip for c in slate.candidates} == {"AAPL": False, "XOM": True}
    assert all(type(c.flip) is bool for c in slate.candidates)


def test_a_thesis_later_than_the_decision_day_is_not_seen() -> None:
    registry = registry_with(make_thesis("AAPL", Direction.LONG, 0.9, as_of=date(2024, 5, 2)))
    slate = _slate(registry, PodBook("fundamental_ls", DAY, {"AAPL": 0.01}))
    assert dict(slate.forced_exits) == {"AAPL": "no thesis"}
    assert slate.candidates == ()


def test_a_held_name_in_its_theses_direction_is_a_hold_at_any_conviction_and_age() -> None:
    registry = registry_with(make_thesis("AAPL", Direction.LONG, 0.20, as_of=date(2024, 3, 1)))
    slate = _slate(registry, PodBook("fundamental_ls", DAY, {"AAPL": 0.02}), trust=0.5)
    (hold,) = slate.holds
    assert (hold.ticker, hold.weight, hold.side, hold.sector) == (
        "AAPL",
        0.02,
        1,
        "Information Technology",
    )
    assert hold.confidence == pytest.approx(0.10)
    assert slate.candidates == () and dict(slate.forced_exits) == {}


def test_a_flipped_thesis_is_a_candidate_when_it_may_open_else_a_forced_exit() -> None:
    registry = registry_with(
        make_thesis("AAPL", Direction.SHORT, 0.7), make_thesis("XOM", Direction.LONG, 0.4)
    )
    book = PodBook("fundamental_ls", DAY, {"AAPL": 0.02, "XOM": -0.01})
    slate = _slate(registry, book)
    (cand,) = slate.candidates
    assert (cand.ticker, cand.flip, cand.side) == ("AAPL", True, -1)
    assert dict(slate.forced_exits) == {
        "XOM": "thesis flipped to LONG; cannot open: conviction 0.4 below the open threshold 0.55"
    }


def test_a_held_thesis_that_cannot_be_annualised_is_a_forced_exit() -> None:
    registry = registry_with(
        # (1 + 1e9) ** (252 / 5) overflows a float (1e6 would still give a finite 2.5e302).
        make_thesis("AAPL", Direction.LONG, 0.9, p50=1e9, horizon_days=5),
        make_thesis("MSFT", Direction.LONG, 0.9, p50=1e9, horizon_days=5),
    )
    slate = _slate(registry, PodBook("fundamental_ls", DAY, {"AAPL": 0.02}))
    assert "cannot be annualised" in slate.forced_exits["AAPL"]
    assert "cannot be annualised" in slate.ineligible["MSFT"]


# --- select_opens --------------------------------------------------------------------------------


def test_everything_opens_when_it_fits() -> None:
    chosen = [_cand("AAPL", Direction.LONG, 0.6), _cand("XOM", Direction.SHORT, 0.9)]
    opened, left = select_opens(chosen, (), slots=2, pair=True)
    assert [c.ticker for c in opened] == ["XOM", "AAPL"] and left == ()


def test_without_pairing_the_strongest_open() -> None:
    chosen = [
        _cand("AAPL", Direction.LONG, 0.9, "T"),
        _cand("MSFT", Direction.SHORT, 0.6, "T"),
        _cand("XOM", Direction.LONG, 0.8, "E"),
    ]
    opened, left = select_opens(chosen, (), slots=2, pair=False)
    assert [c.ticker for c in opened] == ["AAPL", "XOM"]
    assert [c.ticker for c in left] == ["MSFT"]


def test_a_pair_beats_a_stronger_single_only_when_both_fit() -> None:
    chosen = [
        _cand("AAPL", Direction.LONG, 0.7, "T"),
        _cand("MSFT", Direction.SHORT, 0.6, "T"),
        _cand("XOM", Direction.LONG, 0.95, "E"),
    ]
    opened, left = select_opens(chosen, (), slots=2, pair=True)
    assert {c.ticker for c in opened} == {"AAPL", "MSFT"} and [c.ticker for c in left] == ["XOM"]
    opened, left = select_opens(chosen, (), slots=1, pair=True)
    assert [c.ticker for c in opened] == ["XOM"]  # the pair does not fit; the single does
    assert {c.ticker for c in left} == {"AAPL", "MSFT"}


def test_pairs_by_rank_within_a_sector_and_ties_by_ticker() -> None:
    chosen = [
        _cand("L1", Direction.LONG, 0.9, "T"),
        _cand("L2", Direction.LONG, 0.7, "T"),
        _cand("S1", Direction.SHORT, 0.8, "T"),
        _cand("A", Direction.LONG, 0.6, "X"),
        _cand("B", Direction.LONG, 0.6, "Y"),
    ]
    opened, left = select_opens(chosen, (), slots=3, pair=True)
    # The pair (L1, S1) first; then of the singles L2 (0.7), then A and B at 0.6: A by ticker.
    assert [c.ticker for c in opened] == ["L1", "S1", "L2"]
    assert [c.ticker for c in left] == ["A", "B"]
    opened, _ = select_opens(chosen, (), slots=4, pair=True)
    assert [c.ticker for c in opened] == ["L1", "S1", "L2", "A"]


def test_a_name_that_hedges_a_hold_in_its_sector_goes_first() -> None:
    chosen = [_cand("MSFT", Direction.SHORT, 0.6, "T"), _cand("XOM", Direction.LONG, 0.9, "E")]
    holds = [_hold("AAPL", 0.02, "T")]
    opened, left = select_opens(chosen, holds, slots=1, pair=True)
    assert [c.ticker for c in opened] == ["MSFT"] and [c.ticker for c in left] == ["XOM"]
    opened, _ = select_opens(chosen, holds, slots=1, pair=False)
    assert [c.ticker for c in opened] == ["XOM"]
    # A name with no known sector never pairs.
    unknown = [_cand("MSFT", Direction.SHORT, 0.6, None), _cand("XOM", Direction.LONG, 0.9, "E")]
    opened, _ = select_opens(unknown, [_hold("AAPL", 0.02, None)], slots=1, pair=True)
    assert [c.ticker for c in opened] == ["XOM"]


def test_no_slot_opens_nothing() -> None:
    chosen = [_cand("AAPL", Direction.LONG, 0.9)]
    assert select_opens(chosen, (), slots=0, pair=True) == ((), tuple(chosen))


# --- decide --------------------------------------------------------------------------------------


def _decision(ticker: str, action: PMAction) -> PMDecision:
    return PMDecision(ticker=ticker, action=action, reason="because", evidence_ids=("x",))


def _draft(*decisions: PMDecision, rationale: str = "The book.") -> PMDraft:
    return PMDraft(decisions=decisions, rationale=rationale)


def _mixed_slate() -> Slate:
    registry = registry_with(
        make_thesis("AAPL", Direction.LONG, 0.6),  # held long: a hold
        make_thesis("MSFT", Direction.LONG, 0.6),  # held long: a hold
        make_thesis("XOM", Direction.SHORT, 0.8),  # candidate
        make_thesis("CVX", Direction.LONG, 0.7),  # candidate
        make_thesis("JPM", Direction.LONG, 0.9),  # held short: a flip candidate
        make_thesis("BAC", Direction.SHORT, 0.6),
    )
    finish(registry, "BAC", ThesisStatus.INVALIDATED)
    book = PodBook("fundamental_ls", DAY, {"AAPL": 0.02, "MSFT": 0.01, "JPM": -0.01, "BAC": -0.02})
    return _slate(registry, book)


def _decide(slate: Slate, draft: PMDraft | None, status: str, **kw: Any) -> Any:
    return decide(
        "fundamental_ls",
        DAY,
        slate,
        draft,
        status=status,  # type: ignore[arg-type]
        mandate=kw.pop("mandate", MANDATE),
        cfg=kw.pop("cfg", CFG),
        trust=1.0,
        sessions_per_year=SPY,
    )


def test_decide_applies_the_pms_choices_and_the_forced_exits() -> None:
    slate = _mixed_slate()
    assert dict(slate.forced_exits) == {"BAC": "thesis INVALIDATED"}
    draft = _draft(
        _decision("AAPL", PMAction.HOLD),
        _decision("MSFT", PMAction.EXIT),
        _decision("XOM", PMAction.OPEN),
        _decision("CVX", PMAction.SKIP),
        _decision("JPM", PMAction.SKIP),
    )
    proposal, clips = _decide(slate, draft, "ok")
    assert [v.ticker for v in proposal.views] == ["AAPL", "XOM"]
    assert proposal.views[1].exp_return < 0  # the short's sign comes from the thesis
    assert proposal.exits == ("BAC", "JPM", "MSFT")
    assert clips == ()
    assert proposal.rationale.startswith("The book.")
    assert "BAC (thesis INVALIDATED)" in proposal.rationale
    assert "MSFT (PM: because)" in proposal.rationale
    assert "JPM (thesis flipped to LONG; not opened)" in proposal.rationale
    assert proposal.id.startswith("prop_") and proposal.pod == "fundamental_ls"


def test_a_flip_the_pm_opens_carries_the_new_sign() -> None:
    draft = _draft(_decision("JPM", PMAction.OPEN))
    proposal, _ = _decide(_mixed_slate(), draft, "ok")
    jpm = next(v for v in proposal.views if v.ticker == "JPM")
    assert jpm.exp_return > 0 and "JPM" not in proposal.exits


def test_a_hold_without_a_decision_is_kept() -> None:
    proposal, _ = _decide(_mixed_slate(), _draft(), "ok")
    assert [v.ticker for v in proposal.views] == ["AAPL", "MSFT"]


def test_a_low_quality_answer_opens_nothing_but_its_exits_stand() -> None:
    draft = _draft(_decision("MSFT", PMAction.EXIT), _decision("XOM", PMAction.OPEN))
    proposal, _ = _decide(_mixed_slate(), draft, "low_quality")
    assert [v.ticker for v in proposal.views] == ["AAPL"]
    assert proposal.exits == ("BAC", "JPM", "MSFT")


def test_a_low_quality_rationale_is_clipped_to_the_configured_length() -> None:
    # Audit A1: `rationale_max_chars` is the longest rationale kept, also when the answer
    # failed its checks (a failing answer must not put an unbounded text in the proposal).
    limit = CFG.rationale_max_chars
    draft = _draft(_decision("MSFT", PMAction.EXIT), rationale="word " * limit)
    proposal, _ = _decide(_mixed_slate(), draft, "low_quality")
    kept = proposal.rationale.split("\nExits: ")[0]
    assert len(kept) == limit and kept.endswith("…")
    assert "MSFT (PM: because)" in proposal.rationale


def test_a_rationale_within_the_limit_is_kept_whole() -> None:
    text = "x" * CFG.rationale_max_chars
    proposal, _ = _decide(_mixed_slate(), _draft(rationale=text), "ok")
    assert proposal.rationale.split("\n")[0] == text


@pytest.mark.parametrize("status", ["failed", "skipped"])
def test_no_answer_keeps_holds_and_forced_exits(status: str) -> None:
    proposal, clips = _decide(_mixed_slate(), None, status)
    assert [v.ticker for v in proposal.views] == ["AAPL", "MSFT"]
    assert proposal.exits == ("BAC", "JPM")
    assert proposal.rationale.startswith(f"PM {status}: no new positions.")
    assert clips == ()


def test_opens_beyond_the_slots_are_clipped_and_logged() -> None:
    draft = _draft(
        _decision("XOM", PMAction.OPEN),
        _decision("CVX", PMAction.OPEN),
        _decision("JPM", PMAction.OPEN),
    )
    proposal, clips = _decide(_mixed_slate(), draft, "ok", mandate=PodMandate(max_names=3))
    # Two holds kept, one slot: the Energy pair XOM / CVX needs two, so JPM (0.9) opens.
    assert [v.ticker for v in proposal.views] == ["AAPL", "JPM", "MSFT"]
    assert [(c.ticker, c.rule) for c in clips] == [
        ("XOM", MandateRule.POD_RULE),
        ("CVX", MandateRule.POD_RULE),
    ]
    assert clips[0].detail == "chosen to open but no slot left (3 names)"


def test_decisions_on_unlisted_names_or_the_wrong_kind_do_nothing() -> None:
    draft = _draft(
        _decision("PFE", PMAction.OPEN),  # not a candidate
        _decision("AAPL", PMAction.OPEN),  # a hold: OPEN means nothing
        _decision("XOM", PMAction.EXIT),  # a candidate: EXIT means nothing
    )
    proposal, _ = _decide(_mixed_slate(), draft, "ok")
    assert [v.ticker for v in proposal.views] == ["AAPL", "MSFT"]
    assert proposal.exits == ("BAC", "JPM")


# --- from the mutation run (Task 10) -------------------------------------------------------------


def test_of_two_pairs_the_stronger_opens_first() -> None:
    chosen = [
        _cand("L1", Direction.LONG, 0.9, "T"),
        _cand("S1", Direction.SHORT, 0.8, "T"),
        _cand("L2", Direction.LONG, 0.6, "E"),
        _cand("S2", Direction.SHORT, 0.5, "E"),
    ]
    opened, left = select_opens(chosen, (), slots=2, pair=True)
    assert [c.ticker for c in opened] == ["L1", "S1"]
    assert [c.ticker for c in left] == ["L2", "S2"]


def test_pairs_of_equal_strength_go_by_their_first_ticker() -> None:
    chosen = [
        _cand("BZ", Direction.LONG, 0.7, "T"),
        _cand("CZ", Direction.SHORT, 0.7, "T"),
        _cand("CA", Direction.LONG, 0.7, "E"),
        _cand("DA", Direction.SHORT, 0.7, "E"),
    ]
    opened, _ = select_opens(chosen, (), slots=2, pair=True)
    assert [c.ticker for c in opened] == ["BZ", "CZ"]  # "BZ" < "CA"


def test_a_name_of_any_pair_never_opens_again_as_a_single() -> None:
    chosen = [
        _cand("L1", Direction.LONG, 0.9, "T"),
        _cand("S1", Direction.SHORT, 0.8, "T"),
        _cand("L2", Direction.LONG, 0.7, "E"),
        _cand("S2", Direction.SHORT, 0.6, "E"),
        _cand("A", Direction.LONG, 0.5, "X"),
        _cand("B", Direction.LONG, 0.4, "Y"),
    ]
    opened, left = select_opens(chosen, (), slots=5, pair=True)
    assert [c.ticker for c in opened] == ["L1", "S1", "L2", "S2", "A"]
    assert [c.ticker for c in left] == ["B"]


def test_a_cut_rationale_drops_the_space_before_the_ellipsis() -> None:
    limit = CFG.rationale_max_chars
    text = "a" * (limit - 2) + " bcd"
    proposal, _ = _decide(_mixed_slate(), _draft(rationale=text), "low_quality")
    assert proposal.rationale.split("\n")[0] == "a" * (limit - 2) + "…"


def test_holds_that_fill_the_names_leave_no_slot() -> None:
    draft = _draft(_decision("XOM", PMAction.OPEN))
    proposal, clips = _decide(_mixed_slate(), draft, "ok", mandate=PodMandate(max_names=2))
    assert [v.ticker for v in proposal.views] == ["AAPL", "MSFT"]
    assert [(c.ticker, c.rule) for c in clips] == [("XOM", MandateRule.POD_RULE)]


def test_the_rationale_lists_every_exit_and_open_and_the_id_is_the_pods_digest() -> None:
    draft = _draft(_decision("MSFT", PMAction.EXIT), _decision("XOM", PMAction.OPEN))
    proposal, _ = _decide(_mixed_slate(), draft, "ok")
    assert proposal.rationale == (
        "The book.\n"
        "Exits: BAC (thesis INVALIDATED); JPM (thesis flipped to LONG; not opened); "
        "MSFT (PM: because)\n"
        "Opened: XOM"
    )
    assert proposal.id == proposal_id_for("fundamental_ls", DAY)
