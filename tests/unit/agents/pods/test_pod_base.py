"""Stage 38 Task 4 (plan D3, D9): the pod base: book, P&L tracker, schedule, `propose`."""

import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from pod_world import DAY, view_of
from structlog.testing import capture_logs

from atlas.agents.pods.base import (
    Pod,
    PodBook,
    PodContext,
    PodPnLTracker,
    ProposalReport,
    outlook_of,
    proposal_id_for,
)
from atlas.agents.pods.mandate import Clip, MandateRule
from atlas.core.audit import AuditLog, EventType
from atlas.core.calendar import TradingCalendar
from atlas.core.config import PodConfig, PodMandate
from atlas.core.errors import AtlasError, DataError
from atlas.core.run_context import run_context
from atlas.core.storage import Lake
from atlas.core.types import MacroOutlook, PodProposal, Position, View

CAL = TradingCalendar()


def _config(rebalance: str = "weekly", **mandate: Any) -> PodConfig:
    return PodConfig.model_validate(
        {
            "name": "Toy",
            "risk_budget": 0.3,
            "rebalance": rebalance,
            "universe": "sp500",
            "mandate": {"max_names": 3, "max_gross": 0.5, "min_horizon_days": 21, **mandate},
        }
    )


class ToyPod(Pod):
    """A pod whose draft is given."""

    def __init__(
        self,
        *args: Any,
        views: tuple[View, ...] = (),
        exits: tuple[str, ...] = (),
        pod: str | None = None,
        day: date | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        self.views, self.exits, self.pod, self.day = views, exits, pod, day
        self.drafts = 0

    def draft(self, ctx: PodContext) -> ProposalReport:
        self.drafts += 1
        proposal = PodProposal(
            id=proposal_id_for(self.pod_id, ctx.day),
            pod=self.pod or self.pod_id,
            as_of=self.day or ctx.day,
            views=self.views,
            exits=self.exits,
            rationale="toy",
        )
        return ProposalReport(
            proposal=proposal,
            clips=(Clip("*", MandateRule.POD_RULE, "drafted"),),
            details={"note": "toy"},
        )


def _view(ticker: str, exp_return: float = 0.2, confidence: float = 0.5, horizon: int = 63) -> View:
    return View(ticker=ticker, exp_return=exp_return, confidence=confidence, horizon_days=horizon)


# --- PodBook -------------------------------------------------------------------------------------


def test_book_normalises_and_sorts() -> None:
    book = PodBook("p", DAY, {"msft": 0.02, "AAPL": -0.01})
    assert list(book.weights) == ["AAPL", "MSFT"]
    assert book.held == frozenset({"AAPL", "MSFT"})
    assert (book.side("aapl"), book.side("MSFT"), book.side("XOM")) == (-1, 1, 0)
    assert book.gross == pytest.approx(0.03)
    assert book.net == pytest.approx(0.01)
    assert PodBook.empty("p", DAY).weights == {}
    assert PodBook.empty("p", DAY).gross == 0.0


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), 0.0, 0, True, "0.1", None])
def test_book_refuses_bad_weights(bad: Any) -> None:
    with pytest.raises(ValueError, match="AAPL"):
        PodBook("p", DAY, {"AAPL": bad})


def test_book_refuses_a_symbol_twice_after_normalising() -> None:
    with pytest.raises(ValueError, match="twice"):
        PodBook("p", DAY, {"aapl": 0.01, "AAPL": 0.02})


def test_book_weights_cannot_be_changed() -> None:
    book = PodBook("p", DAY, {"AAPL": 0.01})
    with pytest.raises(TypeError):
        book.weights["AAPL"] = 0.5  # type: ignore[index]


def test_book_from_positions() -> None:
    positions = [
        Position(symbol="AAPL", quantity=Decimal("100"), avg_cost=Decimal("150"), pod="p"),
        Position(symbol="AAPL", quantity=Decimal("50"), avg_cost=Decimal("150"), pod="p"),
        Position(symbol="XOM", quantity=Decimal("-200"), avg_cost=Decimal("100"), pod="p"),
        Position(symbol="MSFT", quantity=Decimal("10"), avg_cost=Decimal("300"), pod="other"),
        Position(symbol="JPM", quantity=Decimal("10"), avg_cost=Decimal("300")),
        Position(symbol="CVX", quantity=Decimal("0"), avg_cost=Decimal("0"), pod="p"),
    ]
    prices = {"AAPL": Decimal("200"), "XOM": Decimal("110")}  # no price needed for others
    book = PodBook.from_positions("p", DAY, positions, prices=prices, nav=Decimal("1000000"))
    assert book.weights == {"AAPL": pytest.approx(0.03), "XOM": pytest.approx(-0.022)}
    assert book.as_of == DAY and book.pod == "p"


