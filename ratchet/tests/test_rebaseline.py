# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""A ratchet may rise only with a written, warranted re-baseline in the same change (W2024).

⚑ THE CONTROLS: a rise with no entry is refused and named, a rise with an entry of exactly that
old and new is admitted, an entry for another rise does not cover it, a fall and an unread or new
ratchet need nothing, an entry that is not a rise or has no reason or a malformed warrant is
refused, and the same comparison runs over declared and name-classified ratchets alike.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from mikemol.expect import Having, That, needed

from mikemol.ratchet import cli, fleetcensus, rebaseline

if TYPE_CHECKING:
    from pathlib import Path

_WARRANT = "bde02714-1533-475a-b934-d2ce58024a15:104181"
_REASON = "upstream-dictated name, operator chose (a)"
_PATH = "stubs/ratchet-preview.txt"
_USAGE = 2


def _entry(**given: object) -> dict[str, object]:
    base: dict[str, object] = {
        "ratchet": _PATH,
        "old": 0,
        "new": 1,
        "reason": _REASON,
        "warrant": _WARRANT,
    }
    return {**base, **given}


def _write(repo: fleetcensus.Tree, entries: list[dict[str, object]]) -> None:
    body: dict[str, object] = {"rebaselines": entries}
    (repo.path / rebaseline.NAME).write_text(json.dumps(body), encoding="utf-8")


def _tree(root: Path, lines: int) -> fleetcensus.Tree:
    root.mkdir(parents=True)
    target = root / "stubs"
    target.mkdir()
    (target / "ratchet-preview.txt").write_text("k\n" * lines, encoding="utf-8")
    return fleetcensus.Tree(root, [_PATH])


def _argv(after: fleetcensus.Tree, before: fleetcensus.Tree) -> list[str]:
    # The command line for two trees, each with its listing written beside it as git would.
    lists = []
    for tree in (after, before):
        listing = tree.path.parent / f"{tree.path.name}.files"
        listing.write_text("".join(f"{name}\0" for name in tree.files), encoding="utf-8")
        lists.append(str(listing))
    return [
        "rebaselines",
        "--repo",
        str(after.path),
        "--repo-files",
        lists[0],
        "--before",
        str(before.path),
        "--before-files",
        lists[1],
    ]


def test_a_rise_with_no_entry_is_refused_and_names_the_entry_it_needs() -> None:
    """The line says the path, the old and the new value, and what to add."""
    [line] = rebaseline.refusals({_PATH: 0}, {_PATH: 1}, [])
    needed(line.startswith(f"{_PATH}: rose 0 to 1 with no rebaselines entry"))


def test_a_rise_with_an_entry_of_exactly_that_old_and_new_is_admitted() -> None:
    """The declared move: (ratchet, old, new) all match."""
    entry = rebaseline.Rebaseline(_PATH, 0, 1, _REASON, _WARRANT)
    That(rebaseline.refusals({_PATH: 0}, {_PATH: 1}, [entry])).equals([])


def test_an_entry_for_another_rise_does_not_cover_this_one() -> None:
    """Old 0 to 2 does not cover 0 to 1, and another ratchet's entry covers nothing here."""
    wrong_new = rebaseline.Rebaseline(_PATH, 0, 2, _REASON, _WARRANT)
    other = rebaseline.Rebaseline("other.txt", 0, 1, _REASON, _WARRANT)
    needed(rebaseline.refusals({_PATH: 0}, {_PATH: 1}, [wrong_new, other]))


def test_a_fall_an_unread_value_and_a_birth_at_zero_need_no_entry() -> None:
    """Paydown is what a ratchet is for; UNREAD is not a number; nothing born is nothing owed."""
    That(rebaseline.refusals({_PATH: 3}, {_PATH: 1}, [])).equals([])
    That(rebaseline.refusals({_PATH: None}, {_PATH: 1}, [])).equals([])
    That(rebaseline.refusals({_PATH: 1}, {_PATH: None}, [])).equals([])
    That(rebaseline.refusals({}, {_PATH: 0}, [])).equals([])


