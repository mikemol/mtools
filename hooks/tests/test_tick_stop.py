# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `tick_stop`: only a held, fresh host tick lock blocks the Stop, and only once."""

from __future__ import annotations

import io
import json
import sys
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from mikemol.expect import Having, That, holds, needed

from mikemol.hooks import entry, hook_argv, tick_stop
from mikemol.hooks.stamps import parse_time
from mikemol.hooks.ticklock import HostLock

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

NOW = datetime(2026, 10, 6, 12, 0, tzinfo=UTC)
FRESH = "2026-10-06T11:58:00Z"
JUST_FRESH = "2026-10-06T11:30:01Z"
JUST_STALE = "2026-10-06T11:30:00Z"
LONG_DEAD = "2026-10-06T08:00:00Z"


def _held(taken_at: str | None) -> HostLock:
    """Build a held lock with the given stamp.

    Returns:
        a lock held by the host session.

    """
    return HostLock(holder="github-b3", taken_at=taken_at)


def _queue(root: Path, doc: dict[str, object]) -> None:
    """Write `doc` as the queue under `root/.claude`."""
    (root / ".claude").mkdir(exist_ok=True)
    (root / ".claude" / "paths-forward.json").write_text(json.dumps(doc), encoding="utf-8")


def _host(root: Path) -> None:
    """Make `root` the host session's directory, the one that carries the katas."""
    katas = root / tick_stop.KATAS
    katas.parent.mkdir(parents=True)
    katas.write_text("# the host's katas\n", encoding="utf-8")


def _block_line(reason: str = tick_stop.REASON) -> str:
    """Return the exact line a block prints.

    Returns:
        the JSON decision line, newline included.

    """
    decision: dict[str, str] = {"decision": "block", "reason": reason}
    return json.dumps(decision) + "\n"


def test_a_fresh_held_lock_gives_the_reason() -> None:
    """A lock taken two minutes ago holds the turn open."""
    That(tick_stop.block_reason(_held(FRESH), NOW)).equals(tick_stop.REASON)


def test_the_stale_bound_is_exact_to_the_second() -> None:
    """One second under thirty minutes still blocks; exactly thirty minutes is a dead holder's."""
    That(tick_stop.block_reason(_held(JUST_FRESH), NOW)).equals(tick_stop.REASON)
    That(tick_stop.block_reason(_held(JUST_STALE), NOW)).is_same(None)
    That(tick_stop.block_reason(_held(LONG_DEAD), NOW)).is_same(None)


def test_no_lock_and_an_unreadable_queue_block_nothing() -> None:
    """Unheld, and a reading that did not happen, both let the turn end."""
    That(tick_stop.block_reason(HostLock(holder=None, taken_at=None), NOW)).is_same(None)
    That(tick_stop.block_reason(None, NOW)).is_same(None)


def test_a_stamp_that_cannot_be_read_blocks_nothing() -> None:
    """A missing, junk or zoneless stamp is absent: it must not stop a turn."""
    That(tick_stop.block_reason(_held(None), NOW)).is_same(None)
    That(tick_stop.block_reason(_held("yesterday"), NOW)).is_same(None)
    That(tick_stop.block_reason(_held("2026-10-06T11:58:00"), NOW)).is_same(None)


def test_the_stamp_parses_with_z_or_an_offset_and_refuses_a_zoneless_one() -> None:
    """parse_time reads `Z` and `+00:00` alike and returns None without a zone."""
    z_form = parse_time("2026-10-06T11:58:00Z")
    z_value = needed(z_form)
    That(z_value).equals(needed(parse_time("2026-10-06T11:58:00+00:00")))
    That(parse_time("2026-10-06T11:58:00")).is_same(None)
    That(parse_time("not a time")).is_same(None)


def test_the_first_stop_with_a_held_lock_prints_the_block(tmp_path: Path) -> None:
    """The decision goes to stdout as JSON, and the exit code stays zero."""
    _host(tmp_path)
    _queue(tmp_path, {"lock": {"holder": "github-b3", "taken_at": FRESH}})
    out, err = io.StringIO(), io.StringIO()
    code = tick_stop.run({"cwd": str(tmp_path)}, NOW, out, err)
    That(code).equals(0)
    That(out.getvalue()).equals(_block_line())
    holds(not err.getvalue())


