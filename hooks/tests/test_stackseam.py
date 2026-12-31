# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for the one-seam lint: new, stale, missing, and what the walk does not read."""

from __future__ import annotations

from typing import TYPE_CHECKING

from mikemol.expect import Having, That

from mikemol.hooks import stackmutants, stackseam

if TYPE_CHECKING:
    from pathlib import Path

RUNPROC = "hooks/src/mikemol/hooks/runproc.py"
FINDER = {stackseam.FINDER_FILE: "x = 1\n"}
IMPORTS = "import subprocess\n"
CLEAN = "x = 1\n"


def _tree(root: Path, files: dict[str, str], baseline: str) -> Path:
    """Write the files and the baseline text under root.

    Returns:
        the root.

    """
    for name, text in {**files, stackseam.BASELINE_FILE: baseline}.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return root


def test_a_baselined_site_and_a_seam_pass(tmp_path: Path) -> None:
    """The positive control: a seam, a baselined offender and a clean file read as no problem."""
    tree = _tree(
        tmp_path,
        {**FINDER, RUNPROC: IMPORTS, "fence/a.py": IMPORTS, "fence/b.py": CLEAN},
        "# debt\nfence/a.py\n",
    )
    That(stackseam.real_seam()(tree, ["fence"])).equals([])


def test_a_new_site_is_refused_by_name(tmp_path: Path) -> None:
    """A file outside the seams that starts a process and is not baselined is named."""
    tree = _tree(tmp_path, {**FINDER, "fence/new.py": IMPORTS}, "")
    (problem,) = stackseam.real_seam()(tree, ["fence"])
    Having(problem).contains("fence/new.py")
    Having(problem).contains("outside the seams")


def test_a_stale_baseline_line_is_refused_by_name(tmp_path: Path) -> None:
    """A baseline line whose file has no site left is named, so the baseline can only fall."""
    tree = _tree(tmp_path, {**FINDER, "fence/paid.py": CLEAN}, "fence/paid.py\n")
    (problem,) = stackseam.real_seam()(tree, ["fence"])
    Having(problem).contains("fence/paid.py")
    Having(problem).contains("no execution site left")


def test_a_missing_baseline_is_named_and_every_site_reads_as_new(tmp_path: Path) -> None:
    """Deleting the baseline hides nothing: the file is named and the offender is new."""
    tree = _tree(tmp_path, {**FINDER, "fence/a.py": IMPORTS}, "")
    (tree / stackseam.BASELINE_FILE).unlink()
    missing, new = stackseam.real_seam()(tree, ["fence"])
    Having(missing).contains(stackseam.BASELINE_FILE)
    Having(new).contains("fence/a.py")


def test_the_whole_tree_is_judged_whatever_dists_are_named(tmp_path: Path) -> None:
    """A site in a dist the stack did not touch is still refused: the dists are not a filter."""
    tree = _tree(tmp_path, {**FINDER, "elsewhere/x.py": IMPORTS}, "")
    (problem,) = stackseam.real_seam()(tree, [])
    Having(problem).contains("elsewhere/x.py")


def test_a_venv_and_a_directory_named_like_python_are_not_read(tmp_path: Path) -> None:
    """Files under .venv are not the tree's, and a directory called x.py is not a file."""
    tree = _tree(tmp_path, {**FINDER, ".venv/lib/x.py": IMPORTS, "fence/ok.py": CLEAN}, "")
    (tree / "fence" / "odd.py").mkdir()
    That(stackseam.real_seam()(tree, ["fence"])).equals([])
    That(sorted(stackseam.python_sources(tree))).equals(["fence/ok.py", stackseam.FINDER_FILE])


def test_the_seam_check_is_named_among_the_refusing_checks() -> None:
    """A refusal line that carries the seam prefix names the seam check as its source."""
    That(stackmutants.refused_by(["seam: fence/a.py: x", "types: y"])).equals(["seam", "types"])


def test_a_repository_without_the_finder_is_not_judged(tmp_path: Path) -> None:
    """A repository that never carried oneseam.py has no baseline to miss and is not refused."""
    tree = _tree(tmp_path, {"fence/a.py": IMPORTS}, "")
    (tree / stackseam.BASELINE_FILE).unlink()
    That(stackseam.real_seam()(tree, ["fence"])).equals([])
