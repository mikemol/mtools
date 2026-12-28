# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `proc`: one child-process seam that captures text and never uses a shell."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

import pytest
from mikemol.expect import Having, That, holds, present

from mikemol.procrun.proc import (
    TimeoutExpired,
    capture,
    capture_bytes,
    capture_stdout,
    spawn,
    spawn_detached,
    spawn_logged,
    spawn_merged,
    spawn_piped,
)

_SLEEP = "import time; time.sleep(30)"
_SHORT = 0.2
_POLL = 0.01
_LONG = 30
_FOUR = 4
_SEVEN = 7
_TERM = 15


def test_capture_returns_text_output_and_a_nonzero_status_without_raising() -> None:
    """The return code, stdout and stderr all come back, and failure is a value."""
    code = "import sys; sys.stdout.write('out'); sys.stderr.write('err'); sys.exit(3)"
    done = capture([sys.executable, "-c", code])
    That((done.returncode, done.stdout, done.stderr)).equals((3, "out", "err"))


def test_capture_runs_in_the_directory_it_is_given(tmp_path: Path) -> None:
    """The child's working directory is the one named, not the caller's."""
    done = capture([sys.executable, "-c", "import os; print(os.getcwd())"], cwd=tmp_path)
    That(done.stdout.strip()).equals(str(tmp_path.resolve()))


def test_capture_gives_the_child_exactly_the_environment_it_is_given() -> None:
    """The whole environment is the one passed, so a hermetic child sees nothing else."""
    code = "import os; print(sorted(k for k in os.environ if k == 'PROBE'))"
    done = capture([sys.executable, "-c", code], env={"PROBE": "1"})
    That(done.stdout.strip()).equals("['PROBE']")
    bare = capture([sys.executable, "-c", code], env={})
    That(bare.stdout.strip()).equals("[]")


def test_capture_never_interprets_an_argument_as_shell() -> None:
    """A shell metacharacter in an argument reaches the child literally."""
    code = "import sys; sys.stdout.write(sys.argv[1])"
    done = capture([sys.executable, "-c", code, "$(echo hi); echo no"])
    That(done.stdout).equals("$(echo hi); echo no")


def test_capture_gives_up_on_a_child_that_outlasts_its_timeout() -> None:
    """A child still running when the timeout passes is abandoned with the standard error."""
    with pytest.raises(TimeoutExpired):
        capture([sys.executable, "-c", _SLEEP], timeout=_SHORT)


def test_capture_with_a_generous_timeout_returns_the_result() -> None:
    """A child that finishes inside its timeout returns as it does with none."""
    done = capture([sys.executable, "-c", "print('ok')"], timeout=_LONG)
    That(done.stdout.strip()).equals("ok")


def test_capture_writes_the_given_text_to_the_childs_stdin() -> None:
    """W2231: `input_text` reaches the child's standard input, and a child that reads it answers."""
    code = "import sys; sys.stdout.write(sys.stdin.read().upper())"
    done = capture([sys.executable, "-c", code], input_text="queue\n")
    That((done.returncode, done.stdout)).equals((0, "QUEUE\n"))


def test_capture_bytes_returns_undecoded_bytes_and_carries_bytes_to_stdin() -> None:
    """W2231: bytes that are not UTF-8 go in and come out unchanged, with stderr as bytes too."""
    code = (
        "import sys; data = sys.stdin.buffer.read(); sys.stdout.buffer.write(data[::-1]); "
        "sys.stderr.buffer.write(b'\\xfe')"
    )
    done = capture_bytes([sys.executable, "-c", code], input_bytes=b"\xff\x00\x01")
    That((done.returncode, done.stdout, done.stderr)).equals((0, b"\x01\x00\xff", b"\xfe"))


def test_capture_bytes_does_not_raise_on_a_nonzero_status_and_honours_its_timeout() -> None:
    """W2231: failure is a value here as in `capture`, and a child past its timeout is abandoned."""
    failed = capture_bytes([sys.executable, "-c", "import sys; sys.exit(4)"])
    That(failed.returncode).equals(_FOUR)
    with pytest.raises(TimeoutExpired):
        capture_bytes([sys.executable, "-c", _SLEEP], timeout=_SHORT)


