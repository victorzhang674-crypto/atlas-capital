"""Stage 37 Task 7: the cost of one name's deep research, estimated from the Stage 24 ledger,
and the day's research budget (plan D5, R3). Units: USD."""

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta

import pytest
from structlog.testing import capture_logs

from atlas.core.config import AtlasConfig, LLMBudgets, LLMConfig, ScreeningCostConfig
from atlas.core.storage import Database, Lake
from atlas.llm.cost import CostLedger, UsageRecord
from atlas.portfolio.screening import CostEstimate, day_budget_usd, estimate_cost_per_name

T0 = datetime(2024, 5, 1, 13, 0, tzinfo=UTC)
NINE = ScreeningCostConfig().agents
CONFIG = ScreeningCostConfig()
_ids = iter(range(1_000_000))


@pytest.fixture(params=["memory", "duckdb"])
def ledger(request: pytest.FixtureRequest, tmp_lake: Lake) -> Iterator[CostLedger]:
    if request.param == "memory":
        yield CostLedger()
        return
    db = Database(tmp_lake)
    yield CostLedger(db)
    db.close()


def usage(
    run: str | None,
    agent: str,
    cost: float,
    *,
    minutes: int = 0,
    step: str = "round-1",
    attempt: int = 1,
    hit: bool = False,
    day: date | None = None,
    status: str = "ok",
) -> UsageRecord:
    ts = T0 + timedelta(minutes=minutes)
    return UsageRecord(
        call_id=f"call-{next(_ids)}",
        ts=ts,
        day=day or ts.date(),
        run_id=run,
        agent=agent,
        step=step,
        tier="deep" if agent == "research_director" else "quick",
        provider="fake",
        model="deepseek-flash",
        cost_usd=cost,
        latency_ms=1.0,
        cache_hit=hit,
        attempt=attempt,
        status=status,  # type: ignore[arg-type]
    )


def research_name(
    ledger: CostLedger, run: str, *, minutes: int, per_agent: float = 0.01, hit: bool = False
) -> None:
    """One name's deep research: one first call of each of the nine agents."""
    for n, agent in enumerate(NINE):
        cost = 0.0 if hit else per_agent
        ledger.record(usage(run, agent, cost, minutes=minutes + n, hit=hit))


def test_fixed_mode_uses_the_default_whatever_the_ledger() -> None:
    ledger = CostLedger()
    for n in range(10):
        research_name(ledger, "r1", minutes=n * 10, per_agent=1.0)
    est = estimate_cost_per_name(ledger, ScreeningCostConfig(mode="fixed"))
    assert est == CostEstimate(usd=0.06, names=0, source="fixed")


def test_no_ledger_or_too_few_names_gives_the_default(ledger: CostLedger) -> None:
    assert estimate_cost_per_name(None, CONFIG) == CostEstimate(usd=0.06, names=0, source="default")
    for n in range(4):  # min_names = 5
        research_name(ledger, "r1", minutes=n * 10)
    assert estimate_cost_per_name(ledger, CONFIG) == CostEstimate(
        usd=0.06, names=0, source="default"
    )


def test_the_ledger_mean_over_paid_director_first_calls_times_the_margin(
    ledger: CostLedger,
) -> None:
    for n in range(6):
        research_name(ledger, "r1", minutes=n * 10, per_agent=0.01)
    est = estimate_cost_per_name(ledger, CONFIG)
    assert est.source == "ledger"
    assert est.names == 6
    assert est.usd == pytest.approx(9 * 0.01 * 1.25)


def test_repair_calls_and_later_rounds_are_spend_but_not_names(ledger: CostLedger) -> None:
    for n in range(5):
        research_name(ledger, "r1", minutes=n * 10, per_agent=0.01)
    # a repair retry of the Director's first call and a second tool round: paid, not names
    ledger.record(usage("r1", "research_director", 0.05, minutes=60, attempt=2))
    ledger.record(usage("r1", "research_director", 0.05, minutes=61, step="round-2"))
    est = estimate_cost_per_name(ledger, CONFIG)
    assert est.names == 5
    assert est.usd == pytest.approx((5 * 9 * 0.01 + 0.10) / 5 * 1.25)


def test_an_attempt_lost_after_delivery_is_spend_but_not_a_name(ledger: CostLedger) -> None:
    # Phase 4 checkpoint Tier 3 (Codex A12): a Director first call that timed out after
    # delivery is charged at its bound (`no_answer`); its retry is the name's call.
    for n in range(5):
        research_name(ledger, "r1", minutes=n * 10, per_agent=0.01)
    ledger.record(usage("r1", "research_director", 0.04, minutes=60, status="no_answer"))
    est = estimate_cost_per_name(ledger, CONFIG)
    assert est.names == 5
    assert est.usd == pytest.approx((5 * 9 * 0.01 + 0.04) / 5 * 1.25)


def test_cache_hits_are_neither_names_nor_spend(ledger: CostLedger) -> None:
    for n in range(5):
        research_name(ledger, "r1", minutes=n * 10, per_agent=0.02)
    for n in range(5):
        research_name(ledger, "r1", minutes=100 + n * 10, hit=True)
    est = estimate_cost_per_name(ledger, CONFIG)
    assert est.names == 5
    assert est.usd == pytest.approx(9 * 0.02 * 1.25)


def test_the_macro_economist_and_other_agents_are_left_out(ledger: CostLedger) -> None:
    for n in range(5):
        research_name(ledger, "r1", minutes=n * 10, per_agent=0.01)
    ledger.record(usage("r1", "macro_economist", 0.50, minutes=70))
    ledger.record(usage("r1", "pm", 0.50, minutes=71))
    est = estimate_cost_per_name(ledger, CONFIG)
    assert est.usd == pytest.approx(9 * 0.01 * 1.25)


