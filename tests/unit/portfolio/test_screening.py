"""The screen's selection and rotation (Stage 37 acceptance): mandatory names are always
queued while the budget pays for them, the budget is never exceeded, and every holding is
researched at least every `review_cycle_days` sessions (plan D3, D4, D6, C1)."""

import json
import math
import random
from datetime import date
from itertools import pairwise
from pathlib import Path

import pandas as pd
import pytest
from screening_world import AS_OF as WORLD_DAY
from screening_world import STOCKS as WORLD_STOCKS
from screening_world import ScreeningWorld, build_screening_world
from structlog.testing import capture_logs
from ulid import ULID

from atlas.agents.thesis import ThesisRegistry
from atlas.core.audit import AuditLog
from atlas.core.calendar import TradingCalendar
from atlas.core.clock import SimClock
from atlas.core.config import ScreeningConfig
from atlas.core.errors import DataError
from atlas.core.run_context import run_context
from atlas.core.types import (
    Direction,
    InvestmentThesis,
    QueueReason,
    ResearchQueue,
    ReturnDistribution,
    ScreenSource,
)
from atlas.data.view import DataView
from atlas.portfolio.screening import (
    CostEstimate,
    capacity,
    merge_reasons,
    priority,
    rotation_quota,
    rotation_reasons,
    screen,
    select_queue,
    source_weights,
)
from atlas.quant.alpha import MultiFactorModel

DAY = date(2024, 5, 1)
CONFIG = ScreeningConfig()
OPTIONAL = (
    ScreenSource.ALPHA_EXTREME,
    ScreenSource.EARNINGS,
    ScreenSource.UNUSUAL_MOVE,
    ScreenSource.NEWS_SPIKE,
)
MANDATORY = (ScreenSource.THESIS_TRIGGER, ScreenSource.REVIEW_DUE, ScreenSource.ROTATION)


def why(source: ScreenSource, score: float = 1.0) -> QueueReason:
    return QueueReason(source=source, score=score)


def pick(
    candidates: dict[str, list[QueueReason]],
    *,
    cost: float = 0.1,
    budget: float = 10.0,
    config: ScreeningConfig = CONFIG,
) -> ResearchQueue:
    return select_queue(
        candidates, as_of=DAY, config=config, cost_per_name_usd=cost, budget_usd=budget
    )


# --- priority -------------------------------------------------------------------------------


def test_priority_is_the_weighted_sum_of_the_scores() -> None:
    weights = source_weights(CONFIG)
    reasons = [why(ScreenSource.ALPHA_EXTREME, 0.9), why(ScreenSource.EARNINGS, 0.5)]
    # default weights: alpha_extreme 1.0, earnings 1.0
    assert priority(reasons, weights) == pytest.approx(1.0 * 0.9 + 1.0 * 0.5)
    custom = CONFIG.model_copy(update={"weights": {**CONFIG.weights, "earnings": 2.5}})
    assert priority(reasons, source_weights(custom)) == pytest.approx(0.9 + 2.5 * 0.5)


def test_a_name_with_several_reasons_is_one_item_with_its_summed_priority() -> None:
    queue = pick(
        {
            "AAA": [why(ScreenSource.ALPHA_EXTREME, 0.8), why(ScreenSource.NEWS_SPIKE, 0.6)],
            "BBB": [why(ScreenSource.ALPHA_EXTREME, 1.0)],
        }
    )
    assert queue.symbols == ("AAA", "BBB")
    assert queue.items[0].priority == pytest.approx(0.8 + 0.75 * 0.6)
    assert queue.items[0].sources == (ScreenSource.ALPHA_EXTREME, ScreenSource.NEWS_SPIKE)


def test_merging_keeps_one_reason_per_source_the_strongest_in_source_order() -> None:
    merged = merge_reasons(
        [
            ("BBB", why(ScreenSource.NEWS_SPIKE, 0.2)),
            ("AAA", why(ScreenSource.EARNINGS, 0.3)),
            ("AAA", why(ScreenSource.THESIS_TRIGGER, 1.0)),
            ("AAA", why(ScreenSource.EARNINGS, 0.7)),
        ]
    )
    assert list(merged) == ["AAA", "BBB"]
    assert [(r.source, r.score) for r in merged["AAA"]] == [
        (ScreenSource.THESIS_TRIGGER, 1.0),
        (ScreenSource.EARNINGS, 0.7),
    ]


def test_ties_go_by_symbol() -> None:
    queue = pick({s: [why(ScreenSource.EARNINGS, 0.5)] for s in ("CCC", "AAA", "BBB")})
    assert queue.symbols == ("AAA", "BBB", "CCC")


