"""Tests for `atlas.core.config`: defaults, layering, validation, env/secrets, fingerprint."""

import copy
import os
import pickle
import re
import shutil
import subprocess
import sys
import traceback
import typing
from datetime import date, time
from decimal import Decimal
from pathlib import Path

import pytest
from pydantic import BaseModel, SecretStr, ValidationError

import atlas.core.config
from atlas.core.config import (
    AtlasConfig,
    BacktestConfig,
    BlendWeights,
    CalendarConfig,
    CostConfig,
    EtfConfig,
    EventsConfig,
    FactorModelConfig,
    FactorsConfig,
    FeaturesConfig,
    FundamentalsConfig,
    FundConfig,
    LimitsConfig,
    LLMConfig,
    LLMTiers,
    MacroConfig,
    MetricsConfig,
    NewsConfig,
    PodStops,
    QualityConfig,
    QuantConfig,
    ReferenceDataConfig,
    ResearchBacktestConfig,
    ResearchConfig,
    RiskModelConfig,
    Secrets,
    SentimentConfig,
    SnapshotConfig,
    SocialConfig,
    SyncChunks,
    SyncConfig,
    SyncWorkers,
    TradableConfig,
    ViewConfig,
    VolatilityConfig,
    _deep_merge,
    _yaml_layers,
    config_fingerprint,
    load_config,
    read_config_file,
)
from atlas.core.errors import AtlasError, ConfigError
from atlas.core.types import FrozenDict

SECRET_VARS = (
    "ANTHROPIC_API_KEY",
    "ALPACA_API_KEY_ID",
    "ALPACA_API_SECRET_KEY",
    "FRED_API_KEY",
    "SEC_USER_AGENT",
    "DEEPSEEK_API_KEY",
)

MACRO_ETFS = [
    "SPY",
    "QQQ",
    "IWM",
    "EFA",
    "EEM",
    "XLB",
    "XLC",
    "XLE",
    "XLF",
    "XLI",
    "XLK",
    "XLP",
    "XLRE",
    "XLU",
    "XLV",
    "XLY",
    "TLT",
    "IEF",
    "SHY",
    "LQD",
    "HYG",
    "GLD",
    "SLV",
    "USO",
    "DBC",
    "UUP",
    "FXE",
    "FXY",
    "VNQ",
    "BIL",
]


@pytest.fixture(autouse=True)
def _isolated_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Keep the developer's real environment and `.env` out of every test."""
    for name in list(os.environ):
        if name.upper().startswith("ATLAS__") or name.upper() in SECRET_VARS:
            monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)


def write_config(root: Path, files: dict[str, str]) -> Path:
    """Write {relative path: YAML text} under root/'config'; return that config dir."""
    config_dir = root / "config"
    config_dir.mkdir(parents=True, exist_ok=True)
    for rel, text in files.items():
        path = config_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return config_dir


# --- Task 1: models with defaults -------------------------------------------------------


def test_config_error_is_atlas_error() -> None:
    assert issubclass(ConfigError, AtlasError)


def test_defaults_without_files() -> None:
    cfg = AtlasConfig()
    assert cfg.profile == "dev"
    assert cfg.fund == FundConfig(
        name="Atlas Capital",
        base_currency="USD",
        initial_capital=Decimal("10000000"),
        benchmark="SPY",
    )
    assert cfg.llm.provider == "openai_compatible"  # spec A2 (2026-10-30): DeepSeek by default
    assert cfg.llm.base_url == "https://api.deepseek.com"
    assert cfg.llm.tiers.deep == "deepseek-v4-pro"
    assert cfg.llm.tiers.quick == "deepseek-flash"
    assert cfg.llm.anthropic_tiers.deep == "claude-opus-5-5"
    assert cfg.llm.anthropic_tiers.quick == "claude-haiku-5-5"
    assert cfg.llm.budgets.daily_usd == 5.0
    assert cfg.backtest.start == date(2018, 1, 1)
    assert cfg.backtest.in_sample_end == date(2021, 12, 31)
    assert cfg.backtest.end is None
    assert cfg.backtest.costs.impact_k == 0.1
    assert cfg.secrets.anthropic_api_key is None
    assert cfg.secrets.deepseek_api_key is None


SPEC_9 = {
    "target_vol_annual": 0.10,
    "max_gross": 2.0,
    "net_min": -0.10,
    "net_max": 0.40,
    "beta_min": -0.10,
    "beta_max": 0.30,
    "max_single_long": 0.05,
    "max_single_short": 0.03,
    "max_sector_net": 0.15,
    "max_style_exposure_sigma": 0.5,
    "max_order_adv_frac": 0.05,
    "adv_window_days": 20,
    "max_liquidation_days": 3.0,
    "liquidation_adv_frac": 0.10,
    "var_confidence": 0.95,
    "max_var": 0.015,
    "cvar_confidence": 0.975,
    "max_cvar": 0.025,
    "max_stress_loss": 0.15,
}


@pytest.mark.parametrize(("field", "value"), SPEC_9.items())
def test_limits_cover_spec_section_9(field: str, value: float) -> None:
    assert getattr(LimitsConfig(), field) == value
    expected_type = int if field == "adv_window_days" else float
    assert LimitsConfig.model_fields[field].annotation is expected_type


def test_drawdown_tiers_and_pod_stops_defaults() -> None:
    limits = LimitsConfig()
    tiers = [(t.drawdown, t.degross_frac, t.block_new_names, t.halt) for t in limits.drawdown_tiers]
    assert tiers == [(0.05, 0.25, False, False), (0.10, 0.50, True, False), (0.15, 1.0, True, True)]
    assert limits.pod_stops == PodStops(halve_budget_at=0.08, budget_multiplier=0.5, freeze_at=0.12)


def test_default_pods_match_spec_section_8() -> None:
    pods = AtlasConfig().pods
    assert {k: (p.risk_budget, p.rebalance, p.universe) for k, p in pods.items()} == {
        "fundamental_ls": (0.30, "weekly", "sp500"),
        "systematic": (0.25, "weekly", "sp500"),
        "statarb": (0.15, "daily", "sp500"),
        "global_macro": (0.20, "weekly", "macro_etfs"),
        "event_driven": (0.10, "event", "sp500"),
    }
    assert all(p.enabled for p in pods.values())


def test_default_macro_universe_is_stage_08_list() -> None:
    assert len(MACRO_ETFS) == 30
    assert AtlasConfig().data.universes["macro_etfs"].tickers == tuple(MACRO_ETFS)


def test_config_is_frozen() -> None:
    limits = AtlasConfig().limits
    with pytest.raises(ValidationError):
        limits.max_gross = 1.0  # type: ignore[misc]


# --- Task 2: YAML loader and merge order ------------------------------------------------


def test_load_config_empty_dir_equals_defaults(tmp_path: Path) -> None:
    assert load_config(config_dir=write_config(tmp_path, {})) == AtlasConfig()


def test_missing_config_dir_raises(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="config directory"):
        load_config(config_dir=tmp_path / "nope")


def test_unknown_profile_raises(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=r"'live'.*dev, backtest, paper"):
        load_config("live", config_dir=write_config(tmp_path, {}))


def test_default_config_dir_is_cwd_config(tmp_path: Path) -> None:
    # The autouse fixture has already chdir'd to tmp_path.
    write_config(tmp_path, {"limits.yaml": "max_gross: 1.8\n"})
    assert load_config().limits.max_gross == 1.8


def test_layer_order(tmp_path: Path) -> None:
    d = write_config(
        tmp_path,
        {
            "fund.yaml": "fund: {benchmark: QQQ}\nllm: {budgets: {daily_usd: 4.0}}\n",
            "limits.yaml": "max_gross: 1.8\nmax_var: 0.012\n",
            "profiles/backtest.yaml": (
                "limits: {max_gross: 1.6}\nllm: {budgets: {daily_usd: 3.0}}\n"
                "pods: {statarb: {rebalance: weekly}}\n"
            ),
        },
    )
    cfg = load_config("backtest", overrides={"limits": {"max_gross": 1.4}}, config_dir=d)
    assert cfg.profile == "backtest"
    assert cfg.fund.benchmark == "QQQ"  # base file beats default
    assert cfg.limits.max_var == 0.012  # untouched by later layers
    assert cfg.pods["statarb"].rebalance == "weekly"
    assert cfg.pods["statarb"].risk_budget == 0.15  # a partial pod override merges
    assert cfg.llm.budgets.daily_usd == 3.0  # profile beats base
    assert cfg.limits.max_gross == 1.4  # override beats profile
    assert load_config("dev", config_dir=d).limits.max_gross == 1.8  # other profile not read


def test_lists_are_replaced_not_merged(tmp_path: Path) -> None:
    d = write_config(
        tmp_path,
        {
            "profiles/dev.yaml": (
                "limits:\n  drawdown_tiers:\n"
                "    - {drawdown: 0.04, degross_frac: 0.5, block_new_names: true, halt: true}\n"
            )
        },
    )
    assert len(load_config(config_dir=d).limits.drawdown_tiers) == 1


