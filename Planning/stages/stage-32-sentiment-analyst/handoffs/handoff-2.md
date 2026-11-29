# Hand-off 2 — Stage 32 Sentiment analyst agent — 2026-11-29

- **Original request (owner's words):** "Please plan, execute and audit stage 32."
- **Stage / status:** 32 — Sentiment analyst agent — IN PROGRESS (parts 1–2 done; part 3 continues)
- **Branch / worktree / last commit:** `claude/stage-32-planning-audit-02f852` · `/Users/zzjsmacbookair/Projects/atlas-capital/.claude/worktrees/stage-32-planning-audit-02f852` · the `stage-32 (part 2): …` commit that adds this file (check `git log -1`; part 1 is `65a5620`)
- **Why the hand-off:** the context guard reported 325,120 tokens (60% of the compaction point) during Task 8 (Project.md Rule 7).

## Done so far (with evidence)
- Part 1 (handoff-1.md): gate, plan D1–D9, Tasks 1–3.
- Part 2 (this chat; every item in `worklog.md` under "2026-11-29 (part 2 …)"):
  - Rule 7.6 checks: as recorded; 601 passed.
  - Task 4 world `tests/unit/agents/research/sentiment_world.py` + `sworld` fixture + `test_sentiment_world.py` (8 passed). Headlines rotate through `TOPICS` (identical daily headlines were de-duplicated by Stage 11); the dirty lake's later bar is a 15% drop (a halving reads as a split and blocks everything).
  - Tasks 5–6 `src/atlas/agents/tools/sentiment_tools.py` (`sentiment_series`, `social_posts`, `short_interest`, `prefetch`, `baseline`, `justifiers`, `reading`/`SentimentReading`/`extreme_side`, the three `Tool`s) + `test_sentiment_tools.py`, `test_sentiment_tools_pit.py` (46 passed). Float defect fixed: `1 - p >= high`.
  - Task 7 `src/atlas/agents/research/sentiment.py` (`SentimentAnalyst`, `anchoring_problems`, `contrarian_problems`, `finalize` enforcement), prompt `src/atlas/agents/prompts/sentiment_analyst.j2`, exports, golden `golden/sentiment_analyst_prompt.txt`; `test_sentiment.py` (58 incl. the replay). Defect fixed: the band in messages is rounded inwards.
  - Task 8 fixture `tests/fixtures/recorded/stage-32-sentiment-aapl-2024-05-01/` (README, lake, cache, run.json, expected_report.json), `recorded_sentiment.py`, `test_sentiment_analyst_live.py` (llm); compare 17/17 equal; live ok (USD 0.0026); replay passes offline; live test passed once (USD 0.0016).
  - Safe-boundary checks: ruff clean, format 559 files, mypy no issues (196 files), 1584 passed in the changed areas.

## Current position
`plan.md` Task 9 (docs and real-lake check), not started. Tasks 1–8 ticked.

## Next steps, in order
1. Rule 7.6 checks: `git status` clean, `git log -1` = the part 2 commit; `UV_CACHE_DIR=$TMPDIR/uv-cache-s31 UV_NO_SYNC=1 uv run pytest tests/unit/agents/research -q -n 4` green.
2. Task 9 docs: `docs/agents.md` — a section "The sentiment analyst" (model it on Stage 31's "The news analyst" section: tools and evidence ids, the anchoring validator + enforcement, the contrarian rule, no-baseline path, settings `agents.sentiment`, the recorded fixture); `docs/data-limitations.md` — short interest is a stub (no source), social posts are off by default and unrecorded (free APIs serve recent posts only), the lexicon misreads (neutral "beat"/"record", no sarcasm), roundup-like multi-ticker articles that name the ticker carry full relevance (seen on AAPL: "Market Clubhouse Morning Memo" was the top-weighted article). Check `tests/unit/test_repo_docs.py` (it may require every `agents.sentiment` key named in docs) and run it.
3. Task 9 real-lake check (read only): prefetch on the main lake for AAPL 2024-05-01, a thinly covered name, a day before the news history starts (news since Stage 11: check the earliest `published_at`), a crash day (e.g. 2020-03-16); script in `artifacts/`, `ATLAS__DATA__LAKE_PATH=~/Projects/atlas-capital/data` and `data.sentiment.lexicon_file` = `~/Projects/atlas-capital/data/reference/lm_lexicon.csv` (see `record_fixture.py compare` for the override); save the output, read it, note timings (first main-lake view ~1 min).
4. Task 10: brief Verify `uv run pytest tests/unit/agents/research/test_sentiment.py -q`; `uv run pytest -q` (serial, ~10 min, run in the background to a file); `make check`; `make test-integration`; coverage `--cov=src/atlas/agents/research --cov=src/atlas/agents/tools --cov=src/atlas/data/sentiment` (path form) for the new modules; mutation testing of `sentiment_tools.py` and `research/sentiment.py` (mutmut 3.8.1 overlay on a scratch copy per the memory notes and `Planning/stages/stage-30-technical-analyst/artifacts/mutation/`; classify survivors); self-audit `artifacts/audit-report.md` (every brief line vs evidence, PIT, fail-safe, units, Rule 8); `verification.md` (ALL CRITERIA VERIFIED only if true); PROGRESS.md (status DONE, handoff note with the evidence block, Decisions log row D1–D9 + the part 2 refinements, Backlog: cross-sectional sentiment percentile vs the universe, a short-interest source, social posts never recorded historically, HTML entities such as `&#39;` left in Alpaca summaries if not already in the Backlog); commit `stage-32: Sentiment analyst agent`; merge `origin/main` into the branch if it moved; re-run `uv run pytest -q` + `make check` on the merged result; push the branch (`allowed_domains: github.com`); CI by full SHA via `curl https://api.github.com/repos/victorzhang674-crypto/atlas-capital/actions/runs?head_sha=<sha>` (`allowed_domains: api.github.com`); fast-forward `main` in the owner's Terminal panel (main checkout not writable from the sandbox) and run the merged-main checks there; push `main`; CI on `main`.

## Open problems / suspicions
- `plan.md` Task 2 "row order independent" has no explicit shuffle test for `Sentiment.detail` (part 1 note): add one in the audit if mutation shows a gap.
- `sentiment_tools.prefetch` is recomputed by the analyst in `check_output` (each review) and `finalize` to get the justifiers: correct and cheap on the world (DataView caches the reads), but time it on the main lake in Task 9 (AAPL's 90 sessions × ~100 articles).
- The prompt's example tag is a fixed `[E:sent:AAA:2024-02-29:level]` (as Stage 31's fixed example): fine, but note it in the audit.

## Decisions taken and still owed
- Taken: plan D1–D9; part 2 refinements (worklog Task 7): the contrarian rule (`contrarian_problems`), an unjustified divergence is dropped by `finalize`, the clamp needs no [-1, 1] bound, the band in messages is rounded inwards and the prompt says the baseline is shown rounded. Copy all into PROGRESS.md › Decisions log at the end (Stage 31's row as the model). Nothing owed to the owner.

## Environment notes
- uv: `UV_CACHE_DIR=$TMPDIR/uv-cache-s31 UV_NO_SYNC=1 uv run …` (worktree `.venv` synced). `LOKY_MAX_CPU_COUNT=4`. `-n 4` for quick parallel runs.
- Commits: `UV_CACHE_DIR` and `PRE_COMMIT_HOME=$TMPDIR/pre-commit` (hooks in the shared `.git/hooks`).
- Live key: `export DEEPSEEK_API_KEY="$(grep '^DEEPSEEK_API_KEY=' ~/Projects/atlas-capital/.env | cut -d= -f2-)"` (never print), `allowed_domains: api.deepseek.com`. Not needed again unless the prompt or a tool changes (then re-record: `record_fixture.py live` + `export`, update the README numbers).
- Never `cd` into a package/test folder in Bash (the harness leaves `.claude/.cc-writes` there; one was removed from `tests/unit/agents/research/` in part 2).
- Main lake (read-only): `~/Projects/atlas-capital/data`; full lexicon `~/Projects/atlas-capital/data/reference/lm_lexicon.csv` (licensed, never commit).
- More: the memory file `atlas-sandbox-commands.md`.

## Files to read first
`Project.md`, `Planning/PROGRESS.md`, this file, `Planning/stages/stage-32-sentiment-analyst/brief.md`, `plan.md`, `worklog.md`, then `src/atlas/agents/research/sentiment.py`, `src/atlas/agents/tools/sentiment_tools.py`, `tests/unit/agents/research/test_sentiment.py`, Stage 31's `docs/agents.md` section and `Planning/stages/stage-31-news-analyst/verification.md` + `artifacts/audit-report.md` (the model for Task 10's records).

## Not yet verified (re-run in the new chat before any DONE claim)
Everything at stage level: the brief's Verify command, `uv run pytest -q` (whole suite), `make check`, `make test-integration`, coverage, mutation, the real-lake check, docs tests after Task 9's edits.
