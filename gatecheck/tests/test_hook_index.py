# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `hook_index`: a refusal names the divergent paths, before any build cost.

Every git case runs in a DECOY repository made under tmp_path, with every GIT_* variable removed
and global/system git config off: a commit hook exports GIT_DIR and GIT_INDEX_FILE, which would
point git at the real repository.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

import pytest
from mikemol.expect import Having, That, holds, needed
from mikemol.procrun.proc import capture

from mikemol.gatecheck import hook_index, outcome

if TYPE_CHECKING:
    from pathlib import Path


def _git(root: Path, *args: str) -> None:
    argv = ["git", "-c", "user.name=decoy", "-c", "user.email=decoy@invalid", *args]
    done = capture(argv, cwd=root)
    That(done.returncode).equals(0, done.stderr)


@pytest.fixture()
def decoy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Build a repository in tmp_path with one committed file, and make it the cwd.

    Returns:
        the repository root.

    """
    for key in [k for k in os.environ if k.startswith("GIT_")]:
        monkeypatch.delenv(key)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.delenv("PK_HOOK_ALLOW_DIRTY", raising=False)
    (tmp_path / "base.py").write_text("X = 1\n", encoding="utf-8")
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-q", "-m", "base")
    monkeypatch.chdir(tmp_path)
    return tmp_path


def _fake(returncode: int, stdout: str = "", stderr: str = "") -> outcome.Outcome:
    return outcome.Outcome(returncode, stdout, stderr)


def test_git_status_reads_the_live_porcelain_of_the_cwd(decoy: Path) -> None:
    """The default seam runs `git status --porcelain=v1 -z` where the process stands."""
    holds(not hook_index.git_status().stdout)
    (decoy / "new.py").write_text("Y = 2\n", encoding="utf-8")
    proc = hook_index.git_status()
    That(proc.returncode).equals(0)
    That(proc.stdout).equals("?? new.py\0")


def test_git_status_reports_a_failure_of_git_itself(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Outside any repository git's refusal is the exit status and its words, not a clean tree."""
    for key in [k for k in os.environ if k.startswith("GIT_")]:
        monkeypatch.delenv(key)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    monkeypatch.chdir(tmp_path)
    proc = hook_index.git_status()
    That(proc.returncode).not_equals(0)
    needed(proc.stderr.strip())
    holds(not proc.stdout)


def test_no_git_on_the_path_is_a_failure_the_hook_refuses_on(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """With no git to find, the seam answers 127 and says so, and main refuses, not passes."""
    monkeypatch.setenv("PATH", "")
    That(hook_index.git_status()).equals(outcome.Outcome(127, "", "git is not installed"))
    That(hook_index.main()).equals(1)
    Having(capsys.readouterr().err).contains("git status failed — git is not installed")


def test_the_path_git_was_resolved_to_is_the_one_started(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The program run is the resolved path, not the bare name looked up again by the start."""
    stub = tmp_path / "resolved-git"
    stub.write_text('#!/bin/sh\necho "$@"\n', encoding="utf-8")
    stub.chmod(0o755)

    def which(_name: str) -> str:
        return str(stub)

    monkeypatch.setattr("shutil.which", which)
    monkeypatch.setenv("PATH", "")
    That(hook_index.git_status()).equals(outcome.Outcome(0, "status --porcelain=v1 -z\n", ""))


def test_a_clean_tree_is_equivalent_and_passes(
    decoy: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Nothing diverges: exit 0 and the hook's verdict is declared the commit's."""
    needed(decoy.is_dir())
    That(hook_index.main()).equals(0)
    captured = capsys.readouterr()
    Having(captured.out).contains("worktree ≡ index")
    holds(not captured.err)


def test_an_untracked_and_an_unstaged_path_are_refused_by_name(
    decoy: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Both dirt kinds make exit 1, each path is named, and both remedies are stated."""
    (decoy / "untracked.py").write_text("Z = 3\n", encoding="utf-8")
    (decoy / "base.py").write_text("X = 2\n", encoding="utf-8")
    That(hook_index.main()).equals(1)
    err = capsys.readouterr().err
    Having(err).contains("hook-index: REFUSED")
    Having(err).contains("  base.py\n")
    Having(err).contains("  untracked.py\n")
    Having(err).contains("git add <path>")
    Having(err).contains("PK_HOOK_ALLOW_DIRTY=1")


def test_a_staged_change_is_not_a_divergence(
    decoy: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A change staged in full leaves worktree == index, so the hook passes."""
    (decoy / "base.py").write_text("X = 2\n", encoding="utf-8")
    _git(decoy, "add", "base.py")
    That(hook_index.main()).equals(0)
    Having(capsys.readouterr().out).contains("worktree ≡ index")


def test_allow_dirty_downgrades_the_refusal_to_an_advisory(
    decoy: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """`PK_HOOK_ALLOW_DIRTY=1`: exit 0, still names the paths, no remedy line."""
    (decoy / "untracked.py").write_text("Z = 3\n", encoding="utf-8")
    monkeypatch.setenv("PK_HOOK_ALLOW_DIRTY", "1")
    That(hook_index.main()).equals(0)
    err = capsys.readouterr().err
    Having(err).contains("hook-index: ADVISORY")
    Having(err).contains("  untracked.py\n")
    Having(err).lacks("git add")


def test_only_the_value_one_selects_the_advisory(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Any other value of the variable is still a refusal."""
    monkeypatch.setenv("PK_HOOK_ALLOW_DIRTY", "yes")
    That(hook_index.main(status=lambda: _fake(0, "?? x.py\0"))).equals(1)
    Having(capsys.readouterr().err).contains("hook-index: REFUSED")


def test_a_failing_git_status_is_reported_and_refuses(capsys: pytest.CaptureFixture[str]) -> None:
    """A non-zero `git status` exits 1 and quotes git's own stderr."""
    That(hook_index.main(status=lambda: _fake(128, stderr="fatal: not a repo\n"))).equals(1)
    Having(capsys.readouterr().err).contains("git status failed — fatal: not a repo")


def _always_clean(_porcelain: str, _allow: tuple[str, ...] = ()) -> list[str]:
    return []


def test_an_unsound_parser_refuses_before_reading_git(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A parser that cannot refuse the synthetic dirty line is theater: exit 1, git untouched."""
    monkeypatch.setattr(hook_index, "divergent", _always_clean)
    asked: list[str] = []

    def spy() -> outcome.Outcome:
        asked.append("git")
        return _fake(0)

    That(hook_index.main(status=spy)).equals(1)
    Having(capsys.readouterr().err).contains("SELF-PROOF FAIL")
    holds(not asked)


_REFUSED = 2


def test_an_argument_is_refused_by_name_before_git_is_read(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Any argument exits 2 naming it, and git is never asked: a dropped flag reads as a pass.

    ⚑ el-openglo:W99 measured the installed hook commands ignoring argv, so `--help` exited 0 with
    no output. paperkit's `hook_index` ignored it too; this one refuses.
    """

    def spy() -> outcome.Outcome:
        msg = "git was read before the argument was refused"
        raise AssertionError(msg)

    That(hook_index.main(["--help"], status=spy)).equals(_REFUSED)
    Having(capsys.readouterr().err).contains("'--help'")


def test_the_console_entry_hands_main_the_real_argv(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """`cli` passes `sys.argv[1:]` to `main`, so a flag on the command line is refused."""
    monkeypatch.setattr("sys.argv", ["mikemol-hook-index", "--allow-dirty"])
    That(hook_index.cli()).equals(_REFUSED)
    Having(capsys.readouterr().err).contains("'--allow-dirty'")
