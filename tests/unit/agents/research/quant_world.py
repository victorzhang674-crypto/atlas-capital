"""The Stage 34 test world: Stage 30's bars world (24 S&P 500 members, all Industrials, and SPY,
600 sessions to 2024-02-29; `UPP` rises steadily, `DWN` falls steadily) plus:

- earnings reactions: `UPP` fresh (window closed `UPP_AGE` sessions before the as-of, CAR
  +5%), `DWN` older (`DWN_AGE` sessions, CAR -3%), `M01` decayed (older than 60 sessions);
- the Stage 19 store: a hand-made risk model dated 2024-01-31 and one dated `LAST`
  (2024-02-29, the one the 2024-03-01 decision reads), and `FACTOR_SESSIONS` sessions of
  daily factor returns to `LAST` whose momentum column triples its volatility over the last
  21 sessions (a crowding spike).

The risk model of `LAST` has every configured factor (market, the 11 GICS sectors, the 8
styles); momentum exposures rank `UPP` first and `DWN` last; `M01` is dropped
(`DROPPED_REASON`). A dirty copy adds rows known only after `AS_OF`: Stage 30's later bars,
a risk model and factor returns of 2024-03-01..2024-03-15, and a new `UPP` reaction. They must
never show.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path

import numpy as np
import pandas as pd
from technical_world import (
    BENCHMARK,
    CAL,
    LAST,
    MEMBERS,
    future_rows,
    world_bars,
    write_world,
)

from atlas.core.config import AtlasConfig
from atlas.core.pit import bar_available_at
from atlas.core.storage import DEFAULT_REGISTRY, Lake
from atlas.data.events import REACTION_COLUMNS
from atlas.data.view import DataView
from atlas.quant.risk_model.factor_model import FactorHistory, FactorSet, RiskModel
from atlas.quant.risk_model.store import RiskModelStore
from atlas.quant.statarb import SNAPSHOT_COLUMNS

AS_OF = date(2024, 3, 1)
"""The world's decision day (08:00 New York: last known bar 2024-02-29)."""

CONFIG = AtlasConfig.model_validate(
    {
        "quant": {
            "features": {"snapshot": {"min_universe": 5}},
            "alpha": {
                "multifactor": {
                    "min_names": 5,
                    "components": {
                        "momentum": {"kind": "feature", "source": "momentum_12_1", "weight": 0.5},
                        "reversal": {
                            "kind": "feature",
                            "source": "ret_21d",
                            "sign": -1,
                            "weight": 0.5,
                        },
                        "low_vol": {
                            "kind": "feature",
                            "source": "vol_63d",
                            "sign": -1,
                            "weight": 0.0,
                        },
                    },
                }
            },
        }
    }
)
"""A 24-name cross-section scored on price features only (the world has no fundamentals)."""

FACTORS = FactorSet.from_config(CONFIG.quant.risk_model.factor_model)
STOCKS = tuple(sorted(MEMBERS))
"""The names of the risk model (every member; `M01` is listed as dropped instead)."""
DROPPED = "M01"
DROPPED_REASON = "exposures"
MODEL_NAMES = tuple(s for s in STOCKS if s != DROPPED)

UPP_AGE = 3
DWN_AGE = 30
FACTOR_SESSIONS = 300
SPIKE_SESSIONS = 21
BASE_VOL = 0.004
SPIKE_MULT = 3.0


def momentum_exposures() -> pd.Series:
    """Momentum exposures of `MODEL_NAMES`: UPP 2.0 (top), DWN -2.0 (bottom), the others
    evenly spaced in (-1.5, 1.5) in name order."""
    others = [s for s in MODEL_NAMES if s not in ("UPP", "DWN")]
    values = dict(zip(others, np.linspace(-1.5, 1.5, len(others)), strict=True))
    values.update({"UPP": 2.0, "DWN": -2.0})
    return pd.Series(values).reindex(list(MODEL_NAMES))


STYLE_FIXED = {"value": 0.3, "quality": -0.2, "size": 0.5, "beta": 1.1, "growth": 0.0}
"""Style exposures every name shares (leverage and liquidity are 0)."""


def model_exposures() -> pd.DataFrame:
    x = pd.DataFrame(0.0, index=list(MODEL_NAMES), columns=list(FACTORS.names))
    x["market"] = 1.0
    x["Industrials"] = 1.0
    for style, value in STYLE_FIXED.items():
        x[style] = value
    x["momentum"] = momentum_exposures()
    return x


def factor_cov() -> pd.DataFrame:
    """Daily factor covariance: diagonal variances, plus a momentum-beta covariance."""
    names = list(FACTORS.names)
    var = dict.fromkeys(names, 1e-6)
    var.update({"market": 1e-4, "Industrials": 4e-5, "momentum": 2.5e-5, "beta": 1.6e-5})
    f = pd.DataFrame(np.diag([var[n] for n in names]), index=names, columns=names)
    f.loc["momentum", "beta"] = f.loc["beta", "momentum"] = 5e-6
    return f


def specific_var() -> pd.Series:
    """Daily specific variances: 0.0002 for every name, UPP 0.0004."""
    d = pd.Series(2e-4, index=list(MODEL_NAMES))
    d["UPP"] = 4e-4
    return d


