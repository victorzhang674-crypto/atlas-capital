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
            "ATLAS_CONTEXT_COMPACT_AT": "100000",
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
    reading = cg.read_context(path)
    assert reading.tokens == 5_000  # input + cache read + cache write + output; subagent ignored
    assert reading.compacted_at is None


def test_compaction_boundary_resets_the_context(tmp_path: Path) -> None:
    path = _transcript(tmp_path / "t.jsonl", [_assistant(90_000), _boundary(91_000, 12_000)])
    assert cg.read_context(path) == cg.ContextReading(tokens=12_000, compacted_at=91_000)
    path = _transcript(
        tmp_path / "t2.jsonl", [_assistant(90_000), _boundary(91_000, 12_000), _assistant(15_000)]
    )
    assert cg.read_context(path) == cg.ContextReading(tokens=15_000, compacted_at=91_000)


def test_reading_only_the_tail_drops_the_cut_line(tmp_path: Path) -> None:
    filler = [{"type": "user", "pad": "x" * 500} for _ in range(50)]
    path = _transcript(tmp_path / "t.jsonl", [_assistant(1_000), *filler, _assistant(7_000)])
    assert cg.read_context(path, max_bytes=2_000).tokens == 7_000
    assert cg.read_context(_transcript(tmp_path / "e.jsonl", [])).tokens is None


def test_garbage_lines_are_skipped(tmp_path: Path) -> None:
    path = tmp_path / "t.jsonl"
    path.write_text(json.dumps(_assistant(3_000)) + "\nnot json\n[1, 2]\n", encoding="utf-8")
    assert cg.read_context(path).tokens == 3_000


# --- what the AI is told ----------------------------------------------------------------


def test_quiet_below_the_warning_threshold(tmp_path: Path, settings: Any) -> None:
    path = _transcript(tmp_path / "t.jsonl", [_assistant(59_000)])
    assert cg.on_activity(_event(path), "PostToolUse", settings) is None


def test_warning_is_given_once(tmp_path: Path, settings: Any) -> None:
    path = _transcript(tmp_path / "t.jsonl", [_assistant(61_000)])
    reply = cg.on_activity(_event(path), "PostToolUse", settings)
    assert reply is not None
    text = reply["hookSpecificOutput"]["additionalContext"]
    assert "61,000 tokens" in text and "Rule 7" in text and "plan the hand-off" in text
    assert "decision" not in reply  # a warning does not block
    assert cg.on_activity(_event(path), "PostToolUse", settings) is None


def test_urgent_blocks_and_repeats_every_n_calls(tmp_path: Path, settings: Any) -> None:
    path = _transcript(tmp_path / "t.jsonl", [_assistant(80_000)])
    replies = [cg.on_activity(_event(path), "PostToolUse", settings) for _ in range(8)]
    spoken = [i for i, r in enumerate(replies) if r is not None]
    assert spoken == [0, 4]  # first call, then after 3 quiet calls
    first = replies[0]
    assert first is not None and first["decision"] == "block"
    assert "HAND OFF NOW" in first["reason"]
    assert cg.SESSION_TOOL in first["reason"] and '"user_asked"' in first["reason"]
    assert "hand_off_to_session" in first["reason"]  # told not to fork the full chat


def test_user_prompt_always_gets_the_urgent_reminder_without_blocking(
    tmp_path: Path, settings: Any
) -> None:
    path = _transcript(tmp_path / "t.jsonl", [_assistant(80_000)])
    for _ in range(2):
        reply = cg.on_activity(_event(path), "UserPromptSubmit", settings)
        assert reply is not None and "decision" not in reply
        assert reply["hookSpecificOutput"]["hookEventName"] == "UserPromptSubmit"


def test_starting_the_continuation_chat_silences_the_guard(tmp_path: Path, settings: Any) -> None:
    path = _transcript(tmp_path / "t.jsonl", [_assistant(95_000)])
    assert cg.on_activity(_event(path), "PostToolUse", settings) is not None
    assert cg.on_activity(_event(path, tool=cg.SESSION_TOOL), "PostToolUse", settings) is None
    for _ in range(5):
        assert cg.on_activity(_event(path), "PostToolUse", settings) is None


def test_an_earlier_compaction_lowers_the_threshold(tmp_path: Path, settings: Any) -> None:
    # compacted at 70k before: 50k is now past warn (60% of 70k = 42k)
    path = _transcript(tmp_path / "t.jsonl", [_boundary(70_000, 10_000), _assistant(50_000)])
    reply = cg.on_activity(_event(path), "PostToolUse", settings)
    assert reply is not None and "~70,000" in reply["hookSpecificOutput"]["additionalContext"]


def test_sessions_are_tracked_separately(tmp_path: Path, settings: Any) -> None:
    path = _transcript(tmp_path / "t.jsonl", [_assistant(61_000)])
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
    reply = cg.on_pre_compact(event, settings, project)
    assert "compacted" in reply["systemMessage"]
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
    assert "COMPACTED" in text and "Rule 7.7" in text
    assert str(snapshots[0]) in text and str(path) in text
    # SessionStart already spoke, so the fallback stays quiet
    small = _transcript(tmp_path / "t2.jsonl", [_assistant(10_000)])
    assert cg.on_activity(_event(small), "PostToolUse", settings) is None


def test_fallback_announces_compaction_once_if_session_start_did_not_run(
    tmp_path: Path, settings: Any
) -> None:
    project = _git_repo(tmp_path / "repo")
    path = _transcript(tmp_path / "t.jsonl", [_assistant(99_000)])
    cg.on_pre_compact({"session_id": "s1", "transcript_path": str(path)}, settings, project)
    small = _transcript(tmp_path / "t2.jsonl", [_assistant(10_000)])
    reply = cg.on_activity(_event(small), "PostToolUse", settings)
    assert reply is not None and "Rule 7.7" in reply["hookSpecificOutput"]["additionalContext"]
    assert cg.on_activity(_event(small), "PostToolUse", settings) is None


# --- the script as the hooks run it -------------------------------------------------------


def _run(tmp_path: Path, hook: str, stdin: str) -> subprocess.CompletedProcess[str]:
    env = {"PATH": "/usr/bin:/bin", "ATLAS_CONTEXT_GUARD_STATE": str(tmp_path / "state")}
    return subprocess.run(
        [sys.executable, str(SCRIPT), hook],
        input=stdin,
        capture_output=True,
        text=True,
        env={**env, "ATLAS_CONTEXT_COMPACT_AT": "100000"},
        timeout=30,
        check=False,
    )


def test_script_prints_hook_json_and_always_exits_zero(tmp_path: Path) -> None:
    path = _transcript(tmp_path / "t.jsonl", [_assistant(80_000)])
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


def test_rule_7_names_the_guard() -> None:
    rules = (REPO / "Project.md").read_text(encoding="utf-8")
    assert "tools/context_guard.py" in rules and "start_session" in rules
    assert ".context-guard/" in (REPO / ".gitignore").read_text(encoding="utf-8")
