# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `output_bases`: the host's bazel output bases, counted per repo from their markers.

W4601. ⚑ THE FEWEST BASES IS THE POSITIVE CONTROL: one live base for one repo counts one and has no
leftover, so every other count below is the planted base and nothing else. The bases are directories
the test makes under a temporary root, each with a marker naming a workspace path; nothing real is
read. An unreadable path is planted with a mode of zero on a directory the test owns and restored
before the test ends.
"""

from __future__ import annotations

from contextlib import contextmanager
from typing import TYPE_CHECKING

from mikemol.expect import That, instance

from mikemol.hooks import output_bases as ob

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

_TWO = 2
_OWNER_ONLY = 0o700
_OWNER_FILE = 0o600
# The shapes are read from the trailing path, so any root stands for the host's temp directories.
_ROOT = "/srv/ci"


@contextmanager
def _unreadable(path: Path) -> Iterator[None]:
    restore = _OWNER_ONLY if path.is_dir() else _OWNER_FILE
    path.chmod(0)
    try:
        yield
    finally:
        path.chmod(restore)


def _base(root: Path, name: str, workspace: str) -> None:
    path = root / name
    path.mkdir()
    (path / ob.MARKER).write_text(workspace + "\n", encoding="utf-8")


def _live(root: Path, name: str) -> str:
    workspace = root / "ws" / name
    workspace.mkdir(parents=True)
    return str(workspace)


def _bases(root: Path) -> ob.Bases:
    return instance(ob.read(root), ob.Bases)


def test_one_live_base_for_one_repo_counts_one_and_leaves_nothing(tmp_path: Path) -> None:
    """The positive control: a base with a live workspace is listed and is not a leftover."""
    workspace = _live(tmp_path, "mtools")
    _base(tmp_path, "aaa", workspace)
    reading = _bases(tmp_path)
    That(ob.bases_of(reading)).equals([ob.Base("aaa", workspace, ob.Present())])
    That(ob.leftovers(reading)).equals([])


def test_a_base_whose_workspace_is_gone_is_a_leftover(tmp_path: Path) -> None:
    """A marker naming a path that no longer exists is the reclaim's candidate."""
    _base(tmp_path, "bbb", str(tmp_path / "gone" / "tree"))
    That([b.name for b in ob.leftovers(_bases(tmp_path))]).equals(["bbb"])


def test_a_workspace_that_cannot_be_statted_is_unknown_never_gone(tmp_path: Path) -> None:
    """An unreadable parent gives Unknown, so the reclaim never lists it as a leftover."""
    parent = tmp_path / "parent"
    (parent / "tree").mkdir(parents=True)
    _base(tmp_path, "ccc", str(parent / "tree"))
    with _unreadable(parent):
        reading = _bases(tmp_path)
        (base,) = ob.bases_of(reading)
        instance(base.presence, ob.Unknown)
        That(ob.leftovers(reading)).equals([])


def test_a_workspace_that_is_a_file_is_gone(tmp_path: Path) -> None:
    """A marker naming a file is not a workspace: the stat says not a directory."""
    target = tmp_path / "plain"
    target.write_text("x", encoding="utf-8")
    _base(tmp_path, "ddd", str(target))
    That([b.name for b in ob.leftovers(_bases(tmp_path))]).equals(["ddd"])


def test_a_directory_with_no_marker_is_not_a_base(tmp_path: Path) -> None:
    """Bazel's own install directory has no marker and is never listed."""
    (tmp_path / "install").mkdir()
    (tmp_path / "stray.txt").write_text("x", encoding="utf-8")
    That(_bases(tmp_path).found).equals(())


def test_a_marker_that_cannot_be_read_is_counted_not_skipped(tmp_path: Path) -> None:
    """A base whose marker exists but is unreadable is an UnreadableBase in the series."""
    _base(tmp_path, "eee", str(tmp_path))
    marker = tmp_path / "eee" / ob.MARKER
    with _unreadable(marker):
        reading = _bases(tmp_path)
        That([u.name for u in ob.unreadable_of(reading)]).equals(["eee"])
        That(ob.bases_of(reading)).equals([])


def test_an_empty_marker_is_unreadable_not_a_base_of_nothing(tmp_path: Path) -> None:
    """A marker that reads empty names no workspace, so it is counted as unreadable."""
    (tmp_path / "fff").mkdir()
    (tmp_path / "fff" / ob.MARKER).write_text("", encoding="utf-8")
    That([u.name for u in ob.unreadable_of(_bases(tmp_path))]).equals(["fff"])


def test_a_root_that_cannot_be_listed_is_unreadable_not_zero_bases(tmp_path: Path) -> None:
    """An absent root and an unreadable root are faults, so the series never reads them as zero."""
    instance(ob.read(tmp_path / "absent"), ob.Unreadable)
    with _unreadable(tmp_path):
        instance(ob.read(tmp_path), ob.Unreadable)


def test_bases_come_back_in_name_order(tmp_path: Path) -> None:
    """The listing is sorted by directory name, so two readings compare equal."""
    _base(tmp_path, "zzz", str(tmp_path))
    _base(tmp_path, "aaa", str(tmp_path))
    That([b.name for b in ob.bases_of(_bases(tmp_path))]).equals(["aaa", "zzz"])


def test_each_kind_of_tree_names_its_repo() -> None:
    """The repo is read from the path: checkout, worktree, staged, presubmit, gate and scratch."""
    shapes = {
        "/home/u/github/mtools": "mtools",
        "/home/u/github/.nemik-w2524-wt": "nemik",
        "/home/u/github/.linux-sources-gate-wt": "linux-sources",
        "/home/u/.cache/mtools-staged": "mtools",
        f"{_ROOT}/el-openglo-staged": "el-openglo",
        "/home/u/.cache/mikemol/presubmit/mtools/tree": "mtools",
        f"{_ROOT}/mikemol/gate/luthen-observability/tree": "luthen-observability",
        f"{_ROOT}/mikemol/gate-fast/luthen-observability/cut": "luthen-observability",
        "/home/u/mtools-scratch/mtools-W3505": "mtools",
    }
    That({w: ob.owner_of(w) for w in shapes}).equals({w: ob.Repo(r) for w, r in shapes.items()})


def test_a_path_of_no_known_shape_is_unattributed_never_guessed() -> None:
    """A gate-fast cut tree names no repo, and is kept whole rather than given one."""
    path = f"{_ROOT}/gate-fast-nr9zpooz/cut"
    That(ob.owner_of(path)).equals(ob.Unattributed(path))


def test_a_repo_named_question_mark_is_not_the_unattributed_key() -> None:
    """The unattributed key is a variant, so no repo name can collide with it."""
    owners: list[ob.Owner] = [ob.Repo("?"), ob.Unattributed("?")]
    That(len(set(owners))).equals(len(owners))


def test_the_count_per_repo_is_what_the_series_alerts_on(tmp_path: Path) -> None:
    """Two bases of one repo count two; a second repo counts its own."""
    _base(tmp_path, "a", "/home/u/github/mtools")
    _base(tmp_path, "b", f"{_ROOT}/mtools-staged")
    _base(tmp_path, "c", "/home/u/github/nemik")
    counts = ob.per_repo(_bases(tmp_path))
    That(counts[ob.Repo("mtools")]).equals(_TWO)
    That(counts[ob.Repo("nemik")]).equals(1)
