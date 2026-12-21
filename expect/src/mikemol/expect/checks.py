# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Assertion helpers that raise `AssertionError` themselves, so a test needs no `assert` statement.

⚑ WHY THEY EXIST (W4075): ruff's S101 flags the `assert` statement, and the distributions carried
a per-file exemption for it in every test directory. The rule's premise (a stripped assertion) does
not hold in a pytest-rewritten test module, so these helpers are not here for `-O` safety: they are
here so the flagged statement is not written, with one uniform, typed vocabulary in its place.

⚑⚑ THE COMPARISONS ARE METHODS ON A RECEIVER, NOT FUNCTIONS OF TWO ARGUMENTS, AND THAT IS THE
POINT (W4102 review). `assert x == "a"` with `x: int` is a mypy `comparison-overlap` error under
`strict_equality`. A function `equal[T](actual: T, expected: T)` solves `T` as the join of its two
arguments, which is `object`, so the same mistake would pass silently across every migrated test.
`That(actual)` fixes `T` on the actual value's type and `.equals(expected)` takes a `T`, so a
non-overlapping comparison is an `arg-type` error again. `Having(whole)` does the same for
membership. tests/test_static_checks.py runs mypy over snippets so the property cannot regress.

⚑ THREE KINDS. A COMPARISON is a method of `That` or `Having`, called as a statement. A VALUE FORM
(`present`, `instance`, `needed`) returns its argument narrowed, so the later lines of a test
type-check as they did after `assert x is not None`: `x = present(x)`. `holds` is the general
form every shape without a closer helper lands in.

⚑ A FAILURE NAMES THE CHECK AS WRITTEN: both operands' `repr`, and, when no `why` was given, the
source text of the calling statement. The statement's lines come from `linecache` by the line
numbers the calling frame's position names, so a call that spans several lines prints all of them
joined; it prints a note instead when the source file cannot be read. A check that fails raises
`AssertionError`, as the statement did.
"""

import inspect
import linecache
from collections.abc import Container
from typing import NoReturn

_UNREADABLE = "(source unavailable)"


def _calling_statement() -> str:
    """Read the source of the test statement that called a check.

    The stack reads: this function, `_fail`, the check, the test.

    Returns:
        the test statement's lines as `linecache` holds them, joined and stripped, or a note
        when the stack is shallower than a check called from a test, or the position or the
        file is not there.

    """
    frame = inspect.currentframe()
    for _ in range(3):
        frame = frame.f_back if frame is not None else None
    if frame is None:
        return _UNREADABLE
    info = inspect.getframeinfo(frame)
    positions = info.positions
    if positions is None or positions.lineno is None:
        return _UNREADABLE
    lines = linecache.getlines(info.filename)
    if not lines:
        return _UNREADABLE
    stop = positions.end_lineno if positions.end_lineno is not None else positions.lineno
    return " ".join(line.strip() for line in lines[positions.lineno - 1 : stop])


def _fail(kind: str, why: str, detail: str) -> NoReturn:
    """Raise the error a failed check raises.

    Raises:
        AssertionError: always, naming the check, the reason or the statement, and the operands.

    """
    __tracebackhide__ = True
    said = why or _calling_statement()
    text = f"{kind} failed: {said}\n{detail}"
    raise AssertionError(text)


class That[T]:
    """The value under test; each method states one comparison against a value of its type."""

    def __init__(self, actual: T) -> None:
        """Hold the actual value, which fixes the type every comparison below takes."""
        self._actual = actual

    def equals(self, expected: T, why: str = "") -> None:
        """Require `actual == expected`; a difference fails naming both."""
        __tracebackhide__ = True
        if self._actual != expected:
            _fail("equals", why, f"  actual:   {self._actual!r}\n  expected: {expected!r}")

    def not_equals(self, expected: T, why: str = "") -> None:
        """Require `actual != expected`; equal values fail naming the value."""
        __tracebackhide__ = True
        if self._actual == expected:
            _fail("not_equals", why, f"  both:     {self._actual!r}")

    def is_same(self, expected: T, why: str = "") -> None:
        """Require `actual is expected`; two objects fail naming both."""
        __tracebackhide__ = True
        if self._actual is not expected:
            _fail("is_same", why, f"  actual:   {self._actual!r}\n  expected: {expected!r}")

    def not_same(self, expected: T, why: str = "") -> None:
        """Require `actual is not expected`; one object fails naming it."""
        __tracebackhide__ = True
        if self._actual is expected:
            _fail("not_same", why, f"  both:     {self._actual!r}")


class Having[T]:
    """The container under test; each method states one membership of its item type."""

    def __init__(self, whole: Container[T]) -> None:
        """Hold the container, which fixes the item type every membership below takes."""
        self._whole = whole

    def contains(self, part: T, why: str = "") -> None:
        """Require `part in whole`; a missing part fails naming both."""
        __tracebackhide__ = True
        if part not in self._whole:
            _fail("contains", why, f"  part:  {part!r}\n  whole: {self._whole!r}")

    def lacks(self, part: T, why: str = "") -> None:
        """Require `part not in whole`; a present part fails naming both."""
        __tracebackhide__ = True
        if part in self._whole:
            _fail("lacks", why, f"  part:  {part!r}\n  whole: {self._whole!r}")


def holds(condition: bool, why: str = "") -> None:
    """Require `condition`, the form every shape without a closer helper lands in."""
    __tracebackhide__ = True
    if not condition:
        _fail("holds", why, "")


def present[T](value: T | None, why: str = "") -> T:
    """Require `value is not None` and hand it back narrowed.

    Returns:
        the value, typed without `None`; a None fails the check.

    """
    __tracebackhide__ = True
    if value is None:
        _fail("present", why, "  value: None")
    return value


def instance[T, U](value: U, kind: type[T], why: str = "") -> T:
    """Require `isinstance(value, kind)` and hand the value back as that type.

    Returns:
        the value, typed as `kind`; a value of another type fails the check, naming its type.

    """
    __tracebackhide__ = True
    if not isinstance(value, kind):
        _fail("instance", why, f"  value: {value!r} of {type(value).__name__}")
    return value


def needed[T](value: T | None, why: str = "") -> T:
    """Require `value` to be truthy and hand it back narrowed, as `assert value` did.

    Returns:
        the value, typed without `None`; None, an empty value or any false one fails the check.

    """
    __tracebackhide__ = True
    if not value:
        _fail("needed", why, f"  value: {value!r}")
    return value
