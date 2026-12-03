"""The red team of the debate (Stage 35): attacks the side that is ahead (both when level):
hidden assumptions, base rates, what is priced in, crowding, tail risks."""

from atlas.agents.debate.debater import Debater
from atlas.core.types import DebateRole


class RedTeam(Debater):
    """The red-team debater (quick tier, no tools; see `Debater`); `inputs["target"]` is the
    side to attack (`None`: both)."""

    name = "red_team"
    role = DebateRole.RED_TEAM
    prompt_template = "debate_red_team.j2"


__all__ = ["RedTeam"]
