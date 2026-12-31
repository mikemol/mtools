# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `type-alias`'s measure: it counts the `type X = ...` statements a file holds."""

from __future__ import annotations

from collections import Counter
from pathlib import Path

from mikemol.expect import That

from mikemol.pycodemod.cli_typealias import STATEMENT, measure
from mikemol.pycodemod.cli_typedargs import run_tool

NAME = "mod.py"
TWO = 2


def _measure(root: Path, text: str) -> Counter[str] | str:
    (root / NAME).write_text(text, encoding="utf-8")
    return measure(root, Path(NAME), run_tool)


def test_each_type_statement_is_one_finding(tmp_path: Path) -> None:
    """⚑ Two aliases and a plain assignment: the count is the statements, nothing else."""
    text = "type A = int\ntype B = str\nC = float\n"
    That(_measure(tmp_path, text)).equals(Counter({STATEMENT: TWO}))


def test_a_file_without_a_type_statement_has_no_findings(tmp_path: Path) -> None:
    """⚑ A clean file is an empty multiset, which is what makes a fall to zero acceptable."""
    That(_measure(tmp_path, "C = int\n")).equals(Counter())


def test_a_file_that_does_not_parse_is_a_reason_not_a_count(tmp_path: Path) -> None:
    """⚑ A tool that could not read the file is not a clean bill: the judge sees a string."""
    That(_measure(tmp_path, "type = = =\n")).equals("the file does not parse")


def test_a_file_that_cannot_be_read_is_a_reason_not_a_count(tmp_path: Path) -> None:
    """⚑ A missing file is the same answer as an unparseable one: no count, a reason."""
    That(measure(tmp_path, Path("gone.py"), run_tool)).equals("the file does not parse")
