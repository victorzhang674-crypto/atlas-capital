"""The synthetic world of the optimiser tests (Stage 42) and the independent `Oracle`.

Units: weights are fractions of NAV (shorts negative); factor covariance `f` and specific
variance `d` are **daily** (as a `RiskModel`'s); NAV and ADV are US dollars; vols and caps are
annual fractions. Stocks are named `S000, S001, ...`; stock `i` sits in `sectors[i % len]`
(`sector_labels`). Every draw is from `default_rng(seed)`.

The `Oracle` recomputes every limit from first principles on the dense `P x model.cov()`. It
must stay independent of `atlas.portfolio.constraints` and `atlas.portfolio.vol_target`
(the stage's acceptance test rests on that), so this module imports neither at module level;
only the `market` builder imports the `MarketInputs` type, inside the function.

The pod builders (`view_pod`, `weight_pod`, `held_pod`) import `PodInput` inside the function,
for the same reason.
"""

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

import numpy as np
import pandas as pd
from bl_world import AS_OF, MODEL_DAY

from atlas.core.config import AtlasConfig, LimitsConfig, PodMandate
from atlas.core.types.portfolio import PodStatus
from atlas.quant.regime.state import RegimeState
from atlas.quant.risk_model.factor_model import MARKET, STYLE_NAMES, RiskModel

if TYPE_CHECKING:
    from atlas.portfolio.constraints import MarketInputs
    from atlas.portfolio.optimizer import PodInput

