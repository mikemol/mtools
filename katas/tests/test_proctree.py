# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `proctree`: the CPU of a process and all its descendants, from a fake `/proc`.

W1124. ⚑ THE UNRELATED PROCESS IS THE CONTROL: it sits in the same fake `/proc` with the most CPU
of all, and the sum for the root must not include it, so the sum is the tree's and not the host's.
No real `/proc` is read except by the one test that reads the default reader on this very process;
every other process here is a `stat` file written under `tmp_path`.
"""

from __future__ import annotations

import math
import os
from dataclasses import dataclass
from typing import TYPE_CHECKING

from mikemol.expect import That, needed, present

from mikemol.katas import proctree

if TYPE_CHECKING:
    from pathlib import Path

_HZ = 100
_ROOT = 100
_TREE_TICKS = 15 + 20 + 30 + 40
_READS = 5000


def _proc(proc: Path, pid: int, ppid: int, ticks: tuple[int, int], comm: str = "worker") -> None:
    """Write one process's `stat` line, 9 untouched fields between the parent and utime."""
    folder = proc / str(pid)
    folder.mkdir()
    zeros = " ".join(["0"] * 9)
    line = f"{pid} ({comm}) S {ppid} {zeros} {ticks[0]} {ticks[1]} 0 0 20 0 1 0 0 0 0\n"
    (folder / "stat").write_text(line, encoding="utf-8")


def _tree(proc: Path) -> None:
    _proc(proc, _ROOT, 1, (10, 5))
    _proc(proc, 101, _ROOT, (20, 0))
    _proc(proc, 102, _ROOT, (0, 30))
    _proc(proc, 201, 101, (40, 0))
    _proc(proc, 900, 1, (9999, 9999))


def test_the_sum_is_the_root_and_every_descendant_and_not_the_unrelated_process(
    tmp_path: Path,
) -> None:
    """15 + 20 + 30 + 40 = 105 ticks; the 19998-tick stranger is left out."""
    _tree(tmp_path)
    That(proctree.tree_ticks(_ROOT, tmp_path)).equals(_TREE_TICKS)


def test_seconds_are_the_ticks_over_the_tick_rate(tmp_path: Path) -> None:
    """105 ticks at 100 per second is 1.05 s."""
    _tree(tmp_path)
    seconds = proctree.cpu_seconds(_ROOT, tmp_path, _HZ)
    seconds = present(seconds)
    needed(math.isclose(seconds, _TREE_TICKS / _HZ))


def test_a_gone_root_is_none_not_zero(tmp_path: Path) -> None:
    """A finished child and an idle one are different answers."""
    _tree(tmp_path)
    That(proctree.tree_ticks(4242, tmp_path)).is_same(None)
    That(proctree.cpu_seconds(4242, tmp_path, _HZ)).is_same(None)


def test_a_command_name_with_spaces_and_parentheses_is_read_from_the_last_parenthesis(
    tmp_path: Path,
) -> None:
    """The fields are counted after the LAST ')', so a comm like `a (b) c` does not shift them."""
    _proc(tmp_path, _ROOT, 1, (7, 3), comm="a (b) c")
    That(proctree.tree_ticks(_ROOT, tmp_path)).equals(7 + 3)


def test_an_unreadable_entry_is_skipped_and_a_non_process_entry_is_ignored(tmp_path: Path) -> None:
    """A garbled stat and a directory named `self` are left out; the rest still sums."""
    _tree(tmp_path)
    (tmp_path / "self").mkdir()
    (tmp_path / "555").mkdir()
    (tmp_path / "555" / "stat").write_text("garbled", encoding="utf-8")
    That(proctree.tree_ticks(_ROOT, tmp_path)).equals(_TREE_TICKS)


_STAT_FIELDS = 50  # fields after the command name: state, ppid, ..., utime at 11, blkio at 39
_BLKIO_AT = 39


@dataclass(frozen=True)
class _Proc:
    """One fixture process: parent, state letter, CPU ticks, the value of every io counter, threads.

    `threads` is (thread id, run delay in ns, blocked-io ticks) per thread; each thread's state
    letter is the process's own.
    """

    pid: int
    ppid: int
    state: str = "S"
    ticks: tuple[int, int] = (0, 0)
    io: int = 0
    threads: tuple[tuple[int, int, int], ...] = ()


def _stat_line(pid: int, state: str, ppid: int, ticks: tuple[int, int], blkio: int) -> str:
    """Build a full-width `stat` line.

    Returns:
        the line: the state, the parent, the CPU ticks and the blocked-io ticks in place.

    """
    fields = ["0"] * _STAT_FIELDS
    fields[0], fields[1] = state, str(ppid)
    fields[11], fields[12] = str(ticks[0]), str(ticks[1])
    fields[_BLKIO_AT] = str(blkio)
    return f"{pid} (worker) {' '.join(fields)}\n"