# --- capacity -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("budget", "cost", "expected"),
    [
        (1.0, 0.1, 10),  # 10 x 0.1 is 1.0000000000000002 in floats: the slack keeps it
        (0.3, 0.1, 3),
        (0.29, 0.1, 2),
        (0.0, 0.1, 0),
        (0.05, 0.1, 0),
        (2.5, 0.075, 33),
        (-1.0, 0.1, 0),
    ],
)
def test_capacity_is_the_most_names_the_budget_pays_for(
    budget: float, cost: float, expected: int
) -> None:
    n = capacity(budget, cost)
    assert n == expected
    assert n * cost <= max(budget, 0.0) + 1e-9
    assert (n + 1) * cost > budget + 1e-9


@pytest.mark.parametrize("cost", [0.0, -0.1, math.inf, math.nan])
def test_capacity_refuses_a_cost_that_is_not_positive_and_finite(cost: float) -> None:
    with pytest.raises(ValueError, match="cost per name must be positive and finite"):
        capacity(1.0, cost)


# --- selection: the acceptance criteria -----------------------------------------------------


def _draw(rng: random.Random) -> tuple[dict[str, list[QueueReason]], float, float, ScreeningConfig]:
    names = [f"S{n:03d}" for n in range(rng.randint(0, 80))]
    candidates: dict[str, list[QueueReason]] = {}
    for name in names:
        k = rng.randint(1, 3)
        sources = (
            rng.sample(MANDATORY + OPTIONAL, k) if rng.random() < 0.3 else rng.sample(OPTIONAL, k)
        )
        candidates[name] = [why(s, round(rng.random(), 3)) for s in sources]
    cost = rng.choice([0.01, 0.05, 0.0625, 0.1, 0.3, 1.0, 7.0])
    budget = rng.choice([0.0, 0.05, 0.5, 1.0, 2.5, 5.0, 25.0, rng.uniform(0, 10)])
    config = CONFIG.model_copy(update={"max_names_per_day": rng.randint(0, 40)})
    return candidates, cost, budget, config


@pytest.mark.parametrize("seed", range(500))
def test_mandatory_names_are_always_queued_and_the_budget_is_never_exceeded(seed: int) -> None:
    rng = random.Random(seed)
    candidates, cost, budget, config = _draw(rng)
    queue = pick(candidates, cost=cost, budget=budget, config=config)
    mandatory = {s for s, rs in candidates.items() if any(r.source in MANDATORY for r in rs)}
    room = capacity(budget, cost)
    # the budget is never exceeded
    assert len(queue.items) * cost <= budget + 1e-9
    assert len(queue.items) <= room
    # every mandatory name is queued when the budget pays for them all ...
    if len(mandatory) <= room:
        assert mandatory <= set(queue.symbols)
        assert not queue.deferred
    # ... and otherwise the budget is filled with the highest-priority mandatory names only
    else:
        assert len(queue.items) == room
        assert all(i.mandatory for i in queue.items)
        assert {i.symbol for i in (*queue.items, *queue.deferred)} == mandatory
        lowest_queued = min((i.priority for i in queue.items), default=math.inf)
        assert all(d.priority <= lowest_queued for d in queue.deferred)
    # nothing is lost or invented
    assert set(queue.symbols) | {i.symbol for i in queue.deferred} <= set(candidates)
    # optional names fill up to max_names_per_day names in all, by priority
    optional = [i for i in queue.items if not i.mandatory]
    mandatory_queued = len(queue.items) - len(optional)
    assert len(optional) <= max(config.max_names_per_day - mandatory_queued, 0)
    if not queue.deferred:
        left_out = set(candidates) - mandatory - set(queue.symbols)
        expected = min(max(config.max_names_per_day - mandatory_queued, 0), room - mandatory_queued)
        assert len(optional) == min(expected, len(candidates) - len(mandatory))
        worst = min((i.priority for i in optional), default=math.inf)
        assert all(
            priority(candidates[s], source_weights(config)) <= worst + 1e-12 for s in left_out
        )


def test_mandatory_names_are_not_capped_by_max_names_per_day() -> None:
    config = CONFIG.model_copy(update={"max_names_per_day": 2})
    candidates = {f"M{n}": [why(ScreenSource.THESIS_TRIGGER)] for n in range(5)}
    candidates |= {f"O{n}": [why(ScreenSource.ALPHA_EXTREME)] for n in range(5)}
    queue = pick(candidates, config=config)
    assert queue.symbols == ("M0", "M1", "M2", "M3", "M4")


