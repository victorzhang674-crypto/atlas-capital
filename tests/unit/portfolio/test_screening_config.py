"""Stage 37 Task 2: the screen's settings (`portfolio.screening`, plan D2)."""

import re
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from atlas.core.config import (
    AtlasConfig,
    PortfolioConfig,
    ScreeningConfig,
    ScreeningCostConfig,
    load_config,
)
from atlas.core.types import ScreenSource

REPO_ROOT = Path(__file__).resolve().parents[3]


def test_defaults() -> None:
    cfg = AtlasConfig().portfolio.screening
    assert cfg == ScreeningConfig()
    assert AtlasConfig().portfolio == PortfolioConfig()
    assert cfg.universe == "sp500"
    assert cfg.max_names_per_day == 25
    assert cfg.review_cycle_days == 20
    assert cfg.research_budget_usd == 2.5
    assert cfg.mandatory == ("thesis_trigger", "review_due", "rotation")
    assert dict(cfg.weights) == {
        "thesis_trigger": 3.0,
        "review_due": 2.0,
        "rotation": 1.5,
        "alpha_extreme": 1.0,
        "earnings": 1.0,
        "unusual_move": 1.0,
        "news_spike": 0.75,
    }
    assert cfg.alpha_decile == 0.1
    assert cfg.alpha_min_names == 20
    assert cfg.earnings_window_days == 10
    assert (cfg.move_z, cfg.move_lookback, cfg.move_min_obs, cfg.move_min_names) == (
        3.0,
        63,
        40,
        10,
    )
    assert (cfg.news_z, cfg.news_lookback_days, cfg.news_min_articles) == (3.0, 20, 5)
    assert cfg.z_full == 6.0
    cost = cfg.cost
    assert cost == ScreeningCostConfig()
    assert cost.mode == "ledger"
    assert cost.default_per_name_usd == 0.06
    assert cost.margin == 1.25
    assert (cost.lookback_names, cost.min_names) == (50, 5)
    assert cost.agents == (
        "fundamental_analyst",
        "technical_analyst",
        "news_analyst",
        "sentiment_analyst",
        "quant_analyst",
        "bull_debater",
        "bear_debater",
        "red_team",
        "research_director",
    )
    assert (cost.count_agent, cost.first_step) == ("research_director", "round-1")


def test_the_research_budget_fits_in_the_daily_llm_budget() -> None:
    cfg = AtlasConfig()
    assert cfg.portfolio.screening.research_budget_usd <= cfg.llm.budgets.daily_usd


def test_the_screened_universe_must_exist_when_the_config_loads() -> None:
    # Stage 37 audit A3: an unknown name used to fail only in the middle of a fund day.
    message = "portfolio.screening.universe: unknown universe 'nope'"
    with pytest.raises(ValidationError, match=re.escape(message)):
        AtlasConfig.model_validate({"portfolio": {"screening": {"universe": "nope"}}})
    universes = {name: u.model_dump() for name, u in AtlasConfig().data.universes.items()}
    config = AtlasConfig.model_validate(
        {"data": {"universes": universes}, "portfolio": {"screening": {"universe": "macro_etfs"}}}
    )
    assert config.portfolio.screening.universe == "macro_etfs"


def test_source_names_are_the_contract_sources() -> None:
    assert set(ScreeningConfig().weights) == {s.value for s in ScreenSource}


def test_fund_yaml_matches_the_defaults() -> None:
    loaded = load_config("dev", config_dir=REPO_ROOT / "config")
    assert loaded.portfolio == PortfolioConfig()


