# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The trees a repository's pycheck ratchet judges only grow: dropping one is refused (W4091).

⚑ A TREE IS LOST ONLY IF HEAD JUDGED IT, THE STAGED TREE STILL HOLDS IT AND THE STAGED LIST NO
LONGER COVERS IT. What HEAD judged is its effective list (the declared trees, or the default four
when it declares none) cut to the trees its own tree holds as directories, because a tree that is
not there judged nothing: a repository with only src/ and tests/ must be able to declare exactly
those two, and one that deletes a directory in the same stage may drop it from the list, since the
code went with it. A listed parent covers a tree under it, by path part. Adding a tree is not
refused here; it raises the count, and the rebaseline guard owns that.

⚑ A GIT THAT CANNOT BE ASKED IS NOT A REVISION THAT HOLDS NOTHING: a revision that does not exist
and a path that is no work tree are CANNOT-CENSUS, never judged against the default four.

⚑ `git` IS A HOST TOOL taken from PATH, and each case builds its own repository in `tmp_path` with
the caller's `GIT_*` environment removed, as `test_retired_guard` does.
"""

from __future__ import annotations

import json
import os
import shutil
from typing import TYPE_CHECKING

import pytest
from mikemol.procrun.proc import capture

from mikemol.ratchet import cli, declaration, treesguard

if TYPE_CHECKING:
    from pathlib import Path

CLEAN = 0
REFUSED = 1
UNREADABLE = 2

_DEFAULT = list(declaration.DEFAULT_TREES)
_FOUR = declaration.DEFAULTED


@pytest.fixture()
def no_ambient_git(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make every case blind to any git that is running THIS suite."""
    for key in [name for name in os.environ if name.startswith("GIT_")]:
        monkeypatch.delenv(key)


pytestmark = pytest.mark.usefixtures("no_ambient_git")


def _git(root: Path, *args: str) -> None:
    proc = capture(["git", "-C", str(root), *args])
    assert proc.returncode == 0, f"git {' '.join(args)} failed: {proc.stderr.strip()}"


def _declare(root: Path, trees: list[str] | None) -> None:
    body: dict[str, object] = {"ratchets": []}
    if trees is not None:
        body["pycheck"] = {"trees": trees}
    (root / declaration.NAME).write_text(json.dumps(body), encoding="utf-8")


def _commit(root: Path) -> None:
    _git(root, "add", "-A")
    _git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "base")


def _dirs(root: Path, names: list[str]) -> None:
    for name in names:
        (root / name).mkdir(parents=True, exist_ok=True)
        (root / name / "x.py").write_text("x = 1\n", encoding="utf-8")


def _held(root: Path, trees: list[str] | None, dirs: list[str]) -> Path:
    _git(root, "init", "-q")
    _dirs(root, dirs)
    _declare(root, trees)
    _commit(root)
    return root


def test_a_kept_or_grown_list_is_clean(tmp_path: Path) -> None:
    """The positive control: the same list, a reordering and the list plus one all pass."""
    repo = _held(tmp_path, ["src", "tests"], ["src", "tests", "docs"])
    assert cli.main(["trees", str(repo)]) == CLEAN
    _declare(repo, ["tests", "src"])
    assert cli.main(["trees", str(repo)]) == CLEAN
    _declare(repo, ["src", "tests", "docs"])
    assert cli.main(["trees", str(repo)]) == CLEAN