def test_invalid_value_names_dotted_key(tmp_path: Path) -> None:
    d = write_config(tmp_path, {"pods/statarb.yaml": "risk_budget: lots\n"})
    with pytest.raises(ConfigError, match=r"pods\.statarb\.risk_budget"):
        load_config(config_dir=d)


def test_unknown_key_names_dotted_key(tmp_path: Path) -> None:
    d = write_config(tmp_path, {"limits.yaml": "max_gros: 1.5\n"})
    with pytest.raises(ConfigError, match=r"limits\.max_gros"):
        load_config(config_dir=d)


def test_malformed_yaml_names_file_and_line(tmp_path: Path) -> None:
    d = write_config(tmp_path, {"limits.yaml": "max_gross: 1.5\nnet_min: [oops\n"})
    with pytest.raises(ConfigError, match=r"limits\.yaml.*line \d+"):
        load_config(config_dir=d)


def test_duplicate_yaml_key_raises(tmp_path: Path) -> None:  # Review focus 4
    d = write_config(tmp_path, {"limits.yaml": "max_gross: 1.5\nmax_gross: 3.0\n"})
    with pytest.raises(ConfigError, match=r"limits\.yaml.*duplicate key 'max_gross'"):
        load_config(config_dir=d)


def test_empty_yaml_is_no_layer(tmp_path: Path) -> None:  # Review focus 5
    d = write_config(tmp_path, {"limits.yaml": "", "profiles/dev.yaml": "# only a comment\n"})
    assert load_config(config_dir=d) == AtlasConfig()


def test_non_mapping_yaml_raises(tmp_path: Path) -> None:  # Review focus 5
    d = write_config(tmp_path, {"limits.yaml": "- 1\n- 2\n"})
    with pytest.raises(ConfigError, match=r"limits\.yaml.*mapping"):
        load_config(config_dir=d)


# --- Task 3: validators -----------------------------------------------------------------


def _tiers(*rows: tuple[float, float, bool, bool]) -> list[dict[str, object]]:
    keys = ("drawdown", "degross_frac", "block_new_names", "halt")
    return [dict(zip(keys, row, strict=True)) for row in rows]


INVALID = [
    ({"pods": {"statarb": {"risk_budget": 0.14}}}, r"risk budgets sum to 0\.99"),
    ({"limits": {"net_min": 0.5}}, r"net_min .* net_max"),
    ({"limits": {"beta_min": 0.3}}, r"beta_min .* beta_max"),
    (
        {"limits": {"drawdown_tiers": _tiers((0.10, 0.25, False, False), (0.05, 0.5, True, True))}},
        r"drawdown_tiers.*strictly increasing",
    ),
    (
        {"limits": {"drawdown_tiers": _tiers((0.05, 0.5, False, False), (0.10, 0.25, True, True))}},
        r"degross_frac.*non-decreasing",
    ),
    ({"limits": {"drawdown_tiers": []}}, r"drawdown_tiers"),
    (
        {"limits": {"drawdown_tiers": _tiers((0.05, 0.25, True, True), (0.10, 0.5, True, False))}},
        r"drawdown_tiers.*halt.*deeper",
    ),
    (
        {
            "limits": {
                "drawdown_tiers": _tiers((0.05, 0.25, True, False), (0.10, 0.5, False, False))
            }
        },
        r"drawdown_tiers.*block_new_names.*deeper",
    ),
    ({"fund": {"initial_capital": 0}}, r"fund\.initial_capital"),
    ({"fund": {"initial_capital": "-1000"}}, r"fund\.initial_capital"),
    ({"limits": {"max_liquidation_days": float("inf")}}, r"limits\.max_liquidation_days"),
    ({"backtest": {"costs": {"half_spread_bps": float("inf")}}}, r"costs\.half_spread_bps"),
    ({"backtest": {"costs": {"impact_k": float("inf")}}}, r"costs\.impact_k"),
    ({"backtest": {"costs": {"borrow_gc_annual": float("inf")}}}, r"costs\.borrow_gc_annual"),
    (
        {"limits": {"pod_stops": {"halve_budget_at": 0.12, "freeze_at": 0.08}}},
        r"halve_budget_at .* freeze_at",
    ),
    ({"pods": {"global_macro": {"universe": "nasdaq"}}}, r"pods\.global_macro\.universe.*nasdaq"),
    (
        {
            "data": {
                "universes": {"x": {"description": "both", "index": "SP500", "tickers": ["SPY"]}}
            }
        },
        r"exactly one of index",
    ),
    (
        {"data": {"universes": {"x": {"description": "dup", "tickers": ["SPY", "SPY"]}}}},
        r"duplicate.*SPY",
    ),
    ({"backtest": {"start": "2022-01-01"}}, r"start .* in_sample_end"),
    ({"backtest": {"end": "2020-01-01"}}, r"in_sample_end .* end"),
    ({"limits": {"max_gross": 0}}, r"limits\.max_gross"),
    ({"limits": {"var_confidence": 1.2}}, r"limits\.var_confidence"),
    ({"calendar": {"start": "2031-01-01"}}, r"calendar.*start .* end"),
    ({"calendar": {"bar_publish_lag_minutes": -1}}, r"calendar\.bar_publish_lag_minutes"),
    ({"calendar": {"decision_time": "08:00:00+00:00"}}, r"calendar.*decision_time.*naive"),
]


@pytest.mark.parametrize(("overrides", "pattern"), INVALID)
def test_invalid_config_raises(tmp_path: Path, overrides: dict[str, object], pattern: str) -> None:
    with pytest.raises(ConfigError, match=pattern):
        load_config(overrides=overrides, config_dir=write_config(tmp_path, {}))


def _config_models() -> list[type[BaseModel]]:
    """Every model `AtlasConfig` nests, found by walking its field annotations."""
    seen: list[type[BaseModel]] = []
    todo: list[object] = [AtlasConfig]
    while todo:
        tp = todo.pop()
        if isinstance(tp, type) and issubclass(tp, BaseModel):
            if tp in seen:
                continue
            seen.append(tp)
            todo.extend(f.annotation for f in tp.model_fields.values())
        todo.extend(typing.get_args(tp))
    return seen


def test_no_config_model_accepts_infinity() -> None:  # Phase 0 checkpoint, Tier 2
    nested = [m for m in _config_models() if m is not AtlasConfig]
    assert len(nested) > 20
    lax = [m.__name__ for m in nested if m.model_config.get("allow_inf_nan") is not False]
    assert lax == []


def test_calendar_defaults() -> None:  # Stage 05 D1
    assert AtlasConfig().calendar == CalendarConfig(
        start=date(2000, 1, 1),
        end=date(2030, 12, 31),
        decision_time=time(8, 0),
        bar_publish_lag_minutes=15,
    )


