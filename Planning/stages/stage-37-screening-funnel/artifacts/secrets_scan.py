"""Stage 37 secrets scan: look for the values of the main checkout's `.env` in everything the
stage adds or changes (`git diff <base>` of the working tree, untracked files included) and in
this stage folder. Prints only key names and counts, never a value.

usage: python secrets_scan.py <base-commit>   (run from the worktree root)
"""

import subprocess
import sys
from pathlib import Path

ENV = Path.home() / "Projects" / "atlas-capital" / ".env"
STAGE = Path("Planning/stages/stage-37-screening-funnel")


def env_values() -> dict[str, str]:
    values: dict[str, str] = {}
    for line in ENV.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip().strip("'\"")
        if len(value) >= 8:  # shorter values (flags, empty keys) would match by chance
            values[key.strip()] = value
    return values


def main(base: str) -> int:
    values = env_values()
    diff = subprocess.run(
        ["git", "diff", base, "--", "."], capture_output=True, text=True, check=True
    ).stdout
    untracked = subprocess.run(
        ["git", "ls-files", "--others", "--exclude-standard"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.split()
    texts = {"diff": diff}
    for name in untracked:
        texts[name] = Path(name).read_text(errors="replace")
    for path in sorted(STAGE.rglob("*")):
        if path.is_file():
            texts[str(path)] = path.read_text(errors="replace")
    hits = 0
    for key, value in sorted(values.items()):
        found = [where for where, text in texts.items() if value in text]
        hits += len(found)
        print(f"{key}: {'FOUND in ' + ', '.join(found) if found else 'not found'}")
    print(f"scanned: git diff {base} ({len(diff.splitlines())} lines), "
          f"{len(untracked)} untracked files, {len(texts) - 1 - len(untracked)} stage files; "
          f"{len(values)} keys")
    print(f"hits: {hits}")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
