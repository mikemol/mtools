# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The one place a child process is started, so a caller never spells the subprocess rules itself.

Ported from `mikemol.treeio.proc` (mtools:W873), which was ported from the `subprocess.run` calls in
paperkit's `tools/edit_snapshot.py` (paperkit:W142). paperkit waived the subprocess rules at each
call site; here the call lives in this module, whose one responsibility it is, and every other
module reaches a child through `capture`. It is a leaf of its own, standard library only, so a
caller that only needs to start a child does not inherit treeio's native git dependency.

Every argv is a sequence built by the caller: never a shell.
"""

import os
import select
import subprocess
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from types import TracebackType
from typing import IO, BinaryIO, Literal, Self, TextIO, cast

# The exception `capture` raises for a child that outlasts its timeout, re-exported so a
# caller can name it without importing the subprocess module itself.
TimeoutExpired = subprocess.TimeoutExpired
# What `capture` returns, named here so a caller can annotate its own result without importing
# the subprocess module itself.
Completed = subprocess.CompletedProcess[str]
# What `capture_bytes` returns, for the same reason.
CompletedBytes = subprocess.CompletedProcess[bytes]
# Milliseconds in the second `poll` counts in.
_MS = 1000


def capture(
    argv: Sequence[str],
    cwd: Path | None = None,
    env: Mapping[str, str] | None = None,
    timeout: float | None = None,
    input_text: str | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run `argv` to completion with its output captured as text; a non-zero status is not raised.

    Args:
        argv: The program and its arguments; never interpreted by a shell.
        cwd: The directory to run in; the caller's when omitted.
        env: The child's whole environment; the caller's when omitted.
        timeout: Seconds to wait before giving up on the child; no limit when omitted, so a
            caller that bounds a long gate need not re-implement the seam (mtools:W872).
        input_text: Text written to the child's standard input (mtools:W2231, nemik:W1175); the
            child's stdin is the caller's when omitted, exactly as before.

    Returns:
        The finished process, with its return code, stdout and stderr.

    """
    return subprocess.run(
        list(argv),
        cwd=cwd,
        env=env,
        input=input_text,
        capture_output=True,
        text=True,
        check=False,
        timeout=timeout,
    )


def capture_bytes(
    argv: Sequence[str],
    cwd: Path | None = None,
    env: Mapping[str, str] | None = None,
    timeout: float | None = None,
    input_bytes: bytes | None = None,
) -> CompletedBytes:
    """Run `argv` to completion with its output captured as BYTES; a non-zero status is not raised.

    The same seam as `capture` for a child whose output is not text (a rendered file, a protobuf) or
    whose input is bytes; nothing is decoded, so no byte can be mangled or refused on the way.

    Args:
        argv: The program and its arguments; never interpreted by a shell.
        cwd: The directory to run in; the caller's when omitted.
        env: The child's whole environment; the caller's when omitted.
        timeout: Seconds to wait before giving up on the child; no limit when omitted.
        input_bytes: Bytes written to the child's standard input; the caller's stdin when omitted.

    Returns:
        The finished process, with its return code and its stdout and stderr as bytes.

    """
    return subprocess.run(
        list(argv),
        cwd=cwd,
        env=env,
        input=input_bytes,
        capture_output=True,
        check=False,
        timeout=timeout,
    )


def capture_stdout(
    argv: Sequence[str],
    cwd: Path | None = None,
    env: Mapping[str, str] | None = None,
    timeout: float | None = None,
) -> CompletedBytes:
    """Run `argv` to completion capturing only its STDOUT, as bytes; stderr is the caller's.

    ⚑ A CHILD THAT TALKS TO A PERSON THROUGH STDERR (mtools:W2242, gmailstruct W382):
    age-plugin-yubikey asks for the PIN and says to touch the key on age's stderr, so capturing
    it hides the prompt and the run fails naming no cause. Its stdout, which carries the secret,
    is captured and never printed.

    Args:
        argv: The program and its arguments; never interpreted by a shell.
        cwd: The directory to run in; the caller's when omitted.
        env: The child's whole environment; the caller's when omitted.
        timeout: Seconds to wait before giving up on the child; no limit when omitted.

    Returns:
        The finished process, with its return code and its stdout as bytes; its stderr went to the
        caller's, so it is not in the result.

    """
    return subprocess.run(
        list(argv),
        cwd=cwd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=None,
        check=False,
        timeout=timeout,
    )


# Where a spawned child's stdin or output goes: the caller's own, or nowhere.
Stream = Literal["inherit", "discard"]


