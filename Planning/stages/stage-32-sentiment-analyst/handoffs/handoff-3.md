# Hand-off 3 — Stage 32 Sentiment analyst agent — 2026-11-29

- **Original request (owner's words):** "Please plan, execute and audit stage 32." **New request (2026-11-29, after part 3 stopped):** "please re-audit the entire stage."
- **Stage / status:** 32 — Sentiment analyst agent — IN PROGRESS (parts 1–3 committed; part 4 continues)
- **Branch / worktree / last commit:** `claude/stage-32-planning-audit-02f852` · `/Users/zzjsmacbookair/Projects/atlas-capital/.claude/worktrees/stage-32-planning-audit-02f852` · the `stage-32 (part 3): …` commit that adds this file (check `git log -1`; part 2 `2742bbd`, CI success; part 1 `65a5620`)
- **Why the hand-off:** the part 3 chat stopped on the account's 5-hour usage limit with its work uncommitted; the part 2 chat that started it was compacted (Rule 7.7), so it only took the safe boundary and wrote this file.

## Done so far (with evidence; details in `worklog.md`)
- Parts 1–2: gate, plan D1–D9, Tasks 1–8 (handoff-1.md, handoff-2.md).
- Part 3 (worklog "part 3"): Rule 7.6 checks ok, CI on `2742bbd` success; Task 9 docs (`docs/agents.md` "The sentiment analyst", `docs/data-limitations.md` items 8–10+) and the read-only real-lake check (`artifacts/real_lake_check.py` → `real-lake-check.txt`, 6 cases); audit findings A1 (price item named a bar that does not exist before the first bar; fixed test-first), A2 (tool description hard-coded "90 sessions"; fixed test-first), A3 (the shared grounding repair message does not name the number at fault: proposed for the Backlog, not fixed); fixture re-recorded after A2 (compare 17/17 equal, live `ok`, USD 0.0020); live test re-run and two probes (USD 0.0064 in all that day); draft `artifacts/audit-report.md` (sections brief, PIT, fail-safe, units, findings, coverage and mutation, residual risk — the last parts unfinished).
- Safe boundary (this commit): ruff clean, format clean after `ruff format docs/agents.md` (a comment indent), mypy clean, 1587 passed in the changed areas.

## Current position
Task 10, after the audit fixes A1–A2. Not done: coverage, mutation (only `artifacts/mutation/mutmut-setup.cfg` exists), the whole-suite runs, the records, the stage commit, the merge, push and CI.

## Next steps, in order
1. Rule 7.6 checks: `git status` clean, `git log -1` = the part 3 commit; `uv run pytest tests/unit/agents/research -q -n 4` green; CI on the pushed part 3 commit by full SHA.
2. **The owner's request: re-audit the entire stage**, independently of the draft audit report (treat it and every earlier claim as unverified): every brief line, plan D1–D9 and the part 2/3 refinements against code and tests; point in time (tools, `DataView.sentiment_detail`, the fixture slice); fail-safe paths (blocked, no news table, no lexicon, no baseline, gap); units and floats (band slack, inward-rounded band, percentile ties, `1 - p >= high`); the prompt (golden) vs the checks; the changes to Stage 12/13 files (`aggregate.py`, `view.py`) and their effect on earlier stages; the recorded fixture (is it the current request; README numbers); the docs; Rule 8 corners (hard-coded values, happy-path-only tests, the open note "no shuffle test for `Sentiment.detail` row order"). Decide A3 (fix in this stage only if it stays in scope; else Backlog with impact). Fix every defect test-first; write the findings into `artifacts/audit-report.md` (rewrite it) with evidence.
3. Coverage of the new modules (path form `--cov=src/atlas/agents/tools --cov=src/atlas/agents/research --cov=src/atlas/data/sentiment`) and mutation testing of `sentiment_tools.py`, `research/sentiment.py` and the changed parts of `aggregate.py` (mutmut 3.8.1 overlay, memory notes; Stage 30's `artifacts/mutation/`); classify survivors; kill the real ones test-first.
4. Brief Verify `uv run pytest tests/unit/agents/research/test_sentiment.py -q`; `uv run pytest -q` (serial, background, to a file); `make check`; `make test-integration`; save outputs in `artifacts/`.
5. Records: `verification.md` (ALL CRITERIA VERIFIED only if true), PROGRESS.md (status, handoff note with the evidence block, Decisions log row D1–D9 + refinements, Backlog: A3, cross-sectional percentile, short-interest source, social posts history, off-topic relevance, HTML entities in summaries if not already listed).
6. Git: commit `stage-32: Sentiment analyst agent`; merge `origin/main` if it moved; re-run `uv run pytest -q` + `make check` on the merged result; push the branch (`allowed_domains: github.com`); CI by full SHA (`curl https://api.github.com/repos/victorzhang674-crypto/atlas-capital/actions/runs?head_sha=<sha>`, `allowed_domains: api.github.com`); fast-forward `main` in the owner's Terminal panel (main checkout not writable from the sandbox) and run the merged-main checks there; push `main`; CI on `main`.

## Open problems / suspicions
- A3 (above). The live run can end `low_quality` when the model cites an article for a lexicon score instead of the `lexs` item; anchoring holds either way.
- The draft audit report was written by the chat that built the code: re-check it, do not copy it.

## Decisions taken and still owed
- Taken: D1–D9; part 2 refinements (contrarian rule, unjustified divergence dropped, no [-1, 1] clamp bound, inward-rounded band); part 3: A1, A2 fixed, fixture re-recorded. Owed to the owner: nothing, unless the re-audit finds a change to a higher-ranked document is needed.

## Environment notes
- uv: `UV_CACHE_DIR=$TMPDIR/uv-cache-s31 UV_NO_SYNC=1 uv run …`; `LOKY_MAX_CPU_COUNT=4`; commits also need `PRE_COMMIT_HOME=$TMPDIR/pre-commit`.
- Live key (only if the request changes again and the fixture must be re-recorded): `export DEEPSEEK_API_KEY="$(grep '^DEEPSEEK_API_KEY=' ~/Projects/atlas-capital/.env | cut -d= -f2-)"`, never printed, `allowed_domains: api.deepseek.com`.
- Main lake read-only `~/Projects/atlas-capital/data`; full lexicon `~/Projects/atlas-capital/data/reference/lm_lexicon.csv` (licensed, never commit). Never `cd` into a package or test folder in Bash. `ruff format --check .` also checks Python blocks in `docs/*.md`.
- More: the memory file `atlas-sandbox-commands.md`.

## Files to read first
`Project.md`, `Planning/PROGRESS.md`, this file, the stage's `brief.md`, `plan.md`, `worklog.md`, `artifacts/audit-report.md` (draft), then `src/atlas/agents/research/sentiment.py`, `src/atlas/agents/tools/sentiment_tools.py`, `src/atlas/data/sentiment/aggregate.py`, the tests in `tests/unit/agents/research/test_sentiment*.py`, and Stage 31's `verification.md` and `artifacts/audit-report.md` as models.

## Not yet verified (re-run in the new chat before any DONE claim)
Everything at stage level: brief Verify, `uv run pytest -q`, `make check`, `make test-integration`, coverage, mutation, the re-audit itself.
