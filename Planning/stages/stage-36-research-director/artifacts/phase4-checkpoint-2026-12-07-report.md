# Phase 4 checkpoint (Stages 29–36): report — 2026-12-07

Scope: are Stages 29–36 complete against their briefs, what gaps remain, and what is worth
improving before Phase 5 builds pods, Black-Litterman and the optimizer on the theses they
produce. Kept in the Stage 36 folder because Stage 36 completes Phase 4 (M3). Fixes are recorded
in the folder of the stage whose code they change (Rule 2A), as in the Phase 0–3 checkpoints.

Base: branch `claude/musing-dewdney-1bcc3f` at `3f61fdb` (= `main` = `origin/main`; Stage 37 is
`DONE`, Stage 38 `NOT STARTED`). This checkpoint runs after Stage 37, so it also asks what
Stage 38 (the first consumer of theses) needs.

## 1. Checks re-run in this chat

| Check | Result |
|---|---|
| Gate: `uv run pytest -q` (serial) | exit 0: **8152 passed**, 87 deselected, 11 min 08 s |
| `make check` | exit 0: `ruff check .` All checks passed · `ruff format --check .` 662 files already formatted · `mypy src/atlas` no issues in 226 source files · pytest 8149 passed in parallel (4 min 54 s) + 3 timing tests alone |
| The eight Verify commands of Stages 29–36 | all exit 0: fundamental 31 · technical 33 · news 63 · sentiment 82 · macro 110 · quant 84 · debate 147 · `tests/unit/agents` 2123 passed, 9 deselected + `atlas research AAPL --date 2024-05-01 --replay` (keys unset) printed the recorded thesis (LONG, conviction 0.45) |
| `atlas research JPM` / `XOM --date 2024-05-01 --replay` (keys unset, lake path pointing nowhere) | exit 0 each; JPM LONG 0.40, XOM LONG 0.50, as recorded |
| `make test-integration` (offline; no lake in this worktree) | exit 0: **48 passed, 15 skipped** (the real-lake tests) in 2 min 34 s |
| Live DeepSeek, the six analysts (`-m llm`, about USD 0.036) | **6 passed**: every report `ok`, no problems left; macro 2020-03-16 risk appetite 0.25 again; costs per call USD 0.0008–0.024 |
| Acceptance evidence | every brief criterion of 29–36 has its test or command in `verification.md`; the commands above re-ran them today |
| Probe on the main lake (read only) | news rows stamped available before the vendor's update: 414,609 of 853,433 (finding 2) |

Raw output: `phase4-checkpoint-2026-12-07-*.txt` in this folder; the commands are in
`phase4-checkpoint-2026-12-07-checks.sh`; the news probe is `…-probe-news-a1.py` (output `…-probe-news-a1.txt`); the live run is
`…-live-deepseek.txt`.

## 2. Stage by stage

Every stage is `DONE` with `ALL CRITERIA VERIFIED` in its `verification.md`, evidence in
`PROGRESS.md`, and no waivers. Every recorded fixture the briefs ask for exists under
`tests/fixtures/recorded/` (29, 30, 31, 32, 33 [2020-03-16], 34, 35, 36 × AAPL / JPM / XOM).

| Stage | Acceptance criteria | Still holds | Open in records |
|---|---|---|---|
| 29 Fundamental | report validates, every number cited, offline from the cache | yes (31) | static GICS (A2, Backlog); MD&A edge cases (Backlog 589) |
| 30 Technical | schema-valid, evidence, FakeLLM tests, recorded fixture | yes (33) | none new |
| 31 News & events | every catalyst has an evidence id; empty-news path; offline replay | yes (63) | Codex A1 (legacy news timestamps, §3 finding 2), A7 (catalyst dates from articles) |
| 32 Sentiment | validator enforces anchoring; offline | yes (82) | follows A1 (scores of backdated articles) |
| 33 Macro | valid outlook offline; validator; 2020-03-16 low risk appetite | yes (110) | Codex A8 (a low-quality outlook keeps its views), A9 (outlook cache not bound to its lake) |
| 34 Quant | numbers equal the tool numbers; offline | yes (84) | Codex A4 (label binding, partly closed), A10 (checked: dated pieces validated) |
| 35 Debate | full debate offline; transcript and balance; uncited claims discounted | yes (147) | Codex readiness conditions (§3 finding 1) |
| 36 Director | `atlas research AAPL --date 2024-05-01 --replay` offline, complete thesis; kill criteria by code | yes (2123 + replay of AAPL, JPM, XOM) | none in records; §3 findings 1, 4 |

