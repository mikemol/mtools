# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Name what keeps a test process alive after pytest's own work is done (W5103).

⚑ `//audiostruct:test_main` PASSED ALL NINE TESTS IN 144.7 s OF WALL FOR 26.5 s OF CPU, PRINTED
ITS `shard cpu=` LINE, AND THEN SAT ABOUT 155 s WITHOUT CPU UNTIL BAZEL'S WALL TIMEOUT KILLED IT
(BES c4015fc6, 2027-01-01, the first gate without the `exclusive` tags). The process was stuck, not
slow: pytest had returned, so something held the interpreter open. The candidates are a non-daemon
thread, a child it waits on, a native thread in torch or whisperx teardown, and an atexit callable.

This hook changes no behaviour and waits on nothing: as pytest prints its summary it WRITES DOWN
every thread with its stack, the native tasks, the child processes, and it registers one marker that
prints only if the interpreter reaches the atexit phase. It is a reading, not a timer, and it fires
on every run. A log that ends at `shard cpu=` with no marker line means the hold is before the
atexit phase (a thread join, or an earlier atexit callable); a log with the marker means the hold is
after it (finalization).
"""

from __future__ import annotations

import atexit
import faulthandler
import os
import tempfile
import threading
from collections import Counter
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import pytest

_PROC = Path("/proc")
_CMDLINE_CHARS = 100
_STDOUT = 1
_CHILD_FIELDS = 2
_PPID_AT = 1


def thread_lines() -> list[str]:
    """Describe every Python thread, whether it is a daemon, and the stack it is in.

    Returns:
        one line naming the threads, then the innermost-first stack of each as faulthandler
        prints it.

    """
    with tempfile.TemporaryFile("w+", encoding="utf-8") as sink:
        faulthandler.dump_traceback(file=sink, all_threads=True)
        sink.seek(0)
        stacks = sink.read().splitlines()
    names = [f"{t.name!r} ident={t.ident} daemon={t.daemon}" for t in threading.enumerate()]
    return [f"python threads: {'; '.join(names)}", *stacks]


def task_lines() -> list[str]:
    """Count this process's native tasks (threads of any language) by name and state.

    Returns:
        one line: the task count and a name:state count for each kind; a line saying so when
        /proc cannot be read.

    """
    kinds: Counter[str] = Counter()
    try:
        for task in (_PROC / "self" / "task").iterdir():
            name = (task / "comm").read_text(encoding="utf-8").strip()
            state = (task / "stat").read_text(encoding="utf-8").rpartition(")")[2].split()[0]
            kinds[f"{name}:{state}"] += 1
    except OSError as problem:
        return [f"native tasks unreadable: {problem}"]
    return [f"native tasks {sum(kinds.values())}: {dict(sorted(kinds.items()))}"]


def _stat_after_comm(pid: str) -> list[str]:
    """Read the stat fields that follow a process's command name.

    Returns:
        the fields from the state onward; empty when the process is gone or unreadable.

    """
    try:
        text = (_PROC / pid / "stat").read_text(encoding="utf-8")
    except OSError:
        return []
    return text.rpartition(")")[2].split()


def _command(pid: str) -> str:
    """Read the start of a process's command line.

    Returns:
        the command line with spaces for separators, cut short; empty when unreadable.

    """
    try:
        raw = (_PROC / pid / "cmdline").read_bytes()
    except OSError:
        return ""
    return raw.replace(b"\0", b" ").decode("utf-8", "replace")[:_CMDLINE_CHARS]


def child_lines() -> list[str]:
    """Name each live process whose parent is this one.

    Returns:
        one line per child with its pid, state and command line; a line saying none otherwise.

    """
    me = str(os.getpid())
    lines = []
    for entry in _PROC.iterdir():
        fields = _stat_after_comm(entry.name) if entry.name.isdecimal() else []
        if len(fields) > _CHILD_FIELDS and fields[_PPID_AT] == me:
            lines.append(f"child pid={entry.name} state={fields[0]} {_command(entry.name)!r}")
    return lines or ["no child process"]


def exit_lines() -> list[str]:
    """Gather every candidate that could hold the interpreter open after the summary.

    Returns:
        the thread, native-task and child readings, each line led by what it reads.

    """
    return [*thread_lines(), *task_lines(), *child_lines()]


def _reached_atexit() -> None:
    """Say the interpreter reached the atexit phase, past every thread join (W5103)."""
    os.write(_STDOUT, b"exit probe (W5103): the atexit phase was reached\n")


# ⚑ REGISTERED AT COLLECTION, BEFORE torch's OWN CALLBACKS, SO IT RUNS LAST: it marks the end of the
# atexit phase, and its absence says the hold came earlier.
atexit.register(_reached_atexit)


def pytest_terminal_summary(terminalreporter: pytest.TerminalReporter) -> None:
    """Write the exit readings into the log beside pytest's own summary (W5103)."""
    terminalreporter.write_sep("-", "exit probe (W5103)")
    for line in exit_lines():
        terminalreporter.write_line(line)
