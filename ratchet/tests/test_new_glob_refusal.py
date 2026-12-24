# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""A new glob key is refused (W2484); a glob re-spelled as its files is admitted (W4216)."""

from __future__ import annotations

import tarfile
from typing import TYPE_CHECKING

import pytest
from mikemol.expect import Having, That, holds, needed
from mikemol.procrun.proc import capture

from mikemol.ratchet import exemptions, fleetcensus, rebaseline

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

_KEYS = '[tool.ruff.lint.per-file-ignores]\n"tests/a.py" = ["assert"]\n"tests/b.py" = ["assert"]\n'
_GLOB = '[tool.ruff.lint.per-file-ignores]\n"tests/*.py" = ["assert"]\n'
_HOUSE = '[tool.ruff.lint.per-file-ignores]\n"tests/*.py" = ["assert"]\n"src/a.py" = ["D103"]\n'


def _tree(root: Path, name: str, text: str | None, files: Sequence[str] = ()) -> fleetcensus.Tree:
    tree = root / name
    tree.mkdir()
    if text is not None:
        (tree / "pyproject.toml").write_text(text, encoding="utf-8")
    return fleetcensus.Tree(tree, files)


def test_collapsing_keys_into_a_new_glob_is_refused_and_the_key_is_named(tmp_path: Path) -> None:
    """The change that turns two file keys into `tests/*.py` adds a glob HEAD did not have."""
    before = _tree(tmp_path, "before", _KEYS)
    after = _tree(tmp_path, "after", _GLOB)
    [line] = rebaseline.new_glob_refusals(after, before)
    needed(line.startswith("pyproject.toml: a new glob key tests/*.py "))
    That(rebaseline.check(after, before)).equals([line])


def test_a_glob_key_head_already_had_is_not_new(tmp_path: Path) -> None:
    """The house `tests/*.py` stays: adding an ordinary key beside it is not a new glob."""
    before = _tree(tmp_path, "before", _GLOB)
    after = _tree(tmp_path, "after", _HOUSE)
    That(rebaseline.new_glob_refusals(after, before)).equals([])


def test_a_pyproject_the_tree_before_did_not_have_is_judged_against_no_keys(
    tmp_path: Path,
) -> None:
    """A born pyproject holding a glob adds that glob; one holding only plain keys adds none."""
    before = _tree(tmp_path, "before", None)
    born_glob = _tree(tmp_path, "born_glob", _GLOB)
    born_plain = _tree(tmp_path, "born_plain", _KEYS)
    That(len(rebaseline.new_glob_refusals(born_glob, before))).equals(1)
    That(rebaseline.new_glob_refusals(born_plain, before)).equals([])


def test_a_change_that_adds_no_glob_says_nothing(tmp_path: Path) -> None:
    """The control: the same file before and after has no new key of any kind."""
    before = _tree(tmp_path, "before", _KEYS)
    after = _tree(tmp_path, "after", _KEYS)
    That(rebaseline.new_glob_refusals(after, before)).equals([])


_TRACKED = ["tests/a.py", "tests/b.py", "tests/c.py", "src/x.py"]
_HEAD = '[tool.ruff.lint.per-file-ignores]\n"tests/*" = ["assert"]\n'
_ALL_THREE = (
    '[tool.ruff.lint.per-file-ignores]\n"tests/a.py" = ["assert"]\n"tests/b.py" = ["assert"]\n'
    '"tests/c.py" = ["assert"]\n'
)
_TWO_LEFT = _KEYS
_PLAIN = "pyproject.toml"
_WIDE = f"{_PLAIN}#{fleetcensus.EXPANDED}"
_THREE_FOR_ONE = "glob key(s) tests/* swapped for 3 literal key(s)"
_TWO_FOR_ONE = "glob key(s) tests/* swapped for 2 literal key(s)"
_SWAP_THREE = exemptions.Swap(("tests/*",), ("tests/a.py", "tests/b.py", "tests/c.py"))
_SWAP_TWO = exemptions.Swap(("tests/*",), ("tests/a.py", "tests/b.py"))


