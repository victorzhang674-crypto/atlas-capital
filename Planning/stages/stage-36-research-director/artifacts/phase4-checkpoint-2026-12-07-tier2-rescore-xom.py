"""Phase 4 checkpoint Tier 2 item 1: rescore the XOM transcripts (old = 2026-12-06 recording, new =
2026-12-07 re-recording) with and without the low-quality discount (pure scoring, no LLM)."""
import json, subprocess
from atlas.agents.debate.evidence import discounted_ids
from atlas.agents.debate.scoring import score_entries
from atlas.core.config import AtlasConfig
from atlas.core.types import DebateRole, DebateTranscript

B = "tests/fixtures/recorded/stage-36-research-xom-2024-05-01/debate/expected_transcript.json"
new = DebateTranscript.model_validate_json(open(B).read())
old = DebateTranscript.model_validate_json(
    subprocess.run(["git", "show", "3b083c6:" + B], capture_output=True, text=True, check=True).stdout)
w = AtlasConfig().agents.debate.uncited_weight
for name, t in (("old (2026-12-06, no flag shown)", old), ("new (2026-12-07, flag shown)", new)):
    weak = discounted_ids(t.evidence, ("fundamental_analyst",))
    target = t.red_team_target
    for label, ids in (("without discount", frozenset()), ("with discount", weak)):
        s = score_entries(t.entries, w, red_team_target=target, weak_ids=ids)
        print(f"{name:34s} {label:17s} bull {s.bull_points} bear {s.bear_points} balance {s.balance:+.2f}")
    print(f"{name:34s} stored            bull {t.bull_points} bear {t.bear_points} balance {t.balance:+.2f}")