**Conclusion: no stage needs to reopen.** Every criterion is met by the code and was audited at
least once after `DONE` (Stage 31 re-audited; Stages 31–34 also by the Codex audit of
2026-12-03). What the per-stage audits could not see is how the stages meet: the Codex audit
merged into `main` after Stage 35 was finished, so its "Stage 35 readiness" conditions were never
applied to the debate, and nobody has yet looked at the theses with Stage 38's eyes.

### What Phase 4 promises, checked

M3: "Run `atlas research AAPL --date 2024-05-01` and get a debated, cited `InvestmentThesis`",
for any ticker.

| Capability | State |
|---|---|
| Five analysts, debate and Director in the research graph, offline replay | works: AAPL, JPM, XOM bundles replay with no key and no lake (CLI exit 0, thesis equal to the live run) |
| Live run on any S&P 500 member | three tickers recorded live (≈ 115 s and USD 0.047 per name on DeepSeek; AAPL Director alone 38 s); other tickers never run |
| A thesis knows how good its inputs were | **no**: an analyst report or macro outlook that failed its checks after the repair turn reaches the debate and the Director as if it had passed (finding 1) |
| Point-in-time inputs | DataView only, no wall clock, dated `QuantInputs` pieces validated; **legacy news rows backdated** (finding 2) |
| Checkpoint round trip of every Phase 4 type | yes (`test_orchestration_debate.py`, Stage 35) |
| Integrity errors (`CacheMiss`, `LookAheadError`) fail `atlas research` | yes (exit 1, nothing published) |
| Theses usable by Stage 38 | contract fits; **calibration does not** (finding 4) |

## 3. Findings of this checkpoint (new)

1. **A failed review does not travel with the report (Codex A8, transport half).** `analyst_slot`
   returns `agent.run(ctx).output` and the team's outlook provider returns
   `MacroOutlookCache.get(...).output`: the `low_quality` flag (citations or validator problems
   left after the repair turn) is dropped there. The debate turns each report into citable items
   and the Director reads them with no sign that one failed. A recorded case: in the XOM bundle
   the fundamental analyst ended `low_quality`; the debate balance was +1.00 and the thesis
   LONG 0.50, with nothing in the transcript or the thesis saying one of five inputs failed its
   checks. The only trace is `agent_runs`. Stage 26 caps a low-quality report's confidence, but
   the debaters cite its items, not its confidence. The Codex audit's "Stage 35 readiness"
   section asked for exactly this ("preserve evidence and review status"); it merged into `main`
   after Stage 35 was `DONE` and Stage 36 merged it without acting on that section.
2. **The main lake's legacy news rows are backdated (Codex A1, data half).** New ingests stamp an
   edited article at the later of publication and the vendor's update (fixed by the Codex audit);
   the 853,433 Alpaca rows already in the main lake were not migrated. Read-only probe today:
   414,609 rows carry a vendor `updated_at` after their `available_at`; 8,454 by more than an
   hour and 1,502 by more than a day. The stored text is the latest version, so a backtest decision
   between the two stamps can read text or tags that did not exist yet. The recorded fixtures are
   not affected (each has its own lake slice); every future backtest on the main lake is.
   News sentiment scores (Stage 12) inherit the stamps.
3. **The macro outlook cache is not bound to its lake (Codex A9).** `MacroOutlookCache` keys by
   the decision cutoff and checks the config; a view of another lake with the same config and
   cutoff gets the first lake's outlook. Harmless in one `atlas research` run; Stage 56 (scratch
   lakes, walk-forward) and tests that build several lakes in one process meet it.
4. **Planning: the theses will not open positions in Stage 38 as briefed.** All three recorded
   theses are LONG with conviction 0.40, 0.45 and 0.50, although every debate favoured the bull
   (+0.33, +0.78, +1.00; the code cap would have allowed 0.55, 0.82 and 0.95). Stage 38's brief
   opens a position only at conviction ≥ 0.55 (×  agent trust ≤ 1), so the Fundamental L/S pod
   would hold nothing. Three samples cannot say whether the Director is well calibrated, whether
   the debate leans bull, or what share of names would come out SHORT; no SHORT or FLAT thesis
   has ever been recorded, and Stage 38's Task 3 ("theses from fixture → proposal") would test
   longs only.
