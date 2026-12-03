"""Stage 35 Task 1: the debate's settings (`agents.debate`)."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from atlas.core.config import AtlasConfig, DebateConfig, load_config

REPO_ROOT = Path(__file__).resolve().parents[4]


def test_defaults() -> None:
    settings = AtlasConfig().agents.debate
    assert settings == DebateConfig()
    assert settings.max_rounds == 2
    assert settings.max_claims == 5
    assert settings.uncited_weight == 0.25
    assert settings.key_points == 2
    assert settings.memory_k == 3
    assert settings.day_inputs_cache_days == 4


def test_fund_yaml_matches_the_defaults() -> None:
    loaded = load_config("dev", config_dir=REPO_ROOT / "config").agents
    assert loaded.debate == DebateConfig()


def test_every_key_of_the_debate_block_is_commented_in_fund_yaml() -> None:
    lines = (REPO_ROOT / "config" / "fund.yaml").read_text().splitlines()
    agents = lines.index("agents:")
    start = next(i for i in range(agents, len(lines)) if lines[i].startswith("  debate:"))
    block = []
    for line in lines[start + 1 :]:
        if line and not line.startswith("    "):
            break
        block.append(line)
    keys = [ln for ln in block if ln.strip() and not ln.strip().startswith("#")]
    assert len(keys) == len(DebateConfig.model_fields)
    assert all("#" in ln for ln in keys)


@pytest.mark.parametrize(
    "bad",
    [
        {"max_rounds": 0},
        {"max_rounds": 6},
        {"max_claims": 0},
        {"max_claims": 11},
        {"uncited_weight": -0.01},
        {"uncited_weight": 1.0},
        {"key_points": 0},
        {"key_points": 6, "max_claims": 5},
        {"memory_k": -1},
        {"memory_k": 21},
        {"day_inputs_cache_days": 0},
        {"day_inputs_cache_days": 65},
        {"max_rounds": True},
        {"uncited_weight": "x"},
        {"unknown": 1},
    ],
)
def test_bad_values_are_refused(bad: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        DebateConfig.model_validate(bad)


def test_edges_are_accepted() -> None:
    DebateConfig(max_rounds=1, max_claims=1, key_points=1, uncited_weight=0.0, memory_k=0)
    DebateConfig(max_rounds=5, max_claims=10, key_points=10, memory_k=20, day_inputs_cache_days=64)


def test_set_through_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ATLAS__AGENTS__DEBATE__MAX_ROUNDS", "3")
    loaded = load_config("dev", config_dir=REPO_ROOT / "config")
    assert loaded.agents.debate.max_rounds == 3
