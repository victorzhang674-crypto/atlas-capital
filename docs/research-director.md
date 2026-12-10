# The Research Director and the thesis registry

Stage 36 (spec §2 "Research Director", §5 step 7, §7 `InvestmentThesis`). After the five analysts
and the debate, the **Research Director** (`atlas.agents.director.ResearchDirector`, deep tier, no
tools) writes one `InvestmentThesis` per symbol. Code, not the model, then checks it, stores it,
turns it into a `Prediction` and, every day after, decides whether it still stands.

```python
team = research_team(lake, build_gateway(cfg, lake=lake), config=cfg, registry=ThesisRegistry(db))
state = build_research_graph(team, max_concurrency=4).invoke(
    {"as_of": day, "research_queue": ["AAPL"]}
)
state["theses"]["AAPL"]  # the InvestmentThesis, also in the registry
```

## What the model writes, and what code decides

The model returns a `DirectorDraft`: direction, the return distribution (`p10`, `p50`, `p90` of the
**simple** return over `horizon_days` trading days, not annualised), `conviction` (a ranking score in
[0, 1], not a probability), catalysts, kill criteria, cited evidence, the rationale, and, only when
needed, a `divergence_note` and `changes_from_prior`. The thesis `id`, `ticker`, `as_of` and `status`
are set by code (`th_<ULID of a digest of ticker and day>`), so a replay equals its recording and a
model cannot write about another symbol or day.

`director_problems` checks the draft (`agents.director` in `config/fund.yaml`); one repair turn, then
`low_quality`, and the slot **refuses** a still-failing draft (nothing is published: failing safe means
no new risk):

1. the band `p90 - p10` lies in `min_band`..`max_band` (a zero-width band claims certainty);
2. direction agrees with `p50`: LONG needs `p50 >= edge_band`, SHORT `p50 <= -edge_band`, FLAT
   `|p50| <= edge_band`;
3. conviction against the debate: `conviction <= conviction_floor + conviction_slope * |balance|`, and
   a direction against a debate balance of at least `against_balance` needs a citing `divergence_note`
   (which lifts both limits);
4. kill criteria: 1..`max_kill_criteria`, each parses, at least one hard stop (`price_*` or
   `drawdown_from_entry`), none vacuous (a LONG `price_below(x)` needs `x` below the last close, a
   `date_passed` date after the as-of, `metric_*` names in the catalog shown to the model), no duplicates;
5. horizon within `min_horizon_days`..`max_horizon_days`; catalysts dated after the as-of;
6. evidence: every cited id is a debate-evidence item (`rpt:...`), at least `min_evidence` distinct ones,
   and the rationale cites and is at most `rationale_max_chars` long.

Settings (`agents.director` in `config/fund.yaml`, defaults): `memory_k` 3, `max_kill_criteria` 6,
`min_evidence` 3, `min_band` 0.01, `max_band` 1.5, `edge_band` 0.005, `conviction_floor` 0.35,
`conviction_slope` 0.60, `against_balance` 0.3, `min_horizon_days` 5, `max_horizon_days` 126,
`rationale_max_chars` 1200, `review_sigmas` 2.0 (returns are fractions: 0.01 = 1 point).

The Director reads the five reports and the debate (balance **and** the exchange: what was conceded,
what the red team attacked, low-quality turns), the last close, the metric catalog, up to `memory_k`
lessons and its own past episodes on the symbol (point in time), and, when a review is due, the ACTIVE
thesis and its review report, so a re-run revises it.

**In the graph.** `director_slot` (`atlas.orchestration.team`, the `director` of `research_team`) runs
in this order: a resumed task returns the thesis already stored for the (ticker, day), with no LLM call,
after writing its prediction and episode if a crash had stopped the first run before them (the episode id
is `episode_id_for(thesis id, version)`, so nothing is written twice);
the ACTIVE thesis is reviewed by code (a kill hit or expiry finishes it, otherwise it and its review go
to the Director); the agent runs; a draft that still fails its checks is refused; the thesis is
published (a revision keeps the id and the entry), its prediction stored, and one memory episode
recorded last, at the cutoff.

## Kill criteria (the DSL)

One call per string, lower case, no nesting or operators (`atlas.agents.thesis.kill_criteria`):

