"""Stage 38 Task 3 (plan D2): the pod mandate and the PM settings in `atlas.core.config`;
Stage 39 Task 1 (plan D1): the Systematic and Stat-Arb pod settings and mandates."""

import shutil
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from atlas.core.config import (
    AtlasConfig,
    PodConfig,
    PodMandate,
    PodPMConfig,
    StatArbPodConfig,
    SystematicPodConfig,
    load_config,
)
from atlas.core.errors import ConfigError


def _repo_config(repo_root: Path, tmp_path: Path) -> Path:
    target = tmp_path / "repo" / "config"
    shutil.copytree(repo_root / "config", target)
    return target


def test_mandate_defaults_are_permissive() -> None:
    m = PodMandate()
    assert (m.long_allowed, m.short_allowed) == (True, True)
    assert (m.max_names, m.max_gross) == (50, 2.0)
    assert (m.min_horizon_days, m.max_horizon_days) == (1, 504)


def test_pm_defaults() -> None:
    pm = PodPMConfig()
    assert pm.min_conviction_open == 0.40
    assert pm.max_open_age_days == 5
    assert pm.pair_within_sector is True
    assert pm.default_trust == 1.0
    assert pm.memory_k == 3
    assert pm.rationale_max_chars == 1500


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"long_allowed": False, "short_allowed": False}, "at least one side"),
        ({"max_names": 0}, "max_names"),
        ({"max_names": True}, "max_names"),
        ({"max_gross": 0.0}, "max_gross"),
        ({"max_gross": 4.01}, "max_gross"),
        ({"max_gross": float("nan")}, "max_gross"),
        ({"min_horizon_days": 0}, "min_horizon_days"),
        ({"max_horizon_days": 505}, "max_horizon_days"),
        ({"min_horizon_days": 64, "max_horizon_days": 63}, "min_horizon_days"),
        ({"max_names": 10, "extra": 1}, "extra"),
    ],
)
def test_mandate_bounds(fields: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        PodMandate.model_validate(fields)


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"min_conviction_open": -0.01}, "min_conviction_open"),
        ({"min_conviction_open": 1.01}, "min_conviction_open"),
        ({"min_conviction_open": True}, "min_conviction_open"),
        ({"max_open_age_days": -1}, "max_open_age_days"),
        ({"max_open_age_days": 64}, "max_open_age_days"),
        ({"default_trust": 0.0}, "default_trust"),
        ({"default_trust": 2.01}, "default_trust"),
        ({"memory_k": 21}, "memory_k"),
        ({"rationale_max_chars": 99}, "rationale_max_chars"),
    ],
)
def test_pm_bounds(fields: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        PodPMConfig.model_validate(fields)


def test_edge_values_are_accepted() -> None:
    PodMandate(
        long_allowed=False, max_names=1, max_gross=4.0, min_horizon_days=5, max_horizon_days=5
    )
    PodPMConfig(min_conviction_open=0.0, max_open_age_days=0, default_trust=2.0, memory_k=0)
    PodPMConfig(min_conviction_open=1.0, rationale_max_chars=100)


def test_pod_config_defaults_carry_a_mandate_and_no_pm() -> None:
    pod = PodConfig.model_validate(
        {"name": "X", "risk_budget": 0.1, "rebalance": "daily", "universe": "sp500"}
    )
    assert pod.mandate == PodMandate()
    assert pod.pm is None


def test_code_default_of_the_fundamental_pod_matches_the_plan() -> None:
    pods = AtlasConfig().pods
    fls = pods["fundamental_ls"]
    assert fls.mandate == PodMandate(
        long_allowed=True,
        short_allowed=True,
        max_names=30,
        max_gross=0.60,
        min_horizon_days=21,
        max_horizon_days=126,
    )
    assert fls.pm == PodPMConfig()
    assert fls.systematic is None and fls.statarb is None
    # Stage 39 set the Systematic and Stat-Arb mandates; the macro and event pods keep the
    # permissive default until Stage 40.
    for pod_id in ("global_macro", "event_driven"):
        assert pods[pod_id].mandate == PodMandate()
        assert pods[pod_id].pm is None
        assert pods[pod_id].systematic is None and pods[pod_id].statarb is None


@pytest.mark.parametrize("profile", ["dev", "backtest", "paper"])
def test_shipped_pod_files_load_with_the_code_defaults(
    repo_root: Path, tmp_path: Path, profile: str
) -> None:
    cfg = load_config(profile, config_dir=_repo_config(repo_root, tmp_path))
    assert cfg.pods == AtlasConfig().pods


def test_the_open_threshold_is_read_from_the_yaml(repo_root: Path, tmp_path: Path) -> None:
    d = _repo_config(repo_root, tmp_path)
    path = d / "pods" / "fundamental_ls.yaml"
    text = path.read_text()
    assert "min_conviction_open:" in text
    lines = [
        "  min_conviction_open: 0.65  # test"
        if ln.strip().startswith("min_conviction_open:")
        else ln
        for ln in text.splitlines()
    ]
    path.write_text("\n".join(lines) + "\n")
    cfg = load_config("dev", config_dir=d)
    assert cfg.pods["fundamental_ls"].pm is not None
    assert cfg.pods["fundamental_ls"].pm.min_conviction_open == 0.65


def test_a_profile_may_override_one_mandate_key(repo_root: Path, tmp_path: Path) -> None:
    cfg = load_config(
        "dev",
        overrides={"pods": {"fundamental_ls": {"mandate": {"max_names": 12}}}},
        config_dir=_repo_config(repo_root, tmp_path),
    )
    mandate = cfg.pods["fundamental_ls"].mandate
    assert mandate.max_names == 12
    assert mandate.max_gross == 0.60  # the other keys merge


def test_a_bad_mandate_in_yaml_is_a_config_error(repo_root: Path, tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=r"pods\.fundamental_ls\.mandate"):
        load_config(
            "dev",
            overrides={"pods": {"fundamental_ls": {"mandate": {"max_gross": -1}}}},
            config_dir=_repo_config(repo_root, tmp_path),
        )


# --- Stage 39 (plan D1) ------------------------------------------------------------------------


def test_systematic_defaults() -> None:
    s = SystematicPodConfig()
    assert (s.n_long, s.n_short) == (40, 40)
    assert s.hold_band == 0.5
    assert s.sector_balanced is True


def test_statarb_pod_defaults() -> None:
    s = StatArbPodConfig()
    assert s.pair_gross == 0.0075
    assert s.warmup_months == 10


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"n_long": 0}, "n_long"),
        ({"n_short": 0}, "n_short"),
        ({"n_long": True}, "n_long"),
        ({"n_long": 501}, "n_long"),
        ({"hold_band": -0.1}, "hold_band"),
        ({"hold_band": 2.01}, "hold_band"),
        ({"hold_band": float("nan")}, "hold_band"),
        ({"hold_band": False}, "hold_band"),
        ({"sector_balanced": "maybe"}, "sector_balanced"),
        ({"extra": 1}, "extra"),
    ],
)
def test_systematic_bounds(fields: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        SystematicPodConfig.model_validate(fields)


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"pair_gross": 0.0}, "pair_gross"),
        ({"pair_gross": 1.01}, "pair_gross"),
        ({"pair_gross": True}, "pair_gross"),
        ({"pair_gross": float("inf")}, "pair_gross"),
        ({"warmup_months": 0}, "warmup_months"),
        ({"warmup_months": 37}, "warmup_months"),
        ({"warmup_months": True}, "warmup_months"),
        ({"extra": 1}, "extra"),
    ],
)
def test_statarb_pod_bounds(fields: dict[str, Any], message: str) -> None:
    with pytest.raises(ValidationError, match=message):
        StatArbPodConfig.model_validate(fields)


