# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""A debt file's row: ready when it waits on nothing, and ready files sort first."""

from __future__ import annotations

from mikemol.expect import That, holds, needed

from mikemol.debtplan.rows import Row, order_key


def test_a_row_waiting_on_nothing_is_ready() -> None:
    """A row with no waits can be edited now."""
    needed(Row("a.py", 1, (), ()).ready)


def test_a_row_waiting_on_something_is_not_ready() -> None:
    """A single wait makes a row not ready."""
    holds(not Row("a.py", 1, ("b.py",), ()).ready)


def test_the_order_key_is_waits_then_negated_dependents_then_name() -> None:
    """The key of a row with two waits, one dependent and a name is the triple of those."""
    That(order_key(Row("a.py", 3, ("x.py", "y.py"), ("p.py",)))).equals((2, -1, "a.py"))


def test_ready_rows_sort_first_and_the_most_depended_on_lead_them() -> None:
    """Ready rows come before a waiting one, and among them the one most files wait behind."""
    rows = [
        Row("z.py", 1, ("a.py",), ()),
        Row("b.py", 1, (), ()),
        Row("c.py", 1, (), ("z.py", "q.py")),
        Row("a.py", 1, (), ("z.py",)),
    ]
    That([row.file for row in sorted(rows, key=order_key)]).equals(["c.py", "a.py", "b.py", "z.py"])


def test_equal_rows_sort_by_name() -> None:
    """With the same waits and dependents, the name decides."""
    rows = [Row("b.py", 1, (), ()), Row("a.py", 1, (), ())]
    That([row.file for row in sorted(rows, key=order_key)]).equals(["a.py", "b.py"])


def test_a_row_with_an_unsettled_name_is_not_ready_though_it_waits_on_no_file() -> None:
    """An ambiguous import hides an edge, so the order behind it is unknown: not ready."""
    holds(not Row("a.py", 1, (), (), ("m",)).ready)


def test_a_row_with_no_unsettled_name_defaults_to_none() -> None:
    """The unsettled names are empty unless a plan says otherwise."""
    That(Row("a.py", 1, (), ()).unsettled).equals(())


def test_an_unsettled_name_counts_as_a_wait_in_the_order_key() -> None:
    """Two files waited on and one name unsettled is three waits."""
    That(order_key(Row("a.py", 3, ("x.py", "y.py"), (), ("m",)))).equals((3, 0, "a.py"))


def test_a_row_held_by_an_unsettled_name_sorts_after_a_ready_one() -> None:
    """The ready file leads, though the held one has more files waiting behind it."""
    rows = [Row("held.py", 1, (), ("p.py", "q.py"), ("m",)), Row("free.py", 1, (), ())]
    That([row.file for row in sorted(rows, key=order_key)]).equals(["free.py", "held.py"])
