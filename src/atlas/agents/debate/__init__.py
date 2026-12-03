"""The bull / bear / red-team debate (Stage 35).

Three quick-tier LLM debaters (`BullDebater`, `BearDebater`, `RedTeam`) argue over the analysts'
reports (`evidence.debate_evidence`); `scoring` labels and scores their claims (uncited claims
are discounted; `debate_balance` in [-1, 1] is the Director's input) and `turns` checks and
validates each turn; `DebateProtocol` runs the rounds and returns the scored transcript.
"""

from atlas.agents.debate.bear import BearDebater
from atlas.agents.debate.bull import BullDebater
from atlas.agents.debate.debater import Debater
from atlas.agents.debate.evidence import debate_evidence
from atlas.agents.debate.protocol import DebateProtocol, DebateResult
from atlas.agents.debate.red_team import RedTeam

__all__ = [
    "BearDebater",
    "BullDebater",
    "DebateProtocol",
    "DebateResult",
    "Debater",
    "RedTeam",
    "debate_evidence",
]