def test_every_key_of_the_screening_block_is_commented_in_fund_yaml() -> None:
    lines = (REPO_ROOT / "config" / "fund.yaml").read_text().splitlines()
    top = lines.index("portfolio:")
    start = next(i for i in range(top, len(lines)) if lines[i].startswith("  screening:"))
    block = []
    for line in lines[start + 1 :]:
        if line and not line.startswith("    "):
            break
        block.append(line)
    keys = [ln for ln in block if ln.strip() and not ln.strip().startswith("#")]
    assert all("#" in ln for ln in keys)
    level4 = {ln.strip().split(":")[0] for ln in keys if ln.startswith("    ") and ln[4] != " "}
    assert level4 == set(ScreeningConfig.model_fields)
    level6 = {ln.strip().split(":")[0] for ln in keys if ln.startswith("      ")}
    assert set(ScreeningCostConfig.model_fields) <= level6
    assert {s.value for s in ScreenSource} <= level6


@pytest.mark.parametrize(
    "bad",
    [
        {"max_names_per_day": -1},
        {"max_names_per_day": 501},
        {"max_names_per_day": True},
        {"review_cycle_days": 0},
        {"review_cycle_days": 253},
        {"research_budget_usd": -0.01},
        {"research_budget_usd": 1001},
        {"research_budget_usd": False},
        {"mandatory": ("thesis_trigger", "thesis_trigger")},
        {"mandatory": ("kitchen_sink",)},
        {"weights": {"thesis_trigger": 3.0}},
        {"weights": {**ScreeningConfig().weights, "earnings": -1.0}},
        {"weights": {**ScreeningConfig().weights, "earnings": 101.0}},
        {"weights": {**ScreeningConfig().weights, "kitchen_sink": 1.0}},
        {"alpha_decile": 0.0},
        {"alpha_decile": 0.51},
        {"alpha_min_names": 0},
        {"earnings_window_days": -1},
        {"earnings_window_days": 91},
        {"move_z": 0.0},
        {"move_lookback": 1},
        {"move_min_obs": 1},
        {"move_lookback": 30, "move_min_obs": 40},
        {"move_min_names": 0},
        {"news_z": 0.0},
        {"news_lookback_days": 1},
        {"news_min_articles": 0},
        {"z_full": 0.0},
        {"z_full": 2.9},
        {"news_z": 7.0},
        {"universe": ""},
        {"unknown_key": 1},
    ],
)
def test_bad_screening_settings_are_refused(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        ScreeningConfig(**bad)


@pytest.mark.parametrize(
    "bad",
    [
        {"mode": "guess"},
        {"default_per_name_usd": 0.0},
        {"default_per_name_usd": 101.0},
        {"margin": 0.99},
        {"margin": 10.5},
        {"lookback_names": 0},
        {"min_names": 0},
        {"min_names": 60},
        {"agents": ()},
        {"agents": ("research_director", "research_director")},
        {"agents": ("bull_debater",)},
        {"count_agent": "macro_economist"},
        {"count_agent": ""},
        {"first_step": ""},
    ],
)
def test_bad_cost_settings_are_refused(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        ScreeningCostConfig(**bad)


def test_an_empty_mandatory_list_is_allowed() -> None:
    assert ScreeningConfig(mandatory=()).mandatory == ()


def test_settings_load_from_an_override() -> None:
    cfg = load_config(
        "dev",
        overrides={
            "portfolio": {"screening": {"max_names_per_day": 10, "cost": {"mode": "fixed"}}}
        },
        config_dir=REPO_ROOT / "config",
    )
    assert cfg.portfolio.screening.max_names_per_day == 10
    assert cfg.portfolio.screening.cost.mode == "fixed"


def test_settings_load_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    # Stage 37 audit A7: `portfolio` was missing from the environment allow-list, so any
    # ATLAS__PORTFOLIO__... variable made `load_config` fail ("names no config section").
    monkeypatch.setenv("ATLAS__PORTFOLIO__SCREENING__MAX_NAMES_PER_DAY", "12")
    monkeypatch.setenv("ATLAS__PORTFOLIO__SCREENING__COST__MODE", "fixed")
    cfg = load_config("dev", config_dir=REPO_ROOT / "config").portfolio.screening
    assert cfg.max_names_per_day == 12
    assert cfg.cost.mode == "fixed"
