# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `commits`: the `mikemol-commit` argv and a detached commit's log (W872, W3159)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import TYPE_CHECKING

from mikemol.expect import Having, That, holds

from mikemol.katas import commits, liveness
from mikemol.katas.commits import Request

if TYPE_CHECKING:
    from collections.abc import Callable

_BINARY = Path("/opt/hooks/bin/mikemol-commit")
_PID = 4242
_START = "900"
_OTHER = "901"
_PROGRESS = "pre-commit: checking atomicwrite\n"
_ENDED = "COMMITTED fx abc1234 s\n\nrc=0\n"


def _planted(log: Path, text: str, pid: int = _PID, start: str = _START) -> None:
    # A log with its waiter's record beside it, as `detach.start` leaves them.
    log.write_text(text, encoding="utf-8")
    commits.pid_file(log).write_text(f"{pid} {start}\n", encoding="utf-8")


def _readings(*starts: str, between: Callable[[], None] = lambda: None) -> Callable[[int], str]:
    # A process table that answers each reading in turn, running `between` as the last one is taken.
    readings = [0]

    def start_of(pid: int) -> str:
        That(pid).equals(_PID)
        readings[0] += 1
        if readings[0] == len(starts):
            between()
        return starts[readings[0] - 1]

    return start_of


def test_the_argv_names_the_repo_waypoint_and_subject() -> None:
    """The program is first, then the repo, then each flag with its value."""
    argv = commits.commit_argv(_BINARY, Request("fx", "W9", "a subject"))
    That(argv).equals([str(_BINARY), "fx", "--waypoint", "W9", "--subject", "a subject"])


def test_a_body_is_passed_only_when_there_is_one() -> None:
    """An empty body adds no `--body`, so `mikemol-commit` sees no empty argument."""
    plain = commits.commit_argv(_BINARY, Request("fx", "W9", "s"))
    with_body = commits.commit_argv(_BINARY, Request("fx", "W9", "s", body="why"))
    Having(plain).lacks("--body")
    That(with_body[-2:]).equals(["--body", "why"])


def test_explicit_paths_trail_the_argv() -> None:
    """Paths come last; with none given, `mikemol-commit` defaults to the queue files itself."""
    argv = commits.commit_argv(_BINARY, Request("fx", "W9", "s", paths=("a.py", "b.py")))
    That(argv[-2:]).equals(["a.py", "b.py"])
    That(commits.commit_argv(_BINARY, Request("fx", "W9", "s"))[-1]).equals("s")


def test_no_log_is_no_commit(tmp_path: Path) -> None:
    """A repo whose commit was never started has no state to report."""
    holds(not commits.commit_state(tmp_path / "missing.log"))


def test_a_log_without_an_rc_line_and_a_live_waiter_is_running(tmp_path: Path) -> None:
    """The positive control, on the real process table: this very process is the waiter."""
    log = tmp_path / "fx.log"
    start = liveness.start_of(liveness.PROC, os.getpid())
    _planted(log, _PROGRESS, os.getpid(), start)
    That(commits.commit_state(log)).equals(commits.RUNNING)


def test_a_log_without_an_rc_line_and_no_record_is_abandoned_not_running(tmp_path: Path) -> None:
    """⚑ The reading W3159 reverses: an rc-less log nothing is writing to is not in flight."""
    log = tmp_path / "fx.log"
    log.write_text(_PROGRESS, encoding="utf-8")
    os.utime(log, (0, 0))
    That(commits.commit_state(log)).equals(commits.ABANDONED)


def test_a_waiter_gone_at_the_first_reading_is_abandoned(tmp_path: Path) -> None:
    """The record names a process that is not there: no one will write the rc."""
    log = tmp_path / "fx.log"
    _planted(log, _PROGRESS)
    That(commits.commit_state(log, _readings("", _START))).equals(commits.ABANDONED)


def test_a_waiter_gone_between_the_two_readings_is_abandoned(tmp_path: Path) -> None:
    """Alive at the first reading and gone at the second is not running."""
    log = tmp_path / "fx.log"
    _planted(log, _PROGRESS)
    That(commits.commit_state(log, _readings(_START, ""))).equals(commits.ABANDONED)


def test_a_pid_reused_before_the_first_reading_is_not_the_waiter(tmp_path: Path) -> None:
    """The same pid with another start time is another process, however alive."""
    log = tmp_path / "fx.log"
    _planted(log, _PROGRESS)
    That(commits.commit_state(log, _readings(_OTHER, _OTHER))).equals(commits.ABANDONED)


def test_a_pid_reused_between_the_two_readings_is_not_the_waiter(tmp_path: Path) -> None:
    """The waiter ended and its pid was taken again between the readings."""
    log = tmp_path / "fx.log"
    _planted(log, _PROGRESS)
    That(commits.commit_state(log, _readings(_START, _OTHER))).equals(commits.ABANDONED)


def test_an_rc_written_between_the_two_readings_is_its_outcome(tmp_path: Path) -> None:
    """The waiter wrote the rc and ended between the readings: the log's last line decides."""
    log = tmp_path / "fx.log"
    _planted(log, _PROGRESS)

    def finish() -> None:
        log.write_text(_ENDED, encoding="utf-8")

    That(commits.commit_state(log, _readings(_START, "", between=finish))).equals(commits.DONE)


def test_both_readings_alike_with_no_rc_is_running(tmp_path: Path) -> None:
    """The same pair at two readings and an rc-less log after them is the one RUNNING."""
    log = tmp_path / "fx.log"
    _planted(log, _PROGRESS)
    That(commits.commit_state(log, _readings(_START, _START))).equals(commits.RUNNING)


def test_an_rc_of_zero_is_done(tmp_path: Path) -> None:
    """A finished commit that exited 0, with no process table asked."""
    log = tmp_path / "fx.log"
    log.write_text(_ENDED, encoding="utf-8")
    That(commits.commit_state(log, _readings())).equals(commits.DONE)


def test_a_nonzero_rc_names_the_status(tmp_path: Path) -> None:
    """A refused commit reports the exit status it ended with."""
    log = tmp_path / "fx.log"
    log.write_text("REFUSED fx (rc=1): the cause is above\n\nrc=1\n", encoding="utf-8")
    That(commits.commit_state(log)).equals("FAILED rc=1")


def test_only_the_last_line_decides(tmp_path: Path) -> None:
    """An `rc=` inside the output, before the trailer, does not end a still-running commit."""
    log = tmp_path / "fx.log"
    _planted(log, "hook said rc=7 and carried on\nstill working\n")
    That(commits.commit_state(log, _readings(_START, _START))).equals(commits.RUNNING)


def test_a_missing_or_malformed_record_reads_as_none(tmp_path: Path) -> None:
    """No file, a one-word file and a non-numeric pid all read `(0, "")`."""
    log = tmp_path / "fx.log"
    That(commits.recorded(log)).equals((0, ""))
    commits.pid_file(log).write_text("4242\n", encoding="utf-8")
    That(commits.recorded(log)).equals((0, ""))
    commits.pid_file(log).write_text("x 900\n", encoding="utf-8")
    That(commits.recorded(log)).equals((0, ""))
    commits.pid_file(log).write_text(f"{_PID} {_START}\n", encoding="utf-8")
    That(commits.recorded(log)).equals((_PID, _START))