class Child:
    """A running child process, held by a caller that must signal it, poll it or wait on it.

    ⚑ THE LIVE-HANDLE SEAM (mtools:W2241): `capture` runs a child to completion, which a test that
    signals a sleeper, races two lockers or probes a browser while it runs cannot use. This class
    owns the one `Popen` so those callers name no subprocess type and need no exemption of their
    own. Used as a context manager it kills and reaps the child on exit, so a test cannot leak one.
    """

    def __init__(self, popen: subprocess.Popen[bytes], reader: int | None = None) -> None:
        """Wrap the `Popen` this seam started, and the read end of its output pipe if any."""
        self._popen = popen
        self._reader = reader

    @property
    def pid(self) -> int:
        """The child's process id."""
        return self._popen.pid

    def poll(self) -> int | None:
        """Say whether the child has finished, without waiting.

        Returns:
            The exit status once it has finished, None while it runs.

        """
        return self._popen.poll()

    def wait(self, timeout: float | None = None) -> int:
        """Wait for the child to finish.

        Args:
            timeout: Seconds to wait; no limit when omitted.

        Returns:
            The child's exit status.

        """
        return self._popen.wait(timeout=timeout)

    def kill(self) -> None:
        """Send the child SIGKILL."""
        self._popen.kill()

    def terminate(self) -> None:
        """Send the child SIGTERM."""
        self._popen.terminate()

    def send_signal(self, sig: int) -> None:
        """Send the child the signal numbered `sig`."""
        self._popen.send_signal(sig)

    def communicate(self, timeout: float) -> bytes:
        """Read the child's merged output to its end, waiting at most `timeout` seconds (W4017).

        ⚑ RE-CALLABLE AFTER A TIMEOUT: a child that outlasts the slice raises `TimeoutExpired`
        and nothing it wrote is lost, so a caller that checks a budget between slices calls this
        again, or kills the child and calls it once more to collect the rest.

        Args:
            timeout: Seconds to wait for the output to end.

        Returns:
            Everything the child wrote, once it has finished.

        Raises:
            ValueError: when the child was not started by `spawn_merged`.

        """
        output = cast("IO[bytes] | None", self._popen.stdout)
        if output is None:
            message = "communicate needs a child started by spawn_merged"
            raise ValueError(message)
        return self._popen.communicate(timeout=timeout)[0]

    def __enter__(self) -> Self:
        """Enter the context: the child is already running.

        Returns:
            This child.

        """
        return self

    def first_line(self, idle: float) -> str:
        """Read the first line the child writes to its piped output.

        ⚑ THE BOUND IS SILENCE, NOT A CLOCK: `idle` is the longest the child may go without
        writing a byte, and every byte that arrives starts the count again. A child that is
        slow but still writing is never cut off; one that has gone quiet is, and the
        `TimeoutExpired` it raises is the one `capture` raises.

        Args:
            idle: Seconds without any output before giving up.

        Returns:
            The line without its newline; whatever was written if the output ended first.

        Raises:
            ValueError: when the child was not started by `spawn_piped`.

        """
        fd = self._reader
        if fd is None:
            message = "first_line needs a child started by spawn_piped"
            raise ValueError(message)
        poller = select.poll()
        poller.register(fd, select.POLLIN)
        written = bytearray()
        while True:
            if not poller.poll(idle * _MS):
                raise TimeoutExpired(self._popen.args, idle)
            byte = os.read(fd, 1)
            if not byte or byte == b"\n":
                return written.decode("utf-8", errors="replace")
            written.extend(byte)

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        """Kill the child if it still runs, reap it, and close its piped output."""
        if self._popen.poll() is None:
            self._popen.kill()
        self._popen.wait()
        # A merged child abandoned after a timed-out slice still holds the read end of its pipe.
        output = cast("IO[bytes] | None", self._popen.stdout)
        if output is not None:
            output.close()
        if self._reader is not None:
            os.close(self._reader)


def spawn(
    argv: Sequence[str],
    cwd: Path | None = None,
    env: Mapping[str, str] | None = None,
    stdin: Stream = "inherit",
    output: Stream = "inherit",
) -> Child:
    """Start `argv` and hand back the live child without waiting for it.

    Args:
        argv: The program and its arguments; never interpreted by a shell.
        cwd: The directory to run in; the caller's when omitted.
        env: The child's whole environment; the caller's when omitted.
        stdin: `inherit` leaves the caller's stdin, `discard` gives the child an empty one.
        output: `inherit` leaves the caller's stdout and stderr, `discard` drops both.

    Returns:
        The running child.

    """
    sink = subprocess.DEVNULL
    return Child(
        subprocess.Popen(
            list(argv),
            cwd=cwd,
            env=env,
            stdin=sink if stdin == "discard" else None,
            stdout=sink if output == "discard" else None,
            stderr=sink if output == "discard" else None,
        )
    )


