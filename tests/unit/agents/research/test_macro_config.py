"""Stage 33 Task 3: the macro economist's settings (`agents.macro`, plan D14)."""

from pathlib import Path

import pytest
from pydantic import ValidationError

from atlas.core.config import AtlasConfig, MacroEconomistConfig, load_config
from atlas.data.macro import load_macro_series

REPO_ROOT = Path(__file__).resolve().parents[4]

DASHBOARD = {
    "DGS3MO": "level",
    "DGS2": "level",
    "DGS10": "level",
    "T10Y2Y": "level",
    "T10Y3M": "level",
    "FEDFUNDS": "level",
    "CPIAUCSL": "growth",
    "CPILFESL": "growth",
    "PCEPILFE": "growth",
    "UNRATE": "level",
    "PAYEMS": "change",
    "ICSA": "level",
    "INDPRO": "growth",
    "RSAFS": "growth",
    "UMCSENT": "level",
    "BAMLH0A0HYM2": "level",
    "BAMLC0A0CM": "level",
    "VIXCLS": "level",
    "DTWEXBGS": "level",
    "NFCI": "level",
    "WALCL": "growth",
    "M2SL": "growth",
}


def test_defaults() -> None:
    settings = AtlasConfig().agents.macro
    assert settings == MacroEconomistConfig()
    assert dict(settings.dashboard) == DASHBOARD
    assert list(settings.dashboard) == list(DASHBOARD)  # the order the tool shows them in
    assert settings.change_months == (1, 3, 12)
    assert settings.cross_asset_windows == (5, 21, 63)
    assert settings.vol_window == 21
    assert settings.etf_universe == "macro_etfs"
    assert settings.sector_universe == "sp500"
    assert settings.news_lookback_days == 3
    assert settings.news_limit == 40
    assert settings.max_news_lookback_days == 14
    assert settings.events_horizon_days == 14
    assert settings.max_events_horizon_days == 60
    assert settings.recent_event_days == 7
    assert settings.stress_risk_appetite_cap == 0.5
    assert settings.low_quality_risk_appetite_cap == 0.5
    assert settings.min_horizon_days == 5
    assert settings.max_horizon_days == 126
    assert settings.max_tool_items == 10
    assert settings.cache_size == 8


def test_the_default_dashboard_is_the_whole_catalog() -> None:
    catalog = load_macro_series(REPO_ROOT / "config" / "macro.yaml")
    assert set(MacroEconomistConfig().dashboard) == set(catalog.ids)


def test_fund_yaml_matches_the_defaults() -> None:
    loaded = load_config("dev", config_dir=REPO_ROOT / "config").agents
    assert loaded.macro == MacroEconomistConfig()


def test_every_key_of_the_macro_block_is_commented_in_fund_yaml() -> None:
    lines = (REPO_ROOT / "config" / "fund.yaml").read_text().splitlines()
    start = lines.index("  macro:", lines.index("agents:"))  # `data.macro` comes earlier
    block = []
    for line in lines[start + 1 :]:
        if line and not line.startswith("    "):
            break
        block.append(line)
    keys = [ln for ln in block if ln.strip() and not ln.strip().startswith("#")]
    top = [ln for ln in keys if not ln.startswith("      ")]  # dashboard entries are nested
    assert len(top) == len(MacroEconomistConfig.model_fields)
    assert all("#" in ln for ln in top)


def test_series_ids_are_normalised() -> None:
    settings = MacroEconomistConfig(dashboard={" dgs10 ": "level", "cpiaucsl": "growth"})
    assert dict(settings.dashboard) == {"DGS10": "level", "CPIAUCSL": "growth"}


@pytest.mark.parametrize(
    "bad",
    [
        {"dashboard": {}},
        {"dashboard": {"DGS10": "ratio"}},
        {"dashboard": {"DGS10": "level", " dgs10": "growth"}},
        {"dashboard": {"": "level"}},
        {"change_months": ()},
        {"change_months": (0, 3)},
        {"change_months": (3, 1)},
        {"change_months": (3, 3)},
        {"change_months": (1, 121)},
        {"cross_asset_windows": ()},
        {"cross_asset_windows": (0, 5)},
        {"cross_asset_windows": (21, 5)},
        {"cross_asset_windows": (5, 5)},
        {"cross_asset_windows": (5, 1001)},
        {"vol_window": 1},
        {"etf_universe": ""},
        {"sector_universe": ""},
        {"news_lookback_days": 0},
        {"news_lookback_days": 15},
        {"max_news_lookback_days": 0},
        {"max_news_lookback_days": 91},
        {"news_limit": 0},
        {"news_limit": 201},
        {"events_horizon_days": 0},
        {"events_horizon_days": 61},
        {"max_events_horizon_days": 367},
        {"recent_event_days": 0},
        {"recent_event_days": 61},
        {"stress_risk_appetite_cap": -0.1},
        {"stress_risk_appetite_cap": 1.1},
        {"low_quality_risk_appetite_cap": -0.1},
        {"low_quality_risk_appetite_cap": 1.1},
        {"min_horizon_days": 0},
        {"min_horizon_days": 127},
        {"max_horizon_days": 253},
        {"max_tool_items": 0},
        {"max_tool_items": 51},
        {"cache_size": 0},
        {"vol_window": True},
        {"stress_risk_appetite_cap": True},
        {"news_limit": 4.5},
        {"unknown_key": 1},
    ],
)
def test_bad_settings_are_refused(bad: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        MacroEconomistConfig.model_validate(bad)


def test_edge_settings_are_kept() -> None:
    edge = MacroEconomistConfig(
        dashboard={"DGS10": "level"},
        change_months=(1,),
        cross_asset_windows=(1,),
        vol_window=2,
        news_lookback_days=14,
        events_horizon_days=60,
        recent_event_days=60,
        stress_risk_appetite_cap=0.0,
        low_quality_risk_appetite_cap=1.0,
        min_horizon_days=126,
        max_tool_items=50,
        cache_size=1,
    )
    assert edge.change_months == (1,)
    assert (edge.min_horizon_days, edge.max_horizon_days) == (126, 126)
    assert edge.stress_risk_appetite_cap == 0.0
    assert MacroEconomistConfig(change_months=(120,)).change_months == (120,)
    assert MacroEconomistConfig(max_horizon_days=252).max_horizon_days == 252
    assert MacroEconomistConfig(news_limit=200, max_news_lookback_days=90).news_limit == 200
    assert MacroEconomistConfig(max_events_horizon_days=366).max_events_horizon_days == 366
