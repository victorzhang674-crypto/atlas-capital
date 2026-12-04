# Recorded run: the debate, AAPL, 2024-05-01 (Stage 35)

A live run of `DebateProtocol` (Stage 35: bull, bear, red team) on AAPL as of 2024-05-01, on the
five recorded analyst reports of Stages 29–32 and 34, kept so later stages and CI can replay it
with no lake data, no API key and no provider call
(`tests/unit/agents/debate/test_debate_recorded.py`; the whole research graph offline from the
six fixtures: `tests/unit/orchestration/test_graph_recorded.py`; helper
`tests/unit/agents/debate/recorded_debate.py`).

| Path | What |
|---|---|
| `llm_cache.jsonl` | The run's LLM cache entries, `atlas llm cache export` (seven requests and answers: two openings, two rebuttals, the critique, two finals; no repair turn was needed) |
| `expected_transcript.json` | The `DebateTranscript` the run returned (entries, red-team target, points, balance, the 53 evidence ids) |
| `transcript.md` | The transcript rendered for reports (`render_transcript`) |
| `run.json` | What the run recorded: provider, model, settings, prompt versions, each turn's status and counts, tokens, cost, the pre-registered criterion part by part |

**Inputs.** The reports are the `expected_report.json` of
`stage-29-fundamental-aapl-2024-05-01`, `stage-30-technical-…`, `stage-31-news-…`,
`stage-32-sentiment-…` and `stage-34-quant-…`, each parsed with its analyst's output class, in
the research graph's roster order (fundamental, technical, news, sentiment, quant). No macro
outlook (the only recorded one is of 2020-03-16), no memory. The debate reads no market data
(its evidence is the reports, `atlas.agents.debate.evidence`), so the run used an empty scratch
lake holding only the LLM cache, and so does the replay.

**Recorded** 2026-12-03 (second recording, after the stage audit changed the scoring and the
prompts; the first, with prompts v1, is described in the stage's `worklog.md`) with
`Planning/stages/stage-35-debate/artifacts/record_debate.py` (steps `live`, `export`; output in
that folder's `live-run-2.txt` and `fixture-export-2.txt`):
DeepSeek `deepseek-flash` (quick tier, `openai_compatible`), default `agents.debate`
(`max_rounds` 2, `max_claims` 5, `uncited_weight` 0.25, `key_points` 2), prompts
`debate_bull.j2@v2`, `debate_bear.j2@v2`, `debate_red_team.j2@v2`; seven LLM calls, every turn
status `ok`, 82,181 input + 7,410 output tokens, USD 0.034, 44.4 s.

**Result.** Points: bull 8, bear 1 (cited opening and rebuttal claims left uncontested; final
statements score no point), balance +0.78. After the exchange the bear was ahead (10 to 8: the
bull's rebuttal conceded all five of the bear's opening points), so the red team attacked the
bear (BEAR1.1–1.4 and BEAR2.3): its attacks stand even on the four points the bull had conceded, and the bull's final contests every
claim of the bear's rebuttal; the bear's BEAR1.5 is the one bear point left. No early stop (none
is possible with `max_rounds` 2).

**Pre-registered criterion** (written in the stage's `worklog.md` before recording): (a) the seven
turns in protocol order and the balance equal to the rescoring; (b) no low-quality entry and no
dropped evidence id; (c) in round 2 each side contests a claim of the other side's opening, and
the critique contests a claim of its target. Met by the first live debate of each
recording, part by part (`run.json › criterion`).

**Re-recording** gives another debate (the model is not deterministic) and needs a new
`expected_transcript.json`; any change to a debate prompt, to the evidence texts
(`debate_evidence`) or to one of the five recorded reports changes the requests, so the replay
fails with a cache miss until the fixture is recorded again.
