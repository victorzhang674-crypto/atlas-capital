"""Phase 4 checkpoint 2026-12-07, Tier 2 item 2: re-time the legacy news rows on a scratch copy of
the main lake's `news` and `news_sentiment` tables, and compare before and after.

    uv run python <this file> <scratch lake root> <lexicon csv>

Checks (each prints PASS/FAIL; exit 1 on any FAIL): row counts per table and per year unchanged;
keys unique; every column but `available_at` unchanged; new `available_at` = max(old, `updated_at`);
moved rows = the probe's 414,609; every moved score lands on its news row; a second run moves
nothing; read back through `DataView` for sampled moved articles (hidden between the old and new
stamp, visible after, with the stored score).
"""

import sys
import time
from datetime import timedelta
from pathlib import Path

import pandas as pd

from atlas.core.pit import AsOf
from atlas.core.storage import Lake
from atlas.data.news import NEWS
from atlas.data.news.retime import retime_lake
from atlas.data.sentiment.lexicon import NEWS_SENTIMENT, Lexicon, load_lexicon
from atlas.data.view import DataView

EXPECTED_MOVED = 414_609  # the read-only probe of 2026-12-07 (report finding 2)
KEY = ["article_id", "published_at", "available_at"]
failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"{'PASS' if ok else 'FAIL'}  {name}{'  ' + detail if detail else ''}")
    if not ok:
        failures.append(name)


def at(cutoff: pd.Timestamp) -> AsOf:
    """An as-of at `cutoff`, on its New York trading-calendar day."""
    return AsOf(day=cutoff.tz_convert("America/New_York").date(), cutoff=cutoff.to_pydatetime())


def per_year(frame: pd.DataFrame) -> dict[int, int]:
    return {int(k): int(v) for k, v in frame["published_at"].dt.year.value_counts().items()}


def main(root: Path, lexicon: Lexicon) -> int:
    lake = Lake(root)
    news0 = lake.read_table(NEWS.name)
    sent0 = lake.read_table(NEWS_SENTIMENT.name)
    print(f"before: news {len(news0):,} rows, news_sentiment {len(sent0):,} rows")
    started = time.perf_counter()
    report = retime_lake(lake)
    print(f"retime_lake: {report} in {time.perf_counter() - started:.1f} s")
    news1 = lake.read_table(NEWS.name)
    sent1 = lake.read_table(NEWS_SENTIMENT.name)

    check("news row count", len(news1) == len(news0), f"{len(news0):,} -> {len(news1):,}")
    check("sentiment row count", len(sent1) == len(sent0), f"{len(sent0):,} -> {len(sent1):,}")
    check("news rows per year", per_year(news1) == per_year(news0), str(per_year(news1)))
    check("sentiment rows per year", per_year(sent1) == per_year(sent0), str(per_year(sent1)))
    check("news keys unique", not news1.duplicated(subset=KEY).any())
    check("sentiment keys unique", not sent1.duplicated(subset=KEY).any())
    check("news moved = probe", report.news_retimed == EXPECTED_MOVED, f"{report.news_retimed:,}")
    check("sentiment unmatched", report.sentiment_unmatched == 0, f"{report.sentiment_unmatched}")

    # Row by row: pair old and new rows by (article_id, published_at, content_hash, symbols).
    pair = ["article_id", "published_at", "content_hash"]
    a = news0.assign(_sym=news0["symbols"].map(tuple)).sort_values([*pair, "available_at"])
    b = news1.assign(_sym=news1["symbols"].map(tuple)).sort_values([*pair, "available_at"])
    a = a.reset_index(drop=True)
    b = b.reset_index(drop=True)
    others = [c for c in a.columns if c not in ("available_at", "symbols")]
    same = all(a[c].equals(b[c]) for c in others)
    check("news: every other column unchanged", same)
    expected = a["available_at"].where(
        ~(a["updated_at"].notna() & (a["updated_at"] > a["available_at"])), a["updated_at"]
    )
    check("news: new stamp = max(old, updated_at)", expected.equals(b["available_at"]))
    shift = b["available_at"] - a["available_at"]
    moved = shift > pd.Timedelta(0)
    print(
        f"moved rows {int(moved.sum()):,}: > 1 min {int((shift > timedelta(minutes=1)).sum()):,}, "
        f"> 1 h {int((shift > timedelta(hours=1)).sum()):,}, "
        f"> 1 day {int((shift > timedelta(days=1)).sum()):,}, "
        f"max {shift.max()}"
    )
    print("moved rows per year:", per_year(a.loc[moved]))

    s0 = sent0.sort_values(KEY).reset_index(drop=True)
    joined = sent1.merge(news1[KEY], on=KEY, how="left", indicator=True)
    check("every score sits on a news row", bool((joined["_merge"] == "both").all()))
    scols = [c for c in sent0.columns if c != "available_at"]
    s1 = sent1.sort_values(["article_id", "published_at", "score", "available_at"])
    s0b = s0.sort_values(["article_id", "published_at", "score", "available_at"])
    check(
        "sentiment: every other column unchanged",
        all(s0b[c].reset_index(drop=True).equals(s1[c].reset_index(drop=True)) for c in scols),
    )
    check("sentiment moved", report.sentiment_retimed > 0, f"{report.sentiment_retimed:,}")

    again = retime_lake(lake)
    check(
        "second run moves nothing",
        again.news_retimed == 0 and again.sentiment_retimed == 0,
        str(again),
    )

    # Read back: moved by more than an hour, tagged, sampled deterministically.
    big = a.loc[shift > timedelta(hours=2)].assign(
        new_at=b.loc[shift > timedelta(hours=2), "available_at"]
    )
    big = big[big["symbols"].map(len) > 0]
    sample = big.sort_values("article_id").iloc[:: max(1, len(big) // 6)].head(6)
    for row in sample.itertuples():
        sym = row.symbols[0]
        mid = row.available_at + (row.new_at - row.available_at) / 2
        after = row.new_at + timedelta(minutes=1)
        ok = True
        seen = {}
        for label, cutoff in (
            ("old", row.available_at + timedelta(seconds=1)),
            ("mid", mid),
            ("after", after),
        ):
            point = at(cutoff)
            ids = {e.id for e in DataView(lake, point, lexicon=lexicon).news(sym, 3, 500)}
            seen[label] = f"news:{row.article_id}" in ids
        detail = DataView(lake, at(after), lexicon=lexicon).sentiment_detail(sym)
        found = detail[detail["article_id"] == row.article_id]
        stored = sent0[(sent0["article_id"] == row.article_id)]
        score_ok = found.empty or bool(found["score"].iloc[0] in set(stored["score"]))
        ok = (not seen["old"]) and (not seen["mid"]) and seen["after"] and score_ok
        check(
            f"view {row.article_id} {sym}",
            ok,
            f"old {row.available_at:%Y-%m-%d %H:%M} new {row.new_at:%Y-%m-%d %H:%M}: "
            f"seen at old+1s {seen['old']}, mid {seen['mid']}, after {seen['after']}; "
            f"in sentiment detail {not found.empty}, stored score {score_ok}",
        )
    print(f"\n{len(failures)} failure(s)" + (f": {failures}" if failures else ""))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), load_lexicon(Path(sys.argv[2]))))
