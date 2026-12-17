# Stage 41 — Views → Black-Litterman posterior · Verification evidence

Fill this in **only** with output from commands actually run in this stage's final chat (Project.md Rule 1). Save full raw outputs under `artifacts/` and quote the key lines here.

#### Known gaps (running list; resolve before any DONE claim)
- [ ] **R3(c) NOT MET (plan R3(c); Decisions log 2026-12-16):** the paper's printed optimal weights w* could not be obtained from any citable source, so the printed-table check is not done. Substitutes in place: P pinned by the paper's own text, and a computed-w* regression test labelled "computed from the paper's inputs; printed table not obtained". Needs the owner to supply the printed table or waive R3(c) (Rule 1.4).

#### Task 8 — real-lake smoke run (executor part 3a; run 1 `a747ef7`, run 2 `87ece96`; decisions D10 and D11)
Run 1 is kept unedited in `artifacts/smoke/run1/`, run 2 in `artifacts/smoke/` (`report.txt`, `summary.json`, `run.log`; `summary.json` judgement: "accepted by orchestrator decision D11"; no number was edited). Lake read only, fingerprint before = after. Thresholds as pre-registered; none edited.
- **T3 passes** on all four runs of both days (sector part sums ≤ 3.3e-16; |w′Σp| relative ≤ 1.4e-15 for every `total` and `sector_relative` row). **S1 passes** (about 1e-17: the stock pods together and each alone carry no market information). T1's β correlation passes (−0.062 on 2021-06-07; 0.272 on 2020-03-23). S2 passes on 2021-06-07 (−0.219).
- **FAILED as pre-registered, accepted by D11** (plan error by the orchestrator, not a code defect; see `docs/black-litterman.md` § Cross-pod coupling):
  - **T1 mean, 2021-06-07:** +1.87% (limit 0.5%; run 1 +1.99%). Reason: the zero-sum identity of hedged alphas: Fundamental alone, no-view mean −2.12% equal-weighted, −0.30% cap-weighted, viewed Σw·Δμ +0.18% = −(no-view −0.18%), views cover 39.5% of the caps.
  - **T2, 2021-06-07:** +3.55% in both modes (limit 1%; run 1 +2.92% / +2.52%). Reason: BL reconciling the stock pods' relative views with the Global Macro pod's absolute ETF views; market move macro alone +2.10% / −4.03%, all pods +5.79% / −0.49%, difference +3.69% / +3.54%. It depends on the macro rows being present, not on the macro Q (identical in both modes). 2020-03-23 passes (+0.56%).
  - **S2, 2020-03-23:** corr +0.445 (limit 0.3). Reason: sector and style spillover with w′Δμ = 0 exactly and no-view means of −0.26% equal-weighted / +0.05% cap-weighted; hedged rows guarantee w′Σp = 0, not zero correlation with β.
- R10 corrected (D11): a pod's `source_contributions` entry is its share of the joint posterior, including cross-pod coupling.

#### Task 8 status
Done by orchestrator decision D11 (plan § Amendment v2.2): T3, S1 and the other checks pass; T1's mean (2021), T2 (2021) and S2 (2020) are recorded FAILED as pre-registered and accepted, with their mechanism (above). Run 1 and run 2 are both kept.

