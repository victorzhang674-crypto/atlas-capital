# Stage 40 — triage of mutation run 2's re-run survivors (parts 10–11, 2026-12-16)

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
- `EventDrivenPod.__init__` m36 (`_previous = ""`), `set_event_book` m3 (the same): re-read in part 11. `_start` reads
  `_previous` only when the book is at the draft's own day *and* `_previous_known` is true; a book with no day returns
  before that, and a book restored with a day has `_previous_known` false (it raises before the read). The one place
  that makes `_previous_known` true for a dated book, `draft`, sets `_previous` in the same statement. `""` is never read.
- `__init__` m37, `set_event_book` m4 (`_previous_known = None`): read only by `if not self._previous_known`, and only
  for a dated book, where the real value is `False`; `None` is falsy too.
- `triggers` m5 (`EventBook.empty(None)`): the book's `fingerprint` is read only by `require`, `to_dict` and
  `decide_events` (the next book), none of which `triggers` calls (`_world` and `_slate` read trades and names only).
- `_world` m21, m24, m25, m31, m33: replaced by the part-11 re-mutation of `_world` on the final code (run 3 below).

Light research (12; part 11 — each diff read against the code, run 1's part-7 reasons re-checked, not carried over):
- `_publisher` m22, m24 (`flags.get(name, None)` / `get(name)`): `bool(None)` is `False`, the real default.
- `_publisher` m25 (`flags.get(name, True)`): the default is never used. `_analyst_work` returns the report and its
  flag in one update (`{"analyst_reports": {name: …}, "low_quality": {name: low}}`), and `publish` runs only after
  `join` with no error, so every report's analyst has its flag.
- `build_light_subgraph` m3, m6 (`input_schema` `None` / omitted: the state schema): the subgraph is entered only by
  the fan-out's `Send`, whose payload is `symbol` and `as_of`, keys of both schemas; nothing else reaches it.
- `build_light_subgraph` m10 (`add_node(guarded(…))` without the name): `guarded` sets `run.__name__ = node`, so
  LangGraph names the node after the analyst, as before. (Part 7's guess, "three nodes named `run`", was wrong; the
  plain re-run shows the mutant passes, and the code shows why.)
- `build_light_subgraph` m41 (`add_node(_publisher(…))`): the publisher's function is named `publish`, the node name.
- `mermaid` m2 (`xray=2`): the subgraph has no subgraph of its own; the charts at `xray` 1, 2 and `True` are equal
  (checked in part 11 for the three-analyst and a one-analyst team).
- `run` m10, m20 (`cast(None, …)`): `typing.cast` does nothing at run time.
- `run` m49, m51 (`flags.get(symbol, None)` / `get(symbol)`): `run` reads the flags only for a symbol in `reports`, and
  `publish` writes a symbol's reports and flags in one update (an empty flag map for no reports), so the key is there.

Light research, killable (2; part 11):
- `build_light_research_graph` m38, m41 (the conditional edge's path map `None` / omitted). Part 7 said "the path map
  only draws": true for execution (the branch returns node names or `Send`s), **but the drawing is public output**:
  without the map `mermaid()` loses `prepare -.-> collect`, `prepare -.-> research:__start__` and
  `research:__end__ --> collect`, and draws `prepare --> __end__` (probed in part 11 with only that edge changed).
  Test: `test_light_research_edges.py::test_the_mermaid_chart_draws_the_fan_out_to_the_subgraph_and_collect`.

## Totals of the triage (run 2's 90 re-run survivors)
| module | survivors | killable (tests written) | equivalent | re-mutated (`_world`, run 3) |
|---|---|---|---|---|
| `global_macro.py` | 20 | 7 | 13 | — |
| `event_driven.py` | 56 | 7 | 44 | 5 (m21 = A10, m24, m25, m31, m33) |
| `light_research.py` | 14 | 2 | 12 | — |
| **all** | **90** | **16** | **69** | **5** |

The final plain round ([final/](final/), expected outcomes in [final/expected.txt](final/expected.txt)) runs the 85
non-`_world` survivors against the final tests: each killable one must exit 1, each equivalent one 0.

## Run 3: `EventDrivenPod._world` re-mutated on the final code (part 11)
[run-world.sh](run-world.sh) on `$TMPDIR/s40/mutcopy3` (`git archive` of `4a3d3bf`: [mutated-commit-part11.txt](mutated-commit-part11.txt),
[mutated-files-part11.sha256](mutated-files-part11.sha256)): **42 mutants (run 2 had 42 for `_world` too), 35 killed, 7
suspicious** ([run3/mutmut-run-world.txt](run3/mutmut-run-world.txt), [results](run3/mutmut-run-world.txt.results)). Plain
re-run of the 7 with the Event-Driven test files ([run3/classify-world-event_driven.txt](run3/classify-world-event_driven.txt)):
m3 killed; 6 survive.

`_world` reads events up to `calendar.offset(day, span + 1)`, `span = max(pre_event_sessions, drift_horizon_sessions) +
estimate_margin_sessions` (24 by default), and `Events.upcoming` keeps `as_of <= event_date <= end` (inclusive). Its
readers are `pre_event_candidates` (earliest reaction 1 to `pre_event_sessions` ahead), `drift_exit_by` (via
`post_event_candidates`: the session before the next earliest reaction, when it is before the drift horizon) and
`forced_exits` (the session before the earliest reaction is today or past). An event can matter only if its earliest
reaction is at most `max(pre, drift)` sessions ahead, i.e. its base session (BMO / unknown: on or after the date; AMC:
the next session) at most `span` ahead: dates up to session `span`. A date after session `span` has base ≥ `span + 1`.
- **m20 (`span - 1`) — killable**: an estimated BMO date exactly `span` = 24 sessions ahead (earliest reaction 21, the
  drift horizon) moves a drift short's exit to session 20; the mutant does not read it (exit 21). Test:
  `test_event_pod_edges.py::test_a_drift_short_exits_before_an_estimated_date_beyond_its_horizon[24]` (the A10 test,
  parametrized over 23 and 24 sessions; red on m20 in `mutcopy3`: `'2024-05-31' == '2024-05-30'`).
- m21 (`span + 2`): reads more dates after session `span + 1`; `upcoming_earnings` keeps each name's *first* event, so a
  later date only adds a name with no nearer one, whose base is beyond `span + 1`: no candidate, no earlier drift exit
  (the session before its earliest reaction is at or after the drift horizon), no forced exit. Equivalent. (The real
  `+ 1` is the same: one superfluous session, harmless; the code comment's reason, "a date on a non-session day", does
  not hold for an inclusive horizon. Noted, not changed: no behaviour depends on it.)
- m24 (`if names or True`): with no names it calls `view.events([], h)`, which reads no company events (probed: 0 rows on
  the event world, no error), and `upcoming_earnings(…, symbols=set())` is `{}`: the same empty `events`.
- m25 (`view.events(None, h)`): all names' events (blocked ones still dropped by the view), then `upcoming_earnings`
  keeps `names` only; the real call reads `names` less the blocked ones. Estimated dates are derived per symbol from its
  own 8-Ks. The same events.
- m31, m33 (`symbols` `None` / omitted): `view.events(names, h)` already returns only `names`' company events (and
  macro rows, which have no symbol and are dropped). The same events.
