"""Fixtures for the research-agent tests: the Stage 29 world (`fundamental_world`), the
Stage 30 world (`technical_world`), the Stage 31 world (`news_world`), the Stage 32 world
(`sentiment_world`) and the Stage 33 world (`macro_world`)."""

from pathlib import Path

import pytest
from fundamental_world import FundamentalWorld, build_fundamental_world
from macro_world import MacroWorld, build_macro_world
from news_world import NewsWorld, build_news_world
from quant_world import QuantWorld, build_quant_world
from sentiment_world import SentimentWorld, build_sentiment_world
from technical_world import TechnicalWorld, build_technical_world


@pytest.fixture(scope="module")
def fworld(tmp_path_factory: pytest.TempPathFactory) -> FundamentalWorld:
    """The Stage 29 world (clean and dirty lakes), built once per test module."""
    root: Path = tmp_path_factory.mktemp("fundamental-world")
    return build_fundamental_world(root)


@pytest.fixture(scope="module")
def tworld(tmp_path_factory: pytest.TempPathFactory) -> TechnicalWorld:
    """The Stage 30 world (clean and dirty lakes), built once per test module."""
    return build_technical_world(tmp_path_factory.mktemp("technical-world"))


@pytest.fixture(scope="module")
def nworld(tmp_path_factory: pytest.TempPathFactory) -> NewsWorld:
    """The Stage 31 world (clean and dirty lakes), built once per test module."""
    return build_news_world(tmp_path_factory.mktemp("news-world"))


@pytest.fixture(scope="module")
def sworld(tmp_path_factory: pytest.TempPathFactory) -> SentimentWorld:
    """The Stage 32 world (clean and dirty lakes, the excerpt lexicon), built once per module."""
    return build_sentiment_world(tmp_path_factory.mktemp("sentiment-world"))


@pytest.fixture(scope="module")
def mworld(tmp_path_factory: pytest.TempPathFactory) -> MacroWorld:
    """The Stage 33 world (clean and dirty lakes), built once per test module."""
    return build_macro_world(tmp_path_factory.mktemp("macro-world"))


@pytest.fixture(scope="module")
def qworld(tmp_path_factory: pytest.TempPathFactory) -> QuantWorld:
    """The Stage 34 world (clean and dirty lakes), built once per test module."""
    return build_quant_world(tmp_path_factory.mktemp("quant-world"))
