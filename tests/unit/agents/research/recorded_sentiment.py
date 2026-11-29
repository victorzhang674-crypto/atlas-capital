"""The recorded live run of the sentiment analyst (Stage 32): AAPL as of 2024-05-01.

The fixture folder holds `lake/` (the slice the run read, built by the stage's
`artifacts/record_fixture.py`: AAPL's news since 2023-11-01 with their stored lexicon scores,
AAPL and SPY prices since 2023-01-01), `llm_cache.jsonl` (`atlas llm cache export`),
`expected_report.json` and `run.json`. `replay_lake` (Stage 29's helper) copies the slice and
loads the cache. The licensed Loughran-McDonald dictionary is never committed: `replay_lexicon`
builds the committed test excerpt's lexicon, and the slice's stored `news_sentiment` scores
override its score for every article, so the evidence equals the main lake's (the recording's
`compare` step).
"""

from datetime import date
from pathlib import Path

import pandas as pd
from recorded import REPO_ROOT

from atlas.data.sentiment import Lexicon, build_lm_lexicon, load_lexicon

FIXTURE = REPO_ROOT / "tests" / "fixtures" / "recorded" / "stage-32-sentiment-aapl-2024-05-01"
SYMBOL = "AAPL"
AS_OF = date(2024, 5, 1)
SAMPLE = REPO_ROOT / "tests" / "fixtures" / "sentiment" / "lm_master_sample.csv"


def replay_lexicon(folder: Path) -> Lexicon:
    """The lexicon of the committed excerpt, written under `folder`."""
    path = folder / "lm_lexicon_sample.csv"
    build_lm_lexicon(pd.read_csv(SAMPLE)).to_csv(path, index=False)
    return load_lexicon(path)
