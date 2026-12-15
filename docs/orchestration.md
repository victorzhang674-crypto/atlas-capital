# Orchestration: the fund graph (Stage 28)

The fund runs as a [LangGraph](https://langchain-ai.github.io/langgraph/) graph (spec §11). Stage 28 builds the plumbing and proves it with deterministic stub agents: a typed fund state, one research subgraph per queued symbol fanned out in parallel, a concurrency limit, SQLite checkpoints with resume, and an error policy that drops a failing symbol for the day. The full Fund Day (spec §5) is Stage 55. Code: `src/atlas/orchestration/`.

## State (`state.py`)

`FundState` is a `TypedDict` with the fund-level keys: `as_of`, `regime`, `macro_outlook`, `research_queue`, `reports` (symbol → analyst → `AnalystReport`), `theses` (symbol → `InvestmentThesis`), `proposals` (pod → `PodProposal`), `allocation`, `target`, `risk_decision`, `compliance`, `orders`, `errors` (`NodeError`s).

- Fields that parallel nodes write have reducers: `reports` (`merge_reports`), `theses` and `proposals` (`merge_keyed`), `errors` (`append_errors`). They never mutate their inputs and give the same result in any order. Writing an equal value twice is fine; writing a **different** value under a key that has one raises `OrchestrationError` (two nodes disagreeing is a bug, not a merge).
- Every other field has one writer. Two parallel writes to it make LangGraph raise `InvalidUpdateError`.
- Sequences are lists: a checkpoint turns a top-level tuple into a list, so a resumed state would not equal an uninterrupted one.

`ResearchState` is one symbol's subgraph state (`symbol`, `as_of`, `analyst_reports`, `debate`, `thesis`, plus the output fields); `ResearchInput` is what the fund graph sends it and `ResearchOutput` what it hands back (`reports`, `theses`, `debates`, `errors`). `debate` holds the symbol's `DebateTranscript` (Stage 35); the fund state keeps every symbol's in `debates` (symbol → transcript, merged with `merge_keyed`).

## Research subgraph and fan-out (`research_graph.py`)

Agents plug in through a `ResearchTeam`: `analysts` (name → `AnalystFn`), `debate` (`DebateFn`) and `director` (`DirectorFn`), plain callables that take a `ResearchTask(symbol, as_of)`. Stage 28 uses `stub_team()` (`stubs.py`: the five analysts of spec §6, outputs fixed by BLAKE2b hashes of the task; the stub debate is two scored opening statements); Stage 35's `research_team` wraps the real analysts' `BaseAgent.run` and the debate protocol into the same slots (below). `DebateFn` returns the scored `DebateTranscript` (Stage 35; it was a list of turns before) and `DirectorFn` receives it.

- **One symbol** (`build_research_subgraph`): every analyst starts at once; `join` waits for all of them; then `debate`, `director` and `publish`. Only `publish` writes the symbol's `reports`, `debates` and `theses`. The debate, the director and the fund state see the reports in the team's **roster order**, never in the order LangGraph merged the parallel writes (prompts must not depend on thread timing). Outputs are checked: the right contract type, `ticker`, `as_of` and analyst name (the debate's transcript: type, `ticker`, `as_of`), or a `DataError`. The checkpoint allow-list (`state_types`) also visits every report subclass of `REPORT_TYPES` (`TechnicalReport`, `NewsReport`, `SentimentReport` and their nested types), since a state field typed `AnalystReport` can hold any of them.
- **The day** (`build_research_graph(team, max_concurrency=...)`): `prepare` checks `as_of` (a `date`) and the symbols and de-duplicates the queue; one LangGraph `Send` per symbol starts a research subgraph, all in one step; `collect` joins them and logs `orchestration_research_done` (queued, researched, dropped). An empty queue goes straight to `collect`.
- **Concurrency** (`orchestration.max_concurrency` in `config/fund.yaml`, default 4): at most that many agent calls run at once in the whole graph (a semaphore held only around each call) and at most that many symbols are in flight (LangGraph's own `max_concurrency`, which it applies per graph loop and passes down to subgraphs, so on its own it would allow N symbols × N analysts).

Agents in the analyst slots run on worker threads and may share the day's `DataView`: a view's cache and readers are thread-safe (each result computed once). `tests/integration/test_phase3_run.py` runs real `BaseAgent`s in the graph with the LLM cache, memory, traces and audit log, interrupts and resumes the run, and replays it with no provider.

## The real research team (`team.py`)

`research_team(lake, gateway, config=..., memory=..., traces=..., audit=..., clock=..., macro=..., store=..., inputs=..., registry=...)` (Stage 35) is the `ResearchTeam` of the five Stage 29–34 analysts and the debate; since Stage 36 its director is `director_slot` over the real `ResearchDirector`, publishing to `registry` (a `ThesisRegistry`, in memory by default): see [the Research Director](research-director.md) for the slot's order (resume, review, run, refuse a failing draft, publish, prediction, one episode). The roster is `RESEARCH_ANALYSTS` (`fundamental_analyst`, `technical_analyst`, `news_analyst`, `sentiment_analyst`, `quant_analyst`): each agent's own `name`, which its report states, so the graph's analyst-name check holds.

- **Slots.** `analyst_slot(agent, view_for, regime=..., quant=..., memory=...)` turns an agent into an `AnalystFn`: it runs `agent.run(AgentContext(view_for(day), memory=..., inputs=...))` with the symbol and, where given, the day's `RegimeState` (`inputs["regime"]`, the technical analyst) and `QuantInputs` (`inputs["quant"]`, the quant analyst), and returns an `AnalystResult(report, low_quality)` (a `low_quality` report too: the framework has already capped its confidence; the flag says it still failed its checks after the repair turn). `debate_slot(protocol, view_for, outlook=..., memory=...)` runs `DebateProtocol` on the reports (roster order) and, with an outlook provider (`research_team`'s `macro`: a shared `MacroOutlookCache`; the provider may return the cache's `AgentOutput`, which carries the outlook's flag), the day's `MacroOutlook`, passing the low-quality flags of the reports and the outlook (`low_quality`, see the debate in [agents.md](agents.md)), and returns the transcript. **Review status** (Phase 4 checkpoint, Codex audit A8): the graph keeps each analyst's flag beside its report (`ResearchState.low_quality`) and gives the debate and the Director a `ResearchReports`, a read-only mapping of the reports in roster order that also names the flagged analysts (`.low_quality`); a plain report returned by an analyst counts as passed; the fund state's `reports` stay plain reports. The Director learns the flags from the transcript (`discounted_inputs`). Slots compose: `test_graph_recorded.py` builds a team whose analysts each read their own recorded fixture.
- **The day's inputs** (`DayInputs.from_lake(lake, config)`): the day's `DataView` (one per day, so its thread-safe read caches serve every symbol), regime (`regime_at`) and `QuantInputs` (`load_quant_inputs`), each a `DayCache`: computed once per decision day for every symbol and thread (a per-day lock), at most `agents.debate.day_inputs_cache_days` (4) days kept (least recently used dropped first), a failure cached for the day and re-raised to each consumer from its own traceback (`invalidate(day)` forgets it). They live outside the checkpointed state: a resumed run recomputes them, deterministically for the same lake and day.
- **Failures.** A `QuantInputs` failure fails the quant analyst, so the symbol is dropped (fail safe). A regime `DataError` (no benchmark history) is logged (`team.regime_unavailable`) and the technical analyst (and the macro outlook) run without one: they compute the regime themselves and record the gap item, their documented path. Any other regime failure (`LookAheadError`, a bug) fails the analyst. A macro outlook failure fails the debate.

The acceptance run `tests/unit/orchestration/test_graph_recorded.py` replays the whole research graph offline: the five analysts from their Stage 29–34 fixtures, the debate from the Stage 35 fixture, the stub director, producing the reports, the transcript with its balance, and a thesis.

**Replay** (`replay.py`, Stage 36): `load_bundle` reads a recorded bundle (`tests/fixtures/recorded/stage-36-research-<ticker>-<date>/`) and `replay_team` builds the real team, the Director included, on its recorded slices and `replay_only` caches: no key, no provider, no main lake; a changed prompt is a `CacheMiss`. `atlas research AAPL --date 2024-05-01 --replay` runs it (see [the Research Director](research-director.md)).

## The lightweight research path (`light_research.py`, Stage 40)

The Event-Driven pod researches a name before its earnings on a budget (spec §3 principle 4). `build_light_research_graph(team, max_concurrency=N)` is a reduced copy of the research graph: per symbol, the analysts of a `LightTeam` run in parallel, then `join`, then `publish`: **no debate and no Director** (the pod's PM reads the reports itself). `LightResearchGraph.run(symbols, day)` de-duplicates the symbols, fans out one subgraph per symbol (`Send`) and returns a `LightResearch`: `reports` (symbol → `ResearchReports` in roster order, with the low-quality flags), `failed` (symbol → its `NodeError`s; a failed symbol has no reports) and `integrity_errors`. It shares the research graph's checks of each report, its error policy (a failing analyst drops only its symbol) and its concurrency bound (at most N agent calls and N symbols at once), and runs through `invoke_untraced`. `light_research_team(lake, gateway, ...)` is the real team, roster `LIGHT_ANALYSTS` (`news_analyst`, `quant_analyst`, `technical_analyst`, all quick tier) on `analyst_slot`, with the day's regime and `QuantInputs` from a shared `DayInputs`.

## Error policy (`errors.py`)

Every agent node runs through `guarded(node, work, limiter=...)`:

- an `Exception` from the agent (including `LookAheadError` and `BudgetExceeded`) becomes a `NodeError{node, symbol, as_of, kind, message}` in `errors` and is logged (`orchestration_node_failed`, error level, with the traceback). After `join`, `debate` and `director` the subgraph ends early when the symbol has an error, so the symbol is **dropped** for the day: none of its reports, no debate and no thesis reach the fund state (fail safe, spec §3.6). Other symbols are not affected; their siblings' work goes on. `failed_symbols(errors)` lists the dropped symbols. A `LookAheadError` or a `CacheMiss` (`INTEGRITY_ERRORS`: data from after the cutoff, or a replay that no longer matches its recordings) is recorded the same way but marked `integrity=True`; `integrity_errors(errors)` lists those, so a replay (`atlas research --replay`, Stage 36) or a backtest day (Stages 55 / 56) can fail instead of going on with fewer names. While the LLM vendor is down (`llm.retry.outage_failures` transient failures in a row), every agent call fails at once for `llm.retry.outage_cooldown_seconds` instead of waiting out its timeouts, so a dead vendor drops the day's symbols in minutes, not hours;
- `KeyboardInterrupt`, `SystemExit` and other `BaseException`s stop the run, which can then be resumed;
- LangGraph's control-flow exceptions (`GraphBubbleUp`) pass through.

## Checkpoints and resume (`checkpoint.py`)

`run_graph(graph, inputs, run_id=..., lake_path=cfg.data.lake_path)` runs a graph with a SQLite checkpointer at `<lake>/runs/<run_id>/checkpoints.sqlite` (LangGraph `thread_id` = `run_id`, a 26-char ULID). Checkpoints are written step by step (`durability="sync"`) and each finished task's writes are saved as it finishes. If the run fails or its process is killed, `resume_graph(graph, run_id=..., lake_path=...)` continues from the last checkpoint and re-runs only the unfinished work (finished symbols, and finished analysts of an unfinished symbol, are not called again); the graph must be built the same way. `run_graph` checks the inputs before it writes anything (a malformed input never leaves a checkpoint behind) and refuses a run id that already has a checkpoint; `resume_graph` refuses one without, and one started with a graph built differently: every checkpoint carries the graph's fingerprint (`ResearchGraph.fingerprint`, a SHA-256 of its structure: node names, edges, analyst roster; not the concurrency limit) as metadata. The fingerprint is computed from LangGraph's own export, so a LangGraph upgrade that changes it also refuses runs started before the upgrade (finish them first). Call both inside the run's `run_context` with the same `run_id`: logs and agent traces take their `run_id` from the run context, so a run context of another run is refused. Resuming a finished run returns its final state without calling any agent.

**No tracing.** LangGraph comes with LangSmith, which uploads every run (state and, later, prompts) to an outside service when the environment sets `LANGSMITH_TRACING=true`. Every Atlas entry point (`ResearchGraph.invoke`, `run_graph`, `resume_graph`) runs the graph through `invoke_untraced`, which turns tracing off whatever the environment says. Code that invokes a compiled graph itself must do the same.

The serializer (`serializer()`) may rebuild only the types `state_types()` lists, i.e. every model and enum a state can hold. LangGraph does not raise for another type: it hands it back as a plain dict, so a new state field must use types reachable from the state schemas.

## Diagram

The fund graph with the research subgraph expanded, as exported by `ResearchGraph.mermaid()` for `stub_team()` (a test keeps this block equal to the export; after changing the graph, paste the output of `uv run python -c "from atlas.orchestration import build_research_graph, stub_team; print(build_research_graph(stub_team(), max_concurrency=4).mermaid())"`). Dashed edges are conditional: the `Send` fan-out from `prepare`, and the routers that end a failed symbol's subgraph early.

```mermaid
---
config:
  flowchart:
    curve: linear
---
graph TD;
	__start__([<p>__start__</p>]):::first
	prepare(prepare)
	collect(collect)
	__end__([<p>__end__</p>]):::last
	__start__ --> prepare;
	prepare -.-> collect;
	prepare -.-> research\3a__start__;
	research\3a__end__ --> collect;
	collect --> __end__;
	subgraph research
	research\3a__start__(<p>__start__</p>)
	research\3afundamental(fundamental)
	research\3atechnical(technical)
	research\3anews(news)
	research\3asentiment(sentiment)
	research\3aquant(quant)
	research\3ajoin(join)
	research\3adebate(debate)
	research\3adirector(director)
	research\3apublish(publish)
	research\3a__end__(<p>__end__</p>)
	research\3a__start__ --> research\3afundamental;
	research\3a__start__ --> research\3anews;
	research\3a__start__ --> research\3aquant;
	research\3a__start__ --> research\3asentiment;
	research\3a__start__ --> research\3atechnical;
	research\3adebate -.-> research\3a__end__;
	research\3adebate -.-> research\3adirector;
	research\3adirector -.-> research\3a__end__;
	research\3adirector -.-> research\3apublish;
	research\3afundamental --> research\3ajoin;
	research\3ajoin -.-> research\3a__end__;
	research\3ajoin -.-> research\3adebate;
	research\3anews --> research\3ajoin;
	research\3aquant --> research\3ajoin;
	research\3asentiment --> research\3ajoin;
	research\3atechnical --> research\3ajoin;
	research\3apublish --> research\3a__end__;
	end
	classDef default fill:#f2f0ff,line-height:1.2
	classDef first fill-opacity:0
	classDef last fill:#bfb6fc

```
