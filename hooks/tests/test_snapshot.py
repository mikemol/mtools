# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `mikemol-snapshot`: a gate's tree at one fixed, locked, namespaced path (W845)."""

from __future__ import annotations

import fcntl
import os
from typing import TYPE_CHECKING

import pytest

from mikemol.hooks import runproc, scratch, snapshot

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path

_SHA = 40
_RAN_AND_SAID_127 = 127
_GIT_FAILED = 128


def _git(root: Path, *args: str) -> str:
    code, out = scratch.git_out(["git", "-C", str(root), *args])
    assert code == 0, out
    return out


def _repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "t@example.org")
    _git(root, "config", "user.name", "t")
    (root / "keep.txt").write_text("keep\n", encoding="utf-8")
    (root / "edit.txt").write_text("one\n", encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "init")
    return root


def test_the_index_is_materialized_at_a_fixed_path_and_stamped(tmp_path: Path) -> None:
    """⚑ The path is `<namespace>/<repo>/tree`, the same every time, and names its tree sha."""
    root = _repo(tmp_path)
    space = tmp_path / "space"
    tree = snapshot.tree_of(root, working=False)
    with snapshot.Snapshot("repo", space) as snap:
        snap.materialize(root, tree)
        assert snap.path == space / "repo" / "tree"
        assert (snap.path / "keep.txt").read_text(encoding="utf-8") == "keep\n"
        assert snap.stamped() == tree
    assert len(tree) == _SHA


def test_a_working_snapshot_sees_uncommitted_work_and_leaves_the_real_index_alone(
    tmp_path: Path,
) -> None:
    """⚑⚑ Iterating on edits needs no commit and no `git add`: the real index is not written."""
    root = _repo(tmp_path)
    (root / "edit.txt").write_text("two\n", encoding="utf-8")
    (root / "new.txt").write_text("new\n", encoding="utf-8")
    staged_before = _git(root, "diff", "--cached", "--name-only")
    tree = snapshot.tree_of(root, working=True)
    with snapshot.Snapshot("repo", tmp_path / "space") as snap:
        snap.materialize(root, tree)
        assert (snap.path / "edit.txt").read_text(encoding="utf-8") == "two\n"
        assert (snap.path / "new.txt").is_file()
    assert not staged_before
    assert not _git(root, "diff", "--cached", "--name-only")


def test_an_update_writes_and_removes_only_what_changed(tmp_path: Path) -> None:
    """⚑ Unchanged files keep their bytes (and inode), so bazel re-reads nothing it need not."""
    root = _repo(tmp_path)
    with snapshot.Snapshot("repo", tmp_path / "space") as snap:
        snap.materialize(root, snapshot.tree_of(root, working=True))
        kept = (snap.path / "keep.txt").stat().st_ino
        (root / "edit.txt").write_text("two\n", encoding="utf-8")
        (root / "keep.txt").unlink()
        (root / "keep.txt").write_text("keep\n", encoding="utf-8")
        (root / "gone.txt").write_text("x\n", encoding="utf-8")
        snap.materialize(root, snapshot.tree_of(root, working=True))
        (root / "gone.txt").unlink()
        touched = snap.materialize(root, snapshot.tree_of(root, working=True))
        assert touched == ["gone.txt"]
        assert not (snap.path / "gone.txt").exists()
        assert (snap.path / "edit.txt").read_text(encoding="utf-8") == "two\n"
        assert (snap.path / "keep.txt").stat().st_ino == kept


def test_a_file_lost_from_the_path_is_written_back_though_the_stamp_matches(
    tmp_path: Path,
) -> None:
    """⚑ The stamp names a tree, not the files still there (W948): a lost file is restored."""
    root = _repo(tmp_path)
    tree = snapshot.tree_of(root, working=False)
    with snapshot.Snapshot("repo", tmp_path / "space") as snap:
        snap.materialize(root, tree)
        kept = (snap.path / "keep.txt").stat().st_ino
        (snap.path / "edit.txt").unlink()
        assert snap.materialize(root, tree) == ["edit.txt"]
        assert (snap.path / "edit.txt").read_text(encoding="utf-8") == "one\n"
        assert (snap.path / "keep.txt").stat().st_ino == kept
        assert snap.materialize(root, tree) == []


def test_a_second_writer_cannot_take_the_lock_while_a_run_holds_it(tmp_path: Path) -> None:
    """⚑⚑ The tree a run reads cannot be rewritten under it: the lock is exclusive."""
    space = tmp_path / "space"
    with snapshot.Snapshot("repo", space):
        other = os.open(space / "repo" / snapshot.LOCK, os.O_RDWR)
        try:
            with pytest.raises(BlockingIOError):
                fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            os.close(other)


