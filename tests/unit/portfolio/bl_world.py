"""A small synthetic risk model and cap table for the Black-Litterman tests (Stage 41, Task 6).

The model uses the **real factor names**: `market`, four GICS sector dummies, and two styles
(`momentum`, `value`). 12 stocks (three per sector; `GOOGL` and `GOOG` are two listings of one
company with `classes` = 2) and one ETF (`SPY`, with time-series betas). Daily factor and
specific variances are seeded (`default_rng(2024)`), so the world is the same on every run.
"""

from datetime import date

import numpy as np
import pandas as pd

from atlas.quant.risk_model.factor_model import MARKET, RiskModel
from atlas.quant.risk_model.loader import StyleInputs

SECTORS = ("Energy", "Financials", "Health Care", "Information Technology")
STYLES = ("momentum", "value")
FACTORS = (MARKET, *SECTORS, *STYLES)
STOCKS = (
    "XOM", "CVX", "COP",  # Energy
    "JPM", "BAC", "GS",  # Financials
    "PFE", "MRK", "LLY",  # Health Care
    "GOOGL", "GOOG", "MSFT",  # Information Technology
)  # fmt: skip
ETFS = ("SPY",)
SYMBOLS = (*STOCKS, *ETFS)
MODEL_DAY = date(2024, 2, 29)  # the last close in the model
AS_OF = date(2024, 3, 18)  # the decision day (a Monday)
SECTOR_OF = {s: SECTORS[i // 3] for i, s in enumerate(STOCKS)}
CAPS = pd.Series(
    {
        "XOM": 450e9, "CVX": 290e9, "COP": 130e9,
        "JPM": 560e9, "BAC": 290e9, "GS": 140e9,
        "PFE": 160e9, "MRK": 280e9, "LLY": 720e9,
        "GOOGL": 1800e9, "GOOG": 1800e9, "MSFT": 3100e9,
    }
)  # fmt: skip
CLASSES = pd.Series({s: (2 if s in ("GOOGL", "GOOG") else 1) for s in STOCKS})


def risk_model(*, as_of: date = MODEL_DAY, with_momentum: bool = True) -> RiskModel:
    rng = np.random.default_rng(2024)
    factors = FACTORS if with_momentum else tuple(f for f in FACTORS if f != "momentum")
    k = len(factors)
    x = np.zeros((len(SYMBOLS), k))
    col = {f: i for i, f in enumerate(factors)}
    for i, s in enumerate(STOCKS):
        x[i, col[MARKET]] = 1.0
        x[i, col[SECTOR_OF[s]]] = 1.0
        if with_momentum:
            x[i, col["momentum"]] = rng.normal()
        x[i, col["value"]] = rng.normal()
    if with_momentum:
        mom = x[: len(STOCKS), col["momentum"]]
        x[: len(STOCKS), col["momentum"]] = (mom - mom.mean()) / mom.std()
    i_spy = len(STOCKS)  # the ETF: time-series betas
    x[i_spy, col[MARKET]] = 1.0
    x[i_spy, col["Information Technology"]] = 0.25
    x[i_spy, col["Financials"]] = 0.15
    a = rng.normal(size=(k, k)) * 0.0015
    f = a @ a.T + np.diag(
        [(0.010) ** 2] + [(0.004) ** 2] * len(SECTORS) + [(0.002) ** 2] * (k - 1 - len(SECTORS))
    )
    f = (f + f.T) / 2
    d = rng.uniform(0.008, 0.016, size=len(SYMBOLS)) ** 2
    d[i_spy] = 0.002**2
    return RiskModel(
        as_of=as_of,
        symbols=SYMBOLS,
        factors=factors,
        x=x,
        f=f,
        d=d,
        etfs=ETFS,
    )


def style_inputs(*, data_date: date = MODEL_DAY, caps: pd.Series | None = None) -> StyleInputs:
    c = CAPS if caps is None else caps
    return StyleInputs(
        data_date=data_date,
        raw_styles=pd.DataFrame(0.0, index=list(STOCKS), columns=["momentum"]),
        sectors=pd.Series(SECTOR_OF),
        caps=c,
        classes=CLASSES,
    )
