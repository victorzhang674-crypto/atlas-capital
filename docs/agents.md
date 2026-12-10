# Building an agent

Stage 26, `atlas.agents`. Every LLM agent of Phase 4 onwards is built the same way: a role, a
versioned prompt, point-in-time tools, a structured output, an evidence trail and a trace.

## The parts

| Part | Where | What it does |
|---|---|---|
| `AgentContext` | `agents/context.py` | The run's inputs: a `DataView` (the only door to data), its `as_of`, the `run_id`, an optional `AgentMemory` (Stage 27, read with `ctx.recall`) and extra `inputs` |
| `PromptRegistry` | `agents/prompting.py` | Loads Jinja2 templates, checks their version line, renders the `system` and `user` blocks |
| `ToolRegistry`, `Tool` | `agents/tools/registry.py` | Tools that wrap `DataView` methods and return `Evidence` |
| `default_tools()` | `agents/tools/dataview_tools.py` | The built-in tools: `news`, `market_news`, `fundamentals`, `price_history`. An analyst's own tools go in `agents/tools/<name>_tools.py`, import only `registry`, and are joined to these in one `ToolRegistry([*default_tools().tools, *mine])` |
| `check_citations` | `agents/evidence.py` | Checks that an output cites only evidence the run showed the model |
| `TraceStore` | `agents/trace.py` | Persists one `AgentTrace` per run in the `agent_runs` table (or in memory) |
| `BaseAgent[OutT]` | `agents/base.py` | Ties it all together: `run(ctx) -> AgentOutput[OutT]` |

## A minimal agent

```python
class FundamentalAnalyst(BaseAgent[AnalystReport]):
    name = "fundamental_analyst"  # labels LLM calls, traces and audit events
    tier = "quick"  # quick | deep (spec §6)
    prompt_template = "fundamental_analyst.j2"
    output_schema = AnalystReport
    tools = ("fundamentals", "news")  # names in the tool registry

    def gather(self, ctx):  # evidence shown up front (optional)
        return ctx.view.news(ctx.inputs["symbol"], limit=5)

    def prompt_inputs(self, ctx):  # template variables (default: ctx.inputs)
        return {"symbol": ctx.inputs["symbol"]}


agent = FundamentalAnalyst(
    build_gateway(cfg, lake=lake),
    config=cfg,
    traces=TraceStore(get_database(lake)),
    audit=audit_log,
)
out = agent.run(AgentContext(DataView(lake, day), inputs={"symbol": "AAPL"}))
out.output, out.evidence, out.low_quality, out.cost_usd, out.trace
```

In tests use `LLMGateway(FakeLLM(...), AtlasConfig())`: FakeLLM scripts are keyed by the
agent `name` and the step (`round-1`, `round-2`, ..., `wrap_up`, `evidence_repair`). The toy
`EchoAnalyst` in `tests/unit/agents/agent_helpers.py` is a complete example.

A FakeLLM reply may also be a function of the request (`lambda request: ...`, returning any
reply kind). Use it when the same agent is asked about several symbols at once, as in the
research graph's fan-out: the function reads the ticker and the evidence ids from the prompt
and answers that request, whatever order the threads arrive in.
`tests/integration/test_phase3_run.py` runs two agents this way inside the graph, with the
cache, the memory, traces and the audit log.

## Prompt templates

A template is one `.j2` file in `src/atlas/agents/prompts/` whose **first line is
`{# version: N #}`** and which defines `{% block system %}` and `{% block user %}`. Bump N when
you change the template. Shared partials live in `prompts/_partials/` (also versioned):

- `_date_rules.j2`: "today is {{ as_of }}; you know nothing after it; use only provided data";
- `_output_rules.j2`: one JSON object, cite `[E:<id>]` ids exactly as given, every claim cites;
- `_data_block.j2`: the `evidence` variable as `[E:<id>] <time>Z <text>` lines in a data block.

Variables are strict: an undefined one raises `ConfigError`. `BaseAgent` sets `agent`, `as_of`,
`evidence` (the gathered items) and `output_schema`; agent inputs cannot override them.

Every LLM call carries `metadata["prompt_version"] = "<template>@v<N>|<tool>@v<M>,..."`, which
is part of the Stage 25 cache key: bumping a template's or a tool's version makes recorded
answers miss (see [llm-cache.md](llm-cache.md)).

## Tools and evidence

A tool's body gets the `AgentContext` and its validated arguments and returns `Evidence`; it
must read data only through `ctx.view` (the `DataView`). The registry refuses (with
`LookAheadError`) any item published at or after the cutoff, and sends the items to the model
as `[E:<id>] ...` lines in `<data source="tool:<name>">` blocks (untrusted text). An unknown
tool, invalid arguments or a `DataError` come back to the model as `ERROR: ...`. Built-in
tools: `news`, `market_news`, `fundamentals` (`fund:<SYM>:<period end>:<metric>`) and
`price_history` (`px:<SYM>:<last session>:<n>d`).

## The run

1. Gather evidence (checked against `as_of`) and render the prompt.
2. Tool loop: up to `agents.max_tool_rounds` turns may ask for tools; if the model still asks,
   a wrap-up turn without tools follows, and a wrap-up that asks again fails the run.
3. Citation check: a claim is any nested model with `evidence_ids` and must cite at least one
   id; ids in `evidence_ids`, a string `evidence_id` (one id; empty is uncited, Stage 31), an
   `evidence` list or inline `[E:<id>]` tags must be ids the run showed; an output that could cite but cites nothing at all is uncited too. An agent
   may also override `check_output(ctx, output) -> problems` (default: none) for checks of
   its own (a value range, numbers equal to the tool numbers, p10 <= p50 <= p90); they must be
   deterministic. Problems of both kinds share `agents.evidence_repair_retries` repair turns
   (step `evidence_repair`, or `output_repair` when only the check failed); if any remain,
   the output is marked `low_quality` (`AgentOutput.problems` lists what the check still
   found) and its top-level `confidence` and `conviction` are capped at
   `agents.low_quality_confidence_cap` (0.3). When the run showed no evidence at all (a
   symbol with no news), bad citations cannot be repaired, so there is no repair turn: the
   output goes straight to `low_quality`. After the low-quality cap, an agent may override
   `finalize(ctx, output) -> output` (default: the identity) for a last deterministic
   adjustment, such as a confidence ceiling that must hold even when the repair failed
   (Stage 31); it runs before the trace is written, so the trace holds what is returned.
4. Trace: one `agent_runs` row (status `ok`, `low_quality` or `failed`; prompt version and
   digest, inputs digest, tool calls, evidence ids, output, tokens, cost) and, with an
   `AuditLog`, an `AGENT_REPORT` event.

