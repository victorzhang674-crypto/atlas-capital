# Hand-off 1 — Stage 32 Sentiment analyst agent — 2026-11-29

- **Original request (owner's words):** "Please plan, execute and audit stage 32."
- **Stage / status:** 32 — Sentiment analyst agent — IN PROGRESS (part 1 done; part 2 continues)
- **Branch / worktree / last commit:** `claude/stage-32-planning-audit-02f852` · `/Users/zzjsmacbookair/Projects/atlas-capital/.claude/worktrees/stage-32-planning-audit-02f852` · the `stage-32 (part 1): …` commit that adds this file (check `git log -1`)
- **Why the hand-off:** the context guard reported 322,854 tokens (60% of the compaction point) right after Task 3 (Project.md Rule 7).

## Done so far (with evidence)
- Gate (Rule 4): Stage 31 DONE (ALL CRITERIA VERIFIED); `uv run pytest -q` on a clean extract of `97e3c69` → 5951 passed, 84 deselected, exit 0 (`artifacts/gate-pytest.txt`).
- `plan.md` written (D1–D9, Tasks 1–10). PROGRESS.md: Stage 32 `IN PROGRESS`.
- Task 1 (types): `SentimentScore`, `ScoreDivergence`, `SentimentReport` in `atlas.core.types.research`, exported; `tests/unit/core/types/test_types_sentiment.py`; round-trip samples. Red → green; `tests/unit/core/types` 354 passed.
- Task 2 (D6): `atlas.data.sentiment.aggregate` — `DETAIL_SCORE_COLUMNS`, `decay_weights`, `Sentiment._chosen`, `Sentiment.detail`; `DataView.sentiment_detail`; `tests/unit/data/sentiment/test_sentiment_detail.py` (9) and the DataView PIT tables (`tests/unit/data/test_view_pit.py`). Red → green; `tests/unit/data` 1379 passed.
- Task 3 (D8): `SentimentAnalystConfig` (`AgentsConfig.sentiment`, 11 keys) and `config/fund.yaml › agents.sentiment`; `tests/unit/agents/research/test_sentiment_config.py`. Red → green; with `tests/unit/core`, `test_news_config.py`, `test_repo_docs.py`: 1124 passed.
- `ruff check .` clean · `ruff format --check .` 549 files formatted · `mypy src/atlas` no issues (194 files). Worklog entries for Tasks 1–3 written; plan ticks for Tasks 1–3.

## Current position
`plan.md` Task 4 (test world), not started in code. Untested **drafts** written while the gate ran are in `handoffs/drafts/` (`*.draft`): `sentiment_world.py.draft` (the Task 4 world: AAA rich news over 100 sessions turning negative, BBB news stopping 20 sessions before the as-of, CCC no news, SPY; social posts; dirty copy), `sentiment_tools.py.draft` (Tasks 5–6: `atlas.agents.tools.sentiment_tools`), `sentiment_analyst.j2.draft` (Task 7 prompt). Treat them as notes: write each task's tests first, run them red, then move/fix the draft code until green. Known draft defects to fix: `sentiment_world.py.draft` ends with a stray `__all__ = ["timedelta"]`; `sentiment_tools.py.draft` ends with a placeholder `_unused` function and imports `datetime` only for it (delete both).

## Next steps, in order
1. Rule 7.6 checks: `git status` clean, `git log -1` is the part 1 commit, re-run `uv run pytest tests/unit/core/types tests/unit/data/sentiment tests/unit/data/test_view_pit.py tests/unit/agents/research/test_sentiment_config.py -q` (green).
2. Task 4: `tests/unit/agents/research/sentiment_world.py` (from the draft), fixture `sworld` in `tests/unit/agents/research/conftest.py`, `test_sentiment_world.py` (the view reads AAA's 100 articles, BBB has no article in the last 14 days, CCC none, social posts read only with `SOCIAL_CONFIG`, the dirty lake adds nothing visible). Note: test-module basenames must be unique across `tests/` (`tests/unit/data/sentiment/` already has `sentiment_helpers.py`, `test_sentiment_*.py`: use `test_sentiment_world.py`, `test_sentiment_tools.py`, `test_sentiment_tools_pit.py`, `test_sentiment.py`, `test_sentiment_analyst_live.py`, and check no clash with `tests/unit/data/sentiment/` names).
3. Task 5–6: tools tests first (`test_sentiment_tools.py`, `test_sentiment_tools_pit.py`), red, then `src/atlas/agents/tools/sentiment_tools.py` from the draft; add a line to the `atlas/agents/tools/__init__.py` docstring.
4. Task 7: `anchoring_problems` / enforcement in `src/atlas/agents/research/sentiment.py` (`SentimentAnalyst`, `sentiment_registry`, `SIGNALS`, `SECTIONS`, `MEMORY_QUERY`), prompt `src/atlas/agents/prompts/sentiment_analyst.j2`, export from `atlas/agents/research/__init__.py`; `test_sentiment.py` (the brief's Verify file) with golden `golden/sentiment_analyst_prompt.txt` (`ATLAS_UPDATE_GOLDEN=1`). Design (plan D2/D3/D7): `check_output` → shape, signals, sections, uncited numbers (summary, risks, divergence explanation), `anchoring_problems`, no-baseline problems (say so in "Level vs trend:" via `atlas.agents.research.news.says_no_news`, `sentiment_level` FLAT, confidence ≤ cap); `check_evidence` → `grounding_problems(summary, risks, texts, {"divergence": [explanation]})`; `finalize` → `baseline_score` = exact baseline, missing score → baseline, unjustified out-of-band score → clamped to `baseline ± anchor_band` (inside [-1, 1]), unjustified score without baseline → `None`, confidence ≤ `no_baseline_confidence_cap` without a baseline. Justifiers = `news:` / `social:` ids of the symbol's own prefetch (`sentiment_tools.justifiers(prefetch(view, symbol))`), cited in `divergence.evidence_ids`. Float slack 1e-9 on the band.
5. Task 8: recorded fixture (`artifacts/record_fixture.py`, copy Stage 31's template), D9: slice `news` + `news_sentiment` (AAPL, since ~2023-11-01), `prices_daily` + `corporate_actions` (AAPL, SPY), `instruments`, `index_membership`; replay with the committed excerpt lexicon (`tests/fixtures/sentiment/lm_master_sample.csv` via `build_lm_lexicon`, passed as `DataView(..., lexicon=...)`); `compare` must show the main lake (full lexicon at `~/Projects/atlas-capital/data/reference/lm_lexicon.csv`) and the slice equal item by item (stored `news_sentiment` scores override the excerpt's). If some articles have no stored score, the compare fails: then decide (e.g. score them into the slice's `news_sentiment` with the full lexicon on the main-lake side) and record it. Live run needs `DEEPSEEK_API_KEY` from the main checkout's `.env` (never print it) and `allowed_domains: api.deepseek.com`.
6. Task 9 docs (`docs/agents.md` "The sentiment analyst", `docs/data-limitations.md`: short interest stub, social posts off by default) and the real-lake prefetch check (read-only; `ATLAS__DATA__LAKE_PATH=~/Projects/atlas-capital/data`, lexicon from the main checkout).
7. Task 10: brief Verify, `uv run pytest -q`, `make check`, `make test-integration`, coverage of the new modules, mutation testing (mutmut 3.8.1 per the memory notes), self-audit report `artifacts/audit-report.md`, `verification.md`, PROGRESS.md (handoff note, Decisions log row D1–D9, Backlog: cross-sectional sentiment percentile vs the universe, short-interest source, social posts unrecorded), commit `stage-32: Sentiment analyst agent`, merge `origin/main`, re-run on the merged result, push, CI by full SHA (`curl` the public API, `allowed_domains: api.github.com`), fast-forward `main` in the owner's Terminal panel (the main checkout is not writable from the sandbox).

## Open problems / suspicions
- `plan.md` Task 2 says "row order independent": no explicit shuffle test was added for `Sentiment.detail` (the tie-order test covers determinism). Add one in Task 10's audit if mutation shows a gap.
- The real `news_sentiment` coverage of AAPL's 2023-11 … 2024-05 articles on the main lake is unchecked (matters for D9).

## Decisions taken and still owed
- Taken: plan D1–D9 (not yet copied into PROGRESS.md › Decisions log: do it at the end, Stage 31's row as the model). Nothing owed to the owner.

## Environment notes
- uv: `UV_CACHE_DIR=$TMPDIR/uv-cache-s31 UV_NO_SYNC=1 uv run …` (the worktree `.venv` is synced). `LOKY_MAX_CPU_COUNT=4`. `-n 4` for quick parallel runs.
- Commits need `UV_CACHE_DIR` and `PRE_COMMIT_HOME=$TMPDIR/pre-commit` (pre-commit hooks in the shared `.git/hooks`).
- Push: `git push origin <branch>` with `allowed_domains: github.com`; CI via `curl https://api.github.com/repos/victorzhang674-crypto/atlas-capital/actions/runs?head_sha=<full sha>`.
- Main lake (read-only): `~/Projects/atlas-capital/data`; full lexicon `~/Projects/atlas-capital/data/reference/lm_lexicon.csv` (licensed, never commit).
- More: the memory file `atlas-sandbox-commands.md`.

## Files to read first
`Project.md`, `Planning/PROGRESS.md`, `Planning/stages/stage-32-sentiment-analyst/brief.md`, `plan.md`, `worklog.md`, this file, the drafts in `handoffs/drafts/`, then Stage 31's `src/atlas/agents/research/news.py`, `src/atlas/agents/tools/news_tools.py`, `tests/unit/agents/research/test_news.py`, `news_world.py`, `recorded.py`, and `Planning/stages/stage-31-news-analyst/artifacts/record_fixture.py`.

## Not yet verified (re-run in the new chat before any DONE claim)
Everything: the full suite, `make check`, `make test-integration`, the brief's Verify command (its test file does not exist yet), coverage, mutation, the recorded fixture, the live run.
