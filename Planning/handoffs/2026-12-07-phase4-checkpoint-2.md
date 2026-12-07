# Hand-off 2 — Phase 4 checkpoint (Stages 29–36), Tier 2 items 1–2 — 2026-12-07 15:40

- **Original request (owner's words):** "This is a checkpoint for phase 4. This is for determining whether Stage 29 - Stage 36 work has all been done and identify the gaps and some of the improvements can be made. Please help me to start with the implementation". After the report: **"Start items 1 and 2"** (Tier 2 items 1 and 2 of the report). Items 3 and 4 wait for the owner.
- **Stage / status:** not a stage (checkpoint work, Rule 7.3). Current stage stays 38 — `NOT STARTED`. Item 2 done and recorded; item 1 code written test-first, **not yet committed as verified** (see "Not yet verified").
- **Branch / worktree / last commit:** `claude/musing-dewdney-1bcc3f` · `/Users/zzjsmacbookair/Projects/atlas-capital/.claude/worktrees/musing-dewdney-1bcc3f` · the hand-off commit after `d6cc2f6` "phase-4 checkpoint (part 2): Tier 2 item 2, legacy news rows re-timed" (item 1 work in progress committed as `phase-4 checkpoint (part 3): …`, see `git log`). **Not pushed since `5288c60`**; `main` = `3f61fdb`, not fast-forwarded (decision of this chat: merge into `main` once, after Tier 2, recorded in the worklog at the end).
- Previous hand-off: [2026-12-07-phase4-checkpoint.md](2026-12-07-phase4-checkpoint.md) (design of both items; read its item 1 section).

## Done so far (with evidence)
- **Step 0:** CI of `5288c60` was `in_progress` at 15:00Z; `60c1fa6`'s run was `cancelled` (superseded by `5288c60`, not a failure). Check `5288c60`'s result first (full SHA `5288c60a0c68dd22a78c992ca584a7f5fec00639`).
- **Tier 2 item 2 — DONE** (commit `d6cc2f6`): `src/atlas/data/news/retime.py` (`retime_news`, `retime_sentiment`, `retime_lake`), 10 tests `tests/unit/data/news/test_news_retime.py` (red first). Scratch copy: 414,609 rows moved, all checks pass; swapped into the main lake (backup `data/cache/backup-phase4-news-retime-2026-12-07/`); main lake read back clean. Records: Stage 11 and 12 `worklog.md` / `verification.md`, raw in `Planning/stages/stage-11-news/artifacts/phase4-checkpoint-2026-12-07-retime-*`. Still to do for item 2: close Backlog line ~649 in PROGRESS (Codex A1 data half), report §5.
- **Tier 2 item 1 — code written** (design as in hand-off 1):
  - `atlas.core.types.research.DebateTranscript.discounted_inputs: tuple[str, ...] = ()`.
  - `atlas.agents.debate.evidence`: `MACRO`, `LOW_QUALITY_NOTE`, `debate_evidence(..., low_quality=frozenset())` (sentence appended to the flagged input's summary / `rpt:macro:outlook` item only; unknown flag → `DataError`), `discounted_ids(ids, names)`.
  - `atlas.agents.debate.scoring`: `is_cited` / `effective_strength` / `score_entries` / `key_points` / `converged` take `weak_ids` (default empty); `transcript_discounted_ids(t)`.
  - `atlas.agents.debate.render`: `prompt_transcript(entries, weak_ids=frozenset())` marks `DISCOUNTED`; `render_transcript` names the discounted inputs and marks claims.
  - `atlas.agents.debate.protocol.DebateProtocol.run(..., low_quality=frozenset())`: evidence, scoring, prompts, `discounted_inputs` (roster order, then `macro`), log field.
  - `atlas.agents.director`: `debate_text` names discounted inputs and marks claims; `prepare` passes `debate.discounted_inputs` to `debate_evidence`.
  - `atlas.orchestration.research_graph`: `AnalystResult(report, low_quality)`, `ResearchReports` (read-only Mapping + `.low_quality`), `_analyst_work` unwraps and writes `ResearchState.low_quality` (`merge_keyed`), debate and Director get `ResearchReports`; exported from `atlas.orchestration`.
  - `atlas.orchestration.team`: `analyst_slot` returns `AnalystResult`; `OutlookFn` may return an `OutlookResult` (`AgentOutput`); `_outlook_of`; the team's outlook closure returns the cache's `AgentOutput`; `debate_slot` passes `low_quality` (reports' flags + `macro`).
  - Tests (red first, raw `Planning/stages/stage-35-debate/artifacts/phase4-checkpoint-2026-12-07-low-quality-red.txt`): `tests/unit/agents/debate/test_debate_low_quality.py`, `tests/unit/agents/thesis/test_director_low_quality.py`, `tests/unit/orchestration/test_low_quality_transport.py`. Existing tests changed (contract, not weakened): `test_team.py` fakes carry `low_quality=False` like a real `AgentOutput`, one assertion reads `.report.analyst` / `result.report`; `test_orchestration_package.py` expects the two new exports.
  - Last run of `tests/unit/agents/debate tests/unit/agents/thesis tests/unit/orchestration` (before three small fixes): 930 passed, 5 failed: 3 fixed since (test typo `.casefold()`, export list, `.report.analyst`); the 2 left are **expected**: `test_director_recorded_team.py::…[XOM]` (both) miss the LLM cache because the XOM debate prompts now carry the flag (XOM is the bundle whose fundamental analyst is `low_quality`). AAPL and JPM replay unchanged (prompts unchanged when every input passed). **Re-run after the fixes** (`-n 4 -p no:logging`, 124 s): 930 passed, 2 failed (the two expected XOM replays), 3 errors that were only the `-p no:logging` flag (the tests use `caplog`): re-run without it, `test_orchestration_checkpoint.py` + `test_orchestration_debate.py` → 25 passed. Never pass `-p no:logging`. `ruff check`, `ruff format --check`, `mypy src/atlas` clean.

## Current position
Item 1, after the code: re-run the affected tests, then re-record XOM.

## Next steps, in order
1. `git log`, `git status`; re-run `uv run pytest -q -n 4 tests/unit/agents/debate tests/unit/agents/thesis tests/unit/orchestration` (expect only the two XOM replays to fail).
2. **Re-record XOM** (only bundle with a flagged input): tooling `Planning/stages/stage-36-research-director/artifacts/record_bundles.py` (modes build/compare/caches/replay/live; read its docstring and the Stage 36 worklog part 7 for how it was used). **Pre-register the criterion in the Stage 36 worklog before the live run**: D13 (a)–(d) of Stage 36 `plan.md`, unchanged, plus: the transcript has `discounted_inputs == ("fundamental_analyst",)`; the analyst calls are all cache hits (cost 0); only debate and Director calls go live (≈ USD 0.03). Live key: `export DEEPSEEK_API_KEY=$(grep '^DEEPSEEK_API_KEY=' ~/Projects/atlas-capital/.env | cut -d= -f2-)`, `allowed_domains: api.deepseek.com`; never print it. Replace the bundle's `llm_cache.jsonl`, `debate/`, `expected_thesis.json`, `thesis.txt`, `run.json` under `tests/fixtures/recorded/stage-36-research-xom-2024-05-01/`; README says why (Phase 4 checkpoint, Tier 2 item 1). Then `atlas research XOM --date 2024-05-01 --replay` offline must print the new thesis, and the two XOM tests pass.
3. Records for item 1: Stage 35 and Stage 36 `worklog.md` / `verification.md` (Verify commands: Stage 35 `tests/unit/agents/debate` (see its brief), Stage 36 `tests/unit/agents` + the AAPL replay); PROGRESS Backlog line ~652 (Codex A8) closed; report §5 (Tier 2 done) and the wording note: the report's Tier 2 item 1 text says "the Director's conviction cap counts only inputs that passed": done through the discounted balance (no separate rule).
4. Full checks after Tier 2 (script pattern `Planning/stages/stage-36-research-director/artifacts/phase4-checkpoint-2026-12-07-tier1-checks.sh` → `…-tier2-checks.sh`): gate `uv run pytest -q`, `make check`, the eight Verify commands of Stages 29–36, AAPL/JPM/XOM `--replay`, `make test-integration`; secrets scan (`Planning/stages/stage-36-research-director/artifacts/secrets_scan.py <out>`).
5. PROGRESS: Decisions-log row 2026-12-07 "Phase 4 checkpoint" extended (Tier 2 done), Last updated; commit `phase-4 checkpoint: Tier 2 items 1-2`; push (`git push origin HEAD:refs/heads/claude/musing-dewdney-1bcc3f`, `allowed_domains: github.com`); CI on the pushed SHA (`api.github.com`); fast-forward `main` through the owner's Terminal panel (`run_in_terminal`, cwd the worktree: `git -C ~/Projects/atlas-capital merge --ff-only claude/musing-dewdney-1bcc3f`), merged-result checks (gate + `make check` on `main` in the main checkout, via terminal), push `main`, CI, records commit.

## Open problems / suspicions
- `debate_evidence` raises `DataError` for a flag naming an input not given; the Director passes `debate.discounted_inputs`, so a Director run without the outlook on a debate that discounted `macro` raises. The team always gives both the same outlook; fine, but say so in the Stage 36 worklog.

## Decisions taken / owed
- Taken: merge into `main` once, after Tier 2. Flags travel as `AnalystResult` / `ResearchReports` / `OutlookResult`; the fund state's `reports` stay plain; a plain report counts as passed; the Director learns the flags from the transcript (`discounted_inputs`), single source.
- Owed to the owner: Tier 2 items 3 and 4; Tier 3.

## Environment notes
- `export UV_CACHE_DIR=$TMPDIR/uv-cache-s36 UV_NO_SYNC=1 LOKY_MAX_CPU_COUNT=4`; commits also `PRE_COMMIT_HOME=$TMPDIR/pre-commit`. The main lake's `data/` is read-only from the sandbox (use the owner's Terminal panel for writes). Scratch lake `$TMPDIR/p4/scratch-lake` (= `/tmp/claude-501/p4/scratch-lake`) now holds the re-timed tables (same as the main lake).
- Serial gate ≈ 12 min, `make check` ≈ 7 min, integration ≈ 3–5 min.

## Files to read first
`Project.md`, `Planning/PROGRESS.md`, this file, hand-off 1, the report `Planning/stages/stage-36-research-director/artifacts/phase4-checkpoint-2026-12-07-report.md`, `git diff d6cc2f6 -- src tests`, `Planning/stages/stage-36-research-director/artifacts/record_bundles.py`, Stage 36 `plan.md` (D13) and worklog (part 7).

## Not yet verified (must be re-run in the new chat before any "done")
- Item 1: everything (affected tests after the fixes, the XOM re-recording, the full suite, `make check`).
- Item 2: the full suite and `make check` on the final tree (its own tests and Verify commands passed).
- CI of `5288c60` and of every later push; the `main` merge.
