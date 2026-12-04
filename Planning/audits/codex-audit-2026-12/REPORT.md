# Atlas Capital audit — 2026-12-03

Base commit `379fd24a3a5ba8dd9a42c5489a3c1c29d1d869a7`
Audit branch `codex-audit-fixes-2`
Stage 35 remains **NOT STARTED**. Verification continued on 2026-12-04.

## Untouched baseline

`make install` exited 0. `make check` exited 0. Ruff passed, 585 files matched the
formatter, and mypy passed for 201 source files. Pytest reported **6,641 regular tests
passed** in 269.72 s and **3 timing tests passed** in 13.54 s (6,728 deselected in the
timing invocation). The regular invocation excludes live, LLM, integration and timing tests.
DuckDB emitted the previously tracked nanobind shutdown diagnostics. No live LLM calls or
data API requests were made during the audit.

## Part A — Findings

Source lines refer to the audit base. Each finding has direct code evidence or a named
regression.

| ID | Severity | File:line | Finding and concrete scenario | Fix | Status | Test or verification |
|---|---|---|---|---|---|---|
| A1 | High | src/atlas/data/news/base.py:150, src/atlas/data/news/ingest.py:137 | First ingest stamps the returned payload with the publication timestamp even when the vendor marks it as updated later. A historical decision between those timestamps can receive later text or tags. The Stage 31 slice has one such row at its cutoff, alpaca-38582364. Its ID is absent from the recorded request or response. | Use the later of publish time and source update time for an unseen payload, then migrate existing rows using original archives where available. | Open — fresh ingests fixed in 1a220ce. Filtering legacy rows changed the Stage 32 historical input and missed the recorded cache key. The original news payload is absent from the Stage 31 fixture. | test_first_seen_edited_payload_is_hidden_at_earlier_cutoff and Parquet timestamp inspection. |
| A2 | High | src/atlas/agents/tools/news_tools.py:172, src/atlas/quant/factors/fundamental.py:548 | Current GICS selects historical news peers and factor groups. A 2017 run can group a stock inside the later Communication Services classification. Sector-neutral exposures and factor-risk estimates inherit that grouping. | Expose the static classification and reject strict PIT requests. Effective-dated data is needed to remove the bias. | Open — limitation flag implemented in a226dc2. | test_static_gics_cannot_be_requested_as_point_in_time |
| A3 | Med | src/atlas/data/sentiment/aggregate.py:123 | The score map loaded all versions for an ID, including a score exactly at the decision cutoff. The version-specific article join kept it out of the report in the reproduced case. | Apply the article availability window to the score read and test the production join against a migrated v1 table. | Fixed in 1a220ce | test_scored_window_excludes_unavailable_stored_versions, test_migrated_v1_sentiment_scores_keep_the_original_and_cutoff |
| A4 | High | src/atlas/agents/research/quant.py:126, src/atlas/agents/research/checks.py:80 | A Hurst exponent of 0.50 passed as a hedge ratio of 0.50 despite a cited ratio of 0.25. A cited percentile of 25% passed as a unitless 25. The shared checker separately accepts cited −5% as support for +5%. | Bind recognised quant labels to signed values and units. Structured source metrics could extend the check to paraphrases and other analysts. | Open — recognised quant labels reject mismatched labels and values stated solely for another recognised metric. Free-form and shared sign/unit ambiguity remain. | test_exact_number_requires_a_matching_quant_metric_and_unit, test_a_value_stated_only_for_an_unrelated_metric_cannot_support_a_claim. |
| A5 | Med | src/atlas/agents/research/checks.py:108 | A repair excerpt can end before the offending number, leaving the model without the figure to repair. | Name unsupported numbers hidden by the excerpt and show the full sentence in that case. | Open — hidden numbers are now named. Excerpts that display them retain their historical wording and can still be ambiguous. | test_grounding_repair_names_a_number_beyond_the_excerpt |
| A6 | High | src/atlas/agents/base.py:269, src/atlas/agents/base.py:289 | Quant fell back to a deterministic summary carrying a pair citation missing from the reviewed model answer. The pair evidence never left the agent. | Select returned evidence and trace citation IDs from the finalized report. Preserve the original citation review and low-quality status. | Fixed in 361623a | test_fallback_returns_the_evidence_it_actually_cites |
| A7 | Med | src/atlas/agents/research/news.py:188, src/atlas/agents/research/news.py:221 | A catalyst with a valid article ID can invent a future ISO date. Date equality only covers event IDs and the prose checker strips ISO dates. The first sentence of a two-sentence catalyst can also carry an unsupported number because its structural citation is appended after the last sentence. | Validate asserted dates against known evidence and apply the structural citation to each sentence. | Open — multisentence grounding fixed. Dates asserted from articles or reactions still need a sourced-versus-inferred rule. | test_every_sentence_of_a_catalyst_uses_its_structured_citation and catalyst_problems inspection. |
| A8 | High | src/atlas/agents/research/news.py:209, src/atlas/agents/research/news.py:226, src/atlas/agents/research/macro.py:330 | With no company news an unrepaired LONG news_flow stays LONG at capped confidence. A low-quality macro outlook retains sector tilts and directional views. A consumer receiving only the report cannot see that review failed. | Enforce the empty-data invariant at finalization and preserve report disposition downstream. Exclude failed directional content from sizing. | Open — empty news and missing sentiment baseline now neutralize their corresponding directional signals. Macro directional views and disposition transport still need a fail-safe consumer contract. | test_no_company_news_cannot_leave_a_directional_news_flow, test_no_baseline_cannot_leave_a_directional_sentiment_level. |
| A9 | Med | src/atlas/agents/research/macro.py:422 | The macro cache keys by cutoff and checks config. Different lakes with identical settings and cutoff can reuse the first lake's outlook. Refreshed data at the same cutoff also needs explicit invalidation. | Bind entries to the lake and input generation or scope the cache to one immutable dataset. | Open — cache ownership and refresh policy remain unspecified. | Inspected _entry, get and invalidate. |
| A10 | Med | src/atlas/quant/agent_inputs.py:108, src/atlas/agents/tools/quant_tools.py:126 | Externally supplied QuantInputs carries day-level provenance. A caller can wrap a future pair or multifactor frame under the expected day. Two intraday cutoffs on one day are indistinguishable. | Carry validated decision cutoff and frame provenance through the bundle and reject mismatched inputs. | Open — normal loaders apply cutoff filters, while injection trusts the caller. | Inspected constructors, persistence and tool checks. |
| A11 | High | src/atlas/llm/budget.py:32 | Separate processes can each reserve USD 0.75 against the same USD 1.00 cap. DuckDB's exclusive writer lock can mask this during normal use. | Hold a per-file OS lock through the provider call and cost record, while preserving the in-process pool. | Fixed in c8f67ae | test_in_flight_budget_is_exclusive_across_database_processes |
| A12 | Med | src/atlas/llm/budget.py:70, src/atlas/llm/gateway.py:475 | The maximum reservation is an estimate. It counts message characters without provider serialization overhead. The existing daily-budget test expects three USD 1 calls against a USD 2.50 cap. | Reserve a provider-specific upper bound over the full request and define reconciliation for unknown or higher usage. | Open — process isolation does not guarantee a billing bound. | test_daily_budget_stops_calls_and_resets_next_utc_day and code inspection. |
| A13 | Med | src/atlas/quant/risk_model/store.py:86 | An ETF-only ridge change made daily factor returns and diagnostics unreadable even though the underlying regression results were unchanged. | Separate the returns tag and retain the old tag lookup under the producing config. | Fixed in c15078c | test_etf_settings_do_not_invalidate_factor_returns, test_reads_legacy_factor_returns_for_the_original_config |
| A14 | Low | Planning/PROGRESS.md:1644, src/atlas/agents/research/quant.py:130 | The Stage 34 handoff says debate may quote report numbers as facts. A4 and A6 show why source evidence must travel with the report and still be checked. | Read the audit alongside the historic handoff and verify numbers against source evidence. | Open — general report prose cannot be treated as authoritative. | A4 and A6 red cases. |

