"""Fixtures for the Stage 38 pod tests (helpers live in `pod_world`). The Stage 39 quant pod
tests also use the Stage 22 equity world (`tests/unit/quant/alpha/alpha_world.py`, which needs
the Stage 16 `factor_world`) and the Stage 23 pairs world (`tests/unit/quant/statarb`)."""

import sys
from pathlib import Path

import pytest

_QUANT_TESTS = Path(__file__).resolve().parents[2] / "quant"
for _sub in ("factors", "alpha", "statarb"):
    _path = str(_QUANT_TESTS / _sub)
    if _path not in sys.path:
        sys.path.append(_path)

from pod_world import build_pod_world  # noqa: E402

from atlas.core.storage import Lake  # noqa: E402


@pytest.fixture(scope="module")
def pod_lake(tmp_path_factory: pytest.TempPathFactory) -> Lake:
    """The default pod world (eight S&P 500 names in four sectors, one outsider), built once
    per test module."""
    return build_pod_world(tmp_path_factory.mktemp("pod-world"))