def test_mandatory_names_come_before_any_optional_name_whatever_the_priority() -> None:
    queue = pick(
        {
            "OPT": [why(s) for s in OPTIONAL],  # priority 3.75
            "ROT": [why(ScreenSource.ROTATION, 0.1)],  # priority 0.15
        }
    )
    assert queue.symbols == ("ROT", "OPT")
    assert [i.mandatory for i in queue.items] == [True, False]


def test_over_budget_mandatory_names_are_deferred_lowest_priority_first() -> None:
    candidates = {
        "TRG": [why(ScreenSource.THESIS_TRIGGER)],  # 3.0
        "DUE": [why(ScreenSource.REVIEW_DUE)],  # 2.0
        "ROT": [why(ScreenSource.ROTATION, 0.5)],  # 0.75
        "OPT": [why(ScreenSource.ALPHA_EXTREME)],
    }
    queue = pick(candidates, cost=0.1, budget=0.2)
    assert queue.symbols == ("TRG", "DUE")
    assert [i.symbol for i in queue.deferred] == ["ROT"]
    assert queue.estimated_cost_usd == pytest.approx(0.2)


def test_a_budget_below_one_name_queues_nothing_and_defers_every_mandatory_name() -> None:
    queue = pick(
        {"TRG": [why(ScreenSource.THESIS_TRIGGER)], "OPT": [why(ScreenSource.EARNINGS)]},
        cost=0.1,
        budget=0.09,
    )
    assert queue.items == ()
    assert [i.symbol for i in queue.deferred] == ["TRG"]


def test_optional_names_stop_at_the_budget_before_max_names() -> None:
    candidates = {f"O{n:02d}": [why(ScreenSource.EARNINGS, 1 - n / 100)] for n in range(30)}
    queue = pick(candidates, cost=0.1, budget=1.0)
    assert queue.symbols == tuple(f"O{n:02d}" for n in range(10))


def test_the_queue_records_max_names_per_day_and_caps_the_optional_names_by_it() -> None:
    config = CONFIG.model_copy(update={"max_names_per_day": 3})
    candidates = {"TRG": [why(ScreenSource.THESIS_TRIGGER)]}
    candidates |= {f"O{n}": [why(ScreenSource.EARNINGS, 1 - n / 10)] for n in range(5)}
    queue = pick(candidates, config=config)
    assert queue.max_names == 3
    assert queue.symbols == ("TRG", "O0", "O1")


def test_nothing_optional_is_queued_while_a_mandatory_name_is_deferred() -> None:
    candidates = {f"M{n}": [why(ScreenSource.REVIEW_DUE)] for n in range(3)}
    candidates |= {"OPT": [why(s) for s in OPTIONAL]}
    queue = pick(candidates, cost=0.1, budget=0.25)
    assert queue.symbols == ("M0", "M1")
    assert [i.symbol for i in queue.deferred] == ["M2"]


def test_weights_by_source_cover_every_source() -> None:
    weights = source_weights(CONFIG)
    assert set(weights) == set(ScreenSource)
    assert weights[ScreenSource.NEWS_SPIKE] == 0.75
    assert all(isinstance(w, float) for w in weights.values())


def test_the_mandatory_set_comes_from_the_config() -> None:
    config = CONFIG.model_copy(update={"mandatory": ("thesis_trigger",)})
    queue = pick(
        {"ROT": [why(ScreenSource.ROTATION)], "TRG": [why(ScreenSource.THESIS_TRIGGER)]},
        config=config,
    )
    assert [(i.symbol, i.mandatory) for i in queue.items] == [("TRG", True), ("ROT", False)]


def test_skipped_sources_are_kept_in_source_order_once() -> None:
    queue = select_queue(
        {},
        as_of=DAY,
        config=CONFIG,
        cost_per_name_usd=0.1,
        budget_usd=1.0,
        skipped_sources=(
            ScreenSource.NEWS_SPIKE,
            ScreenSource.UNUSUAL_MOVE,
            ScreenSource.EARNINGS,
            ScreenSource.NEWS_SPIKE,
        ),
    )
    # source order, not alphabetical (news_spike < unusual_move)
    assert queue.skipped_sources == (
        ScreenSource.EARNINGS,
        ScreenSource.UNUSUAL_MOVE,
        ScreenSource.NEWS_SPIKE,
    )
    assert queue.max_names == CONFIG.max_names_per_day


