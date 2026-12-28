# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The leaf runner keeps a failed command's standard error, and only a failure's (W2249).

⚑ THE CONTROL IS THE SUCCESS: a command that exits 0 and writes a warning to stderr returns
its stdout alone, because callers parse it (the writer's `--hash`, git's porcelain). A
failure appends stderr, so `uv lock` failing is no longer a blank reason (nemik:W1510).
"""

import os
import sys
from pathlib import Path

import pytest
from mikemol.expect import That, holds, needed

from mikemol.hooks import runproc

_FAILED = 3
_SHORT_S = 0.2
_LONG_S = 30


def test_a_failure_returns_its_standard_output_then_its_standard_error(tmp_path: Path) -> None:
    """The reason uv gives on stderr reaches the caller."""
    code = "import sys; print('out'); sys.stderr.write('reason'); sys.exit(3)"
    status, text = runproc.run_process([sys.executable, "-c", code], tmp_path)
    That((status, text)).equals((_FAILED, "out\nreason"))


def test_a_success_returns_standard_output_alone(tmp_path: Path) -> None:
    """The control: a warning on stderr does not reach a caller that parses stdout."""
    code = "import sys; print('v2:1111'); sys.stderr.write('warning')"
    That(runproc.run_process([sys.executable, "-c", code], tmp_path)).equals((0, "v2:1111\n"))


def test_a_missing_program_is_127_and_empty(tmp_path: Path) -> None:
    """The existing contract is unchanged."""
    That(runproc.run_process(["/nonexistent/program"], tmp_path)).equals((127, ""))


def test_the_environment_and_directory_given_reach_the_child(tmp_path: Path) -> None:
    """W2219: the child sees exactly the environment passed and runs where it was told to."""
    code = "import os; print(os.environ.get('PROBE'), os.getcwd())"
    status, text = runproc.run_process([sys.executable, "-c", code], tmp_path, {"PROBE": "x"})
    That((status, text)).equals((0, f"x {tmp_path.resolve()}\n"))


def test_without_an_environment_the_child_inherits_the_callers() -> None:
    """The control: no env given is the caller's, as before."""
    code = "import os; print('PATH' in os.environ)"
    That(runproc.run_process([sys.executable, "-c", code])).equals((0, "True\n"))


def test_run_keeps_the_exit_code_and_each_stream_apart(tmp_path: Path) -> None:
    """W2220: unlike run_process, a failure's stdout and stderr stay separate, with its status."""
    code = "import sys; print('out'); sys.stderr.write('err'); sys.exit(3)"
    got = runproc.run([sys.executable, "-c", code], tmp_path)
    That(got).equals(runproc.Result(_FAILED, "out\n", "err"))
    ok = runproc.run([sys.executable, "-c", "import sys; sys.stderr.write('warn')"], tmp_path)
    That((ok.returncode, ok.stdout, ok.stderr)).equals((0, "", "warn"))


def test_run_hands_the_child_its_whole_standard_input_and_environment(tmp_path: Path) -> None:
    """The text given is all the child reads; the directory and environment given reach it."""
    code = "import os, sys; print(sys.stdin.read().upper(), os.environ.get('PROBE'), os.getcwd())"
    got = runproc.run([sys.executable, "-c", code], tmp_path, {"PROBE": "x"}, stdin_text="hi")
    That(got).equals(runproc.Result(0, f"HI x {tmp_path.resolve()}\n", ""))


def test_run_reports_a_missing_program_as_127_with_a_note(tmp_path: Path) -> None:
    """The same code as run_process, with the reason on stderr where a test can read it."""
    got = runproc.run(["/nonexistent/program"], tmp_path)
    That(got).equals(runproc.Result(127, "", "/nonexistent/program: not found"))


def test_run_bounds_a_child_with_the_timeout() -> None:
    """A sleeper past the bound raises TimeoutExpired, as run_process does."""
    sleeper = [sys.executable, "-c", "import time; time.sleep(30)"]
    with pytest.raises(runproc.TimeoutExpired):
        runproc.run(sleeper, timeout=_SHORT_S)


