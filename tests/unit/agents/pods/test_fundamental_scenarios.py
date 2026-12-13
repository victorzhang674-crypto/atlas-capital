"""Stage 38 Task 9 (brief note 2): synthetic SHORT and FLAT theses through the whole Fundamental
L/S pod, which the recorded fixtures (two LONG theses and one FLAT) cannot test.

Each scenario builds `InvestmentThesis` values (no live run), publishes them into a registry,
and runs the pod (slate, PM on a FakeLLM, decision, mandate) on the pod world, where the
universe and the sectors come through a real `DataView`. The open threshold is the configured
one (`pods.fundamental_ls.pm.min_conviction_open`), read here, never written. Every proposal
must satisfy the mandate (`mandate_violations` is empty)."""

from typing import Any

import pytest
from pm_helpers import AGENT, CONFIG, POD, decision, draft, fls_pod, settings
from pod_world import DAY, finish, make_thesis, registry_with, view_of

from atlas.agents.pods import (
    FundamentalLSPod,
    MandateRule,
    PMAction,
    PodContext,
    ProposalReport,
    mandate_violations,
)
from atlas.agents.pods.fundamental_ls import annualised
from atlas.agents.thesis.registry import ThesisRegistry
from atlas.core.calendar import TradingCalendar
from atlas.core.config import AtlasConfig
from atlas.core.errors import LLMError
from atlas.core.storage import Lake
from atlas.core.types import Direction, ThesisStatus
from atlas.llm import FakeLLM

THRESHOLD = settings().min_conviction_open
SPY = CONFIG.quant.features.sessions_per_year
FINISHED = (ThesisStatus.INVALIDATED, ThesisStatus.EXPIRED, ThesisStatus.CLOSED)


def configured(*, max_names: int | None = None, pair: bool | None = None) -> AtlasConfig:
    """The default config with another `max_names` and/or `pair_within_sector` (validated)."""
    data = CONFIG.model_dump()
    if max_names is not None:
        data["pods"][POD]["mandate"]["max_names"] = max_names
    if pair is not None:
        data["pods"][POD]["pm"]["pair_within_sector"] = pair
    return AtlasConfig.model_validate(data)


def run(
    lake: Lake,
    registry: ThesisRegistry,
    fake: FakeLLM,
    *,
    config: AtlasConfig = CONFIG,
    book: dict[str, float] | None = None,
    **ctx: Any,
) -> tuple[FundamentalLSPod, ProposalReport]:
    """The pod's report on `DAY`, after checking it satisfies the mandate."""
    pod = fls_pod(fake, config, book=book)
    view = view_of(lake)
    report = pod.propose_report(PodContext(view, registry=registry, **ctx))
    universe = frozenset(view.universe(pod.universe))
    proposal = report.proposal
    assert mandate_violations(proposal, pod.mandate, universe=universe, book=pod.book_on(DAY)) == ()
    return pod, report


def opens(registry: ThesisRegistry, *tickers: str) -> FakeLLM:
    """A PM that opens `tickers` (each a listed candidate)."""
    return FakeLLM({AGENT: draft(*(decision(registry, t, PMAction.OPEN) for t in tickers))})


# --- SHORT theses --------------------------------------------------------------------------------


@pytest.mark.parametrize("delta", [0.0, 0.05, 0.30])
def test_a_short_at_or_above_the_threshold_opens_short(pod_lake: Lake, delta: float) -> None:
    conviction = round(min(1.0, THRESHOLD + delta), 10)
    registry = registry_with(
        make_thesis("XOM", Direction.SHORT, conviction, p50=-0.06, horizon_days=42)
    )
    _, report = run(pod_lake, registry, opens(registry, "XOM"))
    assert report.details["candidates"] == ["XOM"]
    (view,) = report.proposal.views
    assert view.ticker == "XOM"
    assert view.exp_return < 0  # a short view
    assert view.exp_return == pytest.approx(annualised(-0.06, 42, sessions_per_year=SPY))
    assert view.confidence == pytest.approx(conviction)  # default trust 1
    assert view.horizon_days == 42
    assert report.proposal.exits == ()


def test_a_short_below_the_threshold_opens_nothing_and_asks_no_one(pod_lake: Lake) -> None:
    conviction = round(THRESHOLD - 0.05, 10)
    registry = registry_with(make_thesis("XOM", Direction.SHORT, conviction, p50=-0.06))
    fake = FakeLLM()
    _, report = run(pod_lake, registry, fake)
    assert fake.calls == []
    assert report.details["pm_status"] == "skipped"
    assert report.proposal.views == ()
    assert report.details["ineligible"] == {
        "XOM": f"conviction {conviction} below the open threshold {THRESHOLD}"
    }


