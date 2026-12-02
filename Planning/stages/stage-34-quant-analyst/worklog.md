# Stage 34 — Quant analyst agent · Work log

Append entries in order. Record failures and dead ends as honestly as successes.

## YYYY-MM-DD HH:MM — <task or step>
- Did: …
- Ran: `<command>` → <result>
- Problems / fixes: …
- Next: …

## 2026-12-02 05:10 — Rule 0, gate check, plan
- Did: read Project.md, PROGRESS.md (current stage 34, NOT STARTED; Stage 33 DONE, ALL CRITERIA VERIFIED), the brief, spec §6/§7, roadmap row 34, and the code the agent stands on (Stage 19 risk model and store, Stage 22 alpha models, Stage 23 pairs, Stage 26 `BaseAgent`, Stages 30/32/33 analysts).
- Ran: `uv sync --group dev` (fresh worktree, `UV_CACHE_DIR=$TMPDIR/uv-cache-s34`) → exit 0 (~25 min, slow download).
- Ran: `uv run pytest -q` on the clean worktree at `413783d` → 6468 passed, 86 deselected, exit 0 in 8 min 49 s ([artifacts/gate-pytest.txt](artifacts/gate-pytest.txt)). Gate passed.
- Did: copied the template; wrote [plan.md](plan.md) (D1–D9, Tasks 1–10). No collision with the overall plan.
- Next: Task 1.

## 2026-12-02 06:10 — Task 1: config `agents.quant` (D8)
- Did: `QuantAnalystConfig` (`src/atlas/core/config.py`, `AgentsConfig.quant`, `StrictBool` import) and the commented `agents.quant` block in `config/fund.yaml`. Plan change: the crowding factor is the brief's fixed `momentum` style (a named constant), not a setting: config cannot import the risk model's style list, and the brief defines the proxy on momentum.
- Ran: `pytest tests/unit/agents/research/test_quant_config.py` → ImportError (red); after the code, with `tests/unit/core` → first `test_every_yaml_key_has_a_comment` failed (the `quant:` header line had no comment), fixed → 1107 passed.

## 2026-12-02 06:20 — Task 2: PEAD per-name helper (D2)
- Did: `LatestReaction` and `latest_reaction(view, symbol, calendar)` in `src/atlas/quant/alpha/pead.py`, exported from `atlas.quant.alpha`; `PEADModel.predict` now uses it (behaviour unchanged: the existing Stage 22 tests pass unchanged).
- Ran: 3 new tests → ImportError (red) → 76 passed. Dead end: a lake row with a null `car` is refused by the schema (`car` is non-nullable), so the helper's NaN branch is tested through a stub view.