5. **Codex items still open, reviewed.** A7 (catalyst dates asserted from articles are not
   checked against the article) and A4/A5 (numbers bound to labels and units outside the quant
   analyst) remain as the Codex audit left them; each changes a validator, so a recorded answer
   that now fails would need a repair turn the cache does not hold. A10 checked: `QuantInputs`
   already refuses a risk model or factor returns dated on or after the decision day; only the
   undated frames rely on the deterministic loaders (documented). A12 (budget reservations are
   estimates) unchanged.
6. **Checked and fine.** No `datetime.now()` outside the clock; agents read data only through
   `DataView` (stores write traces, debates, theses and memory; `QuantInputs` is built by
   deterministic callers, as documented). Every Phase 4 report type survives a checkpoint round
   trip. `atlas research --replay` fails on integrity errors and publishes nothing. Cost and time
   per name are measured (≈ USD 0.047, ≈ 115 s) and Stage 37 budgets research by the ledger.

## 4. Gaps and improvements, in tiers

### Tier 1 — real gaps that change no recorded behaviour (done in this checkpoint, test-first)
1. **(33) The outlook cache is bound to its lake** (finding 3): an entry remembers the lake it was
   made from; a view of another lake raises `ConfigError`, like a config mismatch.
   `DataView.lake_root` exposes the lake's identity (its resolved root path), not its data.
2. **Records.** This report, Backlog items closed or changed, notes for Stage 38.

Considered and not done as Tier 1: recording each input's review status beside the run without
showing it to the debate. It would add state and a registry column that Tier 2 item 1 reshapes
anyway; the status is already in `agent_runs`. Finding 1 is fixed once, whole, in Tier 2 item 1.

### Tier 2 — behaviour or data changes (each waits for the owner's word)
1. **(35, 36) A low-quality input is visible to the debate and the Director, and discounted**
   (finding 1, Codex A8; **done**, §6): its report items say so in their text; claims resting only on them are
   weighted like uncited claims in `debate_balance`; the Director's conviction cap counts only
   inputs that passed. Changes the XOM debate and Director prompts: the XOM bundle's debate and
   Director answers must be recorded again live (≈ USD 0.03, pre-registered criterion as in
   Stage 36 part 7). AAPL and JPM have no low-quality input: their bundles are unchanged.
2. **(11, 12) Migrate the main lake's legacy news rows** (finding 2, Codex A1; **done**, §6):
   `available_at = max(published_at, updated_at)` for every stored row, sentiment scores re-timed
   with them; built on a scratch copy, compared, swapped in with a dated backup (the Phase 2
   procedure). Strict on purpose: about 1% of articles become visible an hour or more later than
   today, which is the honest time. Fixtures unchanged.
3. **(31) Catalyst dates from articles** (Codex A7; **done**, §7): a catalyst resting on an article states
   whether its date is sourced (and the article must contain it) or inferred (then it carries no
   date). Check whether a recorded news answer fails the new rule before choosing.
4. **(planning, 38) Brief note for Stage 38** (finding 4; **done**, §7): calibrate the 0.55 open threshold
   against the conviction distribution of a recorded sample (Tier 3 item 1) instead of a fixed
   number, and test the pod with synthetic SHORT and FLAT theses as well as the recorded longs.

