# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Run one command in a directory: the leaf the re-vendor chain and the wheel builder share (W1280).

⚑ A LEAF ON PURPOSE. `run_process` lived in `repin_cli`, and `wheel` imported `repin_cli` for it,
while `repin_cli` imports the re-vendor chain that imports `wheel`. Importing `revendor_cli` first
therefore walked revendor_cli, revendor_apply, wheel, repin_cli and back into the half-built
revendor_cli: `cannot import name 'run_revendor'`. Entering through `repin_cli` first hid it from
the console script and the suite, and a consumer that imports every module (summit's witness) found
it. A module this one imports nothing of the package, so no module can reach it through a cycle.
"""

import os
import subprocess
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import NoReturn, TextIO, cast

# The exception a child that outlasts its `timeout` raises, re-exported so a caller can name it
# without importing the subprocess module itself.
TimeoutExpired = subprocess.TimeoutExpired
# The exception a failed child raises when a caller turns its status into one, re-exported for
# the same reason.
CalledProcessError = subprocess.CalledProcessError
# What every runner here returns for a program that is not there.
MISSING_PROGRAM = 127


def run_process(
    argv: Sequence[str],
    cwd: Path | None = None,
    env: Mapping[str, str] | None = None,
    timeout: float | None = None,
) -> tuple[int, str]:
    """Run a command in a directory, in the environment given.

    ⚑ `cwd` AND `env` ARE THE CALLER'S WHEN OMITTED (W2219): the tests that ran a child of their
    own (a fresh interpreter, mypy over a mirror) needed exactly these two and nothing else, so
    they use this seam and need no subprocess exemption.

    ⚑ A CHILD THAT OUTLASTS `timeout` RAISES `subprocess.TimeoutExpired`, unchanged, so a caller
    that bounds a probe (the reader guard's thirty seconds) is bounded exactly as before; with
    none given there is no limit.

    ⚑ A FAILURE KEEPS ITS STANDARD ERROR (mtools:W2249, nemik:W1510): uv writes its reason to
    stderr, and a runner that kept only stdout made `uv lock` and the throwaway install fail
    with a blank reason. A success returns stdout alone, because callers parse it (the
    writer's `--hash`, git's porcelain), and a warning on stderr must not corrupt that.

    Returns:
        its exit code and standard output, followed by its standard error when the exit
        is not zero; 127 and empty when the program is missing.

    """
    try:
        done = subprocess.run(
            list(argv),
            cwd=cwd,
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
        )
    except FileNotFoundError:
        return 127, ""
    if done.returncode != 0:
        return done.returncode, f"{done.stdout}{done.stderr}"
    return done.returncode, done.stdout


@dataclass
class Result:
    """What a finished command exited with and printed, each stream apart.

    ⚑ MUTABLE ON PURPOSE (W2219): the commit's runner hands one of these back and the isolated
    commit adds its own lines to `stdout` before reporting it, as it did to the
    `CompletedProcess` this stands in for.

    """

    returncode: int
    stdout: str
    stderr: str


def run(
    argv: Sequence[str],
    cwd: Path | None = None,
    env: Mapping[str, str] | None = None,
    timeout: float | None = None,
    stdin_text: str | None = None,
) -> Result:
    """Run a command to completion and keep its exit code and both streams apart (W2220).

    ⚑ THE SEAM THE LAUNCHER AND BIN-SCRIPT TESTS RUN THEIR CHILDREN THROUGH. `run_process`
    folds stderr into stdout on a failure and returns no separate status the test can assert;
    these tests assert the exit code, what the script printed and what it complained of,
    separately. It sits beside `run_process` under this module's existing subprocess entry,
    so a test that uses it needs none of its own. `cwd` and `env` are the caller's when omitted
    and `stdin_text` is the child's whole standard input when given.

    ⚑ A CHILD THAT OUTLASTS `timeout` RAISES `subprocess.TimeoutExpired`, as `run_process`
    does.

    Returns:
        the exit code, standard output and standard error; 127, empty output and a note on
        stderr when the program is missing.

    """
    try:
        done = subprocess.run(
            list(argv),
            cwd=cwd,
            env=env,
            input=stdin_text,
            capture_output=True,
            text=True,
            check=False,
            timeout=timeout,
        )
    except FileNotFoundError:
        return Result(127, "", f"{argv[0]}: not found")
    return Result(done.returncode, done.stdout, done.stderr)


def run_exact(argv: Sequence[str], cwd: Path | None = None) -> Result:
    """Run a command and decode its output WHOLE, line endings kept (W2334, D4).

    ⚑ `run` reads in text mode, which turns a carriage return and line feed into one line feed, so
    a caller that must SEE a carriage return (the clause R comparison of a blob against HEAD's)
    asks here. The output is UTF-8; bytes that are not raise `UnicodeDecodeError`, as a text read
    of the same bytes would.

    Returns:
        the exit code, standard output with every byte kept, and standard error; 127, empty output
        and a note on stderr when the program is missing.

    """
    try:
        done = subprocess.run(list(argv), cwd=cwd, capture_output=True, check=False)
    except FileNotFoundError:
        return Result(127, "", f"{argv[0]}: not found")
    return Result(
        done.returncode, done.stdout.decode("utf-8"), done.stderr.decode("utf-8", errors="replace")
    )


@dataclass(frozen=True)
class BytesResult:
    """What a finished command exited with and printed, each stream apart and undecoded."""

    returncode: int
    stdout: bytes
    stderr: bytes


def run_bytes(argv: Sequence[str], cwd: Path | None = None) -> BytesResult:
    """Run a command to completion and hand back its streams as the bytes it wrote (W2446).

    ⚑ NO NEWLINE TRANSLATION AND NO DECODING: `run` reads in text mode, so a carriage return and
    line feed arrive as one line feed, and `run_exact` decodes UTF-8 and raises on any byte that is
    not. A caller that copies a git blob to disk (a carried launcher) needs every byte exactly, so
    this keeps them as they were written. The exit code is returned, never raised, and both streams
    come back apart.

    ⚑ A MISSING PROGRAM IS 127, AS `run` AND `run_exact` SAY IT: the result is 127, empty standard
    output and a note on standard error, not a raised FileNotFoundError.

    Returns:
        the exit code, standard output and standard error as bytes; 127, empty output and a note
        on stderr when the program is missing.

    """
    try:
        done = subprocess.run(list(argv), cwd=cwd, capture_output=True, check=False)
    except FileNotFoundError:
        return BytesResult(127, b"", f"{argv[0]}: not found".encode())
    return BytesResult(done.returncode, done.stdout, done.stderr)


class Handle:
    """A child that is still running: its pid, a bounded wait, and a kill (W2254)."""

    def __init__(self, process: subprocess.Popen[str]) -> None:
        """Hold the running child."""
        self._process = process

    @property
    def pid(self) -> int:
        """The child's process id."""
        return self._process.pid

    def running(self) -> bool:
        """Say whether the child has not exited yet.

        ⚑ A LOOK AT THE PROCESS, NOT AT ITS PIPES: `wait(timeout=0)` raises `TimeoutExpired` even
        for a child that has already exited (MEASURED on CPython 3.13.13: the communicate call
        finds no time left before it reads a stream or reaps), so a caller that wants to know
        whether the child is still there asks here. It reaps an exited child's status and leaves
        its streams unread, so `wait` still returns everything it wrote.

        Returns:
            True while the child lives, False once it has exited.

        """
        return self._process.poll() is None

    def wait(self, timeout: float | None = None) -> Result:
        """Wait for the child and return what it exited with and printed.

        ⚑ A CHILD THAT OUTLASTS `timeout` RAISES `TimeoutExpired` and keeps running, so a caller
        can look again or `kill` it.

        Returns:
            the exit code, standard output and standard error.

        """
        out, err = self._process.communicate(timeout=timeout)
        return Result(self._process.returncode, out, err)

    def kill(self) -> None:
        """End the child at once; a child already gone is left alone."""
        if self._process.poll() is None:
            self._process.kill()


def start(
    argv: Sequence[str],
    cwd: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> Handle:
    """Start a command and return at once with a handle on the live child (W2254).

    ⚑ THE SEAM A TEST HOLDS A FIRST SUBMIT OPEN THROUGH: the toy harness runs one submit inside a
    flag-file pre-commit while a second runs, so it needs the child alive after the call. It sits
    beside `run` under this module's existing subprocess entry, so no test needs one of its own,
    and it imports nothing of the package, so hooks' per-site mutation targets run it with the
    third-party venv alone. A missing program raises FileNotFoundError, as the standard library
    does.

    Returns:
        a handle whose `wait` collects the exit code and both streams.

    """
    process = subprocess.Popen(
        list(argv),
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    return Handle(process)


class FileHandle:
    """A child whose output goes to the caller's files: pid, a look, a kill and a wait (W928)."""

    def __init__(self, process: subprocess.Popen[bytes]) -> None:
        """Hold the running child."""
        self._process = process

    @property
    def pid(self) -> int:
        """The child's process id."""
        return self._process.pid

    def running(self) -> bool:
        """Say whether the child has not exited yet.

        Returns:
            True while the child lives, False once it has exited.

        """
        return self._process.poll() is None

    def wait(self) -> int:
        """Block until the child exits and return its exit status.

        ⚑ THIS READS NO STREAM. The child's output is in the caller's files, so there is no pipe
        a descendant that outlives the child could hold open: the wait returns at the child's own
        exit, whatever its orphans still do, and a negative status is the signal that ended it.

        Returns:
            the exit code, or minus the signal number when a signal ended the child.

        """
        return self._process.wait()

    def kill(self) -> None:
        """End the child at once; a child already gone is left alone."""
        if self._process.poll() is None:
            self._process.kill()


def start_to_files(
    argv: Sequence[str],
    stdout: TextIO,
    stderr: TextIO,
    cwd: Path | None = None,
    env: Mapping[str, str] | None = None,
) -> FileHandle:
    """Start a command with its output going to files the caller owns (W928).

    ⚑ A PIPE LETS AN ORPHAN WEDGE THE WAIT; A FILE HAS NO WRITE END TO HOLD OPEN. `start` reads
    pipes to EOF, so a gate's descendant that outlives a killed git (a bazel client, a background
    census) kept the commit from returning. This is the separate entry point for a caller that
    reads the files itself once the child is gone, so `start` keeps one shape. Standard input is
    the null device. A missing program raises FileNotFoundError, as the standard library does, and
    leaves any 127 to a caller that looks the program up first.

    Returns:
        a handle whose `wait` returns the exit status and reads nothing.

    """
    process = subprocess.Popen(
        list(argv),
        cwd=cwd,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=stdout,
        stderr=stderr,
    )
    return FileHandle(process)


def run_through(argv: Sequence[str], stdin: bytes) -> int:
    """Run a command with `stdin` as its whole standard input and its output left to the terminal.

    ⚑ THE CHILD'S STREAMS ARE NOT CAPTURED: a hook that git runs (the shared pre-push, handing the
    repo's own pre-push.local the refs git sent) must show its own output to the person pushing, so
    nothing here reads or holds it; the exit code is the whole answer.

    Returns:
        the exit code; 127 when the program is missing, as every runner here says it.

    """
    try:
        return subprocess.run(list(argv), input=stdin, check=False).returncode
    except FileNotFoundError:
        return MISSING_PROGRAM


def exec_replace(program: str, argv: Sequence[str], env: Mapping[str, str]) -> NoReturn:
    """Replace this process with `program`, run as `argv` in `env`; it does not return (W4245).

    ⚑ THE ONE EXEC SEAM OF THIS DISTRIBUTION, AND NO WRAPPER PROCESS SITS ABOVE THE PROGRAM (host
    ruling 2026-12-28, on the operator's 2026-12-20 ruling that an exemption which cannot honestly
    fall needs a redesign). Two modules each exec by design: `bazel_admit` so no wrapper holds a
    build's signals (W836), and `commit_kata` so the claim holder replaces the process that waited
    (W910). Each carried its own exemption for the same call; now both call this, and this file's
    one `start-process-with-no-shell` entry is the declared boundary. `procrun` is the fleet's
    other seam; hooks does not depend on it, so the two stay apart until a ruling joins them.

    ⚑ A REFUSED EXEC RAISES, UNCHANGED: `os.execve` raises the `OSError` for a missing or
    unrunnable program, and each caller keeps what it did with that (the admission wrapper says it
    and returns 127; the claim re-exec lets it propagate).

    """
    os.execve(program, list(argv), dict(env))


def run_attached(argv: Sequence[str], env: Mapping[str, str]) -> int:
    """Run a command in the environment given, its output left to the terminal (W2219).

    ⚑ THE CHILD'S STREAMS ARE NOT CAPTURED, AND NOTHING IS INHERITED BY ACCIDENT: the presubmit's
    bazel run is watched by the person who started it, so its output is theirs; `env` is the whole
    environment the child gets, so a caller that wants the parent's too passes it merged.

    Returns:
        the exit code; 127 when the program is missing, as every runner here says it.

    """
    try:
        return subprocess.run(list(argv), env=env, check=False).returncode
    except FileNotFoundError:
        return MISSING_PROGRAM


def run_in(argv: Sequence[str], cwd: Path) -> int:
    """Run a command in a directory, its output left to the terminal (W4047).

    ⚑ THE DIRECTORY IS REQUIRED AND THE ENVIRONMENT IS THE CALLER'S: `snapshot` runs the person's
    own command inside a snapshot of their tree, so the command sees the same variables it would
    in their shell and must never run in whatever directory the caller happens to stand in. A
    default `cwd` would let a caller forget it and run the command in the live tree; there is none.
    The child's streams are not captured, so the person sees its output as it is written.

    ⚑ A MISSING PROGRAM RAISES, IT IS NOT 127: `snapshot` keeps a command that cannot start at its
    own exit 3, apart from a command that ran and exited 127, so this does not map the one onto the
    other as `run_attached` does. The standard library's `FileNotFoundError` reaches the caller.

    Returns:
        the exit code of the command, which ran to completion.

    """
    return subprocess.run(list(argv), cwd=cwd, check=False).returncode


def detach(argv: Sequence[str], stdin: int = subprocess.DEVNULL) -> None:
    """Start a command in its own session with no output streams, and do not wait for it.

    ⚑ STARTED AND NOT WAITED FOR: the caller has long since returned when a stalled child is still
    working, and a child that outlives it must not share its session or hold its terminal. Standard
    output and error go nowhere here; a caller that wants them heard wraps the argv itself (the
    journal wrapper in `vlogdetach`). `stdin` is the descriptor the child reads, none by default; a
    caller that hands one owns closing its own ends. A missing program raises FileNotFoundError, as
    the standard library does.
    """
    subprocess.Popen(
        list(argv),
        stdin=stdin,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


class LineStream:
    """A running child read a line at a time, its status after (W2219)."""

    def __init__(self, process: subprocess.Popen[str]) -> None:
        """Hold the running child."""
        self._process = process

    def __iter__(self) -> Iterator[str]:
        """Read the child's standard output.

        Yields:
            each line as it arrives, newline kept.

        """
        stream = cast("TextIO | None", self._process.stdout)
        if stream is not None:
            yield from stream

    def wait(self) -> int:
        """Wait for the child to exit.

        Returns:
            its exit status.

        """
        return self._process.wait()


def stream_lines(argv: Sequence[str]) -> LineStream:
    """Start a command and hand back its standard output as lines, leaving standard error alone.

    ⚑ THE PRODUCER'S STATUS IS KEPT: `wait` returns it, which a pipe into another program cannot
    (the vlog wrapper's whole reason). Standard error is not touched, so it still reaches the
    terminal in order with the child's own writes. A missing program raises OSError, as the
    standard library does, so a caller can say it could not start.

    Returns:
        the stream; iterate it, then `wait` for the status.

    """
    return LineStream(subprocess.Popen(list(argv), stdout=subprocess.PIPE, text=True))


def run_with_stdin(argv: Sequence[str], text: str) -> tuple[int, str]:
    """Run a command to completion with `text` on its standard input.

    ⚑ IT WAITS (W1828, luthen-observability 2026-10-23): a detached child that a oneshot unit's
    cgroup ends when the main process exits sends nothing, and the pass reported exit 0. Waiting is
    what lets the caller see the child fail.

    Returns:
        its exit code and standard error; 127 and a note when the program is missing.

    """
    try:
        done = subprocess.run(list(argv), input=text, capture_output=True, text=True, check=False)
    except FileNotFoundError:
        return 127, f"{argv[0]}: not found"
    return done.returncode, done.stderr