def test_a_ratchet_born_at_a_nonzero_value_needs_an_entry_from_zero() -> None:
    """W2024's birth judgement: a new baseline already holding 4 is 4 of expansion.

    The control is the same birth with an entry of old 0 and new 4, which is admitted, and an entry
    for a different new value, which is not.
    """
    [line] = rebaseline.refusals({}, {_PATH: 4}, [])
    needed(line.startswith(f"{_PATH}: was born at 4 with no rebaselines entry"))
    Having(line).contains('"old": 0, "new": 4')
    declared = rebaseline.Rebaseline(_PATH, 0, 4, _REASON, _WARRANT)
    That(rebaseline.refusals({}, {_PATH: 4}, [declared])).equals([])
    wrong = rebaseline.Rebaseline(_PATH, 0, 3, _REASON, _WARRANT)
    needed(rebaseline.refusals({}, {_PATH: 4}, [wrong]))


def test_an_entry_the_tree_before_declared_may_not_vanish_or_change() -> None:
    """Entries only grow: removing one, or editing its reason, is named; adding one is not."""
    old = rebaseline.Rebaseline(_PATH, 0, 1, _REASON, _WARRANT)
    added = rebaseline.Rebaseline("other.txt", 0, 2, _REASON, _WARRANT)
    That(rebaseline.lost([old], [old, added])).equals([])
    That(rebaseline.lost([old], [added])).equals(
        [f"{_PATH}: the entry 0 to 1 was removed or changed; entries only grow"]
    )
    edited = rebaseline.Rebaseline(_PATH, 0, 1, "a different reason", _WARRANT)
    needed(rebaseline.lost([old], [edited]))
    That(rebaseline.lost([], [old])).equals([])


@pytest.mark.parametrize(
    "bad",
    [
        _entry(old=1, new=1),
        _entry(old=2, new=1),
        _entry(reason=" "),
        _entry(warrant="not-a-warrant"),
        _entry(ratchet=""),
        _entry(old="0"),
    ],
)
def test_an_entry_that_is_not_a_warranted_rise_is_refused(
    tmp_path: Path, bad: dict[str, object]
) -> None:
    """Not a rise, no reason, a warrant that is not uuid:line, no ratchet, a non-integer."""
    body: dict[str, object] = {"rebaselines": [bad]}
    (tmp_path / rebaseline.NAME).write_text(json.dumps(body), encoding="utf-8")
    with pytest.raises(rebaseline.RebaselineError):
        rebaseline.read(tmp_path)


def test_no_file_is_no_entries_and_a_file_without_the_list_is_refused(tmp_path: Path) -> None:
    """Absent is none; a file that is not the shape is a refusal, never read as empty."""
    That(rebaseline.read(tmp_path)).equals([])
    (tmp_path / rebaseline.NAME).write_text("{}", encoding="utf-8")
    with pytest.raises(rebaseline.RebaselineError):
        rebaseline.read(tmp_path)


def test_check_compares_two_trees_and_admits_a_declared_rise(tmp_path: Path) -> None:
    """The name-classified ratchet-preview.txt gains a line; the entry in the new tree covers it."""
    before, after = _tree(tmp_path / "before", 0), _tree(tmp_path / "after", 1)
    needed(rebaseline.check(after, before))
    _write(after, [_entry()])
    That(rebaseline.check(after, before)).equals([])


def test_check_refuses_a_declaration_deleted_after_it_was_made(tmp_path: Path) -> None:
    """The ratchet value did not move, but the entry that excused it is gone: still refused."""
    before, after = _tree(tmp_path / "before", 1), _tree(tmp_path / "after", 1)
    _write(before, [_entry()])
    That(rebaseline.check(after, before)).equals(
        [f"{_PATH}: the entry 0 to 1 was removed or changed; entries only grow"]
    )
    _write(after, [_entry()])
    That(rebaseline.check(after, before)).equals([])


