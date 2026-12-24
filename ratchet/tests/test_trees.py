# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""A repository declares the trees its pycheck ratchet judges, beside its ratchets (W3103, W4090).

    <repo>/ratchets.json:   {"ratchets": [...], "pycheck": {"trees": ["src", "tests"]}}

⚑ THE CONTROLS: a list is read in the order it is written; no file, no `pycheck` key and no `trees`
key are all the default four marked as not declared; and a block that is not an object,
a list that is not a list, an empty list, a tree that is not a repository-relative path, a tree
named twice and a tree inside another are each a refusal, because each would judge less than it
names. Two trees that merely share a name prefix are not overlapping.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from mikemol.expect import That

from mikemol.ratchet import declaration

if TYPE_CHECKING:
    from pathlib import Path


def _declare(repo: Path, pycheck: object) -> None:
    body: dict[str, object] = {"ratchets": [], "pycheck": pycheck}
    (repo / declaration.NAME).write_text(json.dumps(body), encoding="utf-8")


def _trees(listed: object) -> dict[str, object]:
    return {"trees": listed}


def test_the_default_trees_are_the_four_pycheck_always_judged() -> None:
    """The fallback a repository without a declaration holds, in the order pycheck names them."""
    That(declaration.DEFAULT_TREES).equals(("src", "tests", "checks", "tools"))


def test_a_declared_list_is_read_in_the_order_it_is_written(tmp_path: Path) -> None:
    """The file and the text readers return the same list, not a sorted one."""
    _declare(tmp_path, _trees(["tools", "src", "tests/unit"]))
    text = (tmp_path / declaration.NAME).read_text(encoding="utf-8")
    want = declaration.Trees(("tools", "src", "tests/unit"), declared=True)
    That(declaration.read_trees(tmp_path)).equals(want)
    That(declaration.trees_in(text)).equals(want)


def test_trees_that_only_share_a_name_prefix_do_not_overlap(tmp_path: Path) -> None:
    """`src` and `src2` and `srcs/x` are three different trees; overlap is by path part."""
    _declare(tmp_path, _trees(["src", "src2", "srcs/x"]))
    want = declaration.Trees(("src", "src2", "srcs/x"), declared=True)
    That(declaration.read_trees(tmp_path)).equals(want)


def test_nothing_declared_is_the_default_four_marked_as_defaulted(tmp_path: Path) -> None:
    """No file, no `pycheck` key and a block without `trees` all read as the four, not declared.

    The flag is what lets a consumer tell a listed tree that must exist from a default that is
    kept only where it does.
    """
    fallback = declaration.Trees(declaration.DEFAULT_TREES, declared=False)
    That(declaration.read_trees(tmp_path)).equals(fallback)
    (tmp_path / declaration.NAME).write_text('{"ratchets": []}', encoding="utf-8")
    That(declaration.read_trees(tmp_path)).equals(fallback)
    _declare(tmp_path, {})
    That(declaration.read_trees(tmp_path)).equals(fallback)
    That(declaration.trees_in('{"ratchets": []}')).equals(fallback)
    That(declaration.trees_in('{"ratchets": [], "pycheck": {}}')).equals(fallback)


def test_a_declared_list_equal_to_the_default_four_is_still_declared() -> None:
    """Listing the four is a declaration: each must then exist, which defaulting never asks."""
    body: dict[str, object] = {"ratchets": [], "pycheck": _trees(list(declaration.DEFAULT_TREES))}
    text = json.dumps(body)
    That(declaration.trees_in(text)).equals(
        declaration.Trees(declaration.DEFAULT_TREES, declared=True)
    )


@pytest.mark.parametrize("block", [[], "src", 3, ["src"]])
def test_a_pycheck_block_that_is_not_an_object_is_a_refusal(tmp_path: Path, block: object) -> None:
    """A list, a string or a number where the block belongs is not read as none declared."""
    _declare(tmp_path, block)
    with pytest.raises(declaration.DeclarationError, match="pycheck"):
        declaration.read_trees(tmp_path)


