# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for the `mikemol-new-dist` shell, over a throwaway repository built from inline text.

W945. ⚑ THE SUCCESS CASE IS THE POSITIVE CONTROL for the refusals: each refusal also asserts the
tree is byte-identical afterwards, which a shell that wrote before checking would fail.
"""

from __future__ import annotations

import os
import stat
from typing import TYPE_CHECKING

from mikemol.expect import Having, That, needed

from mikemol.hooks import new_dist, new_dist_cli

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

_MODULE = (
    'pip.parse(\n    hub_name = "pathwalk_deps",\n    python_version = "3.13",\n'
    '    requirements_lock = "//pathwalk:requirements.txt",\n)\n'
    'pip.parse(\n    hub_name = "pathwalk_dev",\n    python_version = "3.13",\n'
    '    uv_lock = "//pathwalk:uv.lock",\n)\n'
    'use_repo(\n    pip,\n    "pathwalk_deps",\n    "pathwalk_dev",\n)\n'
)
_INSTALL = "There are 1 of them\n\n- `pathwalk` (`mikemol-pathwalk`): walk. A library.\n"
_BUILD = 'load("@pathwalk_dev//:requirements.bzl", dev_requirement = "requirement")\n'
_PYPROJECT = '[project]\nname = "mikemol-pathwalk"\ndescription = "x"\nkeywords = ["a"]\n'


def _repo(root: Path) -> None:
    (root / "MODULE.bazel").write_text(_MODULE, encoding="utf-8")
    (root / "INSTALL.md").write_text(_INSTALL, encoding="utf-8")
    source = root / new_dist.TEMPLATE
    source.mkdir()
    for name in new_dist.FILES:
        text = {"BUILD.bazel": _BUILD, "pyproject.toml": _PYPROJECT}.get(name, "")
        (source / name).write_text(text, encoding="utf-8")


def _snapshot(root: Path) -> dict[str, str]:
    files = [p for p in root.rglob("*") if p.is_file()]
    return {str(p.relative_to(root)): p.read_text(encoding="utf-8") for p in files}


def _run(root: Path, *operands: str) -> int:
    return new_dist_cli.main(["--root", str(root), "--no-lock", *operands])


def test_a_scaffold_writes_the_directory_and_both_edits(tmp_path: Path) -> None:
    """The positive control: files, hubs and the INSTALL entry all appear."""
    _repo(tmp_path)
    steps = new_dist_cli.scaffold(tmp_path, "htmlstruct", "Read HTML.", lock=False)
    needed((tmp_path / "htmlstruct" / "src/mikemol/htmlstruct/__init__.py").is_file())
    Having((tmp_path / "MODULE.bazel").read_text(encoding="utf-8")).contains("htmlstruct_dev")
    Having((tmp_path / "INSTALL.md").read_text(encoding="utf-8")).contains("There are 2 of them")
    needed(any("mikemol-gen-warrants" in s for s in steps))


def test_the_printed_gen_warrants_step_is_the_form_the_generator_accepts(tmp_path: Path) -> None:
    """W1316: the dist name lowercase, module=section, and a --title for the new section."""
    _repo(tmp_path)
    steps = new_dist_cli.scaffold(tmp_path, "htmlstruct", "Read HTML.", lock=False)
    Having(steps).contains(
        'mikemol-gen-warrants --write htmlstruct smoke=smoke --title "smoke=Smoke test"'
    )


def test_a_refusal_leaves_the_tree_untouched(tmp_path: Path) -> None:
    """Bad name, existing directory and a missing template are each refused before any write."""
    _repo(tmp_path)
    (tmp_path / "taken").mkdir()
    before = _snapshot(tmp_path)
    That(_run(tmp_path, "Bad", "d")).equals(new_dist_cli.EXIT_REFUSED)
    That(_run(tmp_path, "pathwalk", "d")).equals(new_dist_cli.EXIT_REFUSED)
    That(_run(tmp_path, "taken", "d")).equals(new_dist_cli.EXIT_REFUSED)
    That(_run(tmp_path, "only")).equals(new_dist_cli.EXIT_USAGE)
    That(_snapshot(tmp_path)).equals(before)
    (tmp_path / "pathwalk" / "paper.toml").unlink()
    gone = _snapshot(tmp_path)
    That(_run(tmp_path, "fresh", "d")).equals(new_dist_cli.EXIT_REFUSED)
    That(_snapshot(tmp_path)).equals(gone)


def test_main_prints_the_remaining_steps(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Success exits 0 and names the human steps."""
    _repo(tmp_path)
    That(_run(tmp_path, "htmlstruct", "Read HTML.")).equals(0)
    Having(capsys.readouterr().out).contains("bazel build //htmlstruct:.venv")


def _stub_uv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, body: str) -> Path:
    """Put a `uv` that runs `body` first on PATH.

    Returns:
        the file the stub writes its working directory to.

    """
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    seen = tmp_path / "uv-cwd"
    script = bin_dir / "uv"
    script.write_text(f'#!/bin/sh\npwd > "{seen}"\n{body}\n', encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    return seen


def test_uv_lock_runs_in_the_new_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The lock embeds the project name, so it runs where the new dist is, and a pass scaffolds."""
    root = tmp_path / "repo"
    root.mkdir()
    _repo(root)
    seen = _stub_uv(tmp_path, monkeypatch, "exit 0")
    That(new_dist_cli.main(["--root", str(root), "htmlstruct", "Read HTML."])).equals(0)
    needed(seen.read_text(encoding="utf-8").strip().endswith("repo/htmlstruct"))


def test_a_failing_uv_lock_is_a_refusal_naming_it_not_a_crash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A lock that exits nonzero ends the run as a refusal and says what uv said."""
    root = tmp_path / "repo"
    root.mkdir()
    _repo(root)
    _stub_uv(tmp_path, monkeypatch, "echo nope >&2; exit 3")
    code = new_dist_cli.main(["--root", str(root), "htmlstruct", "Read HTML."])
    That(code).equals(new_dist_cli.EXIT_REFUSED)
    Having(capsys.readouterr().err).contains("uv lock failed")