def test_stage_39_edge_values_are_accepted() -> None:
    SystematicPodConfig(n_long=1, n_short=500, hold_band=0.0, sector_balanced=False)
    SystematicPodConfig(hold_band=2.0)
    StatArbPodConfig(pair_gross=1.0, warmup_months=1)
    StatArbPodConfig(warmup_months=36)


def test_code_default_of_the_quant_pods_matches_the_plan() -> None:
    pods = AtlasConfig().pods
    sysp, stat = pods["systematic"], pods["statarb"]
    # Spec §8: 1-3 months; 0.50 gross = the 25% risk budget x the 200% fund gross limit.
    assert sysp.mandate == PodMandate(
        long_allowed=True,
        short_allowed=True,
        max_names=80,
        max_gross=0.50,
        min_horizon_days=21,
        max_horizon_days=63,
    )
    assert sysp.systematic == SystematicPodConfig()
    assert sysp.statarb is None and sysp.pm is None
    # Spec §8: days-weeks; 0.30 gross = the 15% risk budget x 200%; 80 names = 2 x 40 pairs.
    assert stat.mandate == PodMandate(
        long_allowed=True,
        short_allowed=True,
        max_names=80,
        max_gross=0.30,
        min_horizon_days=1,
        max_horizon_days=63,
    )
    assert stat.statarb == StatArbPodConfig()
    assert stat.systematic is None and stat.pm is None
    assert (sysp.rebalance, stat.rebalance) == ("weekly", "daily")


def test_the_quant_pod_settings_are_read_from_the_yaml(repo_root: Path, tmp_path: Path) -> None:
    d = _repo_config(repo_root, tmp_path)
    for name, key, value in (
        ("systematic", "n_long", "  n_long: 25  # test"),
        ("statarb", "pair_gross", "  pair_gross: 0.005  # test"),
    ):
        path = d / "pods" / f"{name}.yaml"
        text = path.read_text()
        assert f"{key}:" in text
        lines = [value if ln.strip().startswith(f"{key}:") else ln for ln in text.splitlines()]
        path.write_text("\n".join(lines) + "\n")
    cfg = load_config("dev", config_dir=d)
    assert cfg.pods["systematic"].systematic is not None
    assert cfg.pods["systematic"].systematic.n_long == 25
    assert cfg.pods["statarb"].statarb is not None
    assert cfg.pods["statarb"].statarb.pair_gross == 0.005


def test_a_bad_quant_pod_setting_in_yaml_is_a_config_error(repo_root: Path, tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=r"pods\.systematic\.systematic"):
        load_config(
            "dev",
            overrides={"pods": {"systematic": {"systematic": {"hold_band": -1}}}},
            config_dir=_repo_config(repo_root, tmp_path),
        )
