# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The expanded exemption count is published as its own row, from git's tracked files (W2481)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from mikemol.procrun.proc import capture

from mikemol.ratchet import fleetcensus

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

_GLOB = '[tool.ruff.lint.per-file-ignores]\n"tests/*.py" = ["assert", "S101"]\n'
_TRACKED = ["tests/a.py", "tests/b.py", "tests/c.py", "src/a.py"]
_PLAIN_VALUE = 2
_EXPANDED_VALUE = 6
_SUBDIR_VALUE = 4


def _put(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _lines(repo: Path, tracked: list[str] | None) -> list[str]:
    rows = fleetcensus.exemption_rows(repo, tracked)
    return [row.line() for row in rows if row.kind in {"exemption", fleetcensus.EXPANDED}]


def test_a_glob_counts_once_in_the_exemption_row_and_per_tracked_file_in_the_expanded_row(
    tmp_path: Path,
) -> None:
    """Two rules on one glob are 2 plain; the glob matching three tracked files is 6 expanded."""
    _put(tmp_path / "alpha" / "pyproject.toml", _GLOB)
    assert _lines(tmp_path / "alpha", _TRACKED) == [
        f"alpha pyproject.toml exemption value={_PLAIN_VALUE} floor=0",
        f"alpha pyproject.toml exemption-expanded value={_EXPANDED_VALUE} floor=0",
    ]


def test_without_the_tracked_files_there_is_no_expanded_row_and_never_a_zero_one(
    tmp_path: Path,
) -> None:
    """Git could not list the repository: the plain row stays, the expanded one is left out."""
    _put(tmp_path / "alpha" / "pyproject.toml", _GLOB)
    assert _lines(tmp_path / "alpha", None) == [
        f"alpha pyproject.toml exemption value={_PLAIN_VALUE} floor=0"
    ]


def test_a_pyproject_in_a_subdirectory_matches_the_tracked_files_under_its_own_directory(
    tmp_path: Path,
) -> None:
    """`sub/pyproject.toml`'s `tests/*.py` matches `sub/tests/*.py` only, not `other/tests/x.py`."""
    _put(tmp_path / "alpha" / "sub" / "pyproject.toml", _GLOB)
    tracked = ["sub/tests/a.py", "sub/tests/b.py", "other/tests/x.py", "tests/y.py"]
    assert _lines(tmp_path / "alpha", tracked) == [
        f"alpha sub/pyproject.toml exemption value={_PLAIN_VALUE} floor=0",
        f"alpha sub/pyproject.toml exemption-expanded value={_SUBDIR_VALUE} floor=0",
    ]


def test_the_tracked_files_are_what_git_lists_and_a_non_checkout_gives_none(
    tmp_path: Path,
) -> None:
    """A real repository lists its staged files, relative; a plain directory is None."""
    repo = tmp_path / "alpha"
    _put(repo / "tests" / "a.py", "x = 1\n")
    _put(repo / "pyproject.toml", _GLOB)
    assert fleetcensus.tracked_files(repo) is None
    capture(["git", "init", "-q", "."], cwd=repo)
    capture(["git", "add", "--", "tests/a.py", "pyproject.toml"], cwd=repo)
    assert fleetcensus.tracked_files(repo) == ["pyproject.toml", "tests/a.py"]


def _reads_as_linked(path: Path) -> bool:
    return path.name == "pyproject.toml"


def test_an_unreadable_pyproject_is_unread_in_the_expanded_row_too(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A pyproject read as linked has no text: both rows are UNREAD, never a zero expanded count."""
    _put(tmp_path / "alpha" / "pyproject.toml", _GLOB)
    monkeypatch.setattr("pathlib.Path.is_symlink", _reads_as_linked)
    rows = fleetcensus.exemption_rows(tmp_path / "alpha", _TRACKED)
    pairs = [
        (row.kind, row.value) for row in rows if row.kind in {"exemption", fleetcensus.EXPANDED}
    ]
    assert pairs == [("exemption", None), (fleetcensus.EXPANDED, None)]
