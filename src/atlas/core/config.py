"""Typed fund configuration: mandate, risk limits, pods, data, LLM and backtest settings.

Units: weights, exposures and limits are fractions of NAV (0.05 = 5%); drawdown thresholds
and short caps are positive magnitudes (0.05 means a -5% drawdown); money is `Decimal` in
the base currency; dates are trading-calendar `date`s.
"""

import hashlib
import json
import math
import os
import re
from collections.abc import Mapping
from datetime import date, time
from decimal import Decimal
from itertools import pairwise
from pathlib import Path, PurePosixPath
from typing import Annotated, Any, Final, Literal, Self, get_args

import yaml
from dotenv import dotenv_values
from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    SecretStr,
    StrictBool,
    ValidationError,
    field_validator,
    model_validator,
)
from pydantic_core import to_jsonable_python
from pydantic_settings import (
    BaseSettings,
    DotEnvSettingsSource,
    EnvSettingsSource,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)
from pydantic_settings.exceptions import SettingsError

from atlas.core.errors import ConfigError
from atlas.core.types.base import FrozenDict, FrozenMap, reject_bool
from atlas.core.types.instruments import normalize_symbol

Profile = Literal["dev", "backtest", "paper"]
PROFILES: tuple[Profile, ...] = ("dev", "backtest", "paper")

# Bounded float types. Upper bounds catch a percent typed where a fraction belongs (5 vs 0.05).
_Frac = Annotated[float, Field(gt=0, le=1)]  # (0, 1]
_OpenFrac = Annotated[float, Field(gt=0, lt=1)]  # (0, 1)
_Confidence = Annotated[float, Field(gt=0.5, lt=1)]  # (0.5, 1)
_NonNeg = Annotated[float, Field(ge=0)]


class _Frozen(BaseModel):
    """Immutable model that rejects unknown keys and NaN/infinite numbers. List fields are
    tuples for the same reason."""

    model_config = ConfigDict(frozen=True, extra="forbid", allow_inf_nan=False)


class FundConfig(_Frozen):
    """The fund mandate. `initial_capital` is in the base currency and positive (spec A6)."""

    name: str = "Atlas Capital"
    base_currency: Literal["USD"] = "USD"
    initial_capital: Annotated[Decimal, Field(gt=0)] = Decimal("10000000")
    benchmark: str = "SPY"


class DrawdownTier(_Frozen):
    """One fund drawdown circuit breaker (spec §9).

    `drawdown` is a positive fraction from the high-water mark (0.05 = -5%); `degross_frac`
    is the fraction of gross exposure to remove; `halt` stops trading until the owner resets.
    Tiers only escalate: a deeper tier never removes less, and never switches
    `block_new_names` or `halt` back off.
    """

    drawdown: _OpenFrac
    degross_frac: Annotated[float, Field(ge=0, le=1)]
    block_new_names: bool
    halt: bool


class PodStops(_Frozen):
    """Pod drawdown stops (spec §9), as positive fractions from the pod's high-water mark."""

    halve_budget_at: _OpenFrac = 0.08
    budget_multiplier: _OpenFrac = 0.5
    freeze_at: _OpenFrac = 0.12

    @model_validator(mode="after")
    def _halve_before_freeze(self) -> Self:
        if self.halve_budget_at >= self.freeze_at:
            raise ValueError(
                f"halve_budget_at ({self.halve_budget_at}) must be less than "
                f"freeze_at ({self.freeze_at})"
            )
        return self


def _default_drawdown_tiers() -> tuple[DrawdownTier, ...]:
    return (
        DrawdownTier(drawdown=0.05, degross_frac=0.25, block_new_names=False, halt=False),
        DrawdownTier(drawdown=0.10, degross_frac=0.50, block_new_names=True, halt=False),
        DrawdownTier(drawdown=0.15, degross_frac=1.00, block_new_names=True, halt=True),
    )


class LimitsConfig(_Frozen):
    """Every risk limit in spec §9. Exposures are fractions of NAV; VaR/CVaR/stress are
    1-day losses as fractions of NAV; style exposure is in cross-sectional sigmas.

    `max_turnover` ((0, 10]): the most Sum|w - w0| of one optimiser run, a fraction of NAV
    (Stage 42; a soft limit). `min_position` ([0, 1), below both single-name caps): a
    non-zero position smaller than this is dust and is dropped (Stage 42)."""

    target_vol_annual: _OpenFrac = 0.10
    max_gross: Annotated[float, Field(gt=0, le=5)] = 2.00
    net_min: Annotated[float, Field(ge=-1, le=1)] = -0.10
    net_max: Annotated[float, Field(ge=-1, le=1)] = 0.40
    beta_min: Annotated[float, Field(ge=-2, le=2)] = -0.10
    beta_max: Annotated[float, Field(ge=-2, le=2)] = 0.30
    max_single_long: _Frac = 0.05
    max_single_short: _Frac = 0.03
    max_sector_net: _Frac = 0.15
    max_style_exposure_sigma: Annotated[float, Field(gt=0, le=5)] = 0.5
    max_order_adv_frac: _Frac = 0.05
    adv_window_days: Annotated[int, Field(ge=1)] = 20
    max_liquidation_days: Annotated[float, Field(gt=0)] = 3.0
    liquidation_adv_frac: _Frac = 0.10
    var_confidence: _Confidence = 0.95
    max_var: _OpenFrac = 0.015
    cvar_confidence: _Confidence = 0.975
    max_cvar: _OpenFrac = 0.025
    max_stress_loss: _OpenFrac = 0.15
    max_turnover: Annotated[float, BeforeValidator(reject_bool), Field(gt=0, le=10)] = 1.00
    min_position: Annotated[float, BeforeValidator(reject_bool), Field(ge=0, lt=1)] = 0.0025
    drawdown_tiers: tuple[DrawdownTier, ...] = Field(default_factory=_default_drawdown_tiers)
    pod_stops: PodStops = Field(default_factory=PodStops)

    @model_validator(mode="after")
    def _check_ranges_and_tiers(self) -> Self:
        if self.net_min >= self.net_max:
            raise ValueError(f"net_min ({self.net_min}) must be less than net_max ({self.net_max})")
        if self.beta_min >= self.beta_max:
            raise ValueError(
                f"beta_min ({self.beta_min}) must be less than beta_max ({self.beta_max})"
            )
        if self.min_position >= min(self.max_single_long, self.max_single_short):
            raise ValueError(
                f"min_position ({self.min_position}) must be below max_single_long "
                f"({self.max_single_long}) and max_single_short ({self.max_single_short})"
            )
        tiers = self.drawdown_tiers
        if not tiers:
            raise ValueError("drawdown_tiers must not be empty")
        if any(a.drawdown >= b.drawdown for a, b in pairwise(tiers)):
            raise ValueError("drawdown_tiers: drawdown thresholds must be strictly increasing")
        if any(a.degross_frac > b.degross_frac for a, b in pairwise(tiers)):
            raise ValueError("drawdown_tiers: degross_frac must be non-decreasing")
        for flag in ("block_new_names", "halt"):
            if any(getattr(a, flag) and not getattr(b, flag) for a, b in pairwise(tiers)):
                raise ValueError(f"drawdown_tiers: {flag} cannot switch off at a deeper tier")
        return self


class PodMandate(_Frozen):
    """What a pod may propose (Stage 38, `atlas.agents.pods.mandate`); a proposal outside it is
    clipped and the clip is logged.

    `long_allowed` / `short_allowed`: the sides the pod may hold (at least one). `max_names`:
    the most names a proposal may carry (views and target weights together). `max_gross`: the
    most gross of a proposal's target weights, a fraction of fund NAV (0.60 = 60%).
    `min_horizon_days` / `max_horizon_days`: the band of view horizons in trading days (a view
    outside it gets the nearest bound, its annual expected return unchanged). `max_weight`:
    the largest |target weight| of one name, a fraction of fund NAV (Stage 40: the
    Event-Driven pod's 1.5%; None = no per-name cap). The defaults are permissive: a pod whose
    stage has not set its mandate yet is not clipped by it.
    """

    long_allowed: bool = True
    short_allowed: bool = True
    max_names: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=500)] = 50
    max_gross: Annotated[float, BeforeValidator(reject_bool), Field(gt=0, le=4)] = 2.0
    min_horizon_days: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=504)] = 1
    max_horizon_days: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=504)] = 504
    max_weight: Annotated[float, BeforeValidator(reject_bool), Field(gt=0, le=1)] | None = None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if not (self.long_allowed or self.short_allowed):
            raise ValueError(
                "a mandate must allow at least one side (long_allowed or short_allowed)"
            )
        if self.min_horizon_days > self.max_horizon_days:
            raise ValueError(
                f"need min_horizon_days ({self.min_horizon_days}) <= max_horizon_days "
                f"({self.max_horizon_days})"
            )
        return self


class PodPMConfig(_Frozen):
    """The LLM portfolio manager of a pod (Stage 38: the Fundamental L/S pod; spec §6).

    `min_conviction_open`: the least thesis conviction (before agent trust) on which the pod
    opens a new position; calibrated 2026-12-12, Stage 38 plan D11 (a pre-registered live
    sample of 18 theses: 2 of 11 non-FLAT reached 0.55, so the median, 0.40, applies).
    `max_open_age_days`: a thesis older than this many sessions does not open a position.
    `pair_within_sector`: when slots are short, same-sector long/short pairs go first.
    `default_trust`: the trust weight of the thesis author when no trust is known (Stage 54
    fills the real ones); view confidence = conviction x trust, capped at 1. `memory_k`:
    lessons and own episodes the PM recalls (0: none). `rationale_max_chars`: the longest
    rationale kept.
    """

    min_conviction_open: Annotated[float, BeforeValidator(reject_bool), Field(ge=0, le=1)] = 0.40
    max_open_age_days: Annotated[int, BeforeValidator(reject_bool), Field(ge=0, le=63)] = 5
    pair_within_sector: bool = True
    default_trust: Annotated[float, BeforeValidator(reject_bool), Field(gt=0, le=2)] = 1.0
    memory_k: Annotated[int, BeforeValidator(reject_bool), Field(ge=0, le=20)] = 3
    rationale_max_chars: Annotated[int, BeforeValidator(reject_bool), Field(ge=100)] = 1500


class SystematicPodConfig(_Frozen):
    """The Systematic Factor pod's rules (Stage 39, `atlas.agents.pods.systematic`).

    `n_long` / `n_short`: the names the pod holds on each side of the Stage 22 multi-factor
    composite (top / bottom). `sector_balanced`: split each side over the GICS sectors in
    proportion to their scored names (largest remainder, at most half a sector's names per
    side), so the selection stays sector-neutral in names; false ranks the whole
    cross-section. `hold_band`: the turnover buffer, a fraction of a side's quota: a held name
    stays while its rank on its side is within `quota + ceil(hold_band x quota)` and its
    expected return keeps its sign (0: no buffer, every name must rank inside the quota).
    """

    n_long: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=500)] = 40
    n_short: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=500)] = 40
    hold_band: Annotated[float, BeforeValidator(reject_bool), Field(ge=0, le=2)] = 0.5
    sector_balanced: StrictBool = True


class StatArbPodConfig(_Frozen):
    """The Stat-Arb pod's sizing and state (Stage 39, `atlas.agents.pods.statarb`); the pair
    rules themselves are `quant.statarb` (Stage 23).

    `pair_gross`: the gross each open pair holds, a fraction of fund NAV, `+pair_gross / 2`
    on the long leg and `-pair_gross / 2` on the short leg (0.0075 = the 0.30 mandate gross /
    40 pairs; `quant.statarb.pair_gross` is the standalone backtest's size). `warmup_months`:
    a pod with no pair book, or one further behind, rebuilds it by replaying from the first
    session of the month this many months before the decision month (10: a pair open then
    would have hit its time stop, `time_stop_mult x max_half_life` = 180 sessions).
    """

    pair_gross: Annotated[float, BeforeValidator(reject_bool), Field(gt=0, le=1)] = 0.0075
    warmup_months: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=36)] = 10


class GlobalMacroPodConfig(_Frozen):
    """The Global Macro pod's rules (Stage 40, `atlas.agents.pods.global_macro`).

    `strong_trend`: the |TSMOM blend| (Stage 22, in [0, 1]) from which an ETF's trend is
    strong (0.5: three of four lookbacks agree net). `against_trend_min_conviction`: the least
    PM conviction of a view against a strong trend (the brief's trend-conflict rule; weaker
    ones are dropped). `view_horizon_days`: the horizon of the pod's views, trading days.
    `hedges`: the ETFs the PM may flag as hedges (each must be in the pod universe); a flag
    stands only while the ETF's correlation of daily returns with `fund.benchmark` over
    `hedge_corr_window` sessions is at most `hedge_max_corr`. `default_trust`: the PM's trust
    when none is known (Stage 54 fills it); view confidence = conviction x trust, capped at 1.
    `memory_k`: lessons and own episodes the PM recalls (0: none). `rationale_max_chars`: the
    longest rationale kept.
    """

    strong_trend: Annotated[float, BeforeValidator(reject_bool), Field(gt=0, le=1)] = 0.5
    against_trend_min_conviction: Annotated[
        float, BeforeValidator(reject_bool), Field(ge=0, le=1)
    ] = 0.7
    view_horizon_days: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=504)] = 63
    hedges: tuple[str, ...] = ("TLT", "GLD", "UUP")
    hedge_corr_window: Annotated[int, BeforeValidator(reject_bool), Field(ge=20, le=504)] = 126
    hedge_max_corr: Annotated[float, BeforeValidator(reject_bool), Field(ge=-1, le=1)] = 0.0
    default_trust: Annotated[float, BeforeValidator(reject_bool), Field(gt=0, le=2)] = 1.0
    memory_k: Annotated[int, BeforeValidator(reject_bool), Field(ge=0, le=20)] = 3
    rationale_max_chars: Annotated[int, BeforeValidator(reject_bool), Field(ge=100)] = 1500

    @field_validator("hedges", mode="after")
    @classmethod
    def _normalise_hedges(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        symbols = tuple(normalize_symbol(s) for s in value)
        if len(set(symbols)) != len(symbols):
            raise ValueError(f"duplicate hedges: {list(symbols)}")
        return symbols


class EventDrivenPodConfig(_Frozen):
    """The Event-Driven pod's rules (Stage 40, `atlas.agents.pods.event_driven`). Sessions are
    trading days; weights are fractions of fund NAV.

    Pre-event: a name whose earnings reaction is expected 1 to `pre_event_sessions` sessions
    ahead may open at `pre_event_max_weight` x the PM's conviction. Post-event: a drift trade
    in the direction of a live PEAD signal (confidence at least `min_pead_confidence`) opens at
    `post_event_max_weight` x conviction, holds at most `drift_horizon_sessions` and never past
    `post_event_sessions` after the reaction window. An open needs a conviction of at least
    `min_conviction_open`. At most `max_pre_event_names` / `max_post_event_names` names are
    researched and decided per decision, ranked by the mean |CAR| of their last
    `reaction_history` reactions / by PEAD confidence. An estimated earnings date gets a margin
    of `estimate_margin_sessions` sessions on each side. The post-event PM reads the name's news
    of the last `news_lookback_days` calendar days (at most `news_limit` items). `memory_k`,
    `rationale_max_chars`: as `GlobalMacroPodConfig`.
    """

    pre_event_sessions: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=20)] = 10
    post_event_sessions: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=252)] = 60
    drift_horizon_sessions: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=126)] = 21
    pre_event_max_weight: Annotated[float, BeforeValidator(reject_bool), Field(gt=0, le=1)] = 0.005
    post_event_max_weight: Annotated[float, BeforeValidator(reject_bool), Field(gt=0, le=1)] = 0.015
    min_conviction_open: Annotated[float, BeforeValidator(reject_bool), Field(ge=0, le=1)] = 0.5
    min_pead_confidence: Annotated[float, BeforeValidator(reject_bool), Field(ge=0, le=1)] = 0.2
    max_pre_event_names: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=50)] = 8
    max_post_event_names: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=50)] = 8
    reaction_history: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=20)] = 4
    estimate_margin_sessions: Annotated[int, BeforeValidator(reject_bool), Field(ge=0, le=10)] = 3
    news_lookback_days: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=90)] = 7
    news_limit: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=50)] = 10
    memory_k: Annotated[int, BeforeValidator(reject_bool), Field(ge=0, le=20)] = 3
    rationale_max_chars: Annotated[int, BeforeValidator(reject_bool), Field(ge=100)] = 1500

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.pre_event_max_weight > self.post_event_max_weight:
            raise ValueError(
                f"pre_event_max_weight ({self.pre_event_max_weight}) must not exceed "
                f"post_event_max_weight ({self.post_event_max_weight})"
            )
        if self.drift_horizon_sessions > self.post_event_sessions:
            raise ValueError(
                f"drift_horizon_sessions ({self.drift_horizon_sessions}) must not exceed "
                f"post_event_sessions ({self.post_event_sessions})"
            )
        return self


class PodConfig(_Frozen):
    """One strategy pod (spec §8). `risk_budget` is a fraction of the fund's risk budget;
    `universe` is a key of `DataConfig.universes`. `mandate`: what the pod may propose
    (Stage 38). `pm`: the settings of the pod's LLM portfolio manager, for the pods that
    have one (Fundamental L/S since Stage 38; None for the others). `systematic` /
    `statarb`: the rules of the Systematic Factor and Stat-Arb pods (Stage 39; None for the
    others). `global_macro` / `event_driven`: the rules of the Global Macro and Event-Driven
    pods (Stage 40; None for the others). `view_basis` (Stage 41): the basis of the pod's
    view returns, which `atlas.portfolio.black_litterman` uses to place each view on the
    prior's basis: `total` (a total return; placed as a market-hedged alpha), `excess` (an
    excess-of-cash return; the plain absolute row) or `sector_relative` (a residual against
    the sector mean, placed as a market-hedged row too: plan D10)."""

    name: str
    enabled: bool = True
    risk_budget: Annotated[float, Field(ge=0, le=1)]
    rebalance: Literal["daily", "weekly", "event"]
    universe: str
    mandate: PodMandate = Field(default_factory=PodMandate)
    pm: PodPMConfig | None = None
    systematic: SystematicPodConfig | None = None
    statarb: StatArbPodConfig | None = None
    global_macro: GlobalMacroPodConfig | None = None
    event_driven: EventDrivenPodConfig | None = None
    view_basis: Literal["total", "excess", "sector_relative"] = "excess"


# Read-only `Mapping` fields: validated into a `FrozenDict`, dumped as a plain dict.
_PodMap = FrozenMap[str, PodConfig]


