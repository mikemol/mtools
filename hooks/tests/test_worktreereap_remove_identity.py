# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses that the W2724 plant runner names the git it ran, not the major alone (W3502).

The device's own test records `git_version` and `git_realpath` as properties; the INSTRUMENT that
measures its plants did not, so a shard's report could not say which git its verdicts came from
(R493 V5, R510 F1c). `git_identity` asks the git on the suite's own PATH, by the path found, and
`report` prints that line first.

⚑ THE CONTROL IS A STAND-IN GIT THAT ANSWERS A VERSION LINE: the line and the file's realpath both
appear, a git that is not first on the PATH is not the one named, and the three cases that cannot
name both halves (no git, no answer, an answer with no line) each say which half is missing.
"""

from __future__ import annotations

import dataclasses
import importlib.util
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, cast

from mikemol.expect import Having, That, holds

if TYPE_CHECKING:
    from types import ModuleType

_HERE = Path(__file__).parent


class _Done(Protocol):
    returncode: int
    stdout: str
    stderr: str


_Launch = Callable[[list[str], Path, dict[str, str]], _Done | None]


class _Suite(Protocol):
    conftest: bytes


class _Result(Protocol):
    name: str
    expected: str
    got: str
    detail: str


class _Run(Protocol):
    """The surface of the plant runner this test reads."""

    Suite: Callable[
        [bytes, Callable[[Path], list[str]], _Launch, Callable[[int, str], str], dict[str, str]],
        _Suite,
    ]
    Result: Callable[[str, str, str, str], _Result]

    def git_identity(self, suite: _Suite, workdir: Path) -> str: ...
    def report(self, results: list[_Result], identity: str) -> str: ...


def _load(name: str) -> ModuleType:
    # ⚑ LOADED BY PATH, as the runner's own test does: no test of this distribution can import a
    # sibling module by name under bazel or mypy.
    spec = importlib.util.spec_from_file_location(name, _HERE / "instruments" / f"{name}.py")
    if spec is None or spec.loader is None:
        raise AssertionError(name)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


run = cast("_Run", _load("worktreereap_remove_run"))


@dataclasses.dataclass
class _Finished:
    returncode: int
    stdout: str
    stderr: str = ""


class _Asked:
    """A stand-in `launch`: it records the argv it was given and answers what it was told."""

    def __init__(self, answer: _Finished | None) -> None:
        self.answer = answer
        self.argv: list[str] = []

    def __call__(self, argv: list[str], _cwd: Path, _env: dict[str, str]) -> _Done | None:
        self.argv = argv
        return self.answer


def _git_in(directory: Path) -> Path:
    directory.mkdir()
    git = directory / "git"
    git.write_text("#!/bin/sh\n", encoding="utf-8")
    git.chmod(0o755)
    return git


def _suite(asked: _Asked, path: str) -> _Suite:
    return run.Suite(
        b"", lambda module: [str(module)], asked, lambda _code, _out: "", {"PATH": path}
    )


def test_the_identity_line_carries_the_version_line_and_the_realpath_of_the_git(
    tmp_path: Path,
) -> None:
    """W3502: the line names the version the git answered and the file that answered it."""
    git = _git_in(tmp_path / "bin")
    asked = _Asked(_Finished(0, "git version 2.51.0\n"))
    line = run.git_identity(_suite(asked, str(git.parent)), tmp_path)
    That(line).equals(f"git: git version 2.51.0 at {os.path.realpath(git)}")
    That(asked.argv).equals([str(git), "--version"])


def test_the_git_named_is_the_first_on_the_suites_path_and_not_a_later_one(tmp_path: Path) -> None:
    """W3502: a wrapper ahead of the real git on the PATH is the one named, by its own path."""
    wrapper = _git_in(tmp_path / "wrap")
    real = _git_in(tmp_path / "real")
    asked = _Asked(_Finished(0, "git version 2.51.0\n"))
    line = run.git_identity(_suite(asked, f"{wrapper.parent}{os.pathsep}{real.parent}"), tmp_path)
    Having(line).contains(str(wrapper))
    Having(line).lacks(str(real))
    That(asked.argv[0]).equals(str(wrapper))


def test_a_path_with_no_git_says_so_and_asks_nothing(tmp_path: Path) -> None:
    """W3502: with no git on the suite's PATH the line says so and no launch is made."""
    empty = tmp_path / "empty"
    empty.mkdir()
    asked = _Asked(_Finished(0, "git version 2.51.0\n"))
    line = run.git_identity(_suite(asked, str(empty)), tmp_path)
    That(line).equals("git: none on the suite's PATH")
    That(asked.argv).equals([])


def test_a_launch_that_was_ended_still_names_the_realpath(tmp_path: Path) -> None:
    """W3502: a version the absence witness ended is said to be unanswered, with the path."""
    git = _git_in(tmp_path / "bin")
    line = run.git_identity(_suite(_Asked(None), str(git.parent)), tmp_path)
    Having(line).contains("no version answered")
    Having(line).contains(os.path.realpath(git))


def test_an_answer_with_no_line_says_there_was_no_version_line(tmp_path: Path) -> None:
    """W3502: an empty stdout is named as such and the realpath is still given."""
    git = _git_in(tmp_path / "bin")
    line = run.git_identity(_suite(_Asked(_Finished(0, "")), str(git.parent)), tmp_path)
    That(line).equals(f"git: no version line at {os.path.realpath(git)}")


def test_the_report_prints_the_identity_first() -> None:
    """W3502: report puts the identity ahead of the rows, one line each, ending in a newline."""
    results = [run.Result("A", "KILLED", "KILLED", "")]
    text = run.report(results, "git: git version 2.51.0 at /x/git")
    That(text.splitlines()[:2]).equals(
        ["git: git version 2.51.0 at /x/git", "A: KILLED (expected KILLED)"]
    )
    holds(text.endswith("\n"))
