"""The context guard behind Project.md Rule 7 (tools/context_guard.py and its hooks)."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "tools" / "context_guard.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("context_guard", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["context_guard"] = module  # dataclasses look the module up by name
    spec.loader.exec_module(module)
    return module


cg = _load()


def _assistant(tokens: int, *, sidechain: bool = False) -> dict[str, Any]:
    usage = {
        "input_tokens": 10,
        "cache_read_input_tokens": tokens - 110,
        "cache_creation_input_tokens": 60,
        "output_tokens": 40,
    }
    return {"type": "assistant", "isSidechain": sidechain, "message": {"usage": usage}}


def _boundary(pre: int, post: int) -> dict[str, Any]:
    return {
        "type": "system",
        "subtype": "compact_boundary",
        "compactMetadata": {"trigger": "auto", "preTokens": pre, "postTokens": post},
    }


def _transcript(path: Path, entries: list[dict[str, Any]]) -> Path:
    path.write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")
    return path


@pytest.fixture
def settings(tmp_path: Path) -> Any:
    return cg.load_settings(
        {
            "ATLAS_CONTEXT_GUARD_STATE": str(tmp_path / "state"),
            "ATLAS_CONTEXT_HANDOFF_AT": "100000",
            "ATLAS_CONTEXT_REMIND_EVERY": "3",
        }
    )


def _event(transcript: Path, tool: str = "Bash", session: str = "s1") -> dict[str, Any]:
    return {"session_id": session, "transcript_path": str(transcript), "tool_name": tool}


# --- reading the context size ---------------------------------------------------------


def test_context_is_the_last_main_chat_usage(tmp_path: Path) -> None:
    path = _transcript(
        tmp_path / "t.jsonl",
        [_assistant(1_000), {"type": "user"}, _assistant(5_000), _assistant(9_999, sidechain=True)],
    )
    # input + cache read + cache write + output; the subagent's usage is ignored
    assert cg.read_context(path) == 5_000


def test_compaction_boundary_resets_the_context(tmp_path: Path) -> None:
    path = _transcript(tmp_path / "t.jsonl", [_assistant(90_000), _boundary(91_000, 12_000)])
    assert cg.read_context(path) == 12_000
    path = _transcript(
        tmp_path / "t2.jsonl", [_assistant(90_000), _boundary(91_000, 12_000), _assistant(15_000)]
    )
    assert cg.read_context(path) == 15_000


def test_reading_only_the_tail_drops_the_cut_line(tmp_path: Path) -> None:
    filler = [{"type": "user", "pad": "x" * 500} for _ in range(50)]
    path = _transcript(tmp_path / "t.jsonl", [_assistant(1_000), *filler, _assistant(7_000)])
    assert cg.read_context(path, max_bytes=2_000) == 7_000
    assert cg.read_context(_transcript(tmp_path / "e.jsonl", [])) is None


def test_garbage_lines_are_skipped(tmp_path: Path) -> None:
    path = tmp_path / "t.jsonl"
    path.write_text(json.dumps(_assistant(3_000)) + "\nnot json\n[1, 2]\n", encoding="utf-8")
    assert cg.read_context(path) == 3_000


# --- what the AI is told ----------------------------------------------------------------


def test_default_limit_is_just_under_one_million_tokens(tmp_path: Path) -> None:
    default = cg.load_settings({"ATLAS_CONTEXT_GUARD_STATE": str(tmp_path / "state")})
    assert default.handoff_at == 930_000
    assert cg.CONTEXT_LIMIT == 1_000_000
    for tokens in (400_000, 700_000, 929_999):
        path = _transcript(tmp_path / f"{tokens}.jsonl", [_assistant(tokens)])
        for hook in ("PostToolUse", "UserPromptSubmit"):
            assert cg.on_activity(_event(path), hook, default) is None
    path = _transcript(tmp_path / "full.jsonl", [_assistant(930_000)])
    assert cg.on_activity(_event(path), "PostToolUse", default) is not None


@pytest.mark.parametrize("bad", ["", "abc", "0", "-5", "nan", "inf"])
def test_bad_limit_falls_back_to_the_default(bad: str) -> None:
    assert cg.load_settings({"ATLAS_CONTEXT_HANDOFF_AT": bad}).handoff_at == 930_000


def test_hand_off_message_blocks_and_repeats_every_n_calls(tmp_path: Path, settings: Any) -> None:
    path = _transcript(tmp_path / "t.jsonl", [_assistant(100_000)])
    replies = [cg.on_activity(_event(path), "PostToolUse", settings) for _ in range(8)]
    spoken = [i for i, r in enumerate(replies) if r is not None]
    assert spoken == [0, 4]  # first call, then after 3 quiet calls
    first = replies[0]
    assert first is not None and first["decision"] == "block"
    assert "100,000 tokens" in first["reason"] and "HAND OFF NOW" in first["reason"]
    assert cg.SESSION_TOOL in first["reason"] and '"user_asked"' in first["reason"]
    assert "hand_off_to_session" in first["reason"]  # told not to fork the full chat


def test_user_prompt_always_gets_the_urgent_reminder_without_blocking(
    tmp_path: Path, settings: Any
) -> None:
    path = _transcript(tmp_path / "t.jsonl", [_assistant(120_000)])
    for _ in range(2):
        reply = cg.on_activity(_event(path), "UserPromptSubmit", settings)
        assert reply is not None and "decision" not in reply
        assert reply["hookSpecificOutput"]["hookEventName"] == "UserPromptSubmit"


def test_starting_the_continuation_chat_silences_the_guard(tmp_path: Path, settings: Any) -> None:
    path = _transcript(tmp_path / "t.jsonl", [_assistant(105_000)])
    assert cg.on_activity(_event(path), "PostToolUse", settings) is not None
    assert cg.on_activity(_event(path, tool=cg.SESSION_TOOL), "PostToolUse", settings) is None
    for _ in range(5):
        assert cg.on_activity(_event(path), "PostToolUse", settings) is None


def test_starting_a_role_chat_early_does_not_silence_the_guard(
    tmp_path: Path, settings: Any
) -> None:
    # An orchestrator starts executors with the same tool (Rule 9.2), long before the limit.
    path = _transcript(tmp_path / "t.jsonl", [_assistant(20_000)])
    assert cg.on_activity(_event(path, tool=cg.SESSION_TOOL), "PostToolUse", settings) is None
    _transcript(path, [_assistant(105_000)])
    assert cg.on_activity(_event(path), "PostToolUse", settings) is not None


def test_an_earlier_compaction_does_not_lower_the_limit(tmp_path: Path, settings: Any) -> None:
    path = _transcript(tmp_path / "t.jsonl", [_boundary(35_000, 10_000), _assistant(90_000)])
    assert cg.on_activity(_event(path), "PostToolUse", settings) is None


def test_subagent_events_are_ignored(tmp_path: Path, settings: Any) -> None:
    path = _transcript(tmp_path / "t.jsonl", [_assistant(105_000)])
    subagent = {**_event(path), "agent_id": "a1", "agent_type": "general-purpose"}
    assert cg.on_activity(subagent, "PostToolUse", settings) is None
    # and it did not use up the main chat's message
    assert cg.on_activity(_event(path), "PostToolUse", settings) is not None


def test_sessions_are_tracked_separately(tmp_path: Path, settings: Any) -> None:
    path = _transcript(tmp_path / "t.jsonl", [_assistant(101_000)])
    assert cg.on_activity(_event(path, session="a"), "PostToolUse", settings) is not None
    assert cg.on_activity(_event(path, session="b"), "PostToolUse", settings) is not None


def test_missing_transcript_is_quiet(tmp_path: Path, settings: Any) -> None:
    assert cg.on_activity(_event(tmp_path / "none.jsonl"), "PostToolUse", settings) is None


# --- compaction ---------------------------------------------------------------------------


def _git_repo(path: Path) -> Path:
    path.mkdir()
    run = lambda *a: subprocess.run(["git", "-C", str(path), *a], check=True, capture_output=True)  # noqa: E731
    run("init", "-q", "-b", "stage-99-test")
    (path / "f.txt").write_text("x\n", encoding="utf-8")
    run("add", "f.txt")
    run("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "stage-99: base")
    (path / "g.txt").write_text("y\n", encoding="utf-8")
    return path


def test_pre_compact_snapshot_and_session_start_message(tmp_path: Path, settings: Any) -> None:
    project = _git_repo(tmp_path / "repo")
    path = _transcript(tmp_path / "t.jsonl", [_assistant(99_000)])
    event = {"session_id": "s1", "transcript_path": str(path), "trigger": "auto"}
    cg.on_pre_compact(event, settings, project)
    snapshots = list((project / ".context-guard").glob("precompact-s1-*.json"))
    assert len(snapshots) == 1
    snap = json.loads(snapshots[0].read_text(encoding="utf-8"))
    assert snap["branch"] == "stage-99-test"
    assert snap["head"].endswith("stage-99: base")
    assert "?? g.txt" in snap["status_short"]
    assert snap["context_tokens"] == 99_000 and snap["transcript_path"] == str(path)

    assert cg.on_session_start({"session_id": "s1", "source": "startup"}, settings) is None
    start = cg.on_session_start({"session_id": "s1", "source": "compact"}, settings)
    assert start is not None
    text = start["hookSpecificOutput"]["additionalContext"]
    assert "Rule 7.7" in text and "git status" in text
    assert str(snapshots[0]) in text and str(path) in text


def test_after_a_compaction_the_same_chat_carries_on(settings: Any) -> None:
    start = cg.on_session_start({"session_id": "s1", "source": "compact"}, settings)
    assert start is not None
    text = start["hookSpecificOutput"]["additionalContext"]
    assert "carry on in this chat" in text and "Do not start a new chat" in text
    assert cg.SESSION_TOOL not in text and "HAND OFF" not in text


def test_a_compaction_prepared_in_advance_is_not_announced(tmp_path: Path, settings: Any) -> None:
    # The app fires PreCompact when it only prepares a compaction; nothing was compacted yet.
    project = _git_repo(tmp_path / "repo")
    path = _transcript(tmp_path / "t.jsonl", [_assistant(60_000)])
    event = {"session_id": "s1", "transcript_path": str(path)}
    cg.on_pre_compact(event, settings, project)
    assert cg.on_activity(_event(path), "PostToolUse", settings) is None
    assert cg.on_activity(_event(path), "UserPromptSubmit", settings) is None


# --- the script as the hooks run it -------------------------------------------------------


def _run(tmp_path: Path, hook: str, stdin: str) -> subprocess.CompletedProcess[str]:
    env = {"PATH": "/usr/bin:/bin", "ATLAS_CONTEXT_GUARD_STATE": str(tmp_path / "state")}
    return subprocess.run(
        [sys.executable, str(SCRIPT), hook],
        input=stdin,
        capture_output=True,
        text=True,
        env={**env, "ATLAS_CONTEXT_HANDOFF_AT": "100000"},
        timeout=30,
        check=False,
    )


def test_script_prints_hook_json_and_always_exits_zero(tmp_path: Path) -> None:
    path = _transcript(tmp_path / "t.jsonl", [_assistant(120_000)])
    done = _run(tmp_path, "post-tool-use", json.dumps(_event(path)))
    assert done.returncode == 0
    reply = json.loads(done.stdout)
    assert reply["decision"] == "block"
    assert reply["hookSpecificOutput"]["hookEventName"] == "PostToolUse"
    for hook, stdin in [("post-tool-use", "not json"), ("nonsense", "{}"), ("session-start", "[]")]:
        bad = _run(tmp_path, hook, stdin)
        assert bad.returncode == 0 and bad.stdout == ""


# --- wiring -----------------------------------------------------------------------------


def test_project_settings_wire_every_hook_to_the_guard() -> None:
    settings = json.loads((REPO / ".claude" / "settings.json").read_text(encoding="utf-8"))
    hooks = settings["hooks"]
    expected = {
        "PostToolUse": "post-tool-use",
        "UserPromptSubmit": "user-prompt-submit",
        "PreCompact": "pre-compact",
        "SessionStart": "session-start",
    }
    for event, argument in expected.items():
        commands = [h["command"] for group in hooks[event] for h in group["hooks"]]
        assert any(f'tools/context_guard.py" {argument}' in c for c in commands), event
    session_start = [g for g in hooks["SessionStart"] if "context_guard" in json.dumps(g)]
    assert session_start and session_start[0].get("matcher") == "compact"


def test_project_settings_let_a_chat_use_its_whole_context() -> None:
    # Without these the app compacts at about 367k tokens, or after an idle hour from 200k.
    settings = json.loads((REPO / ".claude" / "settings.json").read_text(encoding="utf-8"))
    assert settings["autoCompactWindow"] == cg.CONTEXT_LIMIT
    assert settings["idleCompaction"] is False


def test_rule_7_names_the_guard() -> None:
    rules = (REPO / "Project.md").read_text(encoding="utf-8")
    assert "tools/context_guard.py" in rules and "start_session" in rules
    assert ".context-guard/" in (REPO / ".gitignore").read_text(encoding="utf-8")