def _default_pods() -> FrozenDict[str, PodConfig]:
    def pod(name: str, budget: float, rebalance: str, universe: str, **extra: Any) -> PodConfig:
        return PodConfig.model_validate(
            {
                "name": name,
                "risk_budget": budget,
                "rebalance": rebalance,
                "universe": universe,
                **extra,
            }
        )

    return FrozenDict(
        {
            "fundamental_ls": pod(
                "Fundamental L/S",
                0.30,
                "weekly",
                "sp500",
                # Spec §8: 1-6 months; 0.60 gross = the 30% risk budget x the 200% fund gross
                # limit (Stage 38 plan D2).
                mandate=PodMandate(
                    max_names=30, max_gross=0.60, min_horizon_days=21, max_horizon_days=126
                ),
                pm=PodPMConfig(),
                view_basis="total",
            ),
            "systematic": pod(
                "Systematic Factor",
                0.25,
                "weekly",
                "sp500",
                # Spec §8: 1-3 months; 0.50 gross = the 25% risk budget x the 200% fund gross
                # limit; 80 names = 40 long + 40 short (Stage 39 plan D1).
                mandate=PodMandate(
                    max_names=80, max_gross=0.50, min_horizon_days=21, max_horizon_days=63
                ),
                systematic=SystematicPodConfig(),
                view_basis="sector_relative",
            ),
            "statarb": pod(
                "Stat-Arb",
                0.15,
                "daily",
                "sp500",
                # Spec §8: days-weeks; 0.30 gross = the 15% risk budget x 200%; 80 names = the
                # two legs of `quant.statarb.max_pairs` (40) pairs (Stage 39 plan D1, R8).
                mandate=PodMandate(
                    max_names=80, max_gross=0.30, min_horizon_days=1, max_horizon_days=63
                ),
                statarb=StatArbPodConfig(),
            ),
            "global_macro": pod(
                "Global Macro",
                0.20,
                "weekly",
                "macro_etfs",
                # Spec §8: weeks-months; 0.40 gross = the 20% risk budget x 200%; about 30
                # liquid ETFs (Stage 40 plan, mandates).
                mandate=PodMandate(
                    max_names=30, max_gross=0.40, min_horizon_days=21, max_horizon_days=126
                ),
                global_macro=GlobalMacroPodConfig(),
            ),
            "event_driven": pod(
                "Event-Driven",
                0.10,
                "event",
                "sp500",
                # Spec §8: days; 0.20 gross = the 10% risk budget x 200%; at most 1.5% of NAV
                # per name (the brief; Stage 40 plan D2).
                mandate=PodMandate(
                    max_names=40,
                    max_gross=0.20,
                    min_horizon_days=1,
                    max_horizon_days=63,
                    max_weight=0.015,
                ),
                event_driven=EventDrivenPodConfig(),
            ),
        }
    )


class UniverseConfig(_Frozen):
    """A named universe: either an index (membership resolved point-in-time by Stage 08)
    or a static ticker list."""

    description: str
    index: str | None = None
    tickers: tuple[str, ...] = ()

    @model_validator(mode="after")
    def _index_xor_tickers(self) -> Self:
        if (self.index is None) == (not self.tickers):
            raise ValueError("exactly one of index or tickers must be set")
        duplicates = sorted({t for t in self.tickers if self.tickers.count(t) > 1})
        if duplicates:
            raise ValueError(f"duplicate tickers: {', '.join(duplicates)}")
        return self


_MACRO_ETFS = (
    "SPY",
    "QQQ",
    "IWM",
    "EFA",
    "EEM",
    "XLB",
    "XLC",
    "XLE",
    "XLF",
    "XLI",
    "XLK",
    "XLP",
    "XLRE",
    "XLU",
    "XLV",
    "XLY",
    "TLT",
    "IEF",
    "SHY",
    "LQD",
    "HYG",
    "GLD",
    "SLV",
    "USO",
    "DBC",
    "UUP",
    "FXE",
    "FXY",
    "VNQ",
    "BIL",
)


_UniverseMap = FrozenMap[str, UniverseConfig]


def _default_universes() -> FrozenDict[str, UniverseConfig]:
    return FrozenDict(
        {
            "sp500": UniverseConfig(
                description="S&P 500 constituents (point-in-time membership from Stage 08)",
                index="SP500",
            ),
            "macro_etfs": UniverseConfig(
                description="Liquid macro ETFs: regions, sectors, rates, credit, commodities, FX",
                tickers=_MACRO_ETFS,
            ),
        }
    )


class DataProviders(_Frozen):
    """Which provider serves each data family."""

    prices: Literal["yfinance", "alpaca"] = "yfinance"
    fundamentals: Literal["sec_edgar"] = "sec_edgar"
    macro: Literal["fred"] = "fred"
    news: Literal["alpaca", "yahoo"] = "alpaca"


class PriceDataConfig(_Frozen):
    """Daily price fetching and checks (Stage 07).

    `batch_size` symbols per vendor request; a failed request is retried `max_retries` times,
    waiting `backoff_seconds` (doubling each retry); `min_request_interval_seconds` is the pause
    between vendor requests (rate limit); `request_timeout_seconds` bounds one HTTP request.
    `alpaca_feed` is the Alpaca data feed (`iex` on the free tier). `adj_mismatch_tolerance`
    is the fraction above which our recomputed adjusted close and the vendor's are recorded
    as a mismatch (0.005 = 0.5%). `memo_size` bounds the yfinance adapter's memo of downloaded
    (symbol, window) bar sets; the least recently used is dropped first. `yahoo_no_data_file`
    lists symbols Yahoo has no bars for, which the yfinance adapter does not request;
    `reused_tickers_file` lists former members whose ticker a later company took, with the
    last date their bars belong to the member (both relative to the repo root).
    """

    batch_size: Annotated[int, Field(gt=0)] = 50
    max_retries: Annotated[int, Field(ge=0)] = 3
    backoff_seconds: _NonNeg = 1.0
    min_request_interval_seconds: _NonNeg = 0.5
    request_timeout_seconds: Annotated[float, Field(gt=0)] = 30.0
    alpaca_feed: Literal["iex", "sip"] = "iex"
    alpaca_data_url: str = "https://data.alpaca.markets"
    adj_mismatch_tolerance: _OpenFrac = 0.005
    memo_size: Annotated[int, Field(gt=0)] = 1000
    yahoo_no_data_file: Path = Path("config/yahoo_no_data.yaml")
    reused_tickers_file: Path = Path("config/reused_tickers.yaml")


class TradableConfig(_Frozen):
    """Liquidity filters of `Universe.tradable` (Stage 08), computed from bars known before
    the decision cutoff.

    `min_price`: last raw close, USD. `min_adv_usd`: average daily dollar volume (mean of raw
    close x volume) over the last `adv_window_days` bars, USD. `min_history_days`: bars of
    history. `max_stale_sessions`: how many sessions the last bar may lag the latest session
    whose bar is known (a name that stopped trading drops out).
    """

    min_price: Annotated[float, Field(gt=0)] = 5.0
    min_adv_usd: _NonNeg = 20_000_000.0
    adv_window_days: Annotated[int, Field(gt=0)] = 20
    min_history_days: Annotated[int, Field(gt=0)] = 252
    max_stale_sessions: Annotated[int, Field(ge=0)] = 5

    @model_validator(mode="after")
    def _history_covers_adv_window(self) -> Self:
        if self.min_history_days < self.adv_window_days:
            raise ValueError(
                f"min_history_days ({self.min_history_days}) must be at least "
                f"adv_window_days ({self.adv_window_days})"
            )
        return self


class ReferenceDataConfig(_Frozen):
    """Where the universe reference data comes from (Stage 08).

    The two URLs are the Wikipedia pages holding the S&P 500 constituents table and change
    log; `user_agent` is sent with every request (Wikimedia's robot policy wants a
    descriptive one); `request_timeout_seconds` bounds one HTTP request. `ticker_changes_file`
    is the manual ticker-rename list, `known_anomalies_file` the reviewed change-log
    anomalies (logged at info, not as warnings) and `former_sectors_file` the reviewed GICS
    sectors of former members (the constituents page lists current members only), all
    relative to the repo root and not resolved here.
    """

    sp500_constituents_url: str = "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies"
    sp500_changes_url: str = "https://en.wikipedia.org/wiki/Historical_components_of_the_S%26P_500"
    user_agent: str = "AtlasCapital/0.1 (research and paper-trading simulator)"
    request_timeout_seconds: Annotated[float, Field(gt=0)] = 30.0
    ticker_changes_file: Path = Path("config/ticker_changes.yaml")
    known_anomalies_file: Path = Path("config/membership_anomalies.yaml")
    former_sectors_file: Path = Path("config/former_sectors.yaml")


class FundamentalsConfig(_Frozen):
    """SEC EDGAR fundamentals (Stage 09).

    URLs are templates: `{cik:010d}` is the zero-padded CIK, `{name}` a submissions history
    file name. `max_requests_per_second` is the client's rate limit (the SEC allows at most 10);
    `request_timeout_seconds` bounds one HTTP request; a failed request is retried
    `max_retries` times, waiting `backoff_seconds` (doubling). `xbrl_map_file` is the concept
    map, relative to the repo root and not resolved here. Durations, in days, of a fiscal
    quarter (`quarter_days`) and a fiscal year (`annual_days`) are inclusive ranges that admit
    52/53-week years; a metric whose period ended more than `max_staleness_days` before the
    as-of day is not used. `cik_overrides_file` lists verified CIKs of former S&P 500 members
    (relative to the repo root, not resolved here). `filing_index_url` and
    `filing_document_url` locate a filing's document list and its documents in the EDGAR
    archive: `{cik}` is the unpadded CIK, `{folder}` the accession number without dashes,
    `{accn}` the accession number, `{name}` a document's file name (Stage 29 follow-up 2).
    """

    company_tickers_url: str = "https://www.sec.gov/files/company_tickers.json"
    companyfacts_url: str = "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json"
    submissions_url: str = "https://data.sec.gov/submissions/CIK{cik:010d}.json"
    submissions_page_url: str = "https://data.sec.gov/submissions/{name}"
    max_requests_per_second: Annotated[float, Field(gt=0, le=10)] = 10.0
    request_timeout_seconds: Annotated[float, Field(gt=0)] = 30.0
    max_retries: Annotated[int, Field(ge=0)] = 3
    backoff_seconds: _NonNeg = 1.0
    xbrl_map_file: Path = Path("config/xbrl_map.yaml")
    quarter_days: tuple[int, int] = (80, 100)
    annual_days: tuple[int, int] = (350, 380)
    max_staleness_days: Annotated[int, Field(gt=0)] = 400
    cik_overrides_file: Path = Path("config/cik_overrides.yaml")
    filing_index_url: str = (
        "https://www.sec.gov/Archives/edgar/data/{cik}/{folder}/{accn}-index.htm"
    )
    filing_document_url: str = "https://www.sec.gov/Archives/edgar/data/{cik}/{folder}/{name}"

    @model_validator(mode="after")
    def _check(self) -> Self:
        for name in ("companyfacts_url", "submissions_url"):
            if "{cik" not in getattr(self, name):
                raise ValueError(f"{name} must contain a {{cik:010d}} placeholder")
        for name, fields in (
            ("filing_index_url", ("{cik}", "{folder}", "{accn}")),
            ("filing_document_url", ("{cik}", "{folder}", "{name}")),
        ):
            missing = [f for f in fields if f not in getattr(self, name)]
            if missing:
                raise ValueError(f"{name} must contain the placeholders {missing}")
        if "{name}" not in self.submissions_page_url:
            raise ValueError("submissions_page_url must contain a {name} placeholder")
        for name in ("quarter_days", "annual_days"):
            low, high = getattr(self, name)
            if not 0 < low <= high:
                raise ValueError(f"{name} must be an increasing range of positive days")
        if self.quarter_days[1] >= self.annual_days[0]:
            raise ValueError("quarter_days must end before annual_days starts")
        return self


class MacroConfig(_Frozen):
    """FRED / ALFRED macro data (Stage 10).

    `api_url` is the FRED API base; `max_requests_per_second` the client's rate limit (FRED
    allows 120 requests per minute); `request_timeout_seconds` bounds one HTTP request; a failed
    request is retried `max_retries` times, waiting `backoff_seconds` (doubling). `series_file`
    is the series catalog, relative to the repo root and not resolved here. Ingestion reads
    observations dated from `observation_start` and every vintage from `vintage_start` (FRED's
    earliest date, 1776-07-04, means all vintages), at most `max_vintage_dates_per_request`
    vintages per request (FRED's JSON limit is 2000) and `page_limit` rows per page (FRED's
    maximum is 100000).

    Point in time: a market series' value is available `market_lag_days` calendar days after
    its observation date at `market_available_time` (naive, America/New_York; keep it before
    `calendar.decision_time`, since a value is known only strictly before the cutoff).
    Transforms find a lagged value at most `transform_lag_tolerance_days` days before the
    target date; the z-score uses a trailing window of `zscore_window_years` years and needs
    `zscore_min_years` years of history.
    """

    api_url: str = "https://api.stlouisfed.org/fred"
    max_requests_per_second: Annotated[float, Field(gt=0, le=2)] = 2.0
    request_timeout_seconds: Annotated[float, Field(gt=0)] = 30.0
    max_retries: Annotated[int, Field(ge=0)] = 3
    backoff_seconds: _NonNeg = 1.0
    series_file: Path = Path("config/macro.yaml")
    observation_start: date = date(2000, 1, 1)
    vintage_start: date = date(1776, 7, 4)
    max_vintage_dates_per_request: Annotated[int, Field(ge=2, le=2000)] = 2000
    page_limit: Annotated[int, Field(ge=1, le=100_000)] = 100_000
    market_lag_days: Annotated[int, Field(ge=1)] = 1
    market_available_time: time = time(6, 0)
    transform_lag_tolerance_days: Annotated[int, Field(ge=0)] = 7
    zscore_window_years: Annotated[int, Field(gt=0)] = 10
    zscore_min_years: Annotated[int, Field(gt=0)] = 5

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.market_available_time.tzinfo is not None:
            raise ValueError("market_available_time must be naive (it is read in New York)")
        if self.zscore_min_years > self.zscore_window_years:
            raise ValueError("zscore_min_years must not exceed zscore_window_years")
        return self


