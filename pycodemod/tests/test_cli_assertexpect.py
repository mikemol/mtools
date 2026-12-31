# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `assert-expect`: a file goes only when no `assert` is left and mypy said no more.

⚑ THE CONTROL IS A REWRITE MYPY DISLIKES: a candidate that reads as a new type error is refused
and the file stays as it was, so a conversion that trades an `assert` for a type error never lands.
The stub stands in for the project's mypy and ruff and counts what each would, from the text.
"""

from __future__ import annotations

import json
from collections import Counter
from typing import TYPE_CHECKING

from mikemol.expect import Having, That, holds

from mikemol.pycodemod.cli_assertexpect import measure, print_assert_expect
from mikemol.pycodemod.cli_typedargs import PROBE_PREFIX, TypedArgsFlags

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    import pytest

    type Runner = Callable[[Sequence[str], Path], tuple[int, str, str]]

_UNRUN = 2
NAME = "test_mod.py"
SOURCE = "def test_a() -> None:\n    assert 1 + 1 == 2\n"
MEMBER = "def test_b(a) -> None:\n    assert a.b is not None\n    use(a.b)\n"
TYPE_ERROR = 'Argument 1 to "equals" has incompatible type "int"'
ASSERT_MESSAGE = "Use of `assert` detected"


def _tools(mypy_says: str | None) -> Runner:
    # A stand-in for the project's mypy and ruff, reading the probe the judge wrote: mypy reports
    # `mypy_says` once the text calls `That(`, ruff reports S101 once per `assert` line.
    def run(argv: Sequence[str], cwd: Path) -> tuple[int, str, str]:
        text = (cwd / argv[-1]).read_text(encoding="utf-8")
        tool = argv[0].rsplit("/", maxsplit=1)[-1]
        if tool == "mypy":
            found = mypy_says is not None and "That(" in text
            record = {"file": argv[-1], "message": mypy_says}
            return (1, json.dumps(record), "") if found else (0, "", "")
        if "S101" in argv:
            count = sum(1 for line in text.splitlines() if line.strip().startswith("assert "))
            records = [{"code": "S101", "message": ASSERT_MESSAGE}] * count
            return (1 if records else 0), json.dumps(records), ""
        return 0, "", ""

    return run


def _flags(root: Path, *, write: bool) -> TypedArgsFlags:
    return TypedArgsFlags(root=str(root), write=write)


def test_a_dry_run_names_the_write_and_changes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The assert goes and mypy adds nothing, so the judge accepts; the dry run leaves the file."""
    target = tmp_path / NAME
    target.write_text(SOURCE, encoding="utf-8")
    code = print_assert_expect([str(target)], _flags(tmp_path, write=False), _tools(None))
    That(code).equals(0)
    That(target.read_text(encoding="utf-8")).equals(SOURCE)
    Having(capsys.readouterr().out).contains("would-write")
    holds(not list(tmp_path.glob(f"{PROBE_PREFIX}*")))


def test_write_lands_the_call_and_its_import(tmp_path: Path) -> None:
    """`--write` puts `That(...).equals(...)` in the assert's place with the import it needs."""
    target = tmp_path / NAME
    target.write_text(SOURCE, encoding="utf-8")
    code = print_assert_expect([str(target)], _flags(tmp_path, write=True), _tools(None))
    written = target.read_text(encoding="utf-8")
    That(code).equals(0)
    Having(written).contains("That(1 + 1).equals(2)")
    Having(written).contains("from mikemol.expect import That")
    Having(written).lacks("assert ")


def test_a_rewrite_that_reads_as_a_new_type_error_is_refused_and_named(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The control: mypy objects to the candidate, so the file is untouched and it is named."""
    target = tmp_path / NAME
    target.write_text(SOURCE, encoding="utf-8")
    code = print_assert_expect([str(target)], _flags(tmp_path, write=True), _tools(TYPE_ERROR))
    That(code).equals(1)
    That(target.read_text(encoding="utf-8")).equals(SOURCE)
    Having(capsys.readouterr().out).contains(f"rejected {target}")


def test_a_member_expression_read_again_is_written_and_listed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`holds` replaces the assert and the row is printed: exit 1, though the file was written."""
    target = tmp_path / NAME
    target.write_text(MEMBER, encoding="utf-8")
    code = print_assert_expect([str(target)], _flags(tmp_path, write=True), _tools(None))
    That(code).equals(1)
    Having(target.read_text(encoding="utf-8")).contains("holds(a.b is not None)")
    Having(capsys.readouterr().out).contains(
        f"refused {target}:2 test_b: a member expression read again"
    )


def test_the_measure_sums_mypy_messages_and_the_assert_findings(tmp_path: Path) -> None:
    """Both tools are asked and their messages add, the assert by its ruff message."""
    (tmp_path / NAME).write_text("x = That(1)\nassert x\n", encoding="utf-8")
    counted = measure(tmp_path, tmp_path.joinpath(NAME).relative_to(tmp_path), _tools(TYPE_ERROR))
    That(counted).equals(Counter({TYPE_ERROR: 1, f"S101: {ASSERT_MESSAGE}": 1}))


def test_a_tool_that_cannot_run_is_an_error_and_never_a_clean_bill(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Mypy exiting 2 gives exit 2 and a named reason, and the file is not written."""
    target = tmp_path / NAME
    target.write_text(SOURCE, encoding="utf-8")

    def broken(argv: Sequence[str], cwd: Path) -> tuple[int, str, str]:
        del argv, cwd
        return _UNRUN, "", "boom"

    code = print_assert_expect([str(target)], _flags(tmp_path, write=True), broken)
    That(code).equals(_UNRUN)
    That(target.read_text(encoding="utf-8")).equals(SOURCE)
    Having(capsys.readouterr().out).contains("mypy could not run (exit 2): boom")
