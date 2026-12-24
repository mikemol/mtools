# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""A revision that lacks a file is told apart from a git that cannot be asked (W4091, W3103).

⚑ `text_at` READS BOTH AS NONE, so a bad `--rev` or a directory that is no work tree looked like a
revision that held nothing, and a guard built on it judged the repository against its defaults and
passed. `resolve` raises `AskError` for a revision that does not resolve or a directory that is no
work tree, and the answers asked of the `Commit` it returns are closed: a `Held` kind, and a `Text`
that says whether the file was held, so no answer is a value that is also a missing one.

⚑ `git` IS A HOST TOOL taken from PATH, and each case builds its own repository in `tmp_path` with
the caller's `GIT_*` environment removed, as `test_retired_guard` does.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

import pytest
from mikemol.expect import That, holds
from mikemol.procrun.proc import capture

from mikemol.ratchet import remap

if TYPE_CHECKING:
    from pathlib import Path


@pytest.fixture()
def no_ambient_git(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make every case blind to any git that is running THIS suite."""
    for key in [name for name in os.environ if name.startswith("GIT_")]:
        monkeypatch.delenv(key)


pytestmark = pytest.mark.usefixtures("no_ambient_git")


def _git(root: Path, *args: str) -> None:
    proc = capture(["git", "-C", str(root), *args])
    That(proc.returncode).equals(0, f"git {' '.join(args)} failed: {proc.stderr.strip()}")


def _commit(root: Path, message: str) -> None:
    _git(root, "add", "-A")
    _git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", message)


def _repo(root: Path) -> Path:
    _git(root, "init", "-q")
    (root / "d").mkdir()
    (root / "d" / "f.txt").write_text("held\n", encoding="utf-8")
    _commit(root, "base")
    return root


def test_a_file_the_commit_holds_is_read_and_one_it_lacks_says_so(tmp_path: Path) -> None:
    """The two answers that are not errors: the text, and a clean absence that carries no text."""
    commit = remap.resolve(_repo(tmp_path), "HEAD")
    That(remap.held_text(commit, "d/f.txt")).equals(remap.Text(held=True, body="held\n"))
    That(remap.held_text(commit, "d/missing.txt")).equals(remap.Text(held=False, body=""))


def test_an_empty_file_is_held_and_a_missing_one_is_not(tmp_path: Path) -> None:
    """The text alone cannot tell them apart; `held` does."""
    repo = _repo(tmp_path)
    (repo / "d" / "empty.txt").write_text("", encoding="utf-8")
    _commit(repo, "empty")
    commit = remap.resolve(repo, "HEAD")
    That(remap.held_text(commit, "d/empty.txt")).equals(remap.Text(held=True, body=""))
    That(remap.held_text(commit, "d/gone.txt")).equals(remap.Text(held=False, body=""))


def test_a_directory_is_not_read_as_a_file(tmp_path: Path) -> None:
    """Asked for the text of a path that is a tree there, git's listing is not returned as text."""
    commit = remap.resolve(_repo(tmp_path), "HEAD")
    with pytest.raises(remap.AskError, match="tree"):
        remap.held_text(commit, "d")


def test_a_revision_that_does_not_exist_cannot_be_resolved(tmp_path: Path) -> None:
    """The case `text_at` read as absent: it names the revision and raises."""
    repo = _repo(tmp_path)
    with pytest.raises(remap.AskError, match="no-such-revision"):
        remap.resolve(repo, "no-such-revision")


def test_a_directory_that_is_no_work_tree_cannot_be_resolved(tmp_path: Path) -> None:
    """No repository at all is not 'HEAD held nothing'."""
    with pytest.raises(remap.AskError, match="HEAD"):
        remap.resolve(tmp_path, "HEAD")


def test_a_revision_shaped_like_an_option_is_refused_not_obeyed(tmp_path: Path) -> None:
    """`--output=...` is a revision git cannot resolve, so it raises instead of being an option."""
    repo = _repo(tmp_path)
    with pytest.raises(remap.AskError, match="output"):
        remap.resolve(repo, "--output=/dev/null")
    holds(not (repo / "dev").exists())


def test_the_kind_of_a_path_is_tree_blob_or_absent(tmp_path: Path) -> None:
    """A directory reads as a tree, a file as a blob, and a path the commit lacks as ABSENT."""
    commit = remap.resolve(_repo(tmp_path), "HEAD")
    That(remap.held_kind(commit, "d")).is_same(remap.Held.TREE)
    That(remap.held_kind(commit, "d/f.txt")).is_same(remap.Held.BLOB)
    That(remap.held_kind(commit, "e")).is_same(remap.Held.ABSENT)


def test_a_path_that_is_neither_file_nor_directory_cannot_be_asked(tmp_path: Path) -> None:
    """A gitlink at the path reads as a commit object; it is refused rather than called a file."""
    repo = _repo(tmp_path)
    head = capture(["git", "-C", str(repo), "rev-parse", "HEAD"]).stdout.strip()
    _git(repo, "update-index", "--add", "--cacheinfo", f"160000,{head},sub")
    _git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "gitlink")
    commit = remap.resolve(repo, "HEAD")
    with pytest.raises(remap.AskError, match="neither a file nor a directory"):
        remap.held_kind(commit, "sub")


def test_a_commit_stays_the_commit_it_was_resolved_to_when_head_moves(tmp_path: Path) -> None:
    """Both questions of one `Commit` come from one commit, though HEAD moved after it was made."""
    repo = _repo(tmp_path)
    commit = remap.resolve(repo, "HEAD")
    (repo / "d" / "f.txt").write_text("moved\n", encoding="utf-8")
    (repo / "e").mkdir()
    (repo / "e" / "g.txt").write_text("new\n", encoding="utf-8")
    _commit(repo, "moves HEAD")
    That(remap.resolve(repo, "HEAD")).not_equals(commit)
    That(remap.held_text(commit, "d/f.txt")).equals(remap.Text(held=True, body="held\n"))
    That(remap.held_kind(commit, "e")).is_same(remap.Held.ABSENT)