def _swap(work: str, head: str = _HEAD) -> exemptions.Swap:
    return exemptions.swap(head, work, _TRACKED)


def test_a_glob_respelled_as_every_file_it_matched_is_a_swap() -> None:
    """The pure swap: the glob is gone and each file it matched is listed with its rule."""
    That(_swap(_ALL_THREE)).equals(_SWAP_THREE)


def test_a_glob_respelled_as_some_of_its_files_is_a_swap() -> None:
    """The shard: the files converted since leave the list, so the exemption is narrower."""
    That(_swap(_TWO_LEFT)).equals(_SWAP_TWO)


def test_a_swap_is_told_in_one_line_naming_its_globs_and_the_files_it_lists() -> None:
    """The note a stdout line carries, spelled from the result and not kept beside it."""
    That(_SWAP_THREE.note()).equals(_THREE_FOR_ONE)
    That(_SWAP_TWO.note()).equals(_TWO_FOR_ONE)


def test_no_swap_is_a_result_with_nothing_removed_and_nothing_added() -> None:
    """The absent case is a value of the same type, not a missing one."""
    That(exemptions.Swap((), ())).equals(exemptions.NOT_A_SWAP)


def test_a_literal_the_glob_never_matched_is_no_swap() -> None:
    """`src/x.py` is tracked but `tests/*` never matched it, so listing it widens the exemption."""
    That(_swap(_TWO_LEFT + '"src/x.py" = ["assert"]\n')).equals(exemptions.NOT_A_SWAP)


def test_a_file_the_glob_never_matched_listed_with_no_rule_is_no_swap() -> None:
    """With no rules to compare, a file no removed glob matched is still not one it re-spelled."""
    That(_swap(_TWO_LEFT + '"src/x.py" = []\n')).equals(exemptions.NOT_A_SWAP)


def test_a_literal_that_is_not_a_tracked_file_is_no_swap() -> None:
    """A path the base does not track is not a file the glob matched."""
    That(_swap(_TWO_LEFT + '"tests/ghost.py" = ["assert"]\n')).equals(exemptions.NOT_A_SWAP)


def test_an_added_rule_is_no_swap() -> None:
    """A literal carrying a rule the glob did not carry widens the exemption."""
    work = '[tool.ruff.lint.per-file-ignores]\n"tests/a.py" = ["assert", "D103"]\n'
    That(_swap(work)).equals(exemptions.NOT_A_SWAP)


def test_a_rule_listed_twice_is_no_swap() -> None:
    """A duplicated rule would count twice for one the glob carried once."""
    work = '[tool.ruff.lint.per-file-ignores]\n"tests/a.py" = ["assert", "assert"]\n'
    That(_swap(work)).equals(exemptions.NOT_A_SWAP)


def test_listing_files_beside_a_glob_that_stays_is_no_swap() -> None:
    """No glob key is gone, so nothing was re-spelled."""
    That(_swap(_HEAD + '"tests/a.py" = ["assert"]\n')).equals(exemptions.NOT_A_SWAP)


def test_a_glob_removed_with_nothing_listed_in_its_place_is_no_swap() -> None:
    """Dropping the glob lists no file, so there is nothing re-spelled to name."""
    That(_swap("[tool.ruff.lint.per-file-ignores]\n")).equals(exemptions.NOT_A_SWAP)


def test_a_tracked_file_named_like_a_glob_is_no_literal_key() -> None:
    """`tests/[ab].py` is a tracked name here, but as a key ruff reads it as a pattern."""
    tracked = [*_TRACKED, "tests/[ab].py"]
    work = '[tool.ruff.lint.per-file-ignores]\n"tests/[ab].py" = ["assert"]\n'
    That(exemptions.swap(_HEAD, work, tracked)).equals(exemptions.NOT_A_SWAP)