def test_book_from_positions_netting_to_zero_leaves_the_name_out() -> None:
    positions = [
        Position(symbol="AAPL", quantity=Decimal("10"), avg_cost=Decimal("1"), pod="p"),
        Position(symbol="AAPL", quantity=Decimal("-10"), avg_cost=Decimal("1"), pod="p"),
    ]
    book = PodBook.from_positions(
        "p", DAY, positions, prices={"AAPL": Decimal(5)}, nav=Decimal(100)
    )
    assert book.weights == {}


def test_book_from_positions_needs_prices_and_a_positive_nav() -> None:
    held = [Position(symbol="AAPL", quantity=Decimal("1"), avg_cost=Decimal("1"), pod="p")]
    with pytest.raises(DataError, match="no price for held AAPL"):
        PodBook.from_positions("p", DAY, held, prices={}, nav=Decimal(100))
    for nav in (Decimal(0), Decimal(-5), Decimal("NaN"), Decimal("Infinity"), Decimal("sNaN")):
        with pytest.raises(ValueError, match="NAV must be positive"):
            PodBook.from_positions("p", DAY, held, prices={"AAPL": Decimal(1)}, nav=nav)


# --- PodPnLTracker -------------------------------------------------------------------------------


def test_tracker_pnl_and_drawdown_on_a_path() -> None:
    tracker = PodPnLTracker()
    assert tracker.latest() is None
    days = CAL.sessions(date(2024, 5, 1), date(2024, 5, 6))
    marks = [Decimal("100"), Decimal("110"), Decimal("99"), Decimal("121")]
    out = [tracker.mark(d, m) for d, m in zip(days, marks, strict=True)]
    assert [p.pnl for p in out] == [Decimal(0), Decimal(10), Decimal(-1), Decimal(21)]
    assert [p.high_water_mark for p in out] == [
        Decimal(100),
        Decimal(110),
        Decimal(110),
        Decimal(121),
    ]
    assert [p.drawdown for p in out] == pytest.approx([0.0, 0.0, -0.1, 0.0])
    assert tracker.latest() == out[-1]
    assert tracker.history() == tuple(out)
    assert all(isinstance(p.pnl, Decimal) for p in out)


def test_tracker_refuses_bad_marks() -> None:
    tracker = PodPnLTracker()
    tracker.mark(date(2024, 5, 2), Decimal("100"))
    for day in (date(2024, 5, 2), date(2024, 5, 1)):
        with pytest.raises(ValueError, match="not after the last mark"):
            tracker.mark(day, Decimal("101"))
    for bad in (Decimal(0), Decimal(-1), Decimal("NaN"), Decimal("Infinity"), 100.0):
        with pytest.raises(ValueError, match="positive finite Decimal"):
            tracker.mark(date(2024, 5, 3), bad)  # type: ignore[arg-type]
    assert len(tracker.history()) == 1


# --- schedule ------------------------------------------------------------------------------------


def _pod(rebalance: str = "weekly", **kw: Any) -> ToyPod:
    return ToyPod("toy", _config(rebalance), **kw)


def test_daily_pod_is_due_every_session() -> None:
    pod = _pod("daily")
    assert all(pod.is_due(d, CAL) for d in CAL.sessions(date(2024, 5, 1), date(2024, 5, 31)))
    assert not pod.is_due(date(2024, 5, 4), CAL)  # a Saturday
    assert not pod.is_due(date(2024, 5, 27), CAL, triggered=True)  # Memorial Day: no session


def test_weekly_pod_is_due_on_the_first_session_of_each_iso_week() -> None:
    pod = _pod("weekly")
    due = [d for d in CAL.sessions(date(2024, 5, 1), date(2024, 6, 7)) if pod.is_due(d, CAL)]
    # Wednesday 1 May is not a week's first session; Monday 27 May is Memorial Day.
    assert due == [
        date(2024, 5, 6),
        date(2024, 5, 13),
        date(2024, 5, 20),
        date(2024, 5, 28),
        date(2024, 6, 3),
    ]
    assert pod.is_due(date(2024, 5, 1), CAL, triggered=True)