def test_calendar_env_override(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ATLAS__CALENDAR__BAR_PUBLISH_LAG_MINUTES", "20")
    cfg = load_config(config_dir=write_config(tmp_path, {}))
    assert cfg.calendar.bar_publish_lag_minutes == 20


def test_percent_instead_of_fraction_rejected(tmp_path: Path) -> None:  # Review focus 3
    with pytest.raises(ConfigError, match=r"limits\.max_single_long"):
        load_config(
            overrides={"limits": {"max_single_long": 5}}, config_dir=write_config(tmp_path, {})
        )


def test_disabled_pod_keeps_budget_valid(tmp_path: Path) -> None:  # D5
    cfg = load_config(
        overrides={"pods": {"statarb": {"enabled": False}}}, config_dir=write_config(tmp_path, {})
    )
    assert cfg.pods["statarb"].enabled is False


# --- Task 4: env, .env and secrets ------------------------------------------------------


def _secret(value: SecretStr | None) -> str:
    assert value is not None
    return value.get_secret_value()


def test_env_overrides_nested_key(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    d = write_config(tmp_path, {"profiles/dev.yaml": "limits: {max_gross: 1.6}\n"})
    monkeypatch.setenv("ATLAS__LIMITS__MAX_GROSS", "1.5")
    monkeypatch.setenv("ATLAS__PODS__STATARB__ENABLED", "false")
    cfg = load_config(config_dir=d)
    assert cfg.limits.max_gross == 1.5  # env beats profile
    assert cfg.pods["statarb"].enabled is False
    overridden = load_config(overrides={"limits": {"max_gross": 1.2}}, config_dir=d)
    assert overridden.limits.max_gross == 1.2  # explicit override beats env


def test_env_json_list_value(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "ATLAS__LIMITS__DRAWDOWN_TIERS",
        '[{"drawdown": 0.06, "degross_frac": 1.0, "block_new_names": true, "halt": true}]',
    )
    tiers = load_config(config_dir=write_config(tmp_path, {})).limits.drawdown_tiers
    assert [t.drawdown for t in tiers] == [0.06]


def test_dotenv_layer_below_process_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    d = write_config(tmp_path, {})
    (tmp_path / ".env").write_text("ATLAS__LIMITS__MAX_GROSS=1.7\nATLAS__LIMITS__MAX_VAR=0.01\n")
    monkeypatch.setenv("ATLAS__LIMITS__MAX_GROSS", "1.5")
    cfg = load_config(config_dir=d)
    assert (cfg.limits.max_gross, cfg.limits.max_var) == (1.5, 0.01)


def test_dotenv_with_secrets_loads(tmp_path: Path) -> None:  # Review focus 1
    d = write_config(tmp_path, {})
    (tmp_path / ".env").write_text("FRED_API_KEY=fred-123\nSEC_USER_AGENT=Atlas a@b.c\n")
    secrets = load_config(config_dir=d).secrets
    assert _secret(secrets.fred_api_key) == "fred-123"
    assert _secret(secrets.sec_user_agent) == "Atlas a@b.c"


def test_process_env_secret_beats_dotenv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    d = write_config(tmp_path, {})
    (tmp_path / ".env").write_text("ANTHROPIC_API_KEY=from-file\n")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "from-env")
    assert _secret(load_config(config_dir=d).secrets.anthropic_api_key) == "from-env"


def test_unknown_env_section_raises(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Review focus 2
    monkeypatch.setenv("ATLAS__LIMTS__MAX_GROSS", "1.5")
    with pytest.raises(ConfigError, match="ATLAS__LIMTS__MAX_GROSS"):
        load_config(config_dir=write_config(tmp_path, {}))


def test_unknown_dotenv_section_raises(tmp_path: Path) -> None:
    d = write_config(tmp_path, {})
    (tmp_path / ".env").write_text("ATLAS__LIMTS__MAX_GROSS=1.5\n")
    with pytest.raises(ConfigError, match="ATLAS__LIMTS__MAX_GROSS"):
        load_config(config_dir=d)


@pytest.mark.parametrize("var", ["ATLAS__SECRETS__FRED_API_KEY", "ATLAS__PROFILE"])
def test_reserved_env_vars_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, var: str
) -> None:
    monkeypatch.setenv(var, "x")
    with pytest.raises(ConfigError, match=var):
        load_config(config_dir=write_config(tmp_path, {}))


@pytest.mark.parametrize(
    ("files", "overrides"),
    [
        ({"fund.yaml": "secrets: {fred_api_key: leaked}\n"}, None),
        ({"profiles/dev.yaml": "profile: paper\n"}, None),
        ({}, {"secrets": {"fred_api_key": "leaked"}}),
    ],
)
def test_reserved_keys_rejected_outside_env(
    tmp_path: Path, files: dict[str, str], overrides: dict[str, object] | None
) -> None:
    with pytest.raises(ConfigError, match="may only come from"):
        load_config(overrides=overrides, config_dir=write_config(tmp_path, files))


def test_secrets_never_in_repr_or_dump(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for i, name in enumerate(SECRET_VARS):
        monkeypatch.setenv(name, f"s3cr3t-{i}")
    cfg = load_config(config_dir=write_config(tmp_path, {}))
    assert _secret(cfg.secrets.alpaca_api_secret_key) == "s3cr3t-2"
    for text in (repr(cfg), str(cfg), repr(cfg.secrets), cfg.model_dump_json()):
        assert "s3cr3t" not in text


# --- Task 5: config_fingerprint ---------------------------------------------------------


def test_fingerprint_shape_and_stability() -> None:
    fp = config_fingerprint(AtlasConfig())
    assert re.fullmatch(r"[0-9a-f]{12}", fp)
    assert fp == config_fingerprint(AtlasConfig())


def test_fingerprint_changes_with_a_limit() -> None:
    changed = AtlasConfig(limits=LimitsConfig(max_gross=1.5))
    assert config_fingerprint(changed) != config_fingerprint(AtlasConfig())


def test_fingerprint_changes_with_profile(tmp_path: Path) -> None:
    d = write_config(tmp_path, {})
    dev = load_config("dev", config_dir=d)
    paper = load_config("paper", config_dir=d)
    assert config_fingerprint(dev) != config_fingerprint(paper)


def test_fingerprint_ignores_secrets(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    d = write_config(tmp_path, {})
    monkeypatch.setenv("ANTHROPIC_API_KEY", "key-one")
    a = load_config(config_dir=d)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "key-two")
    b = load_config(config_dir=d)
    assert a.secrets != b.secrets
    assert config_fingerprint(a) == config_fingerprint(b)


def test_fingerprint_independent_of_pod_order() -> None:
    a = AtlasConfig()
    b = AtlasConfig(pods=dict(reversed(list(a.pods.items()))))
    assert list(a.pods) != list(b.pods)
    assert config_fingerprint(a) == config_fingerprint(b)


def test_fingerprint_same_across_processes() -> None:
    code = (
        "from atlas.core.config import AtlasConfig, config_fingerprint; "
        "print(config_fingerprint(AtlasConfig()))"
    )
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert out.stdout.strip() == config_fingerprint(AtlasConfig())


def _with_money(capital: str, commission: str) -> AtlasConfig:
    return AtlasConfig(
        fund=FundConfig(initial_capital=Decimal(capital)),
        backtest=BacktestConfig(costs=CostConfig(commission_per_share=Decimal(commission))),
    )


def test_fingerprint_same_for_equal_decimals_written_differently() -> None:
    # Phase 0 checkpoint (Stage 02 backlog): YAML may write the same amount as 1.0e7 or
    # 10000000; equal values must give the same tag, different values a different one.
    tags = {
        config_fingerprint(_with_money(capital, commission))
        for capital, commission in [
            ("10000000", "0"),
            ("1.0e7", "0.000"),
            ("10000000.00", "-0"),
            ("1E+7", "0E-4"),
        ]
    }
    assert len(tags) == 1
    assert tags != {config_fingerprint(_with_money("11000000", "0"))}
    assert tags != {config_fingerprint(_with_money("10000000", "0.005"))}


# --- Task 6: repository YAML files and .env.example ------------------------------------


def _repo_config_copy(repo_root: Path, tmp_path: Path) -> Path:
    """Copy the repo's config/ into tmp_path, so loading never reads the repo's real .env."""
    target = tmp_path / "repo" / "config"
    shutil.copytree(repo_root / "config", target)
    return target


def _dotted_paths(tree: dict[str, object], prefix: str = "") -> set[str]:
    """Every key path in a nested dict; lists are leaves."""
    paths: set[str] = set()
    for key, value in tree.items():
        path = f"{prefix}{key}"
        paths.add(path)
        if isinstance(value, dict):
            paths |= _dotted_paths(value, f"{path}.")
    return paths


def test_repo_backtest_profile_fully_populated(repo_root: Path, tmp_path: Path) -> None:
    cfg = load_config("backtest", config_dir=_repo_config_copy(repo_root, tmp_path))
    defaults = AtlasConfig()
    assert cfg.profile == "backtest"
    assert (cfg.fund, cfg.limits, cfg.pods, cfg.data, cfg.backtest, cfg.calendar) == (
        defaults.fund,
        defaults.limits,
        defaults.pods,
        defaults.data,
        defaults.backtest,
        defaults.calendar,
    )
    assert set(cfg.pods) == {
        "fundamental_ls",
        "systematic",
        "statarb",
        "global_macro",
        "event_driven",
    }


@pytest.mark.parametrize("profile", ["dev", "backtest", "paper"])
def test_every_repo_profile_loads(repo_root: Path, tmp_path: Path, profile: str) -> None:
    cfg = load_config(profile, config_dir=_repo_config_copy(repo_root, tmp_path))
    assert cfg.profile == profile


def test_repo_profile_budgets(repo_root: Path, tmp_path: Path) -> None:
    d = _repo_config_copy(repo_root, tmp_path)
    assert load_config("dev", config_dir=d).llm.budgets.daily_usd == 1.0
    assert load_config("paper", config_dir=d).llm.budgets.daily_usd == 5.0


def test_every_config_key_is_written_in_yaml(repo_root: Path) -> None:
    dump = AtlasConfig().model_dump(mode="json", exclude={"secrets", "profile"})
    base_layers = _yaml_layers(repo_root / "config", "dev")[:-1]  # every layer but the profile
    model_paths = _dotted_paths(dump)
    yaml_paths = _dotted_paths(_deep_merge(*base_layers))
    assert model_paths - yaml_paths == set()


KEY_LINE = re.compile(r"^\s*(- )?[A-Za-z_][\w-]*:")


def test_every_yaml_key_has_a_comment(repo_root: Path) -> None:
    uncommented = []
    for path in sorted((repo_root / "config").rglob("*.yaml")):
        lines = path.read_text().splitlines()
        for i, line in enumerate(lines):
            commented_above = i > 0 and lines[i - 1].strip().startswith("#")
            if KEY_LINE.match(line) and " #" not in line and not commented_above:
                uncommented.append(f"{path.relative_to(repo_root)}:{i + 1}: {line.strip()}")
    assert uncommented == []


def test_env_example_lists_exactly_the_secrets(repo_root: Path) -> None:
    lines = [
        ln
        for ln in (repo_root / ".env.example").read_text().splitlines()
        if ln and not ln.startswith("#")
    ]
    names = {ln.split("=", 1)[0] for ln in lines}
    assert names == set(SECRET_VARS) == {field.upper() for field in Secrets.model_fields}
    assert all(ln.endswith("=") for ln in lines)


# --- Final review fixes -----------------------------------------------------------------

FULL_POD = "name: {name}\nrisk_budget: {budget}\nrebalance: weekly\nuniverse: sp500\n"


def test_collections_are_immutable() -> None:
    cfg = AtlasConfig()
    mutations = [
        lambda: cfg.pods.pop("statarb"),  # type: ignore[attr-defined]
        lambda: cfg.limits.drawdown_tiers.clear(),  # type: ignore[attr-defined]
        lambda: cfg.data.universes["macro_etfs"].tickers.append("GME"),  # type: ignore[attr-defined]
        lambda: cfg.data.universes.pop("sp500"),  # type: ignore[attr-defined]
    ]
    for mutate in mutations:
        with pytest.raises((TypeError, AttributeError)):
            mutate()
    assert config_fingerprint(cfg) == config_fingerprint(AtlasConfig())


def test_config_survives_pickle_and_deepcopy() -> None:
    cfg = AtlasConfig()
    assert pickle.loads(pickle.dumps(cfg)) == cfg
    assert copy.deepcopy(cfg) == cfg


def test_bad_json_env_value_raises_config_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ATLAS__LIMITS__DRAWDOWN_TIERS", "notjson")
    with pytest.raises(ConfigError, match=r"environment.*ATLAS__LIMITS"):
        load_config(config_dir=write_config(tmp_path, {}))


def test_bad_json_dotenv_value_raises_config_error(tmp_path: Path) -> None:
    d = write_config(tmp_path, {})
    (tmp_path / ".env").write_text("ATLAS__FUND=notjson\n")
    with pytest.raises(ConfigError, match=r"\.env.*ATLAS__FUND"):
        load_config(config_dir=d)


def test_pod_files_define_the_pod_set(tmp_path: Path) -> None:
    d = write_config(
        tmp_path,
        {
            "pods/alpha.yaml": FULL_POD.format(name="Alpha", budget=0.6),
            "pods/beta.yaml": FULL_POD.format(name="Beta", budget=0.4),
            "profiles/dev.yaml": "pods: {alpha: {enabled: false}}\n",
        },
    )
    cfg = load_config(config_dir=d)
    assert set(cfg.pods) == {"alpha", "beta"}  # the five default pods are gone
    assert cfg.pods["alpha"].enabled is False  # later layers still merge into a pod


def test_pod_file_is_a_full_definition(tmp_path: Path) -> None:
    d = write_config(tmp_path, {"pods/statarb.yaml": "rebalance: weekly\n"})
    with pytest.raises(ConfigError, match=r"pods\.statarb\.risk_budget"):
        load_config(config_dir=d)


def test_universe_file_replaces_default_universes(tmp_path: Path) -> None:
    d = write_config(
        tmp_path,
        {
            "universe.yaml": (
                "sp500: {description: two names, tickers: [AAPL, MSFT]}\n"
                "macro_etfs: {description: an index now, index: R1000}\n"
                "etfs: {description: ETFs, tickers: [SPY]}\n"
            ),
            # The macro economist needs a ticker universe (Stage 33 audit A6).
            "fund.yaml": "agents: {macro: {etf_universe: etfs}}\n",
        },
    )
    universes = load_config(config_dir=d).data.universes
    assert (universes["sp500"].index, universes["sp500"].tickers) == (None, ("AAPL", "MSFT"))
    assert (universes["macro_etfs"].index, universes["macro_etfs"].tickers) == ("R1000", ())


def test_yml_files_are_rejected(tmp_path: Path) -> None:
    d = write_config(tmp_path, {"pods/new_pod.yml": FULL_POD.format(name="New", budget=0.1)})
    with pytest.raises(ConfigError, match=r"new_pod\.yml.*\.yaml"):
        load_config(config_dir=d)


def test_non_utf8_yaml_raises_config_error(tmp_path: Path) -> None:
    d = write_config(tmp_path, {})
    (d / "limits.yaml").write_bytes(b"max_gross: \xff\xfe\n")
    with pytest.raises(ConfigError, match=r"limits\.yaml.*UTF-8"):
        load_config(config_dir=d)


def test_unreadable_yaml_raises_config_error(tmp_path: Path) -> None:
    d = write_config(tmp_path, {"limits.yaml": "max_gross: 1.5\n"})
    (d / "limits.yaml").chmod(0)
    try:
        with pytest.raises(ConfigError, match=r"limits\.yaml.*cannot read"):
            load_config(config_dir=d)
    finally:
        (d / "limits.yaml").chmod(0o644)


def test_unhashable_yaml_key_raises_config_error(tmp_path: Path) -> None:
    d = write_config(tmp_path, {"limits.yaml": "? [a, b]\n: 1\n"})
    with pytest.raises(ConfigError, match=r"limits\.yaml"):
        load_config(config_dir=d)


def test_secret_typed_into_yaml_never_reaches_traceback(tmp_path: Path) -> None:
    d = write_config(tmp_path, {"fund.yaml": "fund: {fred_api_key: REAL-KEY-123}\n"})
    with pytest.raises(ConfigError) as info:
        load_config(config_dir=d)
    assert "fund.fred_api_key" in str(info.value)
    assert "REAL-KEY-123" not in "".join(traceback.format_exception(info.value))


# --- Stage 08: universe reference data and tradable filters ----------------------------------


def test_reference_data_defaults() -> None:  # Stage 08 D7
    ref = AtlasConfig().data.reference
    assert ref == ReferenceDataConfig(
        sp500_constituents_url="https://en.wikipedia.org/wiki/List_of_S%26P_500_companies",
        sp500_changes_url="https://en.wikipedia.org/wiki/Historical_components_of_the_S%26P_500",
        user_agent="AtlasCapital/0.1 (research and paper-trading simulator)",
        request_timeout_seconds=30.0,
        ticker_changes_file=Path("config/ticker_changes.yaml"),
    )


def test_tradable_defaults() -> None:  # Stage 08 D5, D7 (brief: min_price=5, 20e6, 252)
    assert AtlasConfig().data.tradable == TradableConfig(
        min_price=5.0,
        min_adv_usd=20_000_000.0,
        adv_window_days=20,
        min_history_days=252,
        max_stale_sessions=5,
    )


@pytest.mark.parametrize(
    ("values", "pattern"),
    [
        ({"min_price": 0}, "min_price"),
        ({"min_adv_usd": -1}, "min_adv_usd"),
        ({"adv_window_days": 0}, "adv_window_days"),
        ({"min_history_days": 10}, "min_history_days"),
        ({"max_stale_sessions": -1}, "max_stale_sessions"),
    ],
)
def test_tradable_validation(values: dict[str, object], pattern: str) -> None:
    with pytest.raises(ValidationError, match=pattern):
        TradableConfig.model_validate(values)


def test_fundamentals_defaults() -> None:  # Stage 09 D10
    assert AtlasConfig().data.fundamentals == FundamentalsConfig(
        company_tickers_url="https://www.sec.gov/files/company_tickers.json",
        companyfacts_url="https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json",
        submissions_url="https://data.sec.gov/submissions/CIK{cik:010d}.json",
        submissions_page_url="https://data.sec.gov/submissions/{name}",
        max_requests_per_second=10.0,
        request_timeout_seconds=30.0,
        max_retries=3,
        backoff_seconds=1.0,
        xbrl_map_file=Path("config/xbrl_map.yaml"),
        quarter_days=(80, 100),
        annual_days=(350, 380),
        max_staleness_days=400,
        cik_overrides_file=Path("config/cik_overrides.yaml"),
    )


@pytest.mark.parametrize(
    ("values", "pattern"),
    [
        ({"max_requests_per_second": 11}, "max_requests_per_second"),
        ({"max_requests_per_second": 0}, "max_requests_per_second"),
        ({"companyfacts_url": "https://x/facts.json"}, "companyfacts_url"),
        ({"submissions_page_url": "https://x/"}, "submissions_page_url"),
        ({"quarter_days": (100, 80)}, "quarter_days"),
        ({"quarter_days": (80, 360)}, "quarter_days must end"),
        ({"max_staleness_days": 0}, "max_staleness_days"),
    ],
)
def test_fundamentals_validation(values: dict[str, object], pattern: str) -> None:
    with pytest.raises(ValidationError, match=pattern):
        FundamentalsConfig.model_validate(values)


def test_macro_defaults() -> None:  # Stage 10 D6
    assert AtlasConfig().data.macro == MacroConfig(
        api_url="https://api.stlouisfed.org/fred",
        max_requests_per_second=2.0,
        request_timeout_seconds=30.0,
        max_retries=3,
        backoff_seconds=1.0,
        series_file=Path("config/macro.yaml"),
        observation_start=date(2000, 1, 1),
        vintage_start=date(1776, 7, 4),
        max_vintage_dates_per_request=2000,
        page_limit=100_000,
        market_lag_days=1,
        market_available_time=time(6, 0),
        transform_lag_tolerance_days=7,
        zscore_window_years=10,
        zscore_min_years=5,
    )


def test_repo_yaml_macro_equals_defaults(repo_root: Path, tmp_path: Path) -> None:
    cfg = load_config("dev", config_dir=_repo_config_copy(repo_root, tmp_path))
    assert cfg.data.macro == MacroConfig()


@pytest.mark.parametrize(
    ("values", "pattern"),
    [
        ({"max_requests_per_second": 3}, "max_requests_per_second"),
        ({"max_requests_per_second": 0}, "max_requests_per_second"),
        ({"max_vintage_dates_per_request": 1}, "max_vintage_dates_per_request"),
        ({"max_vintage_dates_per_request": 2001}, "max_vintage_dates_per_request"),
        ({"page_limit": 100_001}, "page_limit"),
        ({"market_lag_days": 0}, "market_lag_days"),
        ({"zscore_min_years": 11}, "zscore_min_years"),
        ({"market_available_time": "08:00+00:00"}, "market_available_time"),
    ],
)
def test_macro_validation(values: dict[str, object], pattern: str) -> None:
    with pytest.raises(ValidationError, match=pattern):
        MacroConfig.model_validate(values)


def test_news_config_defaults() -> None:  # Stage 11 D7
    assert AtlasConfig().data.news == NewsConfig(
        alpaca_news_url="https://data.alpaca.markets/v1beta1/news",
        page_limit=50,
        symbols_per_request=50,
        max_retries=3,
        backoff_seconds=1.0,
        min_request_interval_seconds=0.3,
        request_timeout_seconds=30.0,
        yahoo_max_items=20,
        max_summary_chars=1000,
        dedup_window_hours=48.0,
        fuzzy_threshold=92.0,
        roundup_max_symbols=10,
        headline_relevance=1.0,
        symbols_relevance=0.5,
        market_symbols=("SPY", "QQQ"),
        lookback_days=14,
        limit=50,
    )


def test_repo_yaml_news_equals_defaults(repo_root: Path, tmp_path: Path) -> None:
    cfg = load_config("dev", config_dir=_repo_config_copy(repo_root, tmp_path))
    assert cfg.data.news == NewsConfig()


def test_news_market_symbols_normalised() -> None:
    assert NewsConfig(market_symbols=[" spy", "brk-b"]).market_symbols == ("SPY", "BRK.B")


@pytest.mark.parametrize(
    ("values", "pattern"),
    [
        ({"page_limit": 51}, "page_limit"),
        ({"page_limit": 0}, "page_limit"),
        ({"symbols_per_request": 0}, "symbols_per_request"),
        ({"fuzzy_threshold": 101}, "fuzzy_threshold"),
        ({"dedup_window_hours": 0}, "dedup_window_hours"),
        ({"roundup_max_symbols": 0}, "roundup_max_symbols"),
        ({"symbols_relevance": 1.0}, "symbols_relevance"),
        ({"symbols_relevance": 0}, "symbols_relevance"),
        ({"market_symbols": []}, "market_symbols"),
        ({"market_symbols": ["^GSPC"]}, "invalid symbol"),
        ({"market_symbols": ["SPY", "spy"]}, "duplicate"),
        ({"lookback_days": 0}, "lookback_days"),
        ({"limit": 0}, "limit"),
        ({"max_summary_chars": 0}, "max_summary_chars"),
        ({"yahoo_max_items": 0}, "yahoo_max_items"),
    ],
)
def test_news_validation(values: dict[str, object], pattern: str) -> None:
    with pytest.raises(ValidationError, match=pattern):
        NewsConfig.model_validate(values)


# --- Stage 12: events and sentiment ------------------------------------------------------------


def test_events_config_defaults() -> None:
    cfg = AtlasConfig().data.events
    assert cfg == EventsConfig()
    assert cfg.macro_calendar_file == Path("config/macro_calendar.yaml")
    assert cfg.history_start == date(2015, 1, 1)
    assert cfg.periodic_match_days == 60
    assert cfg.upcoming_earnings == "yahoo"
    assert (cfg.max_retries, cfg.backoff_seconds, cfg.min_request_interval_seconds) == (3, 1.0, 0.5)
    assert cfg.scheduled_match_days == 10
    assert (cfg.reaction_days, cfg.reaction_benchmark) == (3, "SPY")
    assert (cfg.horizon_days, cfg.past_n) == (14, 8)
    assert (cfg.estimate_earnings, cfg.estimate_min_gap_days) == (True, 20)


def test_sentiment_config_defaults() -> None:
    cfg = AtlasConfig().data.sentiment
    assert cfg == SentimentConfig()
    assert cfg.lexicon_file == Path("data/reference/lm_lexicon.csv")
    assert cfg.lexicon_url.startswith("https://drive.usercontent.google.com/download?id=")
    assert cfg.negation_window == 3
    assert (cfg.half_life_days, cfg.lookback_days) == (3.0, 14)
    assert (cfg.max_articles, cfg.daily_days) == (500, 90)
    social = cfg.social
    assert social == SocialConfig()
    assert social.enabled is False
    assert social.providers == ("stocktwits", "reddit")
    assert social.stocktwits_url == "https://api.stocktwits.com/api/2/streams/symbol"
    assert social.reddit_url == "https://www.reddit.com"
    assert social.reddit_subreddits == ("wallstreetbets", "stocks", "investing")
    assert (social.max_items, social.lookback_days, social.limit) == (100, 7, 50)
    assert (social.max_retries, social.backoff_seconds) == (3, 1.0)
    assert (social.min_request_interval_seconds, social.request_timeout_seconds) == (1.0, 30.0)
    assert social.user_agent == "AtlasCapital/0.1 (research and paper-trading simulator)"


def test_repo_yaml_events_equals_defaults(repo_root: Path, tmp_path: Path) -> None:
    cfg = load_config("dev", config_dir=_repo_config_copy(repo_root, tmp_path))
    assert cfg.data.events == EventsConfig()


def test_repo_yaml_sentiment_equals_defaults(repo_root: Path, tmp_path: Path) -> None:
    cfg = load_config("dev", config_dir=_repo_config_copy(repo_root, tmp_path))
    assert cfg.data.sentiment == SentimentConfig()


def test_events_benchmark_normalised() -> None:
    assert EventsConfig(reaction_benchmark=" spy").reaction_benchmark == "SPY"


@pytest.mark.parametrize(
    ("values", "pattern"),
    [
        ({"reaction_days": 0}, "reaction_days"),
        ({"upcoming_earnings": "finnhub"}, "upcoming_earnings"),
        ({"horizon_days": 0}, "horizon_days"),
        ({"past_n": 0}, "past_n"),
        ({"periodic_match_days": 0}, "periodic_match_days"),
        ({"scheduled_match_days": -1}, "scheduled_match_days"),
        ({"reaction_benchmark": "^GSPC"}, "invalid symbol"),
        ({"estimate_min_gap_days": 0}, "estimate_min_gap_days"),
    ],
)
def test_events_config_rejects(values: dict[str, object], pattern: str) -> None:
    with pytest.raises(ValidationError, match=pattern):
        EventsConfig.model_validate(values)


@pytest.mark.parametrize(
    ("values", "pattern"),
    [
        ({"half_life_days": 0}, "half_life_days"),
        ({"negation_window": -1}, "negation_window"),
        ({"lookback_days": 0}, "lookback_days"),
        ({"max_articles": 0}, "max_articles"),
        ({"daily_days": 0}, "daily_days"),
        ({"social": {"providers": ["twitter"]}}, "providers"),
        ({"social": {"providers": ["reddit", "reddit"]}}, "duplicate"),
        ({"social": {"reddit_subreddits": []}}, "reddit_subreddits"),
        ({"social": {"max_items": 101}}, "max_items"),
        ({"social": {"user_agent": " "}}, "user_agent"),
    ],
)
def test_sentiment_config_rejects(values: dict[str, object], pattern: str) -> None:
    with pytest.raises(ValidationError, match=pattern):
        SentimentConfig.model_validate(values)


# --- Stage 13: data quality checks and the DataView cache --------------------------------------


def test_quality_defaults() -> None:  # Stage 13 D1
    q = AtlasConfig().data.quality
    assert q == QualityConfig()
    assert (q.window_sessions, q.stale_min_sessions, q.outlier_sigma) == (21, 5, 8.0)
    assert (q.outlier_vol_window, q.outlier_min_returns, q.outlier_min_daily_vol) == (63, 20, 0.005)
    assert q.split_ratios == (2.0, 3.0, 4.0, 5.0, 8.0, 10.0, 15.0, 20.0, 1.5)
    assert (q.split_ratio_tolerance, q.fundamentals_jump_ratio) == (0.03, 10.0)
    assert (q.tick_size, q.stale_min_move_ticks) == (0.01, 2.0)
    assert q.macro_max_gap_days.model_dump() == {
        "daily": 7, "weekly": 14, "monthly": 45, "quarterly": 135, "annual": 400
    }  # fmt: skip
    assert q.macro_max_age_days.model_dump() == {
        "daily": 10, "weekly": 21, "monthly": 100, "quarterly": 230, "annual": 550
    }  # fmt: skip
    assert q.severity.model_dump() == {
        "missing_sessions": "warning",
        "stale_price": "critical",
        "return_outlier": "warning",
        "ohlc_inconsistent": "critical",
        "nonpositive_price": "critical",
        "split_mismatch": "critical",
        "fundamentals_jump": "warning",
        "macro_gap": "warning",
        "vendor_mix": "warning",
        "fundamentals_period_after_filing": "warning",
    }


@pytest.mark.parametrize(
    ("values", "pattern"),
    [
        ({"window_sessions": 0}, "window_sessions"),
        ({"stale_min_sessions": 1}, "stale_min_sessions"),
        ({"outlier_sigma": 0}, "outlier_sigma"),
        ({"outlier_min_returns": 1}, "outlier_min_returns"),
        ({"outlier_vol_window": 10, "outlier_min_returns": 20}, "outlier_vol_window"),
        ({"split_ratios": [1.0]}, "split_ratios"),
        ({"split_ratio_tolerance": 0.5}, "split_ratio_tolerance"),
        ({"fundamentals_jump_ratio": 1.0}, "fundamentals_jump_ratio"),
        ({"severity": {"stale_price": "fatal"}}, "stale_price"),
        ({"severity": {"no_such_check": "warning"}}, "no_such_check"),
        ({"macro_max_gap_days": {"daily": 0}}, "daily"),
    ],
)
def test_quality_validation(values: dict[str, object], pattern: str) -> None:
    with pytest.raises(ValidationError, match=pattern):
        QualityConfig.model_validate(values)


def test_view_defaults() -> None:  # Stage 13 D8
    assert AtlasConfig().data.view == ViewConfig(cache_size=256)
    with pytest.raises(ValidationError, match="cache_size"):
        ViewConfig(cache_size=0)


def test_sync_defaults() -> None:  # Stage 14 D1
    s = AtlasConfig().data.sync
    assert s == SyncConfig()
    assert s.default_start == date(2015, 1, 1)
    assert s.state_file == Path("cache/sync_state.json")
    assert (s.update_overlap_days, s.news_window_days, s.sentiment_window_days) == (5, 90, 365)
    assert (s.status_min_price_years, s.universe) == (8.0, "sp500")
    assert s.workers.model_dump() == {
        "yahoo": 1, "sec": 4, "fred": 2, "alpaca": 2, "wikipedia": 1, "local": 1
    }  # fmt: skip
    assert s.chunk_size.model_dump() == {
        "prices": 50, "fundamentals": 20, "macro": 2, "news": 50, "earnings": 20,
        "upcoming": 50, "social": 20, "filing_text": 10,
    }  # fmt: skip


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("update_overlap_days", -1),
        ("news_window_days", 0),
        ("sentiment_window_days", 0),
        ("status_min_price_years", 0),
    ],
)
def test_sync_validation(field: str, value: object) -> None:
    with pytest.raises(ValidationError, match=field):
        SyncConfig(**{field: value})


