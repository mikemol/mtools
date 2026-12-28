# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Extra mypy flags override a project's config for the mypy run only (W1537)."""

from pathlib import Path

from mikemol.expect import Having, That, holds, needed

from mikemol.hooks import checkers, pycheck

_SOURCE = '"""Doc."""\n'
_FLAGS = ("--strict", "--disallow-any-expr")
_ARGV = ["py", "-m", "mypy", "--config-file", "c", "--pretty", "--shadow-file", "a", "b", "a"]
_SUBJECT = 4


def _dist(tmp_path: Path) -> tuple[Path, Path]:
    """Build a project whose interpreter logs every argv it is given.

    Returns:
        the project directory and the log the interpreter appends to.

    """
    dist = tmp_path / "dist"
    (dist / "src").mkdir(parents=True)
    (dist / "pyproject.toml").write_text("[project]\nname='x'\n", encoding="utf-8")
    log = tmp_path / "log"
    py = dist / ".venv" / "bin" / "python3"
    py.parent.mkdir(parents=True)
    py.write_text(f'#!/bin/sh\nprintf "%s\\n" "$*" >> "{log}"\nexit 0\n', encoding="utf-8")
    py.chmod(0o755)
    return dist, log


def test_flags_go_after_mypys_own_options_and_before_its_subject() -> None:
    """The subject stays last, so a flag is never read as a file to check."""
    got = checkers.with_flags(list(_ARGV), _FLAGS)
    at = got.index("--pretty")
    That(got[at + 1 : at + 1 + len(_FLAGS)]).equals(list(_FLAGS))
    That(got[-_SUBJECT:]).equals(_ARGV[-_SUBJECT:])


def test_no_flags_leave_the_argv_as_it_was() -> None:
    """The edit gate passes none, and its argv must not change."""
    That(checkers.with_flags(list(_ARGV), ())).equals(_ARGV)


def test_analyze_gives_the_flags_to_mypy_and_to_no_other_checker(tmp_path: Path) -> None:
    """Ruff and ruff-format never see a mypy flag; the mypy run does."""
    dist, log = _dist(tmp_path)
    target = dist / "src" / "mod.py"
    That(pycheck.analyze(_SOURCE, str(target), mypy_flags=_FLAGS)).equals((True, ""))
    lines = log.read_text(encoding="utf-8").splitlines()
    mypy = [line for line in lines if "-m mypy" in line]
    others = [line for line in lines if "-m mypy" not in line]
    That(len(mypy)).equals(1)
    needed(all(flag in mypy[0] for flag in _FLAGS))
    others = needed(others)
    holds(not any(flag in line for line in others for flag in _FLAGS))


_PAIR = '[tool.mikemol-hooks.pycheck]\nruff_config = "house.toml"\nmypy_config = "house.ini"\n'


def test_analyze_gives_ruff_and_mypy_the_declared_pair(tmp_path: Path) -> None:
    """⚑ Wiring (W3488): ruff's `--config` and mypy's `--config-file` name the house files."""
    dist, log = _dist(tmp_path)
    (dist / "pyproject.toml").write_text("[project]\nname='x'\n" + _PAIR, encoding="utf-8")
    (dist / "house.toml").write_text("line-length = 100\n", encoding="utf-8")
    (dist / "house.ini").write_text("[mypy]\n", encoding="utf-8")
    That(pycheck.analyze(_SOURCE, str(dist / "src" / "mod.py"))).equals((True, ""))
    lines = log.read_text(encoding="utf-8").splitlines()
    ruff = [line for line in lines if "-m ruff check" in line]
    mypy = [line for line in lines if "-m mypy" in line]
    That(len(ruff)).equals(1)
    Having(ruff[0]).contains(f"--config {dist / 'house.toml'} ")
    That(len(mypy)).equals(1)
    Having(mypy[0]).contains(f"--config-file {dist / 'house.ini'} ")


def test_analyze_refuses_a_broken_declaration_by_name_and_runs_no_checker(tmp_path: Path) -> None:
    """⚑ Wiring (W3488): the verdict is a refusal naming the key, and nothing is judged."""
    dist, log = _dist(tmp_path)
    (dist / "pyproject.toml").write_text("[project]\nname='x'\n" + _PAIR, encoding="utf-8")
    (dist / "house.toml").write_text("line-length = 100\n", encoding="utf-8")  # house.ini absent
    ok, report = pycheck.analyze(_SOURCE, str(dist / "src" / "mod.py"))
    holds(ok is False)
    Having(report).contains("mypy_config = 'house.ini' is not a file")
    holds(not log.exists())
