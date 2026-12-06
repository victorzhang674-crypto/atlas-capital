"""Stage 36 Task 13: the public API of `atlas.agents.thesis` and its documentation."""

import ast
from pathlib import Path

import atlas.agents.thesis as thesis
from atlas.core.config import DirectorConfig

STAGE_36 = {
    # kill_criteria: the DSL
    "MAX_LENGTH",
    "PREDICATES",
    "Criterion",
    "CriterionResult",
    "DateIsPast",
    "DrawdownFromEntry",
    "EventOccurred",
    "KillContext",
    "MetricAbove",
    "MetricBelow",
    "PriceAbove",
    "PriceBelow",
    "Status",
    "check_for_direction",
    "evaluate",
    "evaluate_all",
    "parse_criterion",
    # context: the point-in-time facts the criteria read
    "SENTIMENT_METRIC",
    "event_types",
    "kill_context",
    "latest_close",
    "metric_catalog",
    "metric_value",
    "next_earnings",
    # draft and checks
    "DirectorDraft",
    "director_problems",
    # registry
    "FINISHED",
    "ThesisRecord",
    "ThesisRegistry",
    "thesis_from_row",
    "thesis_row",
    # review
    "ReviewAction",
    "ReviewReport",
    "evaluate_daily",
    "initial_review_due",
    "review",
    "thesis_sigma",
    # prediction
    "implied_cdf",
    "implied_confidence",
    "prediction_id_for",
    "thesis_prediction",
    # render
    "render_html",
    "render_text",
}

PACKAGE_DIR = Path(thesis.__file__).resolve().parent


def test_public_api_is_exported() -> None:
    assert set(thesis.__all__) == STAGE_36
    assert len(thesis.__all__) == len(set(thesis.__all__))
    for name in STAGE_36:
        assert getattr(thesis, name) is not None


def test_every_module_has_a_docstring() -> None:
    for path in sorted(PACKAGE_DIR.rglob("*.py")):
        assert ast.get_docstring(ast.parse(path.read_text())), path


def test_the_research_director_page_explains_the_stage(repo_root: Path) -> None:
    text = (repo_root / "docs" / "research-director.md").read_text()
    for needle in (
        "ResearchDirector",
        "InvestmentThesis",
        "price_below",
        "drawdown_from_entry",
        "date_passed",
        "event_occurred",
        "metric_below",
        "ThesisRegistry",
        "thesis_prediction",
        "evaluate_daily",
        "director_slot",
        "atlas research AAPL --date 2024-05-01 --replay",
        "stage-36-research-aapl-2024-05-01",
        "stage-36-research-jpm-2024-05-01",
        "stage-36-research-xom-2024-05-01",
        "--evaluate",
    ):
        assert needle in text, needle
    for key in DirectorConfig.model_fields:
        assert f"`{key}`" in text, key


def test_the_agent_and_orchestration_docs_point_to_the_page(repo_root: Path) -> None:
    agents = (repo_root / "docs" / "agents.md").read_text()
    assert "## The Research Director" in agents
    section = agents.split("## The Research Director", 1)[1]
    assert "research-director.md" in section
    for needle in ("ResearchDirector", "deep", "InvestmentThesis", "director_slot"):
        assert needle in section, needle
    orchestration = (repo_root / "docs" / "orchestration.md").read_text()
    assert "research-director.md" in orchestration
    assert "director_slot" in orchestration
    assert "replay_team" in orchestration
    assert "stays `stub_director` until Stage 36" not in orchestration
