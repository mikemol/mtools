# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses that `runproc.stream_lines` delivers lines in order and keeps the status (W2219)."""

from __future__ import annotations

import sys

import pytest
from mikemol.expect import That

from mikemol.hooks import runproc

_SAYS = "print('one'); print('two'); raise SystemExit(5)"
_STATUS = 5


def test_the_lines_arrive_in_order_and_the_childs_own_status_comes_back() -> None:
    """Two lines and exit 5: both arrive with their newline, then 5, not 0."""
    child = runproc.stream_lines([sys.executable, "-c", _SAYS])
    That(list(child)).equals(["one\n", "two\n"])
    That(child.wait()).equals(_STATUS)


def test_a_program_that_is_not_there_raises_instead_of_answering() -> None:
    """The caller says it could not start; a runner here never invents a status for that."""
    with pytest.raises(OSError, match="definitely-not-a-program-w2219"):
        runproc.stream_lines(["definitely-not-a-program-w2219"])
