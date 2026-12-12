# Stage 38 — Pod framework & Fundamental L/S pod · Work log

Append entries in order. Record failures and dead ends as honestly as successes.

## 2026-12-12 — Kick-off, owner's answers, gate (chat 1, worktree `mystifying-yalow-83a33b`)
- Owner: "please plan, execute and audit stage 38".
- Rule 7.6 check of [hand-off 8](../../handoffs/2026-12-10-phase4-checkpoint-8.md): HEAD `9b9d28b` = `origin/main`, clean tree (this worktree, not the hand-off's `musing-dewdney` one; same commit).
- DeepSeek balance query (`GET /user/balance`, no LLM call, key not printed): `is_available: true`, **4.84 CNY** (about USD 0.68), enough for about 6 of the 14 unfinished sample names.
- Owner's answers (question card, 2026-12-12):
  - sample spend: **"Top up, run all 14 (Recommended)"**: no new name after USD 1.6, hard stop USD 2.0;
  - threshold rule: **"Keep 0.55 if 20–80% open (Recommended)"**: keep 0.55 if 20–80% of the non-FLAT theses reach it; otherwise the median non-FLAT conviction on the 0.05 grid. The threshold applies to the thesis conviction, before agent trust.
- Ran: `uv sync --group dev` (fresh venv, exit 0); `uv run pytest -q` → **8307 passed, 87 deselected, exit 0** in 13 min 02 s (`artifacts/gate-pytest.txt`). Gate passed; stage folder created from the template.
- `git diff f90e1af..HEAD -- src config` is empty: the code is the code the 4 completed sample names ran on.
- Did: `plan.md` (readings R1–R9, decisions D1–D11, Tasks 0–10); `artifacts/calibration-sample.py` (steps `check`, `run`, `pool`; reuses the Stage 36 script's `run` by path with `OUT`, `STOP_USD`, `HARD_STOP_USD` replaced); unverified code drafts in `handoffs/drafts/` (`base.py`, `mandate.py`, `registry.py`, `fundamental_ls.py`; never run; nothing in `src/` or `tests/` yet).
- Context: the chat reached the context guard's 60% mark while the gate ran (it took 13 min); per Rule 7 it commits here (part 1) and hands off ([handoff-1.md](handoffs/handoff-1.md)).

## 2026-12-12 — Task 1: calibration sample, pre-registration (written BEFORE the run and before any of its output exists; not to be edited afterwards)
- **Why:** brief note 1; owner 2026-12-10 "Run a new sample first"; owner 2026-12-12 answers above.
- **Sample:** the 14 names of the pre-registered Phase 4 sample of 2026-11-24 (Stage 36 worklog, 2026-12-10; `sample.json` unchanged) that failed on DeepSeek HTTP 402: GD, HAS, HBAN, ILMN, IR, ITW, KDP, MRNA, NI, NVDA, PM, Q, RSG, WYNN. Same date, same script (`phase4-checkpoint-tier3-sample.py` `run`, called by `artifacts/calibration-sample.py run`), same settings (whole research team, dev config, LLM cache and ledger in memory, main lake read only), same code. Pooled with the 4 theses completed on 2026-12-10 (ADI SHORT 0.60, CL FLAT 0.25, EVRG FLAT 0.15, EXC LONG 0.30) into one sample of up to 18.
- **Stop rules (amended by the owner, 2026-12-12):** no new name once this run's spend reaches USD 1.6; hard stop USD 2.0 (`llm.budgets.daily_usd`, enforced by the gateway's reservations); a failed name is recorded, never retried; no setting, prompt, threshold or code changes during or because of the run.
- **When it runs:** only when the balance query shows at least 11.5 CNY. Until then Tasks 2–9 go ahead; the configured threshold stays 0.55.
- **Rule:** N = the non-FLAT theses of the pooled sample; s = the share of them with conviction ≥ 0.55 (tolerance 1e-9). If 0.20 ≤ s ≤ 0.80, the threshold stays 0.55. Otherwise it becomes the median conviction of the N non-FLAT theses (mean of the two middle values when N is even), rounded to the nearest 0.05 (halves up). The rule applies only when N ≥ 8; with fewer, the stage asks the owner.
- **Reported, not used by the rule:** direction mix (overall, per bucket); theses at their conviction cap (`0.35 + 0.60 × |balance|`, within 0.005) and above it (a divergence note lifted the cap); the share at or above 0.55 among all theses; cost and seconds per name; failures.
- **Never** tuned on returns or the hold-out. One sample of a non-deterministic model on one date is evidence for the threshold, not a guarantee; Stage 54's calibration and trust weights refine it later.
- **Where:** `artifacts/calibration-sample/` (per-name JSON, gzipped cache exports, `summary.*`, `pooled.*`), log `artifacts/calibration-sample-run.txt`. The Stage 36 folder stays as it is.