def test_the_command_exits_one_on_an_unexplained_rise_and_zero_when_declared(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`mikemol-ratchet rebaselines --repo AFTER --before BEFORE` prints each rise it refuses."""
    before, after = _tree(tmp_path / "before", 0), _tree(tmp_path / "after", 1)
    argv = _argv(after, before)
    That(cli.main(argv)).equals(1)
    Having(capsys.readouterr().out).contains("rose 0 to 1")
    _write(after, [_entry()])
    That(cli.main(argv)).equals(0)


def test_the_command_needs_both_listings_and_exits_two_without_one(tmp_path: Path) -> None:
    """W4229: no listing is no skipped row; the argument is required, so argparse exits 2."""
    before, after = _tree(tmp_path / "before", 0), _tree(tmp_path / "after", 1)
    argv = _argv(after, before)
    for flag in ("--repo-files", "--before-files"):
        at = argv.index(flag)
        with pytest.raises(SystemExit) as stop:
            cli.main([*argv[:at], *argv[at + 2 :]])
        That(stop.value.code).equals(_USAGE)


def test_the_command_exits_one_naming_a_listing_it_cannot_read(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A listing file that is not there is an error line and exit 1, never rows left out."""
    before, after = _tree(tmp_path / "before", 0), _tree(tmp_path / "after", 1)
    argv = _argv(after, before)
    argv[4] = str(tmp_path / "absent.files")
    That(cli.main(argv)).equals(1)
    Having(capsys.readouterr().err).contains("cannot read the listing")


def test_the_command_refuses_an_untrustworthy_file_without_a_traceback(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A malformed rebaselines file is exit 1 and a line on stderr."""
    before, after = _tree(tmp_path / "before", 0), _tree(tmp_path / "after", 1)
    (after.path / rebaseline.NAME).write_text("{nope", encoding="utf-8")
    argv = _argv(after, before)
    That(cli.main(argv)).equals(1)
    Having(capsys.readouterr().err).contains("cannot be read as JSON")


def test_vanished_names_an_unretired_ratchet_gone_after_the_change() -> None:
    """nemik-6f's B1: a measured ratchet absent after is refused unless retired; unread is not."""
    [line] = rebaseline.vanished({_PATH: 3}, {}, [])
    needed(line.startswith(f"{_PATH}: was measured before the change and is gone after it"))
    That(rebaseline.vanished({_PATH: 3}, {}, [_PATH])).equals([])
    That(rebaseline.vanished({_PATH: 3}, {_PATH: 0}, [])).equals([])
    That(rebaseline.vanished({_PATH: None}, {}, [])).equals([])
    That(rebaseline.vanished({}, {_PATH: 3}, [])).equals([])


def test_check_refuses_a_deleted_baseline_unless_ratchets_json_retires_it(tmp_path: Path) -> None:
    """The file is gone with its debt: refused, then admitted once a tombstone names it."""
    before = _tree(tmp_path / "before", 2)
    after = fleetcensus.Tree(tmp_path / "after", [])
    after.path.mkdir()
    [line] = rebaseline.check(after, before)
    needed(line.startswith(f"{_PATH}: was measured before the change and is gone after it"))
    tomb = {"path": _PATH, "reason": "paid-to-zero-and-removed", "sha": "abc1234"}
    body: dict[str, object] = {"ratchets": [], "retired": [tomb]}
    (after.path / "ratchets.json").write_text(json.dumps(body), encoding="utf-8")
    That(rebaseline.check(after, before)).equals([])


def _corrupt_baseline(root: fleetcensus.Tree) -> None:
    (root.path / "mypy-baseline.json").write_text("{nope", encoding="utf-8")


def test_unjudged_names_a_staged_ratchet_that_could_not_be_read(tmp_path: Path) -> None:
    """nemik-6f's B2: a corrupt staged baseline reads as None and must not read as 'no rise'."""
    clean = _tree(tmp_path / "clean", 1)
    That(rebaseline.unjudged(clean)).equals([])
    broken = _tree(tmp_path / "broken", 1)
    _corrupt_baseline(broken)
    [line] = rebaseline.unjudged(broken)
    needed(line.startswith("mypy-baseline.json: could not be read after the change"))


def test_the_command_exits_seven_when_a_staged_ratchet_could_not_be_read(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A distinct could-not-judge outcome, printed, and it outranks a plain refusal's exit 1."""
    before, after = _tree(tmp_path / "before", 0), _tree(tmp_path / "after", 0)
    _corrupt_baseline(after)
    That(cli.main(_argv(after, before))).equals(rebaseline.EXIT_UNJUDGED)
    Having(capsys.readouterr().out).contains("mypy-baseline.json: could not be read")
    rising = _tree(tmp_path / "rising", 1)
    _corrupt_baseline(rising)
    That(cli.main(_argv(rising, before))).equals(rebaseline.EXIT_UNJUDGED)
    out = capsys.readouterr().out
    Having(out).contains("rose 0 to 1")
    Having(out).contains("could not be read")
