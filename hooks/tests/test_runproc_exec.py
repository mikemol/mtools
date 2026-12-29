# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `runproc.exec_replace`, the one exec seam: same arguments, refusal raised."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn

import pytest
from mikemol.expect import Having, That

from mikemol.hooks import runproc

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

SRC = str(Path(runproc.__file__).resolve().parent.parent.parent)
REPLACES_ITSELF = (
    "import sys\n"
    "sys.path.insert(0, {src!r})\n"
    "from mikemol.hooks import runproc\n"
    "runproc.exec_replace(sys.executable, [sys.executable, '-c', "
    "'import os; print(os.environ[\"W4245\"])'], {{'W4245': 'replaced'}})\n"
)


class ReplacedError(Exception):
    """Raised by the recorder, so the code after the exec is never reached."""


def test_the_program_the_argv_and_the_environment_reach_execve_unchanged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The seam is the call itself: each argument arrives as the caller gave it, as plain copies."""
    seen: list[tuple[str, list[str], dict[str, str]]] = []

    def record(program: str, argv: list[str], env: dict[str, str]) -> NoReturn:
        seen.append((program, argv, env))
        raise ReplacedError

    monkeypatch.setattr("os.execve", record)
    argv: Sequence[str] = ("tool", "--flag")
    env: Mapping[str, str] = {"K": "V"}
    with pytest.raises(ReplacedError):
        runproc.exec_replace("/bin/tool", argv, env)
    That(seen).equals([("/bin/tool", ["tool", "--flag"], {"K": "V"})])


def test_a_program_that_cannot_be_started_raises_its_oserror_to_the_caller(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The process is still running after a refused exec, and each caller keeps its own answer."""

    def refuse(_program: str, _argv: list[str], _env: dict[str, str]) -> NoReturn:
        raise FileNotFoundError

    monkeypatch.setattr("os.execve", refuse)
    with pytest.raises(FileNotFoundError):
        runproc.exec_replace("/no/such/program", ["x"], {})


def test_a_real_exec_replaces_the_process_and_hands_it_the_environment_given() -> None:
    """The control with nothing stubbed: the child's own output comes from the replacement."""
    code = REPLACES_ITSELF.format(src=SRC)
    done = runproc.run([sys.executable, "-c", code], env={"PATH": "/usr/bin:/bin"})
    That(done.returncode).equals(0)
    Having(done.stdout).contains("replaced")
