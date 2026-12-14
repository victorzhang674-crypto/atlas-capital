"""A small ETF lake for the Stage 40 Global Macro tests: six ETFs with planted trends.

Returns alternate so each trend is unanimous over every TSMOM lookback (blend +1 or -1):

- SPY up (the benchmark); XLE up; GLD up on a three-session cycle (no clean correlation);
- TLT down, its returns the mirror of SPY's (correlation -1: a hedge that stands);
- UUP up, half of SPY's returns (correlation +1: a "hedge" whose flag is dropped);
- EEM down.

The test config's `macro_etfs` universe is these six (plus `NOBARS`, listed with no prices:
no vol, so ineligible)."""

import sys
from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd

_TESTS = str(Path(__file__).resolve().parents[3])
if _TESTS not in sys.path:
    sys.path.append(_TESTS)

from atlas.agents.pods.base import PodBook  # noqa: E402
from atlas.agents.pods.global_macro import (  # noqa: E402
    GlobalMacroPM,
    GlobalMacroPod,
    MacroAction,
    MacroDecision,
    MacroDraft,
)
from atlas.agents.trace import TraceStore  # noqa: E402
from atlas.core.calendar import TradingCalendar  # noqa: E402
from atlas.core.config import AtlasConfig, UniverseConfig  # noqa: E402
from atlas.core.storage import DEFAULT_REGISTRY, Lake  # noqa: E402
from atlas.llm import FakeLLM, LLMGateway  # noqa: E402
from atlas.quant.regime.state import RegimeState  # noqa: E402
from tiny_universe import bars_from_returns  # noqa: E402

DAY = date(2024, 5, 1)
POD = "global_macro"
AGENT = "global_macro_pm"
CAL = TradingCalendar()
N = 400
ETFS = ("EEM", "GLD", "SPY", "TLT", "UUP", "XLE")
NOBARS = "SHY"


def _alt(n: int, up: float, down: float) -> np.ndarray:
    return np.array([up if i % 2 == 0 else down for i in range(n)])


def paths(n: int = N - 1) -> dict[str, np.ndarray]:
    """The daily returns of each ETF (module docstring)."""
    spy = _alt(n, 0.004, -0.002)
    cycle = np.array([0.004, -0.001, -0.002])
    return {
        "SPY": spy,
        "XLE": _alt(n, 0.006, -0.003),
        "GLD": np.resize(cycle, n),
        "TLT": -spy,
        "UUP": 0.5 * spy,
        "EEM": _alt(n, -0.005, 0.002),
    }


def macro_config() -> AtlasConfig:
    """The default config with `macro_etfs` = the six ETFs and `NOBARS`."""
    cfg = AtlasConfig()
    universes = dict(cfg.data.universes)
    universes["macro_etfs"] = UniverseConfig(description="test ETFs", tickers=(*ETFS, NOBARS))
    return AtlasConfig.model_validate(
        cfg.model_dump(mode="python", exclude={"secrets", "profile"})
        | {"data": cfg.data.model_dump(mode="python") | {"universes": universes}}
    )


CONFIG = macro_config()


def build_macro_world(root: Path) -> Lake:
    """The lake: `N` sessions of bars of each ETF ending the session before `DAY`."""
    lake = Lake(root, registry=DEFAULT_REGISTRY.copy())
    rng = np.random.default_rng(5)
    last = CAL.prev_session(DAY)
    frames = []
    for sym, rets in paths().items():
        days = list(CAL.sessions(CAL.offset(last, -len(rets)), last))
        frames.append(bars_from_returns(sym, rets, days, rng=rng, calendar=CAL))
    lake.write_table("prices_daily", pd.concat(frames, ignore_index=True), mode="upsert")
    return lake


def regime(**overrides: object) -> RegimeState:
    """A plain regime state for `DAY`."""
    fields: dict[str, object] = {
        "as_of": DAY,
        "data_date": date(2024, 4, 30),
        "vol_regime": "NORMAL",
        "trend_regime": "UP",
        "hmm_probs": None,
        "hmm_labels": (),
        "macro_quadrant": "Goldilocks",
        "stress_flag": False,
        "risk_scalar": 0.9,
    }
    fields.update(overrides)
    return RegimeState.model_validate(fields)


def macro_pm(fake: FakeLLM, config: AtlasConfig = CONFIG, **kwargs: object) -> GlobalMacroPM:
    """The PM agent on `fake`."""
    kwargs.setdefault("traces", TraceStore())
    return GlobalMacroPM(LLMGateway(fake, config), config=config, **kwargs)  # type: ignore[arg-type]


def macro_pod(
    fake: FakeLLM,
    config: AtlasConfig = CONFIG,
    *,
    book: dict[str, float] | None = None,
    **kwargs: object,
) -> GlobalMacroPod:
    """The pod with its PM on `fake` and, when given, a book dated `DAY`."""
    return GlobalMacroPod(
        POD,
        config.pods[POD],
        macro_pm(fake, config),
        book=PodBook(POD, DAY, book) if book is not None else None,
        **kwargs,  # type: ignore[arg-type]
    )


def md(
    etf: str,
    action: MacroAction = MacroAction.LONG,
    conviction: float = 0.8,
    *,
    hedge: bool = False,
    cite: str | None = None,
) -> MacroDecision:
    """A decision on `etf` citing its trend item."""
    return MacroDecision(
        etf=etf,
        action=action,
        conviction=conviction,
        hedge=hedge,
        reason=f"Why {etf}.",
        evidence_ids=(cite or f"trend:{etf}",),
    )


def all_decided(*decisions: MacroDecision, rationale: str = "The book [E:pod:pnl].") -> MacroDraft:
    """An answer deciding every listed ETF: the given decisions, NONE for the rest."""
    given = {d.etf for d in decisions}
    rest = [md(t, MacroAction.NONE, 0.0) for t in ETFS if t not in given]
    return MacroDraft(decisions=(*decisions, *rest), rationale=rationale)
