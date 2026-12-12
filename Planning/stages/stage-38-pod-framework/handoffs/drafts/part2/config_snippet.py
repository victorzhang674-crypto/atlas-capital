class PodMandate(_Frozen):
    """What a pod may propose (Stage 38, `atlas.agents.pods.mandate`); a proposal outside it is
    clipped and the clip is logged.

    `long_allowed` / `short_allowed`: the sides the pod may hold (at least one). `max_names`:
    the most names a proposal may carry (views and target weights together). `max_gross`: the
    most gross of a proposal's target weights, a fraction of fund NAV (0.60 = 60%).
    `min_horizon_days` / `max_horizon_days`: the band of view horizons in trading days (a view
    outside it gets the nearest bound, its annual expected return unchanged). The defaults are
    permissive: a pod whose stage has not set its mandate yet is not clipped by it.
    """

    long_allowed: bool = True
    short_allowed: bool = True
    max_names: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=500)] = 50
    max_gross: Annotated[float, BeforeValidator(reject_bool), Field(gt=0, le=4)] = 2.0
    min_horizon_days: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=504)] = 1
    max_horizon_days: Annotated[int, BeforeValidator(reject_bool), Field(ge=1, le=504)] = 504

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if not (self.long_allowed or self.short_allowed):
            raise ValueError("a mandate must allow at least one side (long_allowed or short_allowed)")
        if self.min_horizon_days > self.max_horizon_days:
            raise ValueError(
                f"need min_horizon_days ({self.min_horizon_days}) <= max_horizon_days "
                f"({self.max_horizon_days})"
            )
        return self


class PodPMConfig(_Frozen):
    """The LLM portfolio manager of a pod (Stage 38: the Fundamental L/S pod; spec §6).

    `min_conviction_open`: the least thesis conviction (before agent trust) on which the pod
    opens a new position; calibrated on a pre-registered live sample (Stage 38 plan D11).
    `max_open_age_days`: a thesis older than this many sessions does not open a position.
    `pair_within_sector`: when slots are short, same-sector long/short pairs go first.
    `default_trust`: the trust weight of the thesis author when no trust is known (Stage 54
    fills the real ones); view confidence = conviction x trust, capped at 1. `memory_k`:
    lessons and own episodes the PM recalls (0: none). `rationale_max_chars`: the longest
    rationale kept.
    """

    min_conviction_open: Annotated[float, BeforeValidator(reject_bool), Field(ge=0, le=1)] = 0.55
    max_open_age_days: Annotated[int, BeforeValidator(reject_bool), Field(ge=0, le=63)] = 5
    pair_within_sector: bool = True
    default_trust: Annotated[float, BeforeValidator(reject_bool), Field(gt=0, le=2)] = 1.0
    memory_k: Annotated[int, BeforeValidator(reject_bool), Field(ge=0, le=20)] = 3
    rationale_max_chars: Annotated[int, BeforeValidator(reject_bool), Field(ge=100)] = 1500