class NewsConfig(_Frozen):
    """Company and market news (Stage 11).

    Alpaca: `alpaca_news_url` is the news endpoint; `page_limit` articles per page (Alpaca's
    maximum is 50); `symbols_per_request` tickers per request; a failed request is retried
    `max_retries` times, waiting `backoff_seconds` (doubling); `min_request_interval_seconds`
    is the pause between requests (the free tier allows 200 per minute);
    `request_timeout_seconds` bounds one HTTP request. Yahoo: `yahoo_max_items` articles asked
    per symbol (recent news only). Summaries are cut to `max_summary_chars` characters.

    Query: two articles are the same story when published at most `dedup_window_hours` apart
    and their content hashes match or their headlines score at least `fuzzy_threshold` (0-100,
    rapidfuzz ratio). An article with more than `roundup_max_symbols` tags is a roundup and is
    dropped unless its headline names the ticker. Relevance is `headline_relevance` when the
    headline names the ticker and `symbols_relevance` when it is only tagged. Market-wide news
    is untagged news or news tagged with one of `market_symbols`. `lookback_days` and `limit`
    are the query defaults (calendar days before the cutoff; articles returned).
    """

    alpaca_news_url: str = "https://data.alpaca.markets/v1beta1/news"
    page_limit: Annotated[int, Field(ge=1, le=50)] = 50
    symbols_per_request: Annotated[int, Field(ge=1)] = 50
    max_retries: Annotated[int, Field(ge=0)] = 3
    backoff_seconds: _NonNeg = 1.0
    min_request_interval_seconds: _NonNeg = 0.3
    request_timeout_seconds: Annotated[float, Field(gt=0)] = 30.0
    yahoo_max_items: Annotated[int, Field(ge=1)] = 20
    max_summary_chars: Annotated[int, Field(ge=1)] = 1000
    dedup_window_hours: Annotated[float, Field(gt=0)] = 48.0
    fuzzy_threshold: Annotated[float, Field(ge=0, le=100)] = 92.0
    roundup_max_symbols: Annotated[int, Field(ge=1)] = 10
    headline_relevance: Annotated[float, Field(gt=0)] = 1.0
    symbols_relevance: Annotated[float, Field(gt=0)] = 0.5
    market_symbols: tuple[str, ...] = ("SPY", "QQQ")
    lookback_days: Annotated[int, Field(ge=1)] = 14
    limit: Annotated[int, Field(ge=1)] = 50

    @field_validator("market_symbols", mode="after")
    @classmethod
    def _normalise_market_symbols(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        symbols = tuple(normalize_symbol(s) for s in value)
        if not symbols:
            raise ValueError("market_symbols must name at least one symbol")
        if len(set(symbols)) != len(symbols):
            raise ValueError(f"duplicate market_symbols: {list(symbols)}")
        return symbols

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.symbols_relevance >= self.headline_relevance:
            raise ValueError("symbols_relevance must be below headline_relevance")
        return self


class EventsConfig(_Frozen):
    """Corporate and macro events (Stage 12).

    `macro_calendar_file` holds the FOMC meetings and the FRED release definitions (relative to
    the repo root, not resolved here). Earnings dates come from EDGAR filings filed from
    `history_start` on; a 10-Q/10-K is an earnings event only if no 8-K item 2.02 was accepted
    in the `periodic_match_days` calendar days before it. `upcoming_earnings` names the
    optional provider of scheduled dates (`yahoo`, or `none`); its failed requests are retried
    `max_retries` times, waiting `backoff_seconds` (doubling), with
    `min_request_interval_seconds` between requests.

    Queries: a scheduled earnings date is dropped once an actual earnings event of the symbol
    on or after `scheduled_date - scheduled_match_days` (calendar days) is known. Reactions span
    `reaction_days` sessions from the reaction session and are measured against
    `reaction_benchmark`. `horizon_days` (calendar days after the as-of day) and `past_n`
    (events returned) are the query defaults. With `estimate_earnings`, a symbol without a
    current scheduled date gets an estimated next earnings date: a known actual earnings date
    plus 52 weeks that falls more than `estimate_min_gap_days` calendar days after its latest
    known actual event.
    """

    macro_calendar_file: Path = Path("config/macro_calendar.yaml")
    history_start: date = date(2015, 1, 1)
    periodic_match_days: Annotated[int, Field(ge=1)] = 60
    upcoming_earnings: Literal["yahoo", "none"] = "yahoo"
    max_retries: Annotated[int, Field(ge=0)] = 3
    backoff_seconds: _NonNeg = 1.0
    min_request_interval_seconds: _NonNeg = 0.5
    scheduled_match_days: Annotated[int, Field(ge=0)] = 10
    reaction_days: Annotated[int, Field(ge=1)] = 3
    reaction_benchmark: str = "SPY"
    horizon_days: Annotated[int, Field(ge=1)] = 14
    past_n: Annotated[int, Field(ge=1)] = 8
    estimate_earnings: bool = True
    estimate_min_gap_days: Annotated[int, Field(ge=1)] = 20

    @field_validator("reaction_benchmark", mode="after")
    @classmethod
    def _normalise_benchmark(cls, value: str) -> str:
        return normalize_symbol(value)


class SocialConfig(_Frozen):
    """Optional social-media posts (Stage 12), off unless `enabled`.

    `providers` are fetched in order (`stocktwits`, `reddit`); StockTwits streams come from
    `stocktwits_url`, Reddit searches of `reddit_subreddits` from `reddit_url`. Each request asks
    for at most `max_items` posts (Reddit's maximum is 100) and sends `user_agent`; a failed
    request is retried `max_retries` times, waiting `backoff_seconds` (doubling), with
    `min_request_interval_seconds` between requests and `request_timeout_seconds` per request.
    `lookback_days` (calendar days before the cutoff) and `limit` (posts returned) are the query
    defaults.
    """

    enabled: bool = False
    providers: tuple[Literal["stocktwits", "reddit"], ...] = ("stocktwits", "reddit")
    stocktwits_url: str = "https://api.stocktwits.com/api/2/streams/symbol"
    reddit_url: str = "https://www.reddit.com"
    reddit_subreddits: Annotated[tuple[str, ...], Field(min_length=1)] = (
        "wallstreetbets",
        "stocks",
        "investing",
    )
    max_items: Annotated[int, Field(ge=1, le=100)] = 100
    lookback_days: Annotated[int, Field(ge=1)] = 7
    limit: Annotated[int, Field(ge=1)] = 50
    max_retries: Annotated[int, Field(ge=0)] = 3
    backoff_seconds: _NonNeg = 1.0
    min_request_interval_seconds: _NonNeg = 1.0
    request_timeout_seconds: Annotated[float, Field(gt=0)] = 30.0
    user_agent: str = "AtlasCapital/0.1 (research and paper-trading simulator)"

    @model_validator(mode="after")
    def _check(self) -> Self:
        if len(set(self.providers)) != len(self.providers):
            raise ValueError(f"duplicate providers: {list(self.providers)}")
        if not self.user_agent.strip():
            raise ValueError("user_agent must not be blank")
        return self


class SentimentConfig(_Frozen):
    """Numeric news sentiment (Stage 12).

    `lexicon_file` is the Loughran-McDonald word list (`word,category`; relative to the repo
    root, not resolved here), built from the master dictionary at `lexicon_url` by
    `download_lm_lexicon`. A positive word with a negation among the `negation_window` words
    before it is not counted. The per-symbol score weights each article by its relevance and
    by `0.5 ** (age / half_life_days)` (age in days before the cutoff), over the articles of the
    last `lookback_days` calendar days (at most `max_articles`); `daily_days` is the default
    length of the daily series, in sessions. `social` configures the optional social posts.
    """

    lexicon_file: Path = Path("data/reference/lm_lexicon.csv")
    lexicon_url: str = (
        "https://drive.usercontent.google.com/download?id=1iq2RUf8qGFEAk1g8wQntP3habOnR3fXF"
        "&export=download&confirm=t"
    )
    negation_window: Annotated[int, Field(ge=0)] = 3
    half_life_days: Annotated[float, Field(gt=0)] = 3.0
    lookback_days: Annotated[int, Field(ge=1)] = 14
    max_articles: Annotated[int, Field(ge=1)] = 500
    daily_days: Annotated[int, Field(ge=1)] = 90
    social: SocialConfig = Field(default_factory=SocialConfig)


_SeverityName = Literal["info", "warning", "critical"]


class QualitySeverities(_Frozen):
    """Severity of each data quality check (Stage 13). A `critical` issue blocks its symbol
    (or macro series) in `DataView` on the report's day; `warning` and `info` are reported
    only."""

    missing_sessions: _SeverityName = "warning"
    stale_price: _SeverityName = "critical"
    return_outlier: _SeverityName = "warning"
    ohlc_inconsistent: _SeverityName = "critical"
    nonpositive_price: _SeverityName = "critical"
    split_mismatch: _SeverityName = "critical"
    fundamentals_jump: _SeverityName = "warning"
    macro_gap: _SeverityName = "warning"
    vendor_mix: _SeverityName = "warning"
    fundamentals_period_after_filing: _SeverityName = "warning"


class FrequencyDays(_Frozen):
    """A number of calendar days per observation frequency of a macro series."""

    daily: Annotated[int, Field(gt=0)]
    weekly: Annotated[int, Field(gt=0)]
    monthly: Annotated[int, Field(gt=0)]
    quarterly: Annotated[int, Field(gt=0)]
    annual: Annotated[int, Field(gt=0)]


class QualityConfig(_Frozen):
    """Data quality checks run by `atlas.data.quality.quality_report` (Stage 13).

    A report covers the last `window_sessions` sessions whose bars are known at the as-of
    cutoff. `stale_min_sessions`: consecutive unchanged closes (each bar with volume > 0)
    that make a stale price, for a symbol whose median nonzero daily close change in the
    window is at least `stale_min_move_ticks` ticks of `tick_size` USD. A return outlier is a
    simple daily return whose magnitude exceeds `outlier_sigma` times the standard deviation
    of the previous `outlier_vol_window` returns (at least `outlier_min_returns` of them),
    floored at `outlier_min_daily_vol` (a daily fraction). An outlier on a session without a
    corporate action whose gross move is within `split_ratio_tolerance` (relative) of `1/k` or
    `k` for a ratio `k` in `split_ratios` is an unrecorded split. `fundamentals_jump_ratio`: quarter
    over quarter change factor of a fundamental value that is flagged (either way). Macro
    series: `macro_max_gap_days` between consecutive observations and `macro_max_age_days`
    of the last observation on the as-of day, by inferred frequency (calendar days).
    """

    window_sessions: Annotated[int, Field(ge=1)] = 21
    stale_min_sessions: Annotated[int, Field(ge=2)] = 5
    tick_size: Annotated[float, Field(gt=0)] = 0.01
    stale_min_move_ticks: Annotated[float, Field(ge=0)] = 2.0
    outlier_sigma: Annotated[float, Field(gt=0)] = 8.0
    outlier_vol_window: Annotated[int, Field(ge=2)] = 63
    outlier_min_returns: Annotated[int, Field(ge=2)] = 20
    outlier_min_daily_vol: _NonNeg = 0.005
    split_ratios: Annotated[tuple[Annotated[float, Field(gt=1)], ...], Field(min_length=1)] = (
        2.0,
        3.0,
        4.0,
        5.0,
        8.0,
        10.0,
        15.0,
        20.0,
        1.5,
    )
    split_ratio_tolerance: Annotated[float, Field(gt=0, lt=0.2)] = 0.03
    fundamentals_jump_ratio: Annotated[float, Field(gt=1)] = 10.0
    macro_max_gap_days: FrequencyDays = Field(
        default_factory=lambda: FrequencyDays(
            daily=7, weekly=14, monthly=45, quarterly=135, annual=400
        )
    )
    macro_max_age_days: FrequencyDays = Field(
        default_factory=lambda: FrequencyDays(
            daily=10, weekly=21, monthly=100, quarterly=230, annual=550
        )
    )
    severity: QualitySeverities = Field(default_factory=QualitySeverities)

    @model_validator(mode="after")
    def _vol_window_covers_minimum(self) -> Self:
        if self.outlier_vol_window < self.outlier_min_returns:
            raise ValueError(
                f"outlier_vol_window ({self.outlier_vol_window}) must be at least "
                f"outlier_min_returns ({self.outlier_min_returns})"
            )
        return self


class ViewConfig(_Frozen):
    """`DataView` settings (Stage 13): `cache_size` is the number of results kept in the LRU
    cache shared by a view and the views `advance` creates from it. `fundamentals_cache_size`
    is the number of (symbol, known facts) concept-value sets kept across as-of days."""

    cache_size: Annotated[int, Field(ge=1)] = 256
    fundamentals_cache_size: Annotated[int, Field(ge=1)] = 5000


class SyncWorkers(_Frozen):
    """Threads in each provider's pool during a sync (Stage 14). Request rates are still
    bounded by each client's own throttle, shared by its threads. `yahoo` should stay 1:
    yfinance keeps module-level state and is not thread-safe. `local` runs lake-only steps."""

    yahoo: Annotated[int, Field(ge=1)] = 1
    sec: Annotated[int, Field(ge=1)] = 4
    fred: Annotated[int, Field(ge=1)] = 2
    alpaca: Annotated[int, Field(ge=1)] = 2
    wikipedia: Annotated[int, Field(ge=1)] = 1
    local: Annotated[int, Field(ge=1)] = 1


class FilingTextConfig(_Frozen):
    """Text of SEC filings (Stage 29 follow-ups 2 and 3): the MD&A of each filing of `forms`
    (10-K Item 7, 10-Q Part I Item 2) filed on or after `since`. A section shorter than
    `min_mda_chars` characters is not taken for an MD&A (it points to an exhibit or holds
    nothing usable); one shorter than `short_mda_chars` gives way to a longer section under a
    later MD&A heading of the same document, or to a longer exhibit MD&A when it points to the
    annual report (it is a page of pointers). The documents come from the EDGAR archive
    (`data.fundamentals.filing_*_url`) through the same rate-limited client."""

    forms: Annotated[
        tuple[Annotated[str, Field(min_length=1, pattern=r"\S")], ...], Field(min_length=1)
    ] = ("10-K", "10-Q")
    since: date = date(2015, 1, 1)
    min_mda_chars: Annotated[int, Field(ge=1)] = 1000
    short_mda_chars: Annotated[int, Field(ge=1)] = 15000


class SyncChunks(_Frozen):
    """Keys (symbols, or macro series ids) per sync chunk, per step (Stage 14). The checkpoint
    is written after each chunk, so smaller chunks lose less work when a run stops."""

    prices: Annotated[int, Field(ge=1)] = 50
    fundamentals: Annotated[int, Field(ge=1)] = 20
    macro: Annotated[int, Field(ge=1)] = 2
    news: Annotated[int, Field(ge=1)] = 50
    earnings: Annotated[int, Field(ge=1)] = 20
    upcoming: Annotated[int, Field(ge=1)] = 50
    social: Annotated[int, Field(ge=1)] = 20
    filing_text: Annotated[int, Field(ge=1)] = 10


class SyncConfig(_Frozen):
    """The data sync and backfill (`atlas data sync|update`, Stage 14).

    `default_start` is the first date of a sync without `--from`. `state_file` is the resume
    checkpoint, relative to the lake root. Windowed datasets re-fetch `update_overlap_days`
    calendar days before a key's covered end (late vendor corrections); a key the vendor had
    no data for over its whole covered history (`empty`, e.g. a delisted name) is asked again
    for new days only once its last check is `empty_retry_days` days old. News is fetched and
    checkpointed in windows of `news_window_days` calendar days, news scoring in windows of
    `sentiment_window_days`. `status` counts a symbol as having enough price history when its
    first and last bars are `status_min_price_years` years apart. `universe` is the index
    universe whose members (at any time in the window) are synced. `archive_raw` keeps every
    price and news answer as it arrived under the lake's `raw/<vendor>/` (`atlas.data.archive`).
    """

    default_start: date = date(2015, 1, 1)
    state_file: Path = Path("cache/sync_state.json")
    update_overlap_days: Annotated[int, Field(ge=0)] = 5
    empty_retry_days: Annotated[int, Field(ge=0)] = 30
    news_window_days: Annotated[int, Field(ge=1)] = 90
    sentiment_window_days: Annotated[int, Field(ge=1)] = 365
    status_min_price_years: Annotated[float, Field(gt=0)] = 8.0
    universe: Annotated[str, Field(min_length=1)] = "sp500"
    archive_raw: bool = True
    workers: SyncWorkers = Field(default_factory=SyncWorkers)
    chunk_size: SyncChunks = Field(default_factory=SyncChunks)

    @field_validator("state_file")
    @classmethod
    def _relative_state_file(cls, value: Path) -> Path:
        if value.is_absolute():
            raise ValueError("state_file must be relative to the lake root")
        return value


class DataConfig(_Frozen):
    """Data settings. `lake_path` is relative to the repo root and is not resolved here."""

    lake_path: Path = Path("data")
    providers: DataProviders = Field(default_factory=DataProviders)
    prices: PriceDataConfig = Field(default_factory=PriceDataConfig)
    reference: ReferenceDataConfig = Field(default_factory=ReferenceDataConfig)
    fundamentals: FundamentalsConfig = Field(default_factory=FundamentalsConfig)
    filing_text: FilingTextConfig = Field(default_factory=FilingTextConfig)
    macro: MacroConfig = Field(default_factory=MacroConfig)
    news: NewsConfig = Field(default_factory=NewsConfig)
    events: EventsConfig = Field(default_factory=EventsConfig)
    sentiment: SentimentConfig = Field(default_factory=SentimentConfig)
    quality: QualityConfig = Field(default_factory=QualityConfig)
    view: ViewConfig = Field(default_factory=ViewConfig)
    sync: SyncConfig = Field(default_factory=SyncConfig)
    tradable: TradableConfig = Field(default_factory=TradableConfig)
    universes: _UniverseMap = Field(default_factory=_default_universes)


class LLMTiers(_Frozen):
    """Model id per tier for the default, OpenAI-compatible provider (DeepSeek; spec §11)."""

    deep: Annotated[str, Field(min_length=1)] = "deepseek-v4-pro"
    quick: Annotated[str, Field(min_length=1)] = "deepseek-flash"


class AnthropicTiers(_Frozen):
    """Model id per tier when `llm.provider` is `anthropic` (the optional provider; spec §11)."""

    deep: Annotated[str, Field(min_length=1)] = "claude-opus-5-5"
    quick: Annotated[str, Field(min_length=1)] = "claude-haiku-5-5"


LLMTier = Literal["quick", "deep"]
"""The two model tiers: `quick` (cheap, fast) and `deep` (long-form reasoning)."""

_ThinkingMode = Literal["enabled", "disabled", "omit"]


class LLMThinking(_Frozen):
    """Reasoning mode per tier, sent by the OpenAI-compatible provider as `thinking: {type}`;
    `omit` sends nothing (for servers without the field). The Anthropic provider ignores it:
    current Claude models always reason."""

    quick: _ThinkingMode = "disabled"
    deep: _ThinkingMode = "enabled"


class LLMOutputTokens(_Frozen):
    """The output token cap of one call per tier when its caller names none (Stage 33 D16),
    reasoning tokens included. A reasoning model spends its output tokens on thinking before it
    answers, so the deep tier needs more room; the quick tier keeps Stage 24's 8000 (its
    recorded answers keep their cache keys). Each is at most `budgets.per_agent_call_max_tokens`.
    """

    quick: Annotated[int, Field(gt=0)] = 8000
    deep: Annotated[int, Field(gt=0)] = 32000


class LLMRetry(_Frozen):
    """Retries of a rate-limited, 5xx, timed-out or dropped LLM call. The wait before retry
    `n` (1-based) is `backoff_seconds * 2**(n-1)` seconds, at most `max_backoff_seconds`, and
    never less than the server's `Retry-After`.

    `outage_failures` transient failures in a row (across one gateway's calls; a rate limit
    with a `Retry-After` does not count) mark the vendor down: for `outage_cooldown_seconds`
    every call fails at once, without calling the provider or waiting. 0 turns this off."""

    max_retries: Annotated[int, Field(ge=0)] = 3
    backoff_seconds: _NonNeg = 1.0
    max_backoff_seconds: _NonNeg = 30.0
    outage_failures: Annotated[int, Field(ge=0)] = 8
    outage_cooldown_seconds: Annotated[float, Field(gt=0)] = 300.0

    @model_validator(mode="after")
    def _cap_not_below_base(self) -> Self:
        if self.max_backoff_seconds < self.backoff_seconds:
            raise ValueError(
                f"max_backoff_seconds ({self.max_backoff_seconds}) must not be below "
                f"backoff_seconds ({self.backoff_seconds})"
            )
        return self


_Weekday = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


class PriceWindow(_Frozen):
    """Rates that replace a model's base rates from `start` (inclusive) to `end` (exclusive),
    naive times read in UTC, on the listed weekdays. Rates are USD per 1M tokens."""

    days: Annotated[tuple[_Weekday, ...], Field(min_length=1)]
    start: time
    end: time
    input: _NonNeg
    cached_input: _NonNeg | None = None
    cache_write: _NonNeg | None = None
    output: _NonNeg

    @model_validator(mode="after")
    def _start_before_end(self) -> Self:
        if self.start.tzinfo is not None or self.end.tzinfo is not None:
            raise ValueError("start and end must be naive times (they are read in UTC)")
        if self.start >= self.end:
            raise ValueError(f"start ({self.start}) must be before end ({self.end})")
        return self


class ModelPrice(_Frozen):
    """Price of one model in USD per 1M tokens.

    `input` is uncached prompt tokens, `cached_input` prompt tokens read from the provider's
    cache, `cache_write` prompt tokens written to it, `output` generated tokens (reasoning
    included). A missing `cached_input` or `cache_write` is charged at `input`. `windows`
    override all four rates during their UTC hours (the first matching window wins); outside
    them the base rates apply.
    """

    input: _NonNeg
    cached_input: _NonNeg | None = None
    cache_write: _NonNeg | None = None
    output: _NonNeg
    windows: tuple[PriceWindow, ...] = ()


_WEEKDAYS: tuple[_Weekday, ...] = ("mon", "tue", "wed", "thu", "fri")


def _deepseek_peak(input: float, cached_input: float, output: float) -> tuple[PriceWindow, ...]:
    """DeepSeek's peak hours (01:00-04:00 and 06:00-10:00 UTC, Monday to Friday)."""
    return tuple(
        PriceWindow(
            days=_WEEKDAYS,
            start=start,
            end=end,
            input=input,
            cached_input=cached_input,
            output=output,
        )
        for start, end in ((time(1, 0), time(4, 0)), (time(6, 0), time(10, 0)))
    )


def _default_prices() -> FrozenDict[str, ModelPrice]:
    """Prices checked on 2026-11-09 (DeepSeek pricing page; Claude via the claude-api skill)."""
    return FrozenDict(
        {
            "deepseek-flash": ModelPrice(
                input=0.15,
                cached_input=0.003,
                output=0.6,
                windows=_deepseek_peak(0.3, 0.006, 1.2),
            ),
            "deepseek-v4-pro": ModelPrice(
                input=0.66,
                cached_input=0.022,
                output=1.98,
                windows=_deepseek_peak(1.32, 0.044, 3.96),
            ),
            "claude-opus-5-5": ModelPrice(
                input=4.0, cached_input=0.2, cache_write=5.0, output=20.0
            ),
            "claude-haiku-5-5": ModelPrice(
                input=0.1, cached_input=0.01, cache_write=0.125, output=0.5
            ),
        }
    )


_PriceMap = FrozenMap[str, ModelPrice]


class PromptOverheadTokens(_Frozen):
    """Prompt tokens a vendor may add to a request beyond its wire form, per provider (Codex
    A12): chat-template tokens, the text of its tool-use and structured-output templates. Added
    to the UTF-8 size of the request body in the pre-call upper bound."""

    openai_compatible: Annotated[int, Field(ge=0)] = 1024
    anthropic: Annotated[int, Field(ge=0)] = 2048


class LLMBudgets(_Frozen):
    """LLM spend caps in USD (spec A8) and a per-call output token cap.

    `daily_usd` is per UTC calendar day of the wall clock, `per_run_usd` per `run_id`. Before
    each provider attempt the gateway reserves an upper bound of its cost: the provider's bound
    on the prompt tokens (the request body's UTF-8 bytes plus `prompt_overhead_tokens`) and
    `max_tokens` output tokens, all at the model's highest rates (Codex A12).
    """

    daily_usd: Annotated[float, Field(gt=0)] = 5.0
    per_run_usd: Annotated[float, Field(gt=0)] = 25.0
    per_agent_call_max_tokens: Annotated[int, Field(gt=0)] = 32000
    prompt_overhead_tokens: PromptOverheadTokens = PromptOverheadTokens()


LLMCacheMode = Literal["off", "read_write", "replay_only", "record"]


class LLMCacheConfig(_Frozen):
    """The LLM record/replay cache (Stage 25). `mode`: `off` (no lookup, nothing stored),
    `read_write` (a hit is replayed, a miss is called and stored), `replay_only` (a miss
    raises `CacheMiss`; no provider call ever) or `record` (call, store and replace).
    `compress_min_bytes`: stored request and response bodies of at least this many UTF-8
    bytes are zlib-compressed in DuckDB (`None`: never)."""

    mode: LLMCacheMode = "read_write"
    compress_min_bytes: Annotated[int, Field(ge=1)] | None = 4096

    @field_validator("mode", mode="before")
    @classmethod
    def _yaml_off_is_false(cls, value: object) -> object:
        # YAML 1.1 reads an unquoted `off` as the boolean False.
        return "off" if value is False else value


class LLMConfig(_Frozen):
    """LLM gateway values (Stage 24).

    `provider` picks the client: `openai_compatible` posts to `base_url` (DeepSeek by default,
    spec A2) with the models in `tiers`; `anthropic` uses the official SDK with
    `anthropic_tiers`. `cache` configures the record/replay cache. `request_timeout_seconds`
    bounds one quick-tier HTTP call and `deep_request_timeout_seconds` one deep-tier call (a
    reasoning answer of tens of thousands of tokens takes minutes). `max_output_tokens` is the
    output token cap per tier of a call that names none. `prices` maps a model
    id to its price; every tier model of both providers must have one.
    """

    provider: Literal["anthropic", "openai_compatible"] = "openai_compatible"
    base_url: Annotated[str, Field(pattern=r"^https?://\S+$")] = "https://api.deepseek.com"
    tiers: LLMTiers = Field(default_factory=LLMTiers)
    anthropic_tiers: AnthropicTiers = Field(default_factory=AnthropicTiers)
    thinking: LLMThinking = Field(default_factory=LLMThinking)
    request_timeout_seconds: Annotated[float, Field(gt=0)] = 120.0
    deep_request_timeout_seconds: Annotated[float, Field(gt=0)] = 600.0
    max_output_tokens: LLMOutputTokens = Field(default_factory=LLMOutputTokens)
    retry: LLMRetry = Field(default_factory=LLMRetry)
    budgets: LLMBudgets = Field(default_factory=LLMBudgets)
    cache: LLMCacheConfig = Field(default_factory=LLMCacheConfig)
    prices: _PriceMap = Field(default_factory=_default_prices)

    @model_validator(mode="after")
    def _tier_models_are_priced(self) -> Self:
        tiers: LLMTiers | AnthropicTiers = (
            self.anthropic_tiers if self.provider == "anthropic" else self.tiers
        )
        for model in (tiers.deep, tiers.quick):
            if model not in self.prices:
                raise ValueError(
                    f"model {model!r} has no price in llm.prices; every call must be costed"
                )
        return self

    @model_validator(mode="after")
    def _tier_caps_within_the_budget(self) -> Self:
        cap = self.budgets.per_agent_call_max_tokens
        for tier in ("quick", "deep"):
            tokens = getattr(self.max_output_tokens, tier)
            if tokens > cap:
                raise ValueError(
                    f"llm.max_output_tokens.{tier} ({tokens}) exceeds "
                    f"llm.budgets.per_agent_call_max_tokens ({cap})"
                )
        return self

    def output_tokens_for(self, tier: LLMTier) -> int:
        """The output token cap of a `tier` call whose caller names none (Stage 33 D16)."""
        if tier not in ("quick", "deep"):
            raise ValueError(f"unknown tier {tier!r}; use 'quick' or 'deep'")
        return self.max_output_tokens.deep if tier == "deep" else self.max_output_tokens.quick

    def timeout_for(self, tier: LLMTier) -> float:
        """The HTTP timeout in seconds of one `tier` call (Stage 33 D16)."""
        if tier not in ("quick", "deep"):
            raise ValueError(f"unknown tier {tier!r}; use 'quick' or 'deep'")
        return self.deep_request_timeout_seconds if tier == "deep" else self.request_timeout_seconds

    def model_for(self, tier: LLMTier) -> str:
        """The model id of `tier` for the configured provider."""
        if tier not in ("quick", "deep"):
            raise ValueError(f"unknown tier {tier!r}; use 'quick' or 'deep'")
        tiers: LLMTiers | AnthropicTiers = (
            self.anthropic_tiers if self.provider == "anthropic" else self.tiers
        )
        return tiers.deep if tier == "deep" else tiers.quick


class CostConfig(_Frozen):
    """Simulated trading costs. Spreads in basis points, `impact_k` is the square-root impact
    coefficient, commission in base currency per share, borrow as an annual fraction."""

    half_spread_bps: _NonNeg = 5.0
    impact_k: _NonNeg = 0.1
    commission_per_share: Annotated[Decimal, Field(ge=0)] = Decimal("0")
    borrow_gc_annual: _NonNeg = 0.003


class LessonCurationConfig(_Frozen):
    """How stored lessons are curated (Stage 27); all of it is point-in-time.

    `dedupe_cosine`: a new lesson whose cosine similarity to a lesson of the same scope (the
    agent, or `global`) is strictly above this is a near-duplicate: it is stored only if its
    quality beats the old lesson's effective quality, and then supersedes it.
    `max_per_agent`: at recall, each scope keeps only this many lessons, the best by
    effective quality at `as_of`.
    `half_life_days`: a lesson's effective quality halves every this many days of age (age
    from its `created_at` to the decision cutoff).
    `min_quality`: lessons whose effective quality is below this are not recalled.
    `default_quality`: the quality of a lesson stored without a `quality_score`.
    """

    dedupe_cosine: Annotated[float, Field(gt=0, le=1)] = 0.92
    max_per_agent: Annotated[int, Field(ge=1)] = 50
    half_life_days: Annotated[float, Field(gt=0)] = 180.0
    min_quality: Annotated[float, Field(ge=0, le=1)] = 0.05
    default_quality: Annotated[float, Field(ge=0, le=1)] = 0.5


class MemoryRenderConfig(_Frozen):
    """How memories are shown in prompts (Stage 27): `max_chars` cuts each rendered line."""

    max_chars: Annotated[int, Field(ge=40)] = 240


class MemoryConfig(_Frozen):
    """Agent memory: episodes and lessons, recalled by similarity, point-in-time (Stage 27).

    `index_dir`: the ChromaDB index folder, a path inside the lake.
    `model_dir`: where the local embedding model is downloaded once (`~` is expanded).
    `embedder`: `minilm` (all-MiniLM-L6-v2 in ONNX, 384-d) or `hash` (deterministic hashed
    bag of words; tests and offline use).
    `default_k`: memories recalled when no `k` is given.
    `min_similarity`: memories whose cosine similarity to the query is below this are not
    recalled.
    """

    index_dir: str = "memory/chroma"
    model_dir: Path = Path("~/.cache/atlas/models")
    embedder: Literal["minilm", "hash"] = "minilm"
    default_k: Annotated[int, Field(ge=1)] = 5
    min_similarity: Annotated[float, Field(ge=-1, lt=1)] = 0.3
    lessons: LessonCurationConfig = Field(default_factory=LessonCurationConfig)
    render: MemoryRenderConfig = Field(default_factory=MemoryRenderConfig)

    @field_validator("index_dir")
    @classmethod
    def _index_inside_lake(cls, value: str) -> str:
        path = PurePosixPath(value)
        if not value or path.is_absolute() or ".." in path.parts:
            raise ValueError(f"index_dir must be a path inside the lake, got {value!r}")
        return value


class RedFlagsConfig(_Frozen):
    """Thresholds of the fundamental analyst's red-flag checks (Stage 29); all fractions.

    `accruals_max`: (TTM net income - TTM operating cash flow) / total assets above this is
    flagged. `accruals_jump`: so is a rise of more than this from a year earlier to a
    positive level. `receivables_excess_growth`: receivables growth minus TTM revenue growth
    (year on year) above this is flagged. `debt_growth_min`: negative TTM free cash flow with
    total debt up more than this year on year is flagged. `dilution_max`: a split-adjusted
    share count up more than this year on year is flagged. `going_concern_terms`: an MD&A
    sentence holding all of these phrases (case-insensitive, whole words) is flagged, unless it
    holds one of `going_concern_exclusions` (a standard's wording such as ASU 2014-15's, a
    hypothetical, another party's going concern, a negation; reviewed on every main-lake MD&A,
    10-Ks 2026-11-18, 10-Qs 2026-11-22). `mda_max_age_days`: the latest
    MD&A (a 10-K's or a 10-Q's) is read only when its period ended at most this many days before
    the as-of (a year plus the longest 10-K filing deadline, 90 days, plus slack).
    """

    accruals_max: Annotated[float, Field(gt=0, le=1)] = 0.10
    accruals_jump: Annotated[float, Field(gt=0, le=1)] = 0.05
    receivables_excess_growth: Annotated[float, Field(gt=0)] = 0.15
    debt_growth_min: Annotated[float, Field(ge=0)] = 0.10
    dilution_max: Annotated[float, Field(gt=0)] = 0.05
    going_concern_terms: Annotated[
        tuple[Annotated[str, Field(min_length=1, pattern=r"\S")], ...], Field(min_length=1)
    ] = ("going concern", "substantial doubt")
    going_concern_exclusions: tuple[Annotated[str, Field(min_length=1, pattern=r"\S")], ...] = (
        "whether there",
        "an entity",
        "the entity",
        "a company's",
        "ASU",
        "FASB",
        "Subtopic",
        "no longer",
        "no conditions",
        "no substantial doubt",
        "not raise substantial doubt",
        "if such substantial doubt",
        "their ability",
        "as disclosed by",
        "does not exist",
        "provide certain disclosure",
        "borrower's",
    )
    mda_max_age_days: Annotated[int, Field(gt=0)] = 460


class FundamentalAnalystConfig(_Frozen):
    """The fundamental analyst's tools (Stage 29).

    `summary_quarters`: fiscal quarters (and balances) per line in the fundamentals summary.
    `valuation_years`: years of fiscal quarter ends in a multiple's own history.
    `min_valuation_quarters`: fewest quarters with a value for an own-history comparison.
    `min_sector_names`: fewest sector peers with a value for a percentile or a median.
    `price_tolerance_days`: a quarter end's price is the close of the last session at most
    this many calendar days before it. `share_count_tolerance_days`: its share count is the
    cover-page count dated nearest to it within this many days.
    `red_flags`: thresholds of the red-flag checks.
    """

    summary_quarters: Annotated[int, Field(ge=1, le=40)] = 8
    valuation_years: Annotated[int, Field(ge=1, le=20)] = 5
    min_valuation_quarters: Annotated[int, Field(ge=1)] = 4
    min_sector_names: Annotated[int, Field(ge=1)] = 5
    price_tolerance_days: Annotated[int, Field(ge=0)] = 10
    share_count_tolerance_days: Annotated[int, Field(ge=0)] = 100
    red_flags: RedFlagsConfig = Field(default_factory=RedFlagsConfig)


_StopFraction = Annotated[float, BeforeValidator(reject_bool), Field(gt=0, lt=1)]


class TechnicalAnalystConfig(_Frozen):
    """The technical analyst's tools and report checks (Stage 30).

    `ohlc_sessions`: sessions in the recent OHLC table of the price summary.
    `range_sessions`: sessions of the "52-week" range (252 = one year of sessions).
    `swing_sessions`: windows (sessions, ascending) of the recent swing lows and highs offered
    as support, resistance and stop levels; each at most `range_sessions`.
    `atr_stop_multiples`: multiples k (ascending) of ATR(14) offered as stop distances.
    `min_stop_pct` < `max_stop_pct`: the range a LONG or SHORT signal's `suggested_stop_pct`
    must fall in (fractions of the last close: 0.01 = 1%).
    """

    ohlc_sessions: Annotated[int, Field(ge=1, le=63)] = 10
    range_sessions: Annotated[int, Field(ge=2)] = 252
    swing_sessions: Annotated[tuple[Annotated[int, Field(ge=2)], ...], Field(min_length=1)] = (
        20,
        63,
    )
    atr_stop_multiples: Annotated[
        tuple[Annotated[float, BeforeValidator(reject_bool), Field(gt=0)], ...],
        Field(min_length=1),
    ] = (2.0, 3.0)
    min_stop_pct: _StopFraction = 0.01
    max_stop_pct: _StopFraction = 0.25

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        for name in ("swing_sessions", "atr_stop_multiples"):
            values = getattr(self, name)
            if any(b <= a for a, b in pairwise(values)):
                raise ValueError(f"{name} must be strictly ascending, got {list(values)}")
        if self.swing_sessions[-1] > self.range_sessions:
            raise ValueError(
                f"swing_sessions ({list(self.swing_sessions)}) must not exceed range_sessions "
                f"({self.range_sessions})"
            )
        if self.min_stop_pct >= self.max_stop_pct:
            raise ValueError(
                f"min_stop_pct ({self.min_stop_pct}) must be below max_stop_pct "
                f"({self.max_stop_pct})"
            )
        return self


class NewsAnalystConfig(_Frozen):
    """The news analyst's tools and report checks (Stage 31).

    `lookback_days`: calendar days of company news read (the brief's 14-30). `max_articles`:
    most articles in the company news list. `events_horizon_days`: calendar days ahead of the
    as-of day in which the symbol's own events are listed. `reactions`: past earnings
    reactions listed. `sector_peers`: sector peers whose news is read (the highest ADV
    first); `sector_articles_per_peer` and `sector_articles`: most articles taken from one
    peer and from all of them. `max_catalysts`: most catalysts in a report.
    `empty_news_confidence_cap`: the highest `confidence` (in [0, 1]) of a report written
    without any company article.
    """

    lookback_days: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=90)] = 21
    max_articles: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=100)] = 25
    events_horizon_days: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=365)] = 30
    reactions: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=40)] = 8
    sector_peers: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=50)] = 8
    sector_articles_per_peer: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=20)] = 3
    sector_articles: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=100)] = 10
    max_catalysts: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=50)] = 8
    empty_news_confidence_cap: Annotated[float, BeforeValidator(reject_bool), Field(ge=0, le=1)] = (
        0.2
    )

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.sector_articles_per_peer > self.sector_articles:
            raise ValueError(
                f"sector_articles_per_peer ({self.sector_articles_per_peer}) must not exceed "
                f"sector_articles ({self.sector_articles})"
            )
        return self


