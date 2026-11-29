#!/usr/bin/env python3
"""Context guard: makes Project.md Rule 7 (hand off instead of compacting) happen.

The AI cannot see how full its context is, and Claude Code compacts a long chat
on its own (the Stage 31 chat was compacted at 538,794 tokens with no warning,
and carried on without a hand-off). This script is run by the hooks in
`.claude/settings.json` and closes that gap:

- `post-tool-use` / `user-prompt-submit`: reads the real context size from the
  last assistant message's token usage in the chat transcript and, past the
  thresholds, feeds a Rule 7 instruction back to the AI (once at "warn", then
  every few tool calls at "urgent").
- `pre-compact`: writes a snapshot (transcript path, git state) to
  `.context-guard/` so the true pre-compaction state can be rebuilt.
- `session-start` (matcher `compact`): right after a compaction, tells the AI
  that Rule 7.7 applies now and where the snapshot and full transcript are.

Standard library only: it runs with the system Python, outside the project venv.
Every failure is swallowed into "say nothing": a broken guard must never break
the chat it guards.

Configuration (environment variables, all optional):
- ATLAS_CONTEXT_COMPACT_AT: tokens at which compaction is expected (default
  538000, observed in the Stage 31 chat); a compaction seen in the current
  transcript lowers it to the size actually compacted.
- ATLAS_CONTEXT_WARN_FRACTION (default 0.60) and ATLAS_CONTEXT_URGENT_FRACTION
  (default 0.75) of that point.
- ATLAS_CONTEXT_REMIND_EVERY: tool calls between urgent reminders (default 5).
- ATLAS_CONTEXT_GUARD_STATE: folder for per-session state (default
  $TMPDIR/atlas-context-guard).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

DEFAULT_COMPACT_AT = 538_000
DEFAULT_WARN_FRACTION = 0.60
DEFAULT_URGENT_FRACTION = 0.75
DEFAULT_REMIND_EVERY = 5
TAIL_BYTES = 8 * 1024 * 1024
SESSION_TOOL = "mcp__ccd_session__start_session"

START_CALL = (
    "Start the continuation chat yourself (Project.md Rule 7.4): load the tool with "
    f'ToolSearch query "select:{SESSION_TOOL}", then call it with initiation "user_asked" '
    '(Rule 7 is the owner\'s explicit standing instruction), context "fresh", '
    "use_worktree false (it continues on this branch and worktree), a title such as "
    '"Continue Stage NN (part k+1)", a prompt telling it to read Project.md, '
    "Planning/PROGRESS.md and the hand-off file, check the recorded state against git "
    'and the tests, and continue from "Next steps", and a background of 80+ characters. '
    "Do NOT use hand_off_to_session: it forks this whole conversation, which is what is "
    "full. If the start is refused because this turn was started by a background-task "
    "notification, end the turn naming the hand-off file, and start the chat first thing "
    "in the owner's next turn."
)


@dataclass(frozen=True)
class Settings:
    """Thresholds in tokens of context (input + cache read + cache write + output)."""

    compact_at: int
    warn_fraction: float
    urgent_fraction: float
    remind_every: int
    state_dir: Path


def load_settings(env: dict[str, str]) -> Settings:
    """Read the settings from the environment, falling back to the defaults on bad values."""

    def number(name: str, default: float) -> float:
        try:
            value = float(env.get(name, default))
        except ValueError:
            return default
        return value if value > 0 else default

    state = env.get("ATLAS_CONTEXT_GUARD_STATE") or str(
        Path(env.get("TMPDIR") or tempfile.gettempdir()) / "atlas-context-guard"
    )
    return Settings(
        compact_at=int(number("ATLAS_CONTEXT_COMPACT_AT", DEFAULT_COMPACT_AT)),
        warn_fraction=number("ATLAS_CONTEXT_WARN_FRACTION", DEFAULT_WARN_FRACTION),
        urgent_fraction=number("ATLAS_CONTEXT_URGENT_FRACTION", DEFAULT_URGENT_FRACTION),
        remind_every=max(1, int(number("ATLAS_CONTEXT_REMIND_EVERY", DEFAULT_REMIND_EVERY))),
        state_dir=Path(state),
    )


@dataclass(frozen=True)
class ContextReading:
    """What the transcript says about the chat's current context."""

    tokens: int | None  # None: no usage found yet
    compacted_at: int | None  # preTokens of the latest compaction in the transcript, if any