def test_runs_without_a_paid_director_first_call_are_left_out(ledger: CostLedger) -> None:
    for n in range(5):
        research_name(ledger, "r1", minutes=n * 10, per_agent=0.01)
    # a run that died before the Director: its analysts' spend is no name's research
    for agent in NINE[:-1]:
        ledger.record(usage("r2", agent, 1.0, minutes=500))
    # calls outside any run cannot be attributed
    research_name(ledger, None, minutes=600, per_agent=1.0)  # type: ignore[arg-type]
    est = estimate_cost_per_name(ledger, CONFIG)
    assert est.names == 5
    assert est.usd == pytest.approx(9 * 0.01 * 1.25)


def test_lookback_keeps_the_newest_whole_runs(ledger: CostLedger) -> None:
    config = ScreeningCostConfig(lookback_names=4, min_names=2)
    for n in range(3):  # old run: expensive
        research_name(ledger, "old", minutes=n * 10, per_agent=1.0)
    for n in range(2):  # middle run
        research_name(ledger, "mid", minutes=1000 + n * 10, per_agent=0.02)
    for n in range(2):  # newest run
        research_name(ledger, "new", minutes=2000 + n * 10, per_agent=0.01)
    est = estimate_cost_per_name(ledger, config)
    assert est.names == 4
    assert est.usd == pytest.approx((2 * 9 * 0.02 + 2 * 9 * 0.01) / 4 * 1.25)
    # one more name needed: the whole old run comes in
    est = estimate_cost_per_name(ledger, ScreeningCostConfig(lookback_names=5, min_names=2))
    assert est.names == 7


def test_the_margin_is_applied(ledger: CostLedger) -> None:
    for n in range(5):
        research_name(ledger, "r1", minutes=n * 10, per_agent=0.01)
    est = estimate_cost_per_name(ledger, ScreeningCostConfig(margin=2.0))
    assert est.usd == pytest.approx(9 * 0.01 * 2.0)


def test_a_free_ledger_never_gives_a_free_name(ledger: CostLedger) -> None:
    for n in range(5):
        research_name(ledger, "r1", minutes=n * 10, per_agent=0.0)
    assert estimate_cost_per_name(ledger, CONFIG).source == "default"


def test_the_day_budget_is_the_research_budget_without_a_ledger() -> None:
    assert day_budget_usd(AtlasConfig()) == 2.5


@pytest.mark.parametrize(
    ("daily", "per_run", "expected"), [(1.0, 25.0, 1.0), (5.0, 0.75, 0.75), (5.0, 25.0, 2.5)]
)
def test_the_day_budget_never_exceeds_the_llm_caps_even_without_a_ledger(
    daily: float, per_run: float, expected: float
) -> None:
    # Stage 37 audit A4: the gateway refuses spend past the caps, so a queue planned beyond
    # them would stop half-way through its research.
    config = AtlasConfig(llm=LLMConfig(budgets=LLMBudgets(daily_usd=daily, per_run_usd=per_run)))
    assert day_budget_usd(config) == pytest.approx(expected)


def test_the_day_budget_is_lowered_by_the_day_and_run_spend(ledger: CostLedger) -> None:
    config = AtlasConfig()  # daily 5.0, per run 25.0, research 2.5
    day = T0.date()
    ledger.record(usage("r1", "macro_economist", 3.0))
    assert day_budget_usd(config, ledger, billing_day=day) == pytest.approx(2.0)
    assert day_budget_usd(config, ledger, billing_day=day + timedelta(days=1)) == 2.5
    ledger.record(usage("r1", "macro_economist", 2.5))
    assert day_budget_usd(config, ledger, billing_day=day) == 0.0  # never negative
    small_run = config.model_copy(
        update={
            "llm": config.llm.model_copy(
                update={
                    "budgets": config.llm.budgets.model_copy(
                        update={"daily_usd": 100.0, "per_run_usd": 6.0}
                    )
                }
            )
        }
    )
    assert day_budget_usd(small_run, ledger, billing_day=day, run_id="r1") == pytest.approx(0.5)
    assert day_budget_usd(small_run, ledger, billing_day=day, run_id="r2") == 2.5


def test_a_ledger_needs_the_billing_day() -> None:
    with pytest.raises(ValueError, match="billing_day"):
        day_budget_usd(AtlasConfig(), CostLedger())


def test_runs_are_ordered_by_their_newest_call_whatever_the_write_order(
    ledger: CostLedger,
) -> None:
    # Stage 37 audit (mutation): calls finish out of order; the newest paid first call of a
    # run, not its last written one, places the run.
    config = ScreeningCostConfig(lookback_names=2, min_names=2)
    for n in range(2):
        research_name(ledger, "late", minutes=2000 + n * 10, per_agent=0.01)
    for n in range(2):
        research_name(ledger, "early", minutes=1000 + n * 10, per_agent=0.05)
    research_name(ledger, "late", minutes=5, per_agent=0.01)  # written last, stamped first
    est = estimate_cost_per_name(ledger, config)
    assert est.names == 3
    assert est.usd == pytest.approx(9 * 0.01 * 1.25)


def test_the_billing_day_message_is_whole() -> None:
    with pytest.raises(
        ValueError, match=r"^a ledger needs the UTC billing_day of the spend to subtract$"
    ):
        day_budget_usd(AtlasConfig(), CostLedger())


def test_a_zero_ledger_average_is_logged(ledger: CostLedger) -> None:
    for n in range(5):
        research_name(ledger, "r1", minutes=n * 10, per_agent=0.0)
    with capture_logs() as logs:
        estimate_cost_per_name(ledger, CONFIG)
    assert {"event": "screening.zero_cost_estimate", "names": 5, "log_level": "warning"} in logs
