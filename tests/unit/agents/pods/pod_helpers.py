"""Synthetic investment theses for the pod tests (Stage 38 brief note 2): built as
`InvestmentThesis` values, not live runs, so SHORT, FLAT and INVALIDATED cases are covered."""

import hashlib
import json
from datetime import date
from pathlib import Path

from atlas.core.types import Direction, InvestmentThesis, ThesisStatus

DAY = date(2026, 11, 24)
RECORDED = Path(__file__).resolve().parents[3] / "fixtures" / "recorded"

_P50 = {Direction.LONG: 0.06, Direction.SHORT: -0.06, Direction.FLAT: 0.0}


def thesis(
    ticker: str,
    direction: str = "LONG",
    conviction: float = 0.6,
    *,
    status: str = "ACTIVE",
    p50: float | None = None,
    horizon: int = 63,
    as_of: date = DAY,
) -> InvestmentThesis:
    """A valid thesis on `ticker`; `p50` defaults to +6% / -6% / 0 by direction."""
    side = Direction(direction)
    median = _P50[side] if p50 is None else p50
    key = f"{ticker}|{direction}|{conviction}|{status}|{as_of}".encode()
    suffix = f"{int(hashlib.sha256(key).hexdigest(), 16) % 10**10:010d}"
    return InvestmentThesis.model_validate(
        {
            "id": f"th_01JTEST{suffix:0>19}"[:29],
            "ticker": ticker,
            "as_of": as_of,
            "direction": side,
            "exp_return": {"p10": median - 0.1, "p50": median, "p90": median + 0.1},
            "horizon_days": horizon,
            "conviction": conviction,
            "kill_criteria": ["drawdown_from_entry(0.15)"],
            "evidence": ["rpt:x:1", "rpt:x:2"],
            "status": ThesisStatus(status),
        }
    )


def recorded_thesis(symbol: str) -> InvestmentThesis:
    """The Stage 36 recorded thesis of `symbol` (AAPL, JPM or XOM on 2024-05-01)."""
    path = RECORDED / f"stage-36-research-{symbol.lower()}-2024-05-01" / "expected_thesis.json"
    return InvestmentThesis.model_validate(json.loads(path.read_text(encoding="utf-8")))
