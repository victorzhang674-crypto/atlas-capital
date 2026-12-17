"""Stage 41 Task 1: the Black-Litterman settings (`portfolio.black_litterman`) and the
per-pod `view_basis` (plan D1, R7)."""

from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from atlas.core.config import (
    AtlasConfig,
    BlackLittermanConfig,
    PodConfig,
    PortfolioConfig,
    load_config,
)

REPO_ROOT = Path(__file__).resolve().parents[3]


def test_defaults() -> None:
    cfg = AtlasConfig().portfolio.black_litterman
    assert cfg == BlackLittermanConfig()
    assert AtlasConfig().portfolio == PortfolioConfig()
    assert cfg.prior == "zero_alpha"
    assert cfg.market_sharpe == 0.4
    assert cfg.momentum_ic == 0.01
    assert cfg.momentum_horizon_days == 21
    assert cfg.tau == 0.05
    assert cfg.max_abs_mu == 0.50
    assert cfg.short_horizon_days == 5
    assert cfg.default_trust == 1.0
    assert cfg.max_confidence == 0.95
    assert cfg.min_confidence == 1e-6
    assert cfg.max_proposal_age_sessions == 10
    assert cfg.max_model_age_sessions == 30


def test_the_shipped_files_load_and_equal_the_code_defaults() -> None:
    loaded = load_config("dev", config_dir=REPO_ROOT / "config")
    assert loaded.portfolio.black_litterman == BlackLittermanConfig()
    assert loaded.pods == AtlasConfig().pods


def test_the_shipped_pods_have_the_bases_of_plan_r7() -> None:
    pods = load_config("dev", config_dir=REPO_ROOT / "config").pods
    assert {pod_id: pod.view_basis for pod_id, pod in pods.items()} == {
        "fundamental_ls": "total",
        "systematic": "sector_relative",
        "global_macro": "excess",
        "statarb": "excess",
        "event_driven": "excess",
    }
    assert {pod_id: pod.view_basis for pod_id, pod in AtlasConfig().pods.items()} == {
        pod_id: pod.view_basis for pod_id, pod in pods.items()
    }


def test_a_pod_defaults_to_the_plain_excess_row() -> None:
    pod = PodConfig(name="X", risk_budget=0.1, rebalance="daily", universe="sp500")
    assert pod.view_basis == "excess"


def test_every_key_of_the_black_litterman_block_is_commented_in_fund_yaml() -> None:
    lines = (REPO_ROOT / "config" / "fund.yaml").read_text().splitlines()
    top = lines.index("portfolio:")
    start = next(i for i in range(top, len(lines)) if lines[i].startswith("  black_litterman:"))
    block = []
    for line in lines[start + 1 :]:
        if line and not line.startswith("    "):
            break
        block.append(line)
    keys = [ln for ln in block if ln.strip() and not ln.strip().startswith("#")]
    assert all("#" in ln for ln in keys)
    assert {ln.strip().split(":")[0] for ln in keys} == set(BlackLittermanConfig.model_fields)


@pytest.mark.parametrize(
    "bad",
    [
        {"prior": "guess"},
        {"market_sharpe": 0.0},
        {"market_sharpe": 2.1},
        {"market_sharpe": True},
        {"momentum_ic": 0.11},
        {"momentum_ic": -0.11},
        {"momentum_ic": True},
        {"momentum_horizon_days": 0},
        {"momentum_horizon_days": 253},
        {"momentum_horizon_days": True},
        {"tau": 0.0},
        {"tau": 1.01},
        {"tau": True},
        {"max_abs_mu": 0.0},
        {"max_abs_mu": 5.1},
        {"short_horizon_days": 0},
        {"short_horizon_days": 253},
        {"short_horizon_days": True},
        {"default_trust": -0.1},
        {"default_trust": 10.1},
        {"max_confidence": 0.0},
        {"max_confidence": 1.01},
        {"min_confidence": 0.0},
        {"min_confidence": 0.5},
        {"min_confidence": 0.96, "max_confidence": 0.95},
        {"min_confidence": 0.4, "max_confidence": 0.4},
        {"max_proposal_age_sessions": 0},
        {"max_proposal_age_sessions": 253},
        {"max_model_age_sessions": 0},
        {"max_model_age_sessions": 253},
        {"unknown_key": 1},
    ],
)
def test_bad_settings_are_refused(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        BlackLittermanConfig(**bad)


@pytest.mark.parametrize(
    "good",
    [
        {"prior": "equilibrium"},
        {"momentum_ic": 0.0},
        {"momentum_ic": 0.1},
        {"momentum_ic": -0.1},
        {"market_sharpe": 2.0},
        {"tau": 1.0},
        {"max_confidence": 1.0},
        {"default_trust": 0.0},
        {"default_trust": 10.0},
        {"max_abs_mu": 5.0},
    ],
)
def test_the_bounds_are_inclusive_where_the_plan_says_so(good: dict[str, Any]) -> None:
    BlackLittermanConfig(**good)


def test_a_bad_view_basis_is_refused() -> None:
    with pytest.raises(ValidationError):
        PodConfig(name="X", risk_budget=0.1, rebalance="daily", universe="sp500", view_basis="rel")
    for basis in ("total", "excess", "sector_relative"):
        pod = PodConfig(
            name="X", risk_budget=0.1, rebalance="daily", universe="sp500", view_basis=basis
        )
        assert pod.view_basis == basis


def test_a_config_without_the_systematic_pod_still_loads(tmp_path: Path) -> None:
    # Plan B3: nothing in the Black-Litterman settings names a pod, so a pod set without
    # `systematic` loads (the basis lives on each pod, not in a map keyed by pod id).
    pods = tmp_path / "config" / "pods"
    pods.mkdir(parents=True)
    body = "name: {n}\nrisk_budget: {b}\nrebalance: weekly\nuniverse: sp500\n"
    (pods / "alpha.yaml").write_text(body.format(n="Alpha", b=0.6) + "view_basis: total\n")
    (pods / "beta.yaml").write_text(body.format(n="Beta", b=0.4))
    cfg = load_config("dev", config_dir=tmp_path / "config")
    assert set(cfg.pods) == {"alpha", "beta"}
    assert cfg.pods["alpha"].view_basis == "total"
    assert cfg.pods["beta"].view_basis == "excess"
    assert cfg.portfolio.black_litterman == BlackLittermanConfig()


def test_settings_load_from_an_override() -> None:
    cfg = load_config(
        "dev",
        overrides={
            "portfolio": {"black_litterman": {"prior": "equilibrium", "tau": 0.1}},
            "pods": {"systematic": {"view_basis": "excess"}},
        },
        config_dir=REPO_ROOT / "config",
    )
    assert cfg.portfolio.black_litterman.prior == "equilibrium"
    assert cfg.portfolio.black_litterman.tau == 0.1
    assert cfg.pods["systematic"].view_basis == "excess"


def test_settings_load_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ATLAS__PORTFOLIO__BLACK_LITTERMAN__TAU", "0.2")
    monkeypatch.setenv("ATLAS__PORTFOLIO__BLACK_LITTERMAN__PRIOR", "equilibrium")
    cfg = load_config("dev", config_dir=REPO_ROOT / "config").portfolio.black_litterman
    assert cfg.tau == 0.2
    assert cfg.prior == "equilibrium"