def test_a_new_glob_in_place_of_the_old_one_is_no_swap() -> None:
    """A glob added is not a literal: the swap names literal keys only."""
    work = '[tool.ruff.lint.per-file-ignores]\n"tests/[ab].py" = ["assert"]\n'
    That(_swap(work)).equals(exemptions.NOT_A_SWAP)


def test_a_key_already_there_that_gained_a_rule_is_no_swap() -> None:
    """The swap cannot carry a new rule on a key HEAD already had."""
    head = _HEAD + '"src/x.py" = ["D103"]\n'
    work = _TWO_LEFT + '"src/x.py" = ["D103", "D104"]\n'
    That(exemptions.swap(head, work, _TRACKED)).equals(exemptions.NOT_A_SWAP)


def test_a_swap_may_leave_another_key_as_it_was() -> None:
    """The control: an untouched house key beside the swap does not spoil it."""
    head = _HEAD + '"src/x.py" = ["D103"]\n'
    work = _TWO_LEFT + '"src/x.py" = ["D103"]\n'
    That(exemptions.swap(head, work, _TRACKED)).equals(_SWAP_TWO)


@pytest.mark.parametrize("broken", ["[tool.ruff", '[tool]\nruff = "x"\n'])
def test_an_unread_pyproject_is_no_swap(broken: str) -> None:
    """Unread is not a swap, before or after the change."""
    That(exemptions.swap(broken, _ALL_THREE, _TRACKED)).equals(exemptions.NOT_A_SWAP)
    That(exemptions.swap(_HEAD, broken, _TRACKED)).equals(exemptions.NOT_A_SWAP)


def test_rules_that_are_not_a_list_are_no_swap() -> None:
    """A key whose rules are one string, not a list, is not a table the count can read."""
    head = '[tool.ruff.lint.per-file-ignores]\n"tests/*" = "assert"\n'
    That(_swap(_ALL_THREE, head=head)).equals(exemptions.NOT_A_SWAP)
    work = '[tool.ruff.lint.per-file-ignores]\n"tests/a.py" = "assert"\n'
    That(_swap(work)).equals(exemptions.NOT_A_SWAP)


def test_a_string_of_rules_is_not_read_as_a_list_of_its_letters() -> None:
    """A glob whose rules are the string "ab" carries no rule "a" or "b" for a literal to repeat."""
    head = '[tool.ruff.lint.per-file-ignores]\n"tests/*" = "ab"\n'
    work = '[tool.ruff.lint.per-file-ignores]\n"tests/a.py" = ["a", "b"]\n'
    That(_swap(work, head=head)).equals(exemptions.NOT_A_SWAP)


def _trees(
    root: Path, head: str, work: str, files: Sequence[str] = _TRACKED
) -> tuple[fleetcensus.Tree, fleetcensus.Tree]:
    # The tree with the change and the one before, both listing the files the base tracked.
    return _tree(root, "before", head, files), _tree(root, "after", work, files)


def test_a_swap_with_no_file_converted_is_admitted_with_the_expanded_row_equal(
    tmp_path: Path,
) -> None:
    """Plain 1 to 3, expanded 3 to 3: admitted and named."""
    before, after = _trees(tmp_path, _HEAD, _ALL_THREE)
    was, now = {_PLAIN: 1, _WIDE: 3}, {_PLAIN: 3, _WIDE: 3}
    That(rebaseline.swaps(after, before, was, now)).equals({_PLAIN: _SWAP_THREE})


def test_a_swap_with_files_converted_is_admitted_with_the_expanded_row_falling(
    tmp_path: Path,
) -> None:
    """Plain 1 to 2, expanded 3 to 2: the converted file is paydown, the rest is the swap."""
    before, after = _trees(tmp_path, _HEAD, _TWO_LEFT)
    was, now = {_PLAIN: 1, _WIDE: 3}, {_PLAIN: 2, _WIDE: 2}
    That(rebaseline.swaps(after, before, was, now)).equals({_PLAIN: _SWAP_TWO})


