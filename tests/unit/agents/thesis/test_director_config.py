"""Stage 36 Task 1: the Research Director's settings (`agents.director`) and `ThesisError`."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from atlas.core.config import AtlasConfig, DirectorConfig, load_config
from atlas.core.errors import AtlasError, ThesisError

REPO_ROOT = Path(__file__).resolve().parents[4]


def test_defaults() -> None:
    settings = AtlasConfig().agents.director
    assert settings == DirectorConfig()
    assert settings.memory_k == 3
    assert settings.max_kill_criteria == 6
    assert settings.min_evidence == 3
    assert settings.min_band == 0.01
    assert settings.max_band == 1.5
    assert settings.edge_band == 0.005
    assert settings.conviction_floor == 0.35
    assert settings.conviction_slope == 0.60
    assert settings.against_balance == 0.3
    assert settings.min_horizon_days == 5
    assert settings.max_horizon_days == 126
    assert settings.rationale_max_chars == 1200
    assert settings.review_sigmas == 2.0


def test_fund_yaml_matches_the_defaults() -> None:
    loaded = load_config("dev", config_dir=REPO_ROOT / "config").agents
    assert loaded.director == DirectorConfig()


def test_every_key_of_the_director_block_is_commented_in_fund_yaml() -> None:
    lines = (REPO_ROOT / "config" / "fund.yaml").read_text().splitlines()
    agents = lines.index("agents:")
    start = next(i for i in range(agents, len(lines)) if lines[i].startswith("  director:"))
    block = []
    for line in lines[start + 1 :]:
        if line and not line.startswith("    "):
            break
        block.append(line)
    keys = [ln for ln in block if ln.strip() and not ln.strip().startswith("#")]
    assert len(keys) == len(DirectorConfig.model_fields)
    assert all("#" in ln for ln in keys)


@pytest.mark.parametrize(
    "bad",
    [
        {"memory_k": -1},
        {"memory_k": 21},
        {"max_kill_criteria": 0},
        {"max_kill_criteria": 11},
        {"min_evidence": 0},
        {"min_band": 0.0},
        {"min_band": 1.5, "max_band": 1.5},
        {"max_band": 5.01},
        {"edge_band": -0.001},
        {"edge_band": 0.11},
        {"conviction_floor": -0.1},
        {"conviction_floor": 1.01},
        {"conviction_slope": -0.1},
        {"conviction_floor": 0.6, "conviction_slope": 0.5},  # reaches 1.1 > 1
        {"against_balance": 0.0},
        {"against_balance": 1.01},
        {"min_horizon_days": 0},
        {"min_horizon_days": 127, "max_horizon_days": 126},
        {"max_horizon_days": 505},
        {"rationale_max_chars": 99},
        {"review_sigmas": 0.0},
        {"review_sigmas": 10.1},
        {"memory_k": True},
        {"min_band": "x"},
        {"unknown": 1},
    ],
)
def test_bad_values_are_refused(bad: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        DirectorConfig.model_validate(bad)


def test_edges_are_accepted() -> None:
    DirectorConfig(memory_k=0, max_kill_criteria=1, min_evidence=1, edge_band=0.0)
    DirectorConfig(conviction_floor=0.4, conviction_slope=0.6, against_balance=1.0)
    DirectorConfig(min_horizon_days=1, max_horizon_days=1)
    DirectorConfig(memory_k=20, max_kill_criteria=10, max_band=5.0, review_sigmas=10.0)


def test_set_through_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ATLAS__AGENTS__DIRECTOR__REVIEW_SIGMAS", "3")
    loaded = load_config("dev", config_dir=REPO_ROOT / "config")
    assert loaded.agents.director.review_sigmas == 3.0


def test_thesis_error_is_an_atlas_error_and_documented() -> None:
    assert issubclass(ThesisError, AtlasError)
    assert ThesisError.__doc__ and ThesisError.__doc__.strip()
