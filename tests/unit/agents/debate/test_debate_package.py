"""Stage 35 Task 12: the public API of `atlas.agents.debate` and its documentation."""

import ast
from pathlib import Path

import atlas.agents.debate as debate
from atlas.core.config import DebateConfig

STAGE_35 = {
    "BearDebater",
    "BullDebater",
    "DebateProtocol",
    "DebateResult",
    "DebateScore",
    "DebateStore",
    "Debater",
    "RedTeam",
    "ScoredClaim",
    "StoredDebate",
    "debate_evidence",
    "render_transcript",
    "score_entries",
    "turn_problems",
    "validate_turn",
}

PACKAGE_DIR = Path(debate.__file__).resolve().parent


def test_public_api_is_exported() -> None:
    assert set(debate.__all__) == STAGE_35
    assert len(debate.__all__) == len(set(debate.__all__))
    for name in STAGE_35:
        assert getattr(debate, name) is not None


def test_every_module_has_a_docstring() -> None:
    for path in sorted(PACKAGE_DIR.rglob("*.py")):
        assert ast.get_docstring(ast.parse(path.read_text())), path


def test_the_docs_explain_the_debate(repo_root: Path) -> None:
    text = (repo_root / "docs" / "agents.md").read_text()
    assert "## The debate" in text
    section = text.split("## The debate", 1)[1]
    for needle in (
        "DebateProtocol",
        "BullDebater",
        "BearDebater",
        "RedTeam",
        "DebateTranscript",
        "debate_balance",
        "rpt:",
        "[C:",
        "uncited",
        "red_team_target",
        "early_stop_round",
        "render_transcript",
        "DebateStore",
        "debates",
        "research_team",
        "stage-35-debate-aapl-2024-05-01",
        "lesson",
    ):
        assert needle in section, needle
    for key in DebateConfig.model_fields:
        assert f"`{key}`" in section, key
