# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `waiter`: a command's output then `rc=N` in its log, and the cleanup after it."""

from __future__ import annotations

import sys
from pathlib import Path

from mikemol.expect import Having, That, holds

from mikemol.katas import commits, waiter

_THREE = "import sys; print('out', flush=True); sys.stderr.write('err\\n'); sys.exit(3)"
_EXIT_THREE = [sys.executable, "-c", _THREE]
_OK = [sys.executable, "-c", "print('fine')"]
_STATUS = 3
_SHORT = 0.2
_PROC = Path("/proc")


def test_the_log_gets_the_output_then_an_rc_line(tmp_path: Path) -> None:
    """Both streams are captured, and the last line is the status `commit_state` reads."""
    log = tmp_path / "fx.log"
    status = waiter.run(log, _EXIT_THREE)
    That(status).equals(_STATUS)
    That(log.read_text(encoding="utf-8")).equals("out\nerr\n\nrc=3\n")
    That(commits.commit_state(log)).equals("FAILED rc=3")


def test_a_clean_run_reads_as_done(tmp_path: Path) -> None:
    """An exit of 0 is `done` to the reader."""
    log = tmp_path / "fx.log"
    That(waiter.run(log, _OK)).equals(0)
    That(commits.commit_state(log)).equals(commits.DONE)


def test_the_removals_are_removed_after_a_success(tmp_path: Path) -> None:
    """A probe's temp index goes whatever the command did."""
    leftover = tmp_path / "next-index.lock"
    leftover.write_text("x", encoding="utf-8")
    waiter.run(tmp_path / "fx.log", _OK, [leftover])
    holds(not leftover.exists())


def test_the_removals_are_removed_after_a_failure(tmp_path: Path) -> None:
    """The stale-lock lesson: a failing command still leaves nothing behind."""
    leftover = tmp_path / "index.lock"
    leftover.write_text("x", encoding="utf-8")
    waiter.run(tmp_path / "fx.log", _EXIT_THREE, [leftover])
    holds(not leftover.exists())


def test_a_removal_that_is_already_gone_is_not_an_error(tmp_path: Path) -> None:
    """The cleanup tolerates a path the command already removed."""
    status = waiter.run(tmp_path / "fx.log", _OK, [tmp_path / "never-existed"])
    That(status).equals(0)


def _alive_with(token: str) -> list[str]:
    """List the processes whose command line carries `token`, read from /proc.

    Returns:
        their pids as text; empty when none is running.

    """
    found: list[str] = []
    for entry in _PROC.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            words = (entry / "cmdline").read_bytes()
        except OSError:
            continue
        if token.encode("utf-8") in words:
            found.append(entry.name)
    return found


def test_a_command_that_outlasts_its_timeout_is_recorded_as_timed_out(tmp_path: Path) -> None:
    """The child is abandoned, the log says so, and the status is the one `mikemol-commit` uses.

    ⚑ THE CHILD IS FOUND BY A TOKEN ON ITS COMMAND LINE, NOT BY THE PID IT PRINTS: the backstop
    here is a wall clock, and on a loaded host it fired before the child's interpreter had printed
    anything, so the log began with the timeout line and the pid parse failed (a flake that refused
    a gate, 2026-10-20). Whatever the timing, the property is that no process carrying the token
    is left alive.

    ⚑ THE TOKEN NAMES THIS PROCESS (W2632): `tmp_path.name` is the same text in every concurrent
    run of this test, and /proc is shared, so a second run's live child read as this run's leak.
    """
    log = tmp_path / "fx.log"
    token = f"waiter-probe-{(_PROC / 'self').readlink()}-{tmp_path.name}"
    command = [sys.executable, "-c", "import time; time.sleep(600)", token]
    status = waiter.run(log, command, timeout=_SHORT)
    That(status).equals(waiter.TIMED_OUT)
    Having(log.read_text(encoding="utf-8")).contains("timed out")
    That(commits.commit_state(log)).equals(f"FAILED rc={waiter.TIMED_OUT}")
    holds(not _alive_with(token))


def test_leading_rm_pairs_are_peeled_off_the_command(tmp_path: Path) -> None:
    """`--rm PATH` pairs come first; the rest is the command, flags and all."""
    one, two = tmp_path / "a", tmp_path / "b"
    removals, command = waiter.split_removals(["--rm", str(one), "--rm", str(two), "git", "--rm"])
    That(removals).equals([one, two])
    That(command).equals(["git", "--rm"])


def test_a_lone_trailing_rm_is_part_of_the_command() -> None:
    """A `--rm` with no path after it is not a pair."""
    removals, command = waiter.split_removals(["--rm"])
    holds(not removals)
    That(command).equals(["--rm"])


def test_no_command_is_a_usage_error(tmp_path: Path) -> None:
    """A log with nothing to run exits 2 and writes nothing."""
    log = tmp_path / "fx.log"
    That(waiter.main([str(log)])).equals(waiter.EXIT_USAGE)
    holds(not log.exists())