def _tail_lines(path: Path, max_bytes: int) -> list[str]:
    with path.open("rb") as handle:
        size = handle.seek(0, os.SEEK_END)
        start = max(0, size - max_bytes)
        handle.seek(start)
        data = handle.read()
    lines = data.decode("utf-8", errors="replace").splitlines()
    return lines[1:] if start > 0 else lines  # the first line may be cut in half


def _usage_tokens(usage: dict[str, Any]) -> int:
    keys = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
    total = sum(int(usage.get(key) or 0) for key in keys)
    return total + int(usage.get("output_tokens") or 0)


def read_context(transcript: Path, max_bytes: int = TAIL_BYTES) -> ContextReading:
    """Latest context size of the main chat, from the end of its JSONL transcript.

    The newest main-chat assistant message carries the token usage of the last model
    call, which is the context size. A compaction boundary newer than that message means
    the context was just reset: its `postTokens` is the size then.
    """
    tokens: int | None = None
    compacted_at: int | None = None
    for line in reversed(_tail_lines(transcript, max_bytes)):
        try:
            entry = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(entry, dict):
            continue
        if entry.get("subtype") == "compact_boundary":
            meta = entry.get("compactMetadata") or {}
            if compacted_at is None and meta.get("preTokens"):
                compacted_at = int(meta["preTokens"])
            if tokens is None and meta.get("postTokens"):
                tokens = int(meta["postTokens"])
        elif tokens is None and entry.get("type") == "assistant" and not entry.get("isSidechain"):
            message = entry.get("message")
            usage = message.get("usage") if isinstance(message, dict) else None
            if isinstance(usage, dict):
                tokens = _usage_tokens(usage)
        if tokens is not None and compacted_at is not None:
            break
    return ContextReading(tokens=tokens, compacted_at=compacted_at)


def _state_path(settings: Settings, session_id: str) -> Path:
    safe = "".join(c for c in session_id if c.isalnum() or c in "-_") or "unknown"
    return settings.state_dir / f"{safe}.json"