def test_sync_workers_and_chunks_positive() -> None:
    with pytest.raises(ValidationError, match="sec"):
        SyncWorkers(sec=0)
    with pytest.raises(ValidationError, match="prices"):
        SyncChunks(prices=0)
    with pytest.raises(ValidationError, match="universe"):
        SyncConfig(universe="")
    with pytest.raises(ValidationError, match="state_file"):
        SyncConfig(state_file=Path("/abs/state.json"))


def test_sync_empty_retry_days() -> None:
    assert SyncConfig().empty_retry_days == 30
    with pytest.raises(ValidationError, match="empty_retry_days"):
        SyncConfig(empty_retry_days=-1)


def test_quant_features_defaults() -> None:  # Stage 15 D1
    q = AtlasConfig().quant
    assert q == QuantConfig()
    f = q.features
    assert f == FeaturesConfig()
    assert (f.buffer_sessions, f.sessions_per_year) == (63, 252)
    assert f.snapshot == SnapshotConfig()
    assert f.snapshot.model_dump() == {
        "history_sessions": 252, "min_history": 63, "universe": "sp500", "min_universe": 20
    }  # fmt: skip


@pytest.mark.parametrize(
    ("model", "field", "value"),
    [
        (FeaturesConfig, "buffer_sessions", -1),
        (FeaturesConfig, "sessions_per_year", 0),
        (SnapshotConfig, "history_sessions", 1),
        (SnapshotConfig, "min_history", 0),
        (SnapshotConfig, "min_universe", 0),
        (SnapshotConfig, "universe", ""),
    ],
)
def test_quant_features_validation(model: type, field: str, value: object) -> None:
    with pytest.raises(ValidationError, match=field):
        model(**{field: value})