#### Verification evidence — Stage 41 — 2026-12-17
All runs on commit `851f9ae`, a clean `src/`, `tests/`, `config/`, `docs/` (executor part 3b).
- Commands run (this part):
  - `uv run pytest tests/unit/portfolio/test_black_litterman.py -q` (brief's Verify) → 153 passed · raw: artifacts/verify-black-litterman.txt
  - `uv run pytest -q` → 9438 passed, 0 failed, 92 deselected (live/llm), exit 0, 732.9 s · raw: artifacts/pytest-full.txt (gate before the stage: 9139)
  - `make check` → exit 0: `ruff check .` All checks passed! · `ruff format --check .` 726 files already formatted · `mypy src/atlas` Success: no issues found in 240 source files · pytest 9435 passed + 3 timing passed · raw: artifacts/make-check.txt
  - `make test-integration` → 53 passed, 15 skipped, exit 0 · raw: artifacts/make-test-integration.txt
  - Coverage (line + branch) `black_litterman.py` 362/362 and 106/106, `views.py` 110/110 and 40/40; the new config code (`BlackLittermanConfig`, `PodConfig.view_basis`) and contract code (`ExpectedReturns`) have no missing line or branch · artifacts/coverage/
  - Mutation testing (mutmut 3.8.1) of `views.py` and `black_litterman.py` → 1,275 of 1,336 detected (95.4%), 61 equivalent with reasons, 0 killable survivors · artifacts/mutation/mutation-summary.md
  - Real-lake smoke run (Task 8, in-sample, read-only lake) → see the Task 8 block above (D11)
- Acceptance criteria:
  - [x] "Matches the reference example within 1e-6" — evidence: `test_black_litterman.py::test_posterior_matches_mpmath_within_the_acceptance_tolerance` (μ, M, Σ_BL against mpmath at 50 digits, 1e-6 and in fact 1e-12), `::test_the_two_independent_references_agree` (mpmath vs PyPortfolioOpt), `::test_equilibrium_returns_match_the_printed_ones` (π to the printed 0.1 pp), `::test_p_is_pinned_by_the_papers_own_text`, `::test_omega_is_the_papers_diagonal`, `::test_optimal_weights_two_views_regression` and `::test_optimal_weights_first_view_only_regression` (computed w*; the printed w* table is not obtained, see Known gaps, R3(c))
  - [x] "contributions sum correctly" — evidence: `test_black_litterman.py::test_contributions_sum_to_mu_and_name_every_source` (sources sum to μ within 1e-12), `::test_a_pods_own_mu_equals_mu_minus_the_other_pods_and_the_clip`, `::test_spillover_to_a_name_without_a_view_equals_gain_times_the_surprise`, `::test_the_clipped_names_are_exactly_those_with_a_clip_term`; the contract's own check in `tests/unit/core/types/test_types_expected_returns.py` (sum within 1e-9, a `prior` entry per name)
  - [x] Brief task 1 (BL maths against the textbook example) — evidence: the tests above, plus `test_without_views_the_weights_are_the_market_over_one_plus_tau`, `test_gain_form_equals_the_precision_form_on_a_fixed_problem` and `_on_random_problems`, `test_the_view_tilt_lies_in_the_row_space_of_p`
  - [x] Brief task 2 (Idzorek: 100% confidence → posterior equals the view) — evidence: `test_full_confidence_makes_the_posterior_equal_the_view`, `test_full_confidence_on_an_absolute_view_is_met_with_other_uncertain_views_present`, `test_full_confidence_on_a_relative_view_is_met_with_other_uncertain_views_present`, `test_a_single_view_moves_exactly_c_of_the_way`, `test_idzorek_omega_is_the_closed_form`, `test_he_litterman_omega_is_idzorek_at_half_confidence`; in the pipeline the confidence cap (0.95) deliberately keeps certainty out of reach (`test_a_full_confidence_view_is_capped_so_it_is_not_met_exactly`, Decisions log R5/R9)
  - [x] Brief task 3 (multi-source conflicting views) — evidence: `test_conflicting_views_on_one_ticker_are_blended_by_precision`, `test_two_coincident_full_confidence_views_average`
  - [x] Brief task 4 (trust weight scaling + contributions breakdown) — evidence: `test_trust_moves_mu_toward_the_pods_view_and_zero_removes_it`, `test_the_pods_own_confidence_is_used_as_given`, `test_contributions_sum_to_mu_and_name_every_source`, `test_views.py` (trust and confidence cap tests), the per-pod counts test
  - [x] Guardrails (|μ| ≤ 50% annualised; short horizons shrunk; stale and expired views dropped) — evidence: `test_mu_is_bounded_even_for_a_thousand_percent_view_and_the_clip_is_recorded`, `test_the_short_horizon_shrink_moves_q_toward_p_pi`, `test_expired_and_stale_views_reach_dropped`
  - [x] Output `ExpectedReturns{as_of, mu, source_contributions}` — evidence: `test_the_result_carries_the_contract_and_pods_that_sent_weights`, `test_types_expected_returns.py`, `test_types_roundtrip.py`
  - [ ] **R3(c) printed optimal-weights table — NOT MET** (Known gaps above; the owner has been asked to waive it or supply the table)
- Waivers: none yet (R3(c) is open)

**Result:** NOT YET VERIFIED
<!-- Change to "ALL CRITERIA VERIFIED" only when every box above is ticked with evidence and the Audit verdict below is PASS. -->

#### Audit — Stage NN — YYYY-MM-DD
<!-- Written by the auditor (Project.md Rule 9: claude-sonnet-5-5, effort high), from its own runs. Raw output: artifacts/audit/ -->
- Auditor: <session title / id> · model `claude-sonnet-5-5` · effort high
- Plan matches output: <every plan.md task done; every in-scope brief item built, nothing out of scope; each acceptance criterion checked>
- Code runs (re-run by the auditor):
  - `uv run pytest -q` → <…> · raw: artifacts/audit/pytest.txt
  - `make check` → <…> · raw: artifacts/audit/make-check.txt
  - `<brief's Verify command>` → <…>
- Nothing missing: <records, edge-case and look-ahead tests, docstrings with units, config keys, Rule 5 rails>
- Findings: none | 1. … (fixed in <commit> / re-audited)

**Audit verdict:** NOT YET AUDITED
<!-- PASS or FAIL. The stage cannot be DONE until this says PASS (Project.md Rule 9.5). -->