### Additional checks

- News and sentiment select the latest stored version strictly before the cutoff. A1
  concerns how availability is assigned. A3 concerns the version map used for scores.
  The 88,204 rows with a stored availability timestamp in the four recorded lake
  slices were all strictly before their recorded cutoffs. The Stage 31 row in A1
  was marked available at 2024-05-01 05:18:09 UTC and last updated at
  2024-05-02 12:55:26 UTC. The cutoff was 2024-05-01 12:00 UTC.
  The Stage 34 saved risk snapshot and final factor return were dated 2024-04-30
  for a 2024-05-01 decision.
- Macro's dashboard uses DataView's known vintages. The cross-asset return code uses
  exchange sessions. Quant's ordinary store loads apply cutoff filtering to factor
  returns and risk snapshots.
- News, sentiment and macro override check_evidence with the shared number check.
  Quant overrides it with the sign-aware exact-number checker and enforces its
  deterministic signals. The Backlog note about a missing macro override is stale.
- The gateway hashes the advertised prompt and tool versions, serialized tools,
  messages and schema fingerprint. All four analyst suites compare rendered prompts
  against committed goldens. The inspected fixture READMEs give reasons for replacements.
- The base agent traces and propagates unrepairable JSON and gateway errors including
  budget refusal. The report quality issue in A8 is in the successful return path.
