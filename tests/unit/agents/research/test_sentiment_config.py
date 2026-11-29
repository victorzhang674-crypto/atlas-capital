"""Stage 32 Task 3: the sentiment analyst's settings (`agents.sentiment`)."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from atlas.core.config import AtlasConfig, SentimentAnalystConfig, load_config

REPO_ROOT = Path(__file__).resolve().parents[4]


def test_defaults() -> None:
    settings = AtlasConfig().agents.sentiment
    assert settings == SentimentAnalystConfig()
    assert settings.series_days == 90
    assert settings.trend_short == 5
    assert settings.trend_long == 20
    assert settings.series_step == 5
    assert settings.min_history == 20
    assert settings.extreme_percentile == 0.9
    assert settings.anchor_band == 0.3
    assert settings.articles_shown == 10
    assert settings.social_lookback_days == 7
    assert settings.social_limit == 20
    assert settings.no_baseline_confidence_cap == 0.2


def test_fund_yaml_matches_the_defaults() -> None:
    loaded = load_config("dev", config_dir=REPO_ROOT / "config").agents
    assert loaded.sentiment == SentimentAnalystConfig()


def test_every_key_of_the_sentiment_block_is_commented_in_fund_yaml() -> None:
    lines = (REPO_ROOT / "config" / "fund.yaml").read_text().splitlines()
    start = lines.index("  sentiment:", lines.index("agents:"))  # `data.sentiment` comes earlier
    block = []
    for line in lines[start + 1 :]:
        if line and not line.startswith("    "):
            break
        block.append(line)
    keys = [ln for ln in block if ln.strip() and not ln.strip().startswith("#")]
    assert len(keys) == len(SentimentAnalystConfig.model_fields)
    assert all("#" in ln for ln in keys)


@pytest.mark.parametrize(
    "bad",
    [
        {"series_days": 0},
        {"series_days": 1001},
        {"trend_short": 0},
        {"trend_short": 20, "trend_long": 20},
        {"trend_long": 90, "series_days": 90},
        {"series_step": 0},
        {"series_step": 91},
        {"min_history": 1},
        {"min_history": 91},
        {"extreme_percentile": 0.5},
        {"extreme_percentile": 1.0},
        {"anchor_band": 0.0},
        {"anchor_band": 0.009},  # re-audit R2: below 0.01 a two-decimal band can be empty
        {"anchor_band": 2.01},
        {"articles_shown": 0},
        {"articles_shown": 51},
        {"social_lookback_days": 0},
        {"social_limit": 0},
        {"no_baseline_confidence_cap": -0.1},
        {"no_baseline_confidence_cap": 1.1},
        {"series_days": True},
        {"anchor_band": True},
        {"trend_short": 4.5},
        {"unknown_key": 1},
    ],
)
def test_bad_settings_are_refused(bad: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        SentimentAnalystConfig.model_validate(bad)


def test_edge_settings_are_kept() -> None:
    edge = SentimentAnalystConfig(
        series_days=3,
        trend_short=1,
        trend_long=2,
        series_step=3,
        min_history=2,
        extreme_percentile=0.51,
        anchor_band=2.0,
        no_baseline_confidence_cap=0.0,
    )
    assert (edge.trend_long, edge.anchor_band, edge.no_baseline_confidence_cap) == (2, 2.0, 0.0)
    assert SentimentAnalystConfig(min_history=90).min_history == 90
    assert SentimentAnalystConfig(anchor_band=0.01).anchor_band == 0.01
    assert SentimentAnalystConfig(no_baseline_confidence_cap=1.0).no_baseline_confidence_cap == 1.0
