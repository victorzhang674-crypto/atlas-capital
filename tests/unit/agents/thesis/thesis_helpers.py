"""Builders for the Stage 36 tests: theses, predictions and a clock."""

from datetime import UTC, date, datetime
from typing import Any

from ulid import ULID

from atlas.core.types import (
    Catalyst,
    Direction,
    Forecast,
    InvestmentThesis,
    Prediction,
    ReturnDistribution,
)

T0 = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
DAY = date(2024, 5, 1)


def thesis_id(n: int = 1) -> str:
    """A well-formed thesis id fixed by `n`."""
    return f"th_{ULID.from_bytes(n.to_bytes(16, 'big'))}"


def prediction_id(n: int = 1) -> str:
    """A well-formed prediction id fixed by `n`."""
    return f"pred_{ULID.from_bytes(n.to_bytes(16, 'big'))}"


def make_thesis(**overrides: Any) -> InvestmentThesis:
    """An ACTIVE LONG thesis on AAPL as of 2024-05-01 (override any field)."""
    fields: dict[str, Any] = {
        "id": thesis_id(1),
        "ticker": "AAPL",
        "as_of": DAY,
        "direction": Direction.LONG,
        "exp_return": ReturnDistribution(p10=-0.05, p50=0.04, p90=0.12),
        "horizon_days": 40,
        "conviction": 0.6,
        "catalysts": (Catalyst(description="Q3 results", expected_date=date(2024, 8, 1)),),
        "kill_criteria": ("price_below(150)", "drawdown_from_entry(0.12)"),
        "evidence": ("rpt:fundamental:summary", "rpt:technical:summary", "rpt:news:summary"),
    }
    fields.update(overrides)
    return InvestmentThesis(**fields)


def make_prediction(n: int = 1, **overrides: Any) -> Prediction:
    """A `Prediction` by the research director on AAPL."""
    fields: dict[str, Any] = {
        "id": prediction_id(n),
        "source_agent": "research_director",
        "made_at": datetime(2024, 5, 1, 12, 0, tzinfo=UTC),
        "target": "AAPL",
        "horizon_days": 40,
        "forecast": Forecast(
            direction=Direction.LONG,
            confidence=0.7,
            returns=ReturnDistribution(p10=-0.05, p50=0.04, p90=0.12),
        ),
    }
    fields.update(overrides)
    return Prediction(**fields)
