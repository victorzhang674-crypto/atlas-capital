# Stage 40 — Global Macro & Event-Driven pods · Work log

Append entries in order. Record failures and dead ends as honestly as successes.

## 2026-12-14 — chat 1: gate check and plan
- Did: read Project.md, PROGRESS.md (Stage 39 DONE, Stage 40 NOT STARTED), the brief, spec §3/§6–§8/§15, the roadmap row, the Stage 38–39 pod code and plans, the Stage 22 TSMOM/PEAD models, the Stage 12 event and reaction tables, the Stage 28/35 research graph and team slots, the Stage 21 regime.
- Ran: `uv sync --group dev` (new worktree venv) → exit 0; gate `uv run pytest -q` at `592ed13` (= `main`) → 8716 passed, 92 deselected, exit 0, 17 min 34 s (`artifacts/gate-pytest.txt`).
- Wrote `plan.md`: readings R1–R16, decisions D1–D11, Tasks 1–10. Main choices: the Event-Driven pod sends target weights sized by a fixed rule from the PM's conviction (R1, R16) with a new mandate per-name cap `max_weight` (D2); "60 days after" = 60 sessions (R2); shortability is uncertain without borrow data, so no short is held through an earnings reaction (R3); estimated earnings dates get a margin (R4); dated hard exits per trade kind (R5); LLM spend bounded by a ranked, capped pre-event list and one decision per event (R6); the lightweight research path is a LangGraph subgraph of the news, quant and technical analysts (R7); Global Macro views are computed by code from the PM's side, conviction and the ETF's vol, and the trend-conflict rule is enforced by code (R10, R11); hedges need a non-positive correlation to SPY (R12).
- Problems / fixes: none. The context guard reached 60% at the end of planning (a large system prompt), so this chat stops here under Rule 7: plan committed, hand-off 1 written, continuation started.
- Next: Task 1 (hand-off 1).
