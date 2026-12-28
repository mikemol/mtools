# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `mikemol-pycheck --clear PATH`: format, safe fixes, format, then the verdict.

W1085 (gabion:W1051). ⚑ THE CLEAN FILE IS THE POSITIVE CONTROL: a file the steps leave unchanged is
not rewritten and still gets the verdict, so a rewrite is the steps' doing and not every call's.
The formatter, the fixer and the check are injected; no ruff runs here.
"""

from __future__ import annotations

import io
from typing import TYPE_CHECKING

from mikemol.expect import Having, That, holds

from mikemol.hooks import pycheck_clear, pycheck_cli

if TYPE_CHECKING:
    from pathlib import Path
    from typing import TextIO

    import pytest

_DIRTY = "import b\nimport a\n"
_CLEAN = "import a\nimport b\n"
_REFUSED = 1
_NOT_RUN = pycheck_clear.EXIT_NOT_RUN


class _World:
    """Stand-in steps that record their calls and answer as told."""

    def __init__(self, *, fixes: bool = True, verdict: int = 0, works: bool = True) -> None:
        self.fixes = fixes
        self.verdict = verdict
        self.works = works
        self.checked: list[Path] = []

    def steps(self) -> pycheck_clear.Steps:
        return pycheck_clear.Steps(self._format, self._fix, self._check)

    def _format(self, _path: Path, text: str, _err: TextIO) -> str | None:
        return text if self.works else None

    def _fix(self, _path: Path, text: str, _err: TextIO) -> str | None:
        return _CLEAN if self.fixes and text == _DIRTY else text

    def _check(self, path: Path) -> int:
        self.checked.append(path)
        return self.verdict


def _draft(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "mod.py"
    path.write_text(text, encoding="utf-8")
    return path


def _run(path: Path, world: _World) -> tuple[int, str]:
    out = io.StringIO()
    code = pycheck_clear.clear(path, world.steps(), out, io.StringIO())
    return code, out.getvalue()


def test_a_dirty_file_is_rewritten_and_then_judged(tmp_path: Path) -> None:
    """The safe fix rewrites the file; the check then runs on it and its status is returned."""
    path = _draft(tmp_path, _DIRTY)
    world = _World(verdict=_REFUSED)
    code, out = _run(path, world)
    That(path.read_text(encoding="utf-8")).equals(_CLEAN)
    Having(out).contains("cleared")
    That(world.checked).equals([path])
    That(code).equals(_REFUSED)


def test_a_clean_file_is_not_rewritten_but_is_still_judged(tmp_path: Path) -> None:
    """The positive control: nothing to clear, no write, the verdict still comes back."""
    path = _draft(tmp_path, _CLEAN)
    world = _World()
    code, out = _run(path, world)
    That(path.read_text(encoding="utf-8")).equals(_CLEAN)
    Having(out).contains("nothing to clear")
    That((code, world.checked)).equals((0, [path]))


def test_a_step_that_cannot_run_leaves_the_file_and_skips_the_verdict(tmp_path: Path) -> None:
    """No formatter: exit 7, the file untouched, and no verdict claimed over an uncleared file."""
    path = _draft(tmp_path, _DIRTY)
    world = _World(works=False)
    code, _out = _run(path, world)
    That(code).equals(_NOT_RUN)
    That(path.read_text(encoding="utf-8")).equals(_DIRTY)
    holds(not world.checked)


def test_an_unreadable_file_is_not_cleared(tmp_path: Path) -> None:
    """A missing path is exit 7, nothing checked."""
    world = _World()
    code, _out = _run(tmp_path / "absent.py", world)
    That(code).equals(_NOT_RUN)
    holds(not world.checked)


_PAIR = '[tool.mikemol-hooks.pycheck]\nruff_config = "house.toml"\nmypy_config = "house.ini"\n'


def _logging_project(tmp_path: Path, *, mypy: bool) -> tuple[Path, Path]:
    # A project whose interpreter logs the argv it is given, then passes stdin through.
    (tmp_path / "pyproject.toml").write_text("[tool.ruff]\n" + _PAIR, encoding="utf-8")
    (tmp_path / "house.toml").write_text("line-length = 100\n", encoding="utf-8")
    if mypy:
        (tmp_path / "house.ini").write_text("[mypy]\n", encoding="utf-8")
    log = tmp_path / "argv.log"
    interpreter = tmp_path / ".venv" / "bin" / "python3"
    interpreter.parent.mkdir(parents=True)
    interpreter.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{log}"\ncat\n', encoding="utf-8")
    interpreter.chmod(0o755)
    return tmp_path, log


def test_the_safe_fixer_is_given_the_declared_ruff_config(tmp_path: Path) -> None:
    """⚑ Wiring: with the pair declared, `--config` names the house file, not the pyproject."""
    root, log = _logging_project(tmp_path, mypy=True)
    fixed = pycheck_clear.fix_text(root / "m.py", _DIRTY, io.StringIO())
    That(fixed).equals(_DIRTY)
    Having(log.read_text(encoding="utf-8")).contains(f"--config {root / 'house.toml'} ")


def test_a_broken_declaration_is_refused_before_the_fixer_runs(tmp_path: Path) -> None:
    """⚑ The refusal names the key and the interpreter never runs, so no default is applied."""
    root, log = _logging_project(tmp_path, mypy=False)
    err = io.StringIO()
    That(pycheck_clear.fix_text(root / "m.py", _DIRTY, err)).is_same(None)
    Having(err.getvalue()).contains("mypy_config = 'house.ini' is not a file")
    holds(not log.exists())


def test_the_safe_rules_do_not_include_the_import_deleting_fix() -> None:
    """F401 deletes an import a module re-exports on purpose, so it is never in the safe list."""
    Having(pycheck_clear.SAFE_RULES.split(",")).lacks("F401")


def test_the_flag_takes_exactly_one_path(capsys: pytest.CaptureFixture[str]) -> None:
    """--clear with no path, or two, is the usage message."""
    That(pycheck_cli.main(["--clear"])).equals(pycheck_cli.EXIT_USAGE)
    That(pycheck_cli.main(["--clear", "a", "b"])).equals(pycheck_cli.EXIT_USAGE)
    Having(capsys.readouterr().err).contains("--clear PATH")
