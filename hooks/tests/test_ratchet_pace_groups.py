# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""A fall counts net of its group's rises: debt moved between two views of one class paid nothing.

⚑ THE CONTROL IS THE UNGROUPED READING (W4912, luthen-observability:W4780): a stack that lowers one
JSON baseline by 1 and raises another by 1 read as a paydown, because a JSON file was never counted
and a touch stood as a fall. Each arm builds a real repository whose HEAD holds the declaration and
two baselines, freezes a stack as the submit does, and asks `falls`.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from functools import partial
from typing import TYPE_CHECKING

from mikemol.expect import Having, That, holds, needed, present

from mikemol.hooks import admission, ratchet_pace, runproc, stackfreeze, stacksnap
from mikemol.hooks.stackrun import Item

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

_MODE = "100644"
_A = "textfile_writers_baseline.json"
_B = "obs_bar_baseline.json"
_DECLARATION = "ratchets.json"


def _json(**lists: list[str]) -> str:
    return json.dumps(lists)


_HEAD_A = _json(admitted=["w1", "w2", "w3"])
_HEAD_B = _json(violations=["x", "y"])


def _document(paths: list[str], groups: list[list[str]]) -> str:
    rows: list[dict[str, str]] = [{"path": path, "kind": "baseline"} for path in paths]
    doc: dict[str, object] = {"ratchets": rows, "groups": groups}
    return json.dumps(doc)


def _declaration(*groups: list[str]) -> str:
    return _document([_A, _B], list(groups))


def _git(root: Path, *args: str, text: str | None = None) -> str:
    done = runproc.run(["git", "-C", str(root), *args], stdin_text=text)
    That(done.returncode).equals(0, done.stderr)
    return done.stdout.strip()


def _repo(tmp_path: Path, declaration: str) -> Path:
    """Build a git repository `r` whose HEAD holds the two baselines and `declaration`.

    Returns:
        the repository root.

    """
    root = tmp_path / "r"
    root.mkdir(parents=True)
    (root / _A).write_text(_HEAD_A, encoding="utf-8")
    (root / _B).write_text(_HEAD_B, encoding="utf-8")
    (root / _DECLARATION).write_text(declaration, encoding="utf-8")
    _git(root, "init", "-q")
    _git(root, "add", ".")
    _git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "head")
    return root


def _falls(root: Path, files: Sequence[stacksnap.Frozen], ratchet: str) -> bool:
    """Ask `falls` for a stack whose paths are exactly the files it freezes.

    Returns:
        whether the ratchet's counted value falls.

    """
    return ratchet_pace.falls(root, files, ratchet, [file.path for file in files])


def _frozen(root: Path, bodies: Mapping[str, str]) -> list[stacksnap.Frozen]:
    return [
        stacksnap.Frozen(path, _MODE, _git(root, "hash-object", "-w", "--stdin", text=body))
        for path, body in bodies.items()
    ]


def test_a_json_baseline_is_counted_by_the_censuss_own_leaves() -> None:
    """A scalar is one entry; null, an empty string and false are none; a numeric 0 still counts.

    The top-level `_` key is the file's documentation and holds none (W4930), so `why` is not one.
    """
    body = '{"admitted": ["a", "", false, null, 0], "_": ["why"]}'
    That(ratchet_pace.counted("x.json", body)).equals(len(["a", 0]))
    That(ratchet_pace.counted("x.json", "{")).is_same(None)
    That(ratchet_pace.counted("x.json", "{}")).equals(0)


def test_a_json_baseline_falls_only_when_its_leaves_do(tmp_path: Path) -> None:
    """The ungrouped control: 3 leaves to 2 falls, 3 to 3 is a touch, and so is 3 to 4."""
    root = _repo(tmp_path, _declaration())
    needed(_falls(root, _frozen(root, {_A: _json(admitted=["w1", "w2"])}), _A))
    same = _frozen(root, {_A: _json(admitted=["w1", "w2", "w4"])})
    holds(not _falls(root, same, _A))
    more = _frozen(root, {_A: _json(admitted=["w1", "w2", "w3", "w4"])})
    holds(not _falls(root, more, _A))


def test_debt_moved_inside_a_group_is_no_fall(tmp_path: Path) -> None:
    """Luthen's case: one baseline falls by 1 while its sibling view of the class rises by 1."""
    moved = {_A: _json(admitted=["w1", "w2"]), _B: _json(violations=["x", "y", "z"])}
    root = _repo(tmp_path, _declaration([_A, _B]))
    holds(not _falls(root, _frozen(root, moved), _A))
    holds(not _falls(root, _frozen(root, moved), _B))


