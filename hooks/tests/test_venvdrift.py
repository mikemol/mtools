# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""W4903: an install that differs from a directory dependency's source is named, file by file.

⚑ THE CONTROL IS THE STALE WHEEL: a source file changed at an unchanged version is the 2026-12-27
find, and it must be named; an install that matches passes. A real tree is planted, nothing faked.
A dependency with no source to compare is a third outcome, never "no drift": the empty answer must
not read as the good one.
"""

from __future__ import annotations

import shutil
from typing import TYPE_CHECKING

from mikemol.expect import That

from mikemol.hooks import venvdrift

if TYPE_CHECKING:
    from pathlib import Path

_LOCK = """\
version = 1

[[package]]
name = "mikemol-procrun"
version = "0.1.0"
source = { directory = "../procrun" }

[[package]]
name = "mikemol-hooks"
version = "0.1.0"
source = { editable = "." }

[[package]]
name = "mypy"
version = "1.0"
source = { registry = "https://pypi.org/simple" }
"""

_TWO = (
    _LOCK
    + """
[[package]]
name = "mikemol-expect"
version = "0.1.0"
source = { directory = "../expect" }
"""
)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _plant(tmp_path: Path) -> tuple[Path, Path]:
    # A hooks dir with a lock, a sibling procrun source, and a matching install.
    hooks = tmp_path / "hooks"
    _write(hooks / "uv.lock", _LOCK)
    source = tmp_path / "procrun" / "src" / "mikemol" / "procrun"
    _write(source / "__init__.py", "ONE = 1\n")
    _write(source / "run.py", "def run() -> None: ...\n")
    site = tmp_path / "site"
    _write(site / "mikemol" / "procrun" / "__init__.py", "ONE = 1\n")
    _write(site / "mikemol" / "procrun" / "run.py", "def run() -> None: ...\n")
    _write(site / "mikemol_procrun-0.1.0.dist-info" / "METADATA", "Name: mikemol-procrun\n")
    return hooks / "uv.lock", site


def test_only_the_packages_with_a_directory_source_are_read_and_the_path_is_normalised(
    tmp_path: Path,
) -> None:
    """The editable project and a registry package are not compared: their version is identity."""
    found = venvdrift.directory_packages(_LOCK, tmp_path / "hooks")
    That(found).equals({"mikemol-procrun": tmp_path / "procrun"})


def test_an_install_that_matches_its_source_is_not_drift_and_extra_installed_files_do_not_count(
    tmp_path: Path,
) -> None:
    """The control: identical bytes pass, and the dist-info the wheel added is no difference."""
    lock, site = _plant(tmp_path)
    That(venvdrift.drift(lock, site)).equals(())


def test_a_source_changed_at_an_unchanged_version_is_named_by_package_and_file(
    tmp_path: Path,
) -> None:
    """The 2026-12-27 find: the lock and version are unmoved, one source file is not installed."""
    lock, site = _plant(tmp_path)
    changed = tmp_path / "procrun" / "src" / "mikemol" / "procrun" / "run.py"
    changed.write_text(
        "def run() -> None: ...\ndef spawn_detached() -> None: ...\n", encoding="utf-8"
    )
    That(venvdrift.drift(lock, site)).equals(
        (venvdrift.Drift("mikemol-procrun", ("mikemol/procrun/run.py",)),)
    )


def test_a_source_file_missing_from_the_install_differs_and_bytecode_is_never_compared(
    tmp_path: Path,
) -> None:
    """A new module absent from the install is named; bytecode and egg-info are not."""
    lock, site = _plant(tmp_path)
    source = tmp_path / "procrun" / "src" / "mikemol" / "procrun"
    _write(source / "detach.py", "X = 1\n")
    _write(source / "__pycache__" / "run.cpython-314.pyc", "bytes")
    _write(tmp_path / "procrun" / "src" / "mikemol_procrun.egg-info" / "PKG-INFO", "built")
    That(venvdrift.drift(lock, site)).equals(
        (venvdrift.Drift("mikemol-procrun", ("mikemol/procrun/detach.py",)),)
    )


def test_a_lock_naming_a_directory_that_is_not_there_is_not_judged_not_clean(
    tmp_path: Path,
) -> None:
    """A directory moved or deleted, or a lock path that no longer resolves, reads as no source."""
    lock, site = _plant(tmp_path)
    shutil.rmtree(tmp_path / "procrun")
    That(venvdrift.drift(lock, site)).equals(
        (venvdrift.NotJudged("mikemol-procrun", venvdrift.NO_DIRECTORY),)
    )


def test_a_flat_layout_dependency_with_no_src_directory_is_not_judged_not_clean(
    tmp_path: Path,
) -> None:
    """The package sits at the directory's top, so the compare finds no src to read."""
    lock, site = _plant(tmp_path)
    shutil.rmtree(tmp_path / "procrun" / "src")
    _write(tmp_path / "procrun" / "mikemol" / "procrun" / "run.py", "NEW = 1\n")
    That(venvdrift.drift(lock, site)).equals(
        (venvdrift.NotJudged("mikemol-procrun", venvdrift.NO_SOURCE_DIR),)
    )


def test_a_src_directory_with_no_source_file_is_not_judged_not_clean(tmp_path: Path) -> None:
    """Only bytecode and build output under src leaves nothing to compare."""
    lock, site = _plant(tmp_path)
    shutil.rmtree(tmp_path / "procrun" / "src")
    _write(tmp_path / "procrun" / "src" / "mikemol" / "__pycache__" / "x.pyc", "bytes")
    _write(tmp_path / "procrun" / "src" / "mikemol_procrun.egg-info" / "PKG-INFO", "built")
    That(venvdrift.drift(lock, site)).equals(
        (venvdrift.NotJudged("mikemol-procrun", venvdrift.NO_SOURCE_FILE),)
    )


def test_a_package_not_judged_does_not_hide_another_package_that_drifts(tmp_path: Path) -> None:
    """The two outcomes sit side by side, in package-name order, each package once."""
    lock, site = _plant(tmp_path)
    lock.write_text(_TWO, encoding="utf-8")
    shutil.rmtree(tmp_path / "procrun")
    _write(tmp_path / "expect" / "src" / "mikemol" / "expect" / "__init__.py", "TWO = 2\n")
    That(venvdrift.drift(lock, site)).equals(
        (
            venvdrift.Drift("mikemol-expect", ("mikemol/expect/__init__.py",)),
            venvdrift.NotJudged("mikemol-procrun", venvdrift.NO_DIRECTORY),
        )
    )