class SentimentAnalystConfig(_Frozen):
    """The sentiment analyst's tools and report checks (Stage 32).

    `series_days`: sessions of the daily sentiment history read (the brief's 90 days), the
    as-of day included. `trend_short` < `trend_long` < `series_days`: sessions back of the
    trend's two comparisons (and of the price windows). `series_step`: every how many sessions
    the history is shown. `min_history`: sessions with a score needed before a percentile is
    given. `extreme_percentile`: a percentile at or above it (or at or below one minus it) is
    an extreme reading. `anchor_band`: the largest distance, in score points on [-1, 1], of the
    analyst's score from the numeric baseline without a cited divergence (at least 0.01: the
    texts write scores with two decimals). `articles_shown`:
    articles behind the baseline listed with their scores. `social_lookback_days` (calendar
    days) and `social_limit`: the social posts read when they are enabled
    (`data.sentiment.social`). `no_baseline_confidence_cap`: the highest `confidence` (in
    [0, 1]) of a report written without a baseline.
    """

    series_days: Annotated[int, BeforeValidator(reject_bool), Field(ge=3, le=1000)] = 90
    trend_short: Annotated[int, BeforeValidator(reject_bool), Field(ge=1)] = 5
    trend_long: Annotated[int, BeforeValidator(reject_bool), Field(ge=2)] = 20
    series_step: Annotated[int, BeforeValidator(reject_bool), Field(ge=1)] = 5
    min_history: Annotated[int, BeforeValidator(reject_bool), Field(ge=2)] = 20
    extreme_percentile: Annotated[float, BeforeValidator(reject_bool), Field(gt=0.5, lt=1)] = 0.9
    anchor_band: Annotated[float, BeforeValidator(reject_bool), Field(ge=0.01, le=2)] = 0.3
    articles_shown: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=50)] = 10
    social_lookback_days: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=90)] = 7
    social_limit: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=100)] = 20
    no_baseline_confidence_cap: Annotated[
        float, BeforeValidator(reject_bool), Field(ge=0, le=1)
    ] = 0.2

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if not self.trend_short < self.trend_long < self.series_days:
            raise ValueError(
                f"need trend_short ({self.trend_short}) < trend_long ({self.trend_long}) < "
                f"series_days ({self.series_days})"
            )
        for name in ("series_step", "min_history"):
            if getattr(self, name) > self.series_days:
                raise ValueError(
                    f"{name} ({getattr(self, name)}) must not exceed series_days "
                    f"({self.series_days})"
                )
        return self


DashboardKind = Literal["level", "growth", "change"]
"""How the macro dashboard shows a series (Stage 33): `level` (the value, its changes and the
z-score of the level), `growth` (an index: YoY %, 3-month annualised % and the z-score of the
YoY) or `change` (a stock such as payrolls: the latest period change, its 3-period average and
the z-score of the period change)."""

_DEFAULT_DASHBOARD: Final[dict[str, DashboardKind]] = {
    "DGS3MO": "level",
    "DGS2": "level",
    "DGS10": "level",
    "T10Y2Y": "level",
    "T10Y3M": "level",
    "FEDFUNDS": "level",
    "CPIAUCSL": "growth",
    "CPILFESL": "growth",
    "PCEPILFE": "growth",
    "UNRATE": "level",
    "PAYEMS": "change",
    "ICSA": "level",
    "INDPRO": "growth",
    "RSAFS": "growth",
    "UMCSENT": "level",
    "BAMLH0A0HYM2": "level",
    "BAMLC0A0CM": "level",
    "VIXCLS": "level",
    "DTWEXBGS": "level",
    "NFCI": "level",
    "WALCL": "growth",
    "M2SL": "growth",
}

_PosInt = Annotated[int, BeforeValidator(reject_bool), Field(ge=1)]
_Fraction = Annotated[float, BeforeValidator(reject_bool), Field(ge=0, le=1)]


def _ascending(name: str, values: tuple[int, ...], high: int) -> None:
    if not values:
        raise ValueError(f"{name} must not be empty")
    if any(v < 1 or v > high for v in values):
        raise ValueError(f"{name} must be in 1..{high}, got {values}")
    if any(a >= b for a, b in pairwise(values)):
        raise ValueError(f"{name} must be strictly ascending, got {values}")


class MacroEconomistConfig(_Frozen):
    """The macro economist's tools and outlook checks (Stage 33).

    `dashboard`: the FRED series of `get_macro_dashboard` (ids of the macro catalog, shown in
    this order) and how each is shown (`DashboardKind`). `change_months`: months back of a
    `level` series' changes. `cross_asset_windows`: sessions of the ETF returns (1w/1m/3m);
    `vol_window`: sessions of the annualised realised vol. `etf_universe`: the universe whose
    ETFs `get_cross_asset_moves` shows and asset views may name; `sector_universe`: the equity
    universe whose members' sectors (at the as-of) sector tilts may name. `news_lookback_days`
    (calendar days) and `news_limit`: the market news read; `max_news_lookback_days` bounds the
    tool's argument. `events_horizon_days` (calendar days; the brief's 2 weeks) and
    `max_events_horizon_days`: the macro calendar ahead; `recent_event_days`: calendar days of
    macro events just past shown too. `stress_risk_appetite_cap`: the highest `risk_appetite`
    (in [0, 1]) of an outlook while the regime's stress flag is set (or the regime is unknown),
    unless a justified override is given. `low_quality_risk_appetite_cap`: the highest
    `risk_appetite` of a low-quality outlook (each asset view's conviction is capped at
    `agents.low_quality_confidence_cap`). `min_horizon_days` .. `max_horizon_days`: the allowed
    horizons of an asset view, in sessions (spec §8: weeks to months). `max_tool_items`: the
    most series or symbols one tool call may ask for. `cache_size`: the most decision days whose
    outlook `MacroOutlookCache` keeps.
    """

    dashboard: FrozenMap[str, DashboardKind] = Field(
        default_factory=lambda: FrozenDict(_DEFAULT_DASHBOARD)
    )
    change_months: tuple[int, ...] = (1, 3, 12)
    cross_asset_windows: tuple[int, ...] = (5, 21, 63)
    vol_window: Annotated[int, BeforeValidator(reject_bool), Field(ge=2, le=252)] = 21
    etf_universe: Annotated[str, Field(min_length=1)] = "macro_etfs"
    sector_universe: Annotated[str, Field(min_length=1)] = "sp500"
    news_lookback_days: _PosInt = 3
    news_limit: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=200)] = 40
    max_news_lookback_days: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=90)] = 14
    events_horizon_days: _PosInt = 14
    max_events_horizon_days: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=366)] = 60
    recent_event_days: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=60)] = 7
    stress_risk_appetite_cap: _Fraction = 0.5
    low_quality_risk_appetite_cap: _Fraction = 0.5
    min_horizon_days: _PosInt = 5
    max_horizon_days: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=252)] = 126
    max_tool_items: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=50)] = 10
    cache_size: _PosInt = 8

    @field_validator("dashboard", mode="before")
    @classmethod
    def _normalise_ids(cls, value: object) -> object:
        if not isinstance(value, Mapping):
            return value
        out: dict[str, object] = {}
        for raw, kind in value.items():
            key = str(raw).strip().upper()
            if not key:
                raise ValueError("dashboard series ids must not be empty")
            if key in out:
                raise ValueError(f"dashboard lists {key} twice")
            out[key] = kind
        if not out:
            raise ValueError("dashboard must list at least one series")
        return out

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        _ascending("change_months", self.change_months, 120)
        _ascending("cross_asset_windows", self.cross_asset_windows, 1000)
        pairs = (
            ("news_lookback_days", "max_news_lookback_days"),
            ("events_horizon_days", "max_events_horizon_days"),
            ("min_horizon_days", "max_horizon_days"),
        )
        for low, high in pairs:
            if getattr(self, low) > getattr(self, high):
                raise ValueError(
                    f"{low} ({getattr(self, low)}) must not exceed {high} ({getattr(self, high)})"
                )
        return self


