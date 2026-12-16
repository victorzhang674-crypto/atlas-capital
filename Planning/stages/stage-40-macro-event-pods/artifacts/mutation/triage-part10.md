# Stage 40 — triage of mutation run 2's re-run survivors (part 10, 2026-12-16; in progress)

Run 2 on `a341ef8` ([run2/mutmut-run.txt](run2/mutmut-run.txt)): 3,229 mutants, 2,990 killed, 6 survived, 233 suspicious.
Plain-process re-run of the 239 (233 + 6) on `$TMPDIR/s40/mutcopy2` with each module's test files, the registry
tests and the part 7-9 edges files ([classify-by-module.sh](classify-by-module.sh); outputs
`run2/classify-recheck-<module>.txt`; harness validated on one killed mutant per module, chat-10 worklog):

| module | re-run | killed | survive |
|---|---|---|---|
| `global_macro.py` | 52 | 32 | 20 |
| `event_driven.py` | 150 | 94 | 56 |
| `light_research.py` | 37 | 23 | 14 |
| **all** | **239** | **149** | **90** |

Survivors: [run2/recheck-survivors.txt](run2/recheck-survivors.txt). Mutant numbers below are run 2's (A7-A9 shifted some
of run 1's numbers: run 1's reasons were re-checked against each diff, not carried over by number).

## Killable: tests written in part 10 (pass on the final code; that each fails on its mutant: final plain round, part 11)
- `GlobalMacroPM.prepare` m21 (`strong_trend` not passed: `macro_evidence`'s default 0.5 equals the config's) —
  `test_global_macro_text_edges.py::test_the_pm_labels_trends_by_the_pods_strong_trend` (0.75).
- `hedge_correlations` m21, m23 (`std() == 1` for `== 0`) — `test_global_macro_edges.py::test_only_a_flat_series_has_no_correlation_not_a_unit_volatility_one`
  (returns `[-1, -1, 0, 1, 1]`: sample std exactly 1.0). Run 1 called the flat-series mutants equivalent; these two are not.
- `etf_trends` m32, m34 (`last.get(t, None)` / `get(t)`) — `test_global_macro_edges.py::test_an_etf_blocked_by_data_quality_has_no_vol_and_is_ineligible`.
  **Run 1's reason was wrong**: `compute_features` leaves a blocked symbol out, so its column is missing and the
  mutants raise `TypeError` where the real code gives NaN. (The pod itself never lists a blocked ETF: `view.universe`
  drops it, and a held one is exited by the mandate as outside the universe; the test pins that too.)
