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

#### Verification evidence — Stage NN — YYYY-MM-DD
- Commands run (this chat):
  - `uv run pytest -q` → <N passed, 0 failed, M deselected (live/llm)> · raw: artifacts/pytest.txt
  - `uv run ruff check .` → <All checks passed>
  - `uv run ruff format --check .` → <N files already formatted>
  - `uv run mypy src/atlas` → <Success: no issues found>
  - `<brief's Verify command>` → <key output line> · raw: artifacts/<file>
- Acceptance criteria (one line per criterion in brief.md):
  - [ ] <criterion 1> — evidence: <test name / output / file>
  - [ ] <criterion 2> — evidence: …
- Waivers: none | <criterion — owner waiver quote — date>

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
