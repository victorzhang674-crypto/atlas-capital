# Stage 39 mutation run — triage of the 252 survivors (part 6, 2026-12-13; working notes)

The run: mutmut 3.8.1 on `63d3142` (module hashes in `mutated-files.sha256`, unchanged since
`e4130f6`), 2,068 mutants of `systematic.py` and `statarb.py`: **1,804 killed, 12 timeout
(detected), 252 survived, 0 suspicious** (`mutmut-run.txt.results`; diffs in
`survivor-diffs.txt`). Part 6 wrote `tests/unit/agents/pods/test_systematic_edges.py` and
`test_statarb_edges.py` (41 tests, all pass on the final source) for the survivors judged
killable below. **Not yet done:** re-run every survivor against the new tests (classify.sh,
plain processes), confirm each "killable" is killed and each "equivalent" survives, then write
`mutation-summary.md` (format of Stage 38's).

## Judged killable — test written (expected killed)
systematic: `sector_quotas` m4, m37, m54, m65 · `_group_of` m15 · `_pick_side` m76, m79, m82,
m83, m84, m112 · `select_book` m5 (object frame), m32, m139 · `journal_fingerprint` m2, m3,
m7, m8, m14, m15, m17–m21, m25, m26 · `_clean_entry` m2, m4–m6, m12, m20, m25, m26, m28, m29,
m31, m32, m37, m39 · `SignalJournal.trim` m5 · `journal_ic_history` m9, m13, m15, m16, m18 ·
`merge_ic` m6, m8–m11, m13, m18, m20, m22, m23 · `__init__` m16 · `_ic_stats` m49, m54, m61,
m62, m70, m72, m82, m83, m84 · `draft` m5, m6, m13, m16, m202 · `_details` m11–m13, m44, m45 ·
`_rationale` m2 · `systematic_factory` m6, m13.
statarb: `PairEvent.as_dict` m1–m8 · `_check_pvalue` m5, m6 · `LivePair.__post_init__` m8 ·
`book_fingerprint` m3, m4, m6, m7, m11–m13, m17, m18 · `_float_or_none` m1 · `_pair_to_dict`
m29, m30 · `_nan` m1 · `_pair_from_dict` m53 · `PairBook.to_dict` m11, m32, m34 ·
`PairBook.from_dict` m5, m9, m18, m25, m32, m36–m38 · `_Panel.of` m2, m4–m6, m11, m19 ·
`_test_pvalue` m5, m8 · `_no_data` m1, m7, m14 · `_advance` m19, m25, m39, m43, m106, m115,
m139, m151, m152, m165–m168, m170, m172, m173, m176, m177 · `StatArbPod.__init__` m15 ·
`set_pair_book` m3 · `draft` m5, m6, m28, m31–m40, m79, m114, m115 · `_replay` m8, m62 ·
`_details` m50, m51 · `_rationale` m1–m7.

## Judged equivalent (reason to be checked against each diff when writing the summary)
- `zip(..., strict=None/False/omitted)` where both sides come from one frame (same length):
  `_pick_side` m25, m29, m30, m41, m44, m45; `select_book` m106, m109, m112, m117, m120, m123;
  `SignalJournal.to_dict` m11, m14, m15, m18, m21, m22; `draft` m72, m75, m81, m86, m89, m95.
- dtype `None` on data already float64: `_pick_side` m2, m8, m14 (only called by
  `select_book`, which casts); `draft` m76, m90 (the model's frame is float64);
  `SignalJournal.from_dict` m5 (the constructor casts every entry to float64).
- pandas lower-cases `orient`: `from_dict` m11 (`"INDEX"`), `_ic_stats` m37.
- `model_dump(mode=None/"XXjsonXX"/"JSON")`: python and JSON dumps of `AlphaMultiFactorConfig`,
  `FactorsConfig`, `StatArbConfig` serialise alike (checked: equal JSON):
  `journal_fingerprint` m4–m6, m9–m11; `book_fingerprint` m8–m10.
- `sector_quotas` m35 (`and`): total 0 implies target 0; with target 0 and total > 0 the loop
  adds nothing (left <= 0) and floors are capped at 0 — same output.
- `_group_of` m9 (`or True`): `Series.get` of a missing key is `None` anyway.
- `_pick_side` m73 (`>=`): with `len(kept) == total` the trim removes `order[:0]`, nothing.
- `select_book` m52, m57, m58: a `PodBook` side is never 0 (zero weights refused); m76, m95
  (`sign` ±2): sign only multiplies (`sign*e > 0`, `-sign*key`), same orders.
- `_ic_stats` m86 (`used == 1.0`): used 0 means mean <= 0 so t <= 0 (or NaN) and the formula
  gives 0 anyway; used 1.0 needs every IC = 1, a constant series whose t is NaN -> 0 either way.
- config `None` where the default is the same settings: `draft` m12, m15 (`component_frame`
  defaults to the view's multifactor, equal to the pod's after the fingerprint check), m38,
  m41, m51, m53 (model `config` / `weights(view, None)` fall back to the same `cfg`).
- factor store passed to `MultiFactorModel` (`draft` m40, m43): the pod calls
  `predict_components`, which never reads the store (only `predict` does).
- `journal_ic_history` m52 (`method` omitted): `ic_history`'s default is `"spearman"`.
- calendar config `None` (`journal_ic_history` m2, `_ic_stats` m32, `StatArbPod.draft` m12):
  the default `CalendarConfig` and the view's give the same sessions for every date inside both
  ranges (default 2000–2030); differs only for dates outside — to be stated as "equivalent in
  the supported range" or killed with a narrower calendar if feasible.
- `LivePair.__post_init__`, `_advance` m69 (pvalue omitted): the default is NaN, the same value.
- `_advance` m133 (`lo = None`): `latest_zscore` uses the last `n` values only.
- `_Panel.rows_before` m5: `searchsorted`'s default side is `"left"`.
- `StatArbPod.draft` m49 (`assert ... or ...`): reached only when `start` and its day are set.
- `StatArbPod._details` m47: a book after any advance has `formed` set.
- `_replay` m10 (one more history row), m20–m29, m34, m40 (the no-member branch's empty frame
  shape): the extra row lies before every formation / re-test / z window; with no members there
  are no pairs and the outputs are the same — confirm by the re-run.
