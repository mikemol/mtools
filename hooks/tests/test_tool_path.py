# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `tool_path.find`: the env override, the project's venv, then the env's own PATH."""

from __future__ import annotations

import stat
from typing import TYPE_CHECKING

from mikemol.expect import That

from mikemol.hooks import tool_path

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

NAME = "mikemol-fake-tool"
VAR = "MIKEMOL_FAKE_TOOL"
MODE = stat.S_IRWXU


def _script(directory: Path) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    script = directory / NAME
    script.write_text("#!/bin/sh\n", encoding="utf-8")
    script.chmod(MODE)
    return script


def test_the_env_override_wins(tmp_path: Path) -> None:
    """⚑ A variable naming the binary beats the project's venv and the PATH."""
    named = _script(tmp_path / "named")
    _script(tmp_path / "root" / ".venv" / "bin")
    That(tool_path.find(NAME, VAR, tmp_path / "root", {VAR: str(named)})).equals(named)


def test_the_projects_own_venv_comes_next(tmp_path: Path) -> None:
    """⚑ Without an override the project's .venv/bin answers before any PATH entry."""
    mine = _script(tmp_path / "root" / ".venv" / "bin")
    other = tmp_path / "elsewhere"
    _script(other)
    That(tool_path.find(NAME, VAR, tmp_path / "root", {"PATH": str(other)})).equals(mine)


def test_the_path_searched_is_the_envs_not_the_processs(tmp_path: Path) -> None:
    """⚑ A tool on the env's PATH is found; an env without a PATH finds none (the W830 flake)."""
    on_env_path = _script(tmp_path / "bin")
    env = {"PATH": str(tmp_path / "bin")}
    That(tool_path.find(NAME, VAR, tmp_path / "root", env)).equals(on_env_path)
    That(tool_path.find(NAME, VAR, tmp_path / "root", {})).is_same(None)


def test_a_distributions_bazel_built_venv_answers_after_the_projects_own(tmp_path: Path) -> None:
    """⚑ W1714: `bazel-bin/<dist>/.venv/bin/<name>` is found, and the project's .venv beats it."""
    built = _script(tmp_path / "root" / "bazel-bin" / "fence" / ".venv" / "bin")
    That(tool_path.find(NAME, VAR, tmp_path / "root", {"PATH": ""})).equals(built)
    mine = _script(tmp_path / "root" / ".venv" / "bin")
    That(tool_path.find(NAME, VAR, tmp_path / "root", {"PATH": ""})).equals(mine)


def test_the_roots_are_searched_in_the_order_given_before_any_path_entry(tmp_path: Path) -> None:
    """⚑ W5074: a staged tree first, the real checkout after it, and PATH after both."""
    staged, real = tmp_path / "staged", tmp_path / "real"
    staged.mkdir()
    on_path = _script(tmp_path / "bin")
    env = {"PATH": str(tmp_path / "bin")}
    far = _script(real / "bazel-bin" / "fence" / ".venv" / "bin")
    That(tool_path.find_under(NAME, VAR, [staged, real], env)).equals(far)
    near = _script(staged / ".venv" / "bin")
    That(tool_path.find_under(NAME, VAR, [staged, real], env)).equals(near)
    That(tool_path.find_under(NAME, VAR, [real, staged], env)).equals(far)
    That(tool_path.find_under(NAME, VAR, [], env)).equals(on_path)


def test_the_tool_beside_the_running_interpreter_is_found_and_no_other(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """⚑ W5074: the pinned install answers for itself; a PATH entry and a venv are not consulted."""
    here = tmp_path / "pin" / "bin"
    monkeypatch.setattr("sys.executable", str(here / "python"))
    _script(tmp_path / "bin")
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    That(tool_path.beside_interpreter(NAME)).is_same(None)
    beside = _script(here)
    That(tool_path.beside_interpreter(NAME)).equals(beside)


def test_an_interpreter_is_pinned_by_where_it_lives_and_only_then_is_its_neighbour_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """⚑ W5074 host condition: `luthen-tools/live` or `/by-sha` pins; a venv's neighbour no."""
    pinned = [tmp_path / "luthen-tools" / root / "n" / "python" for root in ("live", "by-sha")]
    That([tool_path.in_pinned_install(path) for path in pinned]).equals([True, True])
    unpinned = [
        tmp_path.joinpath(*parts, "python")
        for parts in (
            ("checkout", ".venv", "bin"),
            ("luthen-tools", "other", "bin"),
            ("live", "bin"),
            ("by-sha", "luthen-tools", "bin"),
        )
    ]
    That([tool_path.in_pinned_install(path) for path in unpinned]).equals([False] * 4)
    venv = tmp_path / "checkout" / ".venv" / "bin"
    _script(venv)
    monkeypatch.setattr("sys.executable", str(venv / "python"))
    That(tool_path.pinned_beside(NAME)).is_same(None)
    That(tool_path.beside_interpreter(NAME)).equals(venv / NAME)
    home = tmp_path / "luthen-tools" / "live" / "nemik" / "bin"
    monkeypatch.setattr("sys.executable", str(home / "python"))
    That(tool_path.pinned_beside(NAME)).is_same(None)
    beside = _script(home)
    That(tool_path.pinned_beside(NAME)).equals(beside)


def test_a_missing_tool_is_none_never_a_guess(tmp_path: Path) -> None:
    """⚑ A tool that is not found is None: no fallback to a different tool."""
    That(tool_path.find(NAME, VAR, tmp_path, {"PATH": str(tmp_path)})).is_same(None)