Any exception (budget, provider, invalid output, look-ahead, a bug) is traced as `failed` and
re-raised: no output means no new risk (spec §3 principle 6). An agent given an `AuditLog`
refuses to start outside a run context, before any LLM call. Templates are loaded once per
`PromptRegistry`: editing a file on disk does not change a running process's prompts.

## Memory

Stage 27, `atlas.agents.memory`. Agents remember past situations, their decisions and lessons,
and recall the most similar ones without ever seeing the future.

| Part | Where | What it does |
|---|---|---|
| `AgentMemory` | `agents/memory/retrieval.py` | The entry point: `record_episode`, `settle_episode`, `add_lesson`, `recall` |
| `MemoryStore` | `agents/memory/store.py` | The records (source of truth): native DuckDB tables `episodes` and `lessons`, or memory without a lake |
| `VectorIndex` | `agents/memory/index.py` | ChromaDB collections under `<lake>/<agents.memory.index_dir>` (ephemeral without a lake); rebuilt from the records |
| `Embedder` | `agents/memory/embedder.py` | `MiniLMEmbedder` (all-MiniLM-L6-v2 in ONNX, 384-d, downloaded once into `agents.memory.model_dir`) or `HashEmbedder` (deterministic words; tests and offline) |
| `memory_block` | `agents/memory/render.py` | Memories as 2-4 prompt lines each, inside a `memory` data block |

```python
memory = AgentMemory(make_embedder(cfg.agents.memory), database=get_database(lake), config=cfg)
ep = memory.record_episode(
    "fundamental_analyst",
    situation,
    {"action": "buy"},
    created_at=decision_time,
    symbol="AAPL",
    run_id=run_id,
)
memory.settle_episode(ep.id, {"return_5d": 0.03}, settled_at=five_days_later)
memory.add_lesson(
    "global",
    "Guidance raises matter more than the beat",
    created_at=reflection_time,
    source_episode_ids=[ep.id],
    quality_score=0.7,
)

ctx = AgentContext(view, memory=memory)
memories = ctx.recall("fundamental_analyst", "AAPL beat earnings, raised guidance", k=5)
```

In an agent, read memory with `ctx.recall(...)`: it is `memory.recall(agent, query_text,
as_of, k, symbol)` at the context's `as_of`, so an agent cannot ask for a later moment. Show
memories with the partial `{% include "_partials/_memory.j2" %}` (variable `memories`, optional
`memory_max_chars`) or the template global `memory_block(memories)`.

**Point in time.** Visibility follows `AsOf.knows` (strictly before the cutoff), like every
dataset: a memory is visible iff it was created before the cutoff, and an episode's outcome
and `settled_at` iff it settled before it. Times are the caller's (the simulated decision time
in a backtest), never the wall clock. The index filters on creation time, and every hit is
checked again against the records (`LookAheadError` otherwise). An episode settles once; a
lesson may cite only episodes created at or before it.

**Who sees what.** An agent recalls its own episodes (of one `symbol` if given), its own
lessons and the `global` ones, never another agent's. Results are ranked by cosine similarity
(then newer first); memories under `min_similarity` (0.3, set from the live MiniLM run; the
hash embedder needs a lower floor) are dropped.

**Lesson curation** (`agents.memory.lessons`):
- decay: effective quality = `quality_score * 0.5^(age_days / half_life_days)`, age to the
  decision cutoff (unrated lessons start at `default_quality`);
- near-duplicates: a new lesson with cosine above `dedupe_cosine` (0.92) to an active lesson
  of the same scope is stored only if its quality beats the old one's effective quality, and
  then supersedes it from its own `created_at` on (the old one stays visible before that);
- caps: at recall each scope keeps its `max_per_agent` (50) best lessons by effective quality,
  drops those under `min_quality`, and shows an agent lesson and a global near-duplicate once.

**The index** can always be rebuilt from the records: opening `AgentMemory` adds missing
records (`sync`); switching embedder needs `rebuild=True` (re-embeds everything). Writing
lessons is Stage 54's job and scoring Stage 53's; this stage provides the store and recall.

## The fundamental analyst

Stage 29, `atlas.agents.research.FundamentalAnalyst` (quick tier, `AnalystReport`). It reads
point-in-time filings, factor ranks against its sector, valuation and red flags, and writes
a cited report.

```python
analyst = FundamentalAnalyst(build_gateway(cfg, lake=lake), config=cfg)
out = analyst.run(AgentContext(DataView(lake, day, cfg), inputs={"symbol": "AAPL"}))
out.output  # AnalystReport: signals quality, valuation, growth, balance_sheet; confidence
```

**Tools** (`agents/tools/fundamental_tools.py`; settings `agents.fundamental`). Each returns
one evidence item per group of numbers, so every number has an id next to it:

| Tool | Evidence ids | What it shows |
|---|---|---|
| `get_fundamentals_summary` | `fsum:<SYM>:<period end>:<line>` | Last `summary_quarters` (8) quarters of revenue, profits, EPS, cash flow, capex with the TTM; balance-sheet lines; TTM margins and growth (and the 3-year revenue CAGR) |
| `get_factor_ranks` | `frank:<SYM>:<day>:<group>` | Value, quality, growth and leverage: style-composite and per-factor percentiles among the index members of the same GICS sector (Stage 16 factor panel) |
| `get_valuation` | `val:<SYM>:<day>:<multiple>` | Market cap and EV; P/E, P/S, P/B, EV/EBITDA, FCF yield now, against their own history at the fiscal quarter ends of `valuation_years` (5) and the sector median |
| `get_red_flags` | `rflag:<SYM>:<day>:<check>` | Accruals spike, receivables growing faster than revenue, negative FCF with rising debt, dilution, going concern: FLAG, CLEAR or NOT EVALUATED with the numbers (thresholds `agents.fundamental.red_flags`) |

The run prefetches all four for the symbol (one LLM round normally) and still offers them for
a peer. A tool that fails for the symbol other than the summary leaves a `gap:` item instead;
a blocked symbol, or one without fundamentals, fails the run. `check_output` holds the report
to the six summary sections (business quality, growth trajectory, valuation, balance-sheet
risk, red flags, what would change my mind), the four signals and "every number cited": a
sentence that states a number carries an `[E:<id>]` tag; problems get one repair turn.

**The grounding check** (`atlas.agents.research.checks`, shared by the fundamental, technical,
news, sentiment and macro analysts; the quant analyst keeps its stricter exact-number rule). Each
number of a tagged sentence must be stated by an item cited in that same sentence. Since the
Phase 4 checkpoint's Tier 3 (Codex A4/A5) "stated" means the same quantity, not only the same
digits (`checks.quantities`):

- **value**: equal, or the item's value rounded or cut to the digits written;
- **sign**: a signed claim needs the same sign (`+` also matches an unsigned item); an unsigned
  claim matches either;
