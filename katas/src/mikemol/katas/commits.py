# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The detached commit's bookkeeping: the `mikemol-commit` argv, and what its log says happened.

Ported from the host katas.py `commit_state` and the argv half of `prepare_commit` (mtools:W796,
W872). The commit itself is `mikemol-commit`'s (hooks commit_kata): the lock riding along, the
tracked-only pathspec, the trailers and the COMMITTED/REFUSED line live there. This module only
names the request and reads the log a detached run leaves, whose last line is `rc=N`.
"""

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from mikemol.katas import liveness

RUNNING = "RUNNING"
"""A log with no `rc=N` line yet, whose waiter is the live process `detach.start` recorded."""

ABANDONED = "ABANDONED"
"""A log with no `rc=N` line and no live waiter: nothing will ever write the rc."""

DONE = "done"
"""A log whose `rc=` is 0."""

PID_SUFFIX = ".pid"
"""What is appended to a log's name for the file recording its waiter's pid and start time."""

_RC = re.compile(r"rc=(\d+)\s*$")


@dataclass(frozen=True)
class Request:
    """One commit asked for: the repo, the waypoint it lands, its subject and body, its paths.

    `paths` empty means the queue files, which is `mikemol-commit`'s own default.
    """

    repo: str
    waypoint: str
    subject: str
    body: str = ""
    paths: tuple[str, ...] = ()


def commit_argv(binary: Path, request: Request) -> list[str]:
    """Build the `mikemol-commit` argv for one commit.

    Returns:
        the argv, program first.

    """
    argv = [str(binary), request.repo, "--waypoint", request.waypoint, "--subject", request.subject]
    if request.body:
        argv += ["--body", request.body]
    return [*argv, *request.paths]


def pid_file(log: Path) -> Path:
    """Name the file beside a log that holds its waiter's pid and start time.

    Returns:
        the log's path with `.pid` appended.

    """
    return log.with_name(log.name + PID_SUFFIX)


def write_record(log: Path, pid: int) -> None:
    """Record `pid` and its start time beside a log, replacing the old record in one step.

    ⚑ ATOMIC, SO A READER NEVER SEES HALF A RECORD (W3159): the new line is written beside the
    record and renamed over it, so a reader between two runs gets the old record whole or the new
    one whole, never the empty file a truncating write leaves. A pid already gone leaves a record
    with no start time, which `recorded` reads as none.
    """
    target = pid_file(log)
    staged = target.with_name(target.name + ".new")
    staged.write_text(f"{pid} {liveness.start_of(liveness.PROC, pid)}\n", encoding="utf-8")
    staged.replace(target)


def recorded(log: Path) -> tuple[int, str]:
    """Read the waiter's pid and start time that `detach.start` left beside a log.

    Returns:
        the pair, or `(0, "")` when the file is absent or is not `PID START`.

    """
    try:
        pid, start = pid_file(log).read_text(encoding="utf-8").split()
    except (OSError, ValueError):
        return 0, ""
    return (int(pid), start) if pid.isdigit() else (0, "")


def _live_start(pid: int) -> str:
    return liveness.start_of(liveness.PROC, pid)


def _ended(log: Path) -> str:
    # What the log's last line says the child did: '' while it has no `rc=` line.
    match = _RC.search(log.read_text(encoding="utf-8", errors="replace"))
    if match is None:
        return ""
    return DONE if int(match[1]) == 0 else f"FAILED rc={match[1]}"


def commit_state(log: Path, start_of: Callable[[int], str] = _live_start) -> str:
    """Read what the last detached commit of a repo did, from its log and its waiter.

    ⚑ A LOG WITHOUT AN `rc=` LINE IS RUNNING ONLY WHILE ITS WAITER IS ALIVE (W3159). The wrapper
    writes the rc only when the child ends, but a waiter that was killed, or a machine that
    rebooted, leaves a log that never will: read as RUNNING it holds a flush back for good. So
    RUNNING needs the pid and start time `detach.start` recorded to read the same at two readings
    of the process table, and the log read after both to still have no rc. A start time that differs
    is a recycled pid, which is not the waiter. A log with no record at all is ABANDONED.

    `start_of` reads a pid's start time (empty when it is gone); a test plants the answers.
    A missing log is no commit at all, the empty string, including one removed between the readings.

    Returns:
        `RUNNING`, `ABANDONED`, `done`, `FAILED rc=N`, or '' when there is no log.

    """
    try:
        return _state(log, start_of)
    except FileNotFoundError:
        return ""


def _state(log: Path, start_of: Callable[[int], str]) -> str:
    # The reading itself, which raises when the log is not there to be read.
    ended = _ended(log)
    if ended:
        return ended
    pid, start = recorded(log)
    first = start_of(pid)
    second = start_of(pid)
    ended = _ended(log)
    if ended:
        return ended
    return RUNNING if start and first == start and second == start else ABANDONED