def test_weekly_after_a_holiday_week_start_and_year_boundaries() -> None:
    pod = _pod("weekly")
    # 2024-01-01 (Monday) is a holiday: Tuesday 2 January opens ISO week 1 of 2024.
    assert pod.is_due(date(2024, 1, 2), CAL)
    assert not pod.is_due(date(2024, 1, 3), CAL)
    # ISO week 1 of 2025 starts on Monday 2024-12-30 (a session).
    assert pod.is_due(date(2024, 12, 30), CAL)
    assert not pod.is_due(date(2025, 1, 2), CAL)


def test_event_pod_is_due_only_when_triggered() -> None:
    pod = _pod("event")
    assert not any(pod.is_due(d, CAL) for d in CAL.sessions(date(2024, 5, 1), date(2024, 5, 31)))
    assert pod.is_due(date(2024, 5, 8), CAL, triggered=True)


# --- terms, book and P&L -------------------------------------------------------------------------


def test_pod_terms_come_from_its_config() -> None:
    pod = _pod("daily")
    assert (pod.name, pod.risk_budget, pod.rebalance, pod.universe) == (
        "Toy",
        0.3,
        "daily",
        "sp500",
    )
    assert pod.mandate == PodMandate(max_names=3, max_gross=0.5, min_horizon_days=21)


def test_pod_id_must_be_a_name() -> None:
    for bad in ("", " toy", "toy "):
        with pytest.raises(ValueError, match="pod id"):
            ToyPod(bad, _config())


def test_book_belongs_to_the_pod_and_is_not_from_the_future() -> None:
    with pytest.raises(ValueError, match="book of pod 'other'"):
        _pod(book=PodBook("other", DAY, {}))
    pod = _pod()
    with pytest.raises(ValueError, match="book of pod 'other'"):
        pod.set_book(PodBook("other", DAY, {}))
    assert pod.book is None
    assert pod.book_on(DAY) == PodBook.empty("toy", DAY)
    pod.set_book(PodBook("toy", date(2024, 5, 2), {"AAPL": 0.01}))
    with pytest.raises(ValueError, match="after 2024-05-01"):
        pod.book_on(DAY)
    assert pod.book_on(date(2024, 5, 3)).held == {"AAPL"}


def test_pnl_reads_the_tracker() -> None:
    pod = _pod()
    assert pod.pnl() is None
    pod.tracker.mark(DAY, Decimal("100"))
    pod.tracker.mark(date(2024, 5, 2), Decimal("95"))
    pnl = pod.pnl()
    assert pnl is not None and pnl.drawdown == pytest.approx(-0.05)


# --- outlook and ids -----------------------------------------------------------------------------


def _outlook() -> MacroOutlook:
    return MacroOutlook(
        as_of=DAY,
        regime_summary="Late cycle.",
        growth="slowing",
        inflation="sticky",
        policy="on hold",
        credit="tight",
        risks=("recession",),
        asset_views=(),
        sector_tilts={"Energy": 0.4},
        risk_appetite=0.4,
        evidence=("macro:1",),
    )


class _Result:
    def __init__(self, output: Any, low_quality: bool) -> None:
        self.output, self.low_quality = output, low_quality


def test_outlook_of_bare_wrapped_and_missing() -> None:
    outlook = _outlook()
    assert outlook_of(None) == (None, False)
    assert outlook_of(outlook) == (outlook, False)
    assert outlook_of(_Result(outlook, True)) == (outlook, True)
    assert outlook_of(_Result(outlook, False)) == (outlook, False)
    with pytest.raises(TypeError, match="MacroOutlook"):
        outlook_of(_Result("not an outlook", False))
    with pytest.raises(TypeError, match="MacroOutlook"):
        outlook_of(42)
    with pytest.raises(TypeError, match="bool `low_quality`"):
        outlook_of(_Result(outlook, "no"))
    with pytest.raises(TypeError, match="MacroOutlook"):
        outlook_of(outlook.model_dump())


def test_outlook_of_names_the_type_it_refuses() -> None:
    expected = (
        "outlook must be a MacroOutlook or carry one in `output` with a bool `low_quality`, got "
    )
    with pytest.raises(TypeError) as refused:
        outlook_of(42)
    assert str(refused.value) == expected + "int"
    with pytest.raises(TypeError) as refused:
        outlook_of(_Result("not an outlook", False))
    assert str(refused.value) == expected + "_Result"


@pytest.mark.parametrize("bad", [0.0, -1.0, float("nan"), float("inf"), True, "1"])
def test_context_refuses_bad_trust(pod_lake: Lake, bad: Any) -> None:
    with pytest.raises(ValueError, match="trust of research_director"):
        PodContext(view_of(pod_lake), trust={"research_director": bad})


