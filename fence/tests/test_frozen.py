# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""A freeze record names what it stopped by pid and start time; the janitor resumes only that."""

from __future__ import annotations

import os
import signal
import threading
from pathlib import Path

from mikemol.expect import That, holds, needed, present

from mikemol.fence import frozen
from mikemol.fence.frozen import Ident, Record

OWNER = Ident(100, 5000)
CHILD_A = Ident(201, 6000)
CHILD_B = Ident(202, 6100)
START = 7777
LATE_STOP_S = 0.2


def _stop_later(pid: int) -> threading.Timer:
    """Send SIGSTOP to `pid` after LATE_STOP_S, so the stop lands after the waiter has begun.

    Returns:
        the started timer, which the caller cancels and joins.

    """
    timer = threading.Timer(LATE_STOP_S, os.kill, args=(pid, signal.SIGSTOP))
    timer.start()
    return timer


def _stat(start: int, comm: str = "worker") -> str:
    # `pid (comm) state ppid ... starttime`: field 22 is the 20th word after the closing paren.
    return f"1 ({comm}) S " + " ".join(["1"] * 18) + f" {start} 0 0\n"


def _plant(proc: Path, who: Ident, comm: str = "worker") -> None:
    (proc / str(who.pid)).mkdir(parents=True, exist_ok=True)
    (proc / str(who.pid) / "stat").write_text(_stat(who.start, comm), encoding="utf-8")


def _record(*stopped: Ident, owner: Ident = OWNER) -> Record:
    return Record(owner, "kine-latency", "2026-11-13T10:00:00+00:00", tuple(stopped))


class _Signals:
    """Stand in for os.kill and remember every (pid, signal)."""

    def __init__(self) -> None:
        self.sent: list[tuple[int, int]] = []

    def __call__(self, pid: int, number: int) -> None:
        self.sent.append((pid, number))


def test_start_time_reads_field_22_even_when_the_name_has_parentheses(tmp_path: Path) -> None:
    """The word after the LAST closing paren is the anchor, so a name like `a) b (c` is safe."""
    _plant(tmp_path, Ident(9, START), comm="a) b (c")
    That(frozen.start_time(9, tmp_path)).equals(START)


def test_a_missing_or_short_stat_has_no_start_time(tmp_path: Path) -> None:
    """A gone process, a truncated file and a non-numeric field are all None, never a raise."""
    That(frozen.start_time(1, tmp_path)).is_same(None)
    (tmp_path / "2").mkdir()
    (tmp_path / "2" / "stat").write_text("2 (x) S 1\n", encoding="utf-8")
    That(frozen.start_time(2, tmp_path)).is_same(None)
    (tmp_path / "3").mkdir()
    garbled = _stat(1).replace(" 1 0 0\n", " x 0 0\n")
    (tmp_path / "3" / "stat").write_text(garbled, encoding="utf-8")
    That(frozen.start_time(3, tmp_path)).is_same(None)


def test_a_reused_pid_is_not_the_recorded_process(tmp_path: Path) -> None:
    """Same pid, other start time: alive is False, so the janitor would never signal it."""
    _plant(tmp_path, Ident(OWNER.pid, OWNER.start + 1))
    holds(not frozen.alive(OWNER, tmp_path))
    _plant(tmp_path, OWNER)
    needed(frozen.alive(OWNER, tmp_path))


def test_a_record_round_trips_and_leaves_no_temp_file(tmp_path: Path) -> None:
    """Write then read gives the same record, and only the record file is left."""
    record = _record(CHILD_A, CHILD_B)
    path = frozen.write(tmp_path / "state", record)
    That(frozen.read(path)).equals(record)
    That([p.name for p in path.parent.iterdir()]).equals([path.name])


def test_a_torn_or_foreign_file_is_no_record_and_is_never_deleted(tmp_path: Path) -> None:
    """records() skips what it cannot read and the janitor leaves it alone."""
    (tmp_path / "torn.json").write_text('{"owner": [1, ', encoding="utf-8")
    (tmp_path / "other.json").write_text('{"owner": "x", "pids": 1}', encoding="utf-8")
    That(frozen.records(tmp_path)).equals([])
    That(frozen.janitor(tmp_path, tmp_path / "proc", _Signals())).equals([])
    That(sorted(p.name for p in tmp_path.glob("*.json"))).equals(["other.json", "torn.json"])


def test_the_janitor_resumes_a_dead_owners_matching_pids_and_removes_the_record(
    tmp_path: Path,
) -> None:
    """The owner is gone; A still matches; B's pid was reused: only A gets SIGCONT."""
    proc = tmp_path / "proc"
    _plant(proc, CHILD_A)
    _plant(proc, Ident(CHILD_B.pid, CHILD_B.start + 1))
    state = tmp_path / "state"
    path = frozen.write(state, _record(CHILD_A, CHILD_B))
    signals = _Signals()
    That(frozen.janitor(state, proc, signals)).equals([CHILD_A.pid])
    That(signals.sent).equals([(CHILD_A.pid, signal.SIGCONT)])
    holds(not path.exists())