# --- rotation -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("holdings", "cycle", "q", "k"),
    [
        (0, 20, 0, 0),
        (1, 20, 1, 1),
        (5, 20, 1, 5),
        (19, 20, 1, 19),
        (20, 20, 1, 20),
        (21, 20, 2, 11),
        (40, 20, 2, 20),
        (100, 20, 5, 20),
        (7, 1, 7, 1),
        (7, 5, 2, 4),
    ],
)
def test_rotation_quota(holdings: int, cycle: int, q: int, k: int) -> None:
    assert rotation_quota(holdings, cycle) == (q, k)
    if holdings:
        assert q * cycle >= holdings
        assert k <= cycle


@pytest.mark.parametrize(("holdings", "cycle"), [(-1, 20), (5, 0)])
def test_rotation_quota_refuses_bad_input(holdings: int, cycle: int) -> None:
    with pytest.raises(ValueError, match="need holdings >= 0 and cycle >= 1"):
        rotation_quota(holdings, cycle)


def test_rotation_picks_the_stalest_eligible_holdings_never_researched_first() -> None:
    # H = 4, C = 20: q = 1, k = 4, eligible from age 16
    reasons = rotation_reasons({"AAA": 17, "BBB": None, "CCC": 19, "DDD": 3}, 20)
    assert list(reasons) == ["BBB"]
    assert reasons["BBB"].score == 1.0
    assert reasons["BBB"].detail == "never researched"


def test_rotation_also_picks_every_overdue_holding() -> None:
    reasons = rotation_reasons({"AAA": 25, "BBB": 20, "CCC": 19, "DDD": 3}, 20)
    assert sorted(reasons) == ["AAA", "BBB"]
    assert reasons["AAA"].score == 1.0
    assert reasons["AAA"].detail == "last researched 25 sessions ago (cycle 20)"


def test_rotation_breaks_age_ties_by_symbol_and_skips_young_holdings() -> None:
    assert list(rotation_reasons({"BBB": 18, "AAA": 18, "CCC": 2}, 20)) == ["AAA"]
    assert rotation_reasons({"AAA": 10, "BBB": 12}, 20) == {}  # eligible from age 18


def test_rotation_never_picks_a_holding_researched_today() -> None:
    # H = 20, C = 20: q = 1, k = 20, so the floor is max(1, 0) = 1
    ages: dict[str, int | None] = {f"H{n:02d}": 0 for n in range(20)}
    assert rotation_reasons(ages, 20) == {}
    ages["H05"] = 1
    assert list(rotation_reasons(ages, 20)) == ["H05"]


def test_the_rotation_score_is_the_share_of_the_cycle_elapsed() -> None:
    # H = 5, C = 20: q = 1, k = 5, eligible from age 15
    ages: dict[str, int | None] = {"AAA": 15, "BBB": 1, "CCC": 1, "DDD": 1, "EEE": 1}
    assert list(rotation_reasons(ages, 20)) == ["AAA"]
    assert rotation_reasons(ages, 20)["AAA"].score == pytest.approx(0.75)
    assert rotation_reasons({"AAA": 14, "BBB": 1, "CCC": 1, "DDD": 1, "EEE": 1}, 20) == {}


def _simulate(
    *,
    holdings: list[str],
    cycle: int,
    days: int,
    seed: int,
    budget_names: int,
    joins: dict[int, str] | None = None,
    trigger_rate: float = 0.02,
) -> tuple[dict[str, list[int]], list[ResearchQueue]]:
    """`days` sessions of screens: holdings get rotation (and random trigger) reasons, 40
    optional names a day get reasons of higher priority than any rotation, and the queued
    names are researched. Returns each holding's research days and the queues."""
    rng = random.Random(seed)
    config = CONFIG.model_copy(update={"review_cycle_days": cycle, "max_names_per_day": 25})
    held = list(holdings)
    # a steady book: the holdings were last researched 1 to `cycle` sessions before day 0
    last: dict[str, int | None] = {h: -1 - (n % cycle) for n, h in enumerate(held)}
    researched: dict[str, list[int]] = {h: [-1 - (n % cycle)] for n, h in enumerate(held)}
    queues = []
    for day in range(days):
        if joins and day in joins:
            held.append(joins[day])
            last[joins[day]] = None
            researched[joins[day]] = []
        ages = {h: None if last[h] is None else day - last[h] for h in held}
        found = list(rotation_reasons(ages, cycle).items())
        found += [
            (h, why(ScreenSource.THESIS_TRIGGER)) for h in held if rng.random() < trigger_rate
        ]
        found += [
            (f"X{day:03d}{n:02d}", why(s, 1.0)) for n in range(40) for s in rng.sample(OPTIONAL, 3)
        ]
        queue = select_queue(
            merge_reasons(found),
            as_of=DAY,
            config=config,
            cost_per_name_usd=0.05,
            budget_usd=0.05 * budget_names,
        )
        queues.append(queue)
        for symbol in queue.symbols:
            if symbol in last:
                last[symbol] = day
                researched[symbol].append(day)
    return researched, queues


