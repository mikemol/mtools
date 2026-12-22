# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses that end by ASSERTION for the waiter's two tree rows (W2632, R511).

⚑ A KILL BY HANG IS NOT A KILL BY A TEST. With the group kill removed, the old witness waited on a
child that never ended; with the child left in the waiter's group the kill missed it the same way.
Both rows then read, for the runner, `killed by no test: the suite ended with no progress`. These
two tests read the request and the child's own report, so each row is a plain assertion failure.
"""

from __future__ import annotations

import os
import signal
import sys
from pathlib import Path

import pytest
from mikemol.expect import That

from mikemol.katas import waiter

_FAKE_PID = 4242


class _GoneChild:
    """A child that is already gone: a pid to be signalled at, and a wait that returns at once."""

    def __init__(self) -> None:
        """Start with no wait seen."""
        self.waits = 0

    @property
    def pid(self) -> int:
        """The pid the group kill is addressed to."""
        return _FAKE_PID

    def wait(self) -> int:
        """Count the wait and return at once, as a child that was killed does.

        Returns:
            a zero status.

        """
        self.waits += 1
        return 0


def test_ending_a_child_asks_for_its_whole_group_to_be_killed_then_waits(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`end_tree` signals the child's process group with SIGKILL, then waits once for its end."""
    asked: list[tuple[int, int]] = []

    def record(pid: int, sent: int) -> None:
        asked.append((pid, sent))

    monkeypatch.setattr(os, "killpg", record)
    child = _GoneChild()
    waiter.end_tree(child)
    That(asked).equals([(_FAKE_PID, signal.SIGKILL)])
    That(child.waits).equals(1)


def test_the_child_leads_its_own_process_group_apart_from_the_waiters(tmp_path: Path) -> None:
    """The child prints its group and its own pid: they are equal, and not the waiter's group."""
    log = tmp_path / "group.log"
    code = "import os; print(os.getpgid(0), os.getpid())"
    status = waiter.run(log, [sys.executable, "-c", code])
    That(status).equals(0)
    group, own = log.read_text(encoding="utf-8").split()[:2]
    That(group).equals(own)
    That(int(group)).not_equals(os.getpgrp())
