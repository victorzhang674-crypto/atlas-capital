"""A thesis as a scored `Prediction` (Stage 36, plan D8).

`thesis_prediction(thesis, made_at, version=..., edge_band=...)` turns the Director's thesis
into the `Prediction` Stage 53 settles and scores. Its `confidence` is the probability that
the direction is right **implied by the stated quantiles**, not the conviction (conviction is a
ranking score, not a probability, and would be mis-scored as one):

- `implied_cdf` is the piecewise-linear CDF through (p10, .10), (p50, .50), (p90, .90); the
  tails continue with the slope of the neighbouring segment and are bounded to [0, 1]; a
  zero-width segment is a step (the CDF is right-continuous: F(x) = P(r <= x));
- LONG: P(r > 0) = 1 - F(0); SHORT: P(r < 0) = F(0); FLAT: P(|r| <= edge_band);
- the result is clipped to [`CONFIDENCE_MIN`, `CONFIDENCE_MAX`] (the quantiles say nothing
  about the extreme tails, so no prediction claims certainty).

The id is `pred_<ULID from digest(thesis id, version)>`: the same thesis version always gives
the same prediction, so a resumed run writes the row once.
"""

import hashlib
from datetime import datetime
from typing import Final

from ulid import ULID

from atlas.core.types import (
    Direction,
    Forecast,
    IdPrefix,
    InvestmentThesis,
    Prediction,
    ReturnDistribution,
)

SOURCE_AGENT: Final = "research_director"
"""The `Prediction.source_agent` of the Director's predictions."""

CONFIDENCE_MIN: Final = 0.02
CONFIDENCE_MAX: Final = 0.98

_LOWER: Final = 0.10
_MID: Final = 0.50
_UPPER: Final = 0.90


def implied_cdf(dist: ReturnDistribution, x: float) -> float:
    """P(return <= `x`) implied by `dist`'s quantiles, in [0, 1] (module docstring)."""
    p10, p50, p90 = dist.p10, dist.p50, dist.p90
    if x < p10:
        value = _LOWER - (p10 - x) * (_MID - _LOWER) / (p50 - p10) if p50 > p10 else 0.0
    elif x < p50:
        value = _LOWER + (x - p10) * (_MID - _LOWER) / (p50 - p10)
    elif x < p90:
        value = _MID + (x - p50) * (_UPPER - _MID) / (p90 - p50)
    elif p90 > p50:
        value = _UPPER + (x - p90) * (_UPPER - _MID) / (p90 - p50)
    else:
        value = 1.0
    return min(1.0, max(0.0, value))


def implied_confidence(direction: Direction, dist: ReturnDistribution, edge_band: float) -> float:
    """The clipped probability that `direction` is right (module docstring)."""
    if direction is Direction.LONG:
        raw = 1.0 - implied_cdf(dist, 0.0)
    elif direction is Direction.SHORT:
        raw = implied_cdf(dist, 0.0)
    else:
        raw = implied_cdf(dist, edge_band) - implied_cdf(dist, -edge_band)
    return min(CONFIDENCE_MAX, max(CONFIDENCE_MIN, raw))


def prediction_id_for(thesis_id: str, version: int) -> str:
    """The deterministic prediction id of version `version` of thesis `thesis_id`."""
    raw = hashlib.blake2b(f"prediction|{thesis_id}|{version}".encode(), digest_size=16).digest()
    return f"{IdPrefix.PREDICTION}_{ULID.from_bytes(raw)}"


def thesis_prediction(
    thesis: InvestmentThesis, made_at: datetime, *, version: int, edge_band: float
) -> Prediction:
    """The open `Prediction` of `thesis` (version `version`), made at `made_at` (the decision
    moment, UTC); `edge_band` is the FLAT half-width (`agents.director.edge_band`)."""
    return Prediction(
        id=prediction_id_for(thesis.id, version),
        source_agent=SOURCE_AGENT,
        made_at=made_at,
        target=thesis.ticker,
        horizon_days=thesis.horizon_days,
        forecast=Forecast(
            direction=thesis.direction,
            confidence=implied_confidence(thesis.direction, thesis.exp_return, edge_band),
            returns=thesis.exp_return,
        ),
    )


__all__ = [
    "CONFIDENCE_MAX",
    "CONFIDENCE_MIN",
    "SOURCE_AGENT",
    "implied_cdf",
    "implied_confidence",
    "prediction_id_for",
    "thesis_prediction",
]