def test_quant_snapshot_min_history_within_history() -> None:
    with pytest.raises(ValidationError, match="min_history"):
        SnapshotConfig(history_sessions=50, min_history=51)


def test_quant_factors_defaults() -> None:  # Stage 16 D1
    f = AtlasConfig().quant.factors
    assert f == FactorsConfig()
    assert f.model_dump() == {
        "universe": "sp500", "winsor_lower": 0.01, "winsor_upper": 0.99, "min_names": 20,
        "size_neutral": False, "period_tolerance_days": 20, "margin_quarters": 8,
        "min_abs_eps": 0.01, "max_price_age_sessions": 5,
        "share_count_fallback": True, "share_count_fallback_excluded": ("BRK.B",),
        "share_count_fallback_max_ratio": 3.0,
    }  # fmt: skip


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("universe", ""),
        ("winsor_lower", -0.01),
        ("winsor_upper", 1.01),
        ("winsor_lower", float("nan")),
        ("min_names", 1),
        ("period_tolerance_days", 0),
        ("margin_quarters", 1),
        ("min_abs_eps", 0.0),
        ("max_price_age_sessions", 0),
    ],
)
def test_quant_factors_validation(field: str, value: object) -> None:  # Stage 16 D1
    with pytest.raises(ValidationError, match=field):
        FactorsConfig(**{field: value})