def test_a_dropped_tree_that_still_exists_is_refused_and_named(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Dropping one of HEAD's trees, directory kept, refuses; the line names it, not a kept one."""
    repo = _held(tmp_path, ["src", "tests", "docs"], ["src", "tests", "docs"])
    _declare(repo, ["src", "tests"])
    assert cli.main(["trees", str(repo)]) == REFUSED
    out = capsys.readouterr().out
    assert "docs" in out
    assert "src" not in out


def test_a_repository_without_checks_or_tools_may_declare_exactly_what_it_has(
    tmp_path: Path,
) -> None:
    """The deadlock the first cut had: the default four are held only where they exist at HEAD."""
    repo = _held(tmp_path, None, ["src", "tests"])
    _declare(repo, ["src", "tests"])
    assert cli.main(["trees", str(repo)]) == CLEAN


def test_a_default_tree_that_exists_is_still_held_when_nothing_was_declared(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The control for the case above: with `tools` present, leaving it out is a loss."""
    repo = _held(tmp_path, None, ["src", "tests", "tools"])
    _declare(repo, ["src", "tests"])
    assert cli.main(["trees", str(repo)]) == REFUSED
    assert "tools" in capsys.readouterr().out
    _declare(repo, ["src", "tests", "tools"])
    assert cli.main(["trees", str(repo)]) == CLEAN


def test_a_revision_with_no_declaration_file_held_the_default_four_that_existed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Adding the first declaration may not narrow what the file-less revision was judged on."""
    _git(tmp_path, "init", "-q")
    _dirs(tmp_path, ["src", "tests", "tools"])
    _commit(tmp_path)
    _declare(tmp_path, ["src", "tests"])
    assert cli.main(["trees", str(tmp_path)]) == REFUSED
    assert "tools" in capsys.readouterr().out
    _declare(tmp_path, ["src", "tests", "tools"])
    assert cli.main(["trees", str(tmp_path)]) == CLEAN


def test_a_declared_tree_whose_directory_goes_in_the_same_stage_may_leave_the_list(
    tmp_path: Path,
) -> None:
    """The code went with it, so there is no hidden debt; with the directory kept it refuses."""
    repo = _held(tmp_path, ["src", "docs"], ["src", "docs"])
    _declare(repo, ["src"])
    assert cli.main(["trees", str(repo)]) == REFUSED
    shutil.rmtree(repo / "docs")
    assert cli.main(["trees", str(repo)]) == CLEAN


def test_a_tree_that_was_not_at_head_was_not_judged(tmp_path: Path) -> None:
    """A directory created in the stage, listed at HEAD and dropped, never had findings counted."""
    repo = _held(tmp_path, ["src", "docs"], ["src"])
    _dirs(repo, ["docs"])
    _declare(repo, ["src"])
    assert cli.main(["trees", str(repo)]) == CLEAN


def test_a_removed_declaration_falls_back_to_the_default_four_that_exist(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Deleting the file drops a custom tree HEAD held, and the defaults it held stay covered."""
    repo = _held(tmp_path, ["src", "docs"], ["src", "docs", "tests"])
    (repo / declaration.NAME).unlink()
    assert cli.main(["trees", str(repo)]) == REFUSED
    out = capsys.readouterr().out
    assert "docs" in out
    assert "src" not in out
    _declare(repo, ["src", "tests", "checks", "tools", "docs"])
    assert cli.main(["trees", str(repo)]) == CLEAN


def test_an_unreadable_working_file_is_not_a_clean_pass(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A staged declaration that is not JSON is CANNOT-READ, never the default four."""
    repo = _held(tmp_path, ["src"], ["src"])
    (repo / declaration.NAME).write_text("{nope", encoding="utf-8")
    assert cli.main(["trees", str(repo)]) == UNREADABLE
    assert "cannot be read" in capsys.readouterr().err


def test_a_malformed_staged_list_is_not_a_clean_pass(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """An empty staged list is the reader's refusal, not a loss and not a pass."""
    repo = _held(tmp_path, ["src"], ["src"])
    _declare(repo, [])
    assert cli.main(["trees", str(repo)]) == UNREADABLE
    assert "empty" in capsys.readouterr().err


def test_a_head_declaration_that_is_not_json_is_not_read_as_the_default_four(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """HEAD's own copy broken is CANNOT-READ too: the defaults would let a narrowing pass."""
    _git(tmp_path, "init", "-q")
    _dirs(tmp_path, ["src"])
    (tmp_path / declaration.NAME).write_text("{nope", encoding="utf-8")
    _commit(tmp_path)
    _declare(tmp_path, ["src"])
    assert cli.main(["trees", str(tmp_path)]) == UNREADABLE
    assert "cannot be read" in capsys.readouterr().err


def test_the_revision_is_the_one_named(tmp_path: Path) -> None:
    """`--rev` compares against that revision, not HEAD."""
    repo = _held(tmp_path, ["src", "docs"], ["src", "docs"])
    _declare(repo, ["src"])
    _commit(repo)
    assert cli.main(["trees", str(repo)]) == CLEAN
    assert cli.main(["trees", str(repo), "--rev", "HEAD~1"]) == REFUSED


def test_a_revision_that_does_not_exist_is_not_read_as_the_default_four(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A bad `--rev` once read as 'HEAD held nothing' and was judged against the defaults."""
    repo = _held(tmp_path, ["src"], ["src"])
    assert cli.main(["trees", str(repo), "--rev", "no-such-revision"]) == UNREADABLE
    assert "no-such-revision" in capsys.readouterr().err
    assert cli.main(["trees", str(repo), "--rev=--output=/dev/null"]) == UNREADABLE


def test_a_path_that_is_no_work_tree_is_not_read_as_the_default_four(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Git cannot be asked about a directory that is no repository: CANNOT-CENSUS, never clean."""
    _dirs(tmp_path, ["src"])
    _declare(tmp_path, ["src"])
    assert cli.main(["trees", str(tmp_path)]) == UNREADABLE
    assert "git" in capsys.readouterr().err


def test_nothing_lost_when_the_lists_are_equal() -> None:
    """The unit control: the same list over the same trees loses nothing."""
    listed = declaration.Trees(("src", "tests"), declared=True)
    assert treesguard.lost_trees(listed, listed, {"src", "tests"}, {"src", "tests"}) == []


def test_default_four_not_all_present_do_not_bind_the_staged_list() -> None:
    """HEAD's four, cut to the two that exist, are covered by a list of those two."""
    staged = declaration.Trees(("src", "tests"), declared=True)
    assert treesguard.lost_trees(_FOUR, staged, {"src", "tests"}, {"src", "tests"}) == []
    assert treesguard.lost_trees(_FOUR, staged, {"src", "tests", "tools"}, {"tools"}) != []


def test_a_lost_tree_is_named_in_the_order_head_listed_them() -> None:
    """One line per dropped tree, the order HEAD held, each naming the path."""
    before = declaration.Trees(("qq1", "qq2", "qq3", "qq4"), declared=True)
    after = declaration.Trees(("qq3", "qq1"), declared=True)
    here = {"qq1", "qq2", "qq3", "qq4"}
    lost = treesguard.lost_trees(before, after, here, here)
    assert [("qq2" in line, "qq4" in line) for line in lost] == [(True, False), (False, True)]


def test_a_tree_gone_from_the_stage_or_new_in_it_is_not_lost() -> None:
    """Both halves of 'judged and still held' are needed: either one missing means no loss."""
    before = declaration.Trees(("src", "docs"), declared=True)
    after = declaration.Trees(("src",), declared=True)
    assert treesguard.lost_trees(before, after, {"src", "docs"}, {"src"}) == []
    assert treesguard.lost_trees(before, after, {"src"}, {"src", "docs"}) == []
    assert treesguard.lost_trees(before, after, {"src", "docs"}, {"src", "docs"}) != []


def test_a_listed_parent_still_holds_the_tree_it_replaced() -> None:
    """`src` in place of `src/a` judges more, so nothing is lost; the reverse loses the wider."""
    narrow = declaration.Trees(("src/a", "tests"), declared=True)
    wide = declaration.Trees(("src", "tests"), declared=True)
    here = {"src/a", "src", "tests"}
    assert treesguard.lost_trees(narrow, wide, here, here) == []
    assert treesguard.lost_trees(wide, narrow, here, here) != []


def test_a_tree_sharing_only_a_name_prefix_does_not_hold_it() -> None:
    """`src2` does not hold `src`: containment is by path part, not by string prefix."""
    one = declaration.Trees(("src",), declared=True)
    other = declaration.Trees(("src2",), declared=True)
    here = {"src", "src2"}
    assert treesguard.lost_trees(one, other, here, here) != []
    inner = declaration.Trees(("src/inner",), declared=True)
    short = declaration.Trees(("src/inn",), declared=True)
    assert treesguard.lost_trees(inner, short, {"src/inner"}, {"src/inner"}) != []