def test_the_janitor_leaves_a_live_owners_record_and_signals_nothing(tmp_path: Path) -> None:
    """A record whose owner is still that process is in use: nothing is resumed or removed."""
    proc = tmp_path / "proc"
    _plant(proc, OWNER)
    _plant(proc, CHILD_A)
    state = tmp_path / "state"
    path = frozen.write(state, _record(CHILD_A))
    signals = _Signals()
    That(frozen.janitor(state, proc, signals)).equals([])
    That(signals.sent).equals([])
    needed(path.exists())
    That(frozen.live(state, proc)).equals([_record(CHILD_A)])


def test_a_pid_that_vanishes_between_the_check_and_the_signal_is_skipped(tmp_path: Path) -> None:
    """ProcessLookupError from kill is not an error; the record is still removed."""
    proc = tmp_path / "proc"
    _plant(proc, CHILD_A)
    state = tmp_path / "state"
    path = frozen.write(state, _record(CHILD_A))

    def gone(_pid: int, _number: int) -> None:
        raise ProcessLookupError

    That(frozen.janitor(state, proc, gone)).equals([])
    holds(not path.exists())


def test_a_pid_that_may_not_be_signalled_does_not_strand_the_rest_or_the_next_record(
    tmp_path: Path,
) -> None:
    """b65, the D1 rule: a denied pid ahead of a resumable one, and a second dead owner's record."""
    other_owner, third = Ident(101, 5001), Ident(203, 6200)
    proc = tmp_path / "proc"
    for who in (CHILD_A, CHILD_B, third):
        _plant(proc, who)
    state = tmp_path / "state"
    first = frozen.write(state, _record(CHILD_A, CHILD_B))
    second = frozen.write(state, _record(third, owner=other_owner))
    sent: list[int] = []

    def kill(pid: int, _number: int) -> None:
        if pid == CHILD_A.pid:
            raise PermissionError
        sent.append(pid)

    That(sorted(frozen.janitor(state, proc, kill))).equals([CHILD_B.pid, third.pid])
    That(sorted(sent)).equals([CHILD_B.pid, third.pid])
    # ⚑ A TOMBSTONE, NOT AN ABSENCE (github-cb): the denied pid stays findable, named alone.
    needed(first.exists())
    That([record.stopped for _, record in frozen.records(state)]).equals([(CHILD_A,)])
    holds(not second.exists())


def test_named_leaves_out_a_pid_that_cannot_be_read(tmp_path: Path) -> None:
    """Only readable processes are recorded, with their real start times."""
    _plant(tmp_path, CHILD_A)
    That(frozen.named([CHILD_A.pid, 404], tmp_path)).equals((CHILD_A,))


def _status_after(pid: int, flag: int) -> int:
    """Wait for the kernel's report of a child's change and return its wait status.

    ⚑ waitpid IS THE HAPPENS-BEFORE: `os.kill` returns before the target has processed SIGSTOP, so
    a read of its state right after can still say S, and a count of back-to-back reads of /proc
    (5000 of them, the earlier shape) finishes before a loaded host schedules the child. waitpid
    returns exactly when the kernel has stopped or continued it, so there is no clock and no count.

    Returns:
        the wait status the kernel reports for `flag`.

    """
    return os.waitpid(pid, flag)[1]


def test_a_stop_that_lands_late_is_still_seen_by_the_kernels_report() -> None:
    """A stop sent after a delay is seen: waitpid waits for the kernel, in either order."""
    child = os.fork()
    if child == 0:
        signal.pause()
        os._exit(0)
    late = _stop_later(child)
    try:
        needed(os.WIFSTOPPED(_status_after(child, os.WUNTRACED)))
    finally:
        late.cancel()
        late.join()
        os.kill(child, signal.SIGKILL)
        os.waitpid(child, 0)


def test_a_real_stopped_child_is_continued_by_the_janitor(tmp_path: Path) -> None:
    """The real-process arm: a child stopped under a dead owner's record reads T, then not T."""
    child = os.fork()
    if child == 0:
        signal.pause()
        os._exit(0)
    try:
        who = frozen.identify(child)
        who = present(who)
        os.kill(child, signal.SIGSTOP)
        needed(os.WIFSTOPPED(_status_after(child, os.WUNTRACED)))
        state = tmp_path / "state"
        frozen.write(state, _record(who, owner=Ident(0, 0)))
        That(frozen.janitor(state)).equals([child])
        needed(os.WIFCONTINUED(_status_after(child, os.WCONTINUED)))
    finally:
        os.kill(child, signal.SIGKILL)
        os.waitpid(child, 0)
