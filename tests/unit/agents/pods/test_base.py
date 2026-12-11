"""Stage 38 task 3: pod book, P&L tracking hooks and the `Pod` template (plan D6, D7)."""

import math
from datetime import date

import pytest

from atlas.agents.pods import Pod, PodBook, PodContext, PodPnL, PodPnLTracker
from atlas.core.config import AtlasConfig, PodConfig
from atlas.core.errors import PodError
from atlas.core.types import PodProposal, View

DAY = date(2026, 11, 24)


def _config(**mandate: object) -> PodConfig:
    base = AtlasConfig().pods["fundamental_ls"]
    return base.model_copy(update={"mandate": base.mandate.model_copy(update=mandate)})


def _view(ticker: str, exp_return: float, confidence: float = 0.6, horizon: int = 63) -> View:
    return View(ticker=ticker, exp_return=exp_return, confidence=confidence, horizon_days=horizon)


class _Fixed(Pod):
    """A pod that proposes whatever it is given."""

    def __init__(self, config: PodConfig, proposal: PodProposal, **kw: object) -> None:
        super().__init__("fundamental_ls", config, fund_max_gross=2.0, **kw)  # type: ignore[arg-type]
        self._proposal = proposal

    def _propose(self, ctx: PodContext) -> PodProposal:
        return self._proposal


def _ctx(members: tuple[str, ...] = ("AAA", "BBB", "CCC")) -> PodContext:
    return PodContext(as_of=DAY, members=lambda _name: members)


def _proposal(*views: View, pod: str = "fundamental_ls", as_of: date = DAY) -> PodProposal:
    return PodProposal(id="prop_01JTEST0000000000000000000", pod=pod, as_of=as_of, views=views,
                       rationale="test")  # fmt: skip


# --- PodBook ------------------------------------------------------------------------------


def test_book_reports_gross_net_and_names() -> None:
    book = PodBook({"AAA": 0.04, "BBB": -0.03, "CCC": 0.0})
    assert book.names == ("AAA", "BBB")  # a zero weight is no position
    assert math.isclose(book.gross, 0.07)
    assert math.isclose(book.net, 0.01)
    assert book.side("AAA") == 1 and book.side("BBB") == -1 and book.side("ZZZ") == 0
    assert "BBB" in book and "CCC" not in book


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_book_rejects_non_finite_weights(bad: float) -> None:
    with pytest.raises(PodError, match="AAA"):
        PodBook({"AAA": bad})


def test_empty_book() -> None:
    book = PodBook()
    assert book.names == () and book.gross == 0.0 and book.net == 0.0


# --- P&L hooks ----------------------------------------------------------------------------


def test_tracker_without_returns_reports_flat_pnl() -> None:
    pnl = PodPnLTracker().snapshot()
    assert pnl == PodPnL(as_of=None, daily_return=0.0, cumulative_return=0.0,
                         high_water_mark=1.0, drawdown=0.0)  # fmt: skip


def test_tracker_drawdown_from_the_high_water_mark() -> None:
    tracker = PodPnLTracker()
    tracker.record(date(2026, 1, 2), 0.10)  # index 1.10, new high
    tracker.record(date(2026, 1, 5), -0.20)  # index 0.88, 20% below 1.10
    pnl = tracker.snapshot()
    assert pnl.as_of == date(2026, 1, 5)
    assert math.isclose(pnl.cumulative_return, 1.10 * 0.80 - 1)
    assert math.isclose(pnl.high_water_mark, 1.10)
    assert math.isclose(pnl.drawdown, 0.20)
    tracker.record(date(2026, 1, 6), 0.30)  # index 1.144: a new high clears the drawdown
    pnl = tracker.snapshot()
    assert math.isclose(pnl.high_water_mark, 1.144) and pnl.drawdown == 0.0


@pytest.mark.parametrize("bad", [math.nan, math.inf, -1.0, -1.5])
def test_tracker_rejects_impossible_returns(bad: float) -> None:
    with pytest.raises(PodError):
        PodPnLTracker().record(DAY, bad)


def test_tracker_days_must_increase() -> None:
    tracker = PodPnLTracker()
    tracker.record(DAY, 0.01)
    with pytest.raises(PodError, match="after"):
        tracker.record(DAY, 0.01)


def test_tracker_pulls_from_a_pnl_source() -> None:
    class Source:
        def daily_return(self, pod_id: str, day: date) -> float | None:
            assert pod_id == "fundamental_ls"
            return {date(2026, 1, 2): -0.05}.get(day)

    pod = _Fixed(_config(), _proposal(), pnl_source=Source())
    assert pod.update_pnl(date(2026, 1, 2)).drawdown == pytest.approx(0.05)
    assert pod.update_pnl(date(2026, 1, 5)).as_of == date(2026, 1, 2)  # no return that day
    assert pod.pnl().drawdown == pytest.approx(0.05)


def test_pod_without_source_keeps_flat_pnl() -> None:
    pod = _Fixed(_config(), _proposal())
    assert pod.update_pnl(DAY) == PodPnLTracker().snapshot()


# --- the propose template -----------------------------------------------------------------


def test_pod_exposes_its_config() -> None:
    config = _config()
    pod = _Fixed(config, _proposal())
    assert (pod.pod_id, pod.name, pod.risk_budget, pod.rebalance, pod.mandate) == (
        "fundamental_ls", config.name, config.risk_budget, config.rebalance, config.mandate,
    )  # fmt: skip
    assert pod.book == PodBook()
    pod.set_book(PodBook({"AAA": 0.02}))
    assert pod.book.names == ("AAA",)


def test_propose_applies_the_mandate_clip() -> None:
    pod = _Fixed(_config(short_allowed=False), _proposal(_view("AAA", 0.1), _view("BBB", -0.1)))
    proposal = pod.propose(_ctx())
    assert [v.ticker for v in proposal.views] == ["AAA"]
    assert [(c.ticker, c.kind) for c in pod.last_clips] == [("BBB", "side")]


def test_propose_refuses_a_proposal_for_another_pod_or_day() -> None:
    with pytest.raises(PodError, match="pod"):
        _Fixed(_config(), _proposal(pod="statarb")).propose(_ctx())
    with pytest.raises(PodError, match="as_of"):
        _Fixed(_config(), _proposal(as_of=date(2026, 11, 23))).propose(_ctx())