def test_quant_factors_winsor_bounds_ordered() -> None:  # Stage 16 D1
    with pytest.raises(ValidationError, match="winsor_lower"):
        FactorsConfig(winsor_lower=0.5, winsor_upper=0.5)


def test_quant_research_defaults() -> None:  # Stage 17 D1
    r = AtlasConfig().quant.research
    assert r == ResearchConfig()
    assert r.model_dump() == {
        "universe": "sp500", "horizons": (1, 5, 21, 63), "frequency": "monthly",
        "n_quantiles": 5, "min_names": 20, "min_group_names": 10,
        "autocorr_lags": (1, 2, 3, 6, 12), "rolling_ic_window": 12, "out_dir": "runs/research",
        "backtest": {
            "rebalance": "monthly",
            "weighting": "equal",
            "cost_bps": 5.0,
            "gross": 2.0,
            "max_missing_return_share": 0.05,
        },
    }  # fmt: skip


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("universe", ""),
        ("horizons", ()),
        ("horizons", (0, 5)),
        ("horizons", (5, 1)),
        ("horizons", (1, 1)),
        ("frequency", "hourly"),
        ("n_quantiles", 1),
        ("min_group_names", 2),
        ("autocorr_lags", ()),
        ("autocorr_lags", (0,)),
        ("autocorr_lags", (2, 1)),
        ("rolling_ic_window", 0),
        ("out_dir", ""),
        ("out_dir", "/abs/path"),
        ("out_dir", "../outside"),
    ],
)
def test_quant_research_validation(field: str, value: object) -> None:  # Stage 17 D1
    with pytest.raises(ValidationError, match=field):
        ResearchConfig(**{field: value})


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("rebalance", "yearly"),
        ("weighting", "cap"),
        ("cost_bps", -1.0),
        ("cost_bps", float("nan")),
        ("gross", 0.0),
        ("gross", float("inf")),
        ("max_missing_return_share", -0.01),
        ("max_missing_return_share", 1.01),
        ("max_missing_return_share", float("nan")),
    ],
)
def test_quant_research_backtest_validation(field: str, value: object) -> None:  # Stage 17 D1
    with pytest.raises(ValidationError, match=field):
        ResearchBacktestConfig(**{field: value})