SECTORS = ("Energy", "Financials", "Health Care", "Information Technology")
ALL_SECTORS = (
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
SPDRS = ("XLB", "XLC", "XLE", "XLF", "XLI", "XLK", "XLP", "XLRE", "XLU", "XLV", "XLY")
STYLES = ("momentum", "value")
ORACLE_TOL = 1e-9
"""The oracle's own tolerance at the true limits (deliberately not the code's constant)."""


def stock_names(n: int) -> tuple[str, ...]:
    return tuple(f"S{i:03d}" for i in range(n))


def sector_labels(n: int, sectors: Sequence[str] = SECTORS) -> dict[str, str]:
    """The sector of each of the `n` stocks of `risk_model` (the generator's own labels)."""
    return {s: sectors[i % len(sectors)] for i, s in enumerate(stock_names(n))}


def risk_model(
    n: int,
    *,
    seed: int,
    sectors: Sequence[str] = SECTORS,
    styles: Sequence[str] = STYLES,
    x: np.ndarray | None = None,
    specific: np.ndarray | Sequence[float] | None = None,
    etfs: Sequence[str] = ("SPY",),
) -> RiskModel:
    """A valid model of `n` stocks then `etfs`, factors `market, *sectors, *styles`, with
    `F = A A' + eps I` (daily). `x` ((n + len(etfs)) x K) and `specific` (daily specific
    variance, one per name) replace the drawn ones."""
    rng = np.random.default_rng(seed)
    symbols = (*stock_names(n), *etfs)
    factors = (MARKET, *sectors, *styles)
    k = len(factors)
    drawn_x = np.zeros((len(symbols), k))
    drawn_x[:, 0] = 1.0
    for i in range(n):
        drawn_x[i, 1 + i % len(sectors)] = 1.0
    drawn_x[:, 1 + len(sectors) :] = rng.normal(size=(len(symbols), len(styles)))
    for j in range(n, len(symbols)):  # ETFs: time-series betas
        drawn_x[j, 1 : 1 + len(sectors)] = rng.uniform(0.0, 0.3, size=len(sectors))
        drawn_x[j, 1 + len(sectors) :] *= 0.1
    a = rng.normal(size=(k, k)) * 0.0015
    f = a @ a.T + 1e-5 * np.eye(k)
    f[0, 0] += 0.008**2
    drawn_d = rng.uniform(0.008, 0.02, size=len(symbols)) ** 2
    return RiskModel(
        as_of=MODEL_DAY,
        symbols=symbols,
        factors=factors,
        x=drawn_x if x is None else x,
        f=(f + f.T) / 2,
        d=drawn_d if specific is None else np.asarray(specific, dtype="float64"),
        etfs=tuple(etfs),
    )


def diagonal_model(specific: Sequence[float], *, spy_specific: float = 1e-4) -> RiskModel:
    """Names `S000..` with the given daily specific variances, then `SPY`: a market factor of
    negligible variance, no style and no sector. Every name is listed as an ETF, so none has a
    sector. The covariance is diagonal to about 1e-20."""
    n = len(specific)
    symbols = (*stock_names(n), "SPY")
    return RiskModel(
        as_of=MODEL_DAY,
        symbols=symbols,
        factors=(MARKET,),
        x=np.ones((n + 1, 1)),
        f=np.array([[1e-20]]),
        d=np.array([*specific, spy_specific], dtype="float64"),
        etfs=symbols,
    )


def loose_limits(**over: Any) -> LimitsConfig:
    """Limits that bind nothing in a small book, with `over` replacing any of them."""
    values: dict[str, Any] = {
        "max_gross": 5.0,
        "max_single_long": 1.0,
        "max_single_short": 1.0,
        "net_min": -1.0,
        "net_max": 1.0,
        "beta_min": -2.0,
        "beta_max": 2.0,
        "max_sector_net": 1.0,
        "max_style_exposure_sigma": 5.0,
        "max_turnover": 10.0,
        "min_position": 0.0,
        "target_vol_annual": 0.99,
    }
    values.update(over)
    return LimitsConfig(**values)


def config_with(limits: LimitsConfig | None = None) -> AtlasConfig:
    """The default config with `limits` (default: `loose_limits()`) in place of its own."""
    return AtlasConfig().model_copy(update={"limits": limits or loose_limits()})


def market(
    symbols: Sequence[str],
    *,
    nav: float = 1e7,
    adv: float | Mapping[str, float] = 1e12,
    shortable: bool | Mapping[str, bool | float] = True,
) -> "MarketInputs":
    """`MarketInputs` at `AS_OF`: a number or bool applies to every name; a mapping only to the
    names it lists (so a name can be missing). A NaN shortable flag is kept as NaN: it means
    unknown."""
    from atlas.portfolio.constraints import MarketInputs

    adv_map = adv if isinstance(adv, Mapping) else dict.fromkeys(symbols, adv)
    short_map = shortable if isinstance(shortable, Mapping) else dict.fromkeys(symbols, shortable)
    return MarketInputs(
        as_of=AS_OF,
        nav=nav,
        adv_usd=pd.Series(adv_map, dtype="float64"),
        shortable=pd.Series(short_map),
    )


def regime(scalar: float = 1.0) -> RegimeState:
    return RegimeState(
        as_of=AS_OF,
        data_date=MODEL_DAY,
        vol_regime="NORMAL",
        trend_regime="UP",
        hmm_probs=None,
        hmm_labels=(),
        macro_quadrant=None,
        stress_flag=False,
        risk_scalar=scalar,
    )


def _pod(pod: str, status: str, **kw: Any) -> "PodInput":
    """A `PodInput` of `status` at `AS_OF` with a permissive mandate and no book unless given."""
    from atlas.portfolio.optimizer import PodInput

    values: dict[str, Any] = {
        "budget": 0.5,
        "mandate": PodMandate(max_gross=4.0),
        "book": {},
        "book_as_of": AS_OF,
        "proposal_as_of": AS_OF,
    }
    values.update(kw)
    return PodInput(pod=pod, status=PodStatus(status), **values)


def view_pod(pod: str, mu: Mapping[str, float], **kw: Any) -> "PodInput":
    """A pod whose views give annual `mu`; a `horizon_days` of 63 per name unless given."""
    kw.setdefault("horizon_days", dict.fromkeys(mu, 63.0))
    return _pod(pod, "OPTIMIZED", mu=dict(mu), **kw)


def weight_pod(pod: str, weights: Mapping[str, float], **kw: Any) -> "PodInput":
    """A pod that sends target `weights` (NAV fractions)."""
    return _pod(pod, "WEIGHTS", weights=dict(weights), **kw)


def standing_pod(pod: str, weights: Mapping[str, float], **kw: Any) -> "PodInput":
    """A pod that was not due: `weights` is its standing request (NAV fractions)."""
    return _pod(pod, "STANDING", weights=dict(weights), **kw)


def held_pod(
    pod: str, book: Mapping[str, float], *, status: str = "HELD_NO_PROPOSAL", **kw: Any
) -> "PodInput":
    """A pod that holds its `book`. A `FLAT` pod comes from a proposal, so it is dated."""
    kw.setdefault("proposal_as_of", AS_OF if status == "FLAT" else None)
    return _pod(pod, status, book=dict(book), **kw)


def world500(seed: int) -> "tuple[RiskModel, MarketInputs, dict[str, str]]":
    """500 stocks, SPY and the 11 sector SPDRs under 20 factors (market, 11 sectors, 8 styles),
    with their market inputs (an ADV that binds nothing) and the stocks' sectors. `pods500`
    gives its pods."""
    model = risk_model(
        500, seed=seed, sectors=ALL_SECTORS, styles=STYLE_NAMES, etfs=("SPY", *SPDRS)
    )
    return model, market(model.symbols, adv=1e9), sector_labels(500, ALL_SECTORS)


def pods500(seed: int) -> "tuple[list[PodInput], dict[str, float]]":
    """Task 13's pods over `world500`'s 500 stocks, and the fund's book (their sum, gross about
    1.5): view pods of 300, 100 and 12 names, a weight pod of 120 names in pairs (some legs
    below 0.25%) and a weight pod of 40. Some names are shared; together they ask for every
    stock."""
    rng = np.random.default_rng(seed)
    names = stock_names(500)

    def book(universe: Sequence[str], held: int, gross: float) -> dict[str, float]:
        chosen = [str(s) for s in rng.choice(universe, size=held, replace=False)]
        sizes = rng.uniform(0.5, 1.5, held) * np.where(rng.random(held) < 0.6, 1.0, -1.0)
        sizes *= gross / np.abs(sizes).sum()
        return dict(zip(chosen, sizes.tolist(), strict=True))

    def views(universe: Sequence[str]) -> dict[str, float]:
        return dict(zip(universe, rng.normal(0.01, 0.08, len(universe)).tolist(), strict=True))

    pairs = names[340:460]
    legs = rng.uniform(0.001, 0.006, 60)
    paired = {s: float(legs[i // 2]) * (1.0 if i % 2 == 0 else -1.0) for i, s in enumerate(pairs)}
    last = names[460:]
    mandate = PodMandate(max_gross=2.0, max_names=500)
    common: dict[str, Any] = {"mandate": mandate}
    pods = [
        view_pod(
            "v300", views(names[:300]), budget=0.3, book=book(names[:300], 90, 0.45), **common
        ),
        view_pod(
            "v100", views(names[250:350]), budget=0.2, book=book(names[250:350], 40, 0.25), **common
        ),
        view_pod(
            "v12", views(names[350:362]), budget=0.1, book=book(names[350:362], 8, 0.1), **common
        ),
        weight_pod("pairs", paired, budget=0.25, book=dict(paired), **common),
        weight_pod("w40", book(last, 40, 0.3), budget=0.15, book=book(last, 40, 0.25), **common),
    ]
    held = {s for pod in pods for s in pod.book}
    current = {s: math.fsum(pod.book.get(s, 0.0) for pod in pods) for s in sorted(held)}
    return pods, current


class Oracle:
    """Every limit of R10, recomputed in numpy on the dense annual covariance.

    Names are all of the model's; a weight mapping leaves the others at 0. `labels` is the
    stocks' sector (the generator's own), `etf_sectors` the sector ETFs'; `w0` is the current
    book, `turnover_offset` the closing trades of names left out. `shrink_only` and `box` are
    the exact boxes a caller adds. `breaches` keys are `(report name, symbol)`, the symbol ""
    except for shortability, and map to `(value, threshold)`.
    """

    def __init__(
        self,
        model: RiskModel,
        nav: float,
        adv_usd: Mapping[str, float],
        shortable: Mapping[str, bool],
        limits: LimitsConfig,
        *,
        labels: Mapping[str, str],
        etf_sectors: Mapping[str, str] | None = None,
        w0: Mapping[str, float] | None = None,
        vol_cap: float | None = None,
        turnover_offset: float = 0.0,
        shrink_only: Iterable[str] = (),
        box: tuple[Mapping[str, float], Mapping[str, float]] | None = None,
        periods: int = 252,
        benchmark: str = "SPY",
    ) -> None:
        self.symbols = tuple(sorted(model.symbols))
        order = [model.symbols.index(s) for s in self.symbols]
        x = model.x[order]
        self.cov = periods * (x @ model.f @ x.T + np.diag(model.d[order]))
        self.x = x
        self.factors = model.factors
        self.limits = limits
        self.vol_cap = vol_cap
        self.offset = turnover_offset
        etf_sectors = etf_sectors or AtlasConfig().portfolio.optimizer.etf_sectors
        self.sector = [labels.get(s) or etf_sectors.get(s) for s in self.symbols]
        self.w0 = self.vector(w0 or {})
        spy = self.symbols.index(benchmark)
        self.betas = self.cov[:, spy] / self.cov[spy, spy]
        # Only a real True flag allows any short. A missing or NaN flag is unknown (None): the
        # book's short may stay but may not grow. Anything else bars the short.
        flags = [shortable.get(s) for s in self.symbols]
        self.short_ok: list[bool | None] = [
            None if v is None or pd.isna(v) else isinstance(v, bool | np.bool_) and bool(v)
            for v in flags
        ]
        self.adv_cap: list[float | None] = []
        for s in self.symbols:
            adv = adv_usd.get(s, math.nan)
            usable = math.isfinite(adv) and adv > 0
            self.adv_cap.append(
                limits.max_liquidation_days * limits.liquidation_adv_frac * adv / nav
                if usable
                else None
            )
        self.shrink_only = set(shrink_only)
        self.box = box

    def vector(self, weights: Mapping[str, float] | pd.Series) -> np.ndarray:
        given = dict(weights.items())
        unknown = set(given) - set(self.symbols)
        assert not unknown, f"the oracle does not know {unknown}"
        out = np.array([float(given.get(s, 0.0)) for s in self.symbols])
        # every comparison with NaN is False, so a NaN book would look clean
        assert np.isfinite(out).all(), "the oracle needs finite weights"
        return out

    def gross(self, weights: Any) -> float:
        return float(np.abs(self.vector(weights)).sum())

    def net(self, weights: Any) -> float:
        return float(self.vector(weights).sum())

    def beta(self, weights: Any) -> float:
        return float(self.betas @ self.vector(weights))

    def sector_net(self, weights: Any) -> dict[str, float]:
        out: dict[str, float] = {}
        for sector, w in zip(self.sector, self.vector(weights), strict=True):
            if sector is not None:
                out[sector] = out.get(sector, 0.0) + float(w)
        return out

    def style(self, weights: Any) -> dict[str, float]:
        w = self.vector(weights)
        return {f: float(self.x[:, k] @ w) for k, f in enumerate(self.factors) if f in STYLE_NAMES}

    def vol(self, weights: Any) -> float:
        w = self.vector(weights)
        return math.sqrt(float(w @ self.cov @ w))

    def turnover(self, weights: Any) -> float:
        return float(np.abs(self.vector(weights) - self.w0).sum()) + self.offset

    def breaches(
        self,
        weights: Any,
        *,
        tol: float = ORACLE_TOL,
        relaxed: Mapping[str, float] | None = None,
    ) -> dict[tuple[str, str], tuple[float, float]]:
        lim, relaxed = self.limits, relaxed or {}
        out: dict[tuple[str, str], tuple[float, float]] = {}

        def upper(name: str, value: float, cap: float, symbol: str = "") -> None:
            if value > cap + tol:
                out[(name, symbol)] = (value, cap)

        def lower(name: str, value: float, floor: float, symbol: str = "") -> None:
            if value < floor - tol:
                out[(name, symbol)] = (value, floor)

        upper("gross", self.gross(weights), lim.max_gross)
        net, beta = self.net(weights), self.beta(weights)
        lower("net_min", net, lim.net_min)
        upper("net_max", net, lim.net_max)
        lower("beta_min", beta, lim.beta_min)
        upper("beta_max", beta, lim.beta_max)
        w = self.vector(weights)
        for i, s in enumerate(self.symbols):
            upper(f"single_long:{s}", float(w[i]), lim.max_single_long)
            upper(f"single_short:{s}", float(-w[i]), lim.max_single_short)
            shrink_lo, shrink_hi = min(0.0, self.w0[i]), max(0.0, self.w0[i])
            cap = self.adv_cap[i]
            if cap is None:
                lower(f"adv:{s}", float(w[i]), shrink_lo)
                upper(f"adv:{s}", float(w[i]), shrink_hi)
            else:
                upper(f"adv:{s}", float(abs(w[i])), cap)
            if self.short_ok[i] is None:
                lower("shortability", float(w[i]), shrink_lo, s)
            elif not self.short_ok[i]:
                lower("shortability", float(w[i]), 0.0, s)
            lo, hi = -math.inf, math.inf
            if s in self.shrink_only:
                lo, hi = shrink_lo, shrink_hi
            if self.box is not None:
                lo, hi = max(lo, self.box[0][s]), min(hi, self.box[1][s])
            lower(f"box:{s}", float(w[i]), lo)
            upper(f"box:{s}", float(w[i]), hi)
        for sector, value in self.sector_net(weights).items():
            upper(f"sector:{sector}", abs(value), lim.max_sector_net)
        for style, value in self.style(weights).items():
            name = f"style:{style}"
            upper(name, abs(value), relaxed.get(name, lim.max_style_exposure_sigma))
        upper("turnover", self.turnover(weights), relaxed.get("turnover", lim.max_turnover))
        if self.vol_cap is not None:
            upper("vol", self.vol(weights), self.vol_cap)
        return out


@dataclass(frozen=True, eq=False)
class AcceptanceWorld:
    """One random fund problem (Task 12), valid by construction. `labels` is the stocks'
    sector (the generator's own), `current` the fund's book (the sum of the pod books)."""

    model: RiskModel
    market: "MarketInputs"
    config: AtlasConfig
    scalar: float
    pods: "list[PodInput]"
    labels: dict[str, str]
    current: dict[str, float]


def _random_limits(rng: np.random.Generator, band: str) -> LimitsConfig:
    """Limits drawn around the shipped ones; `band` puts 0 inside the net and beta bands
    (`around`), or above them (`long`: both floors are positive) or below (`short`)."""
    floor = {
        "around": float(rng.uniform(-0.2, -0.02)),
        "long": float(rng.uniform(0.02, 0.15)),
        "short": float(rng.uniform(-0.5, -0.3)),
    }[band]
    width = float(rng.uniform(0.2, 0.6)) if band != "short" else float(rng.uniform(0.1, 0.25))
    beta_floor = floor + float(rng.uniform(-0.05, 0.0))
    single_long = float(rng.uniform(0.04, 0.25))
    single_short = float(rng.uniform(0.03, 0.2))
    return LimitsConfig(
        target_vol_annual=float(rng.uniform(0.05, 0.2)),
        max_gross=float(rng.uniform(0.8, 2.5)),
        net_min=floor,
        net_max=floor + width,
        beta_min=beta_floor,
        beta_max=beta_floor + width + 0.1,
        max_single_long=single_long,
        max_single_short=single_short,
        max_sector_net=float(rng.uniform(0.1, 0.6)),
        max_style_exposure_sigma=float(rng.uniform(0.1, 1.5)),
        max_turnover=float(rng.uniform(0.2, 2.0)),
        min_position=float(rng.choice([0.0, 0.0025, 0.0025])),
    )


def _random_book(
    rng: np.random.Generator, names: Sequence[str], gross: float, *, share: float = 0.5
) -> dict[str, float]:
    """A book of about `share` of `names` with total size `gross`, long-leaning."""
    held = [s for s in names if rng.random() < share]
    if not held:
        return {}
    sizes = rng.uniform(-0.6, 1.0, len(held))
    total = float(np.abs(sizes).sum())
    return {s: float(v) * gross / total for s, v in zip(held, sizes, strict=True)}


def _inside_mandate(book: Mapping[str, float], mandate: PodMandate) -> dict[str, float]:
    """`book` without the barred side and within `max_weight` (a pod's own stage clips it)."""
    cap = math.inf if mandate.max_weight is None else mandate.max_weight
    return {
        s: max(-cap, min(cap, v))
        for s, v in book.items()
        if (mandate.long_allowed if v > 0 else mandate.short_allowed)
    }


def acceptance_world(
    seed: int,
    *,
    n: int,
    n_etf: int,
    n_sector: int,
    n_style: int,
    n_view: int,
    n_weight: int,
    n_held: int,
    band: str,
) -> AcceptanceWorld:
    """A random world: `n` stocks, SPY and `n_etf` sector SPDRs under `n_sector` sectors and
    `n_style` styles, with `n_view` view pods, `n_weight` weight or standing pods and `n_held`
    held pods."""
    rng = np.random.default_rng(seed)
    etf_sectors = AtlasConfig().portfolio.optimizer.etf_sectors
    spdrs = [str(s) for s in rng.choice(SPDRS, size=n_etf, replace=False)]
    sectors = [str(s) for s in rng.choice(ALL_SECTORS, size=n_sector, replace=False)]
    for symbol in spdrs:  # a SPDR's own sector is one of the model's when there is room
        if etf_sectors[symbol] not in sectors and rng.random() < 0.7:
            sectors[int(rng.integers(len(sectors)))] = etf_sectors[symbol]
    sectors = list(dict.fromkeys(sectors))
    styles = [str(s) for s in rng.choice(STYLE_NAMES, size=n_style, replace=False)]
    model = risk_model(
        n,
        seed=int(rng.integers(2**31)),
        sectors=sectors,
        styles=styles,
        etfs=("SPY", *spdrs),
    )
    symbols = model.symbols
    limits = _random_limits(rng, band)
    adv = {s: float(10 ** rng.uniform(5.3, 8.5)) for s in symbols}
    shortable: dict[str, bool | float] = dict.fromkeys(symbols, True)
    for symbol in symbols:
        draw = rng.random()
        if draw < 0.08:
            shortable[symbol] = False
        elif draw < 0.14:
            shortable[symbol] = math.nan
        if rng.random() < 0.06:
            adv[symbol] = float(rng.choice([math.nan, 0.0]))
    count = n_view + n_weight + n_held
    budgets = rng.dirichlet(np.ones(count)) * float(rng.uniform(0.6, 1.0))
    budgets[rng.random(count) < 0.08] = 0.0
    kinds = ["view"] * n_view + ["weight"] * n_weight + ["held"] * n_held
    pods = []
    for i, kind in enumerate(kinds):
        side = rng.random()
        mandate = PodMandate(
            max_gross=float(rng.uniform(0.5, 2.0)),
            max_weight=None if rng.random() < 0.7 else float(rng.uniform(0.04, 0.12)),
            long_allowed=bool(side >= 0.05),
            short_allowed=bool(side <= 0.9),
        )
        pool = list(symbols)
        book = {}
        if rng.random() < 0.75:  # a pod's book was once inside its mandate
            book = _inside_mandate(
                _random_book(rng, pool, float(rng.uniform(0.1, 1.2)), share=0.4), mandate
            )
        if book and rng.random() < 0.15:
            book["ZZZ"] = float(rng.uniform(0.005, 0.04))  # not in the risk model
        closed = {s: "exit" for s in book if rng.random() < 0.1}
        shrink = frozenset(s for s in book if rng.random() < 0.1)
        common: dict[str, Any] = {
            "budget": float(budgets[i]),
            "mandate": mandate,
            "book": book,
            "closed": closed,
            "shrink_only": shrink,
        }
        name = f"{kind[0]}{i}"
        if kind == "view":
            wanted = [s for s in pool if rng.random() < 0.6] or [pool[0]]
            mu = {s: float(rng.normal(0.02, 0.12)) for s in wanted}
            pods.append(view_pod(name, mu, **common))
        elif kind == "weight":
            weights = _random_book(rng, pool, float(rng.uniform(0.1, 1.5)), share=0.4)
            if rng.random() < 0.1:
                weights = {}
            build = standing_pod if rng.random() < 0.4 else weight_pod
            if build is weight_pod:  # a standing request may predate a tighter mandate
                weights = _inside_mandate(weights, mandate)
            pods.append(build(name, weights, **common))
        else:
            status = str(rng.choice(["HELD_NO_PROPOSAL", "HELD_STALE_WEIGHTS"]))
            common.pop("book")
            pods.append(held_pod(name, book, status=status, **common))
    names = {s for pod in pods for s in pod.book}
    current = {s: math.fsum(pod.book.get(s, 0.0) for pod in pods) for s in names}
    return AcceptanceWorld(
        model=model,
        market=market(symbols, adv=adv, shortable=shortable),
        config=config_with(limits),
        scalar=float(rng.uniform(0.25, 1.0)),
        pods=pods,
        labels=sector_labels(n, sectors),
        current={s: v for s, v in sorted(current.items()) if v != 0.0},
    )
