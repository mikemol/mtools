# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `mikemol.hooks.claude_code_census` (W464): no untracked code under `.claude/`.

⚑ Every GIT_* variable is removed before the decoy is built, so nothing inherited (the pre-commit
gate exports GIT_INDEX_FILE) can point a probe at a real repository.
"""

from __future__ import annotations

import os
import shutil
from typing import TYPE_CHECKING

import pytest
from mikemol.expect import Having, That

from mikemol.hooks import claude_code_census, runproc

if TYPE_CHECKING:
    from pathlib import Path


def test_untracked_python_under_claude_is_an_offender() -> None:
    """An untracked `.claude/design/probe.py` is reported."""
    That(claude_code_census.offenders([".claude/design/probe.py"])).equals(
        [".claude/design/probe.py"]
    )


def test_untracked_rego_and_shell_under_claude_are_offenders() -> None:
    """`.rego` and `.sh` under `.claude/` are code too."""
    paths = [".claude/x.rego", ".claude/swarm3/run.sh"]
    That(claude_code_census.offenders(paths)).equals(paths)


def test_a_worktree_checkout_is_not_an_offender() -> None:
    """The harness's `.claude/worktrees/<name>/` is a checkout of the repo, not `.claude/` code."""
    That(claude_code_census.offenders([".claude/worktrees/wf_1/hooks/src/x.py"])).equals([])


def test_a_worktrees_own_claude_dir_is_an_offender() -> None:
    """A worktree's own `.claude/tool.py` is still code under `.claude/`."""
    path = ".claude/worktrees/wf_1/.claude/tool.py"
    That(claude_code_census.offenders([path])).equals([path])


def test_notes_and_code_outside_claude_are_not_offenders() -> None:
    """Notes under `.claude/` and code elsewhere pass."""
    paths = [".claude/design/notes.md", "hooks/src/claude.py", "not.claude/x.py"]
    That(claude_code_census.offenders(paths)).equals([])


def test_report_refuses_and_names_each_offender(capsys: pytest.CaptureFixture[str]) -> None:
    """The report exits 1 and names the offender, not the note beside it."""
    That(claude_code_census.report([".claude/p.py", ".claude/n.md"])).equals(1)
    err = capsys.readouterr().err
    Having(err).contains(".claude/p.py")
    Having(err).lacks(".claude/n.md")


def test_report_passes_on_a_clean_census() -> None:
    """The report exits 0 when nothing under `.claude/` is code."""
    That(claude_code_census.report([".claude/n.md"])).equals(0)


def test_untracked_lists_ignored_and_unignored_files_but_not_tracked_ones(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The census population is every untracked `.claude/` file, gitignored or not."""
    for name in [name for name in os.environ if name.startswith("GIT_")]:
        monkeypatch.delenv(name)
    git = shutil.which("git")
    if git is None:
        pytest.skip("git is not installed")
    repo = tmp_path / "decoy"
    made = runproc.run([git, "init", "--quiet", str(repo)])
    That(made.returncode).equals(0, made.stderr)
    claude = repo / ".claude"
    (claude / "design").mkdir(parents=True)
    (repo / ".gitignore").write_text(".claude/design/\n", encoding="utf-8")
    for rel in ("design/hidden.py", "loose.sh", "kept.py"):
        (claude / rel).write_text("", encoding="utf-8")
    (repo / "outside.py").write_text("", encoding="utf-8")
    staged = runproc.run([git, "-C", str(repo), "add", ".claude/kept.py"])
    That(staged.returncode).equals(0, staged.stderr)
    That(sorted(claude_code_census.untracked(str(repo)))).equals(
        [".claude/design/hidden.py", ".claude/loose.sh"]
    )


def test_a_directory_git_refuses_is_cannot_census_exit_two_never_a_clean_tree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Git failing on a non-repository is exit 2 and a stated reason, not an empty census."""
    for name in [name for name in os.environ if name.startswith("GIT_")]:
        monkeypatch.delenv(name)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    if shutil.which("git") is None:
        pytest.skip("git is not installed")
    cannot = 2
    That(claude_code_census.main([str(tmp_path)])).equals(cannot)
    Having(capsys.readouterr().err).contains("CANNOT CENSUS")
