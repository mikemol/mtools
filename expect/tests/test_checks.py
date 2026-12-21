# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for the assertion helpers: each check passes, fails and says why (W4102).

⚑ THIS FILE WRITES NO `assert` STATEMENT, because that is the exemption the helpers retire. A
failure path is `pytest.raises(AssertionError, match=...)`; a pass path is a call that must return.
A helper that never raises fails the first kind, one that always raises fails the second. The value
forms are read back with `That(...).equals`, which the first tests pin on their own, so nothing
checks itself. The type-level property is witnessed in test_static_checks.py.
"""

from __future__ import annotations

import importlib.util
from typing import TYPE_CHECKING

import pytest

from mikemol.expect import Having, That, holds, instance, needed, present

if TYPE_CHECKING:
    from pathlib import Path

_ONE = 1
_TWO = 2


def test_equals_passes_for_equal_values_and_names_both_when_they_differ() -> None:
    """A difference names the check as written and both operands."""
    That(_ONE).equals(_ONE)
    said = r"equals failed: That\(_ONE\).equals\(_TWO\)\n  actual:   1\n  expected: 2"
    with pytest.raises(AssertionError, match=said):
        That(_ONE).equals(_TWO)


def test_not_equals_passes_for_different_values_and_names_the_value_when_equal() -> None:
    """Equal values fail and the value is shown once."""
    That(_ONE).not_equals(_TWO)
    said = r"not_equals failed: That\(_ONE\).not_equals\(_ONE\)\n  both:     1"
    with pytest.raises(AssertionError, match=said):
        That(_ONE).not_equals(_ONE)


def test_contains_and_lacks_are_each_others_opposite() -> None:
    """A part in the whole passes `contains` and fails `lacks`, and the other way round."""
    Having([_ONE, _TWO]).contains(_ONE)
    Having([_ONE, _TWO]).lacks(3)
    with pytest.raises(AssertionError, match=r"contains failed: .*\n  part:  3\n  whole: \[1, 2\]"):
        Having([_ONE, _TWO]).contains(3)
    with pytest.raises(AssertionError, match=r"lacks failed: .*\n  part:  1\n  whole: \[1, 2\]"):
        Having([_ONE, _TWO]).lacks(_ONE)


def test_is_same_and_not_same_compare_identity_not_equality() -> None:
    """Two equal lists are not the same object."""
    left = [_ONE]
    right = [_ONE]
    That(left).is_same(left)
    That(left).not_same(right)
    with pytest.raises(AssertionError, match=r"is_same failed: "):
        That(left).is_same(right)
    with pytest.raises(AssertionError, match=r"not_same failed: "):
        That(left).not_same(left)


def test_holds_passes_for_true_and_fails_for_false() -> None:
    """The general form: a false condition fails and names the statement."""
    holds(_ONE < _TWO)
    with pytest.raises(AssertionError, match=r"holds failed: holds\(_TWO < _ONE\)"):
        holds(_TWO < _ONE)


def test_a_given_reason_replaces_the_statement_text() -> None:
    """With a `why` the message says it, and does not print the statement."""
    with pytest.raises(AssertionError, match=r"^equals failed: because\n"):
        That(_ONE).equals(_TWO, "because")


def test_a_statement_over_several_lines_is_printed_whole() -> None:
    """The frame's position spans the call, so the message names every line of it."""
    with pytest.raises(AssertionError, match=r"equals failed: That\(_ONE\).equals\( _TWO, \)"):
        That(_ONE).equals(
            _TWO,
        )


def test_a_statement_whose_source_is_gone_says_so(tmp_path: Path) -> None:
    """A module whose file is deleted before its check fails prints the note, as in production.

    The module removes its own file and clears `linecache` before it calls the check, so the
    source cannot be read when the failure message is built, and the check still fails.
    """
    path = tmp_path / "gone.py"
    path.write_text(
        "import linecache\n"
        "import pathlib\n"
        "from mikemol.expect import That\n"
        "pathlib.Path(__file__).unlink()\n"
        "linecache.clearcache()\n"
        "That(1).equals(2)\n",
        encoding="utf-8",
    )
    spec = present(importlib.util.spec_from_file_location("gone", path))
    loader = present(spec.loader)
    module = importlib.util.module_from_spec(spec)
    with pytest.raises(AssertionError, match=r"equals failed: \(source unavailable\)"):
        loader.exec_module(module)


def test_a_failure_traceback_ends_on_the_test_line() -> None:
    """The helpers hide their own frames, so the reading is the test's line, not a helper's."""
    with pytest.raises(AssertionError) as caught:
        That(_ONE).equals(_TWO)
    shown = caught.traceback.filter(caught)
    That(shown[-1].name).equals("test_a_failure_traceback_ends_on_the_test_line")


def test_present_returns_a_value_and_refuses_none() -> None:
    """`present` hands back what it was given, and None fails."""
    That(present(_ONE)).equals(_ONE)
    with pytest.raises(AssertionError, match=r"present failed: .*\n  value: None"):
        present(None)


def test_instance_returns_a_value_of_the_kind_and_refuses_another() -> None:
    """`instance` narrows to the kind; a value of another kind fails and names its type."""
    That(instance("text", str)).equals("text")
    with pytest.raises(AssertionError, match=r"instance failed: .*\n  value: 1 of int"):
        instance(_ONE, str)


def test_needed_refuses_every_falsy_value_not_only_none() -> None:
    """`needed` is `assert x`: an empty string fails as None does."""
    That(needed("text")).equals("text")
    with pytest.raises(AssertionError, match=r"needed failed: .*\n  value: ''"):
        needed("")
    with pytest.raises(AssertionError, match=r"needed failed: .*\n  value: None"):
        needed(None)
