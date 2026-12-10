# Recorded research run: AAPL, 2024-05-01 (Stage 36)

The Research Director's run on AAPL as of 2024-05-01, on the recorded upstream fixtures of
Stages 29–35. It is kept so tests and CI replay the whole research team with no main lake, no API
key and no provider call:
- `tests/unit/agents/thesis/test_director_recorded.py`;
- `tests/unit/agents/thesis/test_director_recorded_team.py`;
- `atlas research AAPL --date 2024-05-01 --replay`.

Unlike the JPM and XOM bundles, this one holds no analyst or debate folders. `bundle.json`'s
`upstream` names the fixture each analyst and the debate replay from, next to this folder:

| Agent | Fixture |
|---|---|
| fundamental analyst | `stage-29-fundamental-aapl-2024-05-01` |
| technical analyst | `stage-30-technical-aapl-2024-05-01` |
| news analyst | `stage-31-news-aapl-2024-05-01` |
| sentiment analyst | `stage-32-sentiment-aapl-2024-05-01` (lexicon: the committed excerpt `bundle.json › lexicon_sample`, relative to the fixtures folder; the stored scores override it) |
| quant analyst | `stage-34-quant-aapl-2024-05-01` |
| the debate | `stage-35-debate-aapl-2024-05-01` |

This folder holds the Director's own files:

| Path | What |
|---|---|
| `bundle.json` | the symbol, the day, the upstream fixtures, the lexicon excerpt |
| `lake/` | the Director's slice (Stage 36 recipe): AAPL and SPY since 2019, rows known at the as-of only (`lake/slice.json` lists the tables and row counts); no news, so `sentiment_score` is not in the Director's metric catalog |
| `llm_cache.jsonl` | the Director's cache entry (one call) |
| `expected_thesis.json`, `thesis.txt` | the thesis the run published, and its text rendering |
| `run.json` | what the run recorded: provider, model, settings, every agent's status, calls and cost, the criterion, and the re-recording (`rerecorded`) |

**Recorded** 2026-12-04 with `Planning/stages/stage-36-research-director/artifacts/record_director.py`.
It was recorded on the main lake read only, the Director live (DeepSeek deep tier: one call,
status `ok`, USD 0.0199) on the six upstream fixtures as they were then. The thesis:
- LONG, p10 −9% / p50 +2% / p90 +13% over 20 sessions;
- conviction 0.45 against a debate balance of +0.78;
- three kill criteria.

**Recorded again** 2026-12-10 (Phase 4 checkpoint, Tier 3, Codex A4/A5). The shared grounding
check now binds each number to its sign, unit, scale and metric label, reads quarter labels as
periods, and names every number at fault in the repair turn. So the technical and sentiment
analysts' recorded repair turns changed their text and missed the cache. The run was
`record_bundles.py rerecord AAPL p4-a4a5` on this bundle, pre-registered in the Stage 36
`worklog.md` (one run, no re-roll), with these steps:
- **Analysts.** The technical and sentiment analysts replayed their first answers and made only
  their new repair turn live. The other three replayed their fixtures (all hits, cost 0).
- **Debate and Director.** Both went live: 7 debate calls and 1 Director call.
- **Cost.** 10 live calls in all, USD 0.0720. The Director's call was USD 0.0427.
- **Outcome.** Every analyst ends `ok`; nothing was discounted.
- **Thesis.** LONG, p10 −10% / p50 +5% / p90 +18% over 21 sessions; conviction **0.55**
  against a debate balance of +1.00 (bull 8, bear 0); three kill criteria.

The run's cache entries were then written into the upstream fixtures:
- the Stage 30 and 32 repair turns, with each fixture's `expected_report.json`, `run.json` and
  README;
- the Stage 35 debate, through `record_debate.py rebuild`.

After that, `replay` checked the bundle offline, with no key and no lake: every call is a hit
at cost 0, and the thesis and entry price (170.33) equal the live run's.

**Pre-registered criterion** (D13 of the stage's `plan.md`, met by both recordings):
- (a) the thesis passes the validator without `low_quality`, after at most one repair turn
  (here: one call, `ok`);
- (b) every kill criterion evaluates to hit or not hit, never `unknown`, on the decision day and
  the next 20 sessions on the main lake (21 days, 0 unknown);
- (c) the direction and conviction obey the rules against the recorded debate
  (`director_problems` empty);
- (d) the cost stays within `llm.budgets`.

`run.json › criteria` and `rerecorded` hold the figures; the run's log and files are in the
Stage 36 `artifacts/` (`team-aapl-p4-a4a5/`, `phase4-checkpoint-tier3-rerecord-aapl.txt`,
`phase4-checkpoint-tier3-rebuild-aapl.txt`).

**Re-recording** gives another answer (the models are not deterministic). Any change to a
prompt, a tool, the evidence texts or an upstream fixture's report changes a request, so the
replay fails with a `CacheMiss` until the bundle is recorded again.
