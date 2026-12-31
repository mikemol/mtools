# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for placement: when a guard fires on a bare invocation, not where it is written."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from mikemol.expect import That

from mikemol.pycodemod import placement as pl

if TYPE_CHECKING:
    from pathlib import Path

_AT_ENTRY = """\
if __name__ == "__main__":
    require_at_entry()
"""

_UNDER_DISPATCH = """\
if __name__ == "__main__":
    if args.apply:
        require_at_entry()
"""

_COMMENT_IN_BLOCK = """\
if __name__ == "__main__":
    args = parse()
# a comment at column 0, still inside the block
    require_at_entry()
"""

_ONE_HOP = """\
def main():
    require_at_entry()


if __name__ == "__main__":
    main()
"""

_ONE_HOP_DISPATCHED = """\
def main():
    require_at_entry()


if __name__ == "__main__":
    if mode:
        main()
"""

_HELPER_IN_BLOCK = """\
def main():
    require_at_entry()


if __name__ == "__main__":
    def later():
        main()
"""

_NO_BLOCK_ONE_HOP = """\
def main():
    require_at_entry()


main()
"""

_NO_BLOCK = "require_at_entry()\n"

_ELSE_OF_MAIN = """\
if __name__ == "__main__":
    pass
else:
    require_at_entry()
"""

_REVERSED = """\
if '__main__' == __name__:
    require_at_entry()
"""

_METHOD = """\
class Tool:
    def run(self):
        require_at_entry()


if __name__ == "__main__":
    Tool().run()
"""

_ASYNC = """\
async def main():
    require_at_entry()


if __name__ == "__main__":
    asyncio.run(main())
"""

_FIRST_WRITE = """\
def write(p):
    _snapshot_once(p)


if __name__ == "__main__":
    write(1)
"""

_BOTH = _FIRST_WRITE + "    require_at_entry()\n"


def _verdict(tmp_path: Path, text: str) -> list[tuple[str, str, int]]:
    path = tmp_path / "tool.py"
    path.write_text(text, encoding="utf-8")
    return [(r.verdict, r.form, r.line) for r in pl.placement([str(path)]).rows]


def test_a_guard_in_the_entry_block_fires_at_entry(tmp_path: Path) -> None:
    """A guard at module scope inside the `__main__` block is `entry`."""
    That(_verdict(tmp_path, _AT_ENTRY)).equals([("entry", "require_at_entry", 2)])


def test_a_guard_under_a_dispatch_condition_is_dispatched(tmp_path: Path) -> None:
    """A guard under a mode test inside the block is `dispatched`: written, not fired."""
    That(_verdict(tmp_path, _UNDER_DISPATCH)).equals([("dispatched", "require_at_entry", 3)])


def test_a_comment_at_column_zero_does_not_end_the_block(tmp_path: Path) -> None:
    """⚑⚑⚑ The entry block is the `if` itself, not an indentation span.

    The origin ended the span at the column-0 comment, so this guard read `dispatched`.
    """
    That(_verdict(tmp_path, _COMMENT_IN_BLOCK)).equals([("entry", "require_at_entry", 4)])


@pytest.mark.parametrize(
    ("text", "verdict"),
    [(_ONE_HOP, "entry"), (_ONE_HOP_DISPATCHED, "dispatched"), (_HELPER_IN_BLOCK, "dispatched")],
)
def test_one_hop_follows_the_callers_scope(tmp_path: Path, text: str, verdict: str) -> None:
    """⚑⚑ A guard in a def is `entry` only if the block calls that def at module scope, unguarded.

    A helper DEFINED in the block runs nothing; the origin matched it by line range.
    """
    That(_verdict(tmp_path, text)).equals([(verdict, "require_at_entry", 2)])


@pytest.mark.parametrize(("text", "line"), [(_NO_BLOCK, 1), (_NO_BLOCK_ONE_HOP, 2)])
def test_a_script_with_no_main_block_runs_at_entry(tmp_path: Path, text: str, line: int) -> None:
    """⚑⚑ With no `__main__` block, module scope IS the entry, for a direct call and one hop.

    The origin's one-hop check refused a def called from module scope for want of a span.
    """
    That(_verdict(tmp_path, text)).equals([("entry", "require_at_entry", line)])


