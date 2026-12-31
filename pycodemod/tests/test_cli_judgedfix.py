# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `judged-fix`: ruff's fixes run on a copy, and the shared judge decides the write.

W976. ⚑ THE ACCEPTED WRITE IS THE POSITIVE CONTROL: the rejection, the ruff failure and the dry run
only mean something beside a run where the same fix does land.

W978. ⚑ THE SELFTEST IS A SECOND JUDGE: mypy accepting a fix is not the file still working.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from mikemol.expect import Having, That, holds, needed

from mikemol.pycodemod.cli_judgedfix import (
    JudgedFixFlags,
    changed_lines,
    check_select,
    print_judged_fix,
)

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    import pytest

SOURCE = "a = 1\n"
FIXED = "a: int = 1\n"
NAME = "tool.py"
FAILED_RUFF = 2
TWO_ADDED = 2
SELFTEST = "selftest"
SELFTEST_CRASH = 3


class _Tools:
    """A stand-in for the project's ruff, mypy and selftest that records every call."""

    def __init__(self, *, fewer: bool = True, ruff_code: int = 0, selftest_code: int = 0) -> None:
        self.calls: list[list[str]] = []
        self.fewer = fewer
        self.ruff_code = ruff_code
        self.selftest_code = selftest_code
        self.held: list[str] = []

    def __call__(self, argv: Sequence[str], cwd: Path) -> tuple[int, str, str]:
        self.calls.append(list(argv))
        if argv[0] == SELFTEST:
            self.held.append((cwd / NAME).read_text(encoding="utf-8"))
            return self.selftest_code, "97 ok\n", "crashed in parse\n"
        named = cwd / argv[-1]
        if argv[0].endswith("mypy"):
            fixed = ": int" in named.read_text(encoding="utf-8")
            messages = ["a"] if fixed and self.fewer else ["a", "b"]
            lines = [f'{{"file": "{argv[-1]}", "message": "{m}"}}' for m in messages]
            return 1, "\n".join(lines), ""
        if "--isolated" in argv:
            if self.ruff_code != 0:
                return self.ruff_code, "", "ruff is broken"
            text = named.read_text(encoding="utf-8").replace("a = 1", FIXED[:-1])
            named.write_text(text, encoding="utf-8")
        return 0, "", ""

    def planner_call(self) -> list[str]:
        return next(c for c in self.calls if "--isolated" in c)


def _flags(root: Path, *, write: bool, unsafe: bool = False, selftest: str = "") -> JudgedFixFlags:
    return JudgedFixFlags(str(root), "ANN,FA", unsafe=unsafe, write=write, selftest=selftest)


def _target(tmp_path: Path) -> Path:
    target = tmp_path / NAME
    target.write_text(SOURCE, encoding="utf-8")
    return target


def test_write_lands_the_fix_the_judge_accepts(tmp_path: Path) -> None:
    """The control: the copy is fixed, mypy finds fewer, and the real file takes the candidate."""
    target = _target(tmp_path)
    tools = _Tools()
    That(print_judged_fix([str(target)], _flags(tmp_path, write=True), tools)).equals(0)
    That(target.read_text(encoding="utf-8")).equals(FIXED)
    call = tools.planner_call()
    That(call[call.index("--select") + 1]).equals("ANN,FA")
    Having(call).lacks("--unsafe-fixes")


def test_a_dry_run_reports_and_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The default is a plan under the label judged-fix: judged, said, untouched."""
    target = _target(tmp_path)
    That(print_judged_fix([str(target)], _flags(tmp_path, write=False), _Tools())).equals(0)
    That(target.read_text(encoding="utf-8")).equals(SOURCE)
    Having(capsys.readouterr().out).contains("judged-fix would-write")


def test_unsafe_adds_the_unsafe_fixes_flag_and_the_fix_runs_isolated_on_a_copy(
    tmp_path: Path,
) -> None:
    """--unsafe reaches ruff; the copy is never in the tree, so no probe is left beside the file."""
    target = _target(tmp_path)
    tools = _Tools()
    print_judged_fix([str(target)], _flags(tmp_path, write=False, unsafe=True), tools)
    Having(tools.planner_call()).contains("--unsafe-fixes")
    holds(not (tmp_path / "probe.py").exists())


def test_a_fix_the_judge_rejects_is_not_written(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Mypy finds no fewer: exit 1, the file keeps its text, the rejection is named."""
    target = _target(tmp_path)
    That(print_judged_fix([str(target)], _flags(tmp_path, write=True), _Tools(fewer=False))).equals(
        1
    )
    That(target.read_text(encoding="utf-8")).equals(SOURCE)
    Having(capsys.readouterr().out).contains("judged-fix rejected")


def test_a_ruff_that_cannot_run_is_a_worklist_row_and_no_write(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Exit 2 from ruff is never a clean bill: the row says so and the file is untouched."""
    target = _target(tmp_path)
    tools = _Tools(ruff_code=FAILED_RUFF)
    That(print_judged_fix([str(target)], _flags(tmp_path, write=True), tools)).equals(1)
    That(target.read_text(encoding="utf-8")).equals(SOURCE)
    Having(capsys.readouterr().out).contains("ruff could not run (exit 2)")


def test_a_selftest_that_passes_sees_the_candidate_and_the_fix_lands(tmp_path: Path) -> None:
    """The control for the second judge: the command ran with the fixed text in the file."""
    target = _target(tmp_path)
    tools = _Tools()
    flags = _flags(tmp_path, write=True, selftest=SELFTEST)
    That(print_judged_fix([str(target)], flags, tools)).equals(0)
    That(tools.held).equals([FIXED])
    That(target.read_text(encoding="utf-8")).equals(FIXED)


def test_a_fix_mypy_accepts_but_the_selftest_refuses_is_not_written(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The bibstruct case: mypy is happy, the file's own selftest crashes, the file is untouched."""
    target = _target(tmp_path)
    tools = _Tools(selftest_code=SELFTEST_CRASH)
    flags = _flags(tmp_path, write=True, selftest=f"{SELFTEST} --check")
    That(print_judged_fix([str(target)], flags, tools)).equals(1)
    That(target.read_text(encoding="utf-8")).equals(SOURCE)
    said = capsys.readouterr().out
    Having(said).contains("selftest failed (exit 3): crashed in parse")
    Having(said).lacks("judged-fix written")


def test_a_rule_selection_must_be_a_comma_list_of_codes() -> None:
    """Anything that could smuggle another ruff option is refused by name."""
    That(check_select("ANN,FA")).is_same(None)
    That(check_select("ANN001")).is_same(None)
    needed(all(check_select(bad) for bad in ("", "ANN,", "ANN --fix", "--unsafe-fixes", "A N")))


def test_changed_lines_counts_every_differing_line() -> None:
    """A changed, an added and a removed line each count once."""
    That(changed_lines("a\nb\n", "a\nc\n")).equals(1)
    That(changed_lines("a\n", "a\nb\nc\n")).equals(TWO_ADDED)
    That(changed_lines("a\nb\n", "a\n")).equals(1)
    That(changed_lines("a\n", "a\n")).equals(0)