class QuantAnalystConfig(_Frozen):
    """The quant analyst's deterministic summary and crowding rule (Stage 34).

    `full_score_return`: the confidence-weighted expected annualised return (fraction) at which
    `quant_score` reaches 1 (or -1); the score is that return divided by it, cut to [-1, 1].
    `min_signal`: the smallest |quant_score| read as LONG or SHORT (below it, FLAT).
    `crowding_short_sessions` < `crowding_long_sessions`: sessions of the momentum factor's
    daily returns whose standard deviations are compared; a ratio at or above
    `crowding_vol_ratio` is a volatility spike. `crowding_top_quantile`: a name whose momentum
    exposure ranks at or above this percentile of the risk model's stocks is in the top
    group (0.9 = the top decile). The crowding flag is the spike and the top group together.
    `top_factor_contributions`: how many of the largest factor variance contributions
    `get_factor_exposures` lists. `compute_pairs`: compute the pairs snapshot from the view
    when the caller supplies none. `no_alpha_confidence_cap`: the highest `confidence` (in
    [0, 1]) of a report on a name that no alpha model scores.
    """

    full_score_return: Annotated[float, BeforeValidator(reject_bool), Field(gt=0, le=1)] = 0.05
    min_signal: Annotated[float, BeforeValidator(reject_bool), Field(ge=0, lt=1)] = 0.10
    crowding_short_sessions: Annotated[int, BeforeValidator(reject_bool), Field(ge=5)] = 21
    crowding_long_sessions: Annotated[int, BeforeValidator(reject_bool), Field(ge=6, le=2520)] = 252
    crowding_vol_ratio: Annotated[float, BeforeValidator(reject_bool), Field(gt=1, le=10)] = 1.5
    crowding_top_quantile: Annotated[float, BeforeValidator(reject_bool), Field(gt=0.5, lt=1)] = 0.9
    top_factor_contributions: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=20)] = 3
    compute_pairs: StrictBool = True
    no_alpha_confidence_cap: Annotated[float, BeforeValidator(reject_bool), Field(ge=0, le=1)] = 0.3

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if not self.crowding_short_sessions < self.crowding_long_sessions:
            raise ValueError(
                f"need crowding_short_sessions ({self.crowding_short_sessions}) < "
                f"crowding_long_sessions ({self.crowding_long_sessions})"
            )
        return self


class DebateConfig(_Frozen):
    """The bull / bear / red-team debate (Stage 35).

    `max_rounds`: Bull/Bear exchange rounds before the red team (1 = the openings only, 2 =
    the openings and one round of rebuttals); the red-team critique and one round of final
    statements always follow. `max_claims`: the most claims one turn keeps (its strongest).
    `uncited_weight`: the factor in [0, 1) applied to the strength of a claim that cites no
    known evidence (such a claim never counts toward the balance). `key_points`: how many of
    a turn's strongest claims are its key points (at most `max_claims`); the exchange stops
    early when each side concedes every key point of the other's previous turn.
    `memory_k`: lessons each debater recalls per turn (0: none). `day_inputs_cache_days`:
    decision days whose regime and quant inputs the research team keeps in memory.
    """

    max_rounds: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=5)] = 2
    max_claims: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=10)] = 5
    uncited_weight: Annotated[float, BeforeValidator(reject_bool), Field(ge=0, lt=1)] = 0.25
    key_points: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=10)] = 2
    memory_k: Annotated[int, BeforeValidator(reject_bool), Field(ge=0, le=20)] = 3
    day_inputs_cache_days: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=64)] = 4

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.key_points > self.max_claims:
            raise ValueError(
                f"need key_points ({self.key_points}) <= max_claims ({self.max_claims})"
            )
        return self


class DirectorConfig(_Frozen):
    """The Research Director and the thesis registry (Stage 36).

    `memory_k`: lessons (and own past episodes) the Director recalls (0: none).
    Thesis checks: a thesis has 1 to `max_kill_criteria` kill criteria and cites at least
    `min_evidence` distinct report items; its return band `p90 - p10` (simple return over the
    horizon, 0.10 = 10 points) lies in [`min_band`, `max_band`]; its direction agrees with
    the sign of `p50` beyond `edge_band` (FLAT: within it); its horizon is `min_horizon_days`
    to `max_horizon_days` trading days. Conviction may not exceed `conviction_floor +
    conviction_slope * |debate balance|` (so a balanced debate caps it at the floor), and a
    direction against a debate balance of at least `against_balance` needs a divergence note;
    a note lifts both limits. `rationale_max_chars`: the longest rationale kept.
    `review_sigmas`: a move since entry beyond this many sigmas of the thesis' own return
    distribution makes the thesis due for review.
    """

    memory_k: Annotated[int, BeforeValidator(reject_bool), Field(ge=0, le=20)] = 3
    max_kill_criteria: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=10)] = 6
    min_evidence: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=20)] = 3
    min_band: Annotated[float, BeforeValidator(reject_bool), Field(gt=0, le=5)] = 0.01
    max_band: Annotated[float, BeforeValidator(reject_bool), Field(gt=0, le=5)] = 1.5
    edge_band: Annotated[float, BeforeValidator(reject_bool), Field(ge=0, le=0.1)] = 0.005
    conviction_floor: Annotated[float, BeforeValidator(reject_bool), Field(ge=0, le=1)] = 0.35
    conviction_slope: Annotated[float, BeforeValidator(reject_bool), Field(ge=0, le=1)] = 0.60
    against_balance: Annotated[float, BeforeValidator(reject_bool), Field(gt=0, le=1)] = 0.3
    min_horizon_days: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=504)] = 5
    max_horizon_days: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=504)] = 126
    rationale_max_chars: Annotated[int, BeforeValidator(reject_bool), Field(ge=100)] = 1200
    review_sigmas: Annotated[float, BeforeValidator(reject_bool), Field(gt=0, le=10)] = 2.0

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.min_band >= self.max_band:
            raise ValueError(f"need min_band ({self.min_band}) < max_band ({self.max_band})")
        if self.conviction_floor + self.conviction_slope > 1 + 1e-12:
            raise ValueError(
                f"conviction_floor + conviction_slope must be <= 1, got "
                f"{self.conviction_floor + self.conviction_slope}"
            )
        if self.min_horizon_days > self.max_horizon_days:
            raise ValueError(
                f"need min_horizon_days ({self.min_horizon_days}) <= "
                f"max_horizon_days ({self.max_horizon_days})"
            )
        return self


class AgentsConfig(_Frozen):
    """The agent framework (Stage 26).

    `max_tool_rounds`: model turns that may ask for tools in one agent run; a model still
    asking after the last one gets a wrap-up turn with no tools offered.
    `evidence_repair_retries`: extra turns asking the model to fix citations that name
    unknown evidence ids or claims that cite nothing.
    `low_quality_confidence_cap`: the highest `confidence` (in [0, 1]) an output keeps when
    its citations are still invalid after the repairs (it is then marked `low_quality`).
    `memory`: agent memory (Stage 27).
    `fundamental`: the fundamental analyst's tools (Stage 29).
    `technical`: the technical analyst's tools and report checks (Stage 30).
    `news`: the news analyst's tools and report checks (Stage 31).
    `sentiment`: the sentiment analyst's tools and report checks (Stage 32).
    `macro`: the macro economist's tools and outlook checks (Stage 33).
    `quant`: the quant analyst's summary and crowding rule (Stage 34).
    `debate`: the bull / bear / red-team debate (Stage 35).
    `director`: the Research Director and the thesis registry (Stage 36).
    """

    max_tool_rounds: Annotated[int, Field(ge=1)] = 4
    evidence_repair_retries: Annotated[int, Field(ge=0)] = 1
    low_quality_confidence_cap: Annotated[float, Field(ge=0, le=1)] = 0.3
    memory: MemoryConfig = Field(default_factory=MemoryConfig)
    fundamental: FundamentalAnalystConfig = Field(default_factory=FundamentalAnalystConfig)
    technical: TechnicalAnalystConfig = Field(default_factory=TechnicalAnalystConfig)
    news: NewsAnalystConfig = Field(default_factory=NewsAnalystConfig)
    sentiment: SentimentAnalystConfig = Field(default_factory=SentimentAnalystConfig)
    macro: MacroEconomistConfig = Field(default_factory=MacroEconomistConfig)
    quant: QuantAnalystConfig = Field(default_factory=QuantAnalystConfig)
    debate: DebateConfig = Field(default_factory=DebateConfig)
    director: DirectorConfig = Field(default_factory=DirectorConfig)


class OrchestrationConfig(_Frozen):
    """The fund graph (Stage 28).

    `max_concurrency`: at most this many agent calls (LLM calls from Stage 29) run at once
    across the whole graph, and at most this many research symbols are in flight.
    """

    max_concurrency: Annotated[int, Field(ge=1)] = 4


class BacktestConfig(_Frozen):
    """Backtest window (spec A7). `end=None` means the latest available session."""

    start: date = date(2018, 1, 1)
    in_sample_end: date = date(2021, 12, 31)
    end: date | None = None
    costs: CostConfig = Field(default_factory=CostConfig)

    @model_validator(mode="after")
    def _ordered_window(self) -> Self:
        if self.start >= self.in_sample_end:
            raise ValueError(
                f"start ({self.start}) must be before in_sample_end ({self.in_sample_end})"
            )
        if self.end is not None and self.in_sample_end >= self.end:
            raise ValueError(
                f"in_sample_end ({self.in_sample_end}) must be before end ({self.end})"
            )
        return self


class CalendarConfig(_Frozen):
    """Trading calendar bounds and point-in-time timing (Stage 05).

    `start`/`end` bound the XNYS calendar (inclusive dates). `decision_time` is a naive
    wall-clock time read in America/New_York: the daily decision cutoff. A daily bar is known
    `bar_publish_lag_minutes` minutes after its session's close.
    """

    start: date = date(2000, 1, 1)
    end: date = date(2030, 12, 31)
    decision_time: time = time(8, 0)
    bar_publish_lag_minutes: Annotated[int, Field(ge=0)] = 15

    @model_validator(mode="after")
    def _check(self) -> Self:
        if self.start >= self.end:
            raise ValueError(f"start ({self.start}) must be before end ({self.end})")
        if self.decision_time.tzinfo is not None:
            raise ValueError("decision_time must be naive (it is read in America/New_York)")
        return self


class Secrets(_Frozen):
    """API credentials, read only from the environment or `.env`. Never logged or hashed."""

    deepseek_api_key: SecretStr | None = None
    anthropic_api_key: SecretStr | None = None
    alpaca_api_key_id: SecretStr | None = None
    alpaca_api_secret_key: SecretStr | None = None
    fred_api_key: SecretStr | None = None
    sec_user_agent: SecretStr | None = None


class SnapshotConfig(_Frozen):
    """The per-symbol `TechnicalSnapshot` for the agents (Stage 15).

    A latest value's percentile against the symbol's own history uses its last
    `history_sessions` values of that feature (today's included) and needs at least
    `min_history` of them; the percentile against the universe compares it with the latest
    values of the members of `universe` at `as_of` (plus the requested symbols) and needs at
    least `min_universe` of them.
    """

    history_sessions: Annotated[int, Field(ge=2)] = 252
    min_history: Annotated[int, Field(ge=1)] = 63
    universe: Annotated[str, Field(min_length=1)] = "sp500"
    min_universe: Annotated[int, Field(ge=1)] = 20

    @model_validator(mode="after")
    def _min_history_fits(self) -> Self:
        if self.min_history > self.history_sessions:
            raise ValueError(
                f"min_history ({self.min_history}) must not exceed history_sessions "
                f"({self.history_sessions})"
            )
        return self


class FeaturesConfig(_Frozen):
    """The technical feature library (`atlas.quant.features`, Stage 15).

    `compute_features` loads each feature's lookback plus `buffer_sessions` sessions (room for
    missing bars and the warm-up of recursive smoothers such as EMAs). Volatilities are
    annualised with `sessions_per_year` trading sessions.
    """

    buffer_sessions: Annotated[int, Field(ge=0)] = 63
    sessions_per_year: Annotated[int, Field(ge=1)] = 252
    snapshot: SnapshotConfig = Field(default_factory=SnapshotConfig)


class FactorsConfig(_Frozen):
    """The fundamental factor library (`atlas.quant.factors`, Stage 16).

    `factor_panel` covers the members of `universe` at `as_of` by default. Cleaning clips each
    factor at its cross-sectional `winsor_lower`/`winsor_upper` quantiles (fractions,
    0 <= lower < upper <= 1) and leaves a factor with fewer than `min_names` valid raw values
    all NaN; `size_neutral` also regresses each factor (except size) on the size exposure.
    A year-ago (three-years-ago) fiscal period is the one ending nearest 365 (1095) days
    before the latest, within `period_tolerance_days`; margin stability uses the last
    `margin_quarters` discrete quarters; EPS growth needs a year-ago TTM EPS of at least
    `min_abs_eps` USD in absolute value; the price for market cap is the latest known close no
    older than `max_price_age_sessions` sessions. With `share_count_fallback`, a name with no
    fresh cover-page share count gets its market cap from its latest weighted-average basic
    shares (an average over a reporting period, so an approximation of the count: flagged in
    the market frame's `shares_source`), provided it is within a factor of
    `share_count_fallback_max_ratio` (> 1) of the count implied by TTM net income / TTM EPS
    (filers sometimes state the average in thousands or millions); the symbols in
    `share_count_fallback_excluded` (canonical tickers) never do, because their average is not
    in units of the listed share.
    """

    universe: Annotated[str, Field(min_length=1)] = "sp500"
    winsor_lower: Annotated[float, Field(ge=0, le=1)] = 0.01
    winsor_upper: Annotated[float, Field(ge=0, le=1)] = 0.99
    min_names: Annotated[int, Field(ge=2)] = 20
    size_neutral: bool = False
    period_tolerance_days: Annotated[int, Field(ge=1)] = 20
    margin_quarters: Annotated[int, Field(ge=2)] = 8
    min_abs_eps: Annotated[float, Field(gt=0)] = 0.01
    max_price_age_sessions: Annotated[int, Field(ge=1)] = 5
    share_count_fallback: bool = True
    share_count_fallback_excluded: tuple[str, ...] = ("BRK.B",)
    share_count_fallback_max_ratio: Annotated[float, Field(gt=1)] = 3.0

    @field_validator("share_count_fallback_excluded", mode="after")
    @classmethod
    def _canonical_symbols(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        symbols = tuple(normalize_symbol(s) for s in value)
        if len(set(symbols)) != len(symbols):
            raise ValueError(f"share_count_fallback_excluded lists a symbol twice: {symbols}")
        return symbols

    @model_validator(mode="after")
    def _winsor_ordered(self) -> Self:
        if not self.winsor_lower < self.winsor_upper:
            raise ValueError(
                f"winsor_lower ({self.winsor_lower}) must be below winsor_upper "
                f"({self.winsor_upper})"
            )
        return self


def _ascending_positive(name: str, values: tuple[int, ...]) -> tuple[int, ...]:
    """`values` if non-empty, positive and strictly ascending; `ValueError` naming `name`."""
    if not values:
        raise ValueError(f"{name} must not be empty")
    if any(v < 1 for v in values):
        raise ValueError(f"{name} must be positive, got {values}")
    if any(b <= a for a, b in pairwise(values)):
        raise ValueError(f"{name} must be strictly ascending without repeats, got {values}")
    return values


class ResearchBacktestConfig(_Frozen):
    """The vectorised long-short backtest of the signal research toolkit (Stage 17).

    On the first evaluation date of each `rebalance` period (`signal` = every evaluation
    date) it goes long the top quantile and short the bottom one, each leg `gross / 2` of NAV
    (fractions: 2.0 = 100% long and 100% short), with `equal` weights or `signal` weights
    (proportional to the distance of the name's rank from the median). Each rebalance costs
    `cost_bps` basis points per unit of one-side turnover (sum of |weight change|).
    A missing return on a held name still counts as 0 in the P&L. `max_missing_return_share`
    is the largest share of held position-days that may be missing before the backtest
    raises (0 = any hole fails; 1 = never raise, since a share cannot exceed 1). The
    default 0.05 stops a book once one held day in twenty has no mark, and still allows
    the few edge sessions a small universe leaves blank.
    """

    rebalance: Literal["signal", "weekly", "monthly", "quarterly"] = "monthly"
    weighting: Literal["equal", "signal"] = "equal"
    cost_bps: Annotated[float, Field(ge=0, allow_inf_nan=False)] = 5.0
    gross: Annotated[float, Field(gt=0, allow_inf_nan=False)] = 2.0
    max_missing_return_share: Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)] = 0.05


class ResearchConfig(_Frozen):
    """The signal research toolkit (`atlas.quant.research`, Stage 17).

    Signals are evaluated on the first session of each `frequency` period for the members of
    `universe` at that date, against forward total returns over `horizons` sessions. A date
    needs `min_names` names with both a signal and a label (`min_group_names` inside one
    sector) for its IC and quantiles; quantile analysis uses `n_quantiles` buckets; the rank
    autocorrelation of the signal is measured at `autocorr_lags` evaluation dates; the IC
    chart shows a `rolling_ic_window`-date rolling mean. Tear sheets are written under
    `<data.lake_path>/<out_dir>/<signal name>/` (`out_dir` relative to the lake).
    """

    universe: Annotated[str, Field(min_length=1)] = "sp500"
    horizons: tuple[int, ...] = (1, 5, 21, 63)
    frequency: Literal["daily", "weekly", "monthly"] = "monthly"
    n_quantiles: Annotated[int, Field(ge=2)] = 5
    min_names: Annotated[int, Field(ge=3)] = 20
    min_group_names: Annotated[int, Field(ge=3)] = 10
    autocorr_lags: tuple[int, ...] = (1, 2, 3, 6, 12)
    rolling_ic_window: Annotated[int, Field(ge=1)] = 12
    out_dir: Annotated[str, Field(min_length=1)] = "runs/research"
    backtest: ResearchBacktestConfig = Field(default_factory=ResearchBacktestConfig)

    @field_validator("horizons")
    @classmethod
    def _horizons(cls, value: tuple[int, ...]) -> tuple[int, ...]:
        return _ascending_positive("horizons", value)

    @field_validator("autocorr_lags")
    @classmethod
    def _lags(cls, value: tuple[int, ...]) -> tuple[int, ...]:
        return _ascending_positive("autocorr_lags", value)

    @field_validator("out_dir")
    @classmethod
    def _relative_out_dir(cls, value: str) -> str:
        path = PurePosixPath(value)
        if path.is_absolute() or ".." in path.parts:
            raise ValueError(f"out_dir must be a path inside the lake, got {value!r}")
        return value

    @model_validator(mode="after")
    def _min_names_covers_quantiles(self) -> Self:
        if self.min_names < self.n_quantiles:
            raise ValueError(
                f"min_names ({self.min_names}) must be at least n_quantiles ({self.n_quantiles})"
            )
        return self


