# Stage 38 — Pod framework & Fundamental L/S pod · Work log

Append entries in order. Record failures and dead ends as honestly as successes.

## 2026-12-11 — Start: state check, gate, set-up
- Rule 7.6 (continuation of [hand-off 8](../../handoffs/2026-12-10-phase4-checkpoint-8.md)): branch `claude/musing-dewdney-1bcc3f` clean at `9b9d28b` = `origin/main`; CI on `9b9d28b91ff975eccc76037065b01a324be45095` success: run 48597373817 (branch), 48597374642 (`main`).
- DeepSeek balance (`GET /user/balance`, key not printed): 2026-12-10 −0.22 CNY `is_available: false`; after the owner's top-up 9.77 CNY `is_available: true`. At about USD 0.10 per name (≈ 0.74 CNY at DeepSeek's CNY prices), 14 names need ≈ 10.4 CNY: the last name or two may fail on credit; the owner was told (2026-12-11).
- Owner, 2026-12-11: "Topped up, approved": spend about USD 1.4 for the 14 names, no new name after USD 1.5, hard stop USD 2.0, and the calibration rule proposed in chat (median of the non-FLAT convictions rounded up to 0.05, on the thesis conviction; fewer than 8 non-FLAT → ask).
- Gate (Rule 4): Stage 37 `DONE` in `PROGRESS.md` with its evidence block; its `verification.md` says ALL CRITERIA VERIFIED. `uv run pytest -q` → **8307 passed, 87 deselected in 576.50s, exit 0** ([artifacts/gate-pytest.txt](artifacts/gate-pytest.txt)).
- Template copied; `plan.md` written from `brief.md` (D1–D7, tasks 1–8). Stage branch: this worktree's branch (as Stage 37 used its worktree branch).

## 2026-12-11 — Task 1: calibration sample, pre-registration (written BEFORE any live call; not to be edited afterwards)
- **Sample:** the 18 names picked by rule on 2026-11-24 (Stage 36 worklog 2026-12-10, `stage-36-research-director/artifacts/phase4-checkpoint-tier3-sample/sample.json`). Kept from that run: ADI SHORT 0.60 (balance −0.80), CL FLAT 0.25, EVRG FLAT 0.15, EXC LONG 0.30 (balance +0.23). Run now: GD, HAS, HBAN, ILMN, IR, ITW, KDP, MRNA, NI, NVDA, PM, Q, RSG, WYNN (failed there on HTTP 402), sorted by symbol, same date, team, settings and code (`git log f90e1af..HEAD -- src config` is empty). A name that fails is recorded, never retried or replaced.
- **Script:** [artifacts/calibration-sample.py](artifacts/calibration-sample.py) (`run`, `derive`), a copy of the Stage 36 script that runs only the unfinished names and writes to `artifacts/calibration-sample/`. It runs from a `git archive` extract of the commit carrying this entry (`PYTHONPATH=<extract>/src`), so later edits to `src/` cannot reach it.
- **Stop rules:** no new name once this run's spend reaches USD 1.5; `llm.budgets.daily_usd` = USD 2.0 (hard stop, the gateway refuses past it). No setting, prompt or threshold changes during or because of the run.
- **Quantity:** the thesis conviction (`InvestmentThesis.conviction`), not conviction × agent trust (plan D2).
- **Rule:** threshold = median conviction of the non-FLAT theses of the 18-name sample, rounded **up** to the next 0.05; a thesis opens when conviction ≥ threshold (about half the directional theses open). FLAT theses are left out. Fewer than 8 non-FLAT theses → no value; ask the owner.
- **Reported, not used to set the value:** non-FLAT theses reaching 0.55; theses at the conviction cap (0.35 + 0.60 × |balance|) or above it (citing divergence note); the |balance| the threshold needs; direction mix per bucket; the Stage 36 pre-registration's 20% / 80% bands at 0.55.
- **Never** tuned on backtest returns, on prices after 2026-11-24, or on the hold-out.
