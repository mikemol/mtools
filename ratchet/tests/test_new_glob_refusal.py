# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""A glob key a change adds to a pyproject is refused, judged against the keys HEAD had (W2484)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from mikemol.ratchet import rebaseline

if TYPE_CHECKING:
    from pathlib import Path

_KEYS = '[tool.ruff.lint.per-file-ignores]\n"tests/a.py" = ["assert"]\n"tests/b.py" = ["assert"]\n'
_GLOB = '[tool.ruff.lint.per-file-ignores]\n"tests/*.py" = ["assert"]\n'
_HOUSE = '[tool.ruff.lint.per-file-ignores]\n"tests/*.py" = ["assert"]\n"src/a.py" = ["D103"]\n'


def _tree(root: Path, name: str, text: str | None) -> Path:
    tree = root / name
    tree.mkdir()
    if text is not None:
        (tree / "pyproject.toml").write_text(text, encoding="utf-8")
    return tree


def test_collapsing_keys_into_a_new_glob_is_refused_and_the_key_is_named(tmp_path: Path) -> None:
    """The change that turns two file keys into `tests/*.py` adds a glob HEAD did not have."""
    before = _tree(tmp_path, "before", _KEYS)
    after = _tree(tmp_path, "after", _GLOB)
    [line] = rebaseline.new_glob_refusals(after, before)
    assert line.startswith("pyproject.toml: a new glob key tests/*.py ")
    assert rebaseline.check(after, before) == [line]


def test_a_glob_key_head_already_had_is_not_new(tmp_path: Path) -> None:
    """The house `tests/*.py` stays: adding an ordinary key beside it is not a new glob."""
    before = _tree(tmp_path, "before", _GLOB)
    after = _tree(tmp_path, "after", _HOUSE)
    assert rebaseline.new_glob_refusals(after, before) == []


def test_a_pyproject_the_tree_before_did_not_have_is_judged_against_no_keys(
    tmp_path: Path,
) -> None:
    """A born pyproject holding a glob adds that glob; one holding only plain keys adds none."""
    before = _tree(tmp_path, "before", None)
    born_glob = _tree(tmp_path, "born_glob", _GLOB)
    born_plain = _tree(tmp_path, "born_plain", _KEYS)
    assert len(rebaseline.new_glob_refusals(born_glob, before)) == 1
    assert rebaseline.new_glob_refusals(born_plain, before) == []


def test_a_change_that_adds_no_glob_says_nothing(tmp_path: Path) -> None:
    """The control: the same file before and after has no new key of any kind."""
    before = _tree(tmp_path, "before", _KEYS)
    after = _tree(tmp_path, "after", _KEYS)
    assert rebaseline.new_glob_refusals(after, before) == []
