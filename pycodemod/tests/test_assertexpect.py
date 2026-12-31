# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for the assert-to-expect planner (W4075, W4106): each shape maps as designed.

⚑ THE CONTROLS ARE THE CASES THAT MUST NOT CHANGE: a comparison keeps its operand order, a name read
again is rebound and one never read again is not, a member expression is never assigned to, and a
module with no `assert` comes back byte for byte.
"""

from __future__ import annotations

from mikemol.expect import Having, That, holds, needed

from mikemol.pycodemod import assertexpect

_HEAD = "def test_x(x, y) -> None:\n"
_TWO = 2
_CONSTANT = "K = 1\n\n\ndef test_k() -> None:\n"


def _plan(*lines: str) -> assertexpect.Planned:
    return assertexpect.plan(_HEAD + "".join(f"    {line}\n" for line in lines))


def test_a_comparison_keeps_its_operand_order_on_a_receiver() -> None:
    """`a == b` is `That(a).equals(b)`, and the four kin keep the actual value on the left."""
    planned = _plan("assert a == b", "assert a != b", "assert a is b", "assert a is not b")
    Having(planned.text).contains("That(a).equals(b)")
    Having(planned.text).contains("That(a).not_equals(b)")
    Having(planned.text).contains("That(a).is_same(b)")
    Having(planned.text).contains("That(a).not_same(b)")
    Having(planned.text.replace("assertexpect", "")).lacks("assert")
    That(planned.converted).equals(len(("==", "!=", "is", "is not")))


def test_membership_puts_the_container_on_the_receiver() -> None:
    """`x in c` is `Having(c).contains(x)` and `x not in c` is `Having(c).lacks(x)`."""
    planned = _plan("assert x in c", "assert x not in c")
    Having(planned.text).contains("Having(c).contains(x)")
    Having(planned.text).contains("Having(c).lacks(x)")


def test_a_message_becomes_the_last_argument() -> None:
    """`assert a == b, why` is `That(a).equals(b, why)`; the message is the check's reason."""
    planned = _plan('assert a == b, "why"', 'assert not ok, "bad"')
    Having(planned.text).contains('That(a).equals(b, "why")')
    Having(planned.text).contains('holds(not ok, "bad")')


def test_a_name_read_again_is_rebound_and_one_never_read_again_is_not() -> None:
    """`x is not None` narrows `x`, so `x = present(x)` when `x` is read after; else a bare call."""
    again = _plan("assert x is not None", "use(x)")
    Having(again.text).contains("x = present(x)")
    never = _plan("assert x is not None", "use(y)")
    Having(never.text).lacks("x = present(x)")
    Having(never.text).contains("    present(x)\n")


def test_isinstance_and_a_bare_value_rebind_the_same_way() -> None:
    """`isinstance(x, T)` is `x = instance(x, T)` and a bare `assert x` is `x = needed(x)`."""
    planned = _plan("assert isinstance(x, T)", "assert y", "use(x, y)")
    Having(planned.text).contains("x = instance(x, T)")
    Having(planned.text).contains("y = needed(y)")
    holds(not planned.listed)


def test_a_member_expression_read_again_is_never_assigned_and_is_listed() -> None:
    """`a.b = present(a.b)` is an assignment a frozen dataclass refuses: `holds`, and a row."""
    planned = _plan("assert a.b is not None", "use(a.b)")
    Having(planned.text).contains("holds(a.b is not None)")
    Having(planned.text).lacks("a.b = ")
    That([(row[1], "alias" in row[2]) for row in planned.listed]).equals([("test_x", True)])
    unread = _plan("assert a.b is not None", "use(c)")
    Having(unread.text).contains("    present(a.b)\n")
    holds(not unread.listed)


def test_a_name_the_function_does_not_bind_is_never_rebound_and_is_listed() -> None:
    """`K = present(K)` would make K local and raise: a module constant or closure gets `holds`."""
    module = assertexpect.plan(_CONSTANT + "    assert K is not None\n    use(K)\n")
    Having(module.text).contains("holds(K is not None)")
    Having(module.text).lacks("K = present(K)")
    That([(row[1], "does not bind" in row[2]) for row in module.listed]).equals([("test_k", True)])
    closure = assertexpect.plan(
        "def outer() -> None:\n    k = 1\n\n    def test_k() -> None:\n"
        "        assert k is not None\n        use(k)\n"
    )
    Having(closure.text).lacks("k = present(k)")
    That([row[1] for row in closure.listed]).equals(["test_k"])


def test_a_name_bound_in_the_function_is_rebound_and_one_not_read_again_stands_alone() -> None:
    """The controls: an assigned local rebinds; an unbound name never read again is a bare call."""
    local = _plan("z = make()", "assert z is not None", "use(z)")
    Having(local.text).contains("z = present(z)")
    holds(not local.listed)
    alone = assertexpect.plan(_CONSTANT + "    assert K is not None\n")
    Having(alone.text).contains("    present(K)\n")
    holds(not alone.listed)


def test_isinstance_with_a_tuple_of_types_is_holds_and_listed() -> None:
    """A tuple of types gives no single `T`, so it is `holds(...)` and named for the caller."""
    planned = _plan("assert isinstance(x, (A, B))")
    Having(planned.text).contains("holds(isinstance(x, (A, B)))")
    That(len(planned.listed)).equals(1)


def test_any_other_shape_is_holds_or_needed_and_nothing_is_skipped() -> None:
    """An ordering, `not x` and a call each become a call; a statement is never left an `assert`."""
    planned = _plan("assert a < b", "assert not x", "assert f(y)", "assert a < b < c")
    Having(planned.text).contains("holds(a < b)")
    Having(planned.text).contains("holds(not x)")
    Having(planned.text).contains("needed(f(y))")
    Having(planned.text).contains("holds(a < b < c)")
    That(planned.converted).equals(len(("<", "not", "call", "chain")))


def test_the_expect_import_is_added_once_and_merged_into_one_already_there() -> None:
    """Only the names used are imported; an existing line gains the missing ones, no second."""
    body = "    assert a in c\n    assert b == d\n"
    source = "from mikemol.expect import That\n\n" + _HEAD + body
    planned = assertexpect.plan(source)
    That(planned.text.count("from mikemol.expect import")).equals(1)
    Having(planned.text).contains("from mikemol.expect import Having, That")
    fresh = _plan("assert a == b")
    needed(fresh.text.startswith("from mikemol.expect import That\n"))


def test_a_module_with_no_assert_comes_back_byte_for_byte() -> None:
    """Nothing to convert, so no import is added and the text is the input."""
    source = "import os\n\n\ndef f() -> int:\n    return 1\n"
    planned = assertexpect.plan(source)
    That(planned.text).equals(source)
    That(planned.converted).equals(0)


def test_a_trailing_comma_in_an_operand_goes_so_the_formatter_lays_it_out_afresh() -> None:
    """A list loses its last comma, a tuple of two or more too, and a one-element tuple keeps it."""
    listing = "assert xs == [\n        1,\n        2,\n    ]"
    planned = _plan(listing, "assert t == (1, 2,)", "assert u == (1,)")
    Having(planned.text).contains("equals([\n        1,\n        2\n    ])")
    Having(planned.text).contains("equals((1, 2))")
    Having(planned.text).contains("equals((1,))")


def test_a_parenthesised_operand_keeps_its_parentheses() -> None:
    """A tuple operand needs them: stripping `(0, 1)` would make two arguments of one."""
    planned = _plan("assert r == (0, {})")
    Having(planned.text).contains("That(r).equals((0, {}))")
