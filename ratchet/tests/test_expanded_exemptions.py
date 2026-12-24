# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The expanded exemption count is published as its own row, from git's tracked files (W2481)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from mikemol.expect import Having, That
from mikemol.procrun.proc import capture

from mikemol.ratchet import cli, fleetcensus

if TYPE_CHECKING:
    from pathlib import Path

_GLOB = '[tool.ruff.lint.per-file-ignores]\n"tests/*.py" = ["assert", "S101"]\n'
_TRACKED = ["tests/a.py", "tests/b.py", "tests/c.py", "src/a.py"]
_PLAIN_VALUE = 2
_EXPANDED_VALUE = 6
_SUBDIR_VALUE = 4


def _put(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _lines(repo: Path, tracked: list[str]) -> list[str]:
    rows = fleetcensus.exemption_rows(repo, tracked)
    return [row.line() for row in rows if row.kind in {"exemption", fleetcensus.EXPANDED}]


def test_a_glob_counts_once_in_the_exemption_row_and_per_tracked_file_in_the_expanded_row(
    tmp_path: Path,
) -> None:
    """Two rules on one glob are 2 plain; the glob matching three tracked files is 6 expanded."""
    _put(tmp_path / "alpha" / "pyproject.toml", _GLOB)
    That(_lines(tmp_path / "alpha", _TRACKED)).equals(
        [
            f"alpha pyproject.toml exemption value={_PLAIN_VALUE} floor=0",
            f"alpha pyproject.toml exemption-expanded value={_EXPANDED_VALUE} floor=0",
        ]
    )


def test_a_listing_with_no_file_the_glob_matches_still_has_an_expanded_row_at_the_plain_count(
    tmp_path: Path,
) -> None:
    """The listing is known and empty: the expanded row is there, a glob counting as its rules."""
    _put(tmp_path / "alpha" / "pyproject.toml", _GLOB)
    That(_lines(tmp_path / "alpha", [])).equals(
        [
            f"alpha pyproject.toml exemption value={_PLAIN_VALUE} floor=0",
            f"alpha pyproject.toml exemption-expanded value={_PLAIN_VALUE} floor=0",
        ]
    )


def test_a_census_asks_its_lister_for_each_repositorys_files(tmp_path: Path) -> None:
    """The lister is the seam: the files it returns are the ones the expanded row counts."""
    _put(tmp_path / "alpha" / "pyproject.toml", _GLOB)
    rows = fleetcensus.census(tmp_path, lister=lambda _repo: _TRACKED)
    That([row.value for row in rows if row.kind == fleetcensus.EXPANDED]).equals([_EXPANDED_VALUE])


def test_the_census_command_hands_its_lister_the_repository_it_was_given(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`--repo` censuses one repository with the files its lister names, not the index's."""
    _put(tmp_path / "alpha" / "pyproject.toml", _GLOB)
    argv = ["--repo", str(tmp_path / "alpha")]
    That(cli.census_main(argv, lister=lambda _repo: _TRACKED)).equals(0)
    shown = capsys.readouterr().out
    Having(shown).contains(
        f"alpha pyproject.toml exemption-expanded value={_EXPANDED_VALUE} floor=0"
    )
    That(cli.census_main(["--repo", str(tmp_path / "alpha")], lister=lambda _repo: [])).equals(0)
    Having(capsys.readouterr().out).contains(f"exemption-expanded value={_PLAIN_VALUE} floor=0")


def test_a_pyproject_in_a_subdirectory_matches_the_tracked_files_under_its_own_directory(
    tmp_path: Path,
) -> None:
    """`sub/pyproject.toml`'s `tests/*.py` matches `sub/tests/*.py` only, not `other/tests/x.py`."""
    _put(tmp_path / "alpha" / "sub" / "pyproject.toml", _GLOB)
    tracked = ["sub/tests/a.py", "sub/tests/b.py", "other/tests/x.py", "tests/y.py"]
    That(_lines(tmp_path / "alpha", tracked)).equals(
        [
            f"alpha sub/pyproject.toml exemption value={_PLAIN_VALUE} floor=0",
            f"alpha sub/pyproject.toml exemption-expanded value={_SUBDIR_VALUE} floor=0",
        ]
    )


def _commit(repo: Path, message: str) -> None:
    capture(
        [
            "git",
            "-c",
            "user.name=t",
            "-c",
            "user.email=t@example.invalid",
            "commit",
            "-q",
            "-m",
            message,
        ],
        cwd=repo,
    )


def test_the_tracked_files_are_what_git_lists_and_a_non_checkout_is_an_error(
    tmp_path: Path,
) -> None:
    """A real repository lists its staged files, relative; a plain directory raises, never None."""
    repo = tmp_path / "alpha"
    _put(repo / "tests" / "a.py", "x = 1\n")
    _put(repo / "pyproject.toml", _GLOB)
    with pytest.raises(fleetcensus.ListingError):
        fleetcensus.listing_of_index(repo)
    capture(["git", "init", "-q", "."], cwd=repo)
    capture(["git", "add", "--", "tests/a.py", "pyproject.toml"], cwd=repo)
    That(fleetcensus.listing_of_index(repo)).equals(["pyproject.toml", "tests/a.py"])


def test_a_revision_is_listed_from_its_tree_and_not_from_the_index_or_the_working_tree(
    tmp_path: Path,
) -> None:
    """`rev` reads git objects: a file added after that commit is not in the revision's listing."""
    repo = tmp_path / "alpha"
    _put(repo / "tests" / "a.py", "x = 1\n")
    capture(["git", "init", "-q", "."], cwd=repo)
    capture(["git", "add", "--", "tests/a.py"], cwd=repo)
    _commit(repo, "one")
    _put(repo / "tests" / "b.py", "x = 2\n")
    capture(["git", "add", "--", "tests/b.py"], cwd=repo)
    That(fleetcensus.listing_at(repo, "HEAD")).equals(["tests/a.py"])
    That(fleetcensus.listing_of_index(repo)).equals(["tests/a.py", "tests/b.py"])


def test_an_unknown_revision_is_an_error_that_says_what_git_said(tmp_path: Path) -> None:
    """A revision git cannot resolve raises, naming the exit, rather than listing nothing."""
    repo = tmp_path / "alpha"
    _put(repo / "tests" / "a.py", "x = 1\n")
    capture(["git", "init", "-q", "."], cwd=repo)
    with pytest.raises(fleetcensus.ListingError, match=r"ls-tree failed .* \(exit \d+\)"):
        fleetcensus.listing_at(repo, "no-such-rev")


def test_an_empty_revision_is_an_error_and_never_the_index(tmp_path: Path) -> None:
    """The revision is required: an empty one does not fall back to listing the index."""
    repo = tmp_path / "alpha"
    _put(repo / "tests" / "a.py", "x = 1\n")
    capture(["git", "init", "-q", "."], cwd=repo)
    capture(["git", "add", "--", "tests/a.py"], cwd=repo)
    That(fleetcensus.listing_of_index(repo)).equals(["tests/a.py"])
    with pytest.raises(fleetcensus.ListingError, match=r"ls-tree failed"):
        fleetcensus.listing_at(repo, "")


def test_a_listing_file_is_read_back_and_a_missing_one_is_an_error(tmp_path: Path) -> None:
    """The file a caller writes from `git ls-tree -z` is split on NUL; absent, it raises."""
    listing = tmp_path / "files.z"
    listing.write_text("tests/a.py\0src/b.py\0", encoding="utf-8")
    That(fleetcensus.read_listing(listing)).equals(["tests/a.py", "src/b.py"])
    with pytest.raises(fleetcensus.ListingError, match="cannot read the listing"):
        fleetcensus.read_listing(tmp_path / "absent.z")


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
    That(pairs).equals([("exemption", None), (fleetcensus.EXPANDED, None)])