def test_a_command_runs_in_the_snapshot_and_its_status_is_returned(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """⚑ `-- CMD` runs with the snapshot as its working directory, under the lock."""
    root = _repo(tmp_path)
    monkeypatch.setenv(snapshot.NAMESPACE_ENV, str(tmp_path / "space"))
    assert snapshot.main([str(root), "--", "test", "-f", "keep.txt"]) == 0
    assert snapshot.main([str(root), "--", "test", "-f", "absent.txt"]) == 1
    assert snapshot.main([str(root)]) == 0
    assert capsys.readouterr().out.strip() == str(tmp_path / "space" / "repo" / "tree")


def test_a_usage_error_is_exit_two(capsys: pytest.CaptureFixture[str]) -> None:
    """⚑ No repo, or two modes, is a usage error and says so."""
    assert snapshot.main([]) == snapshot.EXIT_USAGE
    assert snapshot.main(["a", "--index", "--working"]) == snapshot.EXIT_USAGE
    assert "usage: mikemol-snapshot" in capsys.readouterr().err


def test_an_unknown_flag_is_a_usage_error_not_a_repository_name(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """⚑ `--help` was read as the repo `~/github/--help` and git failed on it (exit 3)."""
    assert snapshot.main(["--help"]) == snapshot.EXIT_USAGE
    assert snapshot.main(["--bogus", "--index"]) == snapshot.EXIT_USAGE
    assert "usage: mikemol-snapshot" in capsys.readouterr().err


def test_a_tracked_symlink_is_refused_and_named_not_followed_or_crashed_on(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """⚑ A tracked link to a sibling directory is not carried and not followed; the rest lands.

    luthen-observability tracks `images/paperkit-executor` as a link to a sibling repo; the `data`
    filter raised on it and every isolated commit there traced back (luthen-observability:W832).
    Operator ruling 2026-10-02: a link is refused and named, never followed or recreated. The link
    here exists only in tmp_path, to prove the refusal.
    """
    root = _repo(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.txt").write_text("secret\n", encoding="utf-8")
    (root / "link").symlink_to("../outside")
    _git(root, "add", "-A")
    tree = snapshot.tree_of(root, working=False)
    with snapshot.Snapshot("repo", tmp_path / "space") as snap:
        snap.materialize(root, tree)
        assert (snap.path / "keep.txt").is_file()
        assert not (snap.path / "link").is_symlink()
        assert not (snap.path / "link").exists()
        assert snap.materialize(root, tree) == []
    assert "tracked symlink not carried (a link is refused, never followed): link\n" in (
        capsys.readouterr().err
    )


def test_a_command_that_cannot_start_is_exit_three_and_a_command_that_says_127_is_127(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """⚑ W4048: the runner that starts CMD must not fold "no such program" into a status.

    A CMD that could not start is the snapshot's own failure (exit 3, named on stderr); a CMD that
    ran and exited 127 is the CMD's answer and comes back as it said it.
    """
    root = _repo(tmp_path)
    monkeypatch.setenv(snapshot.NAMESPACE_ENV, str(tmp_path / "space"))
    assert snapshot.main([str(root), "--", "no-such-program-w4048"]) == snapshot.EXIT_NOT_TAKEN
    assert "mikemol-snapshot: " in capsys.readouterr().err
    assert snapshot.main([str(root), "--", "sh", "-c", "exit 127"]) == _RAN_AND_SAID_127


def test_a_git_that_fails_or_is_missing_is_exit_three_and_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """⚑ W4048: a tree git cannot name is exit 3 with the reason, whether git failed or is gone."""
    root = _repo(tmp_path)
    monkeypatch.setenv(snapshot.NAMESPACE_ENV, str(tmp_path / "space"))
    assert snapshot.main([str(tmp_path / "nowhere"), "--index"]) == snapshot.EXIT_NOT_TAKEN
    assert "returned non-zero exit status" in capsys.readouterr().err
    monkeypatch.setenv("PATH", str(tmp_path))
    assert snapshot.main([str(root)]) == snapshot.EXIT_NOT_TAKEN
    assert "git is not installed" in capsys.readouterr().err


def test_an_archive_git_cannot_make_is_exit_three_and_not_an_empty_tree(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """⚑ W4048: a failed `git archive` raises as it did under `check=True`, and the run says so."""
    root = _repo(tmp_path)
    monkeypatch.setenv(snapshot.NAMESPACE_ENV, str(tmp_path / "space"))
    real_bytes = runproc.run_bytes

    def run_bytes(argv: Sequence[str], cwd: Path | None = None) -> runproc.BytesResult:
        if "archive" in argv:
            return runproc.BytesResult(_GIT_FAILED, b"", b"fatal: not a tree")
        return real_bytes(argv, cwd)

    monkeypatch.setattr(runproc, "run_bytes", run_bytes)
    assert snapshot.main([str(root)]) == snapshot.EXIT_NOT_TAKEN
    assert f"returned non-zero exit status {_GIT_FAILED}" in capsys.readouterr().err
    assert not (tmp_path / "space" / "repo" / "tree" / "keep.txt").exists()


def test_every_child_is_started_through_runproc(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """⚑ W4048: git's questions, its archive and CMD all start through the runproc seam.

    The module spells no subprocess of its own, so its per-file lint entries can go (W4049); this
    holds the claim at the other end: each of the three kinds of child is seen at the seam.
    """
    root = _repo(tmp_path)
    monkeypatch.setenv(snapshot.NAMESPACE_ENV, str(tmp_path / "space"))
    started: list[str] = []
    real_run, real_bytes, real_in = runproc.run, runproc.run_bytes, runproc.run_in

    def run(
        argv: Sequence[str], cwd: Path | None = None, env: Mapping[str, str] | None = None
    ) -> runproc.Result:
        started.append("run")
        return real_run(argv, cwd, env)

    def run_bytes(argv: Sequence[str], cwd: Path | None = None) -> runproc.BytesResult:
        started.append("archive" if "archive" in argv else "run_bytes")
        return real_bytes(argv, cwd)

    def run_in(argv: Sequence[str], cwd: Path) -> int:
        started.append("run_in")
        return real_in(argv, cwd)

    monkeypatch.setattr(runproc, "run", run)
    monkeypatch.setattr(runproc, "run_bytes", run_bytes)
    monkeypatch.setattr(runproc, "run_in", run_in)
    assert snapshot.main([str(root), "--", "test", "-f", "keep.txt"]) == 0
    assert {"run", "archive", "run_in"} <= set(started)
