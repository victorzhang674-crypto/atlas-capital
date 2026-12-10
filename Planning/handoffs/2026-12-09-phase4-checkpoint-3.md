# Hand-off 3 — Phase 4 checkpoint (Stages 29–36), Tier 2 items 3–4 — 2026-12-09

- **Original request (owner's words):** "This is a checkpoint for phase 4. This is for determining whether Stage 29 - Stage 36 work has all been done and identify the gaps and some of the improvements can be made. Please help me to start with the implementation". Later "Start items 1 and 2" (done). **Now: "Start items 3 and 4"** (Tier 2 items 3 and 4 of the report, 2026-12-09).
- **Why a hand-off:** the original chat was compacted (Rule 7.7) right before this request; it rebuilt the state from git and the records and hands the work to a fresh chat. No code for items 3–4 has been written.
- **Stage / status:** not a stage (checkpoint work, Rule 7.3). Current stage stays **38 — Pod framework — `NOT STARTED`**. Tier 1 and Tier 2 items 1–2 done, verified, merged.
- **Branch / worktree / last commit:** `claude/musing-dewdney-1bcc3f` · `/Users/zzjsmacbookair/Projects/atlas-capital/.claude/worktrees/musing-dewdney-1bcc3f` · this hand-off's commit on top of `de19654` "phase-4 checkpoint (records): push, CI, main fast-forward". Before this hand-off: `HEAD` = `origin/main` = remote `main` = `de19654`, tree clean, CI success on `de19654` for both `main` (run 47993330850) and the branch (run 47993331003).
- Earlier hand-offs: [hand-off 1](2026-12-07-phase4-checkpoint.md), [hand-off 2](2026-12-07-phase4-checkpoint-2.md).
- Report (read §3 findings 4–5, §5 Tier 2 items 3–4, §6): [phase4-checkpoint-2026-12-07-report.md](../stages/stage-36-research-director/artifacts/phase4-checkpoint-2026-12-07-report.md).

## Done so far (with evidence)
- Audit, Tier 1 (macro outlook cache bound to its lake): commits `60c1fa6`, `5288c60`.
- Tier 2 item 2 (main-lake legacy news re-timed, 414,609 rows, backup kept): `d6cc2f6`.
- Tier 2 item 1 (low-quality inputs visible to debate and Director and discounted; XOM debate and Director re-recorded, now **FLAT 0.15**, was LONG 0.50): `3b083c6`, `43e293d`.
- Records, push, CI, `main` fast-forward: `de19654`. PROGRESS "Last updated" line: after Tier 2 `uv run pytest -q` 8193 passed (see PROGRESS line 9 for the exact numbers).

## Current position
Nothing started on items 3 and 4.

## Next steps, in order
1. Rule 0 and 7.6: read `Project.md`, `Planning/PROGRESS.md`, this file, the report. Check `git status -sb`, `git log --oneline -3` (this hand-off commit on `de19654`), and re-run `uv run pytest -q` (expect green, about 8193 passed); record the result.
2. **Item 3 — (31) catalyst dates from articles (Codex A7; audit `Planning/audits/codex-audit-2026-12/REPORT.md` item A7; Backlog line in PROGRESS ~651).** Report text: "a catalyst resting on an article states whether its date is sourced (and the article must contain it) or inferred (then it carries no date). Check whether a recorded news answer fails the new rule before choosing."
   - Code: `src/atlas/agents/research/news.py` (`catalyst_problems`, `CATALYST_EVIDENCE`, prompt), contract `NewsCatalyst` in `src/atlas/core/types/research.py`; tests `tests/unit/agents/research/` (news analyst tests, Verify of Stage 31 = 63 tests).
   - **Before choosing the design,** run the proposed rule over every recorded news answer: `tests/fixtures/recorded/stage-31-news-aapl-2024-05-01/` and the news answers inside `stage-35-debate-aapl-…`, `stage-36-research-{aapl,jpm,xom}-2024-05-01/` (their `llm_cache.jsonl`). A recorded answer that now fails needs a repair turn the cache does not hold → re-record live (DeepSeek, about USD 0.01–0.03 per name), with the criterion **pre-registered in the stage worklog before the live run** (as Stage 36 part 7 and hand-off 2 did). Prefer a design that is honest even if it forces a re-record (Rule 8); do not weaken the rule to keep fixtures.
   - "Article contains the date": decide how to match (ISO date, month-name forms, "Q2 2024"-style periods?) and test the edge cases (date absent, ambiguous, in the title only, an event-backed catalyst `evt:` which already must carry the event's own date, a reaction `rx:`).
   - Test-first (red output saved), then green; record in Stage 31 `worklog.md` / `verification.md` (a "Phase 4 checkpoint Tier 2 item 3" block, like Stage 33's Tier 1 block), raw output in `Planning/stages/stage-31-news-analyst/artifacts/phase4-checkpoint-…`. Update `docs/agents.md` if it describes catalysts. Close or update the Backlog line (~651) and the report §6.
3. **Item 4 — (planning, 38) note in Stage 38's brief** (report finding 4). The owner's "Start items 3 and 4" is the approval to edit `Planning/stages/stage-38-pod-framework/brief.md` (Rule 2A.1); record it in the PROGRESS Decisions log with those words. Add a clearly marked note (dated, linked to the report), not a rewrite of the brief's scope: (a) the 0.55 "min conviction to open" (brief line 12) is to be calibrated against the conviction distribution of a recorded sample (Tier 3 item 1, not yet run) rather than taken as fixed, and the calibration recorded; (b) the pod is tested with synthetic SHORT and FLAT theses as well as the recorded ones (recorded: AAPL LONG 0.45, JPM LONG 0.40, XOM now FLAT 0.15). Do **not** create Stage 38's working files (Rule 4/2A.5). Check the note against `01-master-roadmap.md` and `00-design-spec.md` (the 0.55 may come from the spec: if so, it is a collision → Decisions log, and the spec is not changed without the owner).
4. Full verification: `uv run pytest -q`, `make check`, Stage 31 Verify command (from its brief), the AAPL/JPM/XOM `atlas research … --replay` runs if any bundle changed, `make test-integration`. Secrets scan of anything recorded (no API key in fixtures/artifacts). Save raw output under the relevant `artifacts/`.
5. Records: report §6 (items 3–4 done), PROGRESS "Last updated" + Decisions-log row + Backlog, worklogs.
6. Git (Rule 6A): review the staged diff, commit `phase-4 checkpoint: Tier 2 items 3-4` (+ attribution trailer `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`), push the branch with `git push origin HEAD:refs/heads/claude/musing-dewdney-1bcc3f` (`-u` fails in the sandbox), fast-forward `main` (`git push origin HEAD:refs/heads/main` after checking `origin/main` is an ancestor), check CI by full SHA on both, record hashes and CI in the worklogs.
7. Report to the owner: what changed, what was re-recorded (and cost), what is still open (Tier 3: live thesis sample about USD 1; Codex A4/A5; A12).

## Open problems / suspicions
- A recorded news answer may fail the new catalyst rule (unknown until step 2's check).
- The Tier 3 sample (which item 4's calibration depends on) has not been run; item 4 only writes the instruction.

## Decisions taken / owed
- Taken: items 3 and 4 approved by the owner ("Start items 3 and 4"). One commit for both, then `main` fast-forward (as for items 1–2).
- Owed to the owner: Tier 3 (live sample about USD 1; A4/A5; A12) — ask at the end.

## Environment notes
- See memory `atlas-sandbox-commands`: uv env vars, `.env` secrets, allowed domains, EDGAR TLS flakiness, owner-terminal git/CI.
- Live key, never printed: `export DEEPSEEK_API_KEY=$(grep '^DEEPSEEK_API_KEY=' ~/Projects/atlas-capital/.env | cut -d= -f2-)`.
- Network: pass `allowed_domains` (`github.com`, `api.github.com`, DeepSeek host) on the commands that need them.
- Never pass `-p no:logging` to pytest (tests use `caplog`). Long runs (full suite about 11 min) in the background.
- No local `main` ref resolves from this worktree; use `origin/main` / `refs/remotes/origin/main`.

## Files to read first
`Project.md`, `Planning/PROGRESS.md`, this file, the report, `Planning/audits/codex-audit-2026-12/REPORT.md` (A7), `src/atlas/agents/research/news.py`, `Planning/stages/stage-31-news-analyst/{brief,plan,worklog}.md`, `Planning/stages/stage-38-pod-framework/brief.md`.

## Not yet verified (re-run in the new chat before any DONE claim)
Everything for items 3–4. The suite green state at `de19654` is from the previous continuation chat; re-run it (step 1).
