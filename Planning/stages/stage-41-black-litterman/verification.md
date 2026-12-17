# Stage 41 — Views → Black-Litterman posterior · Verification evidence

Fill this in **only** with output from commands actually run in this stage's final chat (Project.md Rule 1). Save full raw outputs under `artifacts/` and quote the key lines here.

#### Known gaps (running list; resolve before any DONE claim)
- [ ] **R3(c) NOT MET (plan R3(c); Decisions log 2026-12-16):** the paper's printed optimal weights w* could not be obtained from any citable source, so the printed-table check is not done. Substitutes in place: P pinned by the paper's own text, and a computed-w* regression test labelled "computed from the paper's inputs; printed table not obtained". Needs the owner to supply the printed table or waive R3(c) (Rule 1.4).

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
