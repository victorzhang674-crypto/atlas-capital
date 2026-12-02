"""Stage 34 Task 1: the quant analyst's settings (`agents.quant`)."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from atlas.core.config import AtlasConfig, QuantAnalystConfig, load_config

REPO_ROOT = Path(__file__).resolve().parents[4]


def test_defaults() -> None:
    settings = AtlasConfig().agents.quant
    assert settings == QuantAnalystConfig()
    assert settings.full_score_return == 0.05
    assert settings.min_signal == 0.10
    assert settings.crowding_short_sessions == 21
    assert settings.crowding_long_sessions == 252
    assert settings.crowding_vol_ratio == 1.5
    assert settings.crowding_top_quantile == 0.9
    assert settings.top_factor_contributions == 3
    assert settings.compute_pairs is True
    assert settings.no_alpha_confidence_cap == 0.3


def test_fund_yaml_matches_the_defaults() -> None:
    loaded = load_config("dev", config_dir=REPO_ROOT / "config").agents
    assert loaded.quant == QuantAnalystConfig()


def test_every_key_of_the_quant_block_is_commented_in_fund_yaml() -> None:
    lines = (REPO_ROOT / "config" / "fund.yaml").read_text().splitlines()
    agents = lines.index("agents:")  # the top-level `quant:` comes earlier
    start = next(i for i in range(agents, len(lines)) if lines[i].startswith("  quant:"))
    block = []
    for line in lines[start + 1 :]:
        if line and not line.startswith("    "):
            break
        block.append(line)
    keys = [ln for ln in block if ln.strip() and not ln.strip().startswith("#")]
    assert len(keys) == len(QuantAnalystConfig.model_fields)
    assert all("#" in ln for ln in keys)


@pytest.mark.parametrize(
    "bad",
    [
        {"full_score_return": 0.0},
        {"full_score_return": 1.01},
        {"min_signal": -0.01},
        {"min_signal": 1.0},
        {"crowding_short_sessions": 4},
        {"crowding_short_sessions": 63, "crowding_long_sessions": 63},
        {"crowding_long_sessions": 2521},
        {"crowding_vol_ratio": 1.0},
        {"crowding_vol_ratio": 10.01},
        {"crowding_top_quantile": 0.5},
        {"crowding_top_quantile": 1.0},
        {"top_factor_contributions": 0},
        {"top_factor_contributions": 21},
        {"no_alpha_confidence_cap": -0.1},
        {"no_alpha_confidence_cap": 1.1},
        {"compute_pairs": "maybe"},
        {"crowding_short_sessions": True},
        {"unknown_key": 1},
    ],
)
def test_bad_settings_are_refused(bad: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        QuantAnalystConfig.model_validate(bad)


def test_edges_are_accepted() -> None:
    edge = QuantAnalystConfig(
        full_score_return=1.0,
        min_signal=0.0,
        crowding_short_sessions=5,
        crowding_long_sessions=6,
        crowding_vol_ratio=10.0,
        crowding_top_quantile=0.51,
        top_factor_contributions=20,
        no_alpha_confidence_cap=0.0,
    )
    assert edge.crowding_long_sessions == 6
