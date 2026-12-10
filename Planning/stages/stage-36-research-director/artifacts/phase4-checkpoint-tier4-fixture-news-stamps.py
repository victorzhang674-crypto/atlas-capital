"""Phase 4 checkpoint, Tier 4: legacy news stamps in the recorded fixture lakes (read-only).

Codex audit A1: before the fix, a first-seen edited Alpaca article was stamped at its
publication time although the vendor's ``updated_at`` was later, and the stored text is the
latest version. Tier 2 item 2 re-timed the *main lake* (``available_at := max(available_at,
updated_at)``); the recorded fixture lakes were cut before that and were left as they are.

This probe answers, for every recorded fixture lake that holds a ``news`` table:

* how many rows carry ``updated_at > available_at`` (legacy stamp);
* how many of them *cross the cutoff*: visible at the recorded cutoff under the legacy stamp
  (``available_at < cutoff``) but not under the re-timed one (``updated_at >= cutoff``), so the
  recorded run could read text that was not yet published in that form;
* for each crossing row, whether it is about the fixture's own ticker, and whether its id
  occurs in any recorded LLM request or answer (``llm_cache.jsonl``) of the same fixture
  folder (for a Stage 36 bundle: the whole bundle, debate and Director included).

Read-only: it writes nothing but its own report on stdout. Run from the repository root:

    uv run python Planning/stages/stage-36-research-director/artifacts/phase4-checkpoint-tier4-fixture-news-stamps.py
"""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pyarrow.parquet as pq

ROOT = Path("tests/fixtures/recorded")


def _fixture_root(lake: Path) -> Path:
    """The top fixture folder (``tests/fixtures/recorded/<name>``) a lake belongs to."""
    return ROOT / lake.relative_to(ROOT).parts[0]


def _cache_text(folder: Path) -> str:
    """Every recorded request and answer under ``folder``, as one string."""
    return "\n".join(p.read_text() for p in sorted(folder.rglob("llm_cache.jsonl")))


def _target(folder: Path) -> str | None:
    """The fixture's ticker, from its folder name (None for the macro fixture)."""
    part = folder.name.split("-")[3].upper()
    return None if part[:1].isdigit() else part


def main() -> None:
    lakes = sorted({p.parents[1] for p in ROOT.rglob("curated/news")})
    totals = {"lakes": 0, "rows": 0, "legacy": 0, "crossing": 0, "in_requests": 0}
    for lake in lakes:
        news_dir = lake / "curated" / "news"
        files = sorted(news_dir.rglob("*.parquet"))
        if not files:
            continue
        slice_meta = json.loads((lake / "slice.json").read_text())
        cutoff = datetime.fromisoformat(slice_meta["cutoff"])
        rows = [r for f in files for r in pq.read_table(f).to_pylist()]
        legacy = [r for r in rows if r["updated_at"] is not None and r["updated_at"] > r["available_at"]]
        crossing = [r for r in legacy if r["available_at"] < cutoff <= r["updated_at"]]
        fixture = _fixture_root(lake)
        cache = _cache_text(fixture)
        target = _target(fixture)
        totals["lakes"] += 1
        totals["rows"] += len(rows)
        totals["legacy"] += len(legacy)
        totals["crossing"] += len(crossing)
        print(f"{lake}  cutoff {cutoff.isoformat()}")
        print(f"  rows {len(rows)}  legacy-stamped {len(legacy)}  crossing the cutoff {len(crossing)}")
        for r in sorted(crossing, key=lambda r: r["available_at"]):
            seen = r["article_id"] in cache
            totals["in_requests"] += int(seen)
            about = target is not None and target in r["symbols"]
            print(
                f"    {r['article_id']}  available {r['available_at'].isoformat()}"
                f"  updated {r['updated_at'].isoformat()}  about {target}: {about}"
                f"  id in a recorded request/answer: {seen}"
            )
    print()
    print(
        f"TOTAL lakes {totals['lakes']}  rows {totals['rows']}  legacy-stamped {totals['legacy']}"
        f"  crossing the cutoff {totals['crossing']}  of which in a recorded request/answer"
        f" {totals['in_requests']}"
    )


if __name__ == "__main__":
    main()
