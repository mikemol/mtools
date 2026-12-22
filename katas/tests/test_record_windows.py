# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for the windows around a detached commit's record, and for a zombie (W3159).

⚑ A MADE-UP PROCESS TREE where a process table is read, and a SEAM where a window is: the window
between `detach.start` emptying the log and the waiter's record landing is observed by a stand-in
for `Popen` that reads `commit_state` at the instant the spawn is asked for.
"""

from __future__ import annotations

import json
import os
import sys
from typing import TYPE_CHECKING

from mikemol.expect import That, holds, needed

from mikemol.katas import commits, detach, liveness

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    import pytest

_FILLER = " 0" * 18
_START = "777"


def _stat(proc: Path, pid: int, state: str, start: str = _START) -> None:
    # A process's stat line: its state letter, eighteen fields, then its start time (field 22).
    entry = proc / str(pid)
    entry.mkdir(parents=True)
    (entry / "stat").write_text(f"{pid} (sh) {state}{_FILLER} {start} 0 0\n", encoding="utf-8")


def test_a_running_process_reads_its_start_time(tmp_path: Path) -> None:
    """The positive control: a sleeping process answers with field 22."""
    _stat(tmp_path, 5, "S")
    That(liveness.start_of(tmp_path, 5)).equals(_START)


def test_a_zombie_has_no_start_time(tmp_path: Path) -> None:
    """⚑ A process that ended and is not reaped keeps a readable stat in state Z: not alive."""
    _stat(tmp_path, 5, "Z")
    That(liveness.start_of(tmp_path, 5)).equals("")


def test_a_gone_process_and_a_cut_short_stat_have_no_start_time(tmp_path: Path) -> None:
    """No directory, and a stat with too few fields, both read as nothing."""
    That(liveness.start_of(tmp_path, 5)).equals("")
    short = tmp_path / "6"
    short.mkdir()
    (short / "stat").write_text("6 (sh) S 0 0\n", encoding="utf-8")
    That(liveness.start_of(tmp_path, 6)).equals("")


def _counts(tmp_path: Path, start: str) -> Path:
    git_dir = tmp_path / "repo" / ".git"
    (git_dir / "mtools").mkdir(parents=True)
    (git_dir / "index.lock").touch()
    row = {"a": {"state": "inflight", "pid": 9, "start": start}}
    (git_dir / "mtools" / "commit.counts").write_text(json.dumps(row), encoding="utf-8")
    return git_dir


def test_an_in_flight_commit_whose_process_matches_its_row_holds_the_lock(tmp_path: Path) -> None:
    """The positive control for the next test: the same row, a live process with that start."""
    git_dir = _counts(tmp_path, _START)
    proc = tmp_path / "proc"
    _stat(proc, 9, "S")
    needed(liveness.lock_is_live(git_dir, proc))


def test_a_row_with_no_start_time_does_not_match_a_gone_process(tmp_path: Path) -> None:
    """A gone process reads '' for its start: a row that also says '' must not be that process."""
    git_dir = _counts(tmp_path, "")
    proc = tmp_path / "proc"
    proc.mkdir()
    holds(not liveness.lock_is_live(git_dir, proc))


def test_the_window_between_the_empty_log_and_the_waiters_record_reads_running(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """⚑ The log is empty and the last record is dead: the starter is recorded first, so RUNNING."""
    log = tmp_path / "fx.log"
    commits.pid_file(log).write_text("999999 5\n", encoding="utf-8")
    seen: list[str] = []
    real = detach.waiter_argv

    def spy(
        waiting: Path, argv: Sequence[str], removals: Sequence[Path], timeout: float | None
    ) -> list[str]:
        # Asked for after the log is emptied and before the waiter exists: the window itself.
        seen.append(commits.commit_state(log))
        return real(waiting, argv, removals, timeout)

    monkeypatch.setattr(detach, "waiter_argv", spy)
    detach.start(log, [sys.executable, "-c", "import time; time.sleep(2)"])
    That(seen).equals([commits.RUNNING])
    That(commits.commit_state(log)).equals(commits.RUNNING)


def test_a_log_removed_between_the_readings_is_no_commit_and_raises_nothing(tmp_path: Path) -> None:
    """The log vanishes while the process table is read: no commit, not a FileNotFoundError."""
    log = tmp_path / "fx.log"
    log.write_text("working\n", encoding="utf-8")
    commits.pid_file(log).write_text(f"{_START} 900\n", encoding="utf-8")

    def gone(pid: int) -> str:
        log.unlink(missing_ok=True)
        return str(pid)

    That(commits.commit_state(log, gone)).equals("")


def test_the_record_is_replaced_by_a_rename_so_no_reader_sees_it_empty(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """⚑ F1: at the instant of the swap the old record is still whole; afterwards the new one is."""
    log = tmp_path / "fx.log"
    commits.pid_file(log).write_text("4242 900\n", encoding="utf-8")
    seen: list[str] = []
    real = os.replace

    def spy(src: Path, dst: Path) -> None:
        seen.append(dst.read_text(encoding="utf-8"))
        real(src, dst)

    monkeypatch.setattr(os, "replace", spy)
    commits.write_record(log, os.getpid())
    That(seen).equals(["4242 900\n"])
    That(commits.recorded(log)[0]).equals(os.getpid())