def test_a_short_below_the_threshold_is_not_shown_and_cannot_be_opened(pod_lake: Lake) -> None:
    weak = round(THRESHOLD - 0.05, 10)
    registry = registry_with(
        make_thesis("XOM", Direction.SHORT, weak, p50=-0.06),
        make_thesis("CVX", Direction.SHORT, round(THRESHOLD + 0.2, 10), p50=-0.05),
    )
    rogue = decision(registry, "XOM", PMAction.OPEN)
    fake = FakeLLM(
        {AGENT: [draft(decision(registry, "CVX", PMAction.OPEN), rogue)] * 2}  # + repair turn
    )
    _, report = run(pod_lake, registry, fake)
    assert "XOM" not in fake.calls[0].messages[1].content.split("Holdings (HOLD or EXIT):")[0]
    assert report.details["pm_status"] == "low_quality"  # deciding on a name not listed
    assert report.proposal.views == ()  # fail safe: a low-quality answer opens nothing


def test_a_short_needs_the_mandate_to_allow_shorts(pod_lake: Lake) -> None:
    data = CONFIG.model_dump()
    data["pods"][POD]["mandate"]["short_allowed"] = False
    config = AtlasConfig.model_validate(data)
    registry = registry_with(make_thesis("XOM", Direction.SHORT, 0.9, p50=-0.06))
    fake = FakeLLM()
    _, report = run(pod_lake, registry, fake, config=config)
    assert fake.calls == []
    assert report.details["ineligible"] == {"XOM": "SHORT not allowed by the mandate"}
    assert report.proposal.views == ()


# --- finished (INVALIDATED) theses ---------------------------------------------------------------


def _invalidated_short() -> ThesisRegistry:
    registry = registry_with(
        make_thesis("XOM", Direction.SHORT, 0.9, p50=-0.06),
        make_thesis("CVX", Direction.LONG, 0.8),
    )
    finish(registry, "XOM", ThesisStatus.INVALIDATED)
    return registry


@pytest.mark.parametrize(
    "answer",
    ["holds_it", "ignores_it", "fails", "low_quality"],
)
def test_an_invalidated_held_short_exits_whatever_the_pm_does(pod_lake: Lake, answer: str) -> None:
    registry = _invalidated_short()
    open_cvx = decision(registry, "CVX", PMAction.OPEN)
    rogue = open_cvx.model_copy(update={"ticker": "XOM", "action": PMAction.HOLD})
    replies: dict[str, Any] = {
        "holds_it": [draft(open_cvx, rogue)] * 2,  # XOM is not listed: low quality
        "ignores_it": draft(open_cvx),
        "fails": LLMError("provider down"),
        "low_quality": [draft(rationale="x" * 5000)] * 2,
    }
    _, report = run(pod_lake, registry, FakeLLM({AGENT: replies[answer]}), book={"XOM": -0.02})
    assert report.proposal.exits == ("XOM",)
    assert report.details["forced_exits"] == {"XOM": "thesis INVALIDATED"}
    assert "XOM" not in {v.ticker for v in report.proposal.views}
    opened = [v.ticker for v in report.proposal.views]
    assert opened == (["CVX"] if answer == "ignores_it" else [])


@pytest.mark.parametrize("status", FINISHED)
def test_every_finished_thesis_closes_its_position(pod_lake: Lake, status: ThesisStatus) -> None:
    registry = registry_with(make_thesis("XOM", Direction.SHORT, 0.9, p50=-0.06))
    finish(registry, "XOM", status)
    fake = FakeLLM()
    _, report = run(pod_lake, registry, fake, book={"XOM": -0.02})
    assert fake.calls == []  # nothing left to decide
    assert report.proposal.exits == ("XOM",)
    assert report.details["forced_exits"] == {"XOM": f"thesis {status.value}"}


def test_an_invalidated_thesis_that_is_not_held_opens_nothing(pod_lake: Lake) -> None:
    registry = _invalidated_short()
    fake = opens(registry, "CVX")
    _, report = run(pod_lake, registry, fake)
    assert report.details["candidates"] == ["CVX"]
    assert "XOM" not in report.details["ineligible"]  # not ACTIVE: not even a candidate
    assert [v.ticker for v in report.proposal.views] == ["CVX"]
    assert report.proposal.exits == ()


