# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""A project may declare the ruff and mypy config files the edit hook judges it under (W3488).

⚑ THE WITNESS IS THE WIDTH OF THE CHOSEN FILE: with the pair declared, the ruff config is the house
file (line-length 100); without it, the pyproject (88), which is how a 95-column line passed the
hook and failed the gate (nemik:W2524).

⚑⚑ A DECLARATION THAT DOES NOT RESOLVE IS REFUSED BY NAME, NEVER JUDGED UNDER THE DEFAULT: that
fallback is the failure this change closes. Each shape of a broken declaration is its own case.
Not covered: a link inside the project that leads out of it. The containment test resolves links
before comparing, and a fixture would need a symlink, which this repository does not create.
The callers' wiring is witnessed in `test_pycheck_format`, `test_pycheck_clear` and
`test_pycheck_mypy_override`, which already import the modules that call this one.
"""

from __future__ import annotations

import tomllib
from typing import TYPE_CHECKING

import pytest
from mikemol.expect import Having, That, present

from mikemol.hooks import project_root, pycheck_config

if TYPE_CHECKING:
    from pathlib import Path

_PLAIN = "[tool.ruff]\nline-length = 88\n"
_TABLE = "[tool.mikemol-hooks.pycheck]\n"
_DECLARED = (
    _PLAIN + "\n" + _TABLE + 'ruff_config = "ruff-house.toml"\nmypy_config = "mypy-house.ini"\n'
)


def _project(tmp_path: Path, pyproject: str, *, files: bool = True) -> Path:
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / "pyproject.toml").write_text(pyproject, encoding="utf-8")
    if files:
        (tmp_path / "ruff-house.toml").write_text("line-length = 100\n", encoding="utf-8")
        (tmp_path / "mypy-house.ini").write_text("[mypy]\n", encoding="utf-8")
    (tmp_path / "docs").mkdir(exist_ok=True)
    (tmp_path / "mod.py").write_text("x = 1\n", encoding="utf-8")
    return tmp_path


def _pair(ruff: str, mypy: str = '"mypy-house.ini"') -> str:
    return _PLAIN + "\n" + _TABLE + f"ruff_config = {ruff}\nmypy_config = {mypy}\n"


def test_a_declared_pair_is_the_config_and_the_refusal_names_its_width(tmp_path: Path) -> None:
    """The house files win over the pyproject, and the width in the note is the house one."""
    root = _project(tmp_path, _DECLARED)
    That(pycheck_config.refusal(root)).is_same(None)
    That(pycheck_config.ruff_config(root)).equals(root / "ruff-house.toml")
    That(pycheck_config.mypy_config(root / "mod.py", root)).equals(root / "mypy-house.ini")
    Having(pycheck_config.ruff_config(root).read_text(encoding="utf-8")).contains(
        "line-length = 100"
    )


def test_without_a_declaration_the_projects_own_choice_stands(tmp_path: Path) -> None:
    """The control: the table is absent, so nothing is refused and the pyproject is the config."""
    root = _project(tmp_path, _PLAIN)
    That(pycheck_config.refusal(root)).is_same(None)
    That(pycheck_config.ruff_config(root)).equals(root / "pyproject.toml")
    That(pycheck_config.mypy_config(root / "mod.py", root)).is_same(None)
    Having(pycheck_config.ruff_config(root).read_text(encoding="utf-8")).contains(
        "line-length = 88"
    )


def test_a_project_with_no_pyproject_declares_nothing(tmp_path: Path) -> None:
    """A missing pyproject is no declaration, so no refusal; the project's own choice is asked."""
    That(pycheck_config.refusal(tmp_path)).is_same(None)


_BROKEN = {
    "one key only": (_PLAIN + _TABLE + 'ruff_config = "ruff-house.toml"\n', "mypy_config"),
    "a key mistyped": (
        _PLAIN + _TABLE + 'ruff_confg = "ruff-house.toml"\nmypy_config = "mypy-house.ini"\n',
        "ruff_config",
    ),
    "a missing file": (_pair('"nope.toml"'), "ruff_config = 'nope.toml' is not a file"),
    "a directory": (_pair('"docs"'), "ruff_config = 'docs' is not a file"),
    "an empty string": (_pair('""'), "ruff_config must be a non-empty path string"),
    "a number": (_pair("100"), "ruff_config must be a non-empty path string"),
    "a list": (_pair('["ruff-house.toml"]'), "ruff_config must be a non-empty path string"),
    "a bool": (_pair("true"), "ruff_config must be a non-empty path string"),
    "a table": (_pair("{ a = 1 }"), "ruff_config must be a non-empty path string"),
    "the second key bad": (_pair('"ruff-house.toml"', "7"), "mypy_config must be"),
    "an absolute path": (_pair('"/etc/hostname"'), "ruff_config = '/etc/hostname' is outside"),
    "a path out through ..": (_pair('"../x.toml"'), "ruff_config = '../x.toml' is outside"),
    "the table not a table": (_PLAIN + '[tool.mikemol-hooks]\npycheck = "x"\n', "must be a table"),
    "the hooks table not a table": (_PLAIN + '[tool]\nmikemol-hooks = "x"\n', "ruff_config"),
    "an unparseable pyproject": ("[tool.ruff\n", "cannot be read"),
    "a NUL in a value": (_pair('"a\\u0000b"'), "ruff_config = 'a\\x00b'"),
}


@pytest.mark.parametrize("shape", sorted(_BROKEN))
def test_a_declaration_that_does_not_resolve_is_refused_by_name(tmp_path: Path, shape: str) -> None:
    """⚑⚑ Each broken shape is a refusal naming the key.

    The choosers fall back to no file of the declaration's, so a caller that skipped the refusal
    would still be told by it.
    """
    pyproject, named = _BROKEN[shape]
    root = _project(tmp_path, pyproject)
    said = pycheck_config.refusal(root)
    said = present(said)
    Having(said).contains(named)
    That(pycheck_config.ruff_config(root)).equals(project_root.ruff_config_for(root))
    That(pycheck_config.mypy_config(root / "mod.py", root)).is_same(None)


def test_a_pyproject_that_is_a_directory_cannot_be_read_and_is_refused(tmp_path: Path) -> None:
    """An OSError other than 'no such file' is a refusal too, not a quiet default."""
    (tmp_path / "pyproject.toml").mkdir()
    said = pycheck_config.refusal(tmp_path)
    said = present(said)
    Having(said).contains("cannot be read")


def test_a_pyproject_that_is_not_utf8_is_refused_and_does_not_raise(tmp_path: Path) -> None:
    """⚑ A UnicodeDecodeError escaping would crash the hook (exit non-2), which lets the edit by."""
    (tmp_path / "pyproject.toml").write_bytes(b"[tool.ruff]\nname = '\xff\xfe'\n")
    said = pycheck_config.refusal(tmp_path)
    said = present(said)
    Having(said).contains("cannot be read")


def test_an_error_that_is_not_a_read_or_parse_failure_is_not_swallowed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only the two expected failures are answered; anything else is a bug and propagates."""
    root = _project(tmp_path, _DECLARED)

    class _NotAParseError(RuntimeError):
        """A bug in the parser, which the module must not mistake for a bad declaration."""

    def _boom(_text: str) -> dict[str, object]:
        raise _NotAParseError

    monkeypatch.setattr(tomllib, "loads", _boom)
    with pytest.raises(_NotAParseError):
        pycheck_config.refusal(root)
