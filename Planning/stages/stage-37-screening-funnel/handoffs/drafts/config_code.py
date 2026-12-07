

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


def _default_screen_weights() -> dict[str, float]:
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
    agents: Annotated[tuple[NonEmptyStr, ...], Field(min_length=1)] = _RESEARCH_AGENTS
    count_agent: NonEmptyStr = "research_director"
    first_step: NonEmptyStr = "round-1"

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

    universe: NonEmptyStr = "sp500"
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

    @property
    def source_weights(self) -> "dict[ScreenSource, float]":
        """`weights` keyed by `ScreenSource`."""
        return {ScreenSource(k): float(v) for k, v in self.weights.items()}


class PortfolioConfig(_Frozen):
    """Portfolio management (Phase 5). `screening`: the research funnel (Stage 37)."""

    screening: ScreeningConfig = Field(default_factory=ScreeningConfig)
