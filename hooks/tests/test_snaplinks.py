# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses that a gate snapshot carries an in-tree link as a regular file and refuses the rest.

W1174. ⚑ NO SYMLINK IS EVER CREATED ON THE FILESYSTEM: the tracked links are written into the
index with `update-index --cacheinfo 120000`, so the operator's no-links ruling holds for the test
too. ⚑ THE REFUSED LINKS ARE THE CONTROLS: a link out of the tree, an absolute one, a dangling one,
a link to a link and a link to a directory must each stay absent, or "carry" has quietly become
"follow".
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from mikemol.expect import Having, That, holds, needed

from mikemol.hooks import runproc, snaplinks, snapshot

if TYPE_CHECKING:
    from pathlib import Path

_LAUNCHER = "#!/bin/sh\necho launcher\n"
_EXECUTABLE = 0o755
_CARRIED = ("bin/alias", "bin/second")
_REFUSED = ("esc", "abs", "dangling", "chain", "dirlink")
_GIT_FATAL = 128
_RAW = b"#!/bin/sh\r\n\xff\xfe\n"


def _git(root: Path, *args: str, stdin: str | None = None) -> str:
    done = runproc.run(["git", "-C", str(root), *args], stdin_text=stdin)
    That(done.returncode).equals(0, done.stderr)
    return done.stdout.strip()


def _link(root: Path, name: str, target: str) -> None:
    """Stage `name` as a tracked symlink to `target` without creating a link on disk."""
    sha = _git(root, "hash-object", "-w", "--stdin", stdin=target)
    _git(root, "update-index", "--add", "--cacheinfo", f"120000,{sha},{name}")


def _repo(tmp_path: Path) -> Path:
    """Build a repository whose index tracks one launcher and links of every kind to it.

    Returns:
        the repository's root.

    """
    root = tmp_path / "repo"
    (root / "bin").mkdir(parents=True)
    _git(root, "init", "-q")
    launcher = root / "bin" / "real"
    launcher.write_text(_LAUNCHER, encoding="utf-8")
    launcher.chmod(_EXECUTABLE)
    _git(root, "add", "-A")
    _link(root, "bin/alias", "real")
    _link(root, "bin/second", "./real")
    _link(root, "esc", "../sibling")
    _link(root, "abs", "/etc/hostname")
    _link(root, "dangling", "nowhere")
    _link(root, "chain", "bin/alias")
    _link(root, "dirlink", "bin")
    return root


def test_links_are_sorted_into_carried_and_refused(tmp_path: Path) -> None:
    """The two links to the launcher are carried; the five that cannot be are refused by name."""
    root = _repo(tmp_path)
    carried, refused = snaplinks.links(root, snapshot.tree_of(root, working=False))
    That(sorted(carried)).equals(sorted(_CARRIED))
    needed(all(link.target == "bin/real" for link in carried.values()))
    That(sorted(refused)).equals(sorted(_REFUSED))


def test_a_snapshot_writes_a_carried_link_as_a_regular_file_with_the_targets_bytes_and_mode(
    tmp_path: Path,
) -> None:
    """Not a link, the launcher's bytes, mode 755; every refused link is absent from the tree."""
    root = _repo(tmp_path)
    tree = snapshot.tree_of(root, working=False)
    with snapshot.Snapshot("repo", tmp_path / "space") as snap:
        snap.materialize(root, tree)
        for name in _CARRIED:
            made = snap.path / name
            needed(made.is_file())
            holds(not made.is_symlink())
            That(made.read_text(encoding="utf-8")).equals(_LAUNCHER)
            That(made.stat().st_mode & 0o777).equals(_EXECUTABLE)
        for name in _REFUSED:
            holds(not (snap.path / name).exists())
            holds(not (snap.path / name).is_symlink())


def test_a_carried_file_that_went_missing_is_restored_on_the_next_materialize(
    tmp_path: Path,
) -> None:
    """The stamp matches but the file is gone: `_lost` must count a carried link as lost."""
    root = _repo(tmp_path)
    tree = snapshot.tree_of(root, working=False)
    with snapshot.Snapshot("repo", tmp_path / "space") as snap:
        snap.materialize(root, tree)
        (snap.path / "bin" / "alias").unlink()
        That(snap.materialize(root, tree)).equals(["bin/alias"])
        needed((snap.path / "bin" / "alias").is_file())


def test_a_link_added_by_a_later_tree_arrives_through_the_incremental_diff(
    tmp_path: Path,
) -> None:
    """Materialize the tree without the link, then the tree with it: the file appears, once."""
    root = _repo(tmp_path)
    _git(root, "update-index", "--force-remove", "bin/second")
    first = snapshot.tree_of(root, working=False)
    _link(root, "bin/second", "real")
    second = snapshot.tree_of(root, working=False)
    with snapshot.Snapshot("repo", tmp_path / "space") as snap:
        snap.materialize(root, first)
        holds(not (snap.path / "bin" / "second").exists())
        Having(snap.materialize(root, second)).contains("bin/second")
        That((snap.path / "bin" / "second").read_text(encoding="utf-8")).equals(_LAUNCHER)


def test_a_failing_git_raises_a_called_process_error_with_its_status_and_streams(
    tmp_path: Path,
) -> None:
    """Outside a repository git exits 128: the error carries that status and the argv."""
    with pytest.raises(runproc.CalledProcessError) as caught:
        snaplinks.entries_of(tmp_path, "HEAD")
    That(caught.value.returncode).equals(_GIT_FATAL)
    Having(str(caught.value)).contains("HEAD")


def test_a_carried_target_that_is_not_text_is_written_byte_for_byte(tmp_path: Path) -> None:
    """A carriage return and bytes that are not UTF-8 reach the carried copy exactly."""
    root = _repo(tmp_path)
    (root / "bin" / "real").write_bytes(_RAW)
    _git(root, "add", "bin/real")
    tree = snapshot.tree_of(root, working=False)
    with snapshot.Snapshot("repo", tmp_path / "space") as snap:
        snap.materialize(root, tree)
        That((snap.path / "bin" / "alias").read_bytes()).equals(_RAW)