# --- FLAT theses ---------------------------------------------------------------------------------


def test_a_flat_thesis_opens_nothing(pod_lake: Lake) -> None:
    registry = registry_with(make_thesis("JPM", Direction.FLAT, 0.95, p50=0.0))
    fake = FakeLLM()
    _, report = run(pod_lake, registry, fake)
    assert fake.calls == []
    assert report.proposal.views == () and report.proposal.exits == ()
    assert report.details["ineligible"] == {"JPM": "thesis is FLAT"}


@pytest.mark.parametrize("weight", [0.02, -0.02])
def test_a_held_name_whose_thesis_turns_flat_exits(pod_lake: Lake, weight: float) -> None:
    before = TradingCalendar().prev_session(DAY)
    side = Direction.LONG if weight > 0 else Direction.SHORT
    registry = registry_with(
        make_thesis("JPM", side, 0.8, as_of=before, n=1),
        make_thesis("JPM", Direction.FLAT, 0.30, p50=0.0, n=2),  # version 2, same thesis id
    )
    record = registry.current("JPM")
    assert record is not None and record.version == 2
    fake = FakeLLM()
    _, report = run(pod_lake, registry, fake, book={"JPM": weight})
    assert fake.calls == []
    assert report.proposal.exits == ("JPM",)
    assert report.details["forced_exits"] == {"JPM": "thesis is FLAT"}
    assert report.proposal.views == ()


# --- the pairing rule ----------------------------------------------------------------------------


def _it_trio() -> ThesisRegistry:
    """Two strong IT longs and a weaker IT short."""
    return registry_with(
        make_thesis("NVDA", Direction.LONG, 0.95),
        make_thesis("AAPL", Direction.LONG, 0.90),
        make_thesis("MSFT", Direction.SHORT, round(THRESHOLD + 0.05, 10), p50=-0.05),
    )


def test_a_long_and_a_short_in_one_sector_both_open_when_slots_allow(pod_lake: Lake) -> None:
    registry = _it_trio()
    _, report = run(pod_lake, registry, opens(registry, "NVDA", "AAPL", "MSFT"))
    assert [v.ticker for v in report.proposal.views] == ["AAPL", "MSFT", "NVDA"]
    assert report.clips == ()


def test_when_slots_bind_the_same_sector_pair_goes_first(pod_lake: Lake) -> None:
    registry = _it_trio()
    fake = opens(registry, "NVDA", "AAPL", "MSFT")
    _, report = run(pod_lake, registry, fake, config=configured(max_names=2))
    views = {v.ticker: v for v in report.proposal.views}
    assert set(views) == {"NVDA", "MSFT"}  # the strongest long with the short
    assert views["NVDA"].exp_return > 0 > views["MSFT"].exp_return
    assert [(c.ticker, c.rule) for c in report.clips] == [("AAPL", MandateRule.POD_RULE)]
    assert "Opened: NVDA, MSFT" in report.proposal.rationale


def test_without_pairing_the_strongest_names_open(pod_lake: Lake) -> None:
    registry = _it_trio()
    fake = opens(registry, "NVDA", "AAPL", "MSFT")
    _, report = run(pod_lake, registry, fake, config=configured(max_names=2, pair=False))
    assert [v.ticker for v in report.proposal.views] == ["AAPL", "NVDA"]
    assert [c.ticker for c in report.clips] == ["MSFT"]


def test_a_short_that_hedges_a_held_long_in_its_sector_goes_first(pod_lake: Lake) -> None:
    registry = registry_with(
        make_thesis("JPM", Direction.LONG, 0.7),
        make_thesis("BAC", Direction.SHORT, round(THRESHOLD + 0.05, 10), p50=-0.04),
        make_thesis("NVDA", Direction.LONG, 0.95),
    )
    fake = FakeLLM(
        {
            AGENT: draft(
                decision(registry, "JPM", PMAction.HOLD),
                decision(registry, "BAC", PMAction.OPEN),
                decision(registry, "NVDA", PMAction.OPEN),
            )
        }
    )
    _, report = run(pod_lake, registry, fake, config=configured(max_names=2), book={"JPM": 0.02})
    assert [v.ticker for v in report.proposal.views] == ["BAC", "JPM"]
    assert [c.ticker for c in report.clips] == ["NVDA"]


