"""Stage 32 Task 9: the sentiment analyst's prefetch on the main lake (read only).

Run from the worktree root with the worktree's venv:

    uv run python Planning/stages/stage-32-sentiment-analyst/artifacts/real_lake_check.py

For each (symbol, day) case it builds a `DataView` of the main lake with the licensed full
Loughran-McDonald dictionary of the main checkout (read only, never copied), times the first
prefetch and a repeat (the analyst recomputes it in `check_output` and `finalize`), and prints
the baseline, the reading, the justifiers and the computed items' texts, plus the top articles'
headlines. Nothing is written to the lake.
"""

import time
from datetime import date
from pathlib import Path

from atlas.agents.tools.sentiment_tools import baseline, justifiers, prefetch, reading
from atlas.core.config import load_config
from atlas.core.errors import DataError
from atlas.core.storage import Lake
from atlas.data.view import DataView

ROOT = Path(__file__).resolve().parents[4]
MAIN_LAKE = Path.home() / "Projects" / "atlas-capital" / "data"
FULL_LEXICON = MAIN_LAKE / "reference" / "lm_lexicon.csv"

CASES = (
    ("AAPL", date(2024, 5, 1), "the fixture's day, heavily covered"),
    ("VRSN", date(2024, 5, 1), "thinly covered: 9 articles from 2023-12 to the as-of, 2 in 14 days"),
    ("NI", date(2024, 5, 1), "thinly covered: 8 articles since 2023-12, none in the last 14 days"),
    ("AAPL", date(2015, 1, 2), "the news history starts 2015-01-01: one day of articles"),
    ("AAPL", date(2014, 12, 15), "before the news history: no article at all"),
    ("AAPL", date(2020, 3, 16), "a crash day (S&P 500 -12%)"),
)


def config():  # noqa: ANN201
    cfg = load_config("dev", overrides={"data": {"lake_path": str(MAIN_LAKE)}}, config_dir=ROOT / "config")
    sentiment = cfg.data.sentiment.model_copy(update={"lexicon_file": FULL_LEXICON})
    return cfg.model_copy(update={"data": cfg.data.model_copy(update={"sentiment": sentiment})})


def main() -> None:
    cfg = config()
    lake = Lake(MAIN_LAKE)
    for symbol, day, why in CASES:
        print(f"\n===== {symbol} {day} — {why}")
        started = time.monotonic()
        view = DataView(lake, day, cfg)
        try:
            items = prefetch(view, symbol)
        except DataError as exc:
            print(f"prefetch raised DataError: {exc}")
            continue
        first = time.monotonic() - started
        started = time.monotonic()
        again = prefetch(view, symbol)
        second = time.monotonic() - started
        print(f"prefetch: {len(items)} items in {first:.1f} s (view included); repeat {second:.2f} s; "
              f"equal on repeat: {items == again}; blocked: {symbol in view.blocked}")  # fmt: skip
        print(f"baseline: {baseline(view, symbol)}; justifiers: {len(justifiers(items))}")
        try:
            print(f"reading: {reading(view, symbol)}")
        except DataError as exc:
            print(f"reading raised DataError: {exc}")
        late = [e.id for e in items if e.as_of > view.as_of.cutoff]
        print(f"items after the cutoff: {late}")
        for e in items:
            if e.id.startswith("news:"):
                continue
            print(f"[{e.id}] {e.text}")
        for e in [e for e in items if e.id.startswith("news:")][:5]:
            print(f"[{e.id}] {e.as_of:%Y-%m-%d %H:%M}Z {e.text[:160]}")


if __name__ == "__main__":
    main()
