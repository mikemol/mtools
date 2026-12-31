# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for the gate-level one-seam test: the arguments, the re-keying and each refusal."""

from __future__ import annotations

from typing import TYPE_CHECKING

from mikemol.expect import Having, That

from mikemol.hooks import oneseam, oneseam_tree

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

RUNPROC = "hooks/src/mikemol/hooks/runproc.py"
PROC = "procrun/src/mikemol/procrun/proc.py"
IMPORTS = "import subprocess\n"
CLEAN = "x = 1\n"
SEAMS = {RUNPROC: IMPORTS, PROC: IMPORTS}


def test_arguments_split_into_baseline_atoms_and_files() -> None:
    """The baseline flag, the atom pairs and the staged files each land where they belong."""
    baseline, atoms, files = oneseam_tree.parse(
        ["--baseline=b.txt", "--atom=external/r/x.py=rules_py/x.py", "fence/a.py", "hooks/b.py"]
    )
    That(baseline).equals("b.txt")
    That(atoms).equals({"external/r/x.py": "rules_py/x.py"})
    That(files).equals(["fence/a.py", "hooks/b.py"])


def test_an_atom_file_is_keyed_by_its_repository_path() -> None:
    """A staged atom file takes the path the baseline names; any other file keeps its own."""
    keyed = oneseam_tree.repository_paths(
        ["external/r/x.py", "fence/a.py"], {"external/r/x.py": "rules_py/x.py"}
    )
    That(keyed).equals({"rules_py/x.py": "external/r/x.py", "fence/a.py": "fence/a.py"})


def test_a_baselined_offender_and_the_seams_pass() -> None:
    """The positive control: both seams, one baselined offender and a clean file read as clean."""
    sources = {**SEAMS, "fence/a.py": IMPORTS, "fence/b.py": CLEAN}
    That(oneseam_tree.problems("# debt\nfence/a.py\n", sources)).equals([])


def test_a_new_site_is_named() -> None:
    """A file outside the seams that executes a program and is not baselined is named."""
    (problem,) = oneseam_tree.problems("", {**SEAMS, "fence/new.py": IMPORTS})
    Having(problem).contains("fence/new.py")
    Having(problem).contains("outside the seams")


def test_a_stale_line_is_named_and_a_line_outside_the_population_is_not_called_stale() -> None:
    """A paid file's line is stale; a line for a file the test never read is a different fault."""
    sources = {**SEAMS, "fence/paid.py": CLEAN}
    (stale,) = oneseam_tree.problems("fence/paid.py\n", sources)
    Having(stale).contains("no execution site left")
    (unseen,) = oneseam_tree.problems("elsewhere/x.py\n", sources)
    Having(unseen).contains("elsewhere/x.py")
    Having(unseen).contains("not in the population")
    Having(unseen).lacks("no execution site left")


def test_a_population_without_a_seam_or_without_files_is_refused() -> None:
    """A population that holds neither seam read the wrong tree; an empty one read nothing."""
    (missing_runproc,) = oneseam_tree.problems("", {PROC: IMPORTS})
    Having(missing_runproc).contains(RUNPROC)
    (empty,) = oneseam_tree.problems("", {})
    Having(empty).contains("population is empty")


def _stage(root: Path, files: dict[str, str], baseline: str) -> list[str]:
    """Write the files and the baseline under root.

    Returns:
        the arguments `main` takes for them.

    """
    args = [f"--baseline={root / 'baseline.txt'}"]
    (root / "baseline.txt").write_text(baseline, encoding="utf-8")
    for name, text in files.items():
        path = root / name.replace("/", "__")
        path.write_text(text, encoding="utf-8")
        args.extend([f"--atom={path}={name}", str(path)])
    return args


def test_main_exits_zero_when_clean_and_one_naming_the_file_otherwise(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The entry point reads the files and exits by the judgment, printing each problem."""
    clean = _stage(tmp_path, {**SEAMS, "fence/a.py": IMPORTS}, "fence/a.py\n")
    That(oneseam_tree.main(clean)).equals(0)
    That(capsys.readouterr().out).equals("")
    planted = _stage(tmp_path, {**SEAMS, "fence/a.py": IMPORTS}, "")
    That(oneseam_tree.main(planted)).equals(1)
    Having(capsys.readouterr().out).contains("fence/a.py")


def test_the_runner_judges_with_the_findings_of_the_lint() -> None:
    """One judgment, not two: a problem of the finder is a problem of the test, verbatim."""
    sources = {**SEAMS, "fence/new.py": IMPORTS}
    finder = oneseam.findings(sources, frozenset())
    That(oneseam_tree.problems("", sources)).equals(finder)
