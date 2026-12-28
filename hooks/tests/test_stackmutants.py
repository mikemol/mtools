# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses of the submit-time mutant lint: which dists it asks about, and what it refuses (W1704).

⚑ THE CONTROLS ARE THE REFUSALS: a missing mutation venv and a lint that fails each refuse, a lint
that passes leaves nothing, and a path at the root names no dist.
"""

from __future__ import annotations

import stat
import sys
from typing import TYPE_CHECKING

from mikemol.expect import Having, That

from mikemol.hooks import stackmutants

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path


def _venv(root: Path, script: str) -> None:
    # A stand-in for the mutation venv's interpreter: a script that ignores its arguments.
    python = stackmutants.mutation_python(root)
    python.parent.mkdir(parents=True, exist_ok=True)
    python.write_text(f"#!{sys.executable}\n{script}\n", encoding="utf-8")
    python.chmod(python.stat().st_mode | stat.S_IXUSR)


def _declare(root: Path, dist: str) -> None:
    # A dist that declares mutants: the file the lint reads.
    (root / dist).mkdir(exist_ok=True)
    (root / dist / "mutants.regex").write_text("", encoding="utf-8")


def test_the_dists_are_the_top_directories_once_each_in_first_seen_order() -> None:
    """A stack names a dist by what it touches, not only by carrying its mutants.regex."""
    paths = ["waldo/src/a.py", "hooks/b.py", "waldo/tests/t.py", "README.md", "waldo/mutants.regex"]
    That(stackmutants.dists_of(paths)).equals(["waldo", "hooks"])
    That(stackmutants.dists_of(["README.md"])).equals([])


def test_no_lint_has_no_problems(tmp_path: Path) -> None:
    """The default seam is silent, so a caller that does not wire the lint is unchanged."""
    That(stackmutants.no_lint(tmp_path, ["x"])).equals([])


def test_a_missing_mutation_venv_refuses_and_says_how_to_build_it(tmp_path: Path) -> None:
    """A check that cannot run is not a pass, once a dist declares mutants."""
    _declare(tmp_path, "waldo")
    problems = stackmutants.real_lint(tmp_path)(tmp_path, ["waldo"])
    That(len(problems)).equals(1)
    Having(problems[0]).contains("is missing: build it")


def test_a_repo_that_declares_no_mutants_needs_no_mutation_venv(tmp_path: Path) -> None:
    """Estate has no mutation package and no mutants.regex, so no venv is demanded (W1866).

    The dist that does declare is still linted when its neighbour does not.
    """
    (tmp_path / "src").mkdir()
    That(stackmutants.real_lint(tmp_path)(tmp_path, ["src", "tests"])).equals([])
    _venv(tmp_path, "import sys\nsys.stderr.write('bad\\n')\nsys.exit(1)")
    _declare(tmp_path, "waldo")
    That(stackmutants.real_lint(tmp_path)(tmp_path, ["src", "waldo"])).equals(["waldo: bad"])


def test_a_failing_lint_is_named_per_dist_and_a_passing_one_is_silent(tmp_path: Path) -> None:
    """Each problem line is prefixed with its dist; exit 0 contributes nothing."""
    _venv(tmp_path, "import sys\nsys.stderr.write('W1: x is not a file\\n')\nsys.exit(1)")
    _declare(tmp_path, "waldo")
    _declare(tmp_path, "hooks")
    lint = stackmutants.real_lint(tmp_path)
    That(lint(tmp_path, ["waldo", "hooks"])).equals(
        ["waldo: W1: x is not a file", "hooks: W1: x is not a file"]
    )
    _venv(tmp_path, "import sys\nsys.stderr.write('noise\\n')\nsys.exit(0)")
    That(lint(tmp_path, ["waldo"])).equals([])


def test_a_named_lint_prefixes_each_problem_with_its_check_in_order(tmp_path: Path) -> None:
    """W4111: the check's name leads every line it found and an empty lint stays empty."""

    def lint(_snapshot: Path, dists: Sequence[str]) -> list[str]:
        return [f"{dist}: bad" for dist in dists]

    named = stackmutants.named("types", lint)
    That(named(tmp_path, ["a", "b"])).equals(["types: a: bad", "types: b: bad"])
    That(named(tmp_path, [])).equals([])


def test_the_checks_that_refused_are_named_once_each_in_first_seen_order() -> None:
    """W4111: only a known check's prefix names a check; anything else names none."""
    problems = [
        "types: expect: no mypy",
        "mutants: waldo: M1",
        "types: hooks: bad",
        "graph: hooks: stale",
        "waldo: no check prefix",
        "no separator at all",
        "other: not a known check",
    ]
    That(stackmutants.refused_by(problems)).equals(["types", "mutants", "graph"])
    That(stackmutants.refused_by(["waldo: x", "types:no space after the colon"])).equals([])
    That(stackmutants.refused_by([])).equals([])


def test_a_failing_lint_with_no_output_still_refuses(tmp_path: Path) -> None:
    """Exit non-zero without a word is a refusal naming the exit, never a pass."""
    _venv(tmp_path, "import sys\nsys.exit(3)")
    _declare(tmp_path, "waldo")
    That(stackmutants.real_lint(tmp_path)(tmp_path, ["waldo"])).equals(
        ["waldo: mutation lint exited 3 with no output"]
    )
