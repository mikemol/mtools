# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The reduction: a wait another wait implies is dropped, and the order is unchanged."""

from __future__ import annotations

from mikemol.expect import That, holds
from mikemol.importdag.dagderive import cone

from mikemol.debtplan.reduce import direct_waits
from mikemol.debtplan.rows import Row


def test_a_shortcut_wait_is_dropped() -> None:
    """A top that waits on mid and leaf, with mid waiting on leaf, waits on mid alone."""
    rows = [
        Row("leaf.py", 1, (), ("mid.py", "top.py")),
        Row("mid.py", 1, ("leaf.py",), ("top.py",)),
        Row("top.py", 1, ("leaf.py", "mid.py"), ()),
    ]
    That(direct_waits(rows)).equals({"leaf.py": (), "mid.py": ("leaf.py",), "top.py": ("mid.py",)})


def test_independent_waits_are_both_kept() -> None:
    """Two leaves neither of which implies the other are both direct waits."""
    rows = [
        Row("p.py", 1, (), ("top.py",)),
        Row("q.py", 1, (), ("top.py",)),
        Row("top.py", 1, ("p.py", "q.py"), ()),
    ]
    That(direct_waits(rows)["top.py"]).equals(("p.py", "q.py"))


def test_the_direct_waits_are_sorted() -> None:
    """The reduction is deterministic whatever order the waits arrived in."""
    # ⚑ TWELVE LEAVES, NOT TWO: the waits pass through a set whose order is the hash seed's, and
    # two strings come out sorted half the time. A mutant that dropped the sort survived one gate
    # run for that reason (measured 2026-10-11); twelve make it a one-in-479-million chance.
    names = [f"leaf{n:02d}.py" for n in range(12)]
    rows = [Row(name, 1, (), ("top.py",)) for name in names]
    rows.append(Row("top.py", 1, tuple(reversed(names)), ()))
    That(direct_waits(rows)["top.py"]).equals(tuple(names))


def test_a_file_that_waits_on_nothing_has_no_direct_waits() -> None:
    """A leaf maps to the empty tuple, and a graph of no rows to the empty dict."""
    That(direct_waits([Row("a.py", 1, (), ())])).equals({"a.py": ()})
    That(direct_waits([])).equals({})


def test_the_closure_of_the_reduction_is_the_original_waits() -> None:
    """No order is lost: walking the direct waits reaches exactly each file's full waits."""
    rows = [
        Row("a.py", 1, (), ()),
        Row("b.py", 1, ("a.py",), ()),
        Row("c.py", 1, ("a.py", "b.py"), ()),
        Row("d.py", 1, ("a.py", "b.py", "c.py"), ()),
        Row("e.py", 1, ("a.py", "b.py", "c.py", "d.py"), ()),
    ]
    direct = direct_waits(rows)
    graph = {file: list(waits) for file, waits in direct.items()}
    for row in rows:
        That(cone(row.file, graph) - {row.file}).equals(set(row.waits_on))
    holds(sum(len(waits) for waits in direct.values()) < sum(len(r.waits_on) for r in rows))
