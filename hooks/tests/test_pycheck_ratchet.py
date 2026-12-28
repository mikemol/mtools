# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The ratchet stage judges ruff and mypy against committed baselines and names what rose."""

import io
import json
from pathlib import Path

from mikemol.expect import Having, That, holds

from mikemol.hooks import pycheck_ratchet, pyratchet
from mikemol.hooks.pycheck_ratchet import Tools

type Row = dict[str, str | None]

_BASE = {
    pycheck_ratchet.RUFF_BASELINE: '{"a.py": {"E501": 2}}',
    pycheck_ratchet.MYPY_BASELINE: '{"a.py": {"misc": 1}}',
}


def _ruff_json(root: Path, count: int) -> str:
    rows: list[Row] = [{"filename": str(root / "a.py"), "code": "E501"}] * count
    return json.dumps(rows)


def _mypy_lines(root: Path, count: int) -> str:
    row: Row = {"file": str(root / "a.py"), "severity": "error", "code": "misc"}
    return "\n".join([json.dumps(row)] * count)


def _tools(root: Path, files: dict[str, str], counts: tuple[int, int], ran: list[str]) -> Tools:
    def ruff(_root: Path) -> str:
        ran.append("ruff")
        return _ruff_json(root, counts[0])

    def mypy(_root: Path) -> str:
        ran.append("mypy")
        return _mypy_lines(root, counts[1])

    return Tools(ruff, mypy, lambda path: files.get(path.name))


def test_no_rise_exits_zero_and_reports_both_totals_on_stdout(tmp_path: Path) -> None:
    """A count at or under its baseline passes, and each tool's totals are said."""
    out, err, ran = io.StringIO(), io.StringIO(), list[str]()
    tools = _tools(tmp_path, _BASE, (2, 0), ran)
    That(pycheck_ratchet.ratchet(tmp_path, tools, out, err)).equals(0)
    That(out.getvalue()).equals("ruff: 2 findings, baseline 2\nmypy: 0 findings, baseline 1\n")
    holds(not err.getvalue())


def test_a_rise_in_either_tool_exits_four_and_names_it_on_stderr(tmp_path: Path) -> None:
    """One tool over its baseline refuses the whole stage, and the other's verdict still prints."""
    out, err, ran = io.StringIO(), io.StringIO(), list[str]()
    tools = _tools(tmp_path, _BASE, (3, 1), ran)
    That(pycheck_ratchet.ratchet(tmp_path, tools, out, err)).equals(pyratchet.EXIT_RISE)
    Having(err.getvalue()).contains("a.py: E501 3 > baseline 2")
    That(out.getvalue()).equals("mypy: 1 findings, baseline 1\n")


def test_a_missing_baseline_judges_nothing_and_runs_neither_tool(tmp_path: Path) -> None:
    """Absent is not clean: exit 7, a line saying so, and no tool started."""
    out, err, ran = io.StringIO(), io.StringIO(), list[str]()
    only_ruff = {pycheck_ratchet.RUFF_BASELINE: _BASE[pycheck_ratchet.RUFF_BASELINE]}
    tools = _tools(tmp_path, only_ruff, (0, 0), ran)
    That(pycheck_ratchet.ratchet(tmp_path, tools, out, err)).equals(
        pycheck_ratchet.EXIT_NOT_CHECKED
    )
    That(err.getvalue()).equals(pycheck_ratchet.NO_BASELINE)
    That(ran).equals([])


def test_an_unreadable_baseline_is_not_a_baseline() -> None:
    """Text that is not a JSON object is None, the same as a missing file."""
    That(pycheck_ratchet.baseline("not json")).is_same(None)
    That(pycheck_ratchet.baseline("[1]")).is_same(None)
    That(pycheck_ratchet.baseline(None)).is_same(None)
    That(pycheck_ratchet.baseline('{"a.py": {"E501": 1}}')).equals({"a.py": {"E501": 1}})