def test_the_same_stack_is_a_fall_when_no_group_declares_the_pair(tmp_path: Path) -> None:
    """The control: without the declaration the old reading stands, so the group is the change."""
    moved = {_A: _json(admitted=["w1", "w2"]), _B: _json(violations=["x", "y", "z"])}
    root = _repo(tmp_path, _declaration())
    needed(_falls(root, _frozen(root, moved), _A))


def test_a_fall_larger_than_the_rise_is_a_fall_net_of_it(tmp_path: Path) -> None:
    """3 to 1 beside a rise of 1 pays 1; a fall of 1 beside a sibling left alone pays 1."""
    root = _repo(tmp_path, _declaration([_A, _B]))
    big = {_A: _json(admitted=["w1"]), _B: _json(violations=["x", "y", "z"])}
    needed(_falls(root, _frozen(root, big), _A))
    alone = {_A: _json(admitted=["w1", "w2"])}
    needed(_falls(root, _frozen(root, alone), _A))


def test_a_stack_cannot_declare_its_own_offset(tmp_path: Path) -> None:
    """The declaration is HEAD's: a frozen copy that drops the group makes the move no fall."""
    root = _repo(tmp_path, _declaration([_A, _B]))
    moved = {
        _A: _json(admitted=["w1", "w2"]),
        _B: _json(violations=["x", "y", "z"]),
        _DECLARATION: _declaration(),
    }
    holds(not _falls(root, _frozen(root, moved), _A))


def test_a_group_naming_a_file_the_declaration_lacks_is_refused_at_read(tmp_path: Path) -> None:
    """A pairing that names no declared ratchet is a refusal, never silently ignored."""
    root = _repo(tmp_path, _declaration([_A, "elsewhere_baseline.json"]))
    found = ratchet_pace.read_groups(root)
    why = "group 1 names elsewhere_baseline.json, which ratchets.json does not declare"
    That(found).equals(ratchet_pace.Unusable(why))
    holds(not _falls(root, _frozen(root, {_A: _json(admitted=["w1"])}), _A))


def test_a_group_must_name_two_distinct_keys(tmp_path: Path) -> None:
    """One key is no class of views, and a key twice is one key."""
    one = ratchet_pace.read_groups(_repo(tmp_path / "one", _declaration([_A])))
    That(one).equals(ratchet_pace.Unusable("group 1 names fewer than 2 ratchets"))
    twice = ratchet_pace.read_groups(_repo(tmp_path / "twice", _declaration([_A, _A])))
    That(twice).equals(ratchet_pace.Unusable("group 1 is not a list of distinct ratchet keys"))


def test_a_member_the_stack_freezes_with_no_count_makes_the_fall_unknown(tmp_path: Path) -> None:
    """A member whose rise cannot be read is not assumed to be zero."""
    cfg = "corpus/odd.cfg"
    declaration = _document([_A, cfg], [[_A, cfg]])
    root = _repo(tmp_path, declaration)
    (root / "corpus").mkdir()
    (root / cfg).write_text("1", encoding="utf-8")
    _git(root, "add", ".")
    _git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "cfg")
    stack = {_A: _json(admitted=["w1", "w2"]), cfg: "1 2"}
    holds(not _falls(root, _frozen(root, stack), _A))


def test_a_member_the_stack_touches_without_freezing_makes_the_fall_unknown(
    tmp_path: Path,
) -> None:
    """A directory touch can raise a sibling unseen, so that move is no fall; untouched is zero."""
    cfg = "corpus/odd.cfg"
    root = _repo(tmp_path, _document([_A, cfg], [[_A, cfg]]))
    lowered = _frozen(root, {_A: _json(admitted=["w1", "w2"])})
    holds(not ratchet_pace.falls(root, lowered, _A, touched=[_A, "corpus"]))
    holds(not ratchet_pace.falls(root, lowered, _A, touched=[_A, cfg]))
    needed(ratchet_pace.falls(root, lowered, _A, touched=[_A]))
    needed(ratchet_pace.falls(root, lowered, _A, touched=[_A, "elsewhere"]))


def test_a_repository_with_no_declaration_has_no_groups(tmp_path: Path) -> None:
    """The control for read: no file at HEAD is no group and no problem."""
    root = tmp_path / "r"
    root.mkdir()
    (root / _A).write_text(_HEAD_A, encoding="utf-8")
    _git(root, "init", "-q")
    _git(root, "add", ".")
    _git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "head")
    That(ratchet_pace.read_groups(root)).equals(ratchet_pace.Groups(()))