def test_a_swap_whose_expanded_row_rises_is_not_admitted(tmp_path: Path) -> None:
    """The first clause: whatever the keys say, a rising expanded row is refused."""
    before, after = _trees(tmp_path, _HEAD, _ALL_THREE)
    was, now = {_PLAIN: 1, _WIDE: 3}, {_PLAIN: 3, _WIDE: 4}
    That(rebaseline.swaps(after, before, was, now)).equals({})


def test_a_rise_whose_keys_are_no_swap_is_not_admitted(tmp_path: Path) -> None:
    """The third clause: an added literal the glob never matched is refused as any rise."""
    before, after = _trees(tmp_path, _HEAD, _TWO_LEFT + '"src/x.py" = ["assert"]\n')
    was, now = {_PLAIN: 1, _WIDE: 3}, {_PLAIN: 3, _WIDE: 3}
    That(rebaseline.swaps(after, before, was, now)).equals({})


def test_a_fall_and_a_row_that_did_not_rise_are_not_swaps(tmp_path: Path) -> None:
    """Nothing to admit where the plain row did not rise."""
    before, after = _trees(tmp_path, _ALL_THREE, _TWO_LEFT)
    was, now = {_PLAIN: 3, _WIDE: 3}, {_PLAIN: 2, _WIDE: 2}
    That(rebaseline.swaps(after, before, was, now)).equals({})
    That(rebaseline.swaps(after, before, {_PLAIN: 2, _WIDE: 2}, now)).equals({})


def test_a_row_the_census_could_not_read_is_not_a_swap(tmp_path: Path) -> None:
    """UNREAD is not a number, so it is never a swap, nor is a row the census never made."""
    before, after = _trees(tmp_path, _HEAD, _ALL_THREE)
    now = {_PLAIN: 3, _WIDE: 3}
    That(rebaseline.swaps(after, before, {_PLAIN: None, _WIDE: 3}, now)).equals({})
    That(rebaseline.swaps(after, before, {_PLAIN: 1, _WIDE: None}, now)).equals({})
    That(rebaseline.swaps(after, before, {_PLAIN: 1, _WIDE: 3}, {_PLAIN: None})).equals({})
    That(rebaseline.swaps(after, before, {_PLAIN: 1}, {_PLAIN: 3})).equals({})


def test_a_swap_in_a_distributions_pyproject_reads_only_that_directorys_files(
    tmp_path: Path,
) -> None:
    """`hooks/pyproject.toml` keys are relative to `hooks/`, and a root `tests/c.py` is not one."""
    nested = "hooks/pyproject.toml"
    tracked = ["hooks/tests/a.py", "hooks/tests/b.py", "tests/c.py"]
    before = fleetcensus.Tree(tmp_path / "before", tracked)
    after = fleetcensus.Tree(tmp_path / "after", tracked)
    for tree, text in ((before, _HEAD), (after, _TWO_LEFT)):
        (tree.path / "hooks").mkdir(parents=True)
        (tree.path / nested).write_text(text, encoding="utf-8")
    wide = f"{nested}#{fleetcensus.EXPANDED}"
    was = {nested: 1, wide: 2}
    That(rebaseline.swaps(after, before, was, {nested: 2, wide: 2})).equals({nested: _SWAP_TWO})
    (after.path / nested).write_text(_TWO_LEFT + '"tests/c.py" = ["assert"]\n', encoding="utf-8")
    That(rebaseline.swaps(after, before, was, {nested: 3, wide: 2})).equals({})


def test_check_admits_a_swap_when_the_base_listing_names_the_files_the_glob_matched(
    tmp_path: Path,
) -> None:
    """The plain row rises 1 to 3, nothing is refused, and `swap_notes` says it is a swap."""
    before, after = _trees(tmp_path, _HEAD, _ALL_THREE)
    That(rebaseline.check(after, before)).equals([])
    That(rebaseline.swap_notes(after, before)).equals(
        [f"{_PLAIN}: exemption swap admitted, not paydown: {_THREE_FOR_ONE}"]
    )