def pairwise_(values: list[int]) -> list[tuple[int, int]]:
    return list(pairwise(values))


@pytest.mark.parametrize(
    ("n_holdings", "cycle", "seed"),
    [
        (1, 20, 0),
        (5, 20, 1),
        (19, 20, 2),
        (20, 20, 3),
        (21, 20, 4),
        (40, 20, 5),
        (100, 20, 6),
        (37, 7, 7),
        (12, 1, 8),
    ],
)
def test_every_holding_is_researched_at_least_every_cycle(
    n_holdings: int, cycle: int, seed: int
) -> None:
    holdings = [f"H{n:03d}" for n in range(n_holdings)]
    q, _ = rotation_quota(n_holdings, cycle)
    days = 250
    # the budget pays for every mandatory name of a day: the rotation quota and the triggers
    researched, queues = _simulate(
        holdings=holdings, cycle=cycle, days=days, seed=seed, budget_names=q + n_holdings // 2 + 5
    )
    assert all(not queue.deferred for queue in queues)
    for h in holdings:
        # researched at most `cycle` sessions apart, and never more than `cycle` - 1 sessions
        # old at the end
        gaps = [b - a for a, b in pairwise_(researched[h])]
        assert max(gaps) <= cycle, (h, researched[h])
        assert days - 1 - researched[h][-1] < cycle
    # and the optional names still get the rest of every queue: rotation does not crowd them
    for queue in queues:
        mandatory = sum(i.mandatory for i in queue.items)
        optional = len(queue.items) - mandatory
        assert optional == min(25, q + n_holdings // 2 + 5) - mandatory


def test_the_rotation_spreads_the_load_instead_of_bunching_it() -> None:
    holdings = [f"H{n:03d}" for n in range(60)]
    _, queues = _simulate(
        holdings=holdings, cycle=20, days=120, seed=11, budget_names=40, trigger_rate=0
    )
    per_day = [sum(i.symbol.startswith("H") for i in q.items) for q in queues[40:]]
    # q = 3 a day in steady state (60 / 20), never a burst of every holding at once
    assert max(per_day) <= 3
    assert sum(per_day) / len(per_day) == pytest.approx(3.0, abs=0.5)


def test_a_holding_added_later_is_researched_at_once_and_then_every_cycle() -> None:
    holdings = [f"H{n:03d}" for n in range(30)]
    researched, _ = _simulate(
        holdings=holdings, cycle=20, days=200, seed=12, budget_names=30, joins={77: "NEW"}
    )
    assert researched["NEW"][0] == 77  # never researched: mandatory at once
    gaps = [b - a for a, b in pairwise_(researched["NEW"])]
    assert max(gaps) <= 20


def test_a_budget_too_small_for_the_rotation_defers_names_and_says_so() -> None:
    holdings = [f"H{n:03d}" for n in range(60)]  # q = 3 a day
    researched, queues = _simulate(
        holdings=holdings, cycle=20, days=60, seed=13, budget_names=2, trigger_rate=0
    )
    assert any(queue.deferred for queue in queues)
    assert all(len(queue.items) <= 2 for queue in queues)
    # the deferred names are not hidden: they are the queue's own record (holdings due by
    # rotation), and the shortfall shows as holdings left unresearched for more than a cycle
    assert {i.symbol for q in queues for i in q.deferred} <= set(holdings)
    assert all(ScreenSource.ROTATION in i.sources for q in queues for i in (*q.items, *q.deferred))
    waits = [b - a for h in holdings for a, b in pairwise_([*researched[h], 60])]
    assert max(waits) > 20


# --- the screen end to end (Task 9) ---------------------------------------------------------


@pytest.fixture(scope="module")
def world(tmp_path_factory: pytest.TempPathFactory) -> ScreeningWorld:
    return build_screening_world(tmp_path_factory.mktemp("screen-e2e"))


def _thesis(ticker: str, as_of: date) -> InvestmentThesis:
    return InvestmentThesis(
        id=f"th_{ULID.from_bytes(int.from_bytes(ticker.encode(), 'big').to_bytes(16, 'big'))}",
        ticker=ticker,
        as_of=as_of,
        direction=Direction.LONG,
        exp_return=ReturnDistribution(p10=-0.05, p50=0.03, p90=0.10),
        horizon_days=60,
        conviction=0.5,
        kill_criteria=("price_below(10)",),
        evidence=("rpt:a", "rpt:b", "rpt:c"),
    )


def _registry() -> ThesisRegistry:
    """S01: a trigger fired yesterday; S07: researched today (a resumed run); S10: researched
    3 sessions ago, nothing due; S02 (held, no thesis): never researched."""
    cal = TradingCalendar()
    reg = ThesisRegistry(clock=SimClock(WORLD_DAY))
    old = cal.offset(WORLD_DAY, -8)
    for t, d in (("S01", old), ("S07", WORLD_DAY), ("S10", cal.offset(WORLD_DAY, -3))):
        reg.publish(_thesis(t, d), entry_price=100, entry_day=d, review_due=None, run_id="r")
    first = reg.current("S01")
    assert first is not None
    yesterday = cal.offset(WORLD_DAY, -1)
    reg.set_review(first.thesis.id, due=yesterday, reason="earnings", day=yesterday)
    return reg


def _alpha() -> pd.DataFrame:
    """Scores rising with the symbol: S00-S02 at the bottom, S27-S29 at the top."""
    names = list(WORLD_STOCKS)
    return pd.DataFrame(
        {"score": [float(k) for k in range(30)], "exp_return_ann": 0.0, "confidence": 0.5},
        index=pd.Index(names, name="symbol"),
    )


HELD = ("S01", "S02", "S07", "S10")
FIXED = CostEstimate(usd=0.06, names=0, source="fixed")


def _screen(world: ScreeningWorld, **kw: object) -> ResearchQueue:
    args: dict[str, object] = {
        "registry": _registry(),
        "holdings": HELD,
        "cost": FIXED,
        "budget_usd": 2.5,
        "alpha": _alpha(),
    }
    args.update(kw)
    return screen(world.view(), **args)  # type: ignore[arg-type]


def test_the_screen_finds_each_source_on_the_world(world: ScreeningWorld) -> None:
    queue = _screen(world)
    by = {i.symbol: set(i.sources) for i in queue.items}
    assert by["S01"] == {ScreenSource.THESIS_TRIGGER, ScreenSource.ALPHA_EXTREME}
    assert by["S02"] == {ScreenSource.ROTATION, ScreenSource.ALPHA_EXTREME}
    assert by["S00"] == by["S27"] == by["S28"] == by["S29"] == {ScreenSource.ALPHA_EXTREME}
    assert by["S03"] == by["S04"] == by["S09"] == {ScreenSource.EARNINGS}
    assert by["S08"] == {ScreenSource.UNUSUAL_MOVE}
    assert by["S11"] == {ScreenSource.NEWS_SPIKE}
    assert "S07" not in by  # its unusual move is ignored: researched today already
    assert "S10" not in by  # held, researched 3 sessions ago, nothing due
    assert set(by) == {"S00", "S01", "S02", "S03", "S04", "S08", "S09", "S11", "S27", "S28", "S29"}
    assert [i.symbol for i in queue.items if i.mandatory] == ["S01", "S02"]
    assert queue.deferred == ()
    assert queue.skipped_sources == ()
    assert queue.cost_per_name_usd == 0.06 and queue.budget_usd == 2.5
    assert queue.max_names == 25


def test_the_screen_is_deterministic(world: ScreeningWorld) -> None:
    assert _screen(world) == _screen(world)


def test_the_screen_records_one_audit_event(world: ScreeningWorld, tmp_path: Path) -> None:
    log = AuditLog(tmp_path / "audit.jsonl")
    with run_context(mode="backtest", as_of=WORLD_DAY):
        queue = _screen(world, audit=log)
    lines = (tmp_path / "audit.jsonl").read_text().splitlines()
    assert len(lines) == 1
    event = json.loads(lines[0])
    assert event["event_type"] == "SCREENING"
    assert event["actor"] == "screener"
    payload = event["payload"]
    assert ResearchQueue.model_validate(payload["queue"]) == queue
    assert payload["cost"] == {"usd": 0.06, "names": 0, "source": "fixed"}
    assert payload["researched_today"] == ["S07"]
    assert payload["sources"]["alpha_extreme"] == 6
    assert payload["sources"]["news_spike"] == 1
    assert payload["candidates"] == 11
    assert AuditLog.verify_chain(tmp_path / "audit.jsonl")


def test_a_tight_budget_defers_mandatory_names_and_says_so(world: ScreeningWorld) -> None:
    queue = _screen(world, budget_usd=0.07)  # one name
    assert queue.symbols == ("S01",)
    assert [i.symbol for i in queue.deferred] == ["S02"]


def test_a_source_without_data_is_skipped_and_the_mandatory_names_are_kept(
    world: ScreeningWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_news(self: DataView, symbols: object, days: int) -> pd.DataFrame:
        raise DataError("news is empty: run ingest_news first")

    monkeypatch.setattr(DataView, "news_volume", no_news)
    queue = _screen(world)
    assert queue.skipped_sources == (ScreenSource.NEWS_SPIKE,)
    assert {"S01", "S02"} <= set(queue.symbols)
    assert "S11" not in queue.symbols


def test_an_error_that_is_not_missing_data_is_raised(world: ScreeningWorld) -> None:
    with pytest.raises(ValueError, match="alpha frame"):
        _screen(world, alpha=_alpha().rename_axis("ticker"))


def test_the_default_alpha_is_the_multifactor_model(
    world: ScreeningWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[date] = []

    def predict(self: MultiFactorModel, view: DataView) -> pd.DataFrame:
        calls.append(view.day)
        return _alpha()

    monkeypatch.setattr(MultiFactorModel, "predict", predict)
    queue = _screen(world, alpha=None)
    assert calls == [WORLD_DAY]
    assert ScreenSource.ALPHA_EXTREME in {s for i in queue.items for s in i.sources}


def test_an_alpha_model_is_run_on_the_view(world: ScreeningWorld) -> None:
    class Model:
        name = "fixed"
        horizon = 21

        def predict(self, view: DataView) -> pd.DataFrame:
            return _alpha().iloc[::-1].sort_index()

    assert _screen(world, alpha=Model()) == _screen(world)


def test_without_holdings_nothing_is_mandatory(world: ScreeningWorld) -> None:
    queue = _screen(world, holdings=())
    assert not any(i.mandatory for i in queue.items)
    assert "S01" in queue.symbols  # still an alpha extreme
    # S07 is not held now, but its thesis was published today: researched already (plan D4;
    # this line asserted the opposite until audit A1)
    assert "S07" not in queue.symbols
    assert "S08" in queue.symbols  # an unusual move, not held, not researched: queued


def test_the_dirty_lake_gives_the_same_queue(world: ScreeningWorld) -> None:
    clean = _screen(world)
    dirty = screen(
        world.view("dirty"),
        registry=_registry(),
        holdings=HELD,
        cost=FIXED,
        budget_usd=2.5,
        alpha=_alpha(),
    )
    assert dirty == clean


# --- audit (Stage 37 Task 13) -----------------------------------------------------------------


def test_a_name_not_held_but_researched_today_is_not_queued_again(
    world: ScreeningWorld, tmp_path: Path
) -> None:
    # Audit A1: a resumed run found only the holdings it had researched; an alpha extreme it
    # had researched before stopping was queued (and paid for) a second time.
    reg = _registry()
    cal = TradingCalendar()
    reg.publish(
        _thesis("S27", WORLD_DAY), entry_price=100, entry_day=WORLD_DAY, review_due=None, run_id="r"
    )
    old = cal.offset(WORLD_DAY, -5)
    reg.publish(_thesis("S28", old), entry_price=100, entry_day=old, review_due=None, run_id="r")
    log = AuditLog(tmp_path / "audit.jsonl")
    with run_context(mode="backtest", as_of=WORLD_DAY):
        queue = _screen(world, registry=reg, audit=log)
    assert "S27" not in queue.symbols
    assert "S28" in queue.symbols  # researched days ago: still an alpha extreme today
    payload = json.loads((tmp_path / "audit.jsonl").read_text())["payload"]
    assert payload["researched_today"] == ["S07", "S27"]
    assert payload["candidates"] == 10


def test_an_unavailable_universe_is_recorded_and_the_holdings_are_still_screened(
    world: ScreeningWorld, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Audit A2: the fallback to the holdings alone was only in a log line.
    log = AuditLog(tmp_path / "audit.jsonl")
    with run_context(mode="backtest", as_of=WORLD_DAY):
        _screen(world, audit=log)
    payload = json.loads((tmp_path / "audit.jsonl").read_text())["payload"]
    members = world.view().universe("sp500")
    assert payload["universe"] == {
        "name": "sp500",
        "names": len(set(members) | set(HELD)),
        "error": None,
    }

    def no_universe(self: DataView, name: str = "sp500") -> list[str]:
        raise DataError("index_membership is empty: run sync first")

    monkeypatch.setattr(DataView, "universe", no_universe)
    log = AuditLog(tmp_path / "audit2.jsonl")
    with run_context(mode="backtest", as_of=WORLD_DAY):
        queue = _screen(world, audit=log)
    payload = json.loads((tmp_path / "audit2.jsonl").read_text())["payload"]
    assert payload["universe"] == {
        "name": "sp500",
        "names": len(HELD),
        "error": "index_membership is empty: run sync first",
    }
    assert {"S01", "S02"} <= set(queue.symbols)  # the mandatory names are kept
    assert "S08" not in queue.symbols  # its move is outside the holdings screened


# --- audit (Stage 37 Task 13: mutation survivors) ---------------------------------------------


def test_the_audit_event_counts_every_source(world: ScreeningWorld, tmp_path: Path) -> None:
    log = AuditLog(tmp_path / "audit.jsonl")
    with run_context(mode="backtest", as_of=WORLD_DAY):
        _screen(world, audit=log)
    payload = json.loads((tmp_path / "audit.jsonl").read_text())["payload"]
    # counted before the names researched today are dropped (S07's move is in unusual_move)
    assert payload["sources"] == {
        "thesis_trigger": 1,
        "rotation": 1,
        "alpha_extreme": 6,
        "earnings": 3,
        "unusual_move": 2,
        "news_spike": 1,
    }


def test_the_screen_logs_its_counts_and_its_warnings(
    world: ScreeningWorld, monkeypatch: pytest.MonkeyPatch
) -> None:
    with capture_logs() as logs:
        _screen(world, budget_usd=0.07)  # one name: S02 deferred
    queued = next(e for e in logs if e["event"] == "screening.queue")
    assert {k: v for k, v in queued.items() if k != "sources"} == {
        "event": "screening.queue",
        "log_level": "info",
        "day": WORLD_DAY.isoformat(),
        "queued": 1,
        "mandatory": 1,
        "deferred": 1,
        "candidates": 11,
        "skipped": [],
        "cost_per_name_usd": 0.06,
        "budget_usd": 0.07,
    }
    assert queued["sources"]["alpha_extreme"] == 6
    assert {
        "event": "screening.mandatory_deferred",
        "log_level": "warning",
        "day": WORLD_DAY.isoformat(),
        "deferred": ["S02"],
    } in logs

    def no_news(self: DataView, symbols: object, days: int) -> pd.DataFrame:
        raise DataError("news is empty")

    def no_universe(self: DataView, name: str = "sp500") -> list[str]:
        raise DataError("index_membership is empty")

    monkeypatch.setattr(DataView, "news_volume", no_news)
    monkeypatch.setattr(DataView, "universe", no_universe)
    with capture_logs() as logs:
        _screen(world)
    assert {
        "event": "screening.source_skipped",
        "log_level": "warning",
        "source": "news_spike",
        "error": "news is empty",
    } in logs
    assert {
        "event": "screening.universe_unavailable",
        "log_level": "warning",
        "universe": "sp500",
        "error": "index_membership is empty",
    } in logs
    assert not any(e["event"] == "screening.mandatory_deferred" for e in logs)


def test_an_alpha_model_is_given_the_screen_s_view(world: ScreeningWorld) -> None:
    seen: list[DataView] = []

    class Model:
        name = "spy"
        horizon = 21

        def predict(self, view: DataView) -> pd.DataFrame:
            seen.append(view)
            return _alpha()

    view = world.view()
    screen(view, registry=_registry(), holdings=HELD, cost=FIXED, budget_usd=2.5, alpha=Model())
    assert len(seen) == 1 and seen[0] is view


def test_merge_keeps_the_first_of_two_equal_scores() -> None:
    first = QueueReason(source=ScreenSource.EARNINGS, score=0.5, detail="first")
    second = QueueReason(source=ScreenSource.EARNINGS, score=0.5, detail="second")
    assert merge_reasons([("AAA", first), ("AAA", second)]) == {"AAA": (first,)}


def test_the_audit_event_counts_several_names_of_one_holding_source(
    world: ScreeningWorld, tmp_path: Path
) -> None:
    log = AuditLog(tmp_path / "audit.jsonl")
    with run_context(mode="backtest", as_of=WORLD_DAY):
        _screen(world, holdings=(*HELD, "S05"), audit=log)  # S05: held, never researched
    payload = json.loads((tmp_path / "audit.jsonl").read_text())["payload"]
    assert payload["sources"]["rotation"] == 2
    assert payload["sources"]["thesis_trigger"] == 1
