# Hand-off 1 — Phase 4 checkpoint (Stages 29–36), Tier 2 items 1–2 — 2026-12-07 10:10

- **Original request (owner's words):** "This is a checkpoint for phase 4. This is for determining whether Stage 29 - Stage 36 work has all been done and identify the gaps and some of the improvements can be made. Please help me to start with the implementation". After the report: **"Start items 1 and 2"** (Tier 2 items 1 and 2 of the report).
- **Stage / status:** not a stage (checkpoint work, Rule 7.3). Current stage stays 38 — `NOT STARTED`. Audit and Tier 1 done and verified; Tier 2 items 1–2 approved, **not started in code**.
- **Branch / worktree / last commit:** `claude/musing-dewdney-1bcc3f` · `/Users/zzjsmacbookair/Projects/atlas-capital/.claude/worktrees/musing-dewdney-1bcc3f` · `60c1fa6` "phase-4 checkpoint: audit of Stages 29-36 and Tier 1" (pushed to `origin`, branch level; **CI on `60c1fa6` not yet checked**; **`main` not yet fast-forwarded**: `main` = `3f61fdb`, an ancestor of `60c1fa6`).

## Done so far (with evidence)
- Report: `Planning/stages/stage-36-research-director/artifacts/phase4-checkpoint-2026-12-07-report.md` (findings 1–6, Tiers 1–4, §5 Tier 1 done). Read it first.
- Baseline checks on `3f61fdb` (all exit 0): gate 8152 passed; `make check`; the eight Verify commands; AAPL/JPM/XOM `--replay` offline; integration 48 passed / 15 skipped; six analysts live on DeepSeek (USD 0.036). Raw: `phase4-checkpoint-2026-12-07-*.txt` in that folder.
- Tier 1 (finding 3, Codex A9): `DataView.lake_id` + `MacroOutlookCache` refuses a view of another lake; red first; after it gate 8154 passed, `make check` exit 0 (8151 + 3), Stage 36 Verify 2124 passed + replay, integration 48 passed. Records: Stage 33 worklog + verification, Stage 13 worklog, PROGRESS Decisions-log row 2026-12-07 "Phase 4 checkpoint", Backlog lines 648/650/651/652 updated, Last updated.

## Current position
Tier 2 not started. Prepared only: a scratch lake with copies of the main lake's `curated/news`, `curated/news_sentiment` and `_meta.json` at `/tmp/claude-501/p4/scratch-lake` (may be gone after a reboot: re-copy, 192 MB).

## Next steps, in order
0. Check CI of `60c1fa6` (full SHA `60c1fa65b95a821db6f271458761c36881ddcde5`): `curl https://api.github.com/repos/victorzhang674-crypto/atlas-capital/actions/runs?head_sha=<sha>` with `allowed_domains: api.github.com`. If green, fast-forward `main` to it through the owner's Terminal panel (`git -C ~/Projects/atlas-capital merge --ff-only claude/musing-dewdney-1bcc3f`), run the merged-result checks, push `main` (Rule 6A). Or do the merge once after Tier 2 — say which in the worklog.
1. **Tier 2 item 2 — main-lake news retimed (Codex A1, finding 2).**
   - Library function, test-first, in `src/atlas/data/news/` (e.g. `retime.py`): every stored news row's `available_at` := max(`available_at`, `updated_at`); per article the versions must stay strictly increasing in `available_at` (else `DataError`); returns the mapping (article_id, published_at, old available_at → new). Apply the same mapping to `news_sentiment` (its key is (article_id, published_at, available_at); scores are looked up by (article_id, available_at) in `atlas.data.sentiment.aggregate.Sentiment._scored`, so both tables must move together). A function `retime_lake(lake)` reads both tables, retimes, writes each with `mode="overwrite"` (key includes `available_at`, so upsert would leave old rows); idempotent (second run changes nothing). Both tables are partitioned by `published_at` year: retiming moves no row between partitions.
   - Tests: an edited legacy row becomes visible only at its `updated_at` (DataView news and sentiment both); untouched rows unchanged; idempotence; multi-version article order kept; sentiment score still found for the retimed row; a row whose `updated_at` is null unchanged.
   - Apply on the scratch copy; compare row counts per table and per year (must be equal), count changed rows (expect 414,609 news rows), check no key collisions; read back through `DataView` on a few dates. Then swap the two tables into the main lake with a dated backup under `<lake>/cache/backup-phase4-news-retime-2026-12-07` (pattern: `Planning/stages/stage-23-stat-arb/artifacts/phase2-checkpoint-2026-11-11-onepass-swap.sh`; the main checkout's `data/` is not writable from the sandbox: run the swap script in the owner's Terminal panel with `run_in_terminal`, cwd = the worktree). Recorded fixtures keep their own lake slices: not affected.
   - Records in the Stage 11 folder (worklog, verification) and Stage 12 (sentiment); Backlog line 648 closed.
2. **Tier 2 item 1 — low-quality inputs visible to the debate and the Director, and discounted (Codex A8, finding 1).** Design decided in this chat (must not change any prompt when every input passed, so the AAPL and JPM bundles and the Stage 35 fixture stay valid):
   - `atlas.orchestration.research_graph`: an analyst may return a wrapper (report + `low_quality: bool`); `_analyst_work` unwraps it, writes `analyst_reports` as now plus a new `ResearchState` key (analyst → bool, `merge_keyed`). Plain reports (stubs, tests) still work. Debate and Director receive the reports as a read-only mapping that also carries `low_quality` (frozenset of analyst names) — not `MappingProxyType` (cannot carry an attribute): a small `Mapping` class. Check graph fingerprint / resume tests (`tests/unit/orchestration`).
   - `atlas.orchestration.team`: `analyst_slot` returns the wrapper from `agent.run(ctx)` (`.output`, `.low_quality`); the team's outlook closure keeps `AgentOutput` so the macro outlook's `low_quality` travels too (slots unwrap: `AgentOutput` → (output, low_quality); a bare `MacroOutlook` → not low quality).
   - Debate (`atlas.agents.debate`): `DebateProtocol.run(..., low_quality=frozenset())`; `debate_evidence` adds one sentence to the `rpt:<analyst>:summary` item (and `rpt:macro:outlook`) of a flagged input only; `score_entries(..., weak_ids=frozenset())`: a claim whose evidence ids are all items of flagged inputs counts as uncited (×`uncited_weight`, no point, contests nothing); `DebateTranscript` gets `discounted_inputs: tuple[str, ...] = ()` (check `expected_transcript.json` comparisons in Stage 35 tests and the DuckDB `debates` store); `render.py` shows it.
   - Director (`atlas.agents.director`): the context header (near line 74, which already counts low-quality turns) names the flagged inputs. Conviction cap follows from the discounted balance (no new rule).
   - Tests first for each piece; the Stage 35 debate fixture and the AAPL/JPM bundles must replay unchanged.
   - **Re-record XOM** (only bundle with a flagged input: fundamental analyst `low_quality`): tooling `Planning/stages/stage-36-research-director/artifacts/record_bundles.py` (modes build/compare/caches/replay/live). Pre-register the criterion before the live run (D13 (a)–(d) of Stage 36 `plan.md`, unchanged), in the Stage 36 worklog. Analyst calls hit the existing cache (cost 0); only the debate and Director calls go live (≈ USD 0.03). Replace the bundle's `llm_cache.jsonl`, `debate/`, `expected_thesis.json`, `thesis.txt`, `run.json`; README says why. Live key: `export DEEPSEEK_API_KEY=$(grep '^DEEPSEEK_API_KEY=' ~/Projects/atlas-capital/.env | cut -d= -f2-)`, `allowed_domains: api.deepseek.com`; never print it.
   - Records in Stage 35 and Stage 36 folders; Backlog line 651 closed.
3. Full checks after Tier 2 (gate, `make check`, the eight Verify commands, the three replays, integration; script pattern `phase4-checkpoint-2026-12-07-tier1-checks.sh`), secrets scan (`Planning/stages/stage-36-research-director/artifacts/secrets_scan.py <out>`), commit `phase-4 checkpoint: Tier 2 items 1-2`, push, CI, fast-forward `main`, merged-result checks, push `main`, records commit. Update the report §5 and PROGRESS.

## Open problems / suspicions
- None failing. Note: the report's Tier 2 item 1 text says "the Director's conviction cap counts only inputs that passed"; the design above gets that through the discounted balance — update the report wording if no separate rule is added.

## Decisions taken / owed
- Taken: Tier 1 = finding 3 only (recording status without showing it to the debate was rejected: it would be reshaped by Tier 2 item 1). Owner chose Tier 2 items 1 and 2.
- Owed to the owner: Tier 2 items 3 (catalyst dates, Codex A7) and 4 (Stage 38 brief note: calibrate the 0.55 open threshold; test with SHORT/FLAT theses); Tier 3 (a 15–20 name live thesis sample, ≈ USD 1).

## Environment notes
- `export UV_CACHE_DIR=$TMPDIR/uv-cache-s36 UV_NO_SYNC=1 LOKY_MAX_CPU_COUNT=4`; the worktree's `.venv` exists. Commits: also `PRE_COMMIT_HOME=$TMPDIR/pre-commit`. `git push origin HEAD:refs/heads/claude/musing-dewdney-1bcc3f` with `allowed_domains: github.com` works from the sandbox (`-u` fails to write the upstream config; harmless).
- Main lake (read only from the sandbox): `~/Projects/atlas-capital/data`. Never edit `src/`/`tests/` while a recorded check run is going.
- Serial gate ≈ 12 min, `make check` ≈ 7 min, integration ≈ 3–5 min.

## Files to read first
`Project.md`, `Planning/PROGRESS.md` (Decisions-log row 2026-12-07 "Phase 4 checkpoint", Backlog 648–652), this file, the report, `src/atlas/orchestration/{research_graph.py,team.py,state.py}`, `src/atlas/agents/debate/{evidence.py,scoring.py,protocol.py}`, `src/atlas/agents/director.py`, `src/atlas/data/news/{base.py,ingest.py}`, `src/atlas/data/sentiment/aggregate.py`.

## Not yet verified (must be re-run in the new chat before any "done")
- CI on `60c1fa6`; `main` fast-forward and merged-result checks.
- Everything of Tier 2.