def test_context_trust_is_read_only(pod_lake: Lake) -> None:
    trust = {"research_director": 0.8}
    ctx = PodContext(view_of(pod_lake), trust=trust)
    trust["research_director"] = 2.0
    assert ctx.trust == {"research_director": 0.8}
    with pytest.raises(TypeError):
        ctx.trust["research_director"] = 1.0  # type: ignore[index]


def test_proposal_id_is_a_stable_digest() -> None:
    a = proposal_id_for("fundamental_ls", DAY)
    assert a == proposal_id_for("fundamental_ls", DAY)
    assert a.startswith("prop_")
    assert a != proposal_id_for("fundamental_ls", date(2024, 5, 2))
    assert a != proposal_id_for("systematic", DAY)


# --- propose -------------------------------------------------------------------------------------


def test_propose_applies_the_mandate_and_logs_clips(pod_lake: Lake) -> None:
    pod = _pod(
        views=(
            _view("AAPL", 0.3, 0.9),
            _view("MSFT", 0.2, 0.6, horizon=10),  # horizon clipped to 21
            _view("JPM", 0.1, 0.5),
            _view("XOM", 0.1, 0.4),  # 4 names > 3: XOM (lowest confidence) is dropped
            _view("ZZZ", 0.1, 0.9),  # not an S&P 500 member
        )
    )
    report = pod.propose_report(PodContext(view_of(pod_lake)))
    assert [v.ticker for v in report.proposal.views] == ["AAPL", "MSFT", "JPM"]
    assert report.proposal.views[1].horizon_days == 21
    rules = [(c.ticker, c.rule) for c in report.clips]
    assert rules == [
        ("*", MandateRule.POD_RULE),  # the draft's own clip comes first
        ("ZZZ", MandateRule.UNIVERSE),
        ("MSFT", MandateRule.HORIZON),
        ("XOM", MandateRule.MAX_NAMES),
    ]
    assert report.details == {"note": "toy"}
    assert pod.propose(PodContext(view_of(pod_lake))) == report.proposal


def test_propose_records_one_audit_event(pod_lake: Lake, tmp_path: Path) -> None:
    path = tmp_path / "audit.jsonl"
    with run_context(as_of=DAY) as run:
        pod = _pod(views=(_view("AAPL"), _view("ZZZ")), audit=AuditLog(path))
        report = pod.propose_report(PodContext(view_of(pod_lake)))
    (event,) = [json.loads(line) for line in path.read_text().splitlines()]
    assert event["event_type"] == EventType.PROPOSAL == "PROPOSAL"
    assert event["actor"] == "toy" and event["run_id"] == run.run_id
    payload = event["payload"]
    assert payload["proposal"]["id"] == report.proposal.id == proposal_id_for("toy", DAY)
    assert payload["proposal"]["exits"] == []
    assert [c["rule"] for c in payload["clips"]] == ["pod_rule", "universe"]
    assert payload["details"] == {"note": "toy"}
    assert AuditLog.verify_chain(path)


def test_propose_with_audit_needs_a_run_context_before_drafting(
    pod_lake: Lake, tmp_path: Path
) -> None:
    pod = _pod(audit=AuditLog(tmp_path / "audit.jsonl"))
    with pytest.raises(AtlasError, match="run context"):
        pod.propose(PodContext(view_of(pod_lake)))
    assert pod.drafts == 0


def test_a_draft_for_another_pod_or_day_is_refused(pod_lake: Lake) -> None:
    with pytest.raises(ValueError, match="not 'toy' on 2024-05-01"):
        _pod(pod="other").propose(PodContext(view_of(pod_lake)))
    with pytest.raises(ValueError, match="not 'toy' on 2024-05-01"):
        _pod(day=date(2024, 4, 30)).propose(PodContext(view_of(pod_lake)))


def test_a_held_name_outside_the_universe_is_exited(pod_lake: Lake) -> None:
    pod = _pod(views=(_view("AAPL"),), book=PodBook("toy", DAY, {"ZZZ": 0.02, "AAPL": 0.01}))
    report = pod.propose_report(PodContext(view_of(pod_lake)))
    assert report.proposal.exits == ("ZZZ",)
    assert [v.ticker for v in report.proposal.views] == ["AAPL"]
    last = report.clips[-1]
    assert (last.ticker, last.rule, last.detail) == (
        "ZZZ",
        MandateRule.EXIT_ADDED,
        "held name outside the pod universe",
    )


def test_a_held_name_the_draft_leaves_out_is_exited(pod_lake: Lake) -> None:
    pod = _pod(book=PodBook("toy", DAY, {"AAPL": 0.01}))
    report = pod.propose_report(PodContext(view_of(pod_lake)))
    assert report.proposal.exits == ("AAPL",)
    assert report.clips[-1].detail == "held name neither kept nor exited"