def test_a_session_that_is_not_the_host_is_told_to_release_its_own_queue(tmp_path: Path) -> None:
    """No katas under the cwd: the lock is the repository's own, so the host's tick end is wrong."""
    _queue(tmp_path, {"lock": {"holder": "mtools-tick-opus", "taken_at": FRESH}})
    out, err = io.StringIO(), io.StringIO()
    That(tick_stop.run({"cwd": str(tmp_path)}, NOW, out, err)).equals(0)
    reason = tick_stop.OWN_REASON.format(holder="mtools-tick-opus", queue=tick_stop.QUEUE)
    That(out.getvalue()).equals(_block_line(reason))
    Having(reason).lacks("katas.py")
    Having(reason).contains("--unlock mtools-tick-opus")
    holds(not err.getvalue())


def test_an_active_stop_hook_says_so_on_stderr_and_does_not_block_again(tmp_path: Path) -> None:
    """Closed once per turn: stop_hook_active turns the block into a note, never a trap."""
    _queue(tmp_path, {"lock": {"holder": "github-b3", "taken_at": FRESH}})
    out, err = io.StringIO(), io.StringIO()
    code = tick_stop.run({"cwd": str(tmp_path), "stop_hook_active": True}, NOW, out, err)
    That(code).equals(0)
    holds(not out.getvalue())
    That(err.getvalue()).equals(tick_stop.ACTIVE_NOTE)


def test_nothing_is_said_when_the_queue_holds_no_lock_or_does_not_exist(tmp_path: Path) -> None:
    """An unheld queue and a missing queue are both silent."""
    _queue(tmp_path, {"waypoints": []})
    out, err = io.StringIO(), io.StringIO()
    That(tick_stop.run({"cwd": str(tmp_path)}, NOW, out, err)).equals(0)
    empty = tmp_path / "empty"
    empty.mkdir()
    That(tick_stop.run({"cwd": str(empty)}, NOW, out, err)).equals(0)
    holds(not out.getvalue())
    holds(not err.getvalue())


def test_main_reads_the_payload_on_stdin_and_uses_the_real_clock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A lock stamped now blocks through main, so the wall clock reaches the decision."""
    taken = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    _host(tmp_path)
    _queue(tmp_path, {"lock": {"holder": "github-b3", "taken_at": taken}})
    stop_payload: dict[str, str] = {"hook_event_name": "Stop", "cwd": str(tmp_path)}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(stop_payload)))
    That(tick_stop.main()).equals(0)
    That(capsys.readouterr().out).equals(_block_line())


def test_main_allows_a_payload_that_is_not_json_and_says_so(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A guard that cannot read its input must not trap the turn."""
    monkeypatch.setattr(sys, "stdin", io.StringIO("not json"))
    That(tick_stop.main()).equals(0)
    captured = capsys.readouterr()
    holds(not captured.out)
    Having(captured.err).contains("not JSON")


