"""Stage 42 Task 2: the optimiser's settings (`portfolio.optimizer`) and the two new limits
(`limits.max_turnover`, `limits.min_position`; plan R14)."""

from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from atlas.core.config import (
    AtlasConfig,
    LimitsConfig,
    OptimizerConfig,
    PortfolioConfig,
    load_config,
)
from atlas.core.errors import ConfigError

REPO_ROOT = Path(__file__).resolve().parents[3]

SECTOR_SPDRS = {
    "XLB": "Materials",
    "XLC": "Communication Services",
    "XLE": "Energy",
    "XLF": "Financials",
    "XLI": "Industrials",
    "XLK": "Information Technology",
    "XLP": "Consumer Staples",
    "XLRE": "Real Estate",
    "XLU": "Utilities",
    "XLV": "Health Care",
    "XLY": "Consumer Discretionary",
}


def test_defaults() -> None:
    cfg = AtlasConfig().portfolio.optimizer
    assert cfg == OptimizerConfig()
    assert AtlasConfig().portfolio == PortfolioConfig()
    assert cfg.solvers == ("CLARABEL", "SCS", "OSQP")
    assert cfg.cost_aversion == 2.0
    assert cfg.borrow_aversion == 1.0
    assert cfg.held_horizon_sessions == 21
    assert cfg.relaxation_order == ("turnover", "style")
    assert cfg.vol_tolerance == 0.005
    assert cfg.max_weight_proposal_age_sessions == 0
    assert cfg.dust_alert_share == 0.25
    assert dict(cfg.etf_sectors) == SECTOR_SPDRS
    assert AtlasConfig().limits.max_turnover == 1.00
    assert AtlasConfig().limits.min_position == 0.0025


def test_the_shipped_files_load_and_equal_the_code_defaults() -> None:
    loaded = load_config("dev", config_dir=REPO_ROOT / "config")
    assert loaded.portfolio.optimizer == OptimizerConfig()
    assert loaded.limits == LimitsConfig()


def test_every_key_of_the_optimizer_block_is_commented_in_fund_yaml() -> None:
    lines = (REPO_ROOT / "config" / "fund.yaml").read_text().splitlines()
    top = lines.index("portfolio:")
    start = next(i for i in range(top, len(lines)) if lines[i].startswith("  optimizer:"))
    block = []
    for line in lines[start + 1 :]:
        if line and not line.startswith("    "):
            break
        block.append(line)
    content = [ln for ln in block if ln.strip() and not ln.strip().startswith("#")]
    assert all(" #" in ln for ln in content)
    keys = [ln for ln in content if len(ln) - len(ln.lstrip(" ")) == 4]
    assert {ln.strip().split(":")[0] for ln in keys} == set(OptimizerConfig.model_fields)


@pytest.mark.parametrize("key", ["max_turnover", "min_position"])
def test_the_new_limits_are_commented_in_limits_yaml(key: str) -> None:
    lines = (REPO_ROOT / "config" / "limits.yaml").read_text().splitlines()
    (line,) = [ln for ln in lines if ln.startswith(f"{key}:")]
    assert " #" in line