- Report confidence and signal strength are finite unit intervals. There is no typed
  expected-return field paired with a direction in the audited analyst report types.
  InvestmentThesis is the later Director contract.

## Part B — Verification and scope

- **B1 · M2.** Added the static-sector limitation flag and a strict lookup. Public
  notices document selected changes but a verified, complete free PIT source was
  unavailable. Existing factors and peer groups still use static reference data.
  [Historical GICS dataset](https://www.marketplace.spglobal.com/datasets/gics-%2890%29?kw=%2525257bkeyword%2525257d) · [Selected 2018 reclassifications](https://press.spglobal.com/2018-01-11-S-P-Dow-Jones-Indices-And-MSCI-Announce-Select-List-Of-Companies-Changing-Due-To-Revisions-To-The-GICS-R-Structure-In-2018)
- **B2 · N4.** The process lock conservatively refuses a second process while the
  first has in-flight calls. The OS releases it when the holder exits. Unknown
  vendor charges after a crash still require reconciliation.
- **B3 · M4.** The four grounding hooks were already present. Changes target explicit
  quant label/unit collisions and figures hidden by a truncated repair excerpt.
  All six existing analyst replay tests passed as part of the untouched baseline.
  After the fixes, the focused offline replay run returned **6 passed, 1,140 deselected**.
  The archived requests and answers are unchanged. No prompt or tool version was bumped.
  The Stage 31 report still has eight catalysts at 0.55 confidence. Stage 32 retains
  score +0.05 against the exact +0.10389518219981414 baseline. Stage 33 retains
  risk appetite 0.25. Stage 34 still reports the 94.5% percentile with a LONG
  quant score signal at 0.60 strength and a FLAT crowding signal.
- **B4.** New factor returns remain readable after ETF-only changes. Legacy rows are
  readable with the original config, including its ETF settings. The opaque old tag
  cannot be interpreted under different ETF settings.
- **B5.** Removed the test-only pit_scores helper and added coverage of migration
  from an actual v1 schema. The migration round trip already passed before the
  production change. The cutoff regression failed on the old score read.
  The released v1 schema at the parent of ae628c6 has the same columns and uses
  (article_id, published_at) as its key, as built by the new test.
- **B6.** The earlier-stage Backlog inventory follows. Later-stage implementation
  work is outside this audit.

## Stage 35 — Readiness

The debate can consume the existing contracts if source evidence, cutoff and review
disposition accompany each report. An evidence ID alone cannot substantiate an
argument. Sentiment scores on [−1, 1] are lexicon readings. Macro tilts on [−1, 1] are
dimensionless opinions. Quant alpha evidence uses annualised residual return and
pairs use annualised return on gross pair notional. A Stage 36 thesis uses simple
return over its stated trading-session horizon. Stage 35 can cite quantities in source
units without converting them into forecasts or NAV weights.

Before wiring debate, resolve A1, A7 and A8 for the affected inputs, adopt the final
citation fix, carry static-sector and stale-model provenance, and bind macro and quant
inputs to the actual decision view. Validate checkpoint round trips for NewsReport,
NewsCatalyst, Impact, SentimentReport and ScoreDivergence alongside the existing
macro and base types. Preserve evidence and review status during resume. Exclude
unsupported claims from scoring even when their cited IDs exist. Stage 35 code and
stage records were left untouched.

## B6 — Other open Backlog items through Stage 34

The line numbers below refer to Planning/PROGRESS.md at the audit base. Equivalent
Backlog entries are grouped. Items explicitly assigned to Stage 35 or later are
outside the implementation scope.

| Backlog source | Item | Why it remains open |
|---|---|---|
| 373 | PCA statistical risk model | A second estimator needs a risk-forecast comparison on the same data and windows. |
| 374, 511 | ML alpha | A new model requires purged out-of-sample training and validation. |
| 375, 518 | Johansen baskets and Kalman hedge ratios | These are separate strategy designs outside the original pairs implementation. |
| 376 | Earnings-call transcripts | Atlas lacks a licensed, time-stamped history and ingest contract for transcripts. |
| 377 | Options and futures | These instruments are outside the paper system's v1 mandate. |
| 378, 613 | Paid feeds, historical social posts and short interest | There is no approved free history or stored dataset covering the desired inputs. |
| 383 | External anchor for non-data audit logs | The data command mirrors its logs. An independent anchor for all runs still needs a storage and trust design. |
| 393 | Analyst-report quality metadata | Quality lives in AgentOutput. A8 describes the remaining transport issue. |
| 399 | Partition and manifest atomicity | Needs transaction and recovery semantics around both publication steps. |
| 401, 454 | DuckDB nanobind diagnostics | Reappeared during a successful baseline shutdown. Binding lifecycle issue remains unisolated. |
| 405 | Mixed IEX/Yahoo volume | The vendor-mix warning exists. Comparable volumes require consistent coverage. |
| 407 | Unmapped actions and capital gains | Requires typed action semantics and ingestion fixtures for those events. |
| 408 | Corporate action declaration timestamps | A verified historical declarations source is missing. |
| 411, 463, 513 | Missing delisted prices and selection bias | The free source removes old histories. The remaining lake copies should be retained. |
| 412, 558 | Ticker identity and unreviewed news/event reuse | Prices were purged in an earlier targeted pass. Permanent IDs and historical payload review are still required. |
| 413, 470, 522 | Static sectors across factors, coverage and pairs | B1 adds the limitation flag. The public reclassification notices do not cover the full period and universe. |
| 414 | Index additions by announcement time | The membership history records effective dates and does not supply historical announcements. |
| 418 | Liability identity, leases and coverage | Must verify the complete accounting identity and tag coverage before filling any missing facts. |
| 419 | EPS and average balance approximations | Alternative ratios require filing-level validation across quarter and capital changes. |
| 420 | SEC 8-K item metadata | Requires backfilling the submissions archive and verifying earnings date changes. |
| 421 | Fundamentals reader caches | DataView caching exists. A reader-level cache needs invalidation across append and correction paths. |
| 422, 509, 616 | Pre-2023 ICE BofA histories and proxy transition | The repository has no licensed vintage history. The regime proxy is already in use. |
| 424 | Macro actual-release times | Published schedules do not establish actual release instants. A contemporaneous source is needed. |
| 427 | Reader-level ALFRED cache | DataView caching covers repeated arguments. Broader caching needs vintage-aware invalidation and a benchmark. |
| 429 | News edits on first ingest | Fresh ingests are guarded. The legacy lake and archived replay inputs need a coordinated migration. |
| 430 | News year partition pruning | Existing availability filtering is correct for stored timestamps. Cross-date cache and partition optimization need profiling. |
| 433 | Yahoo news endpoint 404 | Live vendor retest was excluded. |
| 435 | FOMC refresh, disruptions and archived BLS calendars | The configured date range still covers the audit date. Older reschedules require a dated source. |
| 442, 444, 472, 478, 491, 506 | Quality/fundamentals cache and repeated panels | Later checkpoint measurements supersede some original timings. Remaining work requires profiling current data and verifying invalidation. |
| 445 | Undetected split ratios | A reliable second source for declared actions is missing. |
| 446, 464 | Historical bad bars inside long windows | Requires a verified handling policy for bad observations and an unbiased feature comparison. |
| 451 | Historical untagged market news | Needs a separate bounded ingest with historical coverage checks. |
| 453 | CLI exits after DuckDB writer contention | Separate from B2's LLM cap. CLI status and the lake's ownership model need a multi-process test. |
| 457, 595 | Lexicon quota HTML diagnostic | Provider behavior remains unverified offline. Quota classification and a live retest remain separate work. |
| 458 | Manually curated empty Yahoo history list | An empty response can be transient. Automatic promotion requires safeguards. |
| 460 | Scheduled dates queried for old ticker owners | Needs dated issuer/active-security validation when explicitly requesting former symbols. |
| 461 | ACE identity mismatch | Needs verified Chubb history and an inventory of affected rows before correcting the lake. |
| 462 | Broad Yahoo retry classifications | Vendor failures and programming failures need repeatable cases before narrowing the catches. |
| 465 | Recursive feature warm-up dependence | Persistent smoother state or longer buffers need cross-window equivalence checks. |
| 466 | Technical panel cache | Requires keying mutable prices, actions and configurations plus an observed repeated-panel benchmark. |
| 468 | No feature-layer cross-sectional registry | Ranked and neutralised operations already exist in factors. A separate registry requires a consumer. |
| 471 | High imputation rates and missing caps | Needs factor-by-factor quality thresholds and decomposition on the real universe. |
| 473, 555 | Share counts by listing class and after splits | Company-level corrections exist. Remaining cases require restatement and share-class evidence from filings. |
| 475 | Forward labels lose a name blocked at the final cutoff | A per-window view policy must be verified against missing sessions and overlapping labels. |
| 476, 483 | Delisting proceeds and missing marks in Stage 17 simulator | Needs verifiable delisting values and a valuation policy for stale positions. |
| 477 | Financing and borrow in Stage 17 research backtests | The simple simulator has no validated historical borrow series. |
| 486, 499 | Multi-step GARCH and multi-day VaR | Needs term-structure forecasts and validated multi-day risk coverage. |
| 487 | Pairwise covariance shrinkage approximations | Alternatives need benchmarked estimation under the actual missingness pattern. |
| 488 | Complete-case covariance with short listings | Automatically dropping names would change the reported book. Needs an explicit eligibility policy. |
| 489 | Singular covariance when names exceed observations | Existing eigenvalue flooring handles this documented property. Estimator selection depends on use. |
| 492 | Extreme returns in risk regressions | Winsorising a genuine crash can bias risk down. Requires a robust estimator comparison. |
| 493 | Monthly regression universe and adjusted-close cap drift | Daily membership and cap refresh would alter historical model results and needs paired backtests. |
| 494 | One block list over the risk history | Historical block states must be available at each cutoff for a fair comparison. |
| 495 | Incomplete risk-model coverage | Former-name prices, sector history and share counts must be supplied. |
| 497 | ETF constraint direction | Identified exposures were added. The missing direction cannot be identified from the constrained returns. |
| 498 | Normal Monte Carlo and fat tails | Existing estimate has the documented normal model assumption. Alternative scenarios need validation. |
| 500 | Risk-free rate input | Existing APIs accept a series. Default wiring depends on a specific consumer's return convention. |
| 501 | Cornish–Fisher limitations | Already refuses invalid inputs. A revised tail model needs a separate risk-method study. |
| 502 | Short historical-VaR sample for recent IPOs | Proxying missing returns is a model decision and currently fails explicitly. |
| 505 | HMM state calibration | No tuning was performed against the hold-out. A walk-forward comparison is required. |
| 507 | Historical regime quality block list | Requires PIT persistence or calculation of past block decisions. |
| 512, 515 | TSMOM/PEAD priors and multi-factor calibration | Re-estimation requires a pre-registered walk-forward exercise that preserves the hold-out. |
| 519 | Multiple testing in pairs selection | Needs a controlled false-discovery study across candidate universes. |
| 520, 521, 523 | Pairs hedge weights, borrow costs and weak net edge | Existing results are documented. Better weights and costs need out-of-sample evaluation and borrow inputs. |
| 528, 556, 607(b) | Risk and ETF volatility underforecasting | Requires crisis-aware calibration and a genuine out-of-sample comparison. |
| 533, 541, 551 | Full-suite time and gate procedure | Current timing exceeds the target. Changing governing rules is an owner decision and speed work needs profiling. |
| 535 | Recovered cached market-cap roundoff | Recovered values are numerically equivalent at the recorded precision. Bit-exact storage requires a schema change. |
| 538 | Hold-out enforcement on research functions | Library consumers have different intentional time windows. A policy must preserve explicit hold-out work. |
| 544, 545, 546, 575 | Anthropic refusals, prompt-size pricing, thinking blocks, live probe | Provider-specific behavior requires approved live verification and accurate pricing inputs. |
| 548, 550, 619 | Pricing snapshot and provisional budgets | Current estimates and timeouts are recorded. Provider updates and budget calibration need authorized spend data and workload measurements. |
| 549 | No streaming or async gateway | Threaded fan-out remains supported. Streaming changes response and accounting contracts. |
| 557 | Suspect SEC fact units | Flagging or repairing the facts requires filing-level unit evidence. |
| 564 | Memory similarity calibration | Real, settled analyst examples are needed for useful calibration. |
| 566 | Mutation tests and Chroma after fork | Fresh-process workaround is documented. Runtime support needs independent verification. |
| 569 | Direct compiled graph invocation and trace opt-in | Supported wrapper disables tracing. Direct callers bypass it by construction. |
| 574 | Provider outage threshold calibration | Requires authenticated workload timings or a representative recorded failure corpus. |
| 589 | Combined-filer and run-on MD&A | Reliable section/issuer linkage needs representative filing fixtures. |
| 590, 592 | Empty and partial checkpoint windows | A changed retry policy needs bounded timeout and overlap tests for both progress and no-progress cases. |
| 591 | OKTA reference refresh | Existing dates were recorded and the next normal refresh can recompute them. No live sync was run. |
| 594 | SEC companyfacts lag | The source has no newer rows for the affected firms in the documented scan. Parsing individual filing facts would be new ingestion. |
| 596 | SNDK split price gap | The vendor checkpoint can retry. No live download was run to check availability. |
| 597 | Scratch raw archive symlinks | The record script uses per-file links. General scratch-copy tooling is a separate task. |
| 599 | Stale technical snapshots | A last-trade-date cross-section needs a dated historical ranking rule for halted or delisted names. |
| 601 | HTML entities in stored news | Decoding changes evidence text and requires a migration and recording compatibility. |
| 602 | Historical scheduled earnings dates | Estimates are explicitly marked. Free snapshot history remains unavailable. |
| 607(c) | Full real-lake risk-model bias test | The opt-in real-lake matrix was outside this offline branch check. |
| 608 | Context guard model-dependent threshold | Needs representative transcripts across supported models. |
| 611 | Cross-sectional sentiment percentile | Requires a reproducible universe-wide baseline and separate calibration. |
| 612 | Relevance of vendor-tagged stories | An entity/topic filter needs labeled news and a historical relevance evaluation. |
| 614 | Stage 12 mutation survivors | The v1/cutoff regressions add coverage without re-running the full mutation campaign. |
| 617 | Additional macro calendar releases | The existing calendar covers the three brief series. More releases need first-known schedule snapshots. |
| 618 | ETF universe load-time validation | The existing risk model fails on lookup. Config-time validation and a custom-universe regression remain. |
| 624 | Stale risk-model snapshots | Requires a calendar-aware age limit and compatibility across all consumers. |

B3 Backlog links at lines 604, 609, 615, 622 and 623 are addressed under A4 and A5.

## Branch verification

Regular and timing test counts below are from each checked tree. All successful
runs also passed Ruff lint, Ruff formatting and mypy. The known DuckDB
shutdown diagnostics and live/LLM exclusions are unchanged from the baseline.

| Commit | Change | Regular | Timing | CI |
|---|---|---:|---:|---|
| c15078c | ETF-independent daily factor-return tags | 6,643 | 3 | [Success](https://github.com/victorzhang674-crypto/atlas-capital/actions/runs/47255283356) |
| c8f67ae | Cross-process LLM budget | 6,644 | 3 | [Success](https://github.com/victorzhang674-crypto/atlas-capital/actions/runs/47257461811) |
| a226dc2 | Static GICS limitation | 6,648 | 3 | [Success](https://github.com/victorzhang674-crypto/atlas-capital/actions/runs/47259646889) |
| 1a220ce | News and sentiment availability | 6,651 | 3 | [Success](https://github.com/victorzhang674-crypto/atlas-capital/actions/runs/47290862097) |
| 361623a | Analyst evidence and missing-data guards | 6,662 | 3 | [Workflow result](https://github.com/victorzhang674-crypto/atlas-capital/actions/runs/47292664848) |
