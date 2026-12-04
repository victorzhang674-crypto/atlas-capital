"""Stage 35 Task 8: the transcript rendered as Markdown for reports (plan D7), as golden text."""

from debate_world import BEAR, BULL, RED, claim, entry, transcript, turn

from atlas.agents.debate.render import render_transcript
from atlas.core.types import DebatePhase, DebateRole

OP, R, C, F = DebatePhase.OPENING, DebatePhase.REBUTTAL, DebatePhase.CRITIQUE, DebatePhase.FINAL

GOLDEN = """\
## Debate on AAPL, 2024-05-01

Balance +0.33 (points: bull 2, bear 1, cited opening and rebuttal claims left \
uncontested); the red team attacked the bull; the exchange stopped early after round 2.

### Round 1: Bull, opening

- **BULL1.1** (strength 0.70; cites `rpt:a:summary`): Cheap.
- **BULL1.2** (strength 0.40; **uncited, discounted**): Trust me.
- Asks: Why now?

### Round 1: Bear, opening (low quality: checks still failing after the repair turn)

- **BEAR1.1** (strength 0.60; cites `rpt:b:risk:1`, `rpt:b:summary`): Thin.
- Unknown evidence ids removed: `made:up`

### Round 2: Bull, rebuttal

- **BULL2.1** (strength 0.50; cites `rpt:a:summary`): [C:BEAR1.1] Enough.
- Concedes: [C:BEAR1.1] Partly.

### Round 2: Bear, rebuttal

- **BEAR2.1** (strength 0.50; cites `rpt:b:summary`): Fades.
- Concedes: [C:BULL1.1] Fair.

### Round 3: Red team, critique

- **RED.1** (strength 0.80; cites `rpt:b:summary`): [C:BULL2.1] Priced in.

### Round 3: Bull, final

- **BULL3.1** (strength 0.50; cites `rpt:a:summary`): [C:RED.1] No.

### Round 3: Bear, final

- **BEAR3.1** (strength 0.50; cites `rpt:b:summary`): Fades.
"""


def test_render_golden() -> None:
    entries = (
        entry(
            1,
            OP,
            turn(
                BULL,
                claim("Cheap.", "rpt:a:summary", strength=0.7),
                claim("Trust me.", strength=0.4),
                questions=["Why now?"],
            ),
        ),
        entry(
            1,
            OP,
            turn(BEAR, claim("Thin.", "rpt:b:risk:1", "rpt:b:summary", strength=0.6)),
            low_quality=True,
            dropped_ids=("made:up",),
        ),
        entry(
            2,
            R,
            turn(
                BULL,
                claim("[C:BEAR1.1] Enough.", "rpt:a:summary"),
                concessions=["[C:BEAR1.1] Partly."],
            ),
        ),
        entry(
            2, R, turn(BEAR, claim("Fades.", "rpt:b:summary"), concessions=["[C:BULL1.1] Fair."])
        ),
        entry(3, C, turn(RED, claim("[C:BULL2.1] Priced in.", "rpt:b:summary", strength=0.8))),
        entry(3, F, turn(BULL, claim("[C:RED.1] No.", "rpt:a:summary"))),
        entry(3, F, turn(BEAR, claim("Fades.", "rpt:b:summary"))),
    )
    t = transcript(entries, 2, 1, red_team_target=BULL, early_stop_round=2)
    assert render_transcript(t) == GOLDEN


def test_render_a_level_debate_without_early_stop() -> None:
    t = transcript((), 0, 0, red_team_target=None)
    assert render_transcript(t) == (
        "## Debate on AAPL, 2024-05-01\n\n"
        "Balance +0.00 (points: bull 0, bear 0, cited opening and rebuttal claims left "
        "uncontested); the red team attacked both sides.\n"
    )
    bear = transcript((), 0, 3, red_team_target=DebateRole.BEAR)
    assert (
        "Balance -1.00 (points: bull 0, bear 3, cited opening and rebuttal claims left "
        "uncontested); " in render_transcript(bear)
    )
    assert "the red team attacked the bear." in render_transcript(bear)