def risk_model(day: date = LAST) -> RiskModel:
    x, f, d = model_exposures(), factor_cov(), specific_var()
    return RiskModel(
        as_of=day,
        symbols=tuple(x.index),
        factors=tuple(x.columns),
        x=x.to_numpy(),
        f=f.to_numpy(),
        d=d.to_numpy(),
        dropped={DROPPED: DROPPED_REASON},
        n_days=252,
    )


def factor_returns(end: date = LAST, sessions: int = FACTOR_SESSIONS) -> pd.DataFrame:
    """Daily factor returns of the `sessions` sessions to `end`: N(0, BASE_VOL) everywhere,
    momentum's last `SPIKE_SESSIONS` with `SPIKE_MULT` times the volatility (seeded)."""
    rng = np.random.default_rng(34)
    days = CAL.sessions(CAL.offset(end, -(sessions - 1)), end)
    values = rng.normal(0.0, BASE_VOL, size=(len(days), len(FACTORS.names)))
    frame = pd.DataFrame(
        values, index=pd.DatetimeIndex(pd.to_datetime(days), name="date"), columns=FACTORS.names
    )
    frame.iloc[-SPIKE_SESSIONS:, frame.columns.get_loc("momentum")] *= SPIKE_MULT
    return frame


def history(frame: pd.DataFrame) -> FactorHistory:
    return FactorHistory(
        factors=FACTORS,
        factor_returns=frame,
        residuals=pd.DataFrame(index=frame.index),
        r2=pd.Series(0.3, index=frame.index),
        n_names=pd.Series(len(MODEL_NAMES), index=frame.index),
    )


def reaction(symbol: str, event_id: str, window_end: date, car: float) -> dict[str, object]:
    d0 = CAL.offset(window_end, -2)
    return {
        "symbol": symbol,
        "event_id": event_id,
        "event_time": datetime.combine(CAL.prev_session(d0), datetime.min.time(), UTC),
        "reaction_date": d0,
        "window_end": window_end,
        "gap_return": car / 2,
        "oc_return": car / 2,
        "oc_abnormal": car / 2,
        "car": car,
        "benchmark": BENCHMARK,
        "available_at": bar_available_at(window_end, CAL),
    }


def window_end(age: int) -> date:
    """The window end whose reaction is `age` sessions old at the `AS_OF` decision."""
    return CAL.offset(LAST, -age)


def reactions(*, future: bool) -> pd.DataFrame:
    rows = [
        reaction("UPP", "u1", window_end(UPP_AGE), 0.05),
        reaction("DWN", "d1", window_end(DWN_AGE), -0.03),
        reaction("M01", "m1", window_end(70), 0.04),
    ]
    if future:
        rows.append(reaction("UPP", "u2", date(2024, 3, 6), -0.08))
    frame = pd.DataFrame(rows, columns=list(REACTION_COLUMNS))
    for col in ("event_time", "available_at"):
        frame[col] = pd.to_datetime(frame[col], utc=True).dt.as_unit("us")
    return frame


def write_quant(lake: Lake, *, future: bool) -> None:
    lake.write_table("earnings_reactions", reactions(future=future), mode="upsert")
    store = RiskModelStore(lake, CONFIG)
    store.write_snapshot(risk_model(date(2024, 1, 31)))
    store.write_snapshot(risk_model(LAST))
    store.write_factor_returns(history(factor_returns()))
    if future:
        later = date(2024, 3, 15)
        store.write_snapshot(risk_model(later))
        after = factor_returns(later, FACTOR_SESSIONS)
        store.write_factor_returns(history(after[after.index > pd.Timestamp(LAST)]))


def pairs_table() -> pd.DataFrame:
    """One selected pair, M05~UPP (y M05, x UPP), long the spread."""
    row = {
        "pair_id": "M05~UPP",
        "sector": "Industrials",
        "y": "M05",
        "x": "UPP",
        "hedge_ratio": 0.8,
        "half_life": 12.5,
        "hurst": 0.31,
        "pvalue": 0.012,
        "corr": 0.82,
        "lookback": 25,
        "z": -2.3,
        "signal": "LONG_SPREAD",
        "exp_return": 0.12,
        "confidence": 0.76,
    }
    return pd.DataFrame([row], columns=list(SNAPSHOT_COLUMNS))


@dataclass(frozen=True)
class QuantWorld:
    clean: Lake
    dirty: Lake

    def view(
        self, which: str = "clean", day: date = AS_OF, config: AtlasConfig = CONFIG
    ) -> DataView:
        return DataView(self.clean if which == "clean" else self.dirty, day, config)


def build_quant_world(root: Path) -> QuantWorld:
    """The clean and the dirty lake under `root`."""
    bars = world_bars()
    clean = Lake(root / "clean", registry=DEFAULT_REGISTRY.copy())
    write_world(clean, bars)
    write_quant(clean, future=False)
    dirty = Lake(root / "dirty", registry=DEFAULT_REGISTRY.copy())
    write_world(dirty, bars)
    future_rows(dirty, bars)
    write_quant(dirty, future=True)
    return QuantWorld(clean=clean, dirty=dirty)
