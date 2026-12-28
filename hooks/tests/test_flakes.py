# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""A pass on a tree that was refused before is a flake, read from a kept record (W2007).

⚑ THE CONTROLS ARE THE WAYS A RECORD CAN LIE: a tree never refused passes quietly, a DIFFERENT
tree's earlier refusal is not this tree's, a first refusal is not itself a flake, and a log that
cannot be read or written changes no verdict.
"""

from pathlib import Path

from mikemol.expect import That, needed

from mikemol.hooks import flakes

_TREE = "a" * 40
_OTHER = "b" * 40


def test_a_pass_on_a_tree_refused_before_returns_the_checks_that_refused_it(tmp_path: Path) -> None:
    """The refusal is kept, the pass is judged against it, and a flake line is written."""
    That(flakes.record(tmp_path, _TREE, flakes.REFUSED, ["the hermetic suite: //x:t"])).is_same(
        None
    )
    got = flakes.record(tmp_path, _TREE, flakes.PASSED, [])
    That(got).equals(["the hermetic suite: //x:t"])
    kept = (tmp_path / "mtools" / flakes.LOG_NAME).read_text(encoding="utf-8").splitlines()
    needed([line for line in kept if '"flake"' in line])


def test_recorded_lists_each_flaked_tree_once_with_the_checks_that_refused_it(
    tmp_path: Path,
) -> None:
    """W2008: two flakes of one tree are one entry; a refused-only tree is not in the list."""
    for _ in range(2):
        flakes.record(tmp_path, _TREE, flakes.REFUSED, ["first check"])
        flakes.record(tmp_path, _TREE, flakes.PASSED, [])
    flakes.record(tmp_path, _OTHER, flakes.REFUSED, ["never passed"])
    That(flakes.recorded(tmp_path)).equals([(_TREE, ["first check"])])
    That(flakes.recorded(tmp_path / "absent")).equals([])


def test_a_tree_never_refused_and_another_trees_refusal_are_not_flakes(tmp_path: Path) -> None:
    """A clean pass, and a pass beside a refusal of a different tree, both say nothing."""
    That(flakes.record(tmp_path, _TREE, flakes.PASSED, [])).is_same(None)
    flakes.record(tmp_path, _OTHER, flakes.REFUSED, ["x"])
    That(flakes.record(tmp_path, _TREE, flakes.PASSED, [])).is_same(None)


def test_a_refusal_alone_is_not_a_flake_and_a_second_pass_still_is(tmp_path: Path) -> None:
    """Refused twice is no flake; once it passes, each later pass of that tree is one too."""
    That(flakes.record(tmp_path, _TREE, flakes.REFUSED, ["x"])).is_same(None)
    That(flakes.record(tmp_path, _TREE, flakes.REFUSED, ["y"])).is_same(None)
    That(flakes.earlier_refusal(tmp_path, _TREE)).equals(["x"])
    That(flakes.record(tmp_path, _TREE, flakes.PASSED, [])).equals(["x"])


def test_a_torn_line_and_an_unwritable_directory_change_no_verdict(tmp_path: Path) -> None:
    """A foreign line in the log is skipped; a directory that cannot hold the log raises nothing."""
    flakes.record(tmp_path, _TREE, flakes.REFUSED, ["x"])
    log = tmp_path / "mtools" / flakes.LOG_NAME
    log.write_text("not json\n" + log.read_text(encoding="utf-8"), encoding="utf-8")
    That(flakes.earlier_refusal(tmp_path, _TREE)).equals(["x"])
    blocked = tmp_path / "file"
    blocked.write_text("a file, not a directory", encoding="utf-8")
    That(flakes.record(blocked, _TREE, flakes.PASSED, [])).is_same(None)