def test_context_day_is_the_views() -> None:
    ctx_fields = PodContext.__dataclass_fields__
    assert set(ctx_fields) == {
        "view",
        "run_id",
        "memory",
        "registry",
        "outlook",
        "trust",
        "triggered",
        "regime",  # Stage 40 (plan D3)
    }


# --- from the mutation run (Task 10) -------------------------------------------------------------


def test_an_empty_book_is_the_pods_on_the_day() -> None:
    book = PodBook.empty("p", DAY)
    assert (book.pod, book.as_of, dict(book.weights)) == ("p", DAY, {})
    assert book == PodBook("p", DAY)


def test_book_from_positions_takes_a_nav_below_one() -> None:
    held = [Position(symbol="AAPL", quantity=Decimal("1"), avg_cost=Decimal("1"), pod="p")]
    book = PodBook.from_positions(
        "p", DAY, held, prices={"AAPL": Decimal("0.1")}, nav=Decimal("0.5")
    )
    assert dict(book.weights) == {"AAPL": pytest.approx(0.2)}


def test_book_from_positions_reads_past_other_pods_and_flat_positions() -> None:
    positions = [
        Position(symbol="MSFT", quantity=Decimal("10"), avg_cost=Decimal("1"), pod="other"),
        Position(symbol="CVX", quantity=Decimal("0"), avg_cost=Decimal("0"), pod="p"),
        Position(symbol="AAPL", quantity=Decimal("10"), avg_cost=Decimal("1"), pod="p"),
    ]
    prices = {"AAPL": Decimal(10), "MSFT": Decimal(10), "CVX": Decimal(10)}
    book = PodBook.from_positions("p", DAY, positions, prices=prices, nav=Decimal(1000))
    assert dict(book.weights) == {"AAPL": pytest.approx(0.1)}


def test_tracker_takes_marks_of_one_and_below() -> None:
    tracker = PodPnLTracker()
    tracker.mark(date(2024, 5, 1), Decimal("0.5"))
    out = tracker.mark(date(2024, 5, 2), Decimal("1"))
    assert (out.pnl, out.high_water_mark, out.drawdown) == (Decimal("0.5"), Decimal("1"), 0.0)


def test_a_pod_keeps_the_tracker_it_is_given() -> None:
    tracker = PodPnLTracker()
    tracker.mark(DAY, Decimal("100"))
    pod = _pod(tracker=tracker)
    assert pod.tracker is tracker and pod.pnl() == tracker.latest()


def test_propose_logs_each_mandate_clip_and_the_proposal(pod_lake: Lake) -> None:
    pod = _pod(views=(_view("AAPL"), _view("ZZZ")))
    with capture_logs() as logs:
        pod.propose_report(PodContext(view_of(pod_lake)))
    assert [e for e in logs if e["event"].startswith("pod.")] == [
        {
            "event": "pod.mandate_clip",
            "log_level": "warning",
            "pod": "toy",
            "as_of": "2024-05-01",
            "ticker": "ZZZ",
            "rule": "universe",
            "detail": "view on a name outside the pod universe",
        },
        {
            "event": "pod.proposal",
            "log_level": "info",
            "pod": "toy",
            "as_of": "2024-05-01",
            "views": 1,
            "exits": 0,
            "clips": 2,
        },
    ]


# --- diagnostics (Stage 39, plan D8) --------------------------------------------------------------


def test_base_diagnostics_are_an_empty_read_only_mapping() -> None:
    pod = _pod()
    diag = pod.diagnostics()
    assert dict(diag) == {}
    assert json.loads(json.dumps(dict(diag))) == {}
    with pytest.raises(TypeError):
        diag["x"] = 1  # type: ignore[index]


# --- Stage 40 (plan D3) ---------------------------------------------------------------------------


def test_context_regime_defaults_to_none_and_is_carried(pod_lake: Lake) -> None:
    from datetime import date as _date

    from atlas.quant.regime.state import RegimeState

    view = view_of(pod_lake)
    assert PodContext(view).regime is None
    regime = RegimeState(
        as_of=DAY,
        data_date=_date(2024, 4, 30),
        vol_regime="NORMAL",
        trend_regime="UP",
        hmm_probs=None,
        hmm_labels=(),
        macro_quadrant=None,
        stress_flag=False,
        risk_scalar=1.0,
    )
    assert PodContext(view, regime=regime).regime is regime
