"""Secrets scan for the Phase 4 checkpoint, Tier 3: every value of the main checkout's `.env`
(values never printed) against every file changed or added since `origin/main` (f45e97d) and the
working tree's changes, gzipped cache exports decompressed. Prints counts only."""

import gzip
import subprocess
from datetime import datetime
from pathlib import Path

ENV = Path.home() / "Projects/atlas-capital/.env"
BASE = "f45e97d"
values = {}
for line in ENV.read_text(encoding="utf-8").splitlines():
    if "=" in line and not line.lstrip().startswith("#"):
        key, value = line.split("=", 1)
        value = value.strip().strip("'\"")
        if len(value) >= 8:
            values[key.strip()] = value
names = subprocess.run(
    ["git", "diff", "--name-only", BASE], capture_output=True, text=True, check=True
).stdout.split()
names += subprocess.run(
    ["git", "ls-files", "--others", "--exclude-standard"], capture_output=True, text=True, check=True
).stdout.split()
files = sorted({n for n in names if Path(n).is_file()})
hits = dict.fromkeys(values, 0)
for name in files:
    raw = Path(name).read_bytes()
    if name.endswith(".gz"):
        raw = gzip.decompress(raw)
    text = raw.decode("utf-8", errors="ignore")
    for key, value in values.items():
        if value in text:
            hits[key] += 1
print(f"# secrets scan {datetime.now().astimezone():%Y-%m-%d %H:%M %Z}: the main checkout's .env "
      f"values (never printed) against the files changed since {BASE} and untracked files")
print(f"files scanned: {len(files)} ({sum(n.endswith('.gz') for n in files)} gzipped, decompressed)")
for key, n in hits.items():
    print(f"{key}: {n} files")
print(f"total hits: {sum(hits.values())}")
raise SystemExit(1 if sum(hits.values()) else 0)