def _owed_pace(tmp_path: Path, root: Path) -> Path:
    """Give `root` a queue and write the pace file that says baseline `_A` is behind.

    Returns:
        the pace file.

    """
    (root / ".claude").mkdir()
    (root / ".claude" / "paths-forward.json").write_text('{"waypoints": []}', encoding="utf-8")
    stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    row = {"repo": "r", "ratchet": _A, "state": "behind", "observed": "0", "required": "1"}
    pace = tmp_path / "pace.json"
    pace.write_text(
        f'{{"as_of": "{stamp}", "window": "10"}}\n{json.dumps(row)}\n', encoding="utf-8"
    )
    return pace


def test_the_stacks_own_paths_reach_the_fall_check_as_what_it_touches(tmp_path: Path) -> None:
    """Through the submit's refusal: an unfrozen touch of a group member holds the baseline."""
    cfg = "corpus/odd.cfg"
    root = _repo(tmp_path, _document([_A, cfg], [[_A, cfg]]))
    pace = _owed_pace(tmp_path, root)
    snap = tmp_path / "snap.json"
    stacksnap.dump(snap, [_frozen(root, {_A: _json(admitted=["w1", "w2"])})])
    env = {ratchet_pace.ENV: str(pace), stackfreeze.SNAP_ENV: str(snap)}

    def refused(*paths: str) -> bool:
        stack = tmp_path / "stack.json"
        entry: dict[str, object] = {"waypoint": "W1", "subject": "s", "paths": list(paths)}
        entries: list[dict[str, object]] = [entry]
        stack.write_text(json.dumps(entries), encoding="utf-8")
        return ratchet_pace.refusal(root, stack, env) is not None

    needed(refused(_A, "corpus"))
    holds(not refused(_A))


def _landing_case(tmp_path: Path) -> tuple[Path, dict[str, str], list[Item], admission.Row]:
    """Build the landing of a lowered baseline that also touches, unfrozen, a group member's dir.

    Returns:
        the repository, the env naming its owed pace, the one item, and the pinned row that
        matches the frozen baseline exactly.

    """
    cfg = "corpus/odd.cfg"
    root = _repo(tmp_path, _document([_A, cfg], [[_A, cfg]]))
    pace = _owed_pace(tmp_path, root)
    files = _frozen(root, {_A: _json(admitted=["w1", "w2"])})
    item = Item("W1", "s", "", (_A, "corpus"), tuple(files))
    row = admission.Row(repo="r", card="W1", blobs={_A: files[0].blob}, review="r")
    return root, {ratchet_pace.ENV: str(pace)}, [item], row


def test_the_landing_holds_a_lowered_baseline_beside_an_unfrozen_member_touch(
    tmp_path: Path,
) -> None:
    """The land-time check reads the items' own paths as touched, as the submit's does."""
    root, env, items, _row = _landing_case(tmp_path)
    present(ratchet_pace.landing_refusal(root, items, env, []))
    alone = [Item("W1", "s", "", (_A,), items[0].files)]
    That(ratchet_pace.landing_refusal(root, alone, env, [])).is_same(None)


def test_a_stack_that_needs_admission_includes_an_unfrozen_member_touch(tmp_path: Path) -> None:
    """The train's question reads the items' own paths as touched, so this stack needs a row."""
    root, env, items, _row = _landing_case(tmp_path)
    needed(ratchet_pace.needs_admission(root, items, env))
    alone = [Item("W1", "s", "", (_A,), items[0].files)]
    holds(not ratchet_pace.needs_admission(root, alone, env))


def test_the_trailer_row_is_spent_by_a_stack_whose_fall_is_a_moved_member(tmp_path: Path) -> None:
    """A row is spent only when needed, and an unfrozen member touch makes the fall unknown."""
    root, env, items, row = _landing_case(tmp_path)
    That(ratchet_pace.admitted_ident(root, items, env, [row])).equals("r/W1")
    alone = [Item("W1", "s", "", (_A,), items[0].files)]
    That(ratchet_pace.admitted_ident(root, alone, env, [row])).is_same(None)


def test_a_refusal_says_when_the_group_declaration_cannot_be_used(tmp_path: Path) -> None:
    """A bad declaration makes every fall no fall, so the refusal names why and is not mute."""
    root = _repo(tmp_path, _declaration([_A, "elsewhere_baseline.json"]))
    pace = _owed_pace(tmp_path, root)
    now = datetime.now(UTC)
    frozen = _frozen(root, {_A: _json(admitted=["w1"])})
    touched: list[str] = [_A]
    clearance = ratchet_pace.Clearance(
        falling=partial(ratchet_pace.falls, root, frozen, touched=touched)
    )
    reason = ratchet_pace.stack_reason(root, [_A], now, pace, clearance)
    Having(str(reason)).contains(
        "(ratchets.json groups unusable, so no fall is netted: group 1 names "
        "elsewhere_baseline.json"
    )