- **unit and scale**: the unit (`%`, `pp`, `bp`, `x`) and scale (`K`, `M`, `B`, `T`) must agree.
  A claim without them matches any. A number the item writes bare takes the unit or scale the
  item declares in words ("percent", "(%)", "percentage points", "thousands", "millions"…;
  the FRED series of the macro analyst);
- **label**: a value after a metric label (SMA/EMA 20/50/200, ATR(14), RSI(14), beta,
  percentile and the quant labels) must be the one the cited items give for that label, not for
  another.

Quarter and half-year labels (`Q2`, `H1`, `4Q23`) and ISO dates are periods, not numbers. The
repair message quotes each sentence at fault with every number at fault as written and what the
cited items have (`(the cited items have +2.06%)`, `(the cited items have it for SMA200)`). A
sentence is cut at 120 characters only when the cut hides none of them. Not checked (Backlog):
direction words ("fell 4.1%" against an item's +4.1%), `12M` read as a scale, and quarter
digits in `checks.uncited_numbers`.

Receivables need the concept `accounts_receivable` (Stage 29). A lake ingested before it has
no receivables rows until the fundamentals are re-ingested (the main lake was, 2026-11-18), so
the receivables check reads NOT EVALUATED there.

**Going concern** (Stage 29 follow-ups 2 and 3) reads the MD&A of the latest 10-K or 10-Q known
at the as-of whose MD&A was found (`DataView.mda`, the `filings` dataset). The check is FLAG when one MD&A sentence holds all of
`going_concern_terms` ("going concern", "substantial doubt") and none of
`going_concern_exclusions`; the evidence quotes that sentence. The exclusions exist because, on
the main lake, most such sentences describe the ASU 2014-15 standard ("evaluate whether there
is substantial doubt about an entity's ability …"), are hypothetical, are about another party
(a tenant, an investee) or deny a doubt ("no longer"). With them, 76 of the main lake's 30,927
10-K and 10-Q MD&As are flagged (2026-11-23, 23 companies): 60 about the company itself
(Frontier, Endo, Mallinckrodt, Valaris, Chesapeake, Bed Bath & Beyond, Enphase, …), 8 about a subsidiary
(FirstEnergy's FES, NRG's GenOn, Harley-Davidson's LiveWire) and 8 about another company
(Toshiba, in Western Digital's and Southern Company's), all reviewed. The
check is NOT EVALUATED, with the reason, when the lake has no MD&A of the symbol, when the
filing's period ended more than `mda_max_age_days` (460) days before the as-of, or when no
filing's MD&A was found. A doubt first disclosed in a 10-Q is read as soon as the 10-Q is known.

**Recorded run.** `tests/fixtures/recorded/stage-29-fundamental-aapl-2024-05-01/` holds a live
run on AAPL for 2024-05-01: the exported LLM cache, the lake slice it read (`atlas data slice`)
and the report. Its test replays it with no lake, no key and no provider call.

## The technical analyst

Stage 30, `atlas.agents.research.TechnicalAnalyst` (quick tier, `TechnicalReport`). It
interprets precomputed technical features, prices, levels and the market regime; it never
computes an indicator itself.

```python
analyst = TechnicalAnalyst(build_gateway(cfg, lake=lake), config=cfg)
inputs = {"symbol": "AAPL", "regime": regime}  # regime: the day's RegimeState (optional)
out = analyst.run(AgentContext(DataView(lake, day, cfg), inputs=inputs))
out.output  # TechnicalReport: signals trend, momentum, volatility, levels
```

**Output.** `TechnicalReport` is an `AnalystReport` (spec §7) whose signals are
`TechnicalSignal`s: each also has a `timing` (`NOW`, `WAIT_FOR_PULLBACK`, `AVOID`) and a
`suggested_stop_pct`, the stop distance as a fraction of the last close (0.08 = 8% below it
for a LONG view, above it for a SHORT view). Every consumer of an `AnalystReport` takes it.

**Tools** (`agents/tools/technical_tools.py`; settings `agents.technical`):

| Tool | Evidence ids | What it shows |
|---|---|---|
| `get_technical_snapshot` | `tsnap:<SYM>:<session>:<group>`, `regime:<day>:market` | Every Stage 15 feature in five groups (trend, momentum, volatility, levels, participation) with its percentile (0-100) against the stock's own last 252 sessions and against the index members (USD levels have none); the fund's market regime (Stage 21: vol and trend regimes, HMM, macro quadrant, stress, risk scalar) |
| `get_price_summary` | `pxs:<SYM>:<last bar>:<ohlc, range, ma, levels, stops>` | The last `ohlc_sessions` (10) bars; the 52-week (`range_sessions`, 252) high and low with dates and the close's place in the range; SMA 20/50/200 (Stage 15 values); support below and resistance above the close (`swing_sessions` 20 and 63 lows and highs, 52-week high and low, the averages); stop references (ATR(14) and `atr_stop_multiples` 2 and 3 x ATR, distances to the swing lows and highs) |

Prices are split- and dividend-adjusted with the actions known at the as-of, relative to the
stock's last bar, so every level is comparable with the last close; volume is in today's
shares. A short history says so ("only 80 sessions of history"); a last bar older than the
latest session is named, and the price summary's windows end at it. The snapshot is taken at
the cross-section's latest session (Stage 15), so for such a stale symbol most features read
n/a (a delisted or halted name), never a stale value passed off as today's. The regime comes from `inputs["regime"]` (the fund graph's
`FundState.regime`) or, without it, from `regime_at(view)` (about 15 s on the main lake); a
regime of another day is refused before any LLM call.

The run prefetches both tools for the symbol and still offers them for a peer. A snapshot or
regime that cannot be computed leaves a `gap:` item; a blocked symbol, or one without bars,
fails the run. `check_output` holds the report to the six summary sections (trend, momentum,
volatility regime, levels, timing and entry, invalidation), the four signals, "every number
cited" (Stage 29's rule, `atlas.agents.research.checks`) and the stop rules: a LONG or SHORT
signal has a stop within [`min_stop_pct`, `max_stop_pct`] (0.01 to 0.25); a FLAT signal has
none and timing `AVOID`. Problems get one repair turn.

**Recorded run.** `tests/fixtures/recorded/stage-30-technical-aapl-2024-05-01/` holds a live
run on AAPL for 2024-05-01: the lake slice (the S&P 500 members on the day and SPY, prices
since 2021-10-01), the day's regime computed on the main lake (`regime.json`), the exported
LLM cache and the report. Its test replays it with no lake, no key and no provider call.

## The news analyst

Stage 31, `atlas.agents.research.NewsAnalyst` (quick tier, `NewsReport`). It reads the last
weeks of news about one stock, its sector peers' news, its upcoming events and its past
earnings reactions; it decides which news is material and which is noise and writes the
catalysts, the risk events and what the market may be missing, every item cited.

```python
analyst = NewsAnalyst(build_gateway(cfg, lake=lake), config=cfg)
out = analyst.run(AgentContext(DataView(lake, day, cfg), inputs={"symbol": "AAPL"}))
out.output  # NewsReport: signals news_flow, catalysts, event_risk; catalysts[...]
```

**Output.** `NewsReport` is an `AnalystReport` (spec §7) plus `catalysts`: each a
`NewsCatalyst` with an optional `date`, a `description`, the one `evidence_id` it rests on and
its `expected_impact` on the price (`POSITIVE`, `NEGATIVE`, `MIXED`). Every consumer of an
`AnalystReport` takes it. The summary has six sections (material vs noise, catalysts, risk
events, narrative shifts, what the market may be missing, event calendar).

**Tools** (`agents/tools/news_tools.py`; settings `agents.news`):

| Tool | Evidence ids | What it shows |
|---|---|---|
| `get_company_news` | `ncov:<SYM>:<day>:company`, `news:<article_id>` | The articles of the last `lookback_days` (21), at most `max_articles` (25), newest first, copies and roundups removed (Stage 11), and a coverage item with their count |
| `get_upcoming_events` | `evt:<SYM>:<type>:<date>`, `evt:<SYM>:<day>:none` | The stock's own events in the next `events_horizon_days` (30): earnings before the open or after the close, scheduled (Yahoo) or only **estimated** (last report plus 52 weeks), and the ex-dividend date; macro releases are the macro economist's |
| `get_past_earnings_reactions` | `rx:<SYM>:<event day>`, `rxs:<SYM>:<day>:summary` | The last `reactions` (8): gap, open-to-close, abnormal open-to-close and 3-session abnormal return against SPY, in percent, and their count, mean absolute return, number positive and extremes, computed by the tool |
| `get_sector_news` | `ncov:<SYM>:<day>:sector`, `news:<article_id>` | Articles about the `sector_peers` (8) highest-volume members of the stock's GICS sector, `sector_articles_per_peer` (3) each, `sector_articles` (10) in all, newest first, without the stock's own articles; the coverage item names the peers and their counts |

There is no sector-level news feed: sector news is the news of the largest peers, read through
the same point-in-time path as the stock's. Articles are the vendor's headline and summary only
(Stage 11), and their text still holds HTML entities (`&#39;`), as the vendor sent it.

The run prefetches all four tools and still offers them for a peer. A tool that cannot be
computed leaves a `gap:` item; a blocked symbol fails the run. `check_output` holds the report
to the six sections, the three signals, "every number cited" and grounded in the item it cites
(Stage 29's rule, `atlas.agents.research.checks`) and the catalyst rules: at most
`max_catalysts` (8); a `date` on or after the as-of day; the event's own date when the
catalyst rests on an `evt:` item; evidence that is an article, an event or a reaction (never
a coverage, summary, none or gap item); every number of a description stated by its evidence.
A catalyst's `evidence_id` is a citation: an id the run never showed is repaired, then
`low_quality`.

**Catalyst dates are sourced** (Phase 4 checkpoint, Codex A7; `catalyst_date_problems`, in
`check_evidence`). A dated catalyst on a `news:` or `rx:` item must rest on a day that item
states (`checks.stated_days`: ISO dates, "May 7", "May 7, 2024", "Sept. 3rd", "14 June",
ranges "May 7-9", "5/7/2024"; a day written without its year is read in the year nearest the
item's New York publication day). A date worked out from the item (a quarter, "next week", a
weekday, a guess) is inferred, and an inferred date is not allowed: the catalyst carries no
date and its description may say the expected timing. So a catalyst's date is always sourced:
an event's own day (`evt:`) or a day its article states; a reaction states only past days, so
a catalyst on a reaction has no date. The rule runs through the repair turn, then
`low_quality`, like the others. The prompt and the `NewsCatalyst` contract are unchanged (a
change would alter every recorded request; see the Backlog); the recorded answers all pass
(AAPL's 2024-05-07 launch comes from "May 7" in an article of 2024-04-29).

**No news.** When there is no company article in the window (the coverage item says 0), or the
news table was never written (a `gap:` item), the report must say so in "Material vs noise:",
its `news_flow` must be FLAT and its confidence at most `empty_news_confidence_cap` (0.2). The
checks ask for it with the repair turn; `finalize` enforces the ceiling whatever the model answered, below the
framework's 0.3 low-quality cap. Upcoming events and past reactions are still reported and can
still be catalysts.

**Recorded run.** `tests/fixtures/recorded/stage-31-news-aapl-2024-05-01/` holds a live run on
AAPL for 2024-05-01: the lake slice (the 65 Information Technology members and SPY: news since
2024-04-01, events and reactions since 2022, prices since 2024-03-01), the exported LLM cache
and the report. Its test replays it with no lake, no key and no provider call. The next
earnings date it shows is an estimate: the lake holds no Yahoo schedule from 2024.

## The sentiment analyst

Stage 32, `atlas.agents.research.SentimentAnalyst` (quick tier, `SentimentReport`). It reads one
stock's news sentiment (the numeric lexicon baseline, its level and trend over the last
`series_days` sessions, its extremes against the stock's own history, set against the price),
its social posts when they are enabled and the short-interest stub, and gives its own sentiment
score anchored on the baseline.

```python
analyst = SentimentAnalyst(build_gateway(cfg, lake=lake), config=cfg)
out = analyst.run(AgentContext(DataView(lake, day, cfg), inputs={"symbol": "AAPL"}))
out.output  # SentimentReport: sentiment_score, baseline_score, divergence; signals
# sentiment_level, sentiment_trend, contrarian
```

**Output.** `SentimentReport` is an `AnalystReport` (spec §7) plus `sentiment_score` (the
analyst's read in [-1, 1], on the lexicon's scale: -1 all negative words, +1 all positive;
`None` only without a baseline), `baseline_score` (the numeric baseline, **set by the agent**:
the model's value is replaced, so a consumer always sees the true anchor) and `divergence`
(a `ScoreDivergence`: an `explanation` and at least one `evidence_ids`, why the score leaves
the band). Every consumer of an `AnalystReport` takes it. The summary has five sections (level
vs trend, divergence from price, extremes and contrarian risk, source quality, score vs
baseline); the model's own score is a field and never appears in the text.

**The baseline** is Stage 12's decayed lexicon score at the decision cutoff
(`DataView.sentiment`): the relevance- and age-weighted mean of the Loughran-McDonald scores of
the stock's articles of the last `data.sentiment.lookback_days` (14) calendar days, half-life
`data.sentiment.half_life_days` (3) days; none without an article. The articles behind it, with
their own scores and weights, come from `DataView.sentiment_detail` (the same rows as the
aggregate, so the scores shown and the baseline cannot disagree).

**Tools** (`agents/tools/sentiment_tools.py`; settings `agents.sentiment`):

| Tool | Evidence ids | What it shows |
|---|---|---|
| `get_sentiment_series` | `sent:<SYM>:<day>:level`, `:trend`, `:series`, `:price`, `lexs:<SYM>:<day>`, `news:<article_id>` | The baseline (score, articles, total weight) and its mid-rank percentile in the stock's own last `series_days` (90) sessions, their mean and standard deviation, "extreme" at or beyond `extreme_percentile` (0.9) either way (the percentile is written as a whole number unless that number would read across the bound, then with decimals: 89.5, never "90"), n/a below `min_history` (20) sessions with articles; the score `trend_short` (5) and `trend_long` (20) sessions ago and the changes, the high and low with their dates; one session in every `series_step` (5); the stock's and SPY's simple returns over the same windows beside the sentiment change; the `articles_shown` (10) articles with the most weight, each with its lexicon score and weight share, and the articles themselves (Stage 11's `to_evidence`) |
| `get_social_posts` | `soc:<SYM>:<day>:coverage`, `social:<post_id>` | When `data.sentiment.social.enabled`: the stock's stored posts of the last `social_lookback_days` (7), newest first, at most `social_limit` (20), counted by source; otherwise one coverage item saying social posts are off |
| `get_short_interest_proxy` | `si:<SYM>:<day>:unavailable` | The brief's stub: short interest is unavailable (no source is connected) |

Every statistic is computed by the tools, never by the model. Computed items are timed one
microsecond before the cutoff; articles and posts carry their own publish time. The run
prefetches all three tools and still offers them for a comparison with another stock. A tool
that cannot be computed leaves a `gap:` item; a blocked symbol fails the run.

**The anchoring validator** (`anchoring_problems`, the brief's acceptance criterion). With a
baseline the score is required and must lie within `anchor_band` (0.3) of it, unless the
`divergence` cites at least one *justifier*: an article (`news:`) or a social post (`social:`)
of the stock shown by the prefetch. A computed item (`sent:`, `lexs:`, `soc:`, `si:`, `gap:`)
or another stock's article cannot justify leaving the stock's own baseline. Without a baseline
the score must be `null` unless justified the same way. `check_output` runs it (problems get
the repair turn, which names the band with its ends rounded inwards to whole cents that the
validator itself accepts, and cut to [-1, 1]; any left make the report `low_quality`), and `finalize` **enforces** it whatever the model answered: a missing score
becomes the baseline, an unjustified score outside the band moves to the nearest edge of the
band, an unjustified score without a baseline becomes `null`, and a divergence that cites no
justifier is dropped (so `divergence` always means a justified departure). Every report that
leaves the agent is anchored. The divergence's explanation is held to "every number cited" and
to the items it cites like the summary.

**The contrarian rule** (`contrarian_problems`). The `contrarian` signal is FLAT unless the
baseline is extreme against the stock's own history (the level item's percentile), never LONG
at an extreme high (optimism may be overdone) and never SHORT at an extreme low; FLAT when
there is no percentile. The rule reads the tool's own numbers (`sentiment_tools.reading`), not
the text.

**No baseline.** When no article falls in the window, or the series cannot be computed (a
`gap:` item), the report must say so in "Level vs trend:", its `sentiment_level` must be FLAT,
its score `null` (unless the stock's own articles or posts justify one) and its confidence at
most `no_baseline_confidence_cap` (0.2): the checks ask for it with the repair turn, `finalize`
enforces the ceiling.

**Recorded run.** `tests/fixtures/recorded/stage-32-sentiment-aapl-2024-05-01/` holds a live run
on AAPL for 2024-05-01: the lake slice (AAPL's news since 2023-11-01 with their stored lexicon
scores, prices of AAPL and SPY since 2023-01-01), the exported LLM cache and the report
(baseline +0.104 from 104 articles at percentile 98, an extreme high; score +0.05; contrarian
SHORT). The Loughran-McDonald dictionary is licensed and never committed: the replay uses the
committed test excerpt, and the slice's stored scores override it for every article; the
evidence is equal item by item to the main lake's with the full dictionary. Its test replays
the run with no lake, no key and no provider call.

## The macro economist

Stage 33, `atlas.agents.research.MacroEconomist` (deep tier, `MacroOutlook`). Once per decision
day it writes the fund's macro briefing (spec §5 step 4): what the market regime means, the
growth, inflation, policy and credit picture, the risks, views on liquid ETFs, sector tilts and
how much risk the fund should take. The CIO, the macro pod and the analysts read it.

```python
economist = MacroEconomist(build_gateway(cfg, lake=lake), config=cfg)
cache = MacroOutlookCache(economist)  # one run per as-of for every consumer
out = cache.get(DataView(lake, day, cfg), regime=state)  # state: the day's RegimeState
out.output  # MacroOutlook: regime_summary, growth, inflation, policy, credit, risks,
# asset_views, sector_tilts, risk_appetite, stress_override, evidence
```

**Output.** `MacroOutlook` has the brief's fields; each narrative field cites at least one item
inline, and `regime_summary` cites the regime item and names the day's volatility and trend
regime labels (and the stress flag when it is on). An `AssetView` (an ETF of
`agents.macro.etf_universe`, at most once; LONG, SHORT or FLAT; a conviction in [0, 1]; a
horizon of `min_horizon_days`..`max_horizon_days`, 5..126 sessions) cites the items it rests on
(`evidence_ids`). Sector tilts are in [-1, 1], keyed by sectors of the
`agents.macro.sector_universe` members (today's sectors, matched ignoring case). Both names
must be universes of `data.universes`, and the ETF universe a ticker list: the config is
refused when it loads otherwise. `risk_appetite` is in [0, 1] (0 none, 0.5 neutral). `evidence` is completed by the agent: the
model's list followed by every other id the outlook cites, without repeats.

**Tools** (`agents/tools/macro_tools.py`; settings `agents.macro`; all five are prefetched at
their defaults, and the model may call them again for other series, symbols or windows):

| Tool | Evidence ids | What it shows |
|---|---|---|
| `get_regime_state` | `regime:<day>:market` | Stage 21's `RegimeState` for the day (Stage 30's text): the one the fund graph passed in (`inputs["regime"]`), else `regime_at` computed once per run in the `prepare` hook |
| `get_macro_dashboard` | `macro:<SERIES>:<day>`, `macro:real_rate_10y:<day>` | The 22 dashboard series by kind: `level` (value, changes over 1, 3 and 12 months, the 10-year z-score of the level), `growth` (index, YoY %, 3-month annualised %, z-score of the YoY), `change` (payrolls: the period change, its 3-period mean, z-score); the observation date, when that value was first published, and a revision; the 10-year real rate (DGS10 minus core PCE YoY) |
| `get_market_news` | `mnews:<day>:<N>d`, `news:<article_id>` | Market-wide articles (untagged, or tagged with `data.news.market_symbols`) of the last `news_lookback_days` (3), newest first, at most `news_limit` (40), and whether more exist |
| `get_cross_asset_moves` | `xasset:<ETF>:<day>`, `xasset:<day>:coverage` | Per ETF of the macro universe: simple total returns over 5, 21 and 63 sessions to its last bar (n/a when its history is shorter), 21-session realised vol annualised; the coverage item names blocked or bar-less symbols |
| `get_event_calendar` | `evt:macro:<event_id>`, `evt:macro:<day>:none:<N>d` | FOMC decisions, CPI and payrolls releases known at the cutoff: those of the last `recent_event_days` (7) that already happened (an unscheduled cut the evening before matters) and those ahead within `events_horizon_days` (14) |

A tool that fails leaves a `gap:macro:<day>:<tool>` item; a regime that cannot be computed is
treated as **stressed** (fail safe).

**The stress validator** (`stress_problems`, the brief's acceptance criterion). While the
regime's stress flag is on, or the regime is unknown, `risk_appetite` must be at most
`stress_risk_appetite_cap` (0.5) unless `stress_override` (an explanation and evidence ids)
cites at least one *justifier*: a market article, a dashboard series, an ETF's moves or a macro
event of the prefetch, never the regime item, a `gap:` item or a coverage item. An override on a
calm day, or one citing no justifier, is itself a problem. `check_output` runs it (problems get
the repair turn; any left make the run `low_quality`), and `finalize` **enforces** it: an
invalid or needless override is dropped and an unjustified risk appetite above the cap is
lowered to the cap. Every outlook that leaves the agent obeys the rule.

**Other checks.** Every sentence that states a number carries the tag of an item that states
it (Stage 29's grounding check, risks and the override included); dates are written as
YYYY-MM-DD (a day written in words would read as a number). A `low_quality` run caps each view's
conviction at `low_quality_confidence_cap` and the risk appetite at
`low_quality_risk_appetite_cap` (0.5, neutral): an outlook has no confidence field, so the
agent overrides `BaseAgent.cap_low_quality`.

**Cache** (`MacroOutlookCache`, the brief's "cached once per as_of for all consumers"). Keyed by
the decision cutoff: the first caller runs the agent, concurrent callers of the same day wait
for that one run (a lock per day, so parallel graph branches make one LLM run), later callers
get the same object. A failed run is cached as its error (no repeated spend); `invalidate(day)`
forgets a day; a view with another config, or of another lake (`DataView.lake_id`, an opaque
id), is refused (`ConfigError`); a lake refreshed in place keeps its id, so invalidate the days
the refresh changed; at most `cache_size` (8)
days are kept (least recently used out). Across processes the LLM cache replays the answer.

**Deep tier.** DeepSeek-V4-Pro reasons before it answers and its reasoning tokens count against
the call's output cap, so the deep tier has its own limits (`llm.max_output_tokens.deep` 32000,
`llm.deep_request_timeout_seconds` 600; [llm.md](llm.md)).

**Recorded run.** `tests/fixtures/recorded/stage-33-macro-2020-03-16/` holds a live run for
2020-03-16, the Monday after the Fed's Sunday cut to zero: the lake slice (the dashboard series
since 2008, the macro calendar, the 30 ETFs' prices since 2019-06, market-wide news since
2020-02-29, instruments and membership), the day's regime (`regime.json`: CRISIS / DOWN, stress
on, passed in as the fund graph does), the exported LLM cache and the outlook (status `ok`,
risk appetite 0.25: the pre-registered "low risk appetite" is at most 0.3; UUP and SHY LONG,
XLE SHORT, SPY FLAT). The slice's evidence equals the main lake's item by item. Its test replays
the run with no lake, no key and no provider call.

## The quant analyst

Stage 34, `atlas.agents.research.QuantAnalyst` (quick tier, `AnalystReport`). It explains what
the fund's deterministic quant models say about one stock (the multi-factor and PEAD alpha of
Stage 22, the Stage 19 risk model's exposures, a momentum crowding proxy, the Stage 23 pairs),
so the debate weighs the maths with the narrative. It never computes a number: the models did,
and the report must copy their numbers exactly.

```python
from atlas.quant.agent_inputs import load_quant_inputs

quant = load_quant_inputs(lake, DataView(lake, day, cfg))  # once per decision day
analyst = QuantAnalyst(build_gateway(cfg, lake=lake), config=cfg)
inputs = {"symbol": "AAPL", "quant": quant}
out = analyst.run(AgentContext(DataView(lake, day, cfg), inputs=inputs))
out.output  # AnalystReport: signals quant_score, factor_risk_notes, crowding_flag
```

**Inputs.** The quant layer is universe-wide (a name's alpha percentile, its momentum decile and
its pairs need the whole cross-section), so its numbers are computed once per decision day into
a `QuantInputs` (`atlas.quant.agent_inputs`): the multi-factor alpha frame, the component
z-scores and weights, the stored risk model and daily factor returns known at the decision
(`RiskModelStore`, point in time; a risk model or factor return dated on or after the decision
day is a `LookAheadError`), the pairs snapshot and why any piece is missing. `load_quant_inputs`
reads the stores, so it is for deterministic callers (the fund graph, the CLI); agent code
reads only through the `DataView`. Without `inputs["quant"]` the agent's `prepare` builds one
from the view once per run, with no risk model: the factor and crowding items are then `gap:`
items that say so. Inputs of another day or type are refused before any LLM call.
`QuantInputs.save` / `QuantInputs.read` store it as parquet and JSON.

**Tools** (`agents/tools/quant_tools.py`; settings `agents.quant`):

| Tool | Evidence ids | What it shows |
|---|---|---|
| `get_alpha_scores` | `qalpha:<SYM>:<day>:multifactor`, `qalpha:<SYM>:<day>:pead` | The composite z-score, its rank and percentile among the scored names, the expected residual return (% a year), confidence, the weights, each component's z-score and each weighted component's pull on the composite (weight x z over the weights present, Stage 16's `composite`), or why the name is not scored; the latest earnings reaction (window end, CAR, sessions since, decay), its PEAD score, expected abnormal drift and confidence (Stage 22's rule, through the shared `latest_reaction`), or why there is none |
| `get_factor_exposures` | `qrisk:<SYM>:<day>` | The risk model's data date; market, sector and style exposures; total, factor and specific volatility annualised; the factor share of the variance; the `top_factor_contributions` (3) largest factor variance contributions |
| `get_crowding` | `qcrowd:<SYM>:<day>` | The momentum crowding proxy (the brief): the momentum factor's return volatility over the last `crowding_short_sessions` (21) against the last `crowding_long_sessions` (252), a spike at a ratio of `crowding_vol_ratio` (1.5) or more; the name's percentile of momentum exposure among the risk model's stocks, the top group at `crowding_top_quantile` (0.9) or more; the flag is ON for a spike and the top group together. It states the last factor-return session; returns ending more than `quant.risk_model.factor_model.max_stale_sessions` (5) sessions before the decision, momentum returns that are the same in every session of the long window (zero volatility), or an ETF, are a gap |
| `get_pair_relationships` | `qpair:<SYM>:<day>:<PARTNER>`, `qpair:<SYM>:<day>:none` | Each selected pair holding the name: its leg, partner, hedge ratio, half-life, Hurst exponent, p-value, correlation, spread z-score, state and expected return |

A missing piece is a `gap:<SYM>:<day>:<tool>` item with the reason; an unknown or blocked symbol
fails the run. Numbers are rounded once, where they are computed, and the same rounded values
are printed and used.

**The deterministic pre-summary** (`quant_tools.quant_summary`, item `qsum:<SYM>:<day>`, shown
last in the prefetch). It fixes the report's three signals: `quant_score` is the
confidence-weighted mean of the expected annualised returns of the models that score the name,
divided by `full_score_return` (0.05) and cut to [-1, 1], two decimals; LONG at `min_signal`
(0.10) or more, SHORT at minus that or less, FLAT between; its strength the score's size.
`factor_risk_notes` is FLAT with the factor share of the variance as its strength;
`crowding_flag` is FLAT with strength 1.00 when the flag is ON, else 0.00. When no alpha model
scores the name, `quant_score` is FLAT 0.00 and the report's confidence is at most
`no_alpha_confidence_cap` (0.3).

**The exact-number validator** (`atlas.agents.research.quant`, the brief's acceptance
criterion). `misstated_numbers` finds every sentence that writes a number no item cited in that
sentence states **with the same sign and value**: no rounding (`+0.7%` for `+0.67%` fails), no
sign change (`0.53` for `-0.53` fails), no number of another item. A `-`, a minus sign or a `+`
right before a number, and not after a letter, digit or `_`, is its sign (`12-1` is unsigned);
an unsigned number must match a non-negative one; `0.5` matches `0.50`. Tags and ISO dates are
left out; a date in an item states its year. `signal_problems` holds the signals to the
summary's directions and strengths and requires each to cite the `qsum:` item. `check_output`
also holds the report to its five sections (alpha scores, factor exposures, crowding, pair
relationships, bottom line), every number cited and the no-alpha cap; `check_evidence` runs the
validator. Problems get one repair turn, which names each listed sentence's unstated numbers.

**Enforcement** (`finalize_with_evidence`). Whatever the model answered, the signals are the
deterministic ones; a summary that still writes a number its cited items do not state (or an
untagged one) is replaced by `fallback_summary` (each section made of its items' own sentences,
each tagged); a risk with such a number is dropped; the no-alpha cap applies. Every report that
leaves the agent states only the tools' numbers.

The validator matches numbers by value: a number equal to any number its cited items state
passes, even if the item states it for something else (a sign or a rounding change never
passes). It checks numbers, not reasoning: the debate still reads the words.

**Recorded run.** `tests/fixtures/recorded/stage-34-quant-aapl-2024-05-01/` holds a live run on
AAPL as of 2024-05-01: the day's `QuantInputs` built on the main lake (`quant/`: 494 names
scored, the risk model of 2024-04-30, 1,843 sessions of factor returns, 18 pairs), the lake
slice the prefetch reads (AAPL and SPY), the exported LLM cache and the report (status `ok`, the
pre-registered criterion: no misstated number, the model's own summary; quant_score LONG 0.60,
factor_risk_notes FLAT 0.47, crowding_flag FLAT 0.00). Recorded twice: the first run (prompt v1)
passed on its first answer but read the composite's drivers loosely, so the stage audit added
each component's pull to the multi-factor item; the second run (prompt v2) needed one repair
turn (an untagged numeric sentence, and a risk citing the wrong item for a 0.50), then passed.
The slice's evidence equals the main lake's item by item. Its test replays the run with no lake,
no key and no provider call.

## The debate

Stage 35, `atlas.agents.debate` (spec §2 "bull vs bear vs red team, evidence must be cited").
Three quick-tier LLM debaters, `BullDebater`, `BearDebater` and `RedTeam`
(`BaseAgent[DebateTurn]`, no tools), argue over the analysts' reports before a thesis is formed;
`DebateProtocol` runs the rounds and returns a scored `DebateTranscript` whose `debate_balance`
in [-1, 1] is the Director's input (Stage 36).

```python
protocol = DebateProtocol(build_gateway(cfg, lake=lake), config=cfg, store=DebateStore(db))
result = protocol.run(DataView(lake, day, cfg), "AAPL", reports, outlook=outlook, memory=memory)
result.transcript.balance  # in [-1, 1]; result.outputs: each turn's AgentOutput
print(render_transcript(result.transcript))  # Markdown for reports
```

**Evidence: the reports.** The debate stress-tests the analysts' combined picture, so what the
debaters may cite is the reports themselves (`debate_evidence`, in roster order):
`rpt:<analyst>:summary`, `rpt:<analyst>:sig:<signal>` (direction, strength, a technical
signal's timing and stop, its sources), `rpt:<analyst>:risk:<n>`, a report subclass's list
fields (`rpt:news_analyst:catalysts:<n>`, ...) and, when the day's `MacroOutlook` is given,
`rpt:macro:outlook` (with the symbol's sector tilt) and `rpt:macro:risk:<n>`. `[E:x]` tags inside
report text become `(source x)`, so the trail to the primary data stays readable. Items are
stamped one microsecond before the decision cutoff. The debaters fetch nothing new: the
Director can trace every claim to a report.

**Rounds** (`agents.debate` in `config/fund.yaml`):

1. Openings (round 1): bull and bear, each seeing no other turn.
2. Rebuttals (rounds 2..`max_rounds`; default 2 = one rebuttal round): both sides see the same
   transcript (the rounds before), so neither has the last word within a round. After a
   rebuttal round with rounds still to go, the exchange **stops early** when each side concedes
   every one of the other side's `key_points` strongest claims of its previous turn
   (`early_stop_round` records it; with the default `max_rounds` 2 there is no later rebuttal to
   skip).
3. Critique: the red team attacks the side ahead after the exchange (`red_team_target`; level →
   both): hidden assumptions, base rates, what is priced in, crowding, tail risks. It may
   contest only that side's claims.
4. Finals (the next round): bull and bear answer everything, the critique included. A final
   contests and concedes, but its own claims score no point (nothing comes after them).

Default debate: seven turns. A debater that fails fails the debate: no partial transcript is
returned or stored, and the graph drops the symbol.

**Claims and references.** Each claim gets a label from its position: `BULL<round>.<n>`,
`BEAR<round>.<n>`, `RED.<n>`. A claim contests another by writing `[C:<label>]`; a concession
names the claim it concedes the same way. Turn checks (`turn_problems`, one repair turn, then
`low_quality`): the speaker is the debater's role; at most `max_claims` claims and at least one
(Stage 26's citation check refuses an output that cites nothing); no references or concessions
in an opening; references name visible claims of the other side (the red team: only the side
it attacks, both when level); the red team concedes nothing. `validate_turn` then keeps the `max_claims` strongest claims and
strips evidence ids the debate did not show (`DebateEntry.dropped_ids`).

**Scoring** (`score_entries(entries, uncited_weight, red_team_target=...)`, pure). A claim left
with no known evidence id is **uncited**: its effective strength is `strength × uncited_weight`
(0.25) and it never counts. A cited claim of a side is **contested** when a cited claim of a
*later round* references it: one of the other side's, unless the other side also conceded the
claim in a later round (a concession lifts only the conceding side's own contest), or one of
the red team's when it attacks that side, which stands even on a conceded claim (a point both
sides accept is the consensus the red team is there to test). A side's **points** are its
distinct cited claims of the openings and rebuttals that are not contested; a claim repeated
word for word is one claim (contested in one copy, contested in all; conceded in one copy,
conceded in all). Final statements score no point: "uncontested" only means something for a
claim a later turn could have contested. `debate_balance = (bull − bear) / (bull + bear)`, 0
when both are 0. Only later rounds act on a claim because rounds are simultaneous: the bear
speaks second in every round, and letting it contest the bull's final would build a bear bias
into the balance; and an uncited rebuttal knocks out nothing, so uncited claims are discounted
in their effect on the other side too.

**Low-quality inputs** (Phase 4 checkpoint 2026-12-07, Codex audit A8). An analyst report (or
the macro outlook, `macro`) that still failed its checks after its repair turn is an input of low
quality. `DebateProtocol.run(..., low_quality=frozenset({...}))` takes their names (the research
team passes the flags it got from the analysts and the outlook): the input's summary item
(`rpt:<analyst>:summary`, or `rpt:macro:outlook`) ends with `LOW_QUALITY_NOTE`, the transcript
shown to the debaters marks claims that cite only its items as discounted, and the scoring treats
such a claim as uncited (`weak_ids`: effective strength × `uncited_weight`, no point, contests
nothing); a claim that also cites an input that passed stays cited. The transcript lists the
inputs as `discounted_inputs` (roster order, then `macro`); `render_transcript` names them. A flag
for an input the debate was not given raises `DataError`. With nothing flagged every prompt and
score is exactly as before. Recorded case: the XOM 2024-05-01 bundle, whose fundamental analyst
ended `low_quality` (debate balance +1.00 and LONG 0.50 before; +0.00 and FLAT 0.15 recorded
again with the flag on 2026-12-07). Since the Phase 4 checkpoint's Tier 3 (2026-12-10: the
grounding check of Codex A4/A5, then re-recorded) its fundamental report passes, nothing is
discounted and the bundle replays LONG 0.45 at balance +0.45; the flagged path is covered by the
debate's unit tests.

**Memory.** Each debater recalls up to `memory_k` (3) lessons (Stage 27, `kind="lesson"`, point
in time, symbol-scoped) for "<role> debate on <symbol>" (0 = no recall).

**Storage and rendering.** `DebateStore` keeps every finished transcript in the lake database's
native `debates` table (`debate_id`, `run_id`, `ticker`, `as_of`, `balance`, the points, the
target, the early-stop round, the turn count, the transcript as JSON), or in memory without a
database. `render_transcript` writes the Markdown for reports: the score, each turn with its
labels, strengths and citations, uncited claims marked "uncited, discounted", concessions and
questions. In the research graph the transcript is published in `FundState.debates`.

**In the research graph.** `atlas.orchestration.research_team` puts the five analysts and the
debate into the graph's slots (`docs/orchestration.md`); `day_inputs_cache_days` (4) bounds how
many decision days of shared inputs (views, regime, `QuantInputs`) it keeps.

Settings (`agents.debate`): `max_rounds` (2, 1–5), `max_claims` (5, 1–10), `uncited_weight`
(0.25, [0, 1)), `key_points` (2, at most `max_claims`), `memory_k` (3, 0–20),
`day_inputs_cache_days` (4, 1–64).

**Recorded run.** `tests/fixtures/recorded/stage-35-debate-aapl-2024-05-01/` holds a live debate
(DeepSeek quick tier, default settings) on the five recorded AAPL 2024-05-01 reports of Stages
29–32 and 34: the exported LLM cache (seven turns, no repair), the transcript and its rendering.
It met its pre-registered criterion (seven turns in order, no low-quality turn or dropped id,
each side contesting the other's opening, the red team contesting its target): bull 13, bear 9,
balance +0.18, the red team attacking the bear (which led after the exchange). Its tests replay
it with no lake data, no key and no provider call, show the citation discount on the real
transcript, and run the whole research graph offline from the six fixtures
(`tests/unit/orchestration/test_graph_recorded.py`).

## The Research Director

Stage 36. The `ResearchDirector` (`atlas.agents.director`, deep tier, no tools) reads the five
reports and the debate (balance and exchange) and writes one `InvestmentThesis` per symbol: direction,
the p10 / p50 / p90 return over the horizon, conviction, catalysts, kill criteria in a small DSL
(`price_below(x)`, `drawdown_from_entry(pct)`, `date_passed(d)`, ...), cited evidence and a rationale.
It sees the debate's low-quality inputs (`DebateTranscript.discounted_inputs`) flagged on their
evidence items and named in the debate's score line; their weight in the balance, and so in the
conviction cap, is already discounted.
Code checks the draft (`director_problems`: one repair turn, then the draft is refused), stores it in
the `ThesisRegistry`, turns it into a `Prediction` and evaluates its kill criteria every day after
(`evaluate_daily`). In the research graph it runs as `director_slot` (`atlas.orchestration.team`). The
whole design, the DSL, the lifecycle, the command line (`atlas research AAPL --date ...`) and the
recorded replay are in [research-director.md](research-director.md).
