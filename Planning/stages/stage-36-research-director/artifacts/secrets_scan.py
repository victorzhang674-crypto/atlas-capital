"""Stage 36 secrets scan: the main checkout's .env values (never printed) searched as bytes in
every file under Planning/ tests/ src/ docs/ config/ of the worktree, tracked .env / .duckdb /
data/ paths counted, and auth-header patterns in the Stage 36 recorded bundle.
usage: python secrets_scan.py OUTFILE (run from the worktree root)."""

import re
import subprocess
import sys
from datetime import date
from pathlib import Path

ENV = Path.home() / "Projects/atlas-capital/.env"
values = []
for line in ENV.read_text().splitlines():
    if "=" in line and not line.lstrip().startswith("#"):
        value = line.split("=", 1)[1].strip().strip("'\"")
        if len(value) >= 8:
            values.append(value.encode())
files = [p for root in ("Planning", "tests", "src", "docs", "config") for p in Path(root).rglob("*")]
files = [p for p in files if p.is_file()]
hits = [p for p in files if any(v in p.read_bytes() for v in values)]
tracked = subprocess.run(["git", "ls-files"], capture_output=True, text=True, check=True).stdout
bad = [t for t in tracked.splitlines() if t.endswith((".env", ".duckdb")) or t.startswith("data/")]
auth = re.compile(rb"(?i)(authorization|bearer |api[_-]?key\"?\s*[:=]\s*\"?sk-)")
bundle = Path("tests/fixtures/recorded/stage-36-research-aapl-2024-05-01")
auth_hits = [p for p in bundle.rglob("*") if p.is_file() and auth.search(p.read_bytes())]
lines = [
    f"secrets scan {date.today()} (Stage 36): {len(values)} .env values of the main checkout "
    f"(never printed) searched as bytes in {len(files)} files under Planning/ tests/ src/ docs/ config/",
    f"files containing a value: {len(hits)} {[str(p) for p in hits]}",
    f"tracked .env / .duckdb / data/ paths: {len(bad)} {bad}",
    f"auth-pattern hits in the Stage 36 bundle: {len(auth_hits)} {[str(p) for p in auth_hits]}",
]
Path(sys.argv[1]).write_text("\n".join(lines) + "\n")
print("\n".join(lines))
