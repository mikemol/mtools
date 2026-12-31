# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses that each judged mode's command-line handler is REACHED through `cli.main`.

⚑ A HANDLER THAT NO TEST CALLS SURVIVES THE MUTANT GRID: replacing its body with a raise changes no
verdict. Each mode is driven here far enough to reach its handler and its first answer, with no
tool run: a file that does not exist inside the project is an error row (exit 2), and a project root
with no venv is named and skipped. The plans themselves are witnessed in the modes' own test files.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from mikemol.expect import Having, That

from mikemol.pycodemod import cli

if TYPE_CHECKING:
    from pathlib import Path

_TWO = 2
_FILE_MODES = (
    ["assert-expect"],
    ["future-import"],
    ["type-checking-imports"],
    ["judged-fix", "--select", "ANN"],
    ["typed-args"],
)
_TREE_MODES = ("future-import-tree", "type-checking-imports-tree", "codon-prep-tree")


@pytest.mark.parametrize("mode", _FILE_MODES)
def test_a_missing_file_inside_the_project_is_an_error_row_for_each_file_mode(
    mode: list[str], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The handler runs, the judge cannot read the file, and the mode says so and exits 2."""
    code = cli.main([*mode, "--root", str(tmp_path), str(tmp_path / "absent.py")])
    That(code).equals(_TWO)
    Having(capsys.readouterr().out).contains(f"{mode[0]} error")


@pytest.mark.parametrize("mode", _TREE_MODES)
def test_a_project_without_a_venv_is_skipped_by_each_tree_mode(
    mode: str, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The tree handler gets the root whole, finds no venv, names the skip and exits clean."""
    That(cli.main([mode, str(tmp_path)])).equals(0)
    Having(capsys.readouterr().out).contains("skipped")


def test_annotate_reaches_its_handler_and_refuses_a_file_outside_the_project(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The handler reads the observations, then refuses a file outside the project: exit 2."""
    seen = tmp_path / "seen.json"
    seen.write_text("{}", encoding="utf-8")
    root = tmp_path / "proj"
    root.mkdir()
    argv = ["annotate", "--root", str(root), "--seen", str(seen), str(tmp_path / "outside.py")]
    That(cli.main(argv)).equals(_TWO)
    out = capsys.readouterr().out
    Having(out).contains("annotate error")
    Having(out).contains("not under")


def test_by_path_runs_reaches_its_handler_and_reports_an_unread_file_as_a_broken_query(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The handler runs the scan; a file it cannot read is exit 1 and a banner, not no runs."""
    That(cli.main(["by-path-runs", "--package", "pkg", str(tmp_path / "absent.sh")])).equals(1)
    Having(capsys.readouterr().out).contains("INCOMPLETE SCAN")


def test_atomize_imports_reaches_its_handler_and_reports_an_unread_file_as_a_broken_query(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The handler plans over the directory; a file it cannot read is exit 1 and a banner."""
    argv = [
        "atomize-imports",
        "--package",
        "pkg",
        "--package-dir",
        str(tmp_path),
        str(tmp_path / "absent.py"),
    ]
    That(cli.main(argv)).equals(1)
    Having(capsys.readouterr().out).contains("INCOMPLETE SCAN")