def test_quant_research_min_names_covers_quantiles() -> None:  # Stage 17 D1
    with pytest.raises(ValidationError, match="min_names"):
        ResearchConfig(n_quantiles=10, min_names=9)
    assert ResearchConfig(n_quantiles=10, min_names=10).min_names == 10


def test_quant_risk_model_defaults() -> None:  # Stage 18 D1
    r = AtlasConfig().quant.risk_model
    assert r == RiskModelConfig()
    assert r.model_dump() == {
        "min_history": 63, "missing": "pairwise", "max_condition": 1.0e5,
        "default_method": "ledoit_wolf", "ewma_lambda": 0.94, "lookback": 252,
        "volatility": {
            "method": "blend", "realised_window": 21, "garch_min_obs": 252,
            "blend_weights": {"ewma": 0.4, "garch": 0.4, "realised": 0.2},
        },
        "factor_model": FactorModelConfig().model_dump(),
    }  # fmt: skip


@pytest.mark.parametrize(
    ("model", "field", "value"),
    [
        (RiskModelConfig, "min_history", 1),
        (RiskModelConfig, "missing", "drop"),
        (RiskModelConfig, "max_condition", 1.0),
        (RiskModelConfig, "max_condition", float("inf")),
        (RiskModelConfig, "default_method", "shrunk"),
        (RiskModelConfig, "ewma_lambda", 0.0),
        (RiskModelConfig, "ewma_lambda", 1.0),
        (VolatilityConfig, "method", "arima"),
        (VolatilityConfig, "realised_window", 1),
        (VolatilityConfig, "garch_min_obs", 29),
        (BlendWeights, "ewma", -0.1),
        (BlendWeights, "garch", float("nan")),
    ],
)
def test_quant_risk_model_validation(model: type[BaseModel], field: str, value: object) -> None:
    # Stage 18 D1
    with pytest.raises(ValidationError, match=field):
        model(**{field: value})


def test_quant_risk_model_blend_weights_sum_to_one() -> None:  # Stage 18 D1
    with pytest.raises(ValidationError, match="sum to 1"):
        BlendWeights(ewma=0.5, garch=0.5, realised=0.5)
    assert BlendWeights(ewma=1.0, garch=0.0, realised=0.0).ewma == 1.0


def test_quant_metrics_defaults() -> None:  # Stage 20 config
    m = AtlasConfig().quant.metrics
    assert m == MetricsConfig()
    assert m.model_dump() == {
        "risk_free_annual": 0.0, "rolling_window": 63, "tail_quantile": 0.05,
        "omega_threshold_annual": 0.0, "var_method": "historical", "var_min_obs": 63,
        "horizon_method": "sqrt", "zero_mean": True, "mc_simulations": 20_000,
        "liquidity_horizons": (1, 3, 5), "adv_min_coverage": 0.9,
        "cornish_fisher_z_max": 4.0,
    }  # fmt: skip


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("risk_free_annual", -0.06),
        ("risk_free_annual", 0.6),
        ("risk_free_annual", float("nan")),
        ("rolling_window", 1),
        ("tail_quantile", 0.0),
        ("tail_quantile", 0.5),
        ("omega_threshold_annual", -1.0),
        ("var_method", "monte_carlo"),
        ("var_min_obs", 9),
        ("horizon_method", "linear"),
        ("mc_simulations", 999),
        ("liquidity_horizons", ()),
        ("liquidity_horizons", (3, 1)),
        ("liquidity_horizons", (0, 1)),
        ("adv_min_coverage", 0.0),
        ("adv_min_coverage", 1.5),
        ("cornish_fisher_z_max", 2.0),
    ],
)
def test_quant_metrics_validation(field: str, value: object) -> None:  # Stage 20 config
    with pytest.raises(ValidationError, match=field):
        MetricsConfig(**{field: value})


# --- Phase 0 checkpoint (Tier 4): one FrozenDict, YAML merge keys ------------------------------


def test_config_mappings_are_the_shared_frozen_dict() -> None:
    cfg = AtlasConfig()
    assert type(cfg.pods) is FrozenDict
    assert type(cfg.data.universes) is FrozenDict
    assert hash(cfg.pods) == hash(AtlasConfig().pods)
    assert not hasattr(atlas.core.config, "_FrozenDict")


def test_yaml_merge_key_explicit_keys_override(tmp_path: Path) -> None:
    path = tmp_path / "x.yaml"
    path.write_text("base: &b {a: 1, b: 2}\nchild:\n  <<: *b\n  b: 3\n")
    assert read_config_file(path) == {"base": {"a": 1, "b": 2}, "child": {"a": 1, "b": 3}}


def test_yaml_merge_key_list_earlier_source_wins(tmp_path: Path) -> None:
    path = tmp_path / "x.yaml"
    path.write_text("x: &x {a: 1}\ny: &y {a: 2, c: 3}\nz:\n  <<: [*x, *y]\n  d: 4\n")
    assert read_config_file(path)["z"] == {"a": 1, "c": 3, "d": 4}


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ("base: &b {a: 1}\nchild:\n  <<: *b\n  a: 2\n  a: 3\n", "a"),
        ("x: &x {a: 1}\ny: &y {c: 3}\nz:\n  <<: *x\n  <<: *y\n", "<<"),
    ],
    ids=["explicit-key-twice", "merge-key-twice"],
)
def test_yaml_merge_keeps_duplicate_check(tmp_path: Path, text: str, key: str) -> None:
    path = tmp_path / "x.yaml"
    path.write_text(text)
    with pytest.raises(ConfigError, match=rf"x\.yaml.*duplicate key '{re.escape(key)}'"):
        read_config_file(path)


def test_yaml_merge_key_in_a_config_file(tmp_path: Path) -> None:
    d = write_config(
        tmp_path,
        {
            "universe.yaml": (
                "etfs: &etfs\n  description: ETFs\n  index: null\n  tickers: [SPY, QQQ]\n"
                "sp500:\n  <<: *etfs\n  description: S&P 500\n  index: SP500\n  tickers: []\n"
            ),
            "pods/macro.yaml": "name: Macro\nrisk_budget: 1.0\nrebalance: daily\nuniverse: etfs\n",
            # The default `macro_etfs` is gone; the macro economist uses `etfs` (Stage 33 A6).
            "fund.yaml": "agents: {macro: {etf_universe: etfs}}\n",
        },
    )
    universes = load_config(config_dir=d).data.universes
    assert (universes["etfs"].index, universes["etfs"].tickers) == (None, ("SPY", "QQQ"))
    assert (universes["sp500"].description, universes["sp500"].index) == ("S&P 500", "SP500")


_GICS = (
    "Communication Services", "Consumer Discretionary", "Consumer Staples", "Energy",
    "Financials", "Health Care", "Industrials", "Information Technology", "Materials",
    "Real Estate", "Utilities",
)  # fmt: skip


def test_quant_factor_model_defaults() -> None:  # Stage 19 D1
    f = AtlasConfig().quant.risk_model.factor_model
    assert f == FactorModelConfig()
    assert f.sectors == _GICS
    assert f.model_dump() == {
        "sectors": _GICS, "factor_half_life": 90, "newey_west_lags": 2, "specific_half_life": 90,
        "min_cross_section": 100, "style_winsor_lower": 0.01, "style_winsor_upper": 0.99,
        "max_missing_styles": 2, "shrinkage_q": 1.0, "specific_floor_vol": 0.002,
        "anchor_months": 1, "max_stale_sessions": 5,
        "etf": {"universe": "macro_etfs", "window": 252, "min_obs": 126, "ridge": 1.0e-2},
    }  # fmt: skip


@pytest.mark.parametrize(
    ("model", "field", "value"),
    [
        (FactorModelConfig, "sectors", ()),
        (FactorModelConfig, "sectors", ("Energy", "Energy")),
        (FactorModelConfig, "factor_half_life", 0),
        (FactorModelConfig, "newey_west_lags", -1),
        (FactorModelConfig, "specific_half_life", 0),
        (FactorModelConfig, "min_cross_section", 9),
        (FactorModelConfig, "style_winsor_lower", -0.1),
        (FactorModelConfig, "style_winsor_upper", 1.1),
        (FactorModelConfig, "max_missing_styles", -1),
        (FactorModelConfig, "shrinkage_q", -1.0),
        (FactorModelConfig, "shrinkage_q", float("nan")),
        (FactorModelConfig, "specific_floor_vol", 0.0),
        (FactorModelConfig, "anchor_months", 0),
        (FactorModelConfig, "anchor_months", 13),
        (FactorModelConfig, "max_stale_sessions", -1),
        (EtfConfig, "window", 29),
        (EtfConfig, "min_obs", 29),
        (EtfConfig, "ridge", -1.0),
    ],
)
def test_quant_factor_model_validation(model: type[BaseModel], field: str, value: object) -> None:
    # Stage 19 D1
    with pytest.raises(ValidationError, match=field):
        model(**{field: value})


