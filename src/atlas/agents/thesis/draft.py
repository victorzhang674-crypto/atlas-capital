"""`DirectorDraft`: what the Research Director model writes (Stage 36, plan D5).

The draft holds the model's judgement only. The thesis' `id`, `ticker`, `as_of` and `status`
are set by code when the draft is published (`atlas.agents.director`), never by the model, so
a model cannot write a thesis about another symbol or day, or an already INVALIDATED one.

Units: `exp_return` is the distribution of the simple return over `horizon_days` trading days
(0.05 = +5%, not annualised); `conviction` is a ranking score in [0, 1], not a probability;
`evidence` lists cited report-item ids (`rpt:...`); inline `[E:<id>]` tags in `rationale` and
`divergence_note` are citations too. `kill_criteria` are strings of the DSL of
`atlas.agents.thesis.kill_criteria`.
"""

from atlas.core.types import Catalyst, Direction, HorizonDays, ReturnDistribution
from atlas.core.types.base import AtlasModel, NonEmptyStr, UnitInterval


class DirectorDraft(AtlasModel):
    """The Director's structured answer, checked by `atlas.agents.thesis.checks`.

    `divergence_note` is empty unless the thesis goes against the debate or its conviction
    exceeds what the debate balance allows; `changes_from_prior` is empty unless a prior
    thesis on the symbol is being revised.
    """

    direction: Direction
    exp_return: ReturnDistribution
    horizon_days: HorizonDays
    conviction: UnitInterval
    catalysts: tuple[Catalyst, ...] = ()
    kill_criteria: tuple[NonEmptyStr, ...]
    evidence: tuple[NonEmptyStr, ...]
    rationale: NonEmptyStr
    divergence_note: str = ""
    changes_from_prior: str = ""


__all__ = ["DirectorDraft"]
