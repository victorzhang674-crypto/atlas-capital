"""Stage 37 Task 10: the screen on the main lake (read only), five decision days.

Holdings: 30 fixed large caps, as a steady book: each has a thesis researched 1 to 20 sessions
before the day (staggered), and the in-memory registry adds one trigger (a `review` row the day
before), one finished thesis (INVALIDATED), one review due, and one name researched on the day
itself (a resumed run). Alpha: the Stage 22 multi-factor model. Cost: fixed 0.06 USD (the
default), plus what the ledger mode would give from the main lake's `llm_usage` (read only).

Run: ATLAS__DATA__LAKE_PATH=~/Projects/atlas-capital/data uv run python <this file>
"""

import os
import time
from collections import Counter
from datetime import date
from pathlib import Path

import duckdb
from ulid import ULID

from atlas.agents.thesis import ThesisRegistry
from atlas.core.calendar import TradingCalendar
from atlas.core.clock import SimClock
from atlas.core.config import load_config
from atlas.core.storage import Lake
from atlas.core.types import Direction, InvestmentThesis, ReturnDistribution, ThesisStatus
from atlas.data.view import DataView
from atlas.llm.cost import CostLedger, UsageRecord
from atlas.portfolio import CostEstimate, estimate_cost_per_name, screen

MAIN_LAKE = Path(os.environ["ATLAS__DATA__LAKE_PATH"]).expanduser()
DAYS = (
    date(2024, 5, 1),  # earnings season
    date(2024, 8, 6),  # the day after the 2024-08-05 volatility shock
    date(2023, 3, 14),  # regional-bank stress
    date(2022, 6, 14),  # bear market
    date(2021, 11, 2),
)
HOLDINGS = (
    "AAPL", "MSFT", "AMZN", "GOOGL", "META", "NVDA", "JPM", "XOM", "JNJ", "PG",
    "V", "MA", "HD", "UNH", "KO", "PEP", "CVX", "MRK", "ABBV", "COST",
    "WMT", "BAC", "DIS", "CSCO", "ORCL", "INTC", "NKE", "MCD", "CAT", "HON",
)  # fmt: skip
CAL = TradingCalendar()


def thesis_id(ticker: str, n: int) -> str:
    seed = int.from_bytes(ticker.encode(), "big") * 1000 + n
    return f"th_{ULID.from_bytes(seed.to_bytes(16, 'big'))}"


def thesis(ticker: str, as_of: date, n: int = 0) -> InvestmentThesis:
    return InvestmentThesis(
        id=thesis_id(ticker, n),
        ticker=ticker,
        as_of=as_of,
        direction=Direction.LONG,
        exp_return=ReturnDistribution(p10=-0.05, p50=0.03, p90=0.10),
        horizon_days=60,
        conviction=0.5,
        kill_criteria=("drawdown_from_entry(0.15)",),
        evidence=("rpt:a", "rpt:b", "rpt:c"),
    )


def book(day: date) -> ThesisRegistry:
    reg = ThesisRegistry(clock=SimClock(day))
    for n, t in enumerate(HOLDINGS):
        if t == "XOM":
            when = day  # researched today: a resumed run
        else:
            when = CAL.offset(day, -(n % 20 + 1))
        due = CAL.offset(day, -1) if t == "JPM" else CAL.offset(day, 40)
        reg.publish(thesis(t, when), entry_price=100.0, entry_day=when, review_due=due, run_id="r")
    yesterday = CAL.offset(day, -1)
    aapl = reg.current("AAPL")
    msft = reg.current("MSFT")
    assert aapl is not None and msft is not None
    reg.set_review(aapl.thesis.id, due=yesterday, reason="move_2sigma", day=yesterday)
    reg.transition(msft.thesis.id, ThesisStatus.INVALIDATED, day=yesterday, reason="kill")
    return reg


def ledger_from_main_lake() -> CostLedger | None:
    ledger = CostLedger()
    con = duckdb.connect(str(MAIN_LAKE / "atlas.duckdb"), read_only=True)
    try:
        tables = {r[0] for r in con.execute("SELECT table_name FROM duckdb_tables()").fetchall()}
        print(f"main-lake database tables: {sorted(tables)}")
        if "llm_usage" not in tables:
            print("no llm_usage table in the main lake: the ledger mode falls back to the default")
            return None
        frame = con.execute("SELECT * FROM llm_usage ORDER BY rowid").df()
    finally:
        con.close()
    rows = frame.astype(object).where(frame.notna(), None).to_dict(orient="records")
    for row in rows:
        ledger.record(UsageRecord.model_validate(row))
    return ledger


def main() -> None:
    config = load_config("dev")
    lake = Lake(MAIN_LAKE)
    ledger = ledger_from_main_lake()
    from_ledger = estimate_cost_per_name(ledger, config.portfolio.screening.cost)
    rows = 0 if ledger is None else len(ledger.records())
    print(f"ledger rows: {rows}; ledger-mode estimate: {from_ledger}")
    cost = CostEstimate(usd=0.06, names=0, source="fixed")
    for day in DAYS:
        t0 = time.perf_counter()
        view = DataView(lake, day, config)
        queue = screen(
            view, registry=book(day), holdings=HOLDINGS, cost=cost, budget_usd=2.5
        )
        took = time.perf_counter() - t0
        reasons = Counter(s.value for i in queue.items for s in i.sources)
        print(f"\n=== {day} ({took:.1f} s): {len(queue.items)} queued, "
              f"{sum(i.mandatory for i in queue.items)} mandatory, {len(queue.deferred)} deferred, "
              f"cost USD {queue.estimated_cost_usd:.2f} of {queue.budget_usd}, "
              f"skipped {[s.value for s in queue.skipped_sources]}")  # fmt: skip
        print(f"reasons among queued names: {dict(sorted(reasons.items()))}")
        for item in queue.items:
            why = "; ".join(f"{r.source.value} {r.score:.2f} ({r.detail})" for r in item.reasons)
            flag = "M" if item.mandatory else " "
            print(f"  {flag} {item.symbol:<6} {item.priority:5.2f}  {why}")
        assert all(item.reasons for item in queue.items)
        assert "XOM" not in queue.symbols
        assert {"AAPL", "MSFT", "JPM"} <= set(queue.symbols)


if __name__ == "__main__":
    main()