| Predicate | Hit when |
|---|---|
| `price_below(x)` / `price_above(x)` | the last close known at the evaluation day is below / above `x` (price units, `x > 0`) |
| `drawdown_from_entry(pct)` | the adverse move since the entry close reaches `pct`, a fraction in (0, 1) (LONG: a fall, SHORT: a rise; a FLAT thesis has none) |
| `metric_below(name, x)` / `metric_above(name, x)` | the point-in-time metric `name` (a `DataView.fundamentals` entry or `sentiment_score`) is below / above `x` |
| `date_passed(d)` | the evaluation day is after the ISO date `d` |
| `event_occurred(type)` | an event of `type` for the ticker (or a macro event) has happened since the entry decision: a timed one at or after the entry day's cutoff, a date-only one dated after the entry day |

Thresholds are strict (a close equal to `x` is not a hit). The parser (`parse_criterion`) returns a
frozen criterion whose `text` is canonical; anything else is a `ThesisError`. Evaluation is
`evaluate(criterion, KillContext)`: a missing datum gives **`unknown`**, which is neither a hit nor a
pass and triggers a review. Prices are read in the entry's share basis, so a split after the entry
does not look like a crash.

## The registry and the lifecycle

`ThesisRegistry` (the native DuckDB table `theses`, or memory without a database) keeps one row per
version and per status change (append-only). A living thesis keeps its id across versions; a revision
keeps the entry day and the entry price (a drawdown is measured from the entry). Publishing the same
(ticker, day) twice returns the stored thesis, so a graph resumed after a kill writes no second
version. States: ACTIVE, then INVALIDATED, EXPIRED or CLOSED (terminal). `close()` is the hook for the
position layer (Stages 43, 49). The rationale is stored as the `note` of the published row.

**Daily evaluation** (`evaluate_daily`, by code) applies, in this order: a kill criterion hit gives
INVALIDATED; age beyond the horizon gives EXPIRED; otherwise a review is flagged for: `earnings`
reported since the version, a `move_2sigma` (the move since entry beyond `review_sigmas` times the
thesis' own sigma, `(p90 - p10) / (2 * 1.2816)`), or an `unknown_criterion`. The first review falls on
the earlier of the next known earnings date and the horizon end.

## Predictions

Each published version emits a `Prediction` (`source_agent="research_director"`, stored in
`thesis_predictions` for Stage 53, which owns scoring). Its `confidence` is the probability that the
direction is right **implied by the stated quantiles** (a monotone interpolation of the CDF through
(p10, 0.10), (p50, 0.50), (p90, 0.90), tails 0.02 / 0.98; LONG = P(r > 0), SHORT = P(r < 0), FLAT =
P(|r| <= `edge_band`)), clipped to [0.02, 0.98], not the conviction. After publishing, the slot records
one memory episode (the debate summary and the decision), last, so a failed run leaves none.

## The command line

```bash
atlas research AAPL --date 2024-05-01            # live: the lake and a key are needed
atlas research AAPL --date 2024-05-01 --replay   # a recorded bundle (AAPL, JPM, XOM): no key, no lake
atlas research thesis AAPL --date 2024-05-01 --evaluate   # kill criteria and review for the day
```

`atlas research TICKER` is the hidden command `thesis` of the `research` group (`signal` and `pairs`
are unchanged). It prints the thesis (direction, distribution, conviction, horizon, catalysts, the
rationale, each kill criterion with today's evaluation, the review, the cited evidence) and writes
`thesis.json`, `thesis.html` (no script, no external resource, everything escaped) and `research.log`
to `<lake>/runs/<run_id>/research/<TICKER>-<day>/` or `--out`. `--no-html` skips the page.
Exit codes: 0 ok, 1 the run failed (an agent error, an integrity error such as a `CacheMiss`, no thesis,
no lake), 2 bad arguments (a bad ticker or date, `--replay` for a pair with no bundle, `--replay` with
`--evaluate`). `--evaluate` reads the lake and writes status rows to the registry.

## Replay

`atlas.orchestration.replay` replays a **recorded bundle**: `tests/fixtures/recorded/stage-36-research-
<ticker>-<date>/` holds `bundle.json` (the fixture folder of each analyst and of the debate), the
Director's own `lake/` slice and `llm_cache.jsonl`, `expected_thesis.json`, `run.json`. Every cache is
`replay_only`: a call whose prompt changed is a `CacheMiss`, never a live call. `load_bundle` checks the
bundle, `replay_team` builds the real team on it and `replay_view` gives the Director's view. The replay uses the
repository's default settings (as the Stage 29-35 recordings did), not the profile's files.

The sentiment lexicon comes from the bundle too (`bundle.json`'s `lexicon_sample`, a committed excerpt
of the dictionary, built into `LEXICON_FILE` in the scratch folder): `replay_team` gives it to the
sentiment analyst and to the Director's view, and so does `replay_view`, because scoring news always
loads a lexicon (stored scores then override it). Without it, `sentiment_score` would be unknown in CI or
a worktree, where `data/reference/lm_lexicon.csv` does not exist.

**Recorded runs.** Three bundles, all as of 2024-05-01 (`tests/fixtures/recorded/stage-36-research-<ticker>-2024-05-01/`):

- **AAPL** (`stage-36-research-aapl-2024-05-01/`): first the Director live (DeepSeek deep tier, one
  call, USD 0.02) on the six recorded upstream fixtures of Stages 29-35 (2026-12-04: LONG 0.45,
  balance +0.78). Its Director slice holds no news, so `sentiment_score` is not in its metric
  catalog. The bundle has no analyst folders: `bundle.json › upstream` names the Stage 29-35
  fixtures.
- **JPM** (financials, `stage-36-research-jpm-2024-05-01/`) and **XOM** (energy,
  `stage-36-research-xom-2024-05-01/`): the whole team recorded live in one run each (Stage 36
  part 7, `record_bundles.py live`, 2026-12-06), on the main lake with the sentiment dictionary.
  The bundles are self-contained. `bundle.json` names an analyst folder per analyst and a debate
  folder inside the bundle. Each holds that analyst's lake slice (the recipe of its Stage 29-34
  recorder), the day's regime and `QuantInputs`, and its share of the team's cache (entries
  copied unchanged). Next to them are the Director's own slice (with the stock's news and stored
  scores) and cache. Each analyst's first request on the bundle equals the one on the main lake
  (`record_bundles.py compare`). First theses: JPM LONG 0.40 (17 calls, USD 0.046), XOM
  LONG 0.50 (19 calls, USD 0.047). On 2026-12-07 (Phase 4 checkpoint, Tier 2 item 1:
  low-quality inputs visible and discounted) XOM's debate and Director were recorded again
  (`record_bundles.py relive`, USD 0.038). Its fundamental report was `low_quality` and
  discounted: FLAT 0.15, balance +0.00.