def test_capture_stdout_captures_stdout_bytes_and_lets_stderr_reach_the_terminal(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """W2242: only stdout is the result; the child's stderr prompt goes to the caller's stderr."""
    code = "import sys; sys.stdout.buffer.write(b'\\xff\\x01'); sys.stderr.write('touch your key')"
    done = capture_stdout([sys.executable, "-c", code])
    That((done.returncode, done.stdout)).equals((0, b"\xff\x01"))
    Having(capfd.readouterr().err).contains("touch your key")


def test_capture_stdout_gives_up_on_a_child_that_outlasts_its_timeout() -> None:
    """W2872 paydown: the stdout-only variant honours its timeout and does not wait it out."""
    with pytest.raises(TimeoutExpired):
        capture_stdout([sys.executable, "-c", _SLEEP], timeout=_SHORT)


_DISCARD_HARNESS = (
    "import sys\n"
    "from mikemol.procrun.proc import spawn\n"
    "reader = 'import sys; sys.exit(0 if sys.stdin.read() == \"\" else 9)'\n"
    "with spawn([sys.executable, '-c', reader], stdin='discard') as child:\n"
    "    sys.exit(child.wait(timeout=30))\n"
)


def test_a_discarded_stdin_is_empty_even_when_the_caller_has_input() -> None:
    """W2284: a harness whose OWN stdin holds data spawns a child with stdin discarded.

    Under pytest the test process's stdin is usually empty already, so a child that inherited it
    would read nothing and the discard would go unwitnessed; here the caller really has input, so
    a child that is not given an empty stdin reads it and exits 9.
    """
    done = capture([sys.executable, "-c", _DISCARD_HARNESS], input_text="caller input\n")
    That(done.returncode).equals(0, done.stderr)


def test_spawn_returns_a_live_child_that_polls_waits_and_reports_its_status() -> None:
    """A running child has a pid and no status; once it exits, wait and poll both give its code."""
    with spawn([sys.executable, "-c", "import sys; sys.exit(7)"], output="discard") as child:
        holds(child.pid > 0)
        That(child.wait(timeout=_LONG)).equals(_SEVEN)
        That(child.poll()).equals(_SEVEN)


def test_spawn_wait_times_out_on_a_child_that_runs_and_kill_ends_it() -> None:
    """A sleeper outlasts a short wait, which raises TimeoutExpired; kill then ends it."""
    with spawn([sys.executable, "-c", _SLEEP], stdin="discard", output="discard") as child:
        That(child.poll()).is_same(None)
        with pytest.raises(TimeoutExpired):
            child.wait(timeout=_SHORT)
        child.kill()
        That(child.wait(timeout=_LONG)).not_equals(0)


def test_spawn_context_exit_kills_a_child_still_running() -> None:
    """Leaving the block ends the child, so a test cannot leak one."""
    with spawn([sys.executable, "-c", _SLEEP], output="discard") as child:
        That(child.poll()).is_same(None)
    present(child.poll())


def test_spawn_terminate_and_send_signal_reach_the_child() -> None:
    """SIGTERM from terminate and an explicit signal number both end a sleeper."""
    with spawn([sys.executable, "-c", _SLEEP], output="discard") as first:
        first.terminate()
        That(first.wait(timeout=_LONG)).equals(-_TERM)
    with spawn([sys.executable, "-c", _SLEEP], output="discard") as second:
        second.send_signal(_TERM)
        That(second.wait(timeout=_LONG)).equals(-_TERM)


def test_spawn_discard_drops_the_childs_output_and_gives_it_an_empty_stdin(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Under discard nothing reaches the test's stdout and the child reads end of input at once."""
    code = (
        "import sys; sys.stdout.write('loud'); sys.stderr.write('shout');"
        " sys.exit(0 if sys.stdin.read() == '' else 9)"
    )
    with spawn([sys.executable, "-c", code], stdin="discard", output="discard") as child:
        That(child.wait(timeout=_LONG)).equals(0)
    seen = capfd.readouterr()
    That(("loud" in seen.out, "shout" in seen.err)).equals((False, False))


def test_spawn_inherit_leaves_the_childs_output_with_the_caller(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """Under inherit the child writes to the caller's own stdout."""
    code = "import sys; sys.stdout.write('visible')"
    with spawn([sys.executable, "-c", code]) as child:
        That(child.wait(timeout=_LONG)).equals(0)
    Having(capfd.readouterr().out).contains("visible")


def test_spawn_runs_in_the_given_directory_with_exactly_the_given_environment(
    tmp_path: Path,
) -> None:
    """The working directory and the environment reach the child, which writes where told."""
    code = "import os, pathlib; pathlib.Path('out').write_text(os.getcwd() + os.environ['PROBE'])"
    with spawn([sys.executable, "-c", code], cwd=tmp_path, env={"PROBE": "x"}) as child:
        That(child.wait(timeout=_LONG)).equals(0)
    That((tmp_path / "out").read_text(encoding="utf-8")).equals(str(tmp_path.resolve()) + "x")


def test_first_line_returns_the_childs_first_line_and_leaves_it_running() -> None:
    """The line comes back without its newline while the child is still alive and writing."""
    code = "import time; print('ready', flush=True); time.sleep(30)"
    with spawn_piped([sys.executable, "-c", code]) as child:
        That(child.first_line(_LONG)).equals("ready")
        That(child.poll()).is_same(None)


# ⚑ A CHILD THAT SPEAKS LATE ON PURPOSE (W2725). Every other `first_line` case has a child that
# writes as soon as Python starts, so a bound a thousand times too short (seconds read as
# milliseconds: `_LONG` as 30 ms) was missed whenever the host started Python inside 30 ms and
# caught only on a loaded one: the declared mutant `first-line-bound-in-seconds-not-ms` was
# SURVIVED on one gate run and KILLED on the next (b92). A child that sleeps a full second before
# its first byte is later than any 30 ms bound however fast the host is, and far earlier than the
# 30 s bound, so the verdict does not depend on how slow a read happens to be.
_SPEAKS_LATE = "import time; time.sleep(1); print('late', flush=True)"


def test_first_line_waits_for_a_child_that_is_slow_to_speak() -> None:
    """A child silent for a second before its line still answers: the bound is in seconds."""
    with spawn_piped([sys.executable, "-c", _SPEAKS_LATE]) as child:
        That(child.first_line(_LONG)).equals("late")


def test_first_line_gives_up_on_a_child_that_has_gone_quiet() -> None:
    """A child writing nothing for the idle bound raises, however long it would run."""
    sleeper = spawn_piped([sys.executable, "-c", _SLEEP])
    with sleeper, pytest.raises(TimeoutExpired):
        sleeper.first_line(_SHORT)


def test_first_line_at_the_end_of_output_returns_what_was_written() -> None:
    """A child that ends without a newline gives its partial line; one with no output, nothing."""
    partial = "import sys; sys.stdout.write('partial')"
    with spawn_piped([sys.executable, "-c", partial]) as child:
        That(child.first_line(_LONG)).equals("partial")
    with spawn_piped([sys.executable, "-c", "pass"]) as silent:
        holds(not silent.first_line(_LONG))


def test_first_line_needs_a_child_started_by_spawn_piped() -> None:
    """A child started by plain `spawn` has no pipe to read, and says so."""
    quiet = spawn([sys.executable, "-c", "pass"])
    with quiet, pytest.raises(ValueError, match="spawn_piped"):
        quiet.first_line(_SHORT)


def test_a_file_given_as_stderr_receives_what_the_child_complains_of(tmp_path: Path) -> None:
    """The caller reads the child's stderr from its own file after the child has gone."""
    code = "import sys; sys.stderr.write('complaint')"
    log = tmp_path / "err.log"
    with (
        log.open("wb") as handle,
        spawn_piped([sys.executable, "-c", code], stderr=handle) as child,
    ):
        child.wait(_LONG)
    That(log.read_text(encoding="utf-8")).equals("complaint")


def test_discarded_stderr_reaches_nobody_and_inherited_stderr_reaches_the_caller(
    capfd: pytest.CaptureFixture[str],
) -> None:
    """`discard` drops the child's stderr; leaving it inherited is the control that shows it."""
    code = "import sys; sys.stderr.write('noise')"
    with spawn_piped([sys.executable, "-c", code], stderr="discard") as dropped:
        dropped.wait(_LONG)
    holds(not capfd.readouterr().err)
    with spawn_piped([sys.executable, "-c", code]) as kept:
        kept.wait(_LONG)
    That(capfd.readouterr().err).equals("noise")


def test_spawn_merged_carries_stderr_into_the_same_output_as_stdout() -> None:
    """A child's two streams come back as one, in the order it wrote them."""
    code = "import sys; print('out', flush=True); print('err', file=sys.stderr, flush=True)"
    with spawn_merged([sys.executable, "-c", code]) as child:
        That(child.communicate(_LONG)).equals(b"out\nerr\n")


# ⚑ A CHILD THAT HAS SAID SOMETHING AND THEN GONE QUIET (W4017). The slice must raise while the
# child is still running, and the output read before the raise must still be there afterwards,
# or a caller that polls a budget in slices would lose what the check said. THE CHILD TOUCHES A
# MARKER AFTER IT HAS PRINTED, and the test slices until the marker exists, so a slow interpreter
# start decides nothing: the kill never lands before the child has spoken (the same timing flip as
# W2725's `first_line` case).
_SAYS_THEN_SLEEPS = (
    "import pathlib, sys, time; print('early', flush=True); "
    "pathlib.Path(sys.argv[1]).touch(); time.sleep(30)"
)


def test_communicate_gives_up_on_a_child_that_outlasts_its_timeout_and_can_be_asked_again(
    tmp_path: Path,
) -> None:
    """A slice that ends first raises; killing the child and asking again returns what it said."""
    marker = tmp_path / "said"
    with spawn_merged([sys.executable, "-c", _SAYS_THEN_SLEEPS, str(marker)]) as child:
        while not marker.exists():
            That(child.poll()).is_same(None)
            with pytest.raises(TimeoutExpired):
                child.communicate(_SHORT)
        with pytest.raises(TimeoutExpired):
            child.communicate(_SHORT)
        child.kill()
        That(child.communicate(_LONG)).equals(b"early\n")


def test_communicate_needs_a_child_started_by_spawn_merged() -> None:
    """A child with no merged output pipe has nothing to read, and says so."""
    quiet = spawn([sys.executable, "-c", "pass"])
    with quiet, pytest.raises(ValueError, match="spawn_merged"):
        quiet.communicate(_SHORT)


def test_leaving_the_block_closes_the_output_pipe_of_a_merged_child_nobody_drained() -> None:
    """A merged child abandoned mid-run gives its pipe back on exit, not when it is collected."""
    before = len(list(Path("/proc/self/fd").iterdir()))
    child = spawn_merged([sys.executable, "-c", _SLEEP])
    with child:
        pass
    That(len(list(Path("/proc/self/fd").iterdir()))).equals(before)
    present(child.poll())


def test_spawn_merged_starts_the_child_as_the_leader_of_its_own_process_group() -> None:
    """The child's process id is its group id, so a signal to the group never reaches the caller."""
    code = "import os; print(os.getpid(), os.getpgrp())"
    with spawn_merged([sys.executable, "-c", code]) as child:
        That(child.communicate(_LONG).split()).equals([str(child.pid).encode()] * 2)


_DETACHED_HARNESS = (
    "import os, sys\n"
    "from mikemol.procrun.proc import spawn_detached\n"
    "reader = 'import sys, pathlib; pathlib.Path(sys.argv[1]).write_text(repr(sys.stdin.read()))'\n"
    "child = spawn_detached([sys.executable, '-c', reader, sys.argv[1]], os.environ)\n"
    "sys.exit(os.waitstatus_to_exitcode(os.waitpid(child.pid, 0)[1]))\n"
)


def _wait_for(pid: int) -> int:
    """Wait for a detached child, which is still this process's child.

    Returns:
        The child's exit code.

    """
    return os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])


def test_spawn_detached_starts_the_child_as_the_leader_of_a_session_of_its_own(
    tmp_path: Path,
) -> None:
    """W4278: the child's session id is its own process id, not the caller's, so it outlives it."""
    out = tmp_path / "out"
    code = (
        "import os, sys, pathlib;"
        " pathlib.Path(sys.argv[1]).write_text(f'{os.getpid()} {os.getsid(0)}')"
    )
    child = spawn_detached([sys.executable, "-c", code, str(out)], os.environ)
    That(_wait_for(child.pid)).equals(0)
    That(out.read_text(encoding="utf-8").split()).equals([str(child.pid)] * 2)
    That(os.getsid(0)).not_equals(child.pid)


def test_spawn_detached_gives_the_child_no_stdio(capfd: pytest.CaptureFixture[str]) -> None:
    """Nothing the child writes reaches the caller's stdout or stderr; its stdin ends at once."""
    code = (
        "import sys; sys.stdout.write('loud'); sys.stderr.write('shout');"
        " sys.exit(0 if sys.stdin.read() == '' else 9)"
    )
    child = spawn_detached([sys.executable, "-c", code], os.environ)
    That(_wait_for(child.pid)).equals(0)
    seen = capfd.readouterr()
    That(("loud" in seen.out, "shout" in seen.err)).equals((False, False))


def test_a_detached_childs_stdin_is_empty_even_when_the_caller_has_input(tmp_path: Path) -> None:
    """W4278: a caller whose OWN stdin holds data starts a detached child that reads none of it."""
    out = tmp_path / "out"
    done = capture([sys.executable, "-c", _DETACHED_HARNESS, str(out)], input_text="caller input\n")
    That(done.returncode).equals(0, done.stderr)
    That(out.read_text(encoding="utf-8")).equals("''")


def test_spawn_detached_gives_the_child_exactly_the_environment_it_is_given(tmp_path: Path) -> None:
    """The child gets the environment it is given, and the caller's own when that is passed."""
    out = tmp_path / "out"
    code = (
        "import os, sys, pathlib; seen = (os.environ.get('PROBE'), 'PATH' in os.environ);"
        " pathlib.Path(sys.argv[1]).write_text(repr(seen))"
    )
    child = spawn_detached([sys.executable, "-c", code, str(out)], {"PROBE": "x"})
    That(_wait_for(child.pid)).equals(0)
    That(out.read_text(encoding="utf-8")).equals("('x', False)")
    inherited = spawn_detached([sys.executable, "-c", code, str(out)], os.environ)
    That(_wait_for(inherited.pid)).equals(0)
    That(out.read_text(encoding="utf-8")).equals("(None, True)")


def _logged(code: str, tmp_path: Path) -> str:
    """Run `code` through `spawn_logged` to its end, checking it exits 0.

    Returns:
        What the child wrote to the log.

    """
    log = tmp_path / "log"
    with log.open("w", encoding="utf-8") as sink:
        child = spawn_logged([sys.executable, "-c", code], sink)
        That(child.wait()).equals(0)
    return log.read_text(encoding="utf-8")


def test_spawn_logged_sends_both_streams_to_the_file_in_the_order_they_were_written(
    tmp_path: Path,
) -> None:
    """W4277: stdout and stderr share the one file, interleaved as the child wrote them."""
    code = (
        "import sys; sys.stdout.write('one\\n'); sys.stdout.flush();"
        " sys.stderr.write('two\\n'); sys.stderr.flush(); sys.stdout.write('three\\n')"
    )
    That(_logged(code, tmp_path)).equals("one\ntwo\nthree\n")


def test_spawn_logged_shows_output_in_the_file_while_the_child_still_runs(tmp_path: Path) -> None:
    """The file grows before the child ends, which is what a progress watcher reads."""
    code = "import sys, time; print('early', flush=True); time.sleep(30)"
    log = tmp_path / "log"
    with log.open("w", encoding="utf-8") as sink, spawn_logged([sys.executable, "-c", code], sink):
        while not log.stat().st_size:
            time.sleep(_POLL)
        That(log.read_text(encoding="utf-8")).equals("early\n")


def test_spawn_logged_gives_the_child_an_empty_stdin_and_a_session_of_its_own(
    tmp_path: Path,
) -> None:
    """The child reads nothing from the caller's input and leads its own session and group."""
    code = (
        "import os, sys; print(repr(sys.stdin.read()), os.getpid() == os.getsid(0) == os.getpgrp())"
    )
    That(_logged(code, tmp_path)).equals("'' True\n")


_LOGGED_HARNESS = (
    "import sys\n"
    "from mikemol.procrun.proc import spawn_logged\n"
    "reader = 'import sys; print(repr(sys.stdin.read()))'\n"
    "with open(sys.argv[1], 'w', encoding='utf-8') as sink:\n"
    "    sys.exit(spawn_logged([sys.executable, '-c', reader], sink).wait())\n"
)


def test_a_logged_childs_stdin_is_empty_even_when_the_caller_has_input(tmp_path: Path) -> None:
    """W4277: a caller whose OWN stdin holds data starts a logged child that reads none of it."""
    log = tmp_path / "log"
    done = capture([sys.executable, "-c", _LOGGED_HARNESS, str(log)], input_text="caller input\n")
    That(done.returncode).equals(0, done.stderr)
    That(log.read_text(encoding="utf-8")).equals("''\n")


def test_spawn_logged_raises_for_a_program_that_cannot_be_started(tmp_path: Path) -> None:
    """A missing program is the caller's OSError, so it can write why into its log."""
    with (
        (tmp_path / "log").open("w", encoding="utf-8") as sink,
        pytest.raises(FileNotFoundError),
    ):
        spawn_logged([str(tmp_path / "missing")], sink)