class BlendWeights(_Frozen):
    """Weights of the realised-vol blend (Stage 18): the blended next-session variance is
    `ewma * var_ewma + garch * var_garch + realised * var_realised`. Each weight is a
    non-negative fraction and the three sum to 1."""

    ewma: Annotated[float, Field(ge=0, le=1)] = 0.4
    garch: Annotated[float, Field(ge=0, le=1)] = 0.4
    realised: Annotated[float, Field(ge=0, le=1)] = 0.2

    @model_validator(mode="after")
    def _sum_to_one(self) -> Self:
        total = self.ewma + self.garch + self.realised
        if abs(total - 1.0) > 1e-9:
            raise ValueError(f"blend weights must sum to 1, got {total}")
        return self


class VolatilityConfig(_Frozen):
    """Volatility forecasts (`atlas.quant.risk_model.volatility`, Stage 18).

    `method` is the default forecast (`ewma`, `garch`, `realised` or `blend`). Realised vol is
    the root mean square of the last `realised_window` daily returns; GARCH(1,1) is fitted only
    on at least `garch_min_obs` returns (fewer, or a failed fit, falls back to EWMA); the blend
    weights the three variances with `blend_weights`.
    """

    method: Literal["ewma", "garch", "realised", "blend"] = "blend"
    realised_window: Annotated[int, Field(ge=2)] = 21
    garch_min_obs: Annotated[int, Field(ge=30)] = 252
    blend_weights: BlendWeights = Field(default_factory=BlendWeights)


GICS_SECTORS: tuple[str, ...] = (
    "Communication Services",
    "Consumer Discretionary",
    "Consumer Staples",
    "Energy",
    "Financials",
    "Health Care",
    "Industrials",
    "Information Technology",
    "Materials",
    "Real Estate",
    "Utilities",
)
"""The 11 GICS sector names as the instruments table holds them."""


class EtfConfig(_Frozen):
    """ETF exposures by time-series regression on the factor returns (Stage 19): the last
    `window` sessions, at least `min_obs` of them observed, with a ridge penalty `ridge`
    relative to the mean diagonal of `FᵀF` (the sector constraint makes the factor returns
    nearly collinear). `universe` names the ETF list read by default from real data.

    `ridge` 1e-2 (was 1e-3): the rolling out-of-sample study of 2026-11-28 (30 macro ETFs,
    month-ends 2018 to 2026, 252-session fits scored on the next 21 sessions;
    `Planning/stages/stage-19-factor-risk-model/artifacts/etf-study/`) found it 2.3% (2018-2022)
    and 1.5% (2023-2026) lower in squared error, better in 88% / 80% of months, and more stable
    month to month; a penalty scaled to each factor's variance was clearly worse."""

    universe: Annotated[str, Field(min_length=1)] = "macro_etfs"
    window: Annotated[int, Field(ge=30)] = 252
    min_obs: Annotated[int, Field(ge=30)] = 126
    ridge: Annotated[float, Field(ge=0, allow_inf_nan=False)] = 1.0e-2

    @model_validator(mode="after")
    def _min_obs_within_window(self) -> Self:
        if self.min_obs > self.window:
            raise ValueError(f"min_obs ({self.min_obs}) must not exceed window ({self.window})")
        return self


class FactorModelConfig(_Frozen):
    """The Barra-style factor risk model (`atlas.quant.risk_model.factor_model`, Stage 19).

    `sectors` are the sector factors (GICS names). The factor covariance is an EWMA with
    half-life `factor_half_life` sessions plus a Newey-West adjustment of `newey_west_lags`
    lags; specific variance is an EWMA (`specific_half_life`) of squared residuals whose vol is
    shrunk to the sector median with strength `shrinkage_q` (0 = no shrinkage) and floored at
    `specific_floor_vol` (daily). A daily cross-section needs `min_cross_section` names. Styles
    are winsorised at the `style_winsor_*` quantiles; a name missing more than
    `max_missing_styles` styles is dropped. The fundamental styles are refreshed from the factor
    panel every `anchor_months` month-ends (1 = monthly, 3 = quarter-ends; the panel is the
    slow part of a real-data build and fundamentals change quarterly). A model is built only
    when its factor history reaches within `max_stale_sessions` sessions of the as-of.
    """

    sectors: tuple[str, ...] = GICS_SECTORS
    factor_half_life: Annotated[int, Field(ge=1)] = 90
    newey_west_lags: Annotated[int, Field(ge=0)] = 2
    specific_half_life: Annotated[int, Field(ge=1)] = 90
    min_cross_section: Annotated[int, Field(ge=10)] = 100
    style_winsor_lower: Annotated[float, Field(ge=0, le=1)] = 0.01
    style_winsor_upper: Annotated[float, Field(ge=0, le=1)] = 0.99
    max_missing_styles: Annotated[int, Field(ge=0)] = 2
    shrinkage_q: Annotated[float, Field(ge=0, allow_inf_nan=False)] = 1.0
    specific_floor_vol: Annotated[float, Field(gt=0, allow_inf_nan=False)] = 0.002
    anchor_months: Annotated[int, Field(ge=1, le=12)] = 1
    max_stale_sessions: Annotated[int, Field(ge=0)] = 5
    etf: EtfConfig = Field(default_factory=EtfConfig)

    @model_validator(mode="after")
    def _checked(self) -> Self:
        if not self.sectors or len(set(self.sectors)) != len(self.sectors):
            raise ValueError(f"sectors must be non-empty and unique, got {self.sectors}")
        if not self.style_winsor_lower < self.style_winsor_upper:
            raise ValueError(
                f"style_winsor_lower ({self.style_winsor_lower}) must be below "
                f"style_winsor_upper ({self.style_winsor_upper})"
            )
        return self


class RiskModelConfig(_Frozen):
    """Covariance estimators and volatility forecasts (`atlas.quant.risk_model`, Stage 18).

    Units: daily simple returns in, daily covariances and vols out. A name needs `min_history`
    returns (and, under `missing="pairwise"`, `min_history` common sessions with every other
    name) to be estimated. `missing` is `pairwise` (each pair on its common sessions, then the
    nearest PSD matrix) or `complete` (only sessions where every name has a return). A
    covariance whose condition number exceeds `max_condition` has its small eigenvalues
    floored. `default_method` is the estimator `covariance_estimator()` builds by default;
    `ewma_lambda` is the EWMA decay per session (RiskMetrics daily 0.94); `lookback` is the
    number of sessions of returns `covariance_from_view` reads (at least `min_history`).
    """

    min_history: Annotated[int, Field(ge=2)] = 63
    missing: Literal["pairwise", "complete"] = "pairwise"
    max_condition: Annotated[float, Field(gt=1, allow_inf_nan=False)] = 1.0e5
    default_method: Literal["sample", "ewma", "ledoit_wolf", "oas"] = "ledoit_wolf"
    ewma_lambda: _OpenFrac = 0.94
    lookback: Annotated[int, Field(ge=2)] = 252
    volatility: VolatilityConfig = Field(default_factory=VolatilityConfig)
    factor_model: FactorModelConfig = Field(default_factory=FactorModelConfig)

    @model_validator(mode="after")
    def _lookback_covers_min_history(self) -> Self:
        if self.lookback < self.min_history:
            raise ValueError(
                f"lookback ({self.lookback}) must be at least min_history ({self.min_history})"
            )
        return self


class MetricsConfig(_Frozen):
    """The risk and performance metrics library (`atlas.quant.metrics`, Stage 20).

    Units: rates are annual fractions; windows and horizons are sessions. `risk_free_annual`
    is the default risk-free rate of Sharpe, alpha and beta (converted geometrically to a
    per-session rate); `rolling_window` the default window of rolling metrics;
    `tail_quantile` the lower quantile of the tail ratio; `omega_threshold_annual` the default
    Omega threshold. VaR / CVaR: `var_method` is the default method on a series
    (`historical`, `normal`, `cornish_fisher`), `var_min_obs` the fewest observations for any
    VaR (fewer raise `DataError`), `horizon_method` how a historical VaR reaches a multi-session
    horizon (`sqrt`: square-root-of-time; `overlapping`: overlapping h-session returns),
    `zero_mean` whether the parametric methods assume a zero mean, `mc_simulations` the Monte
    Carlo scenarios. `liquidity_horizons` are the sessions at which the liquid shares of a book
    are reported; an ADV read from the data must cover at least `adv_min_coverage` of its
    window's sessions to be trusted (a new listing or missing bars give no usable ADV).
    A Cornish-Fisher VaR is refused (`DataError`) unless its quantile map is increasing over
    `|z| <= cornish_fisher_z_max` standard deviations.
    Confidence levels, the ADV participation and the ADV window come from
    `limits` (one source).
    """

    risk_free_annual: Annotated[float, Field(ge=-0.05, le=0.5)] = 0.0
    rolling_window: Annotated[int, Field(ge=2)] = 63
    tail_quantile: Annotated[float, Field(gt=0, lt=0.5)] = 0.05
    omega_threshold_annual: Annotated[float, Field(gt=-1, allow_inf_nan=False)] = 0.0
    var_method: Literal["historical", "normal", "cornish_fisher"] = "historical"
    var_min_obs: Annotated[int, Field(ge=10)] = 63
    horizon_method: Literal["sqrt", "overlapping"] = "sqrt"
    zero_mean: bool = True
    mc_simulations: Annotated[int, Field(ge=1000)] = 20_000
    liquidity_horizons: tuple[int, ...] = (1, 3, 5)
    adv_min_coverage: Annotated[float, Field(gt=0, le=1)] = 0.9
    cornish_fisher_z_max: Annotated[float, Field(ge=3, le=8)] = 4.0

    @field_validator("liquidity_horizons")
    @classmethod
    def _horizons(cls, value: tuple[int, ...]) -> tuple[int, ...]:
        return _ascending_positive("liquidity_horizons", value)


class RegimeVolConfig(_Frozen):
    """Volatility regime (`atlas.quant.regime.vol_trend`, Stage 21).

    Units: windows are sessions; thresholds are percentiles (fractions in (0, 1]); the floors
    are VIX index points and an annualised volatility fraction. The benchmark's 21-session
    realised vol and VIX are each ranked against their trailing `percentile_window` sessions
    (`percentile_min_obs` needed); the score is the larger rank. Score < `low_below` → LOW,
    < `high_from` → NORMAL, < `crisis_from` → HIGH, else CRISIS when VIX ≥ `crisis_vix_floor`
    or realised vol ≥ `crisis_rv_floor` (otherwise HIGH).
    """

    percentile_window: Annotated[int, Field(ge=20)] = 1260
    percentile_min_obs: Annotated[int, Field(ge=2)] = 252
    low_below: _OpenFrac = 0.25
    high_from: _OpenFrac = 0.75
    crisis_from: _Frac = 0.95
    crisis_vix_floor: _NonNeg = 30.0
    crisis_rv_floor: _NonNeg = 0.30

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.percentile_min_obs > self.percentile_window:
            raise ValueError(
                f"percentile_min_obs ({self.percentile_min_obs}) must not exceed "
                f"percentile_window ({self.percentile_window})"
            )
        if not self.low_below < self.high_from < self.crisis_from:
            raise ValueError("low_below < high_from < crisis_from must be ascending")
        return self


class RegimeTrendConfig(_Frozen):
    """Trend regime (Stage 21). Three votes (benchmark above its 200-session SMA, 12-1
    momentum > 0, breadth > `breadth_bull_above`); breadth needs `breadth_min_names` members
    with a value. Bullish share of the available votes ≥ `up_share` → UP, ≤ `down_share` →
    DOWN, else NEUTRAL. Shares are fractions."""

    breadth_min_names: Annotated[int, Field(ge=1)] = 20
    breadth_bull_above: _OpenFrac = 0.5
    up_share: Annotated[float, Field(gt=0.5, le=1)] = 1.0
    down_share: Annotated[float, Field(ge=0, lt=0.5)] = 0.34


class RegimeHMMConfig(_Frozen):
    """Statistical regime: Gaussian HMM (hmmlearn) on an expanding window refitted monthly
    (Stage 21). `n_states` 2 or 3, ordered by volatility; a fit needs `min_obs` feature rows
    (sessions); `n_init` seeded starts (`seed + i`), each up to `n_iter` EM iterations with
    tolerance `tol` (log-likelihood); a start with a state holding less than
    `min_state_share` of the rows (or a singular covariance) is degenerate and skipped. The
    risk scalar treats P(turbulent) ≥ `turbulent_prob` as the turbulent state."""

    n_states: Annotated[int, Field(ge=2, le=3)] = 3
    min_obs: Annotated[int, Field(ge=50)] = 504
    n_init: Annotated[int, Field(ge=1)] = 5
    n_iter: Annotated[int, Field(ge=10)] = 200
    tol: Annotated[float, Field(gt=0)] = 1.0e-4
    seed: Annotated[int, Field(ge=0)] = 21
    turbulent_prob: _OpenFrac = 0.5
    min_state_share: Annotated[float, Field(ge=0, lt=0.5)] = 0.01


class RegimeCreditConfig(_Frozen):
    """Credit stress inputs (Stage 21). FRED serves the HY OAS (`oas_series`, percent) only for
    the last 3 years, so a price proxy is used where it is short: the duration-hedged excess
    log return of `proxy_long` over `proxy_hedge` (`ln r_long - proxy_hedge_ratio · ln
    r_hedge`); its negative running sum is the spread-widening level. The z-score uses the
    trailing `zscore_window` observations; `source` `auto` takes the OAS when that many OAS
    observations are known, else the proxy (`oas` / `proxy` force one). Stress when
    z > `zscore_threshold`."""

    source: Literal["auto", "oas", "proxy"] = "auto"
    oas_series: str = "BAMLH0A0HYM2"
    proxy_long: str = "HYG"
    proxy_hedge: str = "IEF"
    proxy_hedge_ratio: _NonNeg = 0.5
    zscore_window: Annotated[int, Field(ge=20)] = 252
    zscore_threshold: Annotated[float, Field(gt=0)] = 2.0


class RegimeStressConfig(_Frozen):
    """Stress flag (Stage 21): credit z-score above its threshold or the Chicago Fed NFCI
    (index, 0 = average conditions) above `nfci_threshold`."""

    nfci_threshold: Annotated[float, Field(allow_inf_nan=False)] = 0.0


class RegimeMacroConfig(_Frozen):
    """Macro quadrant (Stage 21). Claims trend = mean of the last `claims_short_weeks` weekly
    initial claims minus the mean of the last `claims_long_weeks`; FRED observations within
    `lookback_days` calendar days before the decision day are read."""

    claims_short_weeks: Annotated[int, Field(ge=1)] = 4
    claims_long_weeks: Annotated[int, Field(ge=2)] = 26
    lookback_days: Annotated[int, Field(ge=400)] = 800

    @model_validator(mode="after")
    def _weeks(self) -> Self:
        if self.claims_short_weeks >= self.claims_long_weeks:
            raise ValueError("claims_short_weeks must be below claims_long_weeks")
        return self


class RegimeVolScalars(_Frozen):
    """Risk-scalar multiplier per volatility regime (fractions in (0, 1])."""

    low: _Frac = 1.0
    normal: _Frac = 1.0
    high: _Frac = 0.7
    crisis: _Frac = 0.4


class RegimeTrendScalars(_Frozen):
    """Risk-scalar multiplier per trend regime (fractions in (0, 1])."""

    up: _Frac = 1.0
    neutral: _Frac = 0.9
    down: _Frac = 0.75


class RegimeQuadrantScalars(_Frozen):
    """Risk-scalar multiplier per macro quadrant (fractions in (0, 1])."""

    goldilocks: _Frac = 1.0
    reflation: _Frac = 1.0
    stagflation: _Frac = 0.85
    deflation: _Frac = 0.9


class RegimeScalarConfig(_Frozen):
    """The deterministic `risk_scalar` mapping (Stage 21): the product of the multipliers of
    the vol regime, the trend regime, the stress flag (`stress` when flagged), the HMM
    (`hmm_turbulent` when P(turbulent) ≥ `hmm.turbulent_prob`) and the macro quadrant; a
    missing component multiplies by 1; the product is clipped to [`floor`, `cap`] ⊂
    [0.25, 1]. Vol and trend tables must be monotone (a worse label never raises it)."""

    floor: Annotated[float, Field(ge=0.25, le=1)] = 0.25
    cap: Annotated[float, Field(ge=0.25, le=1)] = 1.0
    vol: RegimeVolScalars = Field(default_factory=RegimeVolScalars)
    trend: RegimeTrendScalars = Field(default_factory=RegimeTrendScalars)
    stress: _Frac = 0.6
    hmm_turbulent: _Frac = 0.85
    quadrant: RegimeQuadrantScalars = Field(default_factory=RegimeQuadrantScalars)

    @model_validator(mode="after")
    def _shape(self) -> Self:
        if self.floor > self.cap:
            raise ValueError(f"floor ({self.floor}) must not exceed cap ({self.cap})")
        v, t = self.vol, self.trend
        if not v.low >= v.normal >= v.high >= v.crisis:
            raise ValueError("vol multipliers must be monotone: low >= normal >= high >= crisis")
        if not t.up >= t.neutral >= t.down:
            raise ValueError("trend multipliers must be monotone: up >= neutral >= down")
        return self


class RegimeConfig(_Frozen):
    """Market-regime detection (`atlas.quant.regime`, Stage 21). The benchmark is
    `fund.benchmark`; breadth uses the point-in-time members of universe `universe`; the HMM
    window starts at `train_start`; FRED daily series are carried forward over at most
    `max_fill_sessions` sessions without an observation."""

    universe: Annotated[str, Field(min_length=1)] = "sp500"
    train_start: date = date(2015, 1, 1)
    max_fill_sessions: Annotated[int, Field(ge=0)] = 5
    vol: RegimeVolConfig = Field(default_factory=RegimeVolConfig)
    trend: RegimeTrendConfig = Field(default_factory=RegimeTrendConfig)
    hmm: RegimeHMMConfig = Field(default_factory=RegimeHMMConfig)
    credit: RegimeCreditConfig = Field(default_factory=RegimeCreditConfig)
    stress: RegimeStressConfig = Field(default_factory=RegimeStressConfig)
    macro: RegimeMacroConfig = Field(default_factory=RegimeMacroConfig)
    risk_scalar: RegimeScalarConfig = Field(default_factory=RegimeScalarConfig)


class AlphaComponentConfig(_Frozen):
    """One component of the multi-factor alpha (Stage 22): `kind` `feature` (a Stage 15
    technical feature named `source`, its latest value) or `style` (a Stage 16 style composite
    named `source`, e.g. `value`, `quality`), multiplied by `sign` (+1 or -1: -1 when a low
    value is attractive, as for volatility) and weighted by `weight` (a non-negative relative
    weight in the fixed-weight composite)."""

    kind: Literal["feature", "style"]
    source: Annotated[str, Field(min_length=1)]
    sign: Literal[1, -1] = 1
    weight: _NonNeg = 0.0


