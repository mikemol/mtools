# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `read_grade`: a calculation record becomes a grade with its whole justification."""

from __future__ import annotations

import json
import runpy
import sys
from typing import TYPE_CHECKING, cast

import pytest

from mikemol.expect import Having, That, needed
from mikemol.gradekit.cli import USAGE_STATUS, UsageError
from mikemol.gradekit.jsonio import RecordError, as_record, check_json
from mikemol.gradekit.read_grade import main, reading, run

if TYPE_CHECKING:
    from pathlib import Path

    from mikemol.grade.grade import Record


def _calc(tmp_path: Path, record: Record) -> str:
    """Write a calculation record to a file.

    Returns:
        The path as text.

    """
    path = tmp_path / "c.json"
    path.write_text(json.dumps(record), encoding="utf-8")
    return str(path)


def _parsed(text: str) -> Record:
    """Parse one printed JSON object.

    Returns:
        The object, typed.

    """
    loaded: object = json.loads(text)
    return as_record(check_json(loaded, "out"), "out")


def test_a_flipped_baseline_reads_behavioral_and_carries_every_justification() -> None:
    """The rung, the flipping tests, the baseline word and the reasons all travel."""
    got = reading({"claim": "k", "baseline": True, "sens": ["t1", "t2"]}, "w")
    That(list(got)).equals(
        ["claim", "grade", "tests", "baseline", "why", "not_higher", "not_lower"]
    )
    That((got["claim"], got["grade"], got["tests"], got["baseline"])).equals(
        ("k", "behavioral", ["t1", "t2"], "established")
    )
    That(got["why"]).equals("falsifiable — corrupting 2 input(s) flips it red")
    Having(str(got["not_higher"])).contains("top tier")
    Having(str(got["not_lower"])).contains("sensitive to 2 input(s)")


def test_a_baseline_that_holds_with_no_flip_reads_indeterminate_with_empty_baseline() -> None:
    """The indeterminate branch has no baseline word, so it reads as empty text."""
    got = reading({"claim": "k", "baseline": 1, "sens": []}, "w")
    That((got["grade"], got["tests"], got["baseline"])).equals(("indeterminate", [], ""))
    Having(str(got["why"])).contains("counter-fixture")
    Having(str(got["not_higher"])).contains("counter-fixture")
    Having(str(got["not_lower"])).contains("not provably vacuous")


def test_a_failed_baseline_reads_broken_refuted_unless_it_was_unreachable() -> None:
    """The reachable field turns a refuted baseline into an unreachable one."""
    refuted = reading({"claim": "k", "baseline": False, "sens": []}, "w")
    That((refuted["grade"], refuted["baseline"])).equals(("broken", "refuted"))
    Having(str(refuted["why"])).contains("repo is not green")
    unreachable = reading({"claim": "k", "baseline": 0, "sens": [], "reachable": False}, "w")
    That((unreachable["grade"], unreachable["baseline"])).equals(("broken", "unreachable"))
    Having(str(unreachable["why"])).contains("could not be REACHED")
    reachable = reading({"claim": "k", "baseline": 0, "sens": [], "reachable": True}, "w")
    That(reachable["baseline"]).equals("refuted")


def test_a_record_missing_a_field_is_refused_by_name() -> None:
    """Each of claim, baseline and sens is required and named when absent."""
    for missing in ("claim", "baseline", "sens"):
        record: Record = {"claim": "k", "baseline": True, "sens": []}
        del record[missing]
        with pytest.raises(RecordError, match=f"missing the field '{missing}'"):
            reading(record, "w")
    with pytest.raises(RecordError, match=r"w\.sens: expected a list, got str"):
        reading({"claim": "k", "baseline": True, "sens": "x"}, "w")


def test_run_renders_one_line_of_default_spaced_json(tmp_path: Path) -> None:
    """The output is the record as one JSON line with the default separators."""
    path = _calc(tmp_path, {"claim": "k", "baseline": True, "sens": ["t"]})
    text = run([path])
    needed(text.endswith("\n"))
    That(text.count("\n")).equals(1)
    needed(text.startswith('{"claim": "k", "grade": "behavioral", "tests": ["t"]'))


def test_run_wants_exactly_one_path(tmp_path: Path) -> None:
    """No path and two paths are both usage errors."""
    path = _calc(tmp_path, {"claim": "k", "baseline": True, "sens": []})
    with pytest.raises(UsageError, match="usage: mikemol-read-grade"):
        run([])
    with pytest.raises(UsageError, match="usage: mikemol-read-grade"):
        run([path, path])


def test_main_prints_the_record_and_returns_zero(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A good file prints its grade record to standard output."""
    path = _calc(tmp_path, {"claim": "k", "baseline": True, "sens": ["t"]})
    status = main([path])
    captured = capsys.readouterr()
    That((status, captured.err)).equals((0, ""))
    That(_parsed(captured.out)["grade"]).equals("behavioral")


def test_main_reports_each_expected_failure_as_one_line_and_status_two(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A usage error, a missing file and a bad record each end in one line and status 2."""
    statuses = [
        main([]),
        main([str(tmp_path / "absent.json")]),
        main([_calc(tmp_path, {"claim": "k"})]),
    ]
    errors = capsys.readouterr().err.splitlines()
    That(statuses).equals([USAGE_STATUS] * 3)
    That([line.startswith("mikemol-read-grade: ") for line in errors]).equals([True] * 3)
    Having(errors[2]).contains("missing the field 'baseline'")


def test_main_without_arguments_reads_the_process_arguments_and_the_module_guard_runs_it(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """With no argv given, main reads sys.argv; running the module as a script exits with it."""
    path = _calc(tmp_path, {"claim": "k", "baseline": True, "sens": []})
    monkeypatch.setattr(sys, "argv", ["prog", path])
    That(main()).equals(0)
    That(_parsed(capsys.readouterr().out)["grade"]).equals("indeterminate")
    monkeypatch.delitem(sys.modules, "mikemol.gradekit.read_grade")
    with pytest.raises(SystemExit) as exited:
        cast("object", runpy.run_module("mikemol.gradekit.read_grade", run_name="__main__"))
    That(exited.value.code).equals(0)
    That(_parsed(capsys.readouterr().out)["claim"]).equals("k")
