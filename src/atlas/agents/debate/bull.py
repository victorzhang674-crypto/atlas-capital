"""The bull of the debate (Stage 35): argues the case for owning the stock from the
analysts' report items."""

from atlas.agents.debate.debater import Debater
from atlas.core.types import DebateRole


class BullDebater(Debater):
    """The bull debater (quick tier, no tools; see `Debater`)."""

    name = "bull_debater"
    role = DebateRole.BULL
    prompt_template = "debate_bull.j2"


__all__ = ["BullDebater"]