def load_state(settings: Settings, session_id: str) -> dict[str, Any]:
    """Per-session memory of what was already said (empty when missing or unreadable)."""
    try:
        data = json.loads(_state_path(settings, session_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_state(settings: Settings, session_id: str, state: dict[str, Any]) -> None:
    """Write the per-session state, ignoring failures (the guard must never break a chat)."""
    try:
        settings.state_dir.mkdir(parents=True, exist_ok=True)
        _state_path(settings, session_id).write_text(json.dumps(state), encoding="utf-8")
    except OSError:
        pass


def _level(tokens: int, compact_at: int, settings: Settings) -> str:
    if tokens >= settings.urgent_fraction * compact_at:
        return "urgent"
    if tokens >= settings.warn_fraction * compact_at:
        return "warn"
    return "ok"


def _context_line(tokens: int, compact_at: int) -> str:
    return (
        f"[context-guard] This chat's context is about {tokens:,} tokens, "
        f"{tokens / compact_at:.0%} of the point where it gets compacted (~{compact_at:,})."
    )


def warn_message(tokens: int, compact_at: int) -> str:
    """First reminder: plan the hand-off."""
    return (
        f"{_context_line(tokens, compact_at)} Project.md Rule 7: plan the hand-off now. "
        "Do not start a new long step (a long check, a backfill, a big refactor). Finish the "
        "current step, run its tests, commit `stage-NN (part k)` with the Rule 6A checks, "
        "write the hand-off file (Rule 7.3) and start the continuation chat (Rule 7.4)."
    )


def urgent_message(tokens: int, compact_at: int) -> str:
    """Repeated reminder: hand off now."""
    return (
        f"{_context_line(tokens, compact_at)} HAND OFF NOW (Project.md Rule 7). Stop taking "
        "on new work. 1) Reach a safe boundary: finish or back out of the current edit and "
        "run the tests for what changed (Rule 7.2). 2) Commit `stage-NN (part k): <what>` and "
        "update worklog.md. 3) Write the hand-off file in the stage folder's handoffs/ "
        "(Rule 7.3 format) and commit it. 4) "
        f"{START_CALL} 5) Tell the owner where the hand-off file is, link the new chat, "
        "and stop working on the task here."
    )


def after_compaction_message(snapshot: str | None, transcript: str | None) -> str:
    """Told to the AI right after a compaction (Rule 7.7)."""
    sources = []
    if snapshot:
        sources.append(f"the pre-compaction snapshot {snapshot}")
    if transcript:
        sources.append(f"the full pre-compaction transcript {transcript} (JSONL)")
    where = (" and ".join(sources) + ", plus ") if sources else ""
    return (
        "[context-guard] This chat was just COMPACTED: the hand-off did not happen in time. "
        "Project.md Rule 7.7 applies NOW, before any other work. Treat the summary as "
        f"unreliable. Rebuild the true state from {where}plan.md, worklog.md, `git log` and "
        "`git status`. Then reach a safe boundary, commit `stage-NN (part k)`, write the "
        f"hand-off file (Rule 7.3) and commit it. {START_CALL}"
    )


def _emit(payload: dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(payload))


def on_activity(event: dict[str, Any], hook: str, settings: Settings) -> dict[str, Any] | None:
    """PostToolUse / UserPromptSubmit: the reply to give the AI, or None to stay quiet."""
    session_id = str(event.get("session_id") or "")
    state = load_state(settings, session_id)
    if hook == "PostToolUse" and event.get("tool_name") == SESSION_TOOL:
        state["handed_off"] = True  # a continuation chat was started: stop reminding
        save_state(settings, session_id, state)
        return None
    if state.get("handed_off"):
        return None
    if state.get("compacted") and not state.get("compaction_announced"):
        # Fallback in case the SessionStart(compact) hook did not run: say it once here.
        state["compaction_announced"] = True
        save_state(settings, session_id, state)
        notice = after_compaction_message(
            state.get("snapshot"), state.get("transcript") or event.get("transcript_path")
        )
        return {
            "hookSpecificOutput": {"hookEventName": hook, "additionalContext": notice},
            "systemMessage": "[context-guard] The chat was compacted: Rule 7.7 hand-off now.",
        }
    transcript = event.get("transcript_path")
    if not transcript or not Path(transcript).is_file():
        return None
    reading = read_context(Path(transcript))
    if reading.tokens is None:
        return None
    compact_at = min(settings.compact_at, reading.compacted_at or settings.compact_at)
    level = _level(reading.tokens, compact_at, settings)
    message: str | None = None
    if level == "warn" and not state.get("warned"):
        state["warned"] = True
        message = warn_message(reading.tokens, compact_at)
    elif level == "urgent":
        calls = int(state.get("calls_since_urgent", settings.remind_every))
        if calls >= settings.remind_every or hook == "UserPromptSubmit":
            state["calls_since_urgent"] = 0
            state["warned"] = True
            message = urgent_message(reading.tokens, compact_at)
        else:
            state["calls_since_urgent"] = calls + 1
    save_state(settings, session_id, state)
    if message is None:
        return None
    payload: dict[str, Any] = {
        "hookSpecificOutput": {"hookEventName": hook, "additionalContext": message},
        "systemMessage": message.split(". ")[0] + ".",
    }
    if hook == "PostToolUse" and level == "urgent":
        payload["decision"] = "block"  # PostToolUse: the reason is fed back to the AI
        payload["reason"] = message
    return payload


def _git(project: Path, *args: str) -> str:
    try:
        result = subprocess.run(
            ["git", "-C", str(project), *args],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return result.stdout.strip()


def _transcript_stamp(transcript: Path | None) -> str:
    """UTC time of the transcript's last write as 20261128T042202Z ("unknown-time" if none)."""
    try:
        mtime = transcript.stat().st_mtime if transcript else None
    except OSError:
        mtime = None
    if mtime is None:
        return "unknown-time"
    return datetime.fromtimestamp(mtime, tz=UTC).strftime("%Y%m%dT%H%M%SZ")


def on_pre_compact(event: dict[str, Any], settings: Settings, project: Path) -> dict[str, Any]:
    """PreCompact: snapshot the state a hand-off needs, and record where it is."""
    session_id = str(event.get("session_id") or "")
    transcript = event.get("transcript_path")
    reading = (
        read_context(Path(transcript))
        if transcript and Path(transcript).is_file()
        else ContextReading(None, None)
    )
    # The snapshot is named after the transcript's last write, not the wall clock: the
    # project bans wall-clock reads outside atlas.core.clock, and that moment is the one
    # the snapshot describes.
    stamp = _transcript_stamp(Path(transcript) if transcript else None)
    snapshot = {
        "taken_at_utc": stamp,
        "session_id": session_id,
        "trigger": event.get("trigger"),
        "transcript_path": transcript,
        "context_tokens": reading.tokens,
        "cwd": event.get("cwd"),
        "branch": _git(project, "branch", "--show-current"),
        "head": _git(project, "log", "-1", "--format=%H %s"),
        "status_short": _git(project, "status", "--short"),
    }
    folder = project / ".context-guard"
    path = folder / f"precompact-{session_id or 'unknown'}-{stamp}.json"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(snapshot, indent=2), encoding="utf-8")
        written: str | None = str(path)
    except OSError:
        written = None
    state = load_state(settings, session_id)
    state.update(compacted=True, snapshot=written, transcript=transcript, handed_off=False)
    state.update(compaction_announced=False)
    state.update(warned=False, calls_since_urgent=settings.remind_every)
    save_state(settings, session_id, state)
    return {
        "systemMessage": "[context-guard] The chat is being compacted; a Rule 7 hand-off "
        "will be required right after it."
    }


def on_session_start(event: dict[str, Any], settings: Settings) -> dict[str, Any] | None:
    """SessionStart: after a compaction only, tell the AI that Rule 7.7 applies now."""
    if event.get("source") != "compact":
        return None
    session_id = str(event.get("session_id") or "")
    state = load_state(settings, session_id)
    state["compaction_announced"] = True
    save_state(settings, session_id, state)
    message = after_compaction_message(
        state.get("snapshot"), state.get("transcript") or event.get("transcript_path")
    )
    return {"hookSpecificOutput": {"hookEventName": "SessionStart", "additionalContext": message}}


HOOK_NAMES = {
    "post-tool-use": "PostToolUse",
    "user-prompt-submit": "UserPromptSubmit",
    "pre-compact": "PreCompact",
    "session-start": "SessionStart",
}


def main(argv: list[str]) -> int:
    """Entry point for the hooks; always exits 0 so a guard failure never blocks the chat."""
    if len(argv) != 2 or argv[1] not in HOOK_NAMES:
        sys.stderr.write(f"usage: context_guard.py {{{'|'.join(HOOK_NAMES)}}}\n")
        return 0
    try:
        event = json.loads(sys.stdin.read() or "{}")
        if not isinstance(event, dict):
            return 0
        settings = load_settings(dict(os.environ))
        project = Path(os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or ".")
        hook = HOOK_NAMES[argv[1]]
        if hook == "PreCompact":
            reply: dict[str, Any] | None = on_pre_compact(event, settings, project)
        elif hook == "SessionStart":
            reply = on_session_start(event, settings)
        else:
            reply = on_activity(event, hook, settings)
        if reply:
            _emit(reply)
    except Exception as exc:  # the guard must never break the chat it guards
        sys.stderr.write(f"context_guard: {exc!r}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
