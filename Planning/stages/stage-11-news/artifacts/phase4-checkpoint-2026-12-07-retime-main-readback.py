"""Phase 4 checkpoint 2026-12-07, Tier 2 item 2: read-only check of the main lake after the swap.

    uv run python <this file> <main lake> <lexicon csv>

Nothing is written: `retime_news` is pure. Prints PASS/FAIL; exit 1 on any FAIL.
"""

import sys
from pathlib import Path

import pandas as pd

from atlas.core.pit import AsOf
from atlas.core.storage import Lake
from atlas.data.news import NEWS
from atlas.data.news.retime import retime_news
from atlas.data.sentiment.lexicon import NEWS_SENTIMENT, load_lexicon
from atlas.data.view import DataView

KEY = ["article_id", "published_at", "available_at"]
SAMPLES = [  # (article_id, symbol, old stamp, new stamp) from the scratch run
    ("alpaca-10869698", "C", "2017-12-04T23:07Z", "2017-12-05T14:31Z"),
    ("alpaca-36029849", "AAPL", "2023-11-30T18:47Z", "2023-12-05T17:00Z"),
    ("alpaca-5641025", "AAPL", "2015-07-01T11:25Z", "2015-07-01T13:39Z"),
]


def at(cutoff: pd.Timestamp) -> AsOf:
    return AsOf(day=cutoff.tz_convert("America/New_York").date(), cutoff=cutoff.to_pydatetime())


def main(root: Path, lexicon_path: Path) -> int:
    lake = Lake(root)
    lexicon = load_lexicon(lexicon_path)
    news = lake.read_table(NEWS.name)
    scores = lake.read_table(NEWS_SENTIMENT.name)
    _, mapping = retime_news(news)
    late = news["updated_at"].notna() & (news["updated_at"] > news["available_at"])
    joined = scores.merge(news[KEY], on=KEY, how="left", indicator=True)
    checks = {
        f"news rows {len(news):,}": len(news) == 853_433,
        f"sentiment rows {len(scores):,}": len(scores) == 853_433,
        f"rows stamped before their update: {int(late.sum())}": int(late.sum()) == 0,
        f"rows a re-time would move: {len(mapping)}": mapping.empty,
        "every score sits on a news row": bool((joined["_merge"] == "both").all()),
    }
    for aid, sym, old, new in SAMPLES:
        o, n = pd.Timestamp(old), pd.Timestamp(new)
        mid = o + (n - o) / 2
        seen = [
            f"news:{aid}"
            in {e.id for e in DataView(lake, at(c), lexicon=lexicon).news(sym, 6, 500)}
            for c in (mid, n + pd.Timedelta(minutes=1))
        ]
        checks[f"view {aid} {sym}: seen mid {seen[0]}, after update {seen[1]}"] = seen == [
            False,
            True,
        ]
    for name, ok in checks.items():
        print(f"{'PASS' if ok else 'FAIL'}  {name}")
    failed = [n for n, ok in checks.items() if not ok]
    print(f"\n{len(failed)} failure(s)")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2])))
