"""Fixtures for the Stage 38 pod tests (helpers live in `pod_world`)."""

import pytest
from pod_world import build_pod_world

from atlas.core.storage import Lake


@pytest.fixture(scope="module")
def pod_lake(tmp_path_factory: pytest.TempPathFactory) -> Lake:
    """The default pod world (eight S&P 500 names in four sectors, one outsider), built once
    per test module."""
    return build_pod_world(tmp_path_factory.mktemp("pod-world"))