## 2026-12-02 06:45 — Task 3: `QuantInputs` (D1, D7)
- Did: `src/atlas/quant/agent_inputs.py` (`QuantInputs`, `build_quant_inputs`, `load_quant_inputs`, `save`/`read`); test world `tests/unit/agents/research/quant_world.py` (Stage 30's bars + reactions + a hand-made risk model and factor returns in the Stage 19 store; dirty copy with rows after the cutoff); `qworld` fixture; tests in `tests/unit/agents/research/test_quant_inputs.py` (next to the world; the plan said `tests/unit/quant/`, which cannot import the world module).
- Process note (honest): the module was drafted before its tests; it was moved aside, the tests written and run red (`ModuleNotFoundError`), then restored.
- Problems / fixes: (1) `RiskModel.exposures` etc. are properties, not methods; (2) my dirty world wrote factor returns *before* the clean history's start (a world bug, it made dirty ≠ clean) — now only sessions after `LAST`; (3) pandas 3 reads a string index back as `StringDtype`: `read` restores `object` for the index; the round-trip test allows parquet's datetime unit change (s → ms) and checks the dates themselves.
- Ran: → 13 passed (with Tasks 1–2: 111 passed).

## 2026-12-02 07:30 — Task 4: the four tools and the deterministic summary (D3, D4)
- Did: `src/atlas/agents/tools/quant_tools.py`: `get_alpha_scores` (`qalpha:` multifactor + PEAD items), `get_factor_exposures` (`qrisk:`), `get_crowding` (`qcrowd:`, momentum vol 21 vs 252 sessions, ratio ≥ 1.5, momentum-exposure percentile ≥ 90%), `get_pair_relationships` (`qpair:<SYM>:<day>:<PARTNER>` / `:none`), `gap:<SYM>:<day>:<tool>` items, `quant_summary` (`qsum:` item + the three deterministic signals), `prefetch`, `QUANT_TOOLS`. Numbers are rounded once where computed; text and signals use the same values (a value rounding to zero is written `+0.00`). Evidence ids use the partner symbol, since `~` (in pair ids) is not an evidence-id character.
- Tests: `test_quant_tools.py` (22: hand-computed risk of UPP — total 41.4%, factor 26.6%, specific 31.7%, share 41.3%, contributions momentum +16.3%, market +14.7%, Industrials +5.9% — checked numerically before writing; PEAD fresh/older/decayed/none/non-member; crowding on/off/no-spike/gaps; pairs long/short/flat/none/gap; summary LONG/SHORT/FLAT edges, cut at 1, no model, zero confidence, -0.00; prefetch order; tools; inputs checks), `test_quant_tools_pit.py` (5 symbols: dirty == clean, all items before the cutoff). `pairs_table` moved into `quant_world.py`.
- Ran: red (`ImportError`) → 34 passed first run; then ruff format (5 files), ruff (2 fixes: `__all__` order, a test assertion), mypy (11 `float(Series|Any)` errors → `_f` helper) → `make test` → 6529 passed + 3 timing passed, exit 0 ([artifacts/part1-make-test.txt](artifacts/part1-make-test.txt)); ruff, format, mypy clean.
- Next: context guard at 60% → commit part 1, hand-off 1, continue in a new chat from Task 5.

## 2026-12-02 11:20 — Part 2 start: Rule 7.6 check (new chat, hand-off 1)
- Did: read Project.md, PROGRESS.md, hand-off 1, brief, plan, worklog. State matches: branch `claude/stage-34-planning-audit-a021cd`, HEAD `9174c41` "stage-34 (part 1): …", `git status` clean.
- Ran: the part-1 tests (`test_quant_tools.py`, `test_quant_tools_pit.py`, `test_quant_inputs.py`, `test_quant_config.py`, `tests/unit/quant/alpha`) → 137 passed. CI on `9174c41939e1…` (public API): run 46866287124 in progress at 11:20 (checked again before the part-2 push).
- Note: PROGRESS.md still says Stage 34 `NOT STARTED` (part 1 did not update it); set to `IN PROGRESS` with this part's commit.

## 2026-12-02 11:45 — Task 5: the exact-number validator and the signal check (D5)
- Did: `src/atlas/agents/research/quant.py`: `signed_numbers` (sign rule of D5(b); tags and ISO dates left out), `misstated_numbers(text, evidence, *, tagged_only)` (a sentence's numbers against the signed numbers of the known items it cites; a date in the evidence counts as its year; `tagged_only` leaves sentences with no known tag to the uncited-number and citation checks), `exact_number_problems` (the repair text), `signal_problems(signals, summary)` (D5(a)). The plan's "quant_summary hand-computed" tests were written in Task 4 (`test_quant_tools.py`), so this task did not repeat them.
- Ran: `pytest tests/unit/agents/research/test_quant.py` → `ModuleNotFoundError` (red) → 39 passed.
- Test-world fix (my test, not the code): the first `qb` evidence said "3 sessions", so an unsigned `3.00%` for a CAR of -3.00% matched the session count. Matching is by value (as Stage 29's check; documented in the module docstring): a number equal in value to any number its cited items state passes. Evidence changed to "4 sessions"; the limit is an audit item (Task 9).

## 2026-12-02 12:20 — Task 6: `QuantAnalyst`, its prompt and the enforcement (D4–D6)
- Did: `QuantAnalyst(BaseAgent[AnalystReport])` (`quant_analyst`, quick tier, the four `QUANT_TOOLS`), `quant_registry()`, prompt `src/atlas/agents/prompts/quant_analyst.j2` v1 (the technical prompt's structure and partials; five sections; the exact-number rule with examples; signals copied from the `qsum:` item; the no-alpha cap), `prepare` (given `inputs["quant"]` checked for type and day before any LLM call; absent → `build_quant_inputs(view)` once per run with `NOT_GIVEN` as the risk-model and factor-return reason), `gather` = `quant_tools.prefetch`, `check_output` (ticker/as_of/analyst, `SECTIONS`, uncited numbers, `signal_problems`, the no-alpha confidence cap), `check_evidence` (`exact_number_problems`), `finalize_with_evidence` (signals always the deterministic ones; a summary with any misstated or untagged number → `fallback_summary` of the prefetch, each section from its items' own sentences, each tagged; risks with such a number dropped; no-alpha cap). Exported from `atlas.agents.research`; golden prompt `tests/unit/agents/research/golden/quant_analyst_prompt.txt` (`ATLAS_UPDATE_GOLDEN=1`, read through: correct).
- Ran: red (`ImportError: QuantAnalyst`) → first run 41 passed, 1 failed (my test expected the label `quant_analyst@v1|`; the framework's is `quant_analyst.j2@v1|`), then 3 failures, all test mistakes: (1) a repair quote is cut at 120 characters, so the asserted text was beyond it; (2) two no-inputs tests cited ids the run does not show, which is the citation repair (`evidence_repair`), not scripted; (3) my "rounded" example `+5.7%` for `+5.70%` is the same value and passes, correctly → changed to a real rounding (`1.79` → `1.8`).
- Quality improvement found while doing (1): the repair text quotes a sentence cut at 120 characters, so the model may not see which number is wrong. `exact_number_problems` now names each listed sentence's unstated numbers ("(not stated: 5.7)"), at most 5 sentences, then "and N more". Test-first: 3 tests red → green.
- Ran: `pytest tests/unit/agents/research/test_quant.py` → 70 passed; `pytest tests/unit/agents -n 4` → 1434 passed; `ruff check`, `ruff format --check` (573 files), `mypy src/atlas` (201 files) clean. Two RUF001/2 fixes: the minus sign U+2212 is written `−` in code and named in the docstring.

## 2026-12-02 12:45 — Task 7: pre-registration (written before any recording)
- **Pre-registered criterion (plan D9):** the recorded live report of `QuantAnalyst` on AAPL as of 2024-05-01 (DeepSeek quick tier, `QuantInputs` from `load_quant_inputs` on the main lake, prompt `quant_analyst.j2@v1`) **passes the number validator with status `ok` (no fallback)**: `out.trace.status == "ok"`, `out.problems == ()`, `misstated_numbers` finds nothing in the summary and the risks against the run's evidence, and the summary is the model's (not `fallback_summary`). If the first live answer fails it, that result is recorded as it is (no re-roll until it passes); a prompt or tool change would be a new, separately logged attempt.
- Plan for the fixture: `artifacts/record_quant.py` steps `inputs` (`load_quant_inputs` on the main lake → the fixture's `quant/` via `QuantInputs.save`), `fixture` (`atlas data slice` of AAPL and SPY, tables `instruments,index_membership,earnings_reactions,prices_daily,corporate_actions`, since 2023-01-01: what the prefetch reads through the view with given inputs, plus the rows the quality report behind `view.blocked` reads), `compare` (AAPL's prefetch on the main lake and on the fixture, same `QuantInputs`: equal), `live`, `export`.

## 2026-12-02 13:10 — Task 7 (in progress): the `inputs` step; Task 8 docs; context guard → hand-off 2
- Did: `artifacts/record_quant.py` (steps `inputs`, `fixture`, `compare`, `live`, `export`, as Stage 30's script). Ran step `inputs` on the main lake ([artifacts/fixture-inputs.txt](artifacts/fixture-inputs.txt), exit 0): `load_quant_inputs` in 16.7 s, nothing blocked; 494 names scored (weights quality 0.62, reversal 0.38, the others 0; fixed), horizon 21, universe sp500; risk model of 2024-04-30 (518 names, 20 factors); factor returns 2017-01-03..2024-04-30 (1,843 sessions x 20); 18 pairs; nothing missing. Saved to `tests/fixtures/recorded/stage-34-quant-aapl-2024-05-01/quant/` (0.52 MB) and read back.
- Did (Task 8, part): `docs/agents.md` section "The quant analyst" (inputs, tools table, pre-summary, validator, enforcement). The "Recorded run" paragraph waits for the live run. `pytest tests/unit/test_repo_docs.py tests/unit/agents/test_agents_package.py tests/unit/agents/research/test_quant.py` → 77 passed.
- Context guard at 60% → committed part 3, wrote [handoffs/handoff-2.md](handoffs/handoff-2.md), continuation chat started (Rule 7).
- Next: Task 7 steps `fixture`, `compare`, `live`, `export`, then the replay test.

## 2026-12-02 11:45 — Part 4 start: Rule 7.6 check (new chat, hand-off 2)
- Did: read Project.md, PROGRESS.md, hand-off 2, brief, plan, worklog. State matches: branch `claude/stage-34-planning-audit-a021cd`, HEAD `27fe81c` "stage-34 (part 3): …" = `origin/…`, `git status` clean.
- Ran: `pytest test_quant.py test_quant_tools.py test_quant_inputs.py` → 104 passed.
- CI (public API, by full SHA): `27fe81cc41ff…` run 46869450768 completed **success**; `8d3b2935…` run 46868895305 and `9174c419…` run 46866287124 completed `cancelled` (superseded by the newer pushes to the same branch; 46866287124's only non-success step is `make test-integration` cancelled). The latest run, which holds both commits, is green.

## 2026-12-02 11:50 — Task 7: recorded fixture (D9)
- Ran `record_quant.py fixture` → exit 0: AAPL + SPY slice, 717 rows (corporate_actions 10, earnings_reactions 38, index_membership 1, instruments 2, prices_daily 666), 0.05 MB ([artifacts/fixture-slice.txt](artifacts/fixture-slice.txt)).
- Ran `compare` → **equal items: 6 of 6** (main lake 0.9 s, fixture 0.0 s, nothing blocked) ([artifacts/fixture-compare.txt](artifacts/fixture-compare.txt)).
- Ran `live` (DeepSeek `deepseek-flash`, quick tier, prompt `quant_analyst.j2@v1`, tools v1) → exit 0 ([artifacts/live-run.txt](artifacts/live-run.txt)): status `ok`, 1 LLM call, 3,447 + 1,180 tokens, USD 0.0012, 9.3 s, cited all 6 items, problems []. **Pre-registered criterion met on the first answer**: `misstated_numbers` empty on the summary and on each of the 5 risks, fallback summary used: False. Signals quant_score LONG 0.60, factor_risk_notes FLAT 0.47, crowding_flag FLAT 0.00 (the deterministic ones).
- Ran `export` → 1 cache entry ([artifacts/fixture-export.txt](artifacts/fixture-export.txt)). Fixture 624 KB. Secret scan: every non-empty key of the main `.env` (DEEPSEEK, ALPACA ×2, FRED, SEC_USER_AGENT) absent from the fixture and the artifacts; no `Bearer`/`Authorization`/`sk-` strings.
- Test-first: `test_the_recorded_aapl_run_replays_offline` (test_quant.py) written first → `ModuleNotFoundError: recorded_quant` (red); then `tests/unit/agents/research/recorded_quant.py` (`FIXTURE`, `SYMBOL`, `AS_OF`, `recorded_inputs()`) → 1 passed. It asserts: no keys, `OfflineProvider`, output == `expected_report.json`, prompt version, calls == cache hits, cost 0, status ok, problems (), citations ok, `misstated_numbers` empty on summary and risks, no uncited number, all five sections, summary ≠ `fallback_summary`, signals == `quant_summary(...).signals`, `signal_problems` empty.
- Added `tests/unit/agents/research/test_quant_live.py` (`llm`-marked, as Stages 29–33): whatever the status, the report states only the tools' numbers and carries the deterministic signals. Ran it once live → 1 passed, status ok, USD 0.0008 ([artifacts/live-test.txt](artifacts/live-test.txt)); without `-m llm` → 1 deselected.
- Fixture `README.md` written (as Stage 30's).
- Reading of the answer (audit input): the summary calls the composite "driven by quality +2.81 and reversal -1.02 against momentum -1.50": reversal's -1.02 at weight 0.38 pulls the composite down, and momentum's weight is 0. The numbers are exact; the reading of them is loose. Taken to the audit (A-item on component contributions).

## 2026-12-02 12:00 — Task 8: docs and records
- Did: `docs/agents.md` quant section: the validator's value-matching limit (numbers, not reasoning) and the "Recorded run" paragraph. Package exports were already in place (`atlas.agents.research.__all__` has `QuantAnalyst`, `quant_registry`; `test_agents_package.py` passes).
- Did: PROGRESS.md Backlog: (Stage 34 → 35/38) graph wiring with one `QuantInputs` per day; (Stage 34 → 29/34) the value-matching limit; (Stage 34 → 32/33) the repair text naming unstated numbers vs the shared check; the Cursor-audit M4 item notes Stage 34's stricter `check_evidence`.
- Ran: `pytest tests/unit/test_repo_docs.py tests/unit/agents/test_agents_package.py` → 7 passed.
