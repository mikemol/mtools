# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""A distribution's declared defects are checked without a suite, by the grid's own parser."""

from pathlib import Path

import pytest
from mikemol.expect import Having, That, holds, needed

from mikemol.mutation import lint

_SOURCE = "def f():\n    return 1\n"
_SOUND = "src/mod.py|returns-two|return 1|return 2|def=f\n"
_USAGE = 2
_THREE = 3


def _dist(tmp_path: Path, declarations: str) -> Path:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "mod.py").write_text(_SOURCE, encoding="utf-8")
    (tmp_path / "mutants.regex").write_text(declarations, encoding="utf-8")
    return tmp_path


def test_a_declaration_that_plants_has_no_problem(tmp_path: Path) -> None:
    """The positive control: a sound line, and a dist with no file at all, are both clean."""
    That(lint.problems(_dist(tmp_path, _SOUND))).equals([])
    That(lint.problems(tmp_path / "elsewhere")).equals([])


def test_a_bare_percent_is_named_by_the_parser_not_left_to_the_gate(tmp_path: Path) -> None:
    """The 2026-10-18 failure: a % in a pattern that is not %7C or %25 refuses the whole file."""
    found = lint.problems(_dist(tmp_path, "src/mod.py|bad|x % y|z|def=f\n"))
    That(len(found)).equals(1)
    Having(found[0]).contains("bad escape")
    Having(found[0]).contains("line 1")


def test_a_module_that_is_not_a_file_a_stale_pattern_and_a_broken_rewrite_are_each_named(
    tmp_path: Path,
) -> None:
    """Each of the three the grid would report as errored or unapplied has its own line."""
    both = (
        "src/ghost.py|no-module|return 1|return 2|\n"
        "src/mod.py|stale|nothing-here|x|\n"
        "src/mod.py|breaks|return|return (|\n"
    )
    found = lint.problems(_dist(tmp_path, both))
    needed(any("no-module: src/ghost.py is not a file" in line for line in found))
    needed(any("stale: the pattern matches nothing in its scope" in line for line in found))
    needed(any(line.startswith("src/mod.py::breaks:") for line in found))
    That(len(found)).equals(_THREE)


def test_main_exits_zero_clean_one_on_a_problem_and_two_on_misuse(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The exit code is the verdict, the lines go to stderr, and misuse is not a verdict."""
    That(lint.main([str(_dist(tmp_path, _SOUND))])).equals(0)
    holds(not capsys.readouterr().err)
    (tmp_path / "mutants.regex").write_text("src/mod.py|stale|nothing-here|x|\n", encoding="utf-8")
    That(lint.main([str(tmp_path)])).equals(1)
    Having(capsys.readouterr().err).contains("mutation-lint: src/mod.py::stale")
    That(lint.main([])).equals(_USAGE)