- `GlobalMacroPod.draft` m72 (`error = ""`; run 1's m72 was another line) — `test_global_macro_edges.py::test_without_a_failure_the_pm_error_is_none`.
- `trend_view` m14 (`min(2.0, …)`): `TrendRow` does not bound its blend — `test_global_macro_edges.py::test_a_fail_safe_view_caps_its_confidence_at_one`.
- `post_event_candidates` m38, `decide_events` m51, m56 (tolerance-shifted bounds) —
  `test_event_edges.py::test_a_confidence_exactly_at_the_shifted_floor_is_a_candidate`, `::test_an_open_exactly_at_the_gross_bound_plus_its_tolerance_is_allowed`,
  `::test_a_conviction_exactly_at_the_shifted_floor_opens` (each asserts its float precondition).
- `EventDrivenPod.draft` m139 (`held=` dropped: the mandate then adds the exit with an `exit_added` clip) —
  `test_event_pod_edges.py::test_a_held_name_outside_the_event_book_is_exited` now also asserts no clip.
- `EventDrivenPod.draft` m41, m42 (`or "failed"`): `LightResearch` allows a failed symbol with no error record —
  `test_event_pod_edges.py::test_a_failure_without_errors_and_a_name_without_reports_say_so` (stub light run).
- `EventPM.prepare` m29 (`margin` not passed; default 3 = config's) — `test_event_text_edges.py::test_the_pm_shows_the_pods_estimate_margin` (5).
- **A10** `EventDrivenPod._world` m21 (`span + 2`): run 1's reason ("an event beyond `span + 1` sessions affects no
  rule") was wrong. A drift short with unconfirmed borrow exits before the next *earliest* reaction, which for an
  estimated date is `estimate_margin_sessions` earlier: an estimated date 22-24 sessions ahead can pull the exit
  inside the 21-session drift horizon, but `span = max(pre + margin, drift)` did not read it, so the short's
  recorded `exit_by` (event book, PM prompt) was the drift horizon. `forced_exits` re-reads the events daily and
  would still close it on time on a daily run, so no short was held through a reaction then; the recorded exit was
  wrong. Red: `test_event_pod_edges.py::test_a_drift_short_exits_before_an_estimated_date_beyond_its_horizon`
  (BAC estimated 23 sessions ahead, BMO: `exit_by` session 19, was 21). Fix: `span = max(pre, drift) + margin`.
  `_world` changed after run 2: its mutants must be re-generated on the final code (part 11).

## Equivalent (each checked against its diff and the final code)
Global Macro (13):
- `_held_text` m9, `_trend_label` m10, `GlobalMacroPM.prompt_inputs` m38: `>= 0` for `> 0` inside a branch that
  already excluded side 0 (`if not item.held_side` / `trend.side == 0` return first).
- `_item_text` m5 (`rpartition`): the label is `"<strength> <direction>"` (one space) or `"flat"`, and `"flat"` is not
  split for its use (side 0 → "flat").
- `decide_macro` m65 (`side >= 0`): reached only when `against_strong_trend` is true, which is false for side 0.
- `hedge_correlations` m10 (`astype(None)`: pandas resolves it to float64, Stage 39), m19 (`and` for `or`: one flat
  series gives a NaN correlation, stored as None by `math.isfinite`).
- `GlobalMacroPM.prompt_inputs` m17 (`kinds` omitted): `RECALLED` = ("lesson", "episode") and the default
  `MEMORY_KINDS` = ("episode", "lesson"); recall only tests membership.
- `etf_trends` m18, m22 (all registered features), m25 (`history=2`), m23 (`history` omitted = 1): `vol_63d` is the
  sample std of the last 63 returns; more bars read change no window, and the last row is the same.
- `GlobalMacroPod.draft` m21 (`corrs = None`): `build_macro_slate` reads `hedge_corrs` only for a listed hedge that is
  a member, and then `hedges` is non-empty and `corrs` assigned.

Event-Driven (checked so far; the `_world` mutants are re-done in part 11):
- `sessions_ahead` m1 (`<`): `sessions(next_session(d), d)` is empty (checked on 3 days): 0 either way.
- `upcoming_earnings` m11, m12 (`itertuples(index=None/True)`): fields are read by name.
- `event_book_fingerprint` m10-12, m15-17 (`model_dump(mode=None/"XXjsonXX"/"JSON")` = python mode): both configs dump
  only ints, floats and strings: equal JSON (checked on the default and a non-default config).
- `drift_exit_by` m16, m17, `post_event_candidates` m44, m45, m48, m52, m53, `forced_exits` m7, m8, m16, m17,
  `decide_events` m119, m120, m148, `_post_text` m31, `_live_text` m6, `event_problems` m42, `PreCandidate.exit_for` m3:
  the side is ±1 there (`EventTrade` refuses a zero weight; `PostCandidate.side` is `1 if car > 0 else -1`; the
  candidates' side is ±1 and car 0 is skipped first; `drift_exit_by`'s one caller passes ±1; the rules read side only
  through `< 0`).
- `event_evidence` m49, m51 (`history.get(s, None)`): `_pre_text` tests `if cars:`; `None` and `()` give the same text.
- `EventPM.prompt_inputs` m31: as Global Macro's m17.
- `EventDrivenPod.draft` m168, m171 (`getattr(r, "low_quality", None)`): `LightResearch.reports` holds `ResearchReports`,
  which always has `low_quality`.
- `_World.cars` m8 (`or True`): an empty reactions read still has `REACTION_COLUMNS` (`car`): `[]` either way.
- `_World.reaction` m3, m6 (calendar `None`): `latest_reaction` builds `TradingCalendar(config=view.config.calendar)`,
  the pod's own calendar.
- `_World.reaction_row` m3, m5, m6 (`n` None / default / 2): newest first; row 0 is the same.
- `_World.shortable` m5 (`None` for `False`): every read is a truth test (`not s`, `s and …`, `bool(…)`).
- `EventDrivenPod.__init__` m36, m37, `set_event_book` m3, m4, `triggers` m5: as run 1 (`_previous` / `_previous_known`
  read only at the book's own day, the empty book's fingerprint unread in `triggers`) — to re-read in part 11.
- `_world` m24, m25, m31, m33: re-done on the final code in part 11.

Light research (14): not yet triaged (part 11).