def spawn_piped(
    argv: Sequence[str],
    cwd: Path | None = None,
    env: Mapping[str, str] | None = None,
    stderr: Stream | BinaryIO = "inherit",
) -> Child:
    """Start `argv` with its stdout piped to the caller and hand back the live child (W2277).

    ⚑ A SEPARATE FUNCTION BECAUSE `spawn` TAKES FIVE ARGUMENTS ALREADY: the child's first stdout
    line (`Child.first_line`) is how a caller learns a server is up and which port it took. The
    pipe is made here and its read end kept on the `Child`, so the caller names no subprocess
    type. The caller's stdin is left alone.

    Args:
        argv: The program and its arguments; never interpreted by a shell.
        cwd: The directory to run in; the caller's when omitted.
        env: The child's whole environment; the caller's when omitted.
        stderr: `inherit` leaves the caller's stderr, `discard` drops it, and a binary file
            object the caller opened receives it, so the caller can read what the child
            complained of after it has gone.

    Returns:
        The running child; its read end is closed when the context manager exits.

    Raises:
        OSError: when the program cannot be started; the pipe is closed first, as in `Popen`.

    """
    reader, writer = os.pipe()
    errors: int | BinaryIO | None = None
    if isinstance(stderr, str):
        if stderr == "discard":
            errors = subprocess.DEVNULL
    else:
        errors = stderr
    try:
        popen = subprocess.Popen(list(argv), cwd=cwd, env=env, stdout=writer, stderr=errors)
    except OSError:
        os.close(reader)
        raise
    finally:
        os.close(writer)
    return Child(popen, reader)


def spawn_merged(argv: Sequence[str]) -> Child:
    """Start `argv` leading its own process group, its stderr merged into its stdout (W4017).

    ⚑ WHY A CALLER WANTS ALL THREE AT ONCE: a harness that runs an untrusted check records the
    LAST LINE it said, and a check may report its diagnosis on either stream, so both come back as
    one stream (`Child.communicate`). The child leads its own group so a caller that must stop the
    whole tree can signal the group without signalling itself.

    Args:
        argv: The program and its arguments; never interpreted by a shell.

    Returns:
        The running child; its merged output is read with `Child.communicate`.

    """
    return Child(
        subprocess.Popen(
            list(argv),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            process_group=0,
        )
    )


@dataclass(frozen=True)
class Detached:
    """A child started by `spawn_detached`, of which only the process id is kept (W4278).

    ⚑ NO `Child`, ON PURPOSE: a `Child` is killed when its block is left, and a detached child
    exists to outlive its caller. This value has a pid and nothing that signals, waits or kills,
    so a caller cannot write that misuse; it records its own evidence of how the child ended.
    """

    pid: int


def spawn_detached(argv: Sequence[str], env: Mapping[str, str]) -> Detached:
    """Start `argv` in a session of its own with no stdio, so it outlives the caller (W4278).

    ⚑ A DETACHED START IS NOT `capture`, WHICH WAITS, AND NOT `spawn`, WHICH SHARES THE CALLER'S
    SESSION: the caller returns at once and the child runs on after the caller is gone, with no
    terminal and nothing to read or write. A caller that must find out how it ended records its
    own evidence (katas' waiter writes a log), because this child's output goes nowhere.

    Args:
        argv: The program and its arguments; never interpreted by a shell.
        env: The child's whole environment; a caller that wants its own passes `os.environ`.

    Returns:
        The started child's process id, as a `Detached`.

    """
    sink = subprocess.DEVNULL
    started = subprocess.Popen(
        list(argv),
        env=env,
        stdin=sink,
        stdout=sink,
        stderr=sink,
        start_new_session=True,
    )
    return Detached(started.pid)


def spawn_logged(argv: Sequence[str], sink: TextIO) -> Child:
    """Start `argv` leading a session of its own, its output going straight into `sink` (W4277).

    ⚑ A LOG THAT GROWS WHILE THE CHILD RUNS: `capture` returns the output only when the child ends,
    so a caller that watches a running child for progress (its log's size is one of the signals)
    would see a silent file. The child writes both of its streams, in the order it wrote them, to
    the file object the caller opened, and its stdin is empty. It leads its own session, so its
    process id is its group's id and the caller can end the whole tree by signalling that group.
    A program that cannot be started is the caller's `OSError`, as `Popen` raises it, so the
    caller can write the reason into its own log.

    Args:
        argv: The program and its arguments; never interpreted by a shell.
        sink: An open file the child's stdout and stderr both go to; the caller keeps it open.

    Returns:
        The running child, which the caller waits on and ends.

    """
    return Child(
        subprocess.Popen(
            list(argv),
            stdin=subprocess.DEVNULL,
            stdout=sink,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    )
