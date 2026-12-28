# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses that `runproc.run_in` runs a command attached, in the caller's directory (W4047)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, cast

import pytest
from mikemol.expect import That

from mikemol.hooks import runproc

if TYPE_CHECKING:
    from collections.abc import Sequence


class _WithoutADirectory(Protocol):
    """`run_in` as a caller that forgot its directory would call it."""

    def __call__(self, argv: Sequence[str]) -> int:
        """Run the command."""


_CODE = 5
_NOT_THERE = 9
_IN_THE_NAMED_DIRECTORY = (
    "import pathlib, sys; "
    f"sys.exit(0 if pathlib.Path.cwd() == pathlib.Path(sys.argv[1]).resolve() else {_NOT_THERE})"
)
_READS_ITS_ENV = "import os, sys; sys.exit(int(os.environ['W4047_CODE']))"


def test_the_child_runs_in_the_directory_named(tmp_path: Path) -> None:
    """The child's working directory is `cwd`, not the caller's, and a clean exit reads 0."""
    argv = [sys.executable, "-c", _IN_THE_NAMED_DIRECTORY, str(tmp_path)]
    That(runproc.run_in(argv, tmp_path)).equals(0)
    That(Path.cwd()).not_equals(tmp_path.resolve())


def test_the_childs_exit_status_comes_back(tmp_path: Path) -> None:
    """A non-zero status is returned, never raised."""
    argv = [sys.executable, "-c", f"raise SystemExit({_CODE})"]
    That(runproc.run_in(argv, tmp_path)).equals(_CODE)


def test_the_child_inherits_the_callers_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The environment is the caller's own: this runner takes no environment of its own."""
    monkeypatch.setenv("W4047_CODE", str(_CODE))
    That(runproc.run_in([sys.executable, "-c", _READS_ITS_ENV], tmp_path)).equals(_CODE)


def test_the_childs_output_is_left_to_the_terminal(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """Nothing is captured: the child writes to the descriptors the caller has."""
    runproc.run_in([sys.executable, "-c", "print('out')"], tmp_path)
    That(capfd.readouterr().out).equals("out\n")


def test_a_program_that_is_not_there_raises_and_is_not_127(tmp_path: Path) -> None:
    """The caller decides what a missing program means (snapshot reads it as exit 3)."""
    with pytest.raises(FileNotFoundError):
        runproc.run_in(["definitely-not-a-program-w4047"], tmp_path)


def test_the_directory_is_a_required_argument() -> None:
    """There is no default directory: a caller that wants the current one says so."""
    call = cast("_WithoutADirectory", runproc.run_in)
    with pytest.raises(TypeError):
        call([sys.executable, "-c", "pass"])