def test_a_child_that_outlasts_the_timeout_raises_and_a_quick_one_does_not() -> None:
    """The bound is passed to the child: a sleeper past it raises, a fast command is unaffected."""
    sleeper = [sys.executable, "-c", "import time; time.sleep(30)"]
    with pytest.raises(runproc.TimeoutExpired):
        runproc.run_process(sleeper, timeout=_SHORT_S)
    That(runproc.run_process([sys.executable, "-c", "print(1)"], timeout=_LONG_S)).equals(
        (0, "1\n")
    )


def test_start_returns_a_live_child_whose_wait_keeps_each_stream_apart(tmp_path: Path) -> None:
    """W2254: the child runs after start returns; wait collects its status and both streams."""
    code = "import sys; print('out'); sys.stderr.write('err'); sys.exit(3)"
    child = runproc.start([sys.executable, "-c", code], tmp_path)
    holds(child.pid > 0)
    That(child.wait(_LONG_S)).equals(runproc.Result(_FAILED, "out\n", "err"))


def test_start_hands_the_child_the_directory_and_environment_given(tmp_path: Path) -> None:
    """The child sees exactly the environment passed and runs where it was told to."""
    code = "import os; print(os.environ.get('PROBE'), os.getcwd())"
    child = runproc.start([sys.executable, "-c", code], tmp_path, {"PROBE": "x"})
    That(child.wait(_LONG_S)).equals(runproc.Result(0, f"x {tmp_path.resolve()}\n", ""))


def test_a_wait_past_its_bound_raises_and_leaves_the_child_running_until_killed() -> None:
    """A bounded look does not end the held child; kill does, and wait then reports it."""
    child = runproc.start([sys.executable, "-c", "import time; time.sleep(30)"])
    with pytest.raises(runproc.TimeoutExpired):
        child.wait(_SHORT_S)
    child.kill()
    That(child.wait(_LONG_S).returncode).not_equals(0)
    child.kill()


def test_running_reads_a_live_child_as_running_and_a_killed_one_as_not() -> None:
    """A sleeping child is running; once killed it is not, and wait still reports it."""
    child = runproc.start([sys.executable, "-c", "import time; time.sleep(30)"])
    needed(child.running())
    child.kill()
    That(child.wait(_LONG_S).returncode).not_equals(0)
    holds(not child.running())


def test_running_reads_an_exited_child_as_not_running_though_its_streams_are_unread() -> None:
    """A child that exited with output nobody read is not running, and wait still has the output.

    ⚑ THE CASE `wait(timeout=0)` GETS WRONG: it raises `TimeoutExpired` for this child too, so a
    caller that took that for liveness waited on a corpse (W3893).
    """
    child = runproc.start([sys.executable, "-c", "print('x')"])
    os.waitid(os.P_PID, child.pid, os.WEXITED | os.WNOWAIT)
    holds(not child.running())
    That(child.wait(_LONG_S)).equals(runproc.Result(0, "x\n", ""))


def test_run_exact_keeps_a_carriage_return_that_run_folds(tmp_path: Path) -> None:
    """W2334, D4: text mode turns CRLF into LF; the exact read hands the carriage return back."""
    code = "import sys; sys.stdout.buffer.write(b'a\\r\\nb\\n')"
    argv = [sys.executable, "-c", code]
    That(runproc.run(argv, tmp_path).stdout).equals("a\nb\n")
    That(runproc.run_exact(argv, tmp_path)).equals(runproc.Result(0, "a\r\nb\n", ""))


def test_run_exact_raises_on_output_that_is_not_utf8_and_reports_a_missing_program(
    tmp_path: Path,
) -> None:
    """The exact read decodes strictly, as a text read would, and a missing program is 127."""
    code = "import sys; sys.stdout.buffer.write(b'\\xff\\xfe')"
    with pytest.raises(UnicodeDecodeError):
        runproc.run_exact([sys.executable, "-c", code], tmp_path)
    got = runproc.run_exact(["/nonexistent/program"], tmp_path)
    That(got).equals(runproc.Result(127, "", "/nonexistent/program: not found"))
