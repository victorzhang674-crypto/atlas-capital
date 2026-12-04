"""The recorded live debate (Stage 35): AAPL as of 2024-05-01, on the five recorded analyst
reports of Stages 29, 30, 31, 32 and 34.

The fixture folder holds `llm_cache.jsonl` (`atlas llm cache export`: the seven turns),
`expected_transcript.json`, `transcript.md` (`render_transcript`) and `run.json` (what the run
recorded: settings, prompt versions, turns, tokens, cost, the pre-registered criterion). The
debate reads no market data, so `replay_lake` is an empty lake holding only the recorded cache:
a test needs no lake, no key and no provider.
"""

import json
from datetime import date
from pathlib import Path
from typing import Any

from atlas.agents.debate.scoring import entry_labels, references, score_entries
from atlas.core.config import AtlasConfig, DebateConfig
from atlas.core.storage import Lake, get_database
from atlas.core.types import AnalystReport, DebateEntry, DebatePhase, DebateRole, DebateTranscript
from atlas.llm import LLMCache
from atlas.llm.cache import read_export
from atlas.orchestration.team import ANALYST_CLASSES

REPO_ROOT = Path(__file__).resolve().parents[4]
RECORDED = REPO_ROOT / "tests" / "fixtures" / "recorded"
FIXTURE = RECORDED / "stage-35-debate-aapl-2024-05-01"
SYMBOL = "AAPL"
AS_OF = date(2024, 5, 1)
SOURCES = {
    "fundamental_analyst": RECORDED / "stage-29-fundamental-aapl-2024-05-01",
    "technical_analyst": RECORDED / "stage-30-technical-aapl-2024-05-01",
    "news_analyst": RECORDED / "stage-31-news-aapl-2024-05-01",
    "sentiment_analyst": RECORDED / "stage-32-sentiment-aapl-2024-05-01",
    "quant_analyst": RECORDED / "stage-34-quant-aapl-2024-05-01",
}
"""The fixture of each analyst's recorded report, in the research graph's roster order."""


def recorded_reports() -> dict[str, AnalystReport]:
    """The five recorded reports (roster order), each parsed with its analyst's class."""
    return {
        cls.name: cls.output_schema.model_validate_json(
            (SOURCES[cls.name] / "expected_report.json").read_text(encoding="utf-8")
        )
        for cls in ANALYST_CLASSES
    }


def expected_transcript() -> DebateTranscript:
    """`expected_transcript.json`: the transcript the live debate returned."""
    return DebateTranscript.model_validate_json(
        (FIXTURE / "expected_transcript.json").read_text(encoding="utf-8")
    )


def recorded_debate_run() -> dict[str, Any]:
    """`run.json`: what the live debate recorded."""
    return dict(json.loads((FIXTURE / "run.json").read_text(encoding="utf-8")))


def debate_replay_lake(root: Path) -> Lake:
    """An empty lake under `root` with the recorded debate cache loaded."""
    target = root / "debate-lake"
    target.mkdir(parents=True)
    lake = Lake(target)
    LLMCache(get_database(lake)).load(read_export(FIXTURE / "llm_cache.jsonl"))
    return lake


def replay_config(lake: Path) -> AtlasConfig:
    """The default settings with `lake` as the data lake and the LLM cache replay-only."""
    return AtlasConfig.model_validate(
        {"data": {"lake_path": str(lake)}, "llm": {"cache": {"mode": "replay_only"}}}
    )


def _cited_references(entry: DebateEntry) -> set[str]:
    return {ref for c in entry.turn.claims if c.evidence_ids for ref in references(c.text)}


def criterion(transcript: DebateTranscript) -> dict[str, bool]:
    """The criterion pre-registered before recording (stage worklog, Task 11), part by part:
    (a) complete: the default seven turns in protocol order and the balance equal to the
    rescoring; (b) evidence-bound: no low-quality entry and no evidence id dropped; (c)
    adversarial: in round 2 each side contests (cited) a claim of the other side's opening,
    and the critique contests a claim of its target (either side when level)."""
    entries = transcript.entries
    shape = [(e.round, e.phase, e.turn.speaker) for e in entries]
    o, r, c, f = DebatePhase.OPENING, DebatePhase.REBUTTAL, DebatePhase.CRITIQUE, DebatePhase.FINAL
    bull, bear, red = DebateRole.BULL, DebateRole.BEAR, DebateRole.RED_TEAM
    score = score_entries(
        entries, DebateConfig().uncited_weight, red_team_target=transcript.red_team_target
    )
    complete = shape == [
        (1, o, bull),
        (1, o, bear),
        (2, r, bull),
        (2, r, bear),
        (3, c, red),
        (3, f, bull),
        (3, f, bear),
    ] and (score.bull_points, score.bear_points, score.balance) == (
        transcript.bull_points,
        transcript.bear_points,
        transcript.balance,
    )
    bound = all(not e.low_quality and not e.dropped_ids for e in entries)
    opening = {e.turn.speaker: set(entry_labels(e)) for e in entries if e.phase is o}
    rebuttal = {e.turn.speaker: e for e in entries if e.phase is r}
    critique = next(e for e in entries if e.phase is c)
    targets = (bull, bear) if transcript.red_team_target is None else (transcript.red_team_target,)
    target_labels = {
        label
        for e in entries
        if e.phase is not f and e.turn.speaker in targets
        for label in entry_labels(e)
    }
    parts = {
        "a_complete": complete,
        "b_evidence_bound": bound,
        "c_bull_contests_bear_opening": bool(_cited_references(rebuttal[bull]) & opening[bear]),
        "c_bear_contests_bull_opening": bool(_cited_references(rebuttal[bear]) & opening[bull]),
        "c_red_team_contests_its_target": bool(_cited_references(critique) & target_labels),
    }
    return {**parts, "met": all(parts.values())}
