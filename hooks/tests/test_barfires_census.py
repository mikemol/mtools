# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""W3505: the census reads a test as outside when its names reach `_DIST.parent`."""

import importlib.util
import sys
from pathlib import Path
from typing import Protocol, cast

from mikemol.expect import That, holds, needed

_NAME = "barfires_census"
_BAR = Path(__file__).with_name("test_bar_fires.py")
_SYNTHETIC = """
_DIST = Path(__file__).parent.parent
_GATE = _DIST.parent / ".githooks" / "pre-commit"
_PKG = _DIST / "src"
_ONE = _GATE


def _reads_gate():
    return _ONE.read_text()


def _reads_pkg():
    return _PKG.read_text()


def test_direct():
    return _DIST.parent


def test_by_constant():
    return _GATE


def test_by_chain():
    return _reads_gate()


def test_inside():
    return _reads_pkg()


def test_nothing():
    return 1


def _not_a_test():
    return _GATE
"""


class _Reading(Protocol):
    name: str
    outside: bool
    via: tuple[str, ...]


class _Census(Protocol):
    """The surface of the census this test reads."""

    def census(self, source: str) -> list[_Reading]: ...


def _load() -> _Census:
    # ⚑ LOADED BY PATH, as the instrument tests do: neither the bazel runner nor mypy has `tests`
    # on its path.
    path = Path(__file__).with_name("instruments") / f"{_NAME}.py"
    spec = needed(importlib.util.spec_from_file_location(_NAME, path))
    loader = needed(spec.loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules[_NAME] = module  # a dataclass finds its own module here
    loader.exec_module(module)
    return cast("_Census", module)


barfires = _load()


def _by_name(source: str) -> dict[str, _Reading]:
    return {reading.name: reading for reading in barfires.census(source)}


def test_a_test_naming_the_root_directly_reaches_outside() -> None:
    """W3505: `_DIST.parent` in the test's own body is a reach with no names between."""
    reading = _by_name(_SYNTHETIC)["test_direct"]
    needed(reading.outside)
    That(reading.via).equals(())


def test_a_test_reaches_outside_through_a_constant() -> None:
    """W3505: a module constant built from `_DIST.parent` carries the reach to its readers."""
    reading = _by_name(_SYNTHETIC)["test_by_constant"]
    needed(reading.outside)
    That(reading.via).equals(("_GATE",))


def test_a_test_reaches_outside_through_a_chain_of_helpers() -> None:
    """W3505: a helper that reads such a constant carries the reach through two names."""
    reading = _by_name(_SYNTHETIC)["test_by_chain"]
    needed(reading.outside)
    That(reading.via).equals(("_reads_gate", "_ONE", "_GATE"))


def test_a_test_that_reads_only_inside_the_distribution_stays() -> None:
    """W3505: `_DIST / "src"` is inside, so a test reading only it is not a move."""
    holds(not _by_name(_SYNTHETIC)["test_inside"].outside)
    holds(not _by_name(_SYNTHETIC)["test_nothing"].outside)


_CYCLE_HEAD = """
_DIST = Path(__file__).parent.parent


def _c():
    return _DIST.parent


def _b():
    return _a()


def _a():
    return _b() + _c()
"""
_TEST_A = "\n\ndef test_a_first():\n    return _a()\n"
_TEST_B = "\n\ndef test_b_second():\n    return _b()\n"


def test_a_cycle_of_helpers_settles_on_what_its_members_reach_between_them() -> None:
    """W3505: `_a` and `_b` call each other and `_a` reaches the root through `_c`; both reach.

    The walk-order bug this pins: with a cached depth-first walk, `_a` read first left `_b`
    cached as not reaching, so a test of `_b` read as staying although `_b` reaches through `_a`.
    The reading is the same whichever test comes first.
    """
    for tests in (_TEST_A + _TEST_B, _TEST_B + _TEST_A):
        readings = _by_name(_CYCLE_HEAD + tests)
        needed(readings["test_a_first"].outside)
        needed(readings["test_b_second"].outside)


def test_only_test_functions_are_read_and_in_module_order() -> None:
    """W3505: a helper that reaches outside is no reading, and the order is the module's."""
    names = [reading.name for reading in barfires.census(_SYNTHETIC)]
    That(names).equals(
        ["test_direct", "test_by_constant", "test_by_chain", "test_inside", "test_nothing"]
    )


def test_the_real_module_has_tests_on_both_sides_of_the_split() -> None:
    """W3505: test_bar_fires has audit tests that reach outside and tests that stay.

    The count is not pinned here: the move W3507 makes changes it, and the census is what the
    move reads, not a thing the module's size is held to.
    """
    readings = barfires.census(_BAR.read_text())
    needed(any(reading.outside for reading in readings))
    needed(any(not reading.outside for reading in readings))
