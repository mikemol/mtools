# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses that `runproc.run_attached` gives the child its environment and keeps its status."""

from __future__ import annotations

import sys

from mikemol.expect import That

from mikemol.hooks import runproc

_CODE = 5
_READS_ITS_ENV = "import os, sys; sys.exit(int(os.environ['W2219_CODE']))"


def test_the_child_gets_the_environment_given_and_its_exit_status_comes_back() -> None:
    """The child exits with the number the environment named: 5, not 0 and not a crash."""
    argv = [sys.executable, "-c", _READS_ITS_ENV]
    That(runproc.run_attached(argv, {"W2219_CODE": str(_CODE)})).equals(_CODE)


def test_a_program_that_is_not_there_is_127_and_does_not_raise() -> None:
    """Every runner here says a missing program the same way."""
    That(runproc.run_attached(["definitely-not-a-program-w2219"], {})).equals(
        runproc.MISSING_PROGRAM
    )
