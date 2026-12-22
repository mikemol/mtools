# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Start a command detached from the caller, leaving its log for `commits.commit_state` to read.

Ported from the host katas.py `start_commit` (mtools:W796, W874). The commit takes minutes to hours
behind a gate, so the kata starts it and returns; the child outlives the caller in its own session,
with no stdio, and writes `LOG` through `waiter` (output, then `rc=N` when it ends).

⚑ THE CHILD GETS THE CALLER'S WHOLE `sys.path` AS `PYTHONPATH`. It runs `python -m
mikemol.katas.waiter`, which must import this distribution and `mikemol.procrun`; in a Bazel
runfiles tree or a venv the caller found them through paths its own interpreter built, which a
bare child would not inherit.

⚑ A DETACHED START IS NOT `procrun.capture`, which waits: that is why this is its own module, with
its own per-file exemption scoped to the one `Popen`.
"""

import os
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from mikemol.katas import commits


def waiter_argv(
    log: Path, argv: Sequence[str], removals: Sequence[Path] = (), timeout: float | None = None
) -> list[str]:
    """Build the argv that runs `argv` under the waiter, writing `log`.

    Returns:
        this interpreter running `mikemol.katas.waiter`, the log, a `--timeout` pair when a limit
        was given, a `--rm` pair per path to remove, then the command.

    """
    command = [sys.executable, "-m", "mikemol.katas.waiter", str(log)]
    if timeout is not None:
        command += ["--timeout", f"{timeout:g}"]
    for path in removals:
        command += ["--rm", str(path)]
    return [*command, *argv]


def start(
    log: Path, argv: Sequence[str], removals: Sequence[Path] = (), timeout: float | None = None
) -> None:
    """Start `argv` detached, with `log` emptied first so a stale `rc=` cannot read as this run's.

    The caller returns at once; poll `commits.commit_state(log)` for the outcome. A `timeout` is the
    wall-clock limit the waiter holds the child to, in seconds.

    ⚑ THE WAITER'S PID AND START TIME ARE RECORDED BESIDE THE LOG BEFORE THIS RETURNS (W3159): a
    log with no `rc=` line reads RUNNING only while that process is alive, so a waiter that was
    killed, or a reboot, leaves an ABANDONED log and not a RUNNING one for good.

    ⚑ THE STARTER IS RECORDED FIRST, FOR THE WINDOW BEFORE THE WAITER EXISTS: the log is emptied and
    the waiter spawned after it, and in between a reader would see this run's empty log against the
    previous run's dead record, read ABANDONED, and start a second commit on the log being written.
    So the starting process, alive until this returns, is recorded before the log is emptied, and
    the waiter's record replaces it, each by an atomic rename (`commits.write_record`). A starter
    killed inside the window leaves ABANDONED, which is true. A waiter already gone leaves a record
    with no start time, which `commits.recorded` reads as none.
    """
    log.parent.mkdir(parents=True, exist_ok=True)
    commits.write_record(log, os.getpid())
    log.write_text("", encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join(entry for entry in sys.path if entry)}
    waiter = subprocess.Popen(
        waiter_argv(log, argv, removals, timeout),
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        env=env,
    )
    commits.write_record(log, waiter.pid)