def test_the_console_entry_refuses_an_argument_before_reading_stdin(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The argv contract: a hook takes no arguments, and the refusal names the program."""
    monkeypatch.setattr(sys, "argv", ["mikemol-hook-tick-stop", "--help"])
    That(entry.tick_stop_main()).equals(hook_argv.EXIT_REFUSED)
    Having(capsys.readouterr().err).contains("mikemol-hook-tick-stop")


def test_a_working_set_that_skips_the_published_round_blocks_the_stop_once(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W1948: W1 is in the round and ready while outside W7 is worked; a repeat stop is free."""
    root = tmp_path / "mtools"
    root.mkdir()
    cards = [{"symbol": "W1", "status": "ready"}, {"symbol": "W7", "status": "working"}]
    _queue(root, {"waypoints": cards})
    round_file = tmp_path / "round.json"
    head = '{"as_of": "2026-10-06T11:00:00Z"}\n'
    row = '{"repo": "mtools", "symbol": "W1", "rank": "1", "salience": "1"}\n'
    round_file.write_text(head + row, encoding="utf-8")
    monkeypatch.setenv("MIKEMOL_ROUND_FILE", str(round_file))
    out, err = io.StringIO(), io.StringIO()
    That(tick_stop.run({"cwd": str(root)}, NOW, out, err)).equals(0)
    Having(out.getvalue()).contains("take W1 first")
    again = io.StringIO()
    That(tick_stop.run({"cwd": str(root), "stop_hook_active": True}, NOW, again, err)).equals(0)
    holds(not again.getvalue())


def test_a_mark_on_a_card_with_a_scratch_worktree_is_admitted_through_the_stop_hook(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W2321: the same working set as above, with git's record of a scratch tree for W7, ends free.

    ⚑ NO ENVIRONMENT VARIABLE IS SET FOR THE TREE: the hook runs in the harness's environment, so
    the exemption has to be read from the repository, and this runs the real `tick_stop.run`.
    """
    root = tmp_path / "mtools"
    root.mkdir()
    cards = [{"symbol": "W1", "status": "ready"}, {"symbol": "W7", "status": "working"}]
    _queue(root, {"waypoints": cards})
    round_file = tmp_path / "round.json"
    head = '{"as_of": "2026-10-06T11:00:00Z"}\n'
    row = '{"repo": "mtools", "symbol": "W1", "rank": "1", "salience": "1"}\n'
    round_file.write_text(head + row, encoding="utf-8")
    monkeypatch.setenv("MIKEMOL_ROUND_FILE", str(round_file))
    monkeypatch.delenv("MIKEMOL_SCRATCH_ROOT", raising=False)
    err = io.StringIO()
    blocked = io.StringIO()
    That(tick_stop.run({"cwd": str(root)}, NOW, blocked, err)).equals(0)
    Having(blocked.getvalue()).contains("take W1 first")
    record = root / ".git" / "worktrees" / "mtools-W7"
    record.mkdir(parents=True)
    (record / "HEAD").write_text("ref: refs/heads/scratch/W7\n", encoding="utf-8")
    tree = tmp_path / "trees" / "mtools-W7"
    tree.mkdir(parents=True)
    (tree / ".git").write_text(f"gitdir: {record}\n", encoding="utf-8")
    (record / "gitdir").write_text(f"{tree}/.git\n", encoding="utf-8")
    free = io.StringIO()
    That(tick_stop.run({"cwd": str(root)}, NOW, free, err)).equals(0)
    holds(not free.getvalue())


def test_a_running_reviewer_lets_an_idle_turn_end_and_a_finished_one_does_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W2182: while a subagent of the session runs, the round block is not printed."""
    root = tmp_path / "mtools"
    root.mkdir()
    cards = [{"symbol": "W1", "status": "ready"}, {"symbol": "W7", "status": "working"}]
    _queue(root, {"waypoints": cards})
    round_file = tmp_path / "round.json"
    head = '{"as_of": "2026-10-06T11:00:00Z"}\n'
    row = '{"repo": "mtools", "symbol": "W1", "rank": "1", "salience": "1"}\n'
    round_file.write_text(head + row, encoding="utf-8")
    monkeypatch.setenv("MIKEMOL_ROUND_FILE", str(round_file))
    session = tmp_path / "s1.jsonl"
    folder = session.with_suffix("") / "subagents"
    folder.mkdir(parents=True)
    agent = folder / "agent-rev.jsonl"
    agent.write_text('{"type": "assistant"}\n', encoding="utf-8")
    payload: dict[str, object] = {"cwd": str(root), "transcript_path": str(session)}
    err = io.StringIO()
    quiet = io.StringIO()
    That(tick_stop.run(payload, NOW, quiet, err)).equals(0)
    holds(not quiet.getvalue())
    agent.write_text('{"toolEndsTurn": true}\n', encoding="utf-8")
    blocked = io.StringIO()
    That(tick_stop.run(payload, NOW, blocked, err)).equals(0)
    Having(blocked.getvalue()).contains("take W1 first")
