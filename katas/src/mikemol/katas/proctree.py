# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The CPU a process and all its descendants have used, read from `/proc` (W1124).

The operator's rule is "avoid wall-clock timeouts": on a host loaded far past its core count,
elapsed time measures contention, not whether work is stuck. A child is stuck when it is neither
writing nor computing, and "computing" has to be read off the whole tree: a commit's real work runs
in the processes it started (the bazel client, its compilers), not in the one the waiter launched,
and `RLIMIT_CPU` is per process, so it would bound almost none of that work.

⚑ THE ANSWER IS THE SUM OF `utime + stime` OVER THE ROOT AND EVERY LIVE DESCENDANT, in clock ticks,
turned into seconds by the tick rate. A process that has already exited is gone from `/proc`, so
the sum can fall when a child ends; a caller asking "is the tree still computing" compares two
readings and must treat a fall as activity (something ended), never as stillness.

⚑ A ROOT THAT IS GONE IS `None`, NOT 0.0: a finished child and an idle one are different answers.
The `/proc` root is an argument, so a test builds a fake tree under `tmp_path`.
"""

import os
from pathlib import Path

PROC = Path("/proc")
"""Where the kernel states every process."""

_AFTER_COMM = 2  # fields counted after the closing parenthesis of the command name
_PPID = 1
_UTIME = 11
_STIME = 12


def _read(proc: Path, pid: str) -> tuple[int, int] | None:
    """Read one process's parent and CPU ticks from its `stat` file.

    The command name may hold spaces and parentheses, so the fields are counted from the LAST
    closing parenthesis.

    Returns:
        (parent pid, utime + stime in ticks), or None when the process is gone or unreadable.

    """
    try:
        text = (proc / pid / "stat").read_text(encoding="utf-8", errors="replace")
        fields = text[text.rindex(")") + _AFTER_COMM :].split()
        return int(fields[_PPID]), int(fields[_UTIME]) + int(fields[_STIME])
    except Exception as caught:
        if not isinstance(caught, (OSError, ValueError, IndexError)):
            raise
        return None


def _children(proc: Path) -> dict[int, list[tuple[int, int]]]:
    """Map every readable process's parent to its (pid, ticks) children.

    Returns:
        parent pid -> [(pid, ticks)].

    """
    table: dict[int, list[tuple[int, int]]] = {}
    for entry in proc.iterdir():
        if not entry.name.isdecimal():
            continue
        row = _read(proc, entry.name)
        if row is not None:
            table.setdefault(row[0], []).append((int(entry.name), row[1]))
    return table


def tree_ticks(root: int, proc: Path = PROC) -> int | None:
    """Sum the CPU ticks of `root` and all its live descendants.

    Returns:
        the ticks, or None when `root` is not a live process.

    """
    own = _read(proc, str(root))
    if own is None:
        return None
    table = _children(proc)
    total, pending = own[1], [root]
    while pending:
        for pid, ticks in table.get(pending.pop(), []):
            total += ticks
            pending.append(pid)
    return total


def cpu_seconds(root: int, proc: Path = PROC, hz: int | None = None) -> float | None:
    """Read the CPU seconds the tree under `root` has used.

    Returns:
        seconds (ticks over the tick rate), or None when `root` is not a live process.

    """
    ticks = tree_ticks(root, proc)
    if ticks is None:
        return None
    return ticks / (os.sysconf("SC_CLK_TCK") if hz is None else hz)


_BLKIO = 39  # delayacct_blkio_ticks, field 42 of stat, counted after the command name
_RUN_DELAY = 1  # schedstat words: ns on the CPU, ns waiting to run, timeslices
_IO_KEYS = ("rchar", "wchar", "read_bytes", "write_bytes")


def _stat_field(path: Path, index: int) -> int:
    """Read one numeric field after the command name of a `stat` file.

    Returns:
        the field, or 0 when the file or the field is not there (an unread counter shows no
        progress, and the other counters still can).

    """
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
        return int(text[text.rindex(")") + _AFTER_COMM :].split()[index])
    except (OSError, ValueError, IndexError):
        return 0


def _word(path: Path, index: int) -> int:
    """Read one numeric word of a `schedstat` file.

    Returns:
        the word, or 0 when the file or the word is not there.

    """
    try:
        return int(path.read_text(encoding="utf-8").split()[index])
    except (OSError, ValueError, IndexError):
        return 0


def _io_bytes(path: Path) -> int:
    """Sum the characters and bytes one process has read and written, from its `io` file.

    Returns:
        rchar + wchar + read_bytes + write_bytes, or 0 when the file cannot be read.

    """
    try:
        pairs = [line.partition(":") for line in path.read_text(encoding="utf-8").splitlines()]
        return sum(int(value) for key, _, value in pairs if key in _IO_KEYS)
    except (OSError, ValueError):
        return 0


def _members(root: int, proc: Path) -> list[int] | None:
    """List `root` and every live descendant.

    Returns:
        the pids, root first, or None when `root` is not a live process.

    """
    if _read(proc, str(root)) is None:
        return None
    table = _children(proc)
    pids, pending = [root], [root]
    while pending:
        for pid, _ticks in table.get(pending.pop(), []):
            pids.append(pid)
            pending.append(pid)
    return pids


def _threads(base: Path) -> list[Path]:
    """List a process's threads, each a directory under its `task`.

    Returns:
        the directories, or none when the process has no `task` listing (it ended, or is a fixture).

    """
    try:
        return sorted(entry for entry in (base / "task").iterdir() if entry.name.isdecimal())
    except OSError:
        return []


def progress(root: int, proc: Path = PROC) -> tuple[int, int, int, int] | None:
    """Read the four counters that move when a tree is doing anything at all.

    ⚑ HUNG MEANS NOTHING ADVANCES, AND A STATE LETTER NEVER DECIDES (github-82, 2026-11-25, widened
    2026-11-27, R411): a tree is LOAD if its CPU, its io counters, any thread's `schedstat` run
    delay (the nanoseconds it spent waiting to run: a starved runnable thread moves this and not
    its CPU) or its blocked-io ticks advance, whatever its state letters say. Each is a sum over
    the root and every live descendant.

    ⚑ WHAT IS READ FROM WHERE (R457 cold-05): utime and stime in `/proc/<pid>/stat` are
    THREAD-GROUP totals (fs/proc/array.c), so the ticks need no per-thread read. The state letter
    and the blocked-io ticks of that file are the MAIN thread's, and the run delay is per thread,
    so those two come from EVERY thread (`task/*`): a tree whose main thread sleeps in `join`
    while a worker spins or waits to run was read as asleep.

    ⚑ THE KERNEL CREDITS EACH COUNTER AT AN EVENT, NOT CONTINUOUSLY (R457 cold-13): the run delay
    when a queued thread ARRIVES on a CPU or is DEQUEUED (`sched_info_arrive`,
    `sched_info_dequeue`), the blocked-io ticks when an I/O wait ENDS (`__delayacct_blkio_end`,
    kernel/delayacct.c). In /proc/PID/io, rchar and wchar are added when a read or write call
    RETURNS, read_bytes when a read bio is submitted and write_bytes when a page is dirtied or
    direct I/O issued, so a page fault can move the byte counts with no call, and none moves while
    a wait is in progress (R495). So a thread that stays queued shows no run delay, and a single D
    wait longer than
    the patience times the poll (120 polls of 5 s, 600 s) shows no blocked-io movement until it
    ends, and neither does any D wait outside `io_schedule`. `D on a saturated disk is load like R`
    holds only within that bound. The blocked-io ticks also read 0 forever unless the kernel has
    `kernel.task_delayacct=1` (luthen sets it in /etc/sysctl.d/62-luthen-delayacct.conf), and
    nothing here checks it (carded: mtools:W3066).

    ⚑ A FALL IS A CHANGE: a descendant that ended leaves the sums, which is activity, never
    stillness, and the caller compares two readings for equality.

    Returns:
        (ticks, io, run delay in ns, blocked-io ticks), or None when `root` is not a live process.
        A counter that cannot be read counts as 0.

    """
    pids = _members(root, proc)
    if pids is None:
        return None
    ticks = io = delay = blocked = 0
    for pid in pids:
        base = proc / str(pid)
        own = _read(proc, str(pid))
        ticks += own[1] if own is not None else 0
        io += _io_bytes(base / "io")
        for thread in _threads(base):
            delay += _word(thread / "schedstat", _RUN_DELAY)
            blocked += _stat_field(thread / "stat", _BLKIO)
    return ticks, io, delay, blocked