def test_the_else_of_the_main_block_is_dispatched(tmp_path: Path) -> None:
    """An `else` of the entry test runs on import, never on invocation: `dispatched`."""
    That(_verdict(tmp_path, _ELSE_OF_MAIN)).equals([("dispatched", "require_at_entry", 4)])


def test_either_operand_order_and_quote_is_the_entry_test(tmp_path: Path) -> None:
    """`'__main__' == __name__` is the entry test as much as the usual spelling."""
    That(_verdict(tmp_path, _REVERSED)).equals([("entry", "require_at_entry", 2)])


@pytest.mark.parametrize("text", [_METHOD, _ASYNC])
def test_a_method_or_async_def_reached_from_the_block_is_entry(tmp_path: Path, text: str) -> None:
    """⚑ A method's scope is qualified by its class; the block calls it by its own name."""
    That(_verdict(tmp_path, text)).equals(
        [("entry", "require_at_entry", 3 if text is _METHOD else 2)]
    )


def test_a_first_write_form_is_first_write_and_entry_outranks_it(tmp_path: Path) -> None:
    """`_snapshot_once` is `first-write`; a file that also guards at entry earns `entry`."""
    That(_verdict(tmp_path, _FIRST_WRITE)).equals([("first-write", "_snapshot_once", 2)])
    That(_verdict(tmp_path, _BOTH)).equals([("entry", "require_at_entry", 7)])


def test_the_first_write_forms_are_the_callers(tmp_path: Path) -> None:
    """Forms passed as first-write are graded first-write, whatever their name."""
    path = tmp_path / "tool.py"
    path.write_text(_AT_ENTRY.replace("require_at_entry", "guard"), encoding="utf-8")
    got = pl.placement([str(path)], forms=(), first_write_forms=("guard",)).rows
    That([(r.verdict, r.form) for r in got]).equals([("first-write", "guard")])


@pytest.mark.parametrize(
    ("cond", "want"),
    [
        ('__name__ == "__main__"', True),
        ("'__main__' == __name__", True),
        ('__name__ != "__main__"', False),
        ('a == __name__ == "__main__"', False),
        ("mode", False),
        ("not (", False),
    ],
)
def test_the_entry_test_is_exactly_the_comparison(cond: str, *, want: bool) -> None:
    """Only `__name__ == "__main__"`, in either order, is the entry test."""
    That(pl.is_entry_test(cond)).is_same(want)


_MAIN = 'if __name__ == "__main__":\n'


def _kinds(tmp_path: Path, name: str, body: str) -> list[tuple[str, str | None]]:
    path = tmp_path / name
    path.write_text(_MAIN + body, encoding="utf-8")
    rows = pl.disagreement([str(path)]).rows
    return [(r.kind, r.snapshot.verdict if r.snapshot else None) for r in rows]


@pytest.mark.parametrize(
    ("body", "kind", "snapshot"),
    [
        ("    require_explicit_mutation()\n    _snapshot_once(p)\n", "SPLIT", "first-write"),
        ("    require_explicit_mutation()\n    guard(p)\n", "bound", "entry"),
        ("    require_at_entry(paths=ps)\n", "bound", "entry"),
        ("    require_at_entry()\n", "bound-nopaths", "entry-nopaths"),
        ("    require_at_entry(**kw)\n", "bound-unknown", "entry-splat"),
        ("    require_explicit_mutation()\n", "intent-only", None),
        ("    _snapshot_once(p)\n", "snapshot-only", "first-write"),
        ("    if mode:\n        require_explicit_mutation()\n", "unbound", None),
    ],
)
def test_the_relation_between_intent_and_snapshot(
    tmp_path: Path, body: str, kind: str, snapshot: str | None
) -> None:
    """⚑⚑⚑ Each tool reads the relation between its intent gate and its snapshot.

    guard at entry is bound; the origin graded every snapshot form first-write and called it
    SPLIT. A mapping splat may carry paths, so it is bound-unknown, not bound-nopaths.
    """
    That(_kinds(tmp_path, "tool.py", body)).equals([(kind, snapshot)])