def _busy(proc: Path, spec: _Proc) -> None:
    """Write one process: its `stat`, an `io` file, and `task/<tid>/stat` and `schedstat` each."""
    folder = proc / str(spec.pid)
    folder.mkdir()
    line = _stat_line(spec.pid, spec.state, spec.ppid, spec.ticks, 0)
    (folder / "stat").write_text(line, encoding="utf-8")
    ledger = (
        f"rchar: {spec.io}\nwchar: {spec.io}\nsyscr: 9\nsyscw: 9\n"
        f"read_bytes: {spec.io}\nwrite_bytes: {spec.io}\n"
    )
    (folder / "io").write_text(ledger, encoding="utf-8")
    for tid, delay, blocked in spec.threads:
        thread = folder / "task" / str(tid)
        thread.mkdir(parents=True)
        stat = _stat_line(tid, spec.state, spec.ppid, (0, 0), blocked)
        (thread / "stat").write_text(stat, encoding="utf-8")
        (thread / "schedstat").write_text(f"123 {delay} 4\n", encoding="utf-8")


def test_progress_sums_the_four_counters_over_the_tree_and_not_the_stranger(
    tmp_path: Path,
) -> None:
    """W2632: ticks, io (rchar + wchar + read_bytes + write_bytes), run delay and blocked-io ticks.

    ⚑ THE STRANGER IS THE CONTROL: a process outside the tree with the largest of every counter.
    """
    _busy(tmp_path, _Proc(_ROOT, 1, ticks=(10, 5), io=1, threads=((_ROOT, 50, 3),)))
    _busy(tmp_path, _Proc(101, _ROOT, ticks=(20, 0), io=2, threads=((101, 70, 4),)))
    _busy(tmp_path, _Proc(900, 1, ticks=(999, 999), io=999, threads=((900, 9999, 99),)))
    That(proctree.progress(_ROOT, tmp_path)).equals((35, 4 * (1 + 2), 50 + 70, 3 + 4))


def test_a_worker_thread_that_the_main_thread_does_not_show_is_read(tmp_path: Path) -> None:
    """W2632 (R411 cold-08): the main thread sleeps in join while a worker spins or waits to run.

    The CPU ticks of `/proc/<pid>/stat` are THREAD-GROUP totals (fs/proc/array.c), so a worker's
    CPU shows there; the run delay (schedstat) and the blocked-io ticks (delay accounting) are
    PER THREAD, so a worker's live only under `task/<tid>`: the main thread here has none and the
    worker has 500 ns and 7 ticks of them.
    """
    _busy(tmp_path, _Proc(_ROOT, 1, threads=((_ROOT, 0, 0), (150, 500, 7))))
    That(proctree.progress(_ROOT, tmp_path)).equals((0, 0, 500, 7))


def test_a_state_letter_alone_never_decides_and_a_moving_counter_always_does(
    tmp_path: Path,
) -> None:
    """W2632 (R411 cold-11, cold-22): R, S, D, T and Z with the same counters read the same.

    A zombie (Z) and a stopped (T) tree with frozen counters read exactly as a runnable (R) one
    with the same counters, and one nanosecond more of run delay is what changes a reading.
    """
    readings = []
    for state in "RSDTZ":
        proc = tmp_path / state
        proc.mkdir()
        spec = _Proc(_ROOT, 1, state=state, ticks=(1, 1), io=1, threads=((_ROOT, 10, 1),))
        _busy(proc, spec)
        readings.append(proctree.progress(_ROOT, proc))
    That(len(set(readings))).equals(1)
    moved = tmp_path / "moved"
    moved.mkdir()
    _busy(moved, _Proc(_ROOT, 1, state="Z", ticks=(1, 1), io=1, threads=((_ROOT, 11, 1),)))
    That(proctree.progress(_ROOT, moved)).not_equals(readings[0])


def test_a_gone_root_has_no_progress(tmp_path: Path) -> None:
    """W2632: a root that is not a live process is None, not a tuple of zeros."""
    _busy(tmp_path, _Proc(900, 1, io=5))
    That(proctree.progress(_ROOT, tmp_path)).is_same(None)


def test_a_counter_that_cannot_be_read_counts_as_zero_and_the_others_still_count(
    tmp_path: Path,
) -> None:
    """W2632: no `io` file, no `task` listing: the CPU ticks alone are still read."""
    _proc(tmp_path, _ROOT, 1, (7, 3))
    That(proctree.progress(_ROOT, tmp_path)).equals((10, 0, 0, 0))


def test_the_default_reader_sees_this_running_process_move() -> None:
    """W2632 (R411 cold-22): the real `/proc` and the DEFAULT reader, on a process that is running.

    This process is the runnable one: each reading costs it CPU (a tick) or, on a loaded host,
    time waiting to run, so the tuple moves between reads. The loop is bounded by a count of reads
    and no clock, and a reader that never moves fails the assertion and never hangs the test.
    """
    first = proctree.progress(os.getpid())
    first = present(first)
    needed(any(proctree.progress(os.getpid()) != first for _ in range(_READS)))