def _default_alpha_components() -> dict[str, AlphaComponentConfig]:
    """The five Stage 22 components. Weights: an **in-sample fit** (owner decision 2026-11-07,
    Stage 22): weight proportional to max(component's mean Spearman IC at 21 sessions over the
    2016-2021 in-sample window, 0), rounded; the pre-registered equal weights (0.2 each) gave a
    negative composite IC. A weight of 0 leaves the component out of the composite."""
    return {
        "momentum": AlphaComponentConfig(kind="feature", source="momentum_12_1", weight=0.0),
        "value": AlphaComponentConfig(kind="style", source="value", weight=0.0),
        "quality": AlphaComponentConfig(kind="style", source="quality", weight=0.62),
        "low_vol": AlphaComponentConfig(kind="feature", source="vol_63d", sign=-1, weight=0.0),
        "reversal": AlphaComponentConfig(kind="feature", source="ret_21d", sign=-1, weight=0.38),
    }


class AlphaMultiFactorConfig(_Frozen):
    """The cross-sectional multi-factor equity alpha (`atlas.quant.alpha.multifactor`).

    The members of `universe` at the as-of are scored on each of `components` (winsorised at
    `quant.factors.winsor_lower/upper`, sector-neutral, z-scored; a component with fewer than
    `min_names` values is dropped); the composite weights are the components' `weight`
    (`weighting: fixed`) or proportional to their positive trailing ICs (`weighting: ic`: the
    ICs known at the as-of within the last `ic_window_months` months, at least `ic_min_obs`
    of them, else the fixed weights). A name needs components covering `min_coverage` of the
    absolute weight. Expected return (Grinold): `IC * sigma * z * sqrt(P / horizon)`, annualised
    fraction, with `IC` the trailing composite IC (floored at 0) or the prior `ic_prior` at
    `horizon` sessions, and `sigma` the annualised residual vol (`resid_vol_feature`).
    Confidence = coverage x reliability, reliability = clip(t_IC / `t_full`, 0, 1) or
    `prior_confidence` without an IC history.
    """

    universe: Annotated[str, Field(min_length=1)] = "sp500"
    components: dict[str, AlphaComponentConfig] = Field(default_factory=_default_alpha_components)
    min_names: Annotated[int, Field(ge=3)] = 20
    min_coverage: _Frac = 0.6
    weighting: Literal["fixed", "ic"] = "fixed"
    horizon: Annotated[int, Field(ge=1)] = 21
    ic_prior: Annotated[float, Field(ge=0, lt=1)] = 0.03
    ic_window_months: Annotated[int, Field(ge=1)] = 36
    ic_min_obs: Annotated[int, Field(ge=2)] = 12
    prior_confidence: Annotated[float, Field(ge=0, le=1)] = 0.5
    t_full: Annotated[float, Field(gt=0)] = 2.0
    resid_vol_feature: Annotated[str, Field(min_length=1)] = "idio_vol_252d"

    @model_validator(mode="after")
    def _weights(self) -> Self:
        if not self.components:
            raise ValueError("components must name at least one component")
        if all(c.weight == 0 for c in self.components.values()):
            raise ValueError("component weights must not all be zero")
        return self


class AlphaTSMOMConfig(_Frozen):
    """Time-series momentum for ETFs (`atlas.quant.alpha.tsmom`).

    For each of `lookbacks` (sessions, ascending: about 1/3/6/12 months) the sign of the
    total return; the blend `b` is their mean over the available ones (at least
    `min_lookbacks`). With the annualised vol `vol_feature`: score = `b * vol_target / vol`
    (the inverse-vol position, NAV fraction, clipped to +-`max_position`); expected return =
    `sharpe_prior * vol * b` (annualised fraction); the forecast `horizon` is in sessions.
    """

    universe: Annotated[str, Field(min_length=1)] = "macro_etfs"
    lookbacks: tuple[int, ...] = (21, 63, 126, 252)
    min_lookbacks: Annotated[int, Field(ge=1)] = 2
    vol_feature: Annotated[str, Field(min_length=1)] = "vol_63d"
    vol_target: _Frac = 0.10
    max_position: Annotated[float, Field(gt=0)] = 2.0
    sharpe_prior: Annotated[float, Field(ge=0, le=3)] = 0.3
    horizon: Annotated[int, Field(ge=1)] = 21

    @field_validator("lookbacks")
    @classmethod
    def _lookbacks(cls, value: tuple[int, ...]) -> tuple[int, ...]:
        return _ascending_positive("lookbacks", value)

    @model_validator(mode="after")
    def _enough(self) -> Self:
        if self.min_lookbacks > len(self.lookbacks):
            raise ValueError(
                f"min_lookbacks ({self.min_lookbacks}) exceeds the {len(self.lookbacks)} lookbacks"
            )
        return self


class AlphaPEADConfig(_Frozen):
    """Post-earnings-announcement drift (`atlas.quant.alpha.pead`).

    For the members of `universe`, the latest known earnings reaction (Stage 12 `car`): score
    = sign(car) x decay, decay = 1 - k / `decay_sessions` (k = sessions since the reaction
    window closed; none from `decay_sessions` on); expected return = `drift_ann` x score
    (annualised fraction); confidence = decay x min(|car| / `car_full`, 1); the forecast
    `horizon` is in sessions.
    """

    universe: Annotated[str, Field(min_length=1)] = "sp500"
    decay_sessions: Annotated[int, Field(ge=1)] = 60
    drift_ann: Annotated[float, Field(ge=0, le=1)] = 0.06
    car_full: Annotated[float, Field(gt=0, le=1)] = 0.05
    horizon: Annotated[int, Field(ge=1)] = 21


class AlphaConfig(_Frozen):
    """Systematic alpha models (`atlas.quant.alpha`, Stage 22)."""

    multifactor: AlphaMultiFactorConfig = Field(default_factory=AlphaMultiFactorConfig)
    tsmom: AlphaTSMOMConfig = Field(default_factory=AlphaTSMOMConfig)
    pead: AlphaPEADConfig = Field(default_factory=AlphaPEADConfig)


class StatArbConfig(_Frozen):
    """Statistical arbitrage (pairs) (`atlas.quant.statarb`, Stage 23).

    Selection (monthly, point in time; members of `universe`, same GICS sector): daily log
    return correlation over the last `corr_window` sessions > `min_corr`; over the last
    `formation` sessions an order-free Engle-Granger p-value < `max_pvalue`, an OLS hedge
    ratio > 0, a spread half-life in [`min_half_life`, `max_half_life`] sessions and a Hurst
    exponent (lags 2..`hurst_max_lag`) < `max_hurst`; at most `max_pairs_per_name` pairs per
    name and `max_pairs` in all. Signals: spread z-score over `max(round(lookback_mult x
    half-life), min_lookback)` sessions; enter beyond `entry_z`, exit inside `exit_z`, stop
    beyond `stop_z` or after `time_stop_mult` x half-life sessions held, or on breakdown (the
    rolling Engle-Granger p-value, re-tested every `breakdown_every` sessions, above
    `breakdown_pvalue`). Each active pair holds `pair_gross` of NAV (half per leg,
    dollar-neutral); turnover costs `cost_bps` basis points.
    """

    universe: Annotated[str, Field(min_length=1)] = "sp500"
    corr_window: Annotated[int, Field(ge=20)] = 252
    formation: Annotated[int, Field(ge=60)] = 504
    min_corr: _OpenFrac = 0.7
    max_pvalue: _OpenFrac = 0.05
    min_half_life: Annotated[float, Field(gt=0)] = 2.0
    max_half_life: Annotated[float, Field(gt=0)] = 60.0
    max_hurst: _OpenFrac = 0.5
    hurst_max_lag: Annotated[int, Field(ge=3)] = 50
    max_pairs_per_name: Annotated[int, Field(ge=1)] = 2
    max_pairs: Annotated[int, Field(ge=1)] = 40
    entry_z: Annotated[float, Field(gt=0)] = 2.0
    exit_z: Annotated[float, Field(gt=0)] = 0.5
    stop_z: Annotated[float, Field(gt=0)] = 4.0
    lookback_mult: Annotated[float, Field(gt=0)] = 2.0
    min_lookback: Annotated[int, Field(ge=3)] = 5
    time_stop_mult: Annotated[float, Field(gt=0)] = 3.0
    breakdown_pvalue: _OpenFrac = 0.20
    breakdown_every: Annotated[int, Field(ge=1)] = 5
    pair_gross: Annotated[float, Field(gt=0, le=2)] = 0.05
    cost_bps: Annotated[float, Field(ge=0, allow_inf_nan=False)] = 5.0

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if not self.exit_z < self.entry_z:
            raise ValueError(f"exit_z ({self.exit_z}) must be below entry_z ({self.entry_z})")
        if not self.entry_z < self.stop_z:
            raise ValueError(f"entry_z ({self.entry_z}) must be below stop_z ({self.stop_z})")
        if not self.min_half_life < self.max_half_life:
            raise ValueError(
                f"min_half_life ({self.min_half_life}) must be below max_half_life "
                f"({self.max_half_life})"
            )
        if self.corr_window >= self.formation:
            raise ValueError(
                f"corr_window ({self.corr_window}) must be below formation ({self.formation}): "
                "its returns need corr_window + 1 prices of the formation window"
            )
        if self.hurst_max_lag >= self.formation // 2:
            raise ValueError(f"hurst_max_lag ({self.hurst_max_lag}) must be below formation / 2")
        if self.max_pvalue >= self.breakdown_pvalue:
            raise ValueError(
                f"max_pvalue ({self.max_pvalue}) must be below breakdown_pvalue "
                f"({self.breakdown_pvalue})"
            )
        return self


class QuantConfig(_Frozen):
    """Quant engine settings (Phase 2)."""

    features: FeaturesConfig = Field(default_factory=FeaturesConfig)
    factors: FactorsConfig = Field(default_factory=FactorsConfig)
    research: ResearchConfig = Field(default_factory=ResearchConfig)
    risk_model: RiskModelConfig = Field(default_factory=RiskModelConfig)
    metrics: MetricsConfig = Field(default_factory=MetricsConfig)
    regime: RegimeConfig = Field(default_factory=RegimeConfig)
    alpha: AlphaConfig = Field(default_factory=AlphaConfig)
    statarb: StatArbConfig = Field(default_factory=StatArbConfig)


ScreenSourceName = Literal[
    "thesis_trigger",
    "review_due",
    "rotation",
    "alpha_extreme",
    "earnings",
    "unusual_move",
    "news_spike",
]
"""The screen's sources (`atlas.core.types.ScreenSource` values)."""

_SCREEN_SOURCES: Final[tuple[str, ...]] = get_args(ScreenSourceName)
_RESEARCH_AGENTS: Final = (
    "fundamental_analyst",
    "technical_analyst",
    "news_analyst",
    "sentiment_analyst",
    "quant_analyst",
    "bull_debater",
    "bear_debater",
    "red_team",
    "research_director",
)


def _default_screen_weights() -> dict[ScreenSourceName, float]:
    return {
        "thesis_trigger": 3.0,
        "review_due": 2.0,
        "rotation": 1.5,
        "alpha_extreme": 1.0,
        "earnings": 1.0,
        "unusual_move": 1.0,
        "news_spike": 0.75,
    }


_Int = Annotated[int, BeforeValidator(reject_bool)]
_Num = Annotated[float, BeforeValidator(reject_bool)]
_Name = Annotated[str, Field(min_length=1)]


class ScreeningCostConfig(_Frozen):
    """The estimated cost of one name's deep research (Stage 37, `atlas.portfolio.screening`).

    `mode`: `ledger` (the Stage 24 ledger's average, times `margin`) or `fixed`
    (`default_per_name_usd`: backtests pin it so that a re-run gives the same queue).
    `default_per_name_usd`: USD per name without enough ledger history (or in `fixed` mode).
    `margin` (>= 1): factor on the ledger average. `lookback_names`: the newest whole runs
    holding at least this many researched names are averaged; `min_names`: fewer names found
    means the default is used. `agents`: the agents whose spend is one name's research (the
    analysts, the debaters, the Director); `count_agent` (one of them) makes exactly one
    first call per name, of step `first_step`.
    """

    mode: Literal["ledger", "fixed"] = "ledger"
    default_per_name_usd: Annotated[_Num, Field(gt=0, le=100)] = 0.06
    margin: Annotated[_Num, Field(ge=1, le=10)] = 1.25
    lookback_names: Annotated[_Int, Field(ge=1)] = 50
    min_names: Annotated[_Int, Field(ge=1)] = 5
    agents: Annotated[tuple[_Name, ...], Field(min_length=1)] = _RESEARCH_AGENTS
    count_agent: _Name = "research_director"
    first_step: _Name = "round-1"

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.count_agent not in self.agents:
            raise ValueError(f"count_agent {self.count_agent!r} must be one of agents")
        if len(set(self.agents)) != len(self.agents):
            raise ValueError("agents must not repeat a name")
        if self.min_names > self.lookback_names:
            raise ValueError(
                f"need min_names ({self.min_names}) <= lookback_names ({self.lookback_names})"
            )
        return self


class ScreeningConfig(_Frozen):
    """The screen: which names get deep LLM research each day (Stage 37, spec §3.4 and §5
    step 5; `atlas.portfolio.screening` documents each rule).

    `universe`: the names screened for alpha extremes, earnings, moves and news (holdings are
    always screened). `max_names_per_day`: the most names queued in all, mandatory names
    excepted. `review_cycle_days`: every holding is researched at least this often (sessions).
    `research_budget_usd`: the day's research budget (USD), part of `llm.budgets.daily_usd`.
    `mandatory`: the sources that make a name mandatory. `weights` (>= 0, one per source): the
    priority is the weighted sum of the sources' scores. `alpha_decile` (fraction, (0, 0.5]):
    the top and bottom share of the alpha ranking; `alpha_min_names`: fewer names scored gives
    no alpha candidates. `earnings_window_days` (calendar days): earnings this close count.
    `move_z`: a residual daily return beyond this many sigmas is unusual; `move_lookback`
    (sessions) and `move_min_obs` set the sigma; `move_min_names`: fewer names with a return
    on the day means the raw return is used (no market adjustment). `news_z` (Poisson z),
    `news_lookback_days` (calendar days, today included) and `news_min_articles` (articles in
    the last 24 hours) define a news spike. `z_full`: the |z| at which a move or news score
    reaches 1. `cost`: the cost of one name's research.
    """

    universe: _Name = "sp500"
    max_names_per_day: Annotated[_Int, Field(ge=0, le=500)] = 25
    review_cycle_days: Annotated[_Int, Field(ge=1, le=252)] = 20
    research_budget_usd: Annotated[_Num, Field(ge=0, le=1000)] = 2.5
    mandatory: tuple[ScreenSourceName, ...] = ("thesis_trigger", "review_due", "rotation")
    weights: FrozenMap[ScreenSourceName, Annotated[_Num, Field(ge=0, le=100)]] = Field(
        default_factory=_default_screen_weights
    )
    alpha_decile: Annotated[_Num, Field(gt=0, le=0.5)] = 0.1
    alpha_min_names: Annotated[_Int, Field(ge=1)] = 20
    earnings_window_days: Annotated[_Int, Field(ge=0, le=90)] = 10
    move_z: Annotated[_Num, Field(gt=0, le=20)] = 3.0
    move_lookback: Annotated[_Int, Field(ge=2, le=1260)] = 63
    move_min_obs: Annotated[_Int, Field(ge=2)] = 40
    move_min_names: Annotated[_Int, Field(ge=1)] = 10
    news_z: Annotated[_Num, Field(gt=0, le=50)] = 3.0
    news_lookback_days: Annotated[_Int, Field(ge=2, le=365)] = 20
    news_min_articles: Annotated[_Int, Field(ge=1)] = 5
    z_full: Annotated[_Num, Field(gt=0, le=100)] = 6.0
    cost: ScreeningCostConfig = Field(default_factory=ScreeningCostConfig)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if set(self.weights) != set(_SCREEN_SOURCES):
            missing = sorted(set(_SCREEN_SOURCES) - set(self.weights))
            raise ValueError(f"weights need one entry per source; missing {missing}")
        if len(set(self.mandatory)) != len(self.mandatory):
            raise ValueError("mandatory must not repeat a source")
        if self.move_min_obs > self.move_lookback:
            raise ValueError(
                f"need move_min_obs ({self.move_min_obs}) <= move_lookback ({self.move_lookback})"
            )
        if self.z_full < max(self.move_z, self.news_z):
            raise ValueError(
                f"z_full ({self.z_full}) must be at least move_z and news_z, or a score would "
                "pass 1 below its own threshold"
            )
        return self


class BlackLittermanConfig(_Frozen):
    """Pod views to expected returns (Stage 41, `atlas.portfolio.black_litterman`).

    `prior`: `zero_alpha` (pi is the momentum tilt only) or `equilibrium` (pi = delta Sigma
    w_mkt plus the tilt). `market_sharpe` ((0, 2]): the Sharpe ratio of the market that sets
    delta. `momentum_ic` ([-0.1, 0.1]): the information coefficient of the momentum tilt
    (0 turns it off) at `momentum_horizon_days` sessions. `tau` ((0, 1]): the uncertainty
    of the prior. `max_abs_mu` ((0, 5]): the largest |annual return| of a view or of the
    posterior (fraction per year). `short_horizon_days`: views with a shorter horizon are
    shrunk toward the prior. `default_trust` ([0, 10]): the trust of a pod without one.
    `max_confidence` ((0, 1]) and `min_confidence`: a view's effective confidence lies in
    [min, max]; below the minimum the view is dropped. `max_proposal_age_sessions`: older
    proposals are dropped as stale. `max_model_age_sessions`: an older risk model is an
    error.
    """

    prior: Literal["zero_alpha", "equilibrium"] = "zero_alpha"
    market_sharpe: Annotated[_Num, Field(gt=0, le=2)] = 0.4
    momentum_ic: Annotated[_Num, Field(ge=-0.1, le=0.1)] = 0.01
    momentum_horizon_days: Annotated[_Int, Field(ge=1, le=252)] = 21
    tau: Annotated[_Num, Field(gt=0, le=1)] = 0.05
    max_abs_mu: Annotated[_Num, Field(gt=0, le=5)] = 0.50
    short_horizon_days: Annotated[_Int, Field(ge=1, le=252)] = 5
    default_trust: Annotated[_Num, Field(ge=0, le=10)] = 1.0
    max_confidence: Annotated[_Num, Field(gt=0, le=1)] = 0.95
    min_confidence: Annotated[_Num, Field(gt=0, lt=0.5)] = 1e-6
    max_proposal_age_sessions: Annotated[_Int, Field(ge=1, le=252)] = 10
    max_model_age_sessions: Annotated[_Int, Field(ge=1, le=252)] = 30

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.min_confidence >= self.max_confidence:
            raise ValueError(
                f"min_confidence ({self.min_confidence}) must be below max_confidence "
                f"({self.max_confidence})"
            )
        return self


def _default_etf_sectors() -> FrozenDict[str, str]:
    return FrozenDict(
        {
            "XLB": "Materials",
            "XLC": "Communication Services",
            "XLE": "Energy",
            "XLF": "Financials",
            "XLI": "Industrials",
            "XLK": "Information Technology",
            "XLP": "Consumer Staples",
            "XLRE": "Real Estate",
            "XLU": "Utilities",
            "XLV": "Health Care",
            "XLY": "Consumer Discretionary",
        }
    )


