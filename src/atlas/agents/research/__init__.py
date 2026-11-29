"""Research analysts (Phase 4): one agent per discipline, each writing a cited `AnalystReport`
(Stage 29 on). Their tools live in `atlas.agents.tools.<name>_tools`; the report checks they
share live in `checks`."""

from atlas.agents.research.fundamental import FundamentalAnalyst, fundamental_registry
from atlas.agents.research.news import NewsAnalyst, news_registry
from atlas.agents.research.sentiment import SentimentAnalyst, sentiment_registry
from atlas.agents.research.technical import TechnicalAnalyst, technical_registry

__all__ = [
    "FundamentalAnalyst",
    "NewsAnalyst",
    "SentimentAnalyst",
    "TechnicalAnalyst",
    "fundamental_registry",
    "news_registry",
    "sentiment_registry",
    "technical_registry",
]
