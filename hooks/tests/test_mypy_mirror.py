# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""A new file is judged under its real module name, so a mypy override applies to it (W1628).

⚑ THE CONTROLS RUN THE REAL MYPY on a scratch `src` layout whose parent `ns` is a PEP 420 namespace
(no `__init__.py`), as the dists in this tree are: a new file with an override is clean, the same
bytes under a module with NO override still fail, and a sibling import resolves through MYPYPATH
and through nothing else (the same file fails without it).
"""

from __future__ import annotations

import os
import sys
from typing import TYPE_CHECKING

from mikemol.expect import That, holds, needed, present

from mikemol.hooks import mypy_mirror, runproc

if TYPE_CHECKING:
    from pathlib import Path

CONFIG = (
    '[tool.mypy]\nmypy_path = "src"\nexplicit_package_bases = true\nnamespace_packages = true\n\n'
    '[[tool.mypy.overrides]]\nmodule = "ns.pkg.quiet"\nignore_errors = true\n'
)
BAD = "X: int = 'not an int'\n"
SIBLING = "from ns.pkg import other\n\nZ: int = other.Y\n"


def _project(tmp_path: Path) -> Path:
    project = tmp_path / "proj"
    (project / "src" / "ns" / "pkg").mkdir(parents=True)
    (project / "src" / "ns" / "pkg" / "__init__.py").write_text("", encoding="utf-8")
    (project / "src" / "ns" / "pkg" / "other.py").write_text("Y: int = 1\n", encoding="utf-8")
    (project / "pyproject.toml").write_text(CONFIG, encoding="utf-8")
    return project


def _run(project: Path, name: str, content: str, *, with_path: bool = True) -> int:
    new = project / "src" / "ns" / "pkg" / name
    with mypy_mirror.mirrored(str(new), content, project / "pyproject.toml") as opened:
        mirror = present(opened)
        env = {**os.environ}
        env.pop("MYPYPATH", None)
        if with_path:
            env["MYPYPATH"] = mirror.mypy_path
        argv = [sys.executable, "-m", "mypy", "--config-file", str(project / "pyproject.toml")]
        code, _said = runproc.run_process(
            [*argv, "--no-error-summary", mirror.subject], mirror.root, env
        )
    return code


def test_only_a_new_file_under_a_config_with_overrides_needs_a_mirror(tmp_path: Path) -> None:
    """The house path is unchanged: an existing file or a config with no overrides is skipped."""
    project = _project(tmp_path)
    config = project / "pyproject.toml"
    new = str(project / "src" / "ns" / "pkg" / "quiet.py")
    needed(mypy_mirror.needed(new, config))
    holds(not mypy_mirror.needed(str(project / "src" / "ns" / "pkg" / "other.py"), config))
    config.write_text("[tool.mypy]\nstrict = true\n", encoding="utf-8")
    holds(not mypy_mirror.needed(new, config))
    holds(not mypy_mirror.needed(new, project / "missing.toml"))


def test_the_mirror_copies_the_projects_shape_and_is_removed(tmp_path: Path) -> None:
    """Bytes at the real relative path, an __init__ only where the project has one, gone after."""
    project = _project(tmp_path)
    new = str(project / "src" / "ns" / "pkg" / "quiet.py")
    with mypy_mirror.mirrored(new, BAD, project / "pyproject.toml") as opened:
        mirror = present(opened)
        base = mirror.root / "src" / "ns" / "pkg"
        That((base / "quiet.py").read_text(encoding="utf-8")).equals(BAD)
        needed((base / "__init__.py").is_file())
        holds(not (mirror.root / "src" / "ns" / "__init__.py").exists())
        That(mirror.subject).equals("src/ns/pkg/quiet.py")
        That(mirror.mypy_path.split(os.pathsep)).equals(
            [str(project.resolve()), str(project.resolve() / "src")]
        )
        root = mirror.root
    holds(not root.exists())


def test_a_path_outside_the_project_has_no_mirror(tmp_path: Path) -> None:
    """The caller falls back to the old staged copy rather than guessing a place."""
    project = _project(tmp_path)
    outside = str(tmp_path / "elsewhere.py")
    with mypy_mirror.mirrored(outside, BAD, project / "pyproject.toml") as mirror:
        That(mirror).is_same(None)


def test_the_override_applies_to_the_new_file_and_only_to_it(tmp_path: Path) -> None:
    """The quiet file is clean, the same bytes as loud are refused, a sibling import resolves."""
    project = _project(tmp_path)
    That(_run(project, "quiet.py", BAD)).equals(0)
    That(_run(project, "loud.py", BAD)).equals(1)
    That(_run(project, "uses.py", SIBLING)).equals(0)
    That(_run(project, "uses.py", SIBLING, with_path=False)).equals(1)


def test_judged_changes_nothing_for_an_existing_file_or_a_config_without_overrides(
    tmp_path: Path,
) -> None:
    """The house path: the same command, the same directory, and no subject to rewrite."""
    project = _project(tmp_path)
    config = project / "pyproject.toml"
    command = ["python", "-m", "mypy", "x.py"]
    existing = str(project / "src" / "ns" / "pkg" / "other.py")
    with mypy_mirror.judged(command, tmp_path, existing, BAD, config) as got:
        That(got).equals((command, tmp_path, ""))
    new = str(project / "src" / "ns" / "pkg" / "quiet.py")
    with mypy_mirror.judged(command, tmp_path, new, BAD, None) as got:
        That(got).equals((command, tmp_path, ""))


def test_judged_runs_a_new_file_from_the_mirror_with_mypypath_in_front(tmp_path: Path) -> None:
    """The subject becomes the real relative path, run from the mirror, wrapped in env."""
    project = _project(tmp_path)
    new = str(project / "src" / "ns" / "pkg" / "quiet.py")
    command = ["python", "-m", "mypy", "--pretty", str(tmp_path / "staged.py")]
    with mypy_mirror.judged(command, tmp_path, new, BAD, project / "pyproject.toml") as got:
        wrapped, cwd, shown = got
        That(wrapped[0]).equals("env")
        needed(wrapped[1].startswith("MYPYPATH="))
        That(wrapped[2:-1]).equals(command[:-1])
        holds(wrapped[-1] == shown == "src/ns/pkg/quiet.py")
        That((cwd / shown).read_text(encoding="utf-8")).equals(BAD)
        mirror_root = cwd
    holds(not mirror_root.exists())
