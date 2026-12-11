"""Stage 38 task 2: each pod's mandate and the thesis-driven open rules (plan D1, D2)."""

import os
from pathlib import Path

import pytest

from atlas.core.config import AtlasConfig, OpenRules, PodMandate, load_config
from atlas.core.errors import ConfigError

SECRET_VARS = {"FRED_API_KEY", "DEEPSEEK_API_KEY", "ALPACA_API_KEY", "ALPACA_SECRET_KEY"}


@pytest.fixture(autouse=True)
def _isolated_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name in list(os.environ):
        if name.upper().startswith("ATLAS__") or name.upper() in SECRET_VARS:
            monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)


def _write(root: Path, files: dict[str, str]) -> Path:
    config_dir = root / "config"
    for rel, text in files.items():
        path = config_dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    config_dir.mkdir(parents=True, exist_ok=True)
    return config_dir


def test_default_mandate_horizons_follow_spec_section_8() -> None:
    horizons = {k: (p.mandate.min_horizon_days, p.mandate.max_horizon_days)
                for k, p in AtlasConfig().pods.items()}  # fmt: skip
    assert horizons == {
        "fundamental_ls": (21, 126),  # 1-6 months
        "systematic": (21, 63),  # 1-3 months
        "statarb": (1, 21),  # days-weeks
        "global_macro": (5, 126),  # weeks-months
        "event_driven": (1, 10),  # days
    }


def test_every_default_pod_allows_both_sides_within_the_fund_gross() -> None:
    cfg = AtlasConfig()
    for pod in cfg.pods.values():
        assert pod.mandate.long_allowed and pod.mandate.short_allowed
        assert 0 < pod.mandate.max_gross <= cfg.limits.max_gross
        assert pod.mandate.max_names >= 1


def test_only_the_fundamental_pod_has_open_rules_so_far() -> None:
    pods = AtlasConfig().pods
    rules = pods["fundamental_ls"].open_rules
    assert isinstance(rules, OpenRules)
    assert 0 < rules.min_conviction <= 1
    assert rules.pair_within_sector is True
    assert rules.agent_trust == 1.0
    assert all(p.open_rules is None for k, p in pods.items() if k != "fundamental_ls")


def test_a_pod_file_without_a_mandate_gets_the_default_mandate(tmp_path: Path) -> None:
    pod = "name: {n}\nrisk_budget: {b}\nrebalance: weekly\nuniverse: sp500\n"
    d = _write(tmp_path, {"pods/a.yaml": pod.format(n="A", b=0.5),
                          "pods/b.yaml": pod.format(n="B", b=0.5)})  # fmt: skip
    cfg = load_config("dev", config_dir=d)
    assert cfg.pods["a"].mandate == PodMandate()
    assert cfg.pods["a"].open_rules is None


def test_a_profile_overrides_one_mandate_key(tmp_path: Path) -> None:
    d = _write(
        tmp_path,
        {"profiles/dev.yaml": "pods: {fundamental_ls: {mandate: {short_allowed: false}}}\n"},
    )
    cfg = load_config("dev", config_dir=d)
    mandate = cfg.pods["fundamental_ls"].mandate
    assert mandate.short_allowed is False
    assert mandate.max_horizon_days == AtlasConfig().pods["fundamental_ls"].mandate.max_horizon_days


@pytest.mark.parametrize(
    ("override", "match"),
    [
        ({"long_allowed": False, "short_allowed": False}, r"at least one side"),
        ({"max_names": 0}, r"mandate\.max_names"),
        ({"max_gross": 0}, r"mandate\.max_gross"),
        ({"min_horizon_days": 0}, r"mandate\.min_horizon_days"),
        ({"min_horizon_days": 30, "max_horizon_days": 20}, r"min_horizon_days .* max_horizon_days"),
        ({"max_gross": 6}, r"mandate\.max_gross"),
    ],
)
def test_invalid_mandates_are_refused(tmp_path: Path, override: dict, match: str) -> None:
    d = _write(tmp_path, {})
    with pytest.raises(ConfigError, match=match):
        load_config(
            "dev", config_dir=d, overrides={"pods": {"fundamental_ls": {"mandate": override}}}
        )


@pytest.mark.parametrize(
    ("override", "match"),
    [
        ({"min_conviction": 1.2}, r"open_rules\.min_conviction"),
        ({"min_conviction": -0.1}, r"open_rules\.min_conviction"),
        ({"agent_trust": 1.5}, r"open_rules\.agent_trust"),
        ({"min_conviction": True}, r"open_rules\.min_conviction"),
        ({"surprise": 1}, r"open_rules\.surprise"),
    ],
)
def test_invalid_open_rules_are_refused(tmp_path: Path, override: dict, match: str) -> None:
    d = _write(tmp_path, {})
    with pytest.raises(ConfigError, match=match):
        load_config(
            "dev", config_dir=d, overrides={"pods": {"fundamental_ls": {"open_rules": override}}}
        )


def test_fundamental_open_threshold_is_the_calibrated_value() -> None:
    # Stage 38 task 1: median non-FLAT conviction of the pre-registered 2026-11-24 sample
    # (10 non-FLAT of 18 theses), rounded up to 0.05 -> 0.40; replaces the brief's 0.55.
    rules = AtlasConfig().pods["fundamental_ls"].open_rules
    assert rules is not None and rules.min_conviction == 0.40