def test_the_authority_is_not_its_own_adopter(tmp_path: Path) -> None:
    """A binding call inside edit_snapshot.py does not count as a tool binding its snapshot."""
    That(_kinds(tmp_path, "edit_snapshot.py", "    require_at_entry(paths=ps)\n")).equals(
        [("intent-only", None)]
    )


def test_a_store_writer_reads_store_whatever_its_snapshot(tmp_path: Path) -> None:
    """⚑⚑ A live store write makes the kind `store`: a snapshot cannot protect the store."""
    path = tmp_path / "tool.py"
    path.write_text(_MAIN + "    require_explicit_mutation()\n    upsert(row)\n", encoding="utf-8")
    rows = pl.disagreement([str(path)]).rows
    That([(r.kind, r.store) for r in rows]).equals([("store", pl.StoreWrite("upsert", 3))])


def test_a_selftest_store_call_is_not_a_write_path(tmp_path: Path) -> None:
    """A store call inside a selftest scope is a fixture, not a write path."""
    path = tmp_path / "tool.py"
    path.write_text("def run_selftest():\n    upsert(1)\n    commit()\n", encoding="utf-8")
    That(pl.writes_store([str(path)])).equals(({}, []))


def test_the_first_store_write_is_the_witness(tmp_path: Path) -> None:
    """Of several live store writes, the earliest line is the witness."""
    path = tmp_path / "tool.py"
    path.write_text("commit()\nupsert(1)\n", encoding="utf-8")
    That(pl.writes_store([str(path)])).equals(({str(path): pl.StoreWrite("commit", 1)}, []))


def test_writes_store_returns_its_skips(tmp_path: Path) -> None:
    """⚑ `writes_store` reports the files it could not parse beside the writers it found."""
    good, bad = tmp_path / "good.py", tmp_path / "bad.py"
    good.write_text("upsert(1)\n", encoding="utf-8")
    bad.write_text("def (:\n    upsert(1)\n", encoding="utf-8")
    found, skipped = pl.writes_store([str(good), str(bad)])
    That((found, [(s.path, s.why) for s in skipped])).equals(
        ({str(good): pl.StoreWrite("upsert", 1)}, [(str(bad), "unparseable")])
    )


def test_the_strongest_bound_form_wins(tmp_path: Path) -> None:
    """A tool binding with paths anywhere is bound, even if another call omits them."""
    path = tmp_path / "tool.py"
    path.write_text("require_at_entry()\nrequire_at_entry(paths=p)\n", encoding="utf-8")
    got = pl.binds_snapshot_at_entry([str(path)])
    That((got[str(path)].verdict, got[str(path)].line)).equals(("entry", 2))


def test_an_unreadable_file_is_skipped_and_the_limits_are_returned(tmp_path: Path) -> None:
    """⚑ A file the scan could not read is skipped; what cannot be decided rides every result."""
    path = tmp_path / "bad.py"
    path.write_bytes(b"\xff\xfe require_at_entry")
    got = pl.placement([str(path)])
    whys: list[str] = [s.why for s in got.skipped]
    That((len(got.rows), whys, got.undecidable)).equals((0, ["undecodable"], pl.UNDECIDABLE))


@pytest.mark.parametrize("needle", ["upsert(row)", "guard(p)", "require_at_entry(paths=p)"])
def test_an_unparseable_file_holding_one_needle_is_in_the_banner(
    tmp_path: Path, needle: str
) -> None:
    """⚑ A file that cannot be parsed is skipped by `disagreement`, whichever needle it holds.

    The store-write needle alone was invisible: only `writes_store` looked for it and it kept no
    skips, so the banner read a clean population.
    """
    path = tmp_path / "broken.py"
    path.write_text("def (:\n    " + needle + "\n", encoding="utf-8")
    got = pl.disagreement([str(path)])
    That(([s.path for s in got.skipped], [s.why for s in got.skipped], got.rows)).equals(
        ([str(path)], ["unparseable"], [])
    )
