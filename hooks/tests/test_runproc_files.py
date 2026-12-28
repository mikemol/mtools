# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `runproc.start_to_files`: a child writing to the caller's files (W928)."""

from __future__ import annotations

import os
import shlex
import signal
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from mikemol.expect import That, holds, needed

from mikemol.hooks import runproc

if TYPE_CHECKING:
    from collections.abc import Mapping

SH = "/bin/sh"
SLEEP_S = "5"
ORPHAN_S = "300"
MEGABYTE = 1_000_000
EXIT_CODE = 3


def _run_to_files(
    script: str,
    tmp_path: Path,
    cwd: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> tuple[int, str, str]:
    """Run a shell script with its output in two files and read them once it has exited.

    Returns:
        the exit code, then what the script wrote to standard output and standard error.

    """
    with (
        (tmp_path / "out").open("w+", encoding="utf-8") as out,
        (tmp_path / "err").open("w+", encoding="utf-8") as err,
    ):
        code = runproc.start_to_files([SH, "-c", script], out, err, cwd=cwd, env=env).wait()
        out.seek(0)
        err.seek(0)
        return code, out.read(), err.read()


def test_an_orphan_that_keeps_the_output_files_does_not_block_the_wait(tmp_path: Path) -> None:
    """W928: the wait returns the code when the child exits, though a descendant outlives it."""
    pidfile = tmp_path / "orphan.pid"
    script = f"sleep {ORPHAN_S} & echo $! > {shlex.quote(str(pidfile))}; exit {EXIT_CODE}"
    try:
        code, _out, _err = _run_to_files(script, tmp_path)
        That(code).equals(EXIT_CODE)
        os.kill(int(pidfile.read_text(encoding="utf-8")), 0)
    finally:
        if pidfile.exists():
            os.kill(int(pidfile.read_text(encoding="utf-8")), signal.SIGKILL)


def test_a_killed_child_is_reaped_with_a_signal_status() -> None:
    """Kill then wait ends the child and reads its status as the negative signal number."""
    with Path(os.devnull).open("w", encoding="utf-8") as sink:
        child = runproc.start_to_files([SH, "-c", f"sleep {SLEEP_S}"], sink, sink)
        child.kill()
        That(child.wait()).equals(-signal.SIGKILL)
        child.kill()


def test_output_lands_in_the_callers_files_and_standard_input_is_the_null_device(
    tmp_path: Path,
) -> None:
    """Each stream goes to its own file, and the child's standard input is /dev/null."""
    code, out, err = _run_to_files("echo out; echo err >&2; readlink /proc/$$/fd/0", tmp_path)
    That(code).equals(0)
    That(out).equals("out\n/dev/null\n")
    That(err).equals("err\n")


def test_a_missing_program_raises_as_popen_does(tmp_path: Path) -> None:
    """The answer is an OSError, not a 127: the caller that wants 127 looks the program up first."""
    with (tmp_path / "out").open("w", encoding="utf-8") as sink, pytest.raises(FileNotFoundError):
        runproc.start_to_files([str(tmp_path / "absent")], sink, sink)


def test_a_megabyte_of_output_cannot_deadlock_because_there_is_no_pipe(tmp_path: Path) -> None:
    """The child writes to a file, so a full pipe has nothing to fill."""
    code, out, _err = _run_to_files(f"head -c {MEGABYTE} /dev/zero | tr '\\0' x", tmp_path)
    That(code).equals(0)
    That(len(out)).equals(MEGABYTE)


def test_the_directory_and_environment_given_reach_the_child(tmp_path: Path) -> None:
    """A directory and an environment passed in are the child's, not the caller's."""
    env = {"PATH": os.environ["PATH"], "KATA_PROBE": "seen"}
    _code, out, _err = _run_to_files("pwd; echo $KATA_PROBE", tmp_path, cwd=tmp_path, env=env)
    That(out).equals(f"{tmp_path.resolve()}\nseen\n")


def test_running_reads_a_live_child_as_running_and_an_exited_one_as_not(tmp_path: Path) -> None:
    """The look is at the process: a live child is running, a reaped one is not."""
    with (tmp_path / "out").open("w", encoding="utf-8") as sink:
        child = runproc.start_to_files([SH, "-c", f"sleep {SLEEP_S}"], sink, sink)
        needed(child.running())
        holds(child.pid > 0)
        child.kill()
        child.wait()
        holds(not child.running())
