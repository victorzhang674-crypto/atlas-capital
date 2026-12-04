"""Fixtures for the Stage 36 thesis tests: the Stage 29 world (prices with a CCC split,
fundamentals, a dirty copy with later rows) and the Stage 31 world (company and macro events,
a dirty copy), both from the research-agent test helpers."""

import sys
from pathlib import Path

import pytest

for _folder in ("research", "debate"):
    _path = Path(__file__).resolve().parents[1] / _folder
    if str(_path) not in sys.path:
        sys.path.append(str(_path))

from fundamental_world import FundamentalWorld, build_fundamental_world  # noqa: E402
from news_world import NewsWorld, build_news_world  # noqa: E402


@pytest.fixture(scope="module")
def fworld(tmp_path_factory: pytest.TempPathFactory) -> FundamentalWorld:
    """The Stage 29 world (clean and dirty lakes), built once per test module."""
    return build_fundamental_world(tmp_path_factory.mktemp("thesis-fundamental-world"))


@pytest.fixture(scope="module")
def nworld(tmp_path_factory: pytest.TempPathFactory) -> NewsWorld:
    """The Stage 31 world (clean and dirty lakes), built once per test module."""
    return build_news_world(tmp_path_factory.mktemp("thesis-news-world"))
