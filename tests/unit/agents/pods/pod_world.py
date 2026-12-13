"""A small lake for the Stage 38 pod tests: chosen equities with their sectors, S&P 500 members
since 2010 (liquid, 300 sessions of prices), and helpers to build theses and registries.

The pod reads its universe (`DataView.universe`) and the sectors (`DataView.sector`) through a
real `DataView`, so the tests go through the same point-in-time path as a live run."""

import sys
from collections.abc import Collection, Mapping
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pandas as pd
from ulid import ULID

_DATA = str(Path(__file__).resolve().parents[2] / "data")
if _DATA not in sys.path:
    sys.path.append(_DATA)

from view_helpers import CAL, make_bars, sessions_ending, walk  # noqa: E402

from atlas.agents.thesis.registry import ThesisRegistry  # noqa: E402
from atlas.core.storage import DEFAULT_REGISTRY, Lake  # noqa: E402
from atlas.core.types import (  # noqa: E402
    Direction,
    InvestmentThesis,
    ReturnDistribution,
    ThesisStatus,
)
from atlas.data.view import DataView  # noqa: E402

DAY = date(2024, 5, 1)
"""The decision day of the pod tests (the recorded Stage 36 theses' day; a Wednesday)."""

SECTORS: Mapping[str, str] = {
    "AAPL": "Information Technology",
    "MSFT": "Information Technology",
    "NVDA": "Information Technology",
    "JPM": "Financials",
    "BAC": "Financials",
    "XOM": "Energy",
    "CVX": "Energy",
    "PFE": "Health Care",
}
"""The equities of the default pod world and their GICS sectors."""

OUTSIDER = "ZZZ"
"""An equity with prices and a sector that is not an S&P 500 member."""

T0 = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)


class FixedClock:
    """A wall clock that never moves (registry rows' `created_at`)."""

    def now(self) -> datetime:
        return T0

    def today(self) -> date:
        return T0.date()


def build_pod_world(
    root: Path,
    sectors: Mapping[str, str] = SECTORS,
    *,
    day: date = DAY,
    outsiders: Collection[str] = (OUTSIDER,),
) -> Lake:
    """A lake under `root`: every symbol of `sectors` and `outsiders` with 300 liquid sessions
    of prices ending the session before `day`, the `sectors` as S&P 500 members since 2010."""
    from atlas.core.types.instruments import AssetClass, Instrument
    from atlas.data.reference import instruments_frame

    lake = Lake(root, registry=DEFAULT_REGISTRY.copy())
    days = sessions_ending(CAL.prev_session(day), 300)
    symbols = [*sectors, *outsiders]
    prices = pd.concat(
        [
            make_bars(s, walk(len(days), seed=i + 1), end=days[-1], days=days, volume=3_000_000)
            for i, s in enumerate(symbols)
        ],
        ignore_index=True,
    )
    instruments = instruments_frame(
        [
            Instrument(
                symbol=s,
                asset_class=AssetClass.EQUITY,
                name=f"{s} Inc",
                sector=sectors.get(s, "Utilities"),
            )
            for s in symbols
        ]
    )
    members = pd.DataFrame(
        {
            "index_id": "SP500",
            "symbol": list(sectors),
            "start_date": date(2010, 1, 4),
            "end_date": pd.Series([None] * len(sectors), dtype=object),
        }
    )
    lake.write_table("prices_daily", prices, mode="upsert")
    lake.write_table("instruments", instruments, mode="upsert")
    lake.write_table("index_membership", members, mode="overwrite")
    return lake


def view_of(lake: Lake, day: date = DAY) -> DataView:
    """The pod's view of `lake` on `day`."""
    return DataView(lake, day)


def thesis_id(n: int) -> str:
    """A well-formed thesis id fixed by `n`."""
    return f"th_{ULID.from_bytes((1000 + n).to_bytes(16, 'big'))}"


def make_thesis(
    ticker: str,
    direction: Direction = Direction.LONG,
    conviction: float = 0.60,
    *,
    p50: float | None = None,
    horizon_days: int = 63,
    as_of: date = DAY,
    n: int | None = None,
    **overrides: Any,
) -> InvestmentThesis:
    """An ACTIVE thesis on `ticker` (a hard stop that suits its direction; p50 +/-4% or 0)."""
    sign = direction.sign
    mid = p50 if p50 is not None else 0.04 * sign
    stop = "drawdown_from_entry(0.12)" if sign else "price_below(1)"
    fields: dict[str, Any] = {
        "id": thesis_id(n if n is not None else sum(map(ord, ticker))),
        "ticker": ticker,
        "as_of": as_of,
        "direction": direction,
        "exp_return": ReturnDistribution(p10=mid - 0.10, p50=mid, p90=mid + 0.10),
        "horizon_days": horizon_days,
        "conviction": conviction,
        "kill_criteria": (stop,),
        "evidence": ("rpt:fundamental:summary", "rpt:technical:summary", "rpt:news:summary"),
    }
    fields.update(overrides)
    return InvestmentThesis(**fields)


def registry_with(
    *theses: InvestmentThesis, notes: Mapping[str, str] | None = None
) -> ThesisRegistry:
    """An in-memory registry holding `theses`, each published on its own `as_of` at price 100."""
    registry = ThesisRegistry(clock=FixedClock())
    for t in sorted(theses, key=lambda t: t.as_of):
        registry.publish(
            t,
            entry_price=100.0,
            entry_day=t.as_of,
            review_due=None,
            run_id=None,
            note=(notes or {}).get(t.ticker, f"Why {t.ticker}: [E:rpt:fundamental:summary]."),
        )
    return registry


def finish(registry: ThesisRegistry, ticker: str, status: ThesisStatus, day: date = DAY) -> None:
    """Move the current thesis of `ticker` to the finished `status` on `day`."""
    record = registry.current(ticker)
    assert record is not None
    registry.transition(record.thesis.id, status, day=day, reason=f"test: {status.value}")
