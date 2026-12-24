# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses that the gate reads a checkout venv only for a dist HEAD already holds (W4405).

The block is the real one: it is cut out of `.githooks/pre-commit` between its own markers and run
in bash over a decoy repository, with the gate's `say` and `record_refusal` stubbed. ⚑ Every GIT_*
variable is removed first, so nothing inherited can point a probe at a real repository.
"""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest
from mikemol.expect import Having, That, needed

from mikemol.hooks import runproc

_GATE = Path(__file__).parent.parent.parent / ".githooks" / "pre-commit"
_BEGIN = "# BEGIN dist_is_new\n"
_END = "# ⚑⚑⚑ AND THE SINGLETON TOOLS TOO"
_TOOLS = ("ruff", "mypy", "python3")


def _block() -> str:
    """Cut the function and the tool-presence loop out of the gate.

    Returns:
        the gate's text from the function's begin marker to the singleton-tool comment.

    """
    body = _GATE.read_text(encoding="utf-8")
    start = body.index(_BEGIN)
    return body[start : body.index(_END, start)]


def _git(repo: Path, *args: str) -> None:
    """Run the real git in `repo` with inherited GIT_* variables removed, and fail loudly."""
    git = shutil.which("git")
    if git is None:
        pytest.skip("git is not installed")
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_CEILING_DIRECTORIES"] = str(repo.parent)
    done = runproc.run([git, "-C", str(repo), *args], env=env)
    That(done.returncode).equals(0, done.stderr)


def _repo(tmp_path: Path, *, held: tuple[str, ...]) -> Path:
    """Build a decoy repository whose HEAD holds `pyproject.toml` for each dist in `held`.

    Returns:
        the repository's root; with `held` empty it has no commit at all.

    """
    repo = tmp_path / "decoy"
    repo.mkdir()
    _git(repo, "init", "--quiet")
    for dist in held:
        (repo / dist).mkdir()
        (repo / dist / "pyproject.toml").write_text("[project]\n", encoding="utf-8")
        _git(repo, "add", f"{dist}/pyproject.toml")
    if held:
        _git(
            repo,
            "-c",
            "user.name=Decoy",
            "-c",
            "user.email=d@example.invalid",
            "commit",
            "-qm",
            "x",
        )
    return repo


def _venv(repo: Path, dist: str) -> None:
    """Give `dist` a checkout venv holding the three tools the gate asks for."""
    bin_dir = repo / dist / ".venv" / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    for tool in _TOOLS:
        (bin_dir / tool).write_text("#!/bin/sh\n", encoding="utf-8")
        (bin_dir / tool).chmod(0o755)


def _run(repo: Path, tmp_path: Path, dists: str, tail: str) -> runproc.Result:
    """Run the cut block in bash over `repo` with `dists` as the staged population.

    Returns:
        the bash process's result; it prints `ok` after the block when the block did not exit.

    """
    script = tmp_path / "gate_block.sh"
    script.write_text(
        f'root="{repo}"\ntools="{repo}"\n_dists="{dists}"\n'
        'say() { echo "$*"; }\nrecord_refusal() { :; }\n'
        f"{_block()}\n{tail}\n",
        encoding="utf-8",
    )
    bash = shutil.which("bash")
    needed(bash is not None)
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_CEILING_DIRECTORIES"] = str(tmp_path)
    return runproc.run([str(bash), str(script)], env=env)


def test_a_dist_the_stack_adds_with_no_checkout_venv_is_admitted(tmp_path: Path) -> None:
    """HEAD holds hooks and not marks; marks has no `.venv` and the block does not exit."""
    repo = _repo(tmp_path, held=("hooks",))
    _venv(repo, "hooks")
    done = _run(repo, tmp_path, "hooks marks ", "echo ok")
    That(done.returncode).equals(0, done.stderr)
    Having(done.stdout).contains("marks: new at HEAD")
    Having(done.stdout).contains("ok")


def test_a_dist_head_holds_that_lost_its_venv_is_still_refused(tmp_path: Path) -> None:
    """HEAD holds hooks and marks; marks has no `.venv`: the block exits 1 naming the tool."""
    repo = _repo(tmp_path, held=("hooks", "marks"))
    _venv(repo, "hooks")
    done = _run(repo, tmp_path, "hooks marks ", "echo ok")
    That(done.returncode).equals(1)
    Having(done.stdout).contains("marks/.venv/bin/ruff not found")
    Having(done.stdout).lacks("ok")


def test_a_dist_head_holds_with_a_venv_is_admitted(tmp_path: Path) -> None:
    """The unchanged path: a held dist with its three tools passes."""
    repo = _repo(tmp_path, held=("hooks",))
    _venv(repo, "hooks")
    done = _run(repo, tmp_path, "hooks ", "echo ok")
    That(done.returncode).equals(0, done.stderr)
    Having(done.stdout).lacks("new at HEAD")


def test_with_no_head_nothing_is_new_and_a_missing_venv_is_refused(tmp_path: Path) -> None:
    """A repository with no commit has no base to be new against, so the refusal holds."""
    repo = _repo(tmp_path, held=())
    (repo / "marks").mkdir()
    (repo / "marks" / "pyproject.toml").write_text("[project]\n", encoding="utf-8")
    done = _run(repo, tmp_path, "marks ", "echo ok")
    That(done.returncode).equals(1)
    Having(done.stdout).contains("marks/.venv/bin/ruff not found")


def test_the_new_dist_check_is_the_functions_and_names_the_population_once(tmp_path: Path) -> None:
    """`dist_is_new` answers 0 for a dist HEAD lacks and 1 for one it holds."""
    repo = _repo(tmp_path, held=("hooks",))
    new = _run(repo, tmp_path, "", "dist_is_new marks && echo NEW || echo OLD")
    Having(new.stdout).contains("NEW")
    old = _run(repo, tmp_path, "", "dist_is_new hooks && echo NEW || echo OLD")
    Having(old.stdout).contains("OLD")