class OptimizerConfig(_Frozen):
    """The portfolio optimiser (Stage 42, `atlas.portfolio.optimizer`).

    `solvers` (tried in order): CLARABEL, SCS, OSQP. `cost_aversion` ((0, 10]): multiplier on
    the one-way trading cost, 2 because a position is opened and later closed.
    `borrow_aversion` ([0, 10]): multiplier on the annual borrow fee of shorts.
    `held_horizon_sessions` (1-504): the cost horizon of a held name that has no view.
    `relaxation_order` (turnover, style; first = given up first; may be empty): the soft
    limits that may be relaxed when the fund problem is infeasible. `vol_tolerance`
    ((0, 0.1]): relative accuracy of the vol target. `max_weight_proposal_age_sessions`
    (0-252; 0 = same day): an older target-weight proposal is not traded on.
    `dust_alert_share` ((0, 1]): alert when dust removes more than this share of a pod's
    gross. `etf_sectors`: the sector of each sector ETF, for the sector net cap; every value
    is a sector of `quant.risk_model.factor_model.sectors`. A map in fund.yaml is the whole
    map: an ETF it does not list counts in no sector cap.
    """

    solvers: Annotated[tuple[Literal["CLARABEL", "SCS", "OSQP"], ...], Field(min_length=1)] = (
        "CLARABEL",
        "SCS",
        "OSQP",
    )
    cost_aversion: Annotated[_Num, Field(gt=0, le=10)] = 2.0
    borrow_aversion: Annotated[_Num, Field(ge=0, le=10)] = 1.0
    held_horizon_sessions: Annotated[_Int, Field(ge=1, le=504)] = 21
    relaxation_order: tuple[Literal["turnover", "style"], ...] = ("turnover", "style")
    vol_tolerance: Annotated[_Num, Field(gt=0, le=0.1)] = 0.005
    max_weight_proposal_age_sessions: Annotated[_Int, Field(ge=0, le=252)] = 0
    dust_alert_share: Annotated[_Num, Field(gt=0, le=1)] = 0.25
    etf_sectors: FrozenMap[str, _Name] = Field(default_factory=_default_etf_sectors)

    @field_validator("etf_sectors", mode="before")
    @classmethod
    def _normalise_tickers(cls, value: object) -> object:
        if not isinstance(value, Mapping):
            return value
        out: dict[str, object] = {}
        for raw, sector in value.items():
            symbol = normalize_symbol(str(raw))
            if symbol in out:
                raise ValueError(f"etf_sectors lists {symbol} twice")
            out[symbol] = sector
        return out

    @field_validator("solvers", "relaxation_order", mode="after")
    @classmethod
    def _no_repeats(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if len(set(value)) != len(value):
            raise ValueError(f"duplicate entries: {list(value)}")
        return value


class PortfolioConfig(_Frozen):
    """Portfolio management (Phase 5). `screening`: the research funnel (Stage 37).
    `black_litterman`: the views-to-returns step (Stage 41). `optimizer`: the constrained
    optimiser (Stage 42)."""

    screening: ScreeningConfig = Field(default_factory=ScreeningConfig)
    black_litterman: BlackLittermanConfig = Field(default_factory=BlackLittermanConfig)
    optimizer: OptimizerConfig = Field(default_factory=OptimizerConfig)


class AtlasConfig(BaseSettings):
    """The whole configuration. Build it with `load_config()`; `AtlasConfig()` alone gives
    the code defaults and reads nothing from the environment."""

    model_config = SettingsConfigDict(
        env_prefix="ATLAS__", env_nested_delimiter="__", frozen=True, extra="forbid"
    )

    profile: Profile = "dev"
    fund: FundConfig = Field(default_factory=FundConfig)
    limits: LimitsConfig = Field(default_factory=LimitsConfig)
    pods: _PodMap = Field(default_factory=_default_pods)
    data: DataConfig = Field(default_factory=DataConfig)
    quant: QuantConfig = Field(default_factory=QuantConfig)
    llm: LLMConfig = Field(default_factory=LLMConfig)
    agents: AgentsConfig = Field(default_factory=AgentsConfig)
    orchestration: OrchestrationConfig = Field(default_factory=OrchestrationConfig)
    portfolio: PortfolioConfig = Field(default_factory=PortfolioConfig)
    backtest: BacktestConfig = Field(default_factory=BacktestConfig)
    calendar: CalendarConfig = Field(default_factory=CalendarConfig)
    secrets: Secrets = Field(default_factory=Secrets)

    @model_validator(mode="after")
    def _check_pods(self) -> Self:
        total = math.fsum(pod.risk_budget for pod in self.pods.values())
        if not math.isclose(total, 1.0, abs_tol=1e-9):
            per_pod = {pod_id: pod.risk_budget for pod_id, pod in self.pods.items()}
            raise ValueError(f"pod risk budgets sum to {total:.6g}, expected 1.0: {per_pod}")
        for pod_id, pod in self.pods.items():
            if pod.universe not in self.data.universes:
                known = ", ".join(sorted(self.data.universes))
                raise ValueError(
                    f"pods.{pod_id}.universe: unknown universe {pod.universe!r}; known: {known}"
                )
        return self

    @model_validator(mode="after")
    def _check_macro_universes(self) -> Self:
        """`agents.macro.etf_universe` and `sector_universe` name universes of
        `data.universes`, and the ETF universe is a ticker list (Stage 33 audit A6: an unknown
        name would otherwise fail only in the middle of a run)."""
        macro = self.agents.macro
        known = ", ".join(sorted(self.data.universes))
        for key in ("etf_universe", "sector_universe"):
            name = getattr(macro, key)
            if name not in self.data.universes:
                raise ValueError(f"agents.macro.{key}: unknown universe {name!r}; known: {known}")
        if not self.data.universes[macro.etf_universe].tickers:
            raise ValueError(
                f"agents.macro.etf_universe: universe {macro.etf_universe!r} has no tickers "
                "(the macro economist needs a fixed list of ETFs)"
            )
        return self

    @model_validator(mode="after")
    def _check_screening_universe(self) -> Self:
        """`portfolio.screening.universe` names a universe of `data.universes` (Stage 37
        audit A3: an unknown name would otherwise fail only in the middle of a fund day)."""
        name = self.portfolio.screening.universe
        if name not in self.data.universes:
            known = ", ".join(sorted(self.data.universes))
            raise ValueError(
                f"portfolio.screening.universe: unknown universe {name!r}; known: {known}"
            )
        return self

    @model_validator(mode="after")
    def _check_etf_sectors(self) -> Self:
        """Every `portfolio.optimizer.etf_sectors` value is a sector of the risk model (Stage
        42: a misspelt sector would leave its ETF outside the sector net cap)."""
        known = self.quant.risk_model.factor_model.sectors
        for symbol, sector in self.portfolio.optimizer.etf_sectors.items():
            if sector not in known:
                raise ValueError(
                    f"portfolio.optimizer.etf_sectors.{symbol}: unknown sector {sector!r}; "
                    f"known: {', '.join(known)}"
                )
        return self

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """Only explicit init values; `load_config` assembles every other layer itself."""
        return (init_settings,)


class _UniqueKeyLoader(yaml.SafeLoader):
    """`yaml.SafeLoader` that rejects a key repeated within one mapping.

    YAML merge keys work as in YAML 1.1: `<<: *anchor` (or a list of anchors, earlier ones
    winning) supplies keys that the mapping's own keys override. Only keys written in the
    mapping itself, `<<` included, count as repeats.
    """


_MERGE_TAG = "tag:yaml.org,2002:merge"


def _construct_unique_mapping(loader: _UniqueKeyLoader, node: yaml.Node) -> dict[Any, Any]:
    if not isinstance(node, yaml.MappingNode):
        raise yaml.constructor.ConstructorError(
            None, None, f"expected a mapping, got {type(node).__name__}", node.start_mark
        )
    seen: set[Any] = set()
    for key_node, _ in node.value:
        key = "<<" if key_node.tag == _MERGE_TAG else loader.construct_object(key_node)
        try:
            hash(key)
        except TypeError:
            raise yaml.constructor.ConstructorError(
                None, None, f"unhashable key {key!r}", key_node.start_mark
            ) from None
        if key in seen:
            raise yaml.constructor.ConstructorError(
                None, None, f"duplicate key {key!r}", key_node.start_mark
            )
        seen.add(key)
    loader.flatten_mapping(node)
    return loader.construct_mapping(node)


_UniqueKeyLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, _construct_unique_mapping
)


def _read_yaml(path: Path) -> dict[str, Any]:
    """Parse one YAML file; a missing or empty file is an empty layer."""
    if not path.is_file():
        return {}
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError as exc:
        raise ConfigError(f"{path}: not valid UTF-8 text ({exc.reason})") from exc
    except OSError as exc:
        raise ConfigError(f"{path}: cannot read: {exc.strerror}") from exc
    try:
        # _UniqueKeyLoader is a SafeLoader subclass, so this is a safe load.
        data = yaml.load(text, Loader=_UniqueKeyLoader)
    except yaml.MarkedYAMLError as exc:
        line = exc.problem_mark.line + 1 if exc.problem_mark is not None else "?"
        raise ConfigError(f"{path}: invalid YAML at line {line}: {exc.problem}") from exc
    except yaml.YAMLError as exc:
        raise ConfigError(f"{path}: invalid YAML: {exc}") from exc
    if data is None:
        return {}
    if not isinstance(data, dict):
        raise ConfigError(f"{path}: top level must be a mapping, got {type(data).__name__}")
    return data


def read_config_file(path: Path) -> dict[str, Any]:
    """Parse one YAML file under `config/` with the loader's rules: UTF-8, no repeated keys
    (YAML merge keys allowed), a mapping at the top. A missing or empty file is `{}`; errors
    raise `ConfigError` naming the file. For reference files that `load_config` does not read
    (Stage 08 ticker renames).
    """
    return _read_yaml(path)


def _deep_merge(*layers: Mapping[str, Any]) -> dict[str, Any]:
    """Merge layers left to right: mappings merge recursively, lists and scalars replace."""
    merged: dict[str, Any] = {}
    for layer in layers:
        for key, value in layer.items():
            if isinstance(value, Mapping):
                current = merged.get(key)
                merged[key] = _deep_merge(current if isinstance(current, Mapping) else {}, value)
            else:
                merged[key] = value
    return merged


_ENV_PREFIX = "ATLAS__"
# Top-level keys that YAML, env vars and overrides may set.
_SECTIONS = frozenset(
    {
        "fund",
        "limits",
        "pods",
        "data",
        "quant",
        "llm",
        "agents",
        "orchestration",
        "portfolio",
        "backtest",
        "calendar",
    }
)
_RESERVED = {
    "secrets": "'secrets' may only come from environment variables or .env",
    "profile": "'profile' may only come from load_config(profile=...)",
}


def _check_reserved(layer: Mapping[str, Any], source: str) -> None:
    for key, why in _RESERVED.items():
        if key in layer:
            raise ConfigError(f"{source}: {why}")


def _check_env_names(names: list[str], source: str) -> None:
    """Reject `ATLAS__<x>__...` names whose section `<x>` is not a config section."""
    for name in names:
        if not name.upper().startswith(_ENV_PREFIX):
            continue
        section = name[len(_ENV_PREFIX) :].split("__", 1)[0].lower()
        if section in _RESERVED:
            raise ConfigError(f"{source}: {name} is not allowed; {_RESERVED[section]}")
        if section not in _SECTIONS:
            valid = ", ".join(sorted(_SECTIONS))
            raise ConfigError(f"{source}: {name} names no config section; valid: {valid}")


def _env_layers(dotenv_path: Path) -> list[dict[str, Any]]:
    """The `.env` layer then the process-env layer, from `ATLAS__` variables only."""
    file_vars = dotenv_values(dotenv_path) if dotenv_path.is_file() else {}
    _check_env_names(list(file_vars), str(dotenv_path))
    _check_env_names(list(os.environ), "environment")
    options: dict[str, Any] = {
        "env_prefix": _ENV_PREFIX,
        "env_nested_delimiter": "__",
        "case_sensitive": False,
    }
    dotenv = _run_source(
        DotEnvSettingsSource(AtlasConfig, env_file=dotenv_path, **options), dotenv_path
    )
    env = _run_source(EnvSettingsSource(AtlasConfig, **options), "environment")
    # The .env source also returns unprefixed keys (e.g. fred_api_key); keep config sections.
    layers = [{k: v for k, v in dotenv.items() if k in _SECTIONS}, env]
    for layer in layers:
        _upper_etf_tickers(layer)
    return layers


def _upper_etf_tickers(layer: dict[str, Any]) -> None:
    """Env var names are read lower-cased, so `..ETF_SECTORS__XLK` arrives as `xlk` and would
    merge beside the YAML `XLK` instead of replacing it: put the tickers back in upper case."""
    portfolio = layer.get("portfolio")
    optimizer = portfolio.get("optimizer") if isinstance(portfolio, dict) else None
    etfs = optimizer.get("etf_sectors") if isinstance(optimizer, dict) else None
    if isinstance(optimizer, dict) and isinstance(etfs, dict):
        optimizer["etf_sectors"] = {normalize_symbol(str(k)): v for k, v in etfs.items()}


def _run_source(source: PydanticBaseSettingsSource, origin: object) -> dict[str, Any]:
    """Call a pydantic-settings source, turning its JSON parse errors into `ConfigError`."""
    try:
        return source()
    except SettingsError as exc:
        # The message names the field, never the value: 'error parsing value for field "x" ...'
        match = re.search(r'field "(\w+)"', str(exc))
        section = match.group(1).upper() if match else "<SECTION>"
        raise ConfigError(f"{origin}: an ATLAS__{section}__* value is not valid JSON") from exc


def _read_secrets(dotenv_path: Path) -> Secrets:
    """Each `Secrets` field from the env var of the same name (upper case), else from `.env`.

    Empty values (as copied from `.env.example`) count as unset.
    """
    file_vars = dotenv_values(dotenv_path) if dotenv_path.is_file() else {}
    env = {k.upper(): v for k, v in os.environ.items()}
    dotenv = {k.upper(): v for k, v in file_vars.items()}
    values: dict[str, str] = {}
    for field in Secrets.model_fields:
        value = env.get(field.upper()) or dotenv.get(field.upper())
        if value:
            values[field] = value
    return Secrets.model_validate(values)


def _yaml_layers(config_dir: Path, profile: str) -> list[dict[str, Any]]:
    """The YAML layers in merge order, each shaped like the `AtlasConfig` tree."""
    fund_layer = _read_yaml(config_dir / "fund.yaml")
    _check_reserved(fund_layer, str(config_dir / "fund.yaml"))
    layers = [
        fund_layer,
        {"limits": _read_yaml(config_dir / "limits.yaml")},
        {"data": {"universes": _read_yaml(config_dir / "universe.yaml")}},
    ]
    pods_dir = config_dir / "pods"
    if pods_dir.is_dir():
        for path in sorted(pods_dir.glob("*.yaml")):
            layers.append({"pods": {path.stem: _read_yaml(path)}})
    profile_path = config_dir / "profiles" / f"{profile}.yaml"
    profile_layer = _read_yaml(profile_path)
    _check_reserved(profile_layer, str(profile_path))
    layers.append(profile_layer)
    return layers


def _default_layer(config_dir: Path) -> dict[str, Any]:
    """The code defaults as a merge layer.

    Pod files, universe.yaml and `portfolio.optimizer.etf_sectors` define whole collections:
    when any `pods/*.yaml` exists the default pods are dropped (deleting a file removes that
    pod), a non-empty universe.yaml replaces the default universes, and an `etf_sectors` set
    in fund.yaml replaces the default map (deleting a line removes that ETF). Later layers
    still merge into entries.
    """
    defaults = AtlasConfig().model_dump(exclude={"secrets"})
    pods_dir = config_dir / "pods"
    if pods_dir.is_dir() and any(pods_dir.glob("*.yaml")):
        del defaults["pods"]
    if _read_yaml(config_dir / "universe.yaml"):
        del defaults["data"]["universes"]
    portfolio = _read_yaml(config_dir / "fund.yaml").get("portfolio")
    optimizer = portfolio.get("optimizer") if isinstance(portfolio, Mapping) else None
    if isinstance(optimizer, Mapping) and "etf_sectors" in optimizer:
        del defaults["portfolio"]["optimizer"]["etf_sectors"]
    return defaults


def _format_errors(exc: ValidationError, profile: str) -> str:
    lines = [f"Invalid configuration (profile {profile!r}):"]
    for err in exc.errors():
        loc = ".".join(str(part) for part in err["loc"]) or "<root>"
        lines.append(f"  {loc}: {err['msg']}")
    return "\n".join(lines)


def load_config(
    profile: str = "dev",
    overrides: dict[str, Any] | None = None,
    config_dir: Path | None = None,
) -> AtlasConfig:
    """Load and validate the configuration for `profile`.

    Layers, lowest first: code defaults < fund.yaml < limits.yaml < universe.yaml <
    pods/*.yaml < profiles/<profile>.yaml < `.env` < `ATLAS__*` env vars < `overrides`.
    Mappings merge key by key and lists are replaced, except that the pod files, universe.yaml
    and fund.yaml's `etf_sectors` define whole collections (see `_default_layer`); `.yml` files
    are rejected.
    `config_dir` defaults to `./config`; `.env` is read from its parent directory. Secrets
    come only from env vars or `.env`. Raises `ConfigError` naming the file, variable or
    dotted key at fault (never a value).
    """
    if profile not in PROFILES:
        raise ConfigError(f"Unknown profile {profile!r}; expected one of: {', '.join(PROFILES)}")
    config_dir = Path.cwd() / "config" if config_dir is None else Path(config_dir)
    if not config_dir.is_dir():
        raise ConfigError(f"config directory not found: {config_dir}")
    stray = sorted(config_dir.rglob("*.yml"))
    if stray:
        raise ConfigError(f"{stray[0]}: use the .yaml extension; .yml files are not read")

    overrides = overrides or {}
    _check_reserved(overrides, "overrides")
    dotenv_path = config_dir.parent / ".env"

    defaults = _default_layer(config_dir)
    data = _deep_merge(
        defaults,
        *_yaml_layers(config_dir, profile),
        *_env_layers(dotenv_path),
        overrides,
        {"profile": profile},
    )
    try:
        return AtlasConfig(**data, secrets=_read_secrets(dotenv_path))
    except ValidationError as exc:
        # `from None`: the formatted message keeps every location and reason, while the
        # original error would echo input values, e.g. a secret pasted into a YAML file.
        raise ConfigError(_format_errors(exc, profile)) from None


def _canonical_decimals(value: Any) -> Any:
    """`value` with every `Decimal` as a plain fixed-point string without trailing zeros, so
    equal amounts written differently (`1.0e7`, `10000000.00`) dump alike; zero is `"0"`."""
    if isinstance(value, Decimal):
        return "0" if value.is_zero() else format(value.normalize(), "f")
    if isinstance(value, Mapping):
        return {key: _canonical_decimals(item) for key, item in value.items()}
    if isinstance(value, list | tuple):
        return [_canonical_decimals(item) for item in value]
    return value


def config_fingerprint(cfg: AtlasConfig) -> str:
    """Stable 12-hex-char tag of every non-secret setting, for labelling runs.

    SHA-256 of the canonical JSON dump (sorted keys, Decimals by value) with `secrets`
    excluded, so the same settings give the same tag on any machine and in any process.
    """
    dump = _canonical_decimals(cfg.model_dump(exclude={"secrets"}))
    payload = json.dumps(to_jsonable_python(dump), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()[:12]
