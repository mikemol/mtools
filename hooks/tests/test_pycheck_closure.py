# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `pycheck_closure`: unclean imports named from debtplan's graph, else silence."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from mikemol.expect import Having, That, present

from mikemol.hooks import pycheck_closure

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

    import pytest

LEDGER_COUNTS: dict[str, int] = {"lib/b.py": 12, "lib/c.py": 3}
PLAN = '{"rows": [{"file": "app/a.py", "waits_on": ["lib/c.py", "lib/b.py"]}]}'
CLEAN_PLAN = '{"rows": [{"file": "app/a.py", "waits_on": []}]}'
B_COUNT = LEDGER_COUNTS["lib/b.py"]
C_COUNT = LEDGER_COUNTS["lib/c.py"]
PLANNER_PATH = Path("/fake/mikemol-debtplan")


def _project(root: Path, ledger: str | None = None) -> None:
    """Make a project with an optional ledger file and a fake planner in its venv."""
    (root / ".claude").mkdir()
    (root / "pyproject.toml").write_text("[project]\nname = 'x'\n", encoding="utf-8")
    planner = root / ".venv" / "bin" / pycheck_closure.PLANNER
    planner.parent.mkdir(parents=True)
    planner.write_text("#!/bin/sh\n", encoding="utf-8")
    if ledger is not None:
        (root / pycheck_closure.LEDGER).write_text(ledger, encoding="utf-8")


def _answers(stdout: str | None, seen: list[str]) -> Callable[[Sequence[str]], str | None]:
    """Build a planner stand-in that records the probe ledger it was given.

    Returns:
        a runner that returns `stdout`, appending the ledger file's text to `seen`.

    """

    def run(argv: Sequence[str]) -> str | None:
        ledger_path = Path(argv[argv.index("--ledger") + 1])
        seen.append(ledger_path.read_text(encoding="utf-8"))
        return stdout

    return run


def test_the_planner_is_found_by_env_then_venv(tmp_path: Path) -> None:
    """The env override wins, then the project's venv; none found is None."""
    That(pycheck_closure.find_planner(tmp_path, {})).is_same(None)
    _project(tmp_path)
    venv = tmp_path / ".venv" / "bin" / pycheck_closure.PLANNER
    That(pycheck_closure.find_planner(tmp_path, {})).equals(venv)
    other = tmp_path / "other-planner"
    other.write_text("", encoding="utf-8")
    env = {pycheck_closure.PLANNER_ENV: str(other)}
    That(pycheck_closure.find_planner(tmp_path, env)).equals(other)


def test_a_ledger_is_a_flat_map_of_counts_and_nothing_else(tmp_path: Path) -> None:
    """A missing ledger, bad JSON, a non-int count and a bool are all None, never partial."""
    _project(tmp_path)
    That(pycheck_closure.read_ledger(tmp_path)).is_same(None)
    ledger = tmp_path / pycheck_closure.LEDGER
    ledger.write_text(json.dumps(LEDGER_COUNTS), encoding="utf-8")
    That(pycheck_closure.read_ledger(tmp_path)).equals(LEDGER_COUNTS)
    ledger.write_text("not json", encoding="utf-8")
    That(pycheck_closure.read_ledger(tmp_path)).is_same(None)
    ledger.write_text('{"a.py": "3"}', encoding="utf-8")
    That(pycheck_closure.read_ledger(tmp_path)).is_same(None)
    ledger.write_text('{"a.py": true}', encoding="utf-8")
    That(pycheck_closure.read_ledger(tmp_path)).is_same(None)


def test_the_frontier_asks_as_if_the_clean_file_had_one_finding(tmp_path: Path) -> None:
    """The throwaway ledger adds the edited file with a count of 1; its waits_on come back."""
    seen: list[str] = []
    found = pycheck_closure.frontier(
        tmp_path, "app/a.py", LEDGER_COUNTS, PLANNER_PATH, _answers(PLAN, seen)
    )
    That(found).equals([("lib/b.py", B_COUNT), ("lib/c.py", C_COUNT)])
    Having(seen[0]).contains('"app/a.py": 1')


def test_an_unreadable_plan_is_none_and_a_file_with_no_row_has_no_frontier(
    tmp_path: Path,
) -> None:
    """A planner that failed or printed junk is None; a plan without the file's row is empty."""
    seen: list[str] = []
    args = (tmp_path, "app/a.py", LEDGER_COUNTS, PLANNER_PATH)
    That(pycheck_closure.frontier(*args, _answers(None, seen))).is_same(None)
    That(pycheck_closure.frontier(*args, _answers("junk", seen))).is_same(None)
    That(pycheck_closure.frontier(*args, _answers('{"rows": []}', seen))).equals([])


def test_the_advice_names_each_unclean_import_with_its_findings() -> None:
    """The context text carries every file and its count, and says the gate judges one file."""
    text = pycheck_closure.advice("app/a.py", [("lib/b.py", B_COUNT), ("lib/c.py", C_COUNT)])
    Having(text).contains("lib/b.py (12)")
    Having(text).contains("lib/c.py (3)")
    Having(text).contains("one file")


def test_context_is_said_only_when_there_is_debt_to_name(tmp_path: Path) -> None:
    """No ledger, no debt among the imports: silence; a ledger and a frontier: the advice."""
    _project(tmp_path)
    target = str(tmp_path / "app" / "a.py")
    That(pycheck_closure.context_for(target, tmp_path, {}, _answers(PLAN, []))).is_same(None)
    (tmp_path / pycheck_closure.LEDGER).write_text(json.dumps(LEDGER_COUNTS), encoding="utf-8")
    clean = pycheck_closure.context_for(target, tmp_path, {}, _answers(CLEAN_PLAN, []))
    That(clean).is_same(None)
    said = pycheck_closure.context_for(target, tmp_path, {}, _answers(PLAN, []))
    said = present(said)
    Having(said).contains("lib/b.py (12)")


def test_a_file_outside_the_project_is_never_advised(tmp_path: Path) -> None:
    """A path that is not under the root says nothing."""
    _project(tmp_path, json.dumps(LEDGER_COUNTS))
    That(pycheck_closure.context_for("/elsewhere/x.py", tmp_path, {}, _answers(PLAN, []))).is_same(
        None
    )


def test_the_planner_runs_and_its_stdout_is_the_answer() -> None:
    """W2203: a planner that exits clean answers with exactly what it printed."""
    That(pycheck_closure.run_planner([sys.executable, "-c", "print('rows')"])).equals("rows\n")


def test_a_planner_that_exits_non_zero_answers_nothing_even_with_stdout() -> None:
    """W2203: a failing planner's partial output is never read as a plan."""
    argv = [sys.executable, "-c", "import sys; print('rows'); sys.exit(3)"]
    That(pycheck_closure.run_planner(argv)).is_same(None)


def test_a_planner_that_cannot_start_answers_nothing(tmp_path: Path) -> None:
    """W2203: a missing program is silence, not an error."""
    That(pycheck_closure.run_planner([str(tmp_path / "absent")])).is_same(None)


def test_a_planner_past_its_time_answers_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    """W2203: a planner that outlasts the bound is silence, not a hang."""
    monkeypatch.setattr(pycheck_closure, "PLAN_TIMEOUT_S", 1)
    argv = [sys.executable, "-c", "import time; time.sleep(30)"]
    That(pycheck_closure.run_planner(argv)).is_same(None)