@pytest.mark.parametrize(
    "bad",
    [
        {"solvers": []},
        {"solvers": ["ECOS"]},
        {"solvers": ["SCS", "SCS"]},
        {"cost_aversion": 0.0},
        {"cost_aversion": 10.1},
        {"cost_aversion": True},
        {"borrow_aversion": -0.1},
        {"borrow_aversion": 10.1},
        {"borrow_aversion": True},
        {"held_horizon_sessions": 0},
        {"held_horizon_sessions": 505},
        {"held_horizon_sessions": True},
        {"relaxation_order": ["beta"]},
        {"relaxation_order": ["style", "style"]},
        {"vol_tolerance": 0.0},
        {"vol_tolerance": 0.11},
        {"vol_tolerance": True},
        {"max_weight_proposal_age_sessions": -1},
        {"max_weight_proposal_age_sessions": 253},
        {"max_weight_proposal_age_sessions": True},
        {"dust_alert_share": 0.0},
        {"dust_alert_share": 1.01},
        {"dust_alert_share": True},
        {"etf_sectors": {"not a ticker!": "Energy"}},
        {"etf_sectors": {"XLE": ""}},
        {"etf_sectors": {"XLE": "Energy", " xle ": "Energy"}},
        {"max_model_age_sessions": 30},
        {"unknown_key": 1},
    ],
)
def test_bad_settings_are_refused(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        OptimizerConfig(**bad)


@pytest.mark.parametrize(
    "good",
    [
        {"solvers": ["OSQP"]},
        {"cost_aversion": 10.0},
        {"borrow_aversion": 0.0},
        {"borrow_aversion": 10.0},
        {"held_horizon_sessions": 1},
        {"held_horizon_sessions": 504},
        {"relaxation_order": []},
        {"relaxation_order": ["style"]},
        {"vol_tolerance": 0.1},
        {"max_weight_proposal_age_sessions": 252},
        {"dust_alert_share": 1.0},
        {"etf_sectors": {}},
    ],
)
def test_the_bounds_are_inclusive_where_the_plan_says_so(good: dict[str, Any]) -> None:
    OptimizerConfig(**good)


def test_etf_tickers_are_normalised_and_the_map_is_read_only() -> None:
    cfg = OptimizerConfig(etf_sectors={" xlk ": "Information Technology"})
    assert dict(cfg.etf_sectors) == {"XLK": "Information Technology"}
    with pytest.raises(TypeError):
        cfg.etf_sectors["XLE"] = "Energy"  # type: ignore[index]


@pytest.mark.parametrize(
    "bad",
    [
        {"max_turnover": 0.0},
        {"max_turnover": 10.1},
        {"max_turnover": True},
        {"min_position": -0.001},
        {"min_position": 1.0},
        {"min_position": True},
        {"min_position": 0.03},  # not below max_single_short
        {"min_position": 0.02, "max_single_long": 0.02},  # not below max_single_long
    ],
)
def test_bad_limits_are_refused(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        LimitsConfig(**bad)


@pytest.mark.parametrize(
    "good",
    [
        {"max_turnover": 10.0},
        {"max_turnover": 0.01},
        {"min_position": 0.0},
        {"min_position": 0.029},
    ],
)
def test_the_limit_bounds_accept_their_edges(good: dict[str, Any]) -> None:
    LimitsConfig(**good)


def test_an_etf_sector_must_be_a_sector_of_the_risk_model() -> None:
    with pytest.raises(ConfigError, match=r"etf_sectors.*XLK.*Tech"):
        load_config(
            "dev",
            overrides={"portfolio": {"optimizer": {"etf_sectors": {"XLK": "Tech"}}}},
            config_dir=REPO_ROOT / "config",
        )


def test_settings_load_from_an_override() -> None:
    cfg = load_config(
        "dev",
        overrides={
            "portfolio": {"optimizer": {"cost_aversion": 3.0, "solvers": ["SCS"]}},
            "limits": {"max_turnover": 0.5},
        },
        config_dir=REPO_ROOT / "config",
    )
    assert cfg.portfolio.optimizer.cost_aversion == 3.0
    assert cfg.portfolio.optimizer.solvers == ("SCS",)
    assert cfg.limits.max_turnover == 0.5


def test_settings_load_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ATLAS__PORTFOLIO__OPTIMIZER__VOL_TOLERANCE", "0.01")
    monkeypatch.setenv("ATLAS__LIMITS__MIN_POSITION", "0.001")
    cfg = load_config("dev", config_dir=REPO_ROOT / "config")
    assert cfg.portfolio.optimizer.vol_tolerance == 0.01
    assert cfg.limits.min_position == 0.001


def test_a_config_that_narrows_the_risk_models_sectors_must_narrow_the_etf_sectors_too() -> None:
    narrowed = {"risk_model": {"factor_model": {"sectors": ["Information Technology"]}}}
    with pytest.raises(ValidationError, match="unknown sector"):
        AtlasConfig(quant=narrowed)
    AtlasConfig(quant=narrowed, portfolio={"optimizer": {"etf_sectors": {}}})


# --- `etf_sectors` is a whole collection: a fund.yaml map replaces the default (R14) -----------


def _config_dir(tmp_path: Path, fund: str, *, profile: str = "") -> Path:
    directory = tmp_path / "config"
    (directory / "profiles").mkdir(parents=True)
    (directory / "fund.yaml").write_text(fund)
    if profile:
        (directory / "profiles" / "dev.yaml").write_text(profile)
    return directory


def _etf_map(directory: Path, **kwargs: Any) -> dict[str, str]:
    return dict(load_config("dev", config_dir=directory, **kwargs).portfolio.optimizer.etf_sectors)


ONE_ETF = "portfolio: {optimizer: {etf_sectors: {XLK: Information Technology}}}\n"


def test_a_map_in_fund_yaml_is_the_whole_map(tmp_path: Path) -> None:
    assert _etf_map(_config_dir(tmp_path, ONE_ETF)) == {"XLK": "Information Technology"}


def test_an_empty_map_in_fund_yaml_is_empty(tmp_path: Path) -> None:
    directory = _config_dir(tmp_path, "portfolio: {optimizer: {etf_sectors: {}}}\n")
    assert _etf_map(directory) == {}


@pytest.mark.parametrize(
    "fund", ["", "portfolio: {}\n", "portfolio: {optimizer: {cost_aversion: 3.0}}\n"]
)
def test_a_fund_yaml_without_the_map_keeps_the_defaults(tmp_path: Path, fund: str) -> None:
    assert _etf_map(_config_dir(tmp_path, fund)) == SECTOR_SPDRS


@pytest.mark.parametrize(
    "fund",
    [
        "portfolio: {optimizer: {etf_sectors: null}}\n",
        "portfolio: {optimizer: null}\n",
        "portfolio: null\n",
    ],
)
def test_a_null_is_refused_not_read_as_empty(tmp_path: Path, fund: str) -> None:
    with pytest.raises(ConfigError, match="portfolio"):
        _etf_map(_config_dir(tmp_path, fund))


def test_a_profile_merges_into_the_fund_map_key_by_key(tmp_path: Path) -> None:
    profile = "portfolio: {optimizer: {etf_sectors: {XLF: Financials}}}\n"
    directory = _config_dir(tmp_path, ONE_ETF, profile=profile)
    assert _etf_map(directory) == {"XLK": "Information Technology", "XLF": "Financials"}


def test_the_environment_still_overrides_one_etf(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ATLAS__PORTFOLIO__OPTIMIZER__ETF_SECTORS__XLK", "Financials")
    assert _etf_map(_config_dir(tmp_path, ONE_ETF)) == {"XLK": "Financials"}


NARROWED = 'quant: {risk_model: {factor_model: {sectors: ["Information Technology"]}}}\n'


def test_narrowed_sectors_load_with_a_map_inside_them(tmp_path: Path) -> None:
    directory = _config_dir(tmp_path, NARROWED + "portfolio: {optimizer: {etf_sectors: {}}}\n")
    assert _etf_map(directory) == {}


def test_narrowed_sectors_refuse_an_etf_outside_them(tmp_path: Path) -> None:
    fund = NARROWED + "portfolio: {optimizer: {etf_sectors: {XLF: Financials}}}\n"
    with pytest.raises(ConfigError, match=r"etf_sectors\.XLF: unknown sector 'Financials'"):
        _etf_map(_config_dir(tmp_path, fund))


def test_the_environment_overrides_one_etf_of_the_shipped_map(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ATLAS__PORTFOLIO__OPTIMIZER__ETF_SECTORS__XLK", "Financials")
    assert _etf_map(REPO_ROOT / "config") == SECTOR_SPDRS | {"XLK": "Financials"}


def test_a_dotenv_file_overrides_one_etf(tmp_path: Path) -> None:
    directory = _config_dir(tmp_path, ONE_ETF)
    (tmp_path / ".env").write_text("ATLAS__PORTFOLIO__OPTIMIZER__ETF_SECTORS__XLK=Financials\n")
    assert _etf_map(directory) == {"XLK": "Financials"}
