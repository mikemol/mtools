# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""W3498: every finding of the earlier warm checks is answered by a name that exists.

The table is `instruments/worktreereap_remove_findings.py`. What is tested is that its answers are
lookups that hold: each named test is a `def` of the device's test module, each named row a label
of the plant table, each absent phrase gone, each slice-2 name still out of the module (and no
more: no input holds the slice), and that
`problems` reports each kind of defect when one is planted.
"""

import importlib.util
import sys
from pathlib import Path
from typing import Protocol, cast

import pytest
from mikemol.expect import Having, That, holds, needed

_NAME = "worktreereap_remove_{}"
_INSTRUMENTS = Path(__file__).with_name("instruments")
_REASON = "the instrument the reviewer used is gone and its evidence was not kept anywhere"
_UNLANDED = "test_a_name_for_a_slice_that_has_not_landed"
_UNANSWERED = frozenset(
    {
        "R481 V24",
        "R481 V27",
        "R493 V22",
        "R510 C-instr-wall",
        "R510 C-instr-provenance",
        "R510 C-bazel",
        "R510 C-recut",
    }
)


class _Finding(Protocol):
    source: str
    id: str
    verdict: str
    tests: tuple[str, ...]
    rows: tuple[str, ...]
    slice2: tuple[str, ...]
    absent: tuple[str, ...]
    card: str
    note: str


class _Make(Protocol):
    """The constructor of a finding."""

    def __call__(self, *args: object, **fields: object) -> _Finding: ...


class _Findings(Protocol):
    """The surface of the findings table this test reads."""

    FINDINGS: tuple[_Finding, ...]
    COUNTS: dict[str, int]
    Finding: _Make

    def problems(
        self,
        findings: tuple[_Finding, ...],
        device: str,
        labels: frozenset[str],
    ) -> list[str]: ...


class _Row(Protocol):
    name: str


class _Plants(Protocol):
    """The surface of the plant table this test reads."""

    ROWS: tuple[_Row, ...]

    def label_of(self, row: _Row) -> str: ...


def _load(stem: str) -> object:
    # ⚑ LOADED BY PATH, as the plant table's own test does: the instruments sit beside the tests
    # and neither the bazel test runner nor mypy has `tests` on its path.
    name = _NAME.format(stem)
    spec = needed(importlib.util.spec_from_file_location(name, _INSTRUMENTS / f"{name}.py"))
    loader = needed(spec.loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # a dataclass finds its own module here
    loader.exec_module(module)
    return module


findings = cast("_Findings", _load("findings"))
plants = cast("_Plants", _load("plants"))
_DEVICE = Path(__file__).with_name("test_worktreereap_remove.py").read_text()
_LABELS = frozenset(plants.label_of(row) for row in plants.ROWS)


def _problems(table: tuple[_Finding, ...], device: str = _DEVICE) -> list[str]:
    """Return what `problems` says of a table, against the device as given.

    Args:
        table: the findings to check.
        device: the device's test module as text.

    Returns:
        the lines of `problems`.

    """
    return findings.problems(table, device, _LABELS)


def _answers(item: _Finding) -> dict[str, object]:
    """Return the answer fields of a finding by name.

    Args:
        item: the finding.

    Returns:
        its tests, rows, slice-2 names, absent phrases and card, each under its own name.

    """
    return {
        "tests": item.tests,
        "rows": item.rows,
        "slice2": item.slice2,
        "absent": item.absent,
        "card": item.card,
    }


def _first_with(field: str) -> _Finding:
    """Return the first finding whose named field is not empty.

    Args:
        field: the attribute that must be non-empty.

    Returns:
        the finding.

    Raises:
        LookupError: no finding has it.

    """
    for item in findings.FINDINGS:
        if _answers(item)[field]:
            return item
    message = f"no finding has {field}"
    raise LookupError(message)


def _swapped(old: _Finding, new: _Finding) -> tuple[_Finding, ...]:
    """Return the table with one finding replaced.

    Args:
        old: the finding to replace, one of the table's.
        new: what takes its place.

    Returns:
        the whole table.

    """
    return tuple(new if item is old else item for item in findings.FINDINGS)


def _with(old: _Finding, **change: tuple[str, ...]) -> tuple[_Finding, ...]:
    """Return the table with `old` rebuilt, the tuple fields named in `change` replaced.

    Args:
        old: the finding to rebuild, one of the table's.
        change: the tuple-valued fields to replace.

    Returns:
        the whole table.

    """
    new = findings.Finding(
        old.source,
        old.id,
        old.verdict,
        tests=change.get("tests", old.tests),
        rows=change.get("rows", old.rows),
        slice2=change.get("slice2", old.slice2),
        absent=change.get("absent", old.absent),
        card=old.card,
        note=old.note,
    )
    return _swapped(old, new)


def _reworded(old: _Finding, verdict: str, card: str) -> tuple[_Finding, ...]:
    """Return the table with `old` rebuilt with a verdict and a card.

    Args:
        old: the finding to rebuild, one of the table's.
        verdict: its new verdict.
        card: its new card.

    Returns:
        the whole table.

    """
    new = findings.Finding(
        old.source,
        old.id,
        verdict,
        tests=old.tests,
        rows=old.rows,
        slice2=old.slice2,
        absent=old.absent,
        card=card,
        note=old.note,
    )
    return _swapped(old, new)


def _bare(note: str) -> tuple[_Finding, ...]:
    """Return the table with one finding stripped of all that answers it, and the note given.

    Args:
        note: the note it keeps.

    Returns:
        the whole table.

    """
    old = _first_with("tests")
    new = findings.Finding(
        old.source,
        old.id,
        old.verdict,
        tests=(),
        rows=(),
        slice2=(),
        absent=(),
        card="",
        note=note,
    )
    return _swapped(old, new)


def test_the_table_answers_every_finding_against_the_device_as_it_stands() -> None:
    """W3498: no finding names a test, row, phrase or card that is not there."""
    That(_problems(findings.FINDINGS)).equals([])


def test_each_warm_check_lists_the_rows_its_verdict_file_had() -> None:
    """W3498: 12 of R481, 18 of R493 and 12 of R510 are listed."""
    counted = {
        source: len([item for item in findings.FINDINGS if item.source == source])
        for source in findings.COUNTS
    }
    That(counted).equals(findings.COUNTS)


def test_the_findings_that_name_nothing_are_the_ones_about_an_instrument_that_is_gone() -> None:
    """W3498: a finding with no test, row, phrase or card is a known one, and says why."""
    bare = {
        f"{item.source} {item.id}"
        for item in findings.FINDINGS
        if not (item.tests or item.rows or item.absent or item.card)
    }
    # A slice-2 name is not an answer (see the module), so a slice-2-only finding is in this set.
    That(frozenset(bare)).equals(_UNANSWERED)
    needed(all(item.note for item in findings.FINDINGS))


def test_a_finding_listed_twice_is_reported() -> None:
    """W3498: a duplicate is a defect of the table."""
    table = (*findings.FINDINGS, findings.FINDINGS[0])
    needed(any("listed twice" in line for line in _problems(table)))


def test_a_wrong_count_is_reported() -> None:
    """W3498: a finding left out is a defect of the table."""
    needed(any("findings listed" in line for line in _problems(findings.FINDINGS[1:])))


def test_an_unknown_verdict_is_reported() -> None:
    """W3498: a verdict that is not one of the three is a defect."""
    old = findings.FINDINGS[0]
    table = _reworded(old, "CONSISTENT", old.card)
    needed(any("is not one of the three" in line for line in _problems(table)))


def test_a_test_that_is_no_def_of_the_device_is_reported() -> None:
    """W3498: a named test the module does not define is a defect."""
    table = _with(_first_with("tests"), tests=("test_no_such_test",))
    needed(any("test_no_such_test" in line for line in _problems(table)))


def test_a_row_that_is_no_label_of_the_table_is_reported() -> None:
    """W3498: a named row the plant table does not have is a defect."""
    table = _with(_first_with("rows"), rows=("Z9",))
    needed(any("row Z9" in line for line in _problems(table)))


def test_a_phrase_the_module_still_contains_is_reported() -> None:
    """W3498: an absent phrase that is back in the module is a defect."""
    phrase = _first_with("absent").absent[0]
    Having(_DEVICE).lacks(phrase)
    needed(
        any(phrase in line for line in _problems(findings.FINDINGS, _DEVICE + f"\n# {phrase}\n"))
    )


def _pending(note: str) -> tuple[_Finding, ...]:
    """Return the table with its first finding resting on a slice-2 name and nothing else.

    ⚑ BUILT HERE, NOT TAKEN FROM THE TABLE (W4676): slice 2 landed, so no finding of the table
    names a slice-2 test any more, and the mechanism is pinned against a name of a slice that has
    not landed.

    Args:
        note: the note it keeps.

    Returns:
        the whole table.

    """
    old = findings.FINDINGS[0]
    new = findings.Finding(
        old.source,
        old.id,
        old.verdict,
        tests=(),
        rows=(),
        slice2=(_UNLANDED,),
        absent=(),
        card="",
        note=note,
    )
    return _swapped(old, new)


def test_a_slice_2_name_that_has_landed_in_the_module_is_reported() -> None:
    """W3498: a slice-2 name the module now defines belongs in `tests`."""
    device = _DEVICE + f"\n\ndef {_UNLANDED}() -> None:\n    pass\n"
    needed(any("move it to tests" in line for line in _problems(_pending(_REASON), device)))


def test_no_finding_rests_on_a_slice_2_name_alone() -> None:
    """W3498: a slice-2 name is checked against nothing, so none is an answer by itself.

    No input here holds the unlanded slice's bytes. The names are only checked to be absent from
    the device's module; a finding that has nothing else answering it is not answered.
    """
    alone = [
        f"{item.source} {item.id}"
        for item in findings.FINDINGS
        if item.slice2 and not (item.tests or item.rows or item.absent or item.card)
    ]
    That(alone).equals([])


def test_a_finding_resting_on_a_slice_2_name_alone_with_no_reason_is_reported() -> None:
    """W3498: a slice-2 name does not count as an answer, so a bare note is a defect."""
    needed(any("nothing answers it" in line for line in _problems(_pending("x"))))


@pytest.mark.parametrize("card", ["3502", "W", "W35x", "w3502", "W3502 and W3503"])
def test_a_card_that_is_not_a_symbol_is_reported(card: str) -> None:
    """W3498: a card is `W` and digits, and nothing else."""
    old = _first_with("card")
    needed(any("is not a symbol" in line for line in _problems(_reworded(old, old.verdict, card))))


def test_a_finding_with_nothing_to_answer_it_and_no_reason_is_reported() -> None:
    """W3498: nothing named and a one-word note is a defect."""
    needed(any("nothing answers it" in line for line in _problems(_bare("x"))))


def test_a_finding_with_nothing_to_answer_it_and_a_reason_is_not_reported() -> None:
    """W3498: nothing named and a stated reason is allowed."""
    holds(not any("nothing answers it" in line for line in _problems(_bare(_REASON))))
