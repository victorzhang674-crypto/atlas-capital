"""Numeric sentiment sources (Stage 12).

`lexicon` holds the Loughran-McDonald word lists (`download_lm_lexicon`, `load_lexicon`), text
scoring (`score_text`, `score_articles`) and the `news_sentiment` table (registered on import);
`aggregate` the decayed per-symbol score and its daily series (`Sentiment(lake).at(...)`);
`social` the optional StockTwits / Reddit providers (off unless enabled) and their `Evidence`.
"""

from atlas.data.sentiment.aggregate import (
    DETAIL_SCORE_COLUMNS,
    Sentiment,
    SentimentAggregate,
    decay_weights,
    decayed_sentiment,
)
from atlas.data.sentiment.lexicon import (
    CATEGORIES,
    NEGATIONS,
    NEWS_SENTIMENT,
    SCORE_COLUMNS,
    Lexicon,
    TextSentiment,
    build_lm_lexicon,
    download_lm_lexicon,
    ingest_news_sentiment,
    load_lexicon,
    score_articles,
    score_text,
    tokenize,
)
from atlas.data.sentiment.social import (
    POST_COLUMNS,
    SOCIAL_POSTS,
    RedditProvider,
    Social,
    SocialIngestReport,
    SocialProvider,
    StockTwitsProvider,
    build_social_providers,
    ingest_social_posts,
    social_evidence,
)

__all__ = [
    "CATEGORIES",
    "DETAIL_SCORE_COLUMNS",
    "NEGATIONS",
    "NEWS_SENTIMENT",
    "POST_COLUMNS",
    "SCORE_COLUMNS",
    "SOCIAL_POSTS",
    "Lexicon",
    "RedditProvider",
    "Sentiment",
    "SentimentAggregate",
    "Social",
    "SocialIngestReport",
    "SocialProvider",
    "StockTwitsProvider",
    "TextSentiment",
    "build_lm_lexicon",
    "build_social_providers",
    "decay_weights",
    "decayed_sentiment",
    "download_lm_lexicon",
    "ingest_news_sentiment",
    "ingest_social_posts",
    "load_lexicon",
    "score_articles",
    "score_text",
    "social_evidence",
    "tokenize",
]
