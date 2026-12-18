# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses that `runproc.run_through` hands a child its bytes and says how it exited (W2219)."""

from __future__ import annotations

import sys

from mikemol.hooks import runproc

_SENT = b"refs/heads/a\r\n\xff\xfe\n"
_WANTS = f"import sys; sys.exit(0 if sys.stdin.buffer.read() == {_SENT!r} else 9)"
_REFUSES = 9


def test_the_child_reads_exactly_the_bytes_sent_and_its_status_comes_back() -> None:
    """A carriage return and bytes that are not UTF-8 arrive whole; a mismatch reads as 9."""
    assert runproc.run_through([sys.executable, "-c", _WANTS], _SENT) == 0
    assert runproc.run_through([sys.executable, "-c", _WANTS], b"other") == _REFUSES


def test_a_missing_program_is_127() -> None:
    """The answer is the shared one, and nothing is raised."""
    assert runproc.run_through(["definitely-not-a-program-w2219"], b"") == runproc.MISSING_PROGRAM
