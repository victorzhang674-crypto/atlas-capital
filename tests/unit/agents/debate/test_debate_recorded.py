"""Stage 35 Task 11: the recorded live debate (plan D11). The DeepSeek debate on the five
recorded AAPL 2024-05-01 reports met its pre-registered criterion and replays offline from the
cache (no lake data, no key, no provider call); on that real transcript, uncited claims are
measurably discounted."""

from pathlib import Path

import pytest
from recorded_debate import (
    AS_OF,
    FIXTURE,
    SYMBOL,
    criterion,
    debate_replay_lake,
    expected_transcript,
    recorded_debate_run,
    recorded_reports,
    replay_config,
)

from atlas.agents.debate import DebateProtocol
from atlas.agents.debate.render import render_transcript
from atlas.agents.debate.scoring import score_entries
from atlas.agents.trace import TraceStore
from atlas.core.config import DebateConfig
from atlas.core.types import Claim, DebateEntry, DebatePhase, DebateRole
from atlas.data.view import DataView
from atlas.llm import build_gateway
from atlas.llm.providers.offline import OfflineProvider

WEIGHT = DebateConfig().uncited_weight


def test_the_recorded_debate_replays_offline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Brief acceptance on a real debate: the transcript and balance are produced from the
    recorded reports offline, equal to what the live run returned, and the pre-registered
    criterion holds (complete, evidence-bound, adversarial)."""
    for name in ("DEEPSEEK_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    lake = debate_replay_lake(tmp_path)
    config = replay_config(lake.root)
    gateway = build_gateway(config, lake=lake)
    assert isinstance(gateway.provider, OfflineProvider)
    protocol = DebateProtocol(gateway, config=config, traces=TraceStore())
    result = protocol.run(DataView(lake, AS_OF, config), SYMBOL, recorded_reports())
    t = result.transcript
    run = recorded_debate_run()
    assert t == expected_transcript()
    assert (t.ticker, t.as_of) == (SYMBOL, AS_OF)
    assert {
        d.name: d.prompt_version for d in (protocol.bull, protocol.bear, protocol.red_team)
    } == (run["prompt_versions"])
    assert run["settings"] == config.agents.debate.model_dump(mode="json")
    assert (
        [out.trace.llm_calls for out in result.outputs]
        == [1] * 7
        == [out.trace.cache_hits for out in result.outputs]
    )
    assert result.cost_usd == 0.0
    assert all(out.trace.status == "ok" and out.problems == () for out in result.outputs)
    assert (t.bull_points, t.bear_points, t.balance) == (
        run["bull_points"],
        run["bear_points"],
        run["balance"],
    )
    assert -1.0 <= t.balance <= 1.0
    assert criterion(t) == run["criterion"] == {**run["criterion"], "met": True}
    assert render_transcript(t) + "\n" == (FIXTURE / "transcript.md").read_text(encoding="utf-8")


def _uncite(entry: DebateEntry) -> DebateEntry:
    """`entry` with every claim's evidence removed (the claims as an uncited debater would
    have made them)."""
    claims = tuple(
        Claim(text=c.text, evidence_ids=(), strength=c.strength) for c in entry.turn.claims
    )
    return entry.model_copy(update={"turn": entry.turn.model_copy(update={"claims": claims})})


def test_uncited_claims_are_measurably_discounted_on_the_recorded_debate() -> None:
    """The same recorded debate with the bull's opening claims uncited: those claims weigh
    `uncited_weight` of their strength and no longer count, so the bull loses exactly the
    opening points it had and the balance falls; with the bear's rebuttal uncited, its
    contests no longer knock out the bull's claims they attacked."""
    t = expected_transcript()
    base = score_entries(t.entries, WEIGHT, red_team_target=t.red_team_target)
    opening = 0
    stripped = tuple(
        _uncite(e) if (e.phase, e.turn.speaker) == (DebatePhase.OPENING, DebateRole.BULL) else e
        for e in t.entries
    )
    assert stripped[opening] != t.entries[opening]
    after = score_entries(stripped, WEIGHT, red_team_target=t.red_team_target)
    bull_opening = [c for c in base.claims if c.label.startswith("BULL1.")]
    stood = sum(c.counts for c in bull_opening)
    assert stood > 0
    assert after.bull_points == base.bull_points - stood
    assert after.bear_points == base.bear_points
    # The balance falls whenever the bear holds points; when it holds none (the debate
    # re-recorded 2026-12-10: bull 8, bear 0) both balances are +1.00 and the discount shows in
    # the bull's points alone (asserted above).
    assert after.balance < base.balance or base.bear_points == after.bear_points == 0
    assert after.balance <= base.balance
    for old, new in zip(base.claims, after.claims, strict=True):
        if old.label.startswith("BULL1."):
            assert not new.counts and not new.cited
            assert new.effective_strength == pytest.approx(old.effective_strength * WEIGHT)

    contested_by_bear_rebuttal = {
        c.label for c in base.claims if any(by.startswith("BEAR2.") for by in c.contested_by)
    }
    assert contested_by_bear_rebuttal  # the recorded bear did contest in round 2
    silenced = tuple(
        _uncite(e) if (e.phase, e.turn.speaker) == (DebatePhase.REBUTTAL, DebateRole.BEAR) else e
        for e in t.entries
    )
    quiet = score_entries(silenced, WEIGHT, red_team_target=t.red_team_target)
    for claim in quiet.claims:
        if claim.label in contested_by_bear_rebuttal:
            assert not any(by.startswith("BEAR2.") for by in claim.contested_by)
    rescued = {  # bull claims knocked out only by the bear's (cited) rebuttal
        c.label
        for c in base.claims
        if c.speaker is DebateRole.BULL
        and c.phase is not DebatePhase.FINAL  # a final scores no point either way (A4)
        and c.cited
        and not c.counts
        and c.contested_by
        and all(by.startswith("BEAR2.") for by in c.contested_by)
    }
    assert rescued == {"BULL1.4", "BULL1.5"}
    assert quiet.bull_points == base.bull_points + len(rescued)
    assert quiet.bear_points <= base.bear_points
    # The balance rises unless it is already +1.00 (the bear holds no points; see above).
    assert quiet.balance > base.balance or quiet.balance == base.balance == 1.0