def test_quant_factor_model_cross_field_validation() -> None:  # Stage 19 D1
    with pytest.raises(ValidationError, match="style_winsor_lower"):
        FactorModelConfig(style_winsor_lower=0.6, style_winsor_upper=0.5)
    with pytest.raises(ValidationError, match="min_obs"):
        EtfConfig(window=60, min_obs=61)


# --- Stage 24: LLM gateway config ---------------------------------------------------------


def test_llm_defaults() -> None:  # Stage 24 D6
    llm = LLMConfig()
    assert llm.request_timeout_seconds == 120.0
    assert (llm.retry.max_retries, llm.retry.backoff_seconds, llm.retry.max_backoff_seconds) == (
        3,
        1.0,
        30.0,
    )
    assert (llm.thinking.quick, llm.thinking.deep) == ("disabled", "enabled")
    assert llm.budgets.per_run_usd == 25.0
    assert llm.budgets.per_agent_call_max_tokens == 32000
    assert llm.budgets.prompt_overhead_tokens.openai_compatible == 1024
    assert llm.budgets.prompt_overhead_tokens.anthropic == 2048


def test_llm_per_tier_call_limits() -> None:  # Stage 33 D16
    llm = LLMConfig()
    # The quick tier keeps Stage 24's 8000 (the recorded quick-tier answers keep their keys);
    # the deep tier reasons first, and its reasoning counts against the same cap.
    assert (llm.max_output_tokens.quick, llm.max_output_tokens.deep) == (8000, 32000)
    assert llm.deep_request_timeout_seconds == 600.0
    assert (llm.output_tokens_for("quick"), llm.output_tokens_for("deep")) == (8000, 32000)
    assert (llm.timeout_for("quick"), llm.timeout_for("deep")) == (120.0, 600.0)
    with pytest.raises(ValueError, match="tier"):
        llm.output_tokens_for("medium")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="tier"):
        llm.timeout_for("medium")  # type: ignore[arg-type]


def test_llm_model_for_follows_the_provider() -> None:  # Stage 24 D6
    assert LLMConfig().model_for("deep") == "deepseek-v4-pro"
    assert LLMConfig().model_for("quick") == "deepseek-flash"
    claude = LLMConfig(provider="anthropic")
    assert claude.model_for("deep") == "claude-opus-5-5"
    assert claude.model_for("quick") == "claude-haiku-5-5"
    with pytest.raises(ValueError, match="tier"):
        LLMConfig().model_for("medium")  # type: ignore[arg-type]


def test_llm_default_prices_are_the_checked_ones() -> None:  # prices checked 2026-11-09
    prices = LLMConfig().prices
    flash, pro = prices["deepseek-flash"], prices["deepseek-v4-pro"]
    assert (flash.input, flash.cached_input, flash.cache_write, flash.output) == (
        0.15,
        0.003,
        None,
        0.6,
    )
    assert (pro.input, pro.cached_input, pro.output) == (0.66, 0.022, 1.98)
    for price, peak in ((flash, (0.3, 0.006, 1.2)), (pro, (1.32, 0.044, 3.96))):
        assert [(w.start, w.end) for w in price.windows] == [
            (time(1, 0), time(4, 0)),
            (time(6, 0), time(10, 0)),
        ]
        for window in price.windows:
            assert window.days == ("mon", "tue", "wed", "thu", "fri")
            assert (window.input, window.cached_input, window.output) == peak
    opus, haiku = prices["claude-opus-5-5"], prices["claude-haiku-5-5"]
    assert (opus.input, opus.cached_input, opus.cache_write, opus.output) == (4.0, 0.2, 5.0, 20.0)
    assert (haiku.input, haiku.cached_input, haiku.cache_write, haiku.output) == (
        0.1,
        0.01,
        0.125,
        0.5,
    )
    assert opus.windows == haiku.windows == ()


@pytest.mark.parametrize("provider", ["openai_compatible", "anthropic"])
def test_llm_every_tier_model_has_a_price(provider: str) -> None:
    llm = LLMConfig(provider=provider)  # type: ignore[arg-type]
    assert {llm.model_for("deep"), llm.model_for("quick")} <= set(llm.prices)


def test_llm_tier_model_without_a_price_is_rejected() -> None:
    with pytest.raises(ValidationError, match="no price"):
        LLMConfig(tiers=LLMTiers(deep="some-new-model"))


def test_repo_yaml_llm_equals_defaults(repo_root: Path, tmp_path: Path) -> None:
    cfg = load_config("backtest", config_dir=_repo_config_copy(repo_root, tmp_path))
    assert cfg.llm == LLMConfig()


@pytest.mark.parametrize(
    ("overrides", "pattern"),
    [
        ({"llm": {"prices": {"deepseek-flash": {"input": -0.1, "output": 1.0}}}}, "input"),
        (
            {
                "llm": {
                    "prices": {
                        "deepseek-flash": {
                            "input": 0.1,
                            "output": 1.0,
                            "windows": [
                                {
                                    "days": ["mon"],
                                    "start": "04:00",
                                    "end": "01:00",
                                    "input": 0.2,
                                    "output": 2.0,
                                }
                            ],
                        }
                    }
                }
            },
            "start",
        ),
        (
            {
                "llm": {
                    "prices": {
                        "deepseek-flash": {
                            "input": 0.1,
                            "output": 1.0,
                            "windows": [
                                {
                                    "days": ["funday"],
                                    "start": "01:00",
                                    "end": "04:00",
                                    "input": 0.2,
                                    "output": 2.0,
                                }
                            ],
                        }
                    }
                }
            },
            "days",
        ),
        ({"llm": {"retry": {"max_retries": -1}}}, "max_retries"),
        ({"llm": {"retry": {"backoff_seconds": 5.0, "max_backoff_seconds": 1.0}}}, "max_backoff"),
        ({"llm": {"request_timeout_seconds": 0}}, "request_timeout_seconds"),
        ({"llm": {"deep_request_timeout_seconds": 0}}, "deep_request_timeout_seconds"),
        ({"llm": {"max_output_tokens": {"quick": 0}}}, "quick"),
        ({"llm": {"max_output_tokens": {"deep": 40000}}}, "per_agent_call_max_tokens"),
        (
            {"llm": {"budgets": {"per_agent_call_max_tokens": 4000}}},
            "per_agent_call_max_tokens",
        ),
        ({"llm": {"base_url": "ftp://example.com"}}, "base_url"),
        ({"llm": {"thinking": {"quick": "maybe"}}}, "thinking"),
        (
            {"llm": {"budgets": {"prompt_overhead_tokens": {"anthropic": -1}}}},
            "prompt_overhead_tokens",
        ),
    ],
)
def test_llm_validation(tmp_path: Path, overrides: dict[str, object], pattern: str) -> None:
    with pytest.raises(ConfigError, match=pattern):
        load_config(config_dir=write_config(tmp_path, {}), overrides=overrides)


def test_deepseek_key_from_env_and_dotenv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    d = write_config(tmp_path, {})
    (tmp_path / ".env").write_text("DEEPSEEK_API_KEY=from-file\n")
    assert _secret(load_config(config_dir=d).secrets.deepseek_api_key) == "from-file"
    monkeypatch.setenv("DEEPSEEK_API_KEY", "from-env")
    assert _secret(load_config(config_dir=d).secrets.deepseek_api_key) == "from-env"


def test_llm_cache_mode_defaults_to_read_write_and_is_off_when_paper_trading(
    repo_root: Path, tmp_path: Path
) -> None:  # Stage 25
    d = _repo_config_copy(repo_root, tmp_path)
    assert load_config("dev", config_dir=d).llm.cache.mode == "read_write"
    assert load_config("backtest", config_dir=d).llm.cache.mode == "read_write"
    assert load_config("paper", config_dir=d).llm.cache.mode == "off"
    assert AtlasConfig().llm.cache.mode == "read_write"


def test_llm_cache_mode_is_validated() -> None:
    for mode in ("off", "read_write", "replay_only", "record"):
        assert AtlasConfig.model_validate({"llm": {"cache": {"mode": mode}}}).llm.cache.mode == mode
    with pytest.raises(ValidationError):
        AtlasConfig.model_validate({"llm": {"cache": {"mode": "replay"}}})
    with pytest.raises(ValidationError):
        AtlasConfig.model_validate({"llm": {"cache": {"mode": "off", "typo": 1}}})


def test_llm_cache_mode_accepts_an_unquoted_yaml_off(tmp_path: Path) -> None:
    # YAML 1.1 turns a bare `off` into False; the config must still mean "off".
    d = write_config(tmp_path, {"fund.yaml": "llm:\n  cache:\n    mode: off\n"})
    assert load_config("dev", config_dir=d).llm.cache.mode == "off"
    with pytest.raises(ValidationError):  # `on` (True) is not a mode
        AtlasConfig.model_validate({"llm": {"cache": {"mode": True}}})