**All three recorded again on 2026-12-10** (Phase 4 checkpoint, Tier 3, Codex A4/A5: the shared
grounding check binds each number to its sign, unit, scale and metric label, reads quarter
labels as periods and names every number at fault, so the recorded repair turns changed). The
run was `record_bundles.py rerecord`, pre-registered in the Stage 36 worklog, one run per
ticker. The re-called analysts replayed their first answers and made only their new repair turn
live; the others replayed their caches; the debate and the Director went live. USD 0.23 for
the three. Every analyst now ends `ok`. The theses the bundles replay:

| Ticker | Thesis | p10 / p50 / p90 | Horizon | Balance | Kill criteria |
|---|---|---|---|---|---|
| AAPL | LONG, conviction 0.55 | -10% / +5% / +18% | 21 sessions | +1.00 | 3 |
| JPM | FLAT, conviction 0.25 | -10% / 0% / +10% | 21 sessions | +0.23 | 2 |
| XOM | LONG, conviction 0.45 | -7% / +2% / +14% | 63 sessions | +0.45 | 3 |

Each kill criterion is known on the decision day and the next 20 sessions on the main lake. Each
bundle's README gives its history and figures.

`atlas research JPM --date 2024-05-01 --replay` and the XOM command work like AAPL's. The command
copies a bundle's lakes into a temporary folder and, before removing it, closes their process-wide
databases (`close_databases`): each open DuckDB database keeps about 50 native threads.
`tests/unit/agents/thesis/test_director_recorded_team.py` replays both through the graph and the CLI.

## Limits

- The CLI team has no `AgentMemory` and no macro outlook (neither is in a recorded bundle).
- Sizing, the views for the optimiser (Stage 41), settlement and scoring of predictions (Stage 53) and
  calibration of `conviction` (Stage 54) are not here.
