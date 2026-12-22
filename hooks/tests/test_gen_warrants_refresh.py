# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `gen_warrants --refresh`: a claim follows its test's docstring, only the claim."""

from __future__ import annotations

from typing import TYPE_CHECKING

from mikemol.hooks import gen_warrants

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

MODULE = '''"""A module."""


def test_it_does_a_thing() -> None:
    """It does a thing."""


def test_it_does_another() -> None:
    """It does another."""
'''
REFUSED = 2


def _run(root: Path, *args: str) -> int:
    """Run the generator over `root`, for the distribution `d` and the module `m`.

    Returns:
        its exit code.

    """
    return gen_warrants.main(["--root", str(root), *args, "d", "m=old"])


def _dist(root: Path) -> Path:
    """Make a distribution `d` whose bib the generator wrote from `MODULE`.

    Returns:
        the distribution directory.

    """
    base = root / "d"
    (base / "tests").mkdir(parents=True)
    (base / "tests" / "test_m.py").write_text(MODULE, encoding="utf-8")
    (base / "warrants.bib").write_text("", encoding="utf-8")
    (base / "rubric.tsv").write_text("old\tThe Old Section\n", encoding="utf-8")
    assert _run(root, "--write") == 0
    return base


def _edit(base: Path, old: str, new: str) -> None:
    """Change a docstring in the distribution's test module."""
    path = base / "tests" / "test_m.py"
    path.write_text(path.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")


def _bib(base: Path) -> str:
    """Read the distribution's bib.

    Returns:
        its text.

    """
    return (base / "warrants.bib").read_text(encoding="utf-8")


def test_a_refresh_without_write_lists_the_old_and_new_claim_and_changes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Without `--write` the changed claims are listed, key by key, and the bib is not touched."""
    base = _dist(tmp_path)
    before = _bib(base)
    _edit(base, '"""It does a thing."""', '"""It does a different thing."""')
    capsys.readouterr()
    assert _run(tmp_path, "--refresh") == 0
    shown = capsys.readouterr()
    assert shown.out == (
        "REFRESH d-m-it-does-a-thing\n  old: It does a thing.\n  new: It does a different thing.\n"
    )
    assert "1 claims would be refreshed" in shown.err
    assert _bib(base) == before


def test_a_refresh_with_write_rewrites_the_claim_and_title_and_nothing_else(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The key, section and check of the entry keep their bytes; the claim and title are new."""
    base = _dist(tmp_path)
    before = _bib(base)
    _edit(base, '"""It does a thing."""', '"""It does a different thing."""')
    capsys.readouterr()
    assert _run(tmp_path, "--write", "--refresh") == 0
    assert "1 claims refreshed" in capsys.readouterr().err
    after = _bib(base)
    assert after == before.replace(
        "title  = {It does a thing},\n  claim  = {It does a thing.}",
        "title  = {It does a different thing},\n  claim  = {It does a different thing.}",
    )


def test_a_refresh_over_an_unchanged_module_is_byte_identical(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A second run, with no docstring changed, rewrites nothing and says 0 were refreshed."""
    base = _dist(tmp_path)
    before = _bib(base)
    capsys.readouterr()
    assert _run(tmp_path, "--write", "--refresh") == 0
    assert "0 claims refreshed" in capsys.readouterr().err
    assert _bib(base) == before


def test_a_refresh_rewraps_a_long_claim_the_way_the_generator_writes_it(tmp_path: Path) -> None:
    """A claim past 88 columns wraps with the generator's indent, so a later run finds it equal."""
    base = _dist(tmp_path)
    long = " ".join(["words"] * 40)
    _edit(base, '"""It does a thing."""', f'"""It does a thing, {long}."""')
    assert _run(tmp_path, "--write", "--refresh") == 0
    wrapped = _bib(base)
    assert gen_warrants.claim_of(f"It does a thing, {long}.") in wrapped
    assert _run(tmp_path, "--write", "--refresh") == 0
    assert _bib(base) == wrapped


def test_a_refresh_leaves_an_entry_whose_test_is_gone_for_prune(tmp_path: Path) -> None:
    """An entry naming a test that no longer exists is kept as it is: dropping it is `--prune`'s."""
    base = _dist(tmp_path)
    _edit(base, "def test_it_does_another", "def test_it_was_renamed")
    _edit(base, '"""It does another."""', '"""It was renamed."""')
    assert _run(tmp_path, "--write", "--refresh") == 0
    kept = _bib(base)
    assert "-k test_it_does_another}" in kept
    assert "claim  = {It does another.}" in kept


def test_a_refresh_names_only_the_modules_it_was_given(tmp_path: Path) -> None:
    """An entry of a module that was not named keeps its claim, though its docstring changed."""
    base = _dist(tmp_path)
    (base / "tests" / "test_other.py").write_text(MODULE, encoding="utf-8")
    assert gen_warrants.main(["--root", str(tmp_path), "--write", "d", "other=old"]) == 0
    before = _bib(base)
    other = base / "tests" / "test_other.py"
    other.write_text(MODULE.replace("It does a thing.", "It does more."), encoding="utf-8")
    assert _run(tmp_path, "--write", "--refresh") == 0
    assert _bib(base) == before


def test_a_refresh_refuses_a_brace_before_writing_anything(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A changed docstring with a brace exits 2 naming the test, and the bib is untouched."""
    base = _dist(tmp_path)
    before = _bib(base)
    _edit(base, '"""It does a thing."""', '"""It names {a brace}."""')
    capsys.readouterr()
    assert _run(tmp_path, "--write", "--refresh") == REFUSED
    assert "brace in docstring of test_it_does_a_thing" in capsys.readouterr().err
    assert _bib(base) == before