### Tier 3 — coverage and calibration
1. (36) A pre-registered live sample of 15–20 theses on one date (names picked by rule, including
   the Stage 37 screen's bottom decile, so some bearish cases appear): direction mix, conviction
   and band distribution, low-quality rate per analyst, cost and time per name. About USD 1.
2. (26, 29–34) Codex A4/A5: numbers bound to labels and units outside the quant analyst.
3. (24) Codex A12: provider-specific reservation bounds and reconciliation.

### Tier 4 — housekeeping
1. Backlog lines that name Codex A1/A7/A8/A9 updated with this checkpoint's evidence (**done**, §9).

## 5. Done in this checkpoint (Tier 1)

- **Item 1 (33, 13): the outlook cache is bound to its lake.** Red first
  (`…-tier1-red.txt`: the cache handed the clean lake's outlook to a view of the other lake).
  `DataView.lake_id` (opaque SHA-256 of the lake's resolved root) and a `ConfigError` for a view
  of another lake. No recorded behaviour changes. Recorded in the Stage 33 and Stage 13 worklogs
  and the Stage 33 `verification.md`; checks after the change: `…-tier1-*.txt` (`uv run pytest -q` 8154 passed; `make check` exit 0 with 8151 + 3; Stage 36 Verify 2124 passed and the AAPL replay; integration 48 passed, 15 skipped).
- **Item 2: records.** This report; Backlog lines of Codex A1, A7, A8, A9/A10 updated with the
  evidence above; Decisions-log row.

Tier 2: the owner chose items 1 and 2 ("Start items 1 and 2", 2026-12-07); items 3 and 4 wait.

## 6. Done in this checkpoint (Tier 2 items 1 and 2)

- **Item 2 (11, 12): the main lake's legacy news rows re-timed** (finding 2, Codex A1 data half).
  `atlas.data.news.retime` (test-first, 10 tests): `available_at := max(available_at, updated_at)`,
  sentiment scores moved with their rows. Scratch copy first (414,609 rows moved, every check
  passing, a second run moving nothing), then swapped into the main lake with a dated backup
  (`data/cache/backup-phase4-news-retime-2026-12-07/`) and read back: 0 rows stamped before their
  update. Recorded in the Stage 11 and Stage 12 worklogs and `verification.md`. Fixtures unchanged.
- **Item 1 (35, 36): a low-quality input is visible to the debate and the Director, and discounted**
  (finding 1, Codex A8 transport half). The analysts' and the outlook's `low_quality` flags travel
  with the reports (`AnalystResult`, `ResearchReports`); the flagged input's summary item says so,
  claims resting only on its items score like uncited claims, the transcript records
  `discounted_inputs`, and the Director sees the flags in the evidence and the score line. Test-first
  (25 new tests). With nothing flagged every prompt is unchanged: the AAPL fixtures and the AAPL and
  JPM bundles replay as before. **Wording:** the item's "the Director's conviction cap counts only
  inputs that passed" is done through the discounted balance (the cap is a function of the balance,
  D5.3); a separate rule would count the failure twice. Recorded in the Stage 35 and Stage 36
  worklogs and `verification.md`.
- **XOM re-recorded** (pre-registered in the Stage 36 worklog: D13 (a)–(d) plus three checks; one run,
  no re-roll; all met): on the bundle, the analysts replayed from their caches (9 of 9 hits, reports
  unchanged), the debate and the Director live (10 calls, USD 0.038). Balance +1.00 → **+0.00**
  (bull 4, bear 4), thesis LONG 0.50 → **FLAT, conviction 0.15**, p50 0% over 21 sessions: the first
  FLAT thesis recorded (finding 4). Rescoring (`…-tier2-rescore-xom.txt`) shows the move is partly new
  model answers (the bear now scores) and partly the discount (+0.33 → +0.00 on the same answers).
  The bundle replays offline: 19 of 19 hits, cost 0.
- **Checks after Tier 2** (`…-tier2-checks.sh`, keys unset): gate `uv run pytest -q` **8193 passed**, 87 deselected, exit 0 (10 min); `make check` exit 0 (`ruff check .` clean, 667 files formatted, mypy no issues in 227 source files, 8190 + 3 timing passed); Verify of Stage 11 (160 passed) and 12 (217 passed); of Stages 29–34 (31, 33, 63, 82, 111, 84 passed); Stage 35 `tests/unit/agents/debate` 162 passed; Stage 36 `tests/unit/agents` 2144 passed, 9 deselected + the AAPL replay (LONG 0.45); `atlas research JPM|XOM --date 2024-05-01 --replay` exit 0 (JPM LONG 0.40, XOM FLAT 0.15); `make test-integration` 48 passed, 15 skipped; secrets scan 0 (`…-tier2-*.txt`).
- **Git.** Committed `43e293d` (`phase-4 checkpoint: Tier 2 items 1-2`), CI success on the branch (run 47961354195); merged-result checks on `43e293d` green (gate 8193 passed, `make check` exit 0); `main` fast-forwarded `3f61fdb..43e293d` and pushed, CI on `main` success (run 47976565353). Items 3 and 4 and Tier 3 wait for the owner.

## 7. Done in this checkpoint (Tier 2 items 3 and 4)

The owner approved both on 2026-12-09 ("Start items 3 and 4"); continued from
[hand-off 3](../../../handoffs/2026-12-09-phase4-checkpoint-3.md) after the first chat was
compacted. Gate on the hand-off's tree (`cc95e0b`): `uv run pytest -q` 8193 passed, exit 0.

- **Item 3 (31): catalyst dates are sourced** (Codex A7). Checked first against every recorded
  news answer (`…/stage-31-news-analyst/artifacts/phase4-checkpoint-tier2-item3-recorded-catalysts.txt`):
  the one dated article catalyst (AAPL 2024-05-07, from "May 7" in an article of 2024-04-29) is
  sourced; XOM's first turn dated three articles before the as-of (already a problem, repaired
  to null in the recording); JPM dates none. No answer fails, so nothing is re-recorded and no
  live call was made. The rule (`catalyst_date_problems` in `check_evidence`, `checks.stated_days`):
  a dated catalyst on a `news:` or `rx:` item must rest on a day the item states (ISO,
  month-name and US numeric dates; a day without its year read in the year nearest the item's
  New York publication day); a date worked out from it is inferred and not allowed, so the
  catalyst carries no date and its description may give the timing. Event-backed catalysts keep
  their own rule (the event's day). Test-first (red on the unchanged code, 5 new tests in
  `test_news.py` and 2 in `test_research_checks.py`, one with 15 cases). **Design:** no new
  `NewsCatalyst` field and no prompt change: with the rule enforced the date's presence says
  whether it is sourced, and a prompt or contract-docstring change (the docstring is part of the
  cached JSON schema) would force re-recording all three news answers and, through them, the
  debates and the Director answers (the theses of finding 4), with no change in what the check
  guarantees. The prompt and docstring wording are in the Backlog for the next planned
  re-record. Residual of A7, in the Backlog: dates in the summary's prose are not checked.
  Records: [Stage 31 worklog](../../stage-31-news-analyst/worklog.md) and
  [`verification.md`](../../stage-31-news-analyst/verification.md).
- **Item 4 (38): note in Stage 38's brief** (finding 4). A dated note at the end of
  [the brief](../../stage-38-pod-framework/brief.md), not a change of its scope: calibrate the
  0.55 "min conviction to open" against the conviction distribution of a recorded,
  pre-registered sample (Tier 3 item 1) with the rule written down before reading it, never on
  backtest returns, the value in `config/pods/fundamental_ls.yaml`, and say whether it applies
  to the conviction or to conviction × agent trust; if the sample has not been run when the stage
  starts, ask the owner. Test the pod with synthetic SHORT (above and below the threshold,
  INVALIDATED) and FLAT theses and a same-sector long/short pair, as well as the recorded AAPL
  LONG 0.45, JPM LONG 0.40 and XOM FLAT 0.15. The 0.55 is in the brief only (not the roadmap or
  the spec; spec principle 3 asks for calibrated views): no collision. No Stage 38 working file
  was created (Rule 4).
- **Checks after items 3–4:** gate `uv run pytest -q` **8214 passed**, 87 deselected, exit 0; `make check` exit 0 (ruff clean, 667 files formatted, mypy no issues in 227 source files, 8211 + 3 timing passed); Stage 31 Verify 68 passed; `test_research_checks.py` 43; the other analysts' Verify files 31, 33, 82, 111, 84; debate 162; Stage 36 `tests/unit/agents` 2165 passed + the AAPL replay (LONG 0.45); `atlas research JPM|XOM --replay` exit 0 (LONG 0.40, FLAT 0.15, unchanged); `make test-integration` 48 passed, 15 skipped; secrets scan 0 (`…/stage-31-news-analyst/artifacts/phase4-checkpoint-tier2-item3-*.txt`).
- **Git.** Committed `3abe9e5` (`phase-4 checkpoint: Tier 2 items 3-4`) on `cc95e0b`; branch pushed and `main` fast-forwarded `de19654..3abe9e5` on `origin`; CI success on both (runs 48480451497 `main`, 48480452190 branch). Recorded in the [Stage 31 worklog](../../stage-31-news-analyst/worklog.md).
- **Still open, for the owner:** Tier 3 (the live sample of 15–20 theses, about USD 1, which
  item 4's calibration needs; Codex A4/A5; A12).

## 8. Done in this checkpoint (Tier 3)

The owner approved Tier 3 on 2026-12-10 ("Start Tier 3", including about USD 1 of live spend).
Carried over four chats (hand-offs [4](../../../handoffs/2026-12-10-phase4-checkpoint-4.md),
[5](../../../handoffs/2026-12-10-phase4-checkpoint-5.md) and
[6](../../../handoffs/2026-12-10-phase4-checkpoint-6.md), each a context-guard hand-off under Rule 7).
Gates: `1a6f351` 8214 passed; `e5aa691` 8251 passed; `1c5e715` (the hand-off 6 tree) 8307 passed, 87 deselected, exit 0.

- **Item 3 (24): Codex A12, reservations are an upper bound and reconciled.** Each provider
  bounds a request's prompt tokens from its own wire form (the request body's UTF-8 bytes) plus a
  configured template overhead (`llm.budgets.prompt_overhead_tokens`), at the highest rate of any
  pricing window. Every attempt (retries and repair turns too) reserves its own bound. Reconciliation:
  - usage known: the call is charged as reported, and an excess over the bound is logged as `llm.reservation_overrun`;
  - usage unknown: the call is charged the bound, with status `usage_unknown`;
  - failure after delivery (`LLMError.maybe_billed`): a `no_answer` row is charged at the bound;
  - failure before delivery: nothing is charged.

  `no_answer` rows are not counted as paid names by the Stage 37 cost estimate. Test-first
  (`tests/unit/llm/test_llm_reservation.py`, 36 tests). Five old assertions encoded the defect
  and were changed (Rule 1.6). Records: [Stage 24 worklog](../../stage-24-llm-gateway/worklog.md),
  `docs/llm.md` › Budgets. Commit `e5aa691`.
- **Item 2 (26, 29–34): Codex A4/A5, numbers bound to their meaning.** The shared grounding check
  (`src/atlas/agents/research/checks.py`) binds each number to its sign, unit (`%`, `pp`, `bp`,
  `x`), scale (`K`/`M`/`B`/`T`) and metric label (SMA/EMA, ATR, RSI, beta, percentile and the
  quant labels). The repair turn names every number at fault as written, and says what the cited
  items have. Two refinements were found on the recorded fixtures before the design was settled:
  - a number written without a unit takes the unit or scale its item declares in words (the
    FRED series of the macro fixture: "percent", "thousands", "millions USD");
  - quarter and half-year labels (`Q2`, `4Q23`) are periods, not numbers. This was the cause of
    JPM's `low_quality` fundamental and news reports.

  Binding to a structured metric reference in the schema was rejected: it would change every
  analyst's schema and every recording, for the same guarantee. Test-first (19 red), 99 tests in
  the two check files, and one changed assertion (it encoded the sign defect). Records:
  [Stage 26 worklog](../../stage-26-agent-framework/worklog.md). Commit `fbcd1e8`.
- **The bundles recorded again** (caused by item 2). Every non-quant grounding repair turn
  changed its text, so it would miss the cache. The re-recording was pre-registered in the Stage 36
  worklog before the runs (one run per ticker, no re-roll; new step `record_bundles.py
  rerecord`): the re-called analysts replayed their first answers and made only their new repair
  turn live, and the debate and the Director went live.
  - Every criterion was met for all three tickers. Every analyst now ends `ok`; before, JPM
    fundamental and news and XOM fundamental were `low_quality`.
  - Live cost: USD 0.0720 + 0.0785 + 0.0789 = **0.2294**.
  - The new theses, recorded and not tuned:
    - AAPL: LONG 0.45 → **LONG 0.55** (p50 +5% over 21, balance +1.00);
    - JPM: LONG 0.40 → **FLAT 0.25** (p50 0% over 21, balance +0.23);
    - XOM: FLAT 0.15 → **LONG 0.45** (p50 +2% over 63, balance +0.45).
  - The bundles were rebuilt and replay offline: every call is a hit at cost 0, and each thesis
    equals the live run's.
  - The Stage 30, 32 and 35 AAPL fixtures were rebuilt from the same run. Two
    recording-specific test assertions were adjusted (the Stage 36 worklog says why).
  - Commit `fbcd1e8`.
- **Item 1 (36): live sample, `BLOCKED`.** Pre-registered in the Stage 36 worklog before the
  names were picked. 18 names on 2026-11-24, picked by rule from the multi-factor score: six
  each from the bottom decile, the middle and the top decile. The first four in symbol order
  completed:

  | Name | Bucket | Thesis | Debate balance |
  |---|---|---|---|
  | ADI | bottom | **SHORT 0.60** (p50 −5% over 30) | −0.80 |
  | CL | top | FLAT 0.25 | −0.20 (technical analyst `low_quality`, discounted) |
  | EVRG | middle | FLAT 0.15 | +0.33 |
  | EXC | middle | LONG 0.30 (p50 +1.5% over 15) | +0.23 |

  From GD on, DeepSeek answered **HTTP 402 "Insufficient Balance"** (the account ran out of
  credit; nothing in the code). The other 14 names ended without a thesis and were not retried
  (stop rule). Spend USD 0.4201. On the four completed names:
  - direction mix: 1 SHORT, 1 LONG, 2 FLAT;
  - convictions: 0.15, 0.25, 0.30 and 0.60; 1 of 4 reaches 0.55 (1 of the 2 non-FLAT);
  - `low_quality`: technical analyst 1 of 4, the other analysts 0 of 4;
  - integrity errors: 0.

  Cost per name is about **USD 0.10, double the 0.045–0.05 assumed**. Even with credit, the
  USD 0.95 stop would have ended the run after about 9 names, and all 18 would cost about
  USD 1.8, above the USD 1.5 hard stop. As pre-registered, four theses are evidence, not a
  calibration: nothing about Stage 38's threshold is concluded from them. This is the first
  SHORT thesis ever recorded (ADI, a bottom-decile name), and it is the only one of the four at
  or above 0.55. Records: Stage 36 worklog,
  [`phase4-checkpoint-tier3-sample/summary.md`](phase4-checkpoint-tier3-sample/summary.md).
  Commit `f90e1af`.
- **Docs and fixture records brought in line.** The AAPL bundle README was rewritten: `_readme`
  had described the JPM/XOM folder layout, but AAPL's analysts and debate are the Stage 29–35
  fixtures. The JPM and XOM READMEs keep their earlier recording history: `_readme` had written
  the re-run's figures into the 2026-12-06 paragraph and dropped XOM's Tier 2 paragraph. The
  Stage 30 and 32 `run.json` files and READMEs and the Stage 35 README describe the new repair
  turns and debate. Also updated: `docs/research-director.md` and `docs/agents.md` (the theses,
  and the A4/A5 rule), and the dated note in [Stage 38's brief](../../stage-38-pod-framework/brief.md)
  (the recorded theses now: AAPL alone reaches 0.55; the sample is partial).
- **Spend, Tier 3 in all: USD 0.65** (re-records 0.2294 + sample 0.4201), within the approved
  about USD 1 and the hard stop of USD 1.5.
- **Checks after Tier 3** (`phase4-checkpoint-tier3-checks.sh`, keys unset, output `phase4-checkpoint-tier3-*.txt`): `uv run pytest -q` **8307 passed**, 87 deselected, exit 0; `make check` exit 0 (ruff clean, 671 files formatted, mypy no issues in 228 source files, 8304 + 3 timing passed); Verify of Stage 24 (`tests/unit/llm`) 401 passed; the analysts' Verify files 31 / 33 / 68 / 82 / 111 / 84; the two check files 99; debate 162; Stages 26 and 36 `tests/unit/agents` 2221 passed + the AAPL replay (LONG 0.55); `atlas research JPM|XOM --replay` exit 0 (FLAT 0.25, LONG 0.45); `make test-integration` 48 passed, 15 skipped; secrets scan of every file changed since `f45e97d` (gzipped exports decompressed) 0 hits.
- **Git:** committed as `phase-4 checkpoint: Tier 3` on `1c5e715`; the push, the fast-forward of `main` and CI are recorded in the [Stage 36 worklog](../worklog.md) (2026-12-10, last entry).
- **Owner's decision, 2026-12-10** ("Accept the 4 names; start Tier 4"): the 4-name result is accepted. Tier 3 item 1 is closed with 4 of 18 names; the other 14 are not run, and no further spend is made. Under the pre-registered rule, 1 of the 2 non-FLAT theses reaches 0.55, which falls between the 20% and 80% bounds, so the Stage 38 note stands. With n = 2 this is evidence only, not a calibration. Stage 38 therefore still asks the owner how to set its threshold, as its brief note says. Limits, stated plainly: n = 4 (2 non-FLAT) cannot judge the 0.55 threshold or the direction mix; the bottom decile is covered by one name only (ADI, the one SHORT; IR, KDP, MRNA, Q and WYNN failed), the top decile by one (CL), the middle by two (EVRG, EXC). Recorded as a Rule 1.4 waiver of the 15–20-name criterion (relayed the same day by the Tier 3 session in the owner's words: "Accept 4 names"). The fixtures question (whether ADI, CL, EVRG or EXC become fixtures) was answered later the same day: "Accept the 4 names, no fixtures" (owner, relayed the same day through the sessions of this checkpoint). None of the four becomes a fixture. **Tier 4 started.**

## 9. Done in this checkpoint (Tier 4)

Continued from [hand-off 7](../../../handoffs/2026-12-10-phase4-checkpoint-7.md). Rule 7.6:
- After hand-off 7 the Tier 3 session committed `786c14f`, records only (the Rule 1.4 waiver set out in full; the fixtures question as a Backlog item). It is pushed to the branch and `main`, and Tier 4 starts from it.
- CI on `ce9d24a` was cancelled by GitHub's concurrency rule ("a higher priority waiting request … exists"), not failed: `786c14f` superseded it.

Records only: no code, config, test or fixture changed. The Backlog lines in `PROGRESS.md` were brought up to date, each with a dated "Tier 4" note. Each line says what is done, what stays open, and the stage that meets the rest.
- **A1 (news stamps).** The main lake has been done since Tier 2 item 2.
  - New evidence: a read-only probe of the 9 recorded fixture lakes that hold news ([`phase4-checkpoint-tier4-fixture-news-stamps.py`](phase4-checkpoint-tier4-fixture-news-stamps.py), output `.txt` beside it). The fixture lakes were cut before the re-timing and are frozen inputs.
  - 6,366 of their 9,332 news rows carry a vendor update after `available_at`. Two of them would be invisible at their recorded cutoff once re-timed:
    - `alpaca-38582364` (Stage 31 AAPL slice) is in no recorded request, as the Codex audit found;
    - `alpaca-38540657` (JPM bundle: a Mastercard earnings-preview headline, published 04:54 UTC on 2024-05-01, vendor update the next day, empty summary) **is** in JPM's recorded news requests (first and repair turn). Neither answer cites it, so it reaches no report, debate or thesis.
  - Open: re-time a fixture's news slice when it is next re-recorded (JPM first). This joins the existing item for the next news re-record. Expected impact: low.
- **A7 (catalyst dates).** The rule has held on every recording since Tier 2 item 3. It fired once live, in the Tier 3 sample:
  - ADI's first answer dated a catalyst 2026-11-24 from an article that does not state that day;
  - the repair set the date to null.

  Still open, as before:
  - prose dates in the summary (a check change);
  - the prompt and docstring wording. It needs a news re-record, and Tier 3 replayed the news first answers, so the wording could not change then.
- **A8 (review status downstream).** The transport held live: CL's `low_quality` technical report is in the sample debate's `discounted_inputs`. The residual is narrowed against the code:
  - `MacroEconomist.cap_low_quality` caps a failed outlook's asset-view convictions and its risk appetite;
  - it keeps each view's direction and leaves every sector tilt uncapped.

  The first consumers are Stage 38 (the Fundamental L/S PM reads the sector tilts) and Stage 40 (the Global Macro pod reads the asset views). Each must read `low_quality` and keep failed directional content out of sizing. This is a code change, so it stays open, now pointed at Stages 38 and 40.
- **A9/A10 (cache and quant provenance).** Nothing has changed since Tier 1; the last change to these files is `60c1fa6`. The residuals now name their consumers, Stages 55 and 56:
  - the fund day syncs the lake in place, so it must invalidate the macro cache after a sync, or key entries by a data generation;
  - `QuantInputs` must carry the decision cutoff and each frame's provenance before any caller supplies undated frames itself.

Owner's answer to question (2), received during Tier 4 and relayed through the Tier 3 session: "Accept the 4 names, no fixtures". None of ADI, CL, EVRG or EXC becomes a fixture. The Backlog item is closed, and §8, the Stage 36 worklog, `verification.md` and a dated note at the end of hand-off 7 now say so. Nothing else changes: no top-up, no re-run.

Not done in Tier 4, and why. Every residual above needs code, a check change, or a live re-record, so each stays in the Backlog with its stage. Stage 38's brief was not edited (Rule 2A.1). The A8 residual for Stage 38 is raised with the owner in the Tier 4 report.
- **Checks** (keys unset; output in `phase4-checkpoint-tier4-*.txt`):
  - Rule 7.6 gate: `uv run pytest -q` **8307 passed**, 87 deselected, exit 0. It ran on `ce9d24a`, whose code is the same as `786c14f`'s.
  - On the Tier 4 tree: `uv run pytest -q` **8307 passed**, 87 deselected, exit 0;
  - `make check` exit 0 (ruff clean, 671 files formatted, mypy no issues in 228 source files, 8304 + 3 timing passed);
  - CI on `786c14f` success on both runs (48546815296 branch, 48546854518 `main`);
  - secrets scan of the changed files: 0 hits.
  - Not re-run, because only `Planning/` changed and no code, config, test or fixture did: `make test-integration` (48 passed on `983977e`), the stage Verify commands and the replays. No test reads the edited Planning records (`tests/unit/test_repo_docs.py` reads only `CLAUDE.md`, the pre-commit config and `docs/`).
- **Git:** committed as `phase-4 checkpoint: Tier 4` on `786c14f`. The push, the fast-forward of `main` and CI are in the [Stage 36 worklog](../worklog.md) (Tier 4 entry).

With Tier 4 the Phase 4 checkpoint (Stages 29–36) is complete. Next is Stage 38, whose brief note 1 needs the owner's word on the 0.55 threshold.
