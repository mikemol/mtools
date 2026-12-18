# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The turns a peer message woke that ended idle: a reply, ready cards, no work after it (W2435).

The loop prompt's line 42 (operator 2026-11-13, "Why does everything seem idle?") says a session
woken by a peer message must not answer and stop while cards are ready. This is its EFFECT WITNESS:
over a transcript it lists each such turn, with the line of the peer message and of the turn's last
record, so the habit is counted instead of felt.

⚑ A TURN IS THE SPAN `turnstart.begins_turn` DELIMITS: it starts at a prompt, a wake, a
notification or a peer message and runs to the record before the next one. Only a turn WOKEN BY A
PEER (`cacheturns.waker` reads `peer`) is judged. A subagent's records are not the turn's.

⚑ THE THREE CONDITIONS, each read from the records and none guessed:
  1. REPLIED: the turn holds a `SendMessage` tool call; the first one is the reply.
  2. READY CARDS AT THE END: the turn holds a Stop-hook block whose text says `ready work and no
     card moved`, which is the hook's own account that cards were ready and none had moved. A
     transcript carries no queue, so the hook's block is the witness of "ready cards"; a turn the
     hook never blocked is not counted, whatever it did, because nothing says cards were ready.
  3. NO WORK AFTER THE REPLY: no tool call after the first reply is a work action, that is a
     `Write`, `Edit` or `NotebookEdit` call, a `mikemol-commit` command, or a
     `mikemol-paths-forward` command with any flag that is not a known reader. A call before
     the reply does not count: the question is what the turn did once it had answered.

⚑ THE WRITER'S FLAGS ARE JUDGED BY THE READERS, NOT THE WRITERS (review 2026-12-18): the writer
has dozens of mutating flags and gains more, so a list of them is always behind. The readers are
few and stable, so a flag nobody listed counts as work, which is the safe direction for a count
of IDLE turns: a turn is never called idle for want of a flag name. The program is the command's
first word past `env` and its assignments, so a command that only mentions the writer is not a
call of it.

⚑ THE TOOL NAME IS READ FROM THE RECORD'S OWN CONTENT, not from `blocks`: a decoded `tool_use`
block keeps the call's input and drops its name, and the name is what tells a reply from a write.
"""

import json
from collections.abc import Iterable
from dataclasses import dataclass
from typing import cast

from mikemol.transcriptstruct.cacheturns import waker
from mikemol.transcriptstruct.records import AssistantRecord, Record, UserRecord
from mikemol.transcriptstruct.turnstart import begins_turn

PEER = "peer"
STOP_HOOK = "stop-hook"
TOOL_USE = "tool_use"
REPLY_TOOL = "SendMessage"
READY_MARKER = "ready work and no card moved"
WRITE_TOOLS = frozenset({"Write", "Edit", "NotebookEdit"})
COMMIT_COMMAND = "mikemol-commit"
WRITER_COMMAND = "mikemol-paths-forward"
READ_ONLY_FLAGS = frozenset(
    {
        "--state",
        "--root",
        "--json",
        "--raw",
        "--verbose",
        "--dry-run",
        "--all",
        "--show",
        "--queue",
        "--check",
        "--check-evidence",
        "--hash",
        "--payload",
        "--verify",
        "--ready-count",
        "--inbound",
        "--ghosts",
        "--standing",
        "--watchdog-line",
        "--blocked-on-list",
        "--working-stale",
        "--ready-older-than",
        "--scan-literal",
        "--commit-message",
        "--retros",
        "--delivered",
        "--unlinked",
        "--overlaps",
    }
)
"""The writer flags that read and change nothing; any other flag of the writer is work."""


@dataclass(frozen=True, slots=True)
class IdleTurn:
    """One peer-woken turn that ended idle: the peer message's line and the turn's last line."""

    peer_line: int
    end_line: int


def _dict(value: object) -> dict[str, object]:
    # The value as a string-keyed dict, empty when it is not one.
    return cast("dict[str, object]", value) if isinstance(value, dict) else {}


def _tool_calls(record: AssistantRecord) -> list[tuple[str, str]]:
    # Each tool call of the record as (tool name, command text); the text is empty off Bash.
    content = _dict(record.raw.get("message")).get("content")
    items = cast("list[object]", content) if isinstance(content, list) else []
    calls: list[tuple[str, str]] = []
    for item in items:
        fields = _dict(item)
        if fields.get("type") == TOOL_USE:
            command = _dict(fields.get("input")).get("command")
            calls.append((str(fields.get("name")), command if isinstance(command, str) else ""))
    return calls


def _program(command: str) -> tuple[str, list[str]]:
    # The program a shell command runs, past a leading `env` with its -u/-C and assignments, and
    # its words; empty when there is none.
    words = command.split()
    while words:
        if words[0] in {"-u", "-C"}:
            del words[:2]
        elif words[0] == "env" or "=" in words[0]:
            del words[0]
        else:
            break
    return (words[0].rsplit("/", 1)[-1], words[1:]) if words else ("", [])


def _is_work(name: str, command: str) -> bool:
    # A queue write, a commit or a file write: a call that moves something.
    if name in WRITE_TOOLS:
        return True
    program, args = _program(command)
    if program == COMMIT_COMMAND:
        return True
    if program == WRITER_COMMAND:
        return any(
            arg.startswith("--") and arg.split("=")[0] not in READ_ONLY_FLAGS for arg in args
        )
    return False


@dataclass(slots=True)
class _Turn:
    # What one turn a peer message woke has shown so far.
    peer_line: int
    end_line: int
    replied: bool = False
    worked_after_reply: bool = False
    ready: bool = False

    def idle(self) -> bool:
        return self.replied and self.ready and not self.worked_after_reply


def _fold(turn: _Turn, record: Record) -> None:
    # Fold one record that continues the turn into what it has shown.
    turn.end_line = record.line
    if isinstance(record, UserRecord):
        text = record.content if isinstance(record.content, str) else json.dumps(record.content)
        if waker(record) == STOP_HOOK and READY_MARKER in text:
            turn.ready = True
    elif isinstance(record, AssistantRecord) and not record.is_sidechain:
        for name, command in _tool_calls(record):
            if turn.replied and _is_work(name, command):
                turn.worked_after_reply = True
            if name == REPLY_TOOL:
                turn.replied = True


def idle_turns(records: Iterable[Record]) -> list[IdleTurn]:
    """Find the turns a peer message woke that answered, saw ready cards, and did no work after.

    Returns:
        one `IdleTurn` per such turn, in transcript order.

    """
    found: list[IdleTurn] = []
    turn: _Turn | None = None
    for record in records:
        if isinstance(record, UserRecord) and begins_turn(record):
            if turn is not None and turn.idle():
                found.append(IdleTurn(turn.peer_line, turn.end_line))
            turn = _Turn(record.line, record.line) if waker(record) == PEER else None
        elif turn is not None:
            _fold(turn, record)
    if turn is not None and turn.idle():
        found.append(IdleTurn(turn.peer_line, turn.end_line))
    return found
