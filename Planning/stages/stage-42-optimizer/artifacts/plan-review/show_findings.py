"""Print chosen findings of the plan v1 review from ``review-v1-journal.jsonl``.

Usage: ``python3 show_findings.py safety:M10 codebase:C13``. Ids are
``reviewer:id``, with reviewers codebase, testability, maths and safety.
"""

import json
import sys
from pathlib import Path
from typing import Any

REVIEWERS = ["codebase", "testability", "maths", "safety"]
JOURNAL = Path(__file__).resolve().parent / "review-v1-journal.jsonl"


def _walk(obj: Any, sets: list[list[dict[str, Any]]]) -> None:
    if isinstance(obj, str) and '"findings"' in obj:
        try:
            obj = json.loads(obj)
        except ValueError:
            return
    if isinstance(obj, dict):
        for key, value in obj.items():
            if key == "findings" and isinstance(value, list):
                sets.append(value)
            else:
                _walk(value, sets)
    elif isinstance(obj, list):
        for value in obj:
            _walk(value, sets)


def main(ids: list[str]) -> None:
    """Print each requested finding as indented JSON."""
    want = set(ids)
    sets: list[list[dict[str, Any]]] = []
    with JOURNAL.open(encoding="utf-8") as journal:
        for line in journal:
            _walk(json.loads(line), sets)
    for reviewer, findings in zip(REVIEWERS, sets, strict=True):
        for finding in findings:
            if f"{reviewer}:{finding.get('id')}" in want:
                print(reviewer, json.dumps(finding, indent=1, ensure_ascii=False))


if __name__ == "__main__":
    main(sys.argv[1:])