def test_check_still_refuses_a_rise_that_is_no_swap(tmp_path: Path) -> None:
    """A literal outside the glob makes the plain rise a refusal again."""
    before, after = _trees(tmp_path, _HEAD, _TWO_LEFT + '"src/x.py" = ["assert"]\n')
    [line] = rebaseline.check(after, before)
    needed(line.startswith(f"{_PLAIN}: rose 1 to 3 with no rebaselines entry"))


def test_check_refuses_the_rise_when_the_base_listing_has_none_of_the_files(
    tmp_path: Path,
) -> None:
    """An empty base listing matches nothing, so no literal is a file the glob matched.

    The glob then counts as its rule once in the expanded row too, so that row rises with the plain
    one and both are refused, plain first.
    """
    before, after = _trees(tmp_path, _HEAD, _ALL_THREE, files=[])
    plain, wide = rebaseline.check(after, before)
    needed(plain.startswith(f"{_PLAIN}: rose 1 to 3 with no rebaselines entry"))
    needed(wide.startswith(f"{_WIDE}: rose 1 to 3 with no rebaselines entry"))


def _commit(repo: Path, message: str) -> str:
    capture(["git", "add", "-A"], cwd=repo)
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
    return capture(["git", "rev-parse", "HEAD"], cwd=repo).stdout.strip()


def _extract(repo: Path, rev: str, into: Path) -> Path:
    # What the gate hands over: a `git archive` of REV, which has no `.git`, and a listing of it.
    into.mkdir()
    packed = into.parent / f"{into.name}.tar"
    capture(["git", "-C", str(repo), "archive", "--format=tar", "-o", str(packed), rev], cwd=repo)
    with tarfile.open(packed) as handle:
        handle.extractall(into, filter="data")
    listing = into.parent / f"{into.name}.files"
    names = fleetcensus.listing_at(repo, rev)
    listing.write_text("".join(f"{name}\0" for name in names), encoding="utf-8")
    return listing


def _two_commits(tmp_path: Path, work: str) -> tuple[Path, str, str]:
    # A repository whose first commit holds the glob and three tests and whose second holds `work`.
    repo = tmp_path / "repo"
    (repo / "tests").mkdir(parents=True)
    capture(["git", "init", "-q", "."], cwd=repo)
    for name in ("a", "b", "c"):
        (repo / "tests" / f"{name}.py").write_text("x = 1\n", encoding="utf-8")
    (repo / "pyproject.toml").write_text(_HEAD, encoding="utf-8")
    first = _commit(repo, "one")
    (repo / "pyproject.toml").write_text(work, encoding="utf-8")
    return repo, first, _commit(repo, "two")


def _command(repo: Path, first: str, second: str, tmp_path: Path) -> list[str]:
    before_files = _extract(repo, first, tmp_path / "before")
    after_files = _extract(repo, second, tmp_path / "after")
    return [
        "--repo",
        str(tmp_path / "after"),
        "--repo-files",
        str(after_files),
        "--before",
        str(tmp_path / "before"),
        "--before-files",
        str(before_files),
    ]


def test_the_command_admits_a_swap_through_listings_read_from_two_revisions(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """End to end on archive extracts that have no `.git`: exit 0 and the swap is named."""
    repo, first, second = _two_commits(tmp_path, _ALL_THREE)
    holds(not (tmp_path / "before" / ".git").exists())
    That(rebaseline.main(_command(repo, first, second, tmp_path))).equals(0)
    That(capsys.readouterr().out).equals(
        f"{_PLAIN}: exemption swap admitted, not paydown: {_THREE_FOR_ONE}\n"
    )


def test_the_command_still_refuses_a_plain_rise_through_the_same_listings(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The control: the same path, with a literal the glob never matched, exits 1."""
    work = _ALL_THREE + '"src/x.py" = ["assert"]\n'
    repo, first, second = _two_commits(tmp_path, work)
    That(rebaseline.main(_command(repo, first, second, tmp_path))).equals(1)
    Having(capsys.readouterr().out).contains(f"{_PLAIN}: rose 1 to 4 with no rebaselines entry")