def test_a_pair_never_straddles_sectors(pod_lake: Lake) -> None:
    # The IT long and the Energy short are no pair: the strongest names open.
    registry = registry_with(
        make_thesis("NVDA", Direction.LONG, 0.95),
        make_thesis("AAPL", Direction.LONG, 0.90),
        make_thesis("XOM", Direction.SHORT, round(THRESHOLD + 0.05, 10), p50=-0.05),
    )
    fake = opens(registry, "NVDA", "AAPL", "XOM")
    _, report = run(pod_lake, registry, fake, config=configured(max_names=2))
    assert [v.ticker for v in report.proposal.views] == ["AAPL", "NVDA"]
    assert [c.ticker for c in report.clips] == ["XOM"]


# --- everything at once --------------------------------------------------------------------------


def test_a_mixed_book_of_every_kind_satisfies_the_mandate(pod_lake: Lake) -> None:
    before = TradingCalendar().prev_session(DAY)
    registry = registry_with(
        make_thesis("AAPL", Direction.LONG, 0.8),  # held long, hold
        make_thesis("XOM", Direction.SHORT, 0.9, p50=-0.06),  # held short, invalidated
        make_thesis("JPM", Direction.LONG, 0.7, as_of=before, n=1),  # held long, turns FLAT
        make_thesis("JPM", Direction.FLAT, 0.3, p50=0.0, n=2),
        make_thesis("CVX", Direction.SHORT, round(THRESHOLD + 0.1, 10), p50=-0.05),  # opens
        make_thesis("BAC", Direction.SHORT, round(THRESHOLD - 0.05, 10), p50=-0.05),  # too weak
        make_thesis("PFE", Direction.LONG, 0.85),  # skipped by the PM
        make_thesis("ZZZ", Direction.SHORT, 0.9, p50=-0.05),  # outside the universe
    )
    finish(registry, "XOM", ThesisStatus.INVALIDATED)
    fake = FakeLLM(
        {
            AGENT: draft(
                decision(registry, "AAPL", PMAction.HOLD),
                decision(registry, "CVX", PMAction.OPEN),
                decision(registry, "PFE", PMAction.SKIP),
            )
        }
    )
    book = {"AAPL": 0.03, "XOM": -0.02, "JPM": 0.02, "MSFT": 0.01}
    _, report = run(pod_lake, registry, fake, book=book, trust={"research_director": 0.5})
    proposal = report.proposal
    assert [v.ticker for v in proposal.views] == ["AAPL", "CVX"]
    assert proposal.exits == ("JPM", "MSFT", "XOM")
    assert report.details["forced_exits"] == {
        "JPM": "thesis is FLAT",
        "MSFT": "no thesis",
        "XOM": "thesis INVALIDATED",
    }
    assert set(report.details["ineligible"]) == {"BAC", "ZZZ"}
    assert {v.ticker: v.confidence for v in proposal.views} == pytest.approx(
        {"AAPL": 0.4, "CVX": round(THRESHOLD + 0.1, 10) * 0.5}
    )


# --- age and unknown names (Task 10 coverage) ----------------------------------------------------


@pytest.mark.parametrize("extra", [0, 1])
def test_a_thesis_opens_only_within_the_open_age(pod_lake: Lake, extra: int) -> None:
    # The age is counted in the pod calendar's sessions, from the thesis day to the decision day.
    limit = settings().max_open_age_days
    written = DAY
    for _ in range(limit + extra):
        written = TradingCalendar().prev_session(written)
    registry = registry_with(make_thesis("XOM", Direction.SHORT, 0.9, p50=-0.06, as_of=written))
    fake = opens(registry, "XOM")
    _, report = run(pod_lake, registry, fake)
    if extra:
        assert fake.calls == []
        assert report.details["ineligible"] == {
            "XOM": f"thesis {limit + 1} sessions old, over {limit}"
        }
    else:
        assert [v.ticker for v in report.proposal.views] == ["XOM"]


def test_a_held_name_with_no_reference_data_exits(pod_lake: Lake) -> None:
    # QQQ has no instrument row: its sector is unknown (None) and it is outside the universe.
    registry = registry_with()
    fake = FakeLLM()
    _, report = run(pod_lake, registry, fake, book={"QQQ": 0.01})
    assert fake.calls == []
    assert report.proposal.exits == ("QQQ",)
    assert report.details["forced_exits"] == {"QQQ": "outside the pod universe"}
