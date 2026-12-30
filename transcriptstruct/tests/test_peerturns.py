# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""A peer-woken turn that replies, sees ready cards and does no work after is counted (W2435).

⚑ THE ARMS: red is a peer message, a reply, a Stop block saying ready work, and nothing more;
green is the same turn with a queue write, a commit or a file write after the reply. The controls:
work BEFORE the reply does not count, a turn the Stop hook never blocked is not counted, a turn
woken by a human is not judged, and a subagent's work is not the turn's.

⚑ A WRITER FLAG IS WORK UNLESS IT IS A KNOWN READER: the cases below name flags the first cut did
not list (review 2026-12-18), and a command that only mentions the writer is not a call of it.
"""

from __future__ import annotations

import io
import json
from typing import TYPE_CHECKING

import pytest
from mikemol.expect import That

from mikemol.transcriptstruct import peerturns
from mikemol.transcriptstruct.cli import main
from mikemol.transcriptstruct.records import parse_lines

if TYPE_CHECKING:
    from pathlib import Path

_PEER = "<cross-session-message from='x'>a question</cross-session-message>"
_STOP = "Stop hook feedback:\nready work and no card moved this turn: advance W1"
_HUMAN = "please look at this"
_WRITER = "/home/u/bin/mikemol-paths-forward --state q.json "
_COMMIT = "mikemol-commit . --stack s.json"
_ENV_COMMIT = "env -u LOCK -C /tmp /home/u/bin/mikemol-commit . --stack s.json"
_SHOW = _WRITER + "--show W1"
_FIRST = 1
_THIRD = 3
_FOURTH = 4


def _user(text: str) -> str:
    body: dict[str, object] = {"type": "user", "message": {"role": "user", "content": text}}
    return json.dumps(body)


def _call(name: str, command: str = "", *, sidechain: bool = False) -> str:
    block: dict[str, object] = {
        "type": "tool_use",
        "id": "t1",
        "name": name,
        "input": {"command": command} if command else {},
    }
    body: dict[str, object] = {
        "type": "assistant",
        "isSidechain": sidechain,
        "message": {"role": "assistant", "content": [block]},
    }
    return json.dumps(body)


def _idle(lines: list[str]) -> list[peerturns.IdleTurn]:
    return peerturns.idle_turns(parse_lines(lines))


def test_a_peer_turn_that_replies_then_stops_with_ready_cards_is_counted() -> None:
    """The red arm: peer message at line 1, reply, Stop block, and the turn's last record is 3."""
    lines = [_user(_PEER), _call("SendMessage"), _user(_STOP)]
    That(_idle(lines)).equals([peerturns.IdleTurn(_FIRST, _THIRD)])


@pytest.mark.parametrize(
    "work",
    [
        _call("Bash", _WRITER + "--update W1 --status working"),
        _call("Bash", _WRITER + "--embargo path why"),
        _call("Bash", _WRITER + "--lock holder"),
        _call("Bash", _WRITER + "--gate-red reason"),
        _call("Bash", _WRITER + "--block-matching tag"),
        _call("Bash", _WRITER + "--update=W1"),
        _call("Bash", _COMMIT),
        _call("Bash", _ENV_COMMIT),
        _call("Write"),
        _call("Edit"),
        _call("NotebookEdit"),
    ],
)
def test_work_after_the_reply_makes_the_turn_green(work: str) -> None:
    """A queue write (by any flag not a known reader), a commit and a file write each discharge."""
    That(_idle([_user(_PEER), _call("SendMessage"), work, _user(_STOP)])).equals([])


@pytest.mark.parametrize(
    "command",
    [
        _SHOW,
        _WRITER + "--queue --json",
        _WRITER + "--check",
        _WRITER + "--ready-count",
        "grep --update mikemol-paths-forward q.json",
        "ls mikemol-commit",
    ],
)
def test_a_read_only_call_or_a_mere_mention_is_not_work(command: str) -> None:
    """Showing a card changes nothing, and a command that only names a tool is not a call of it."""
    lines = [_user(_PEER), _call("SendMessage"), _call("Bash", command), _user(_STOP)]
    That(_idle(lines)).equals([peerturns.IdleTurn(_FIRST, _FOURTH)])


def test_work_before_the_reply_does_not_discharge_the_turn() -> None:
    """The question is what the turn did once it had answered."""
    lines = [_user(_PEER), _call("Write"), _call("SendMessage"), _user(_STOP)]
    That(_idle(lines)).equals([peerturns.IdleTurn(_FIRST, _FOURTH)])


def test_a_turn_the_stop_hook_never_blocked_is_not_counted() -> None:
    """Nothing in the transcript says cards were ready, so a reply alone is not an idle end."""
    That(_idle([_user(_PEER), _call("SendMessage")])).equals([])


def test_a_peer_turn_with_no_reply_is_not_counted() -> None:
    """The habit is answering and stopping: a turn that never replied is some other failure."""
    That(_idle([_user(_PEER), _call("Bash", _SHOW), _user(_STOP)])).equals([])


def test_a_turn_woken_by_a_human_is_not_judged() -> None:
    """Only a peer wake is the habit this counts."""
    That(_idle([_user(_HUMAN), _call("SendMessage"), _user(_STOP)])).equals([])


def test_a_subagents_work_is_not_the_turns() -> None:
    """A sidechain write after the reply leaves the main turn idle."""
    lines = [_user(_PEER), _call("SendMessage"), _call("Write", sidechain=True), _user(_STOP)]
    That(_idle(lines)).equals([peerturns.IdleTurn(_FIRST, _FOURTH)])


def test_each_peer_turn_is_judged_alone_in_transcript_order() -> None:
    """An idle turn followed by a worked one counts once, at its own lines."""
    lines = [
        _user(_PEER),
        _call("SendMessage"),
        _user(_STOP),
        _user(_PEER),
        _call("SendMessage"),
        _call("Write"),
        _user(_STOP),
    ]
    That(_idle(lines)).equals([peerturns.IdleTurn(_FIRST, _THIRD)])


def test_the_idle_peer_turns_mode_prints_one_line_per_turn_and_the_count(tmp_path: Path) -> None:
    """`--idle-peer-turns` lists each idle turn's two lines, then how many there were."""
    log = tmp_path / "t.jsonl"
    log.write_text("\n".join([_user(_PEER), _call("SendMessage"), _user(_STOP)]), encoding="utf-8")
    out = io.StringIO()
    That(main([str(log), "--idle-peer-turns"], out)).equals(0)
    That(out.getvalue()).equals('{"peer_line": 1, "end_line": 3}\n# 1 idle peer turn(s)\n')


def test_the_idle_peer_turns_mode_with_none_prints_only_the_count(tmp_path: Path) -> None:
    """A transcript with no idle turn prints the zero count and no rows."""
    log = tmp_path / "t.jsonl"
    log.write_text("\n".join([_user(_HUMAN), _call("SendMessage")]), encoding="utf-8")
    out = io.StringIO()
    That(main([str(log), "--idle-peer-turns"], out)).equals(0)
    That(out.getvalue()).equals("# 0 idle peer turn(s)\n")
