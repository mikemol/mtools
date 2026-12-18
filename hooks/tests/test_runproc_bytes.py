# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses that `runproc.run_bytes` keeps every byte, its exit code and a missing program (W2446).

⚑ THE BYTES THAT MATTER ARE THE ONES A TEXT READ WOULD CHANGE OR REFUSE: a carriage return and a
pair that is not UTF-8.
"""

from __future__ import annotations

import sys

from mikemol.hooks import runproc

_WRITES = (
    "import sys; sys.stdout.buffer.write(b'a\\r\\nb\\xff\\xfe\\n'); "
    "sys.stderr.buffer.write(b'\\r\\xc3'); sys.exit(3)"
)
_EXIT = 3


def test_the_streams_come_back_as_the_exact_bytes_and_the_status_is_kept() -> None:
    """A carriage return and bytes that are not UTF-8 survive, each stream apart."""
    done = runproc.run_bytes([sys.executable, "-c", _WRITES])
    assert done.returncode == _EXIT
    assert done.stdout == b"a\r\nb\xff\xfe\n"
    assert done.stderr == b"\r\xc3"


def test_a_missing_program_is_127_with_a_note_and_no_output() -> None:
    """The result says so, as `run` does, and nothing is raised."""
    done = runproc.run_bytes(["definitely-not-a-program-w2446"])
    assert done.returncode == runproc.MISSING_PROGRAM
    assert done.stdout == b""
    assert done.stderr == b"definitely-not-a-program-w2446: not found"