@pytest.mark.parametrize("listed", ["src", {"src": 1}, 3, False])
def test_a_trees_value_that_is_not_a_list_is_a_refusal(tmp_path: Path, listed: object) -> None:
    """A bare string would read as its characters, so it is refused, not iterated."""
    _declare(tmp_path, _trees(listed))
    with pytest.raises(declaration.DeclarationError, match="not a list"):
        declaration.read_trees(tmp_path)


def test_an_empty_list_is_a_refusal_because_it_would_judge_nothing(tmp_path: Path) -> None:
    """An empty list is not a way to say none; it is the way a ratchet goes quiet."""
    _declare(tmp_path, _trees([]))
    with pytest.raises(declaration.DeclarationError, match="empty"):
        declaration.read_trees(tmp_path)


@pytest.mark.parametrize(
    "bad",
    [1, None, "", "/etc", "../x", "src/../tests", ".", "./", ["src"], {"a": 1}],
)
def test_a_tree_that_is_not_a_relative_path_is_a_refusal(tmp_path: Path, bad: object) -> None:
    """A number, an empty string, an absolute path, a climb and the root itself are refused."""
    _declare(tmp_path, _trees(["src", bad]))
    with pytest.raises(declaration.DeclarationError, match=r"pycheck\.trees 2"):
        declaration.read_trees(tmp_path)


@pytest.mark.parametrize("twice", [["src", "src"], ["src", "src/"], ["src", "./src"]])
def test_a_tree_named_twice_is_a_refusal_however_it_is_spelled(
    tmp_path: Path, twice: list[str]
) -> None:
    """The same path spelled two ways is still one tree, and the second spelling is named."""
    _declare(tmp_path, _trees(twice))
    with pytest.raises(declaration.DeclarationError, match="twice"):
        declaration.read_trees(tmp_path)


@pytest.mark.parametrize("nested", [["src", "src/inner"], ["src/inner", "src"]])
def test_a_tree_inside_another_is_a_refusal_in_either_order(
    tmp_path: Path, nested: list[str]
) -> None:
    """Judging a tree and its child counts the child's findings twice, whichever comes first."""
    _declare(tmp_path, _trees(nested))
    with pytest.raises(declaration.DeclarationError, match="under or over"):
        declaration.read_trees(tmp_path)


def test_the_refusal_names_the_tree_that_clashed(tmp_path: Path) -> None:
    """A reader told only that something overlaps cannot find it among eleven trees."""
    _declare(tmp_path, _trees(["a", "b", "c/d", "c"]))
    with pytest.raises(declaration.DeclarationError, match="names c under or over c/d"):
        declaration.read_trees(tmp_path)


def test_text_that_is_not_a_declaration_is_a_refusal_not_none() -> None:
    """HEAD's text that is not JSON, or not an object, is never read as no trees."""
    with pytest.raises(declaration.DeclarationError, match="JSON"):
        declaration.trees_in("not json")
    with pytest.raises(declaration.DeclarationError, match="ratchets"):
        declaration.trees_in("[]")


def test_a_file_that_is_not_a_declaration_is_a_refusal_not_none(tmp_path: Path) -> None:
    """The file reader refuses what the census refuses, so the two cannot disagree."""
    (tmp_path / declaration.NAME).write_text("not json", encoding="utf-8")
    with pytest.raises(declaration.DeclarationError, match="JSON"):
        declaration.read_trees(tmp_path)


def test_the_trees_do_not_change_what_the_census_reads_as_ratchets(tmp_path: Path) -> None:
    """The ratchet list is read as before with the block beside it, valid or not."""
    body = {"ratchets": [{"path": "a.txt", "kind": "baseline"}], "pycheck": {"trees": ["src"]}}
    (tmp_path / declaration.NAME).write_text(json.dumps(body), encoding="utf-8")
    That(declaration.read(tmp_path)).equals([declaration.Declared("a.txt", "baseline")])
    body["pycheck"] = {"trees": []}
    (tmp_path / declaration.NAME).write_text(json.dumps(body), encoding="utf-8")
    That(declaration.read(tmp_path)).equals([declaration.Declared("a.txt", "baseline")])
