"""The bear of the debate (Stage 35): argues the case against owning the stock (short it or
stay away) from the analysts' report items."""

from atlas.agents.debate.debater import Debater
from atlas.core.types import DebateRole


class BearDebater(Debater):
    """The bear debater (quick tier, no tools; see `Debater`)."""

    name = "bear_debater"
    role = DebateRole.BEAR
    prompt_template = "debate_bear.j2"


__all__ = ["BearDebater"]
