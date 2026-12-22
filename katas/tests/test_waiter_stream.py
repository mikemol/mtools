# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses that the waiter's log grows while the child runs, and that a timeout ends its tree.

W1125. W1126's hang witness reads the log's growth, so the log must be written as the child
produces output and not after it ends. ⚑ THE ORDER IS OBSERVED, NOT ASSUMED: the child prints a
line and then blocks on a sentinel file the test creates, so the test sees the line in the log with
no rc line (RUNNING) before the child is allowed to end. Polls are bounded by a deadline.
"""

from __future__ import annotations

import os
import sys
import threading
import time
from typing import TYPE_CHECKING

from mikemol.expect import Having, That, holds

from mikemol.katas import commits, liveness, waiter

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

_DEADLINE_S = 30.0
_POLL_S = 0.05
_FIRST = "first line"
_WAIT = (
    "import sys, time, pathlib\n"
    f"print({_FIRST!r}, flush=True)\n"
    "gate = pathlib.Path(sys.argv[1])\n"
    "while not gate.exists():\n"
    "    time.sleep(0.02)\n"
    "print('last line', flush=True)\n"
)
_TREE = (
    "import os, subprocess, sys, time, pathlib\n"
    "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
    "part = pathlib.Path(sys.argv[1] + '.part')\n"
    "part.write_text(str(child.pid), encoding='utf-8')\n"
    "part.replace(sys.argv[1])\n"
    "time.sleep(60)\n"
)


def _until(condition: Callable[[], bool], what: str) -> None:
    deadline = time.monotonic() + _DEADLINE_S
    while not condition():
        holds(time.monotonic() < deadline, what)
        time.sleep(_POLL_S)


def test_the_log_shows_the_childs_first_line_while_it_is_still_running(tmp_path: Path) -> None:
    """RUNNING with a line in the log, then the sentinel lets it end and the log reads done."""
    log, gate = tmp_path / "fx.log", tmp_path / "gate"
    command: list[str] = [sys.executable, "-c", _WAIT, str(gate)]
    runner = threading.Thread(target=waiter.run, args=(log, command))
    runner.start()
    _until(lambda: log.exists() and _FIRST in log.read_text(encoding="utf-8"), "no first line")
    # This thread's process is the waiter here, as `detach.start` would have recorded it.
    me = os.getpid()
    commits.pid_file(log).write_text(
        f"{me} {liveness.start_of(liveness.PROC, me)}\n", encoding="utf-8"
    )
    That(commits.commit_state(log)).equals(commits.RUNNING)
    gate.write_text("go", encoding="utf-8")
    runner.join(_DEADLINE_S)
    That(commits.commit_state(log)).equals(commits.DONE)
    Having(log.read_text(encoding="utf-8")).contains("last line")


def test_a_command_that_cannot_be_started_is_recorded_not_raised(tmp_path: Path) -> None:
    """A missing binary gives status 127, the reason in the log, and the rc line."""
    log = tmp_path / "fx.log"
    status = waiter.run(log, [str(tmp_path / "no-such-binary")])
    That(status).equals(waiter.NOT_STARTED)
    Having(log.read_text(encoding="utf-8")).contains("cannot start")
    That(commits.commit_state(log)).equals(f"FAILED rc={waiter.NOT_STARTED}")


def test_a_timeout_ends_the_childs_whole_tree_not_just_the_child(tmp_path: Path) -> None:
    """The grandchild a timed-out child started is gone afterwards: its group was ended.

    ⚑ THE TIMEOUT FOLLOWS THE PIDFILE BY AN EVENT (W2632): the backstop is already past when the
    waiter starts, and its first poll's CPU reading returns only once the grandchild's pid is
    written (or the child has ended), so no start-up time decides the verdict.
    """
    log, pidfile = tmp_path / "fx.log", tmp_path / "grandchild.pid"
    command = [sys.executable, "-c", _TREE, str(pidfile)]

    def written(pid: int) -> float:
        ended = os.WEXITED | os.WNOWAIT | os.WNOHANG
        while not pidfile.exists() and os.waitid(os.P_PID, pid, ended) is None:
            time.sleep(_POLL_S)
        return 0.0

    watch = waiter.Watch(_POLL_S, cpu=written)
    status = waiter.run(log, command, timeout=0.0, watch=watch)
    That(status).equals(waiter.TIMED_OUT)
    grandchild = int(pidfile.read_text(encoding="utf-8"))
    _until(lambda: not _alive(grandchild), "the grandchild outlived its group")


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True
