"""Research analysts (Phase 4): one agent per discipline, each writing a cited `AnalystReport`
(Stage 29 on; Stage 34's quant analyst explains the deterministic quant models), and the macro
economist's fund-level `MacroOutlook` (Stage 33). Their tools live in
`atlas.agents.tools.<name>_tools`; the report checks they share live in `checks`."""

from atlas.agents.research.fundamental import FundamentalAnalyst, fundamental_registry
from atlas.agents.research.macro import MacroEconomist, MacroOutlookCache, macro_registry
from atlas.agents.research.news import NewsAnalyst, news_registry
from atlas.agents.research.quant import QuantAnalyst, quant_registry
from atlas.agents.research.sentiment import SentimentAnalyst, sentiment_registry
from atlas.agents.research.technical import TechnicalAnalyst, technical_registry

__all__ = [
    "FundamentalAnalyst",
    "MacroEconomist",
    "MacroOutlookCache",
    "NewsAnalyst",
    "QuantAnalyst",
    "SentimentAnalyst",
    "TechnicalAnalyst",
    "fundamental_registry",
    "macro_registry",
    "news_registry",
    "quant_registry",
    "sentiment_registry",
    "technical_registry",
]
