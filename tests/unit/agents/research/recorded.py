"""The recorded live run of the fundamental analyst (Stage 29): AAPL as of 2024-05-01.

The fixture folder holds `lake/` (the slice the run read, `atlas data slice`), `llm_cache.jsonl`
(`atlas llm cache export`), `expected_report.json` and `run.json` (what the run recorded:
status, calls, tokens, cost). `replay_lake` copies the slice into a scratch folder and
loads the cache (the code is `atlas.orchestration.replay`'s, which the Stage 36 CLI needs), so
a test needs no lake, no key and no provider.
"""

import json
from datetime import date
from pathlib import Path
from typing import Any

from atlas.core.storage import Lake
from atlas.orchestration.replay import replay_config
from atlas.orchestration.replay import replay_lake as _replay_lake

REPO_ROOT = Path(__file__).resolve().parents[4]
FIXTURE = REPO_ROOT / "tests" / "fixtures" / "recorded" / "stage-29-fundamental-aapl-2024-05-01"
SYMBOL = "AAPL"
AS_OF = date(2024, 5, 1)

__all__ = [
    "AS_OF",
    "FIXTURE",
    "REPO_ROOT",
    "SYMBOL",
    "recorded_run",
    "replay_config",
    "replay_lake",
]


def replay_lake(root: Path, fixture: Path = FIXTURE) -> Lake:
    """A writable copy of `fixture`'s lake under `root`, with the recorded cache loaded."""
    return _replay_lake(root, fixture)


def recorded_run(fixture: Path = FIXTURE) -> dict[str, Any]:
    """`run.json`: what the live run recorded."""
    return dict(json.loads((fixture / "run.json").read_text(encoding="utf-8")))
