# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses that landing a stack moves HEAD once, pushes through the repo's hook, and never races.

W1163. ⚑ THE REMOTE IS THE FACT: a bare repository stands in for origin and its main is read back
with `rev-parse`, so a landing that moved HEAD but did not push shows as a remote still at the old
commit. ⚑ THE RACE IS THE CONTROL: a peer commits after the stack was built, and the landing must
leave that commit at HEAD and the remote untouched.
"""

from __future__ import annotations

import inspect
import os
import shlex
import shutil
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest
from mikemol.expect import Having, That, holds, needed

from mikemol.hooks import commit_kata as ck
from mikemol.hooks import isolated, scratch, stackland, stacklanding

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence
    from pathlib import Path


_EXECUTABLE = 0o755
_PUSH = "#!/bin/sh\ngit push origin HEAD:main\n"
_TRIES = 3


def _git(root: Path, *args: str) -> str:
    """Run the real git and fail loudly.

    Returns:
        git's stdout.

    """
    code, out = scratch.git_out(
        ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args]
    )
    That(code).equals(0, out)
    return out


def _repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    """Build a pushed repository with a post-commit hook that pushes, and edits to a and b.

    Returns:
        the working repository's root and the bare remote's path.

    """
    for name in [name for name in os.environ if name.startswith("GIT_")]:
        monkeypatch.delenv(name)
    for key, value in {
        "GIT_CEILING_DIRECTORIES": str(tmp_path),
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.invalid",
        "GIT_CONFIG_NOSYSTEM": "1",
        "HOME": str(tmp_path),
    }.items():
        monkeypatch.setenv(key, value)
    remote = tmp_path / "origin.git"
    remote.mkdir()
    _git(remote, "init", "--quiet", "--bare", "-b", "main")
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "--quiet", "-b", "main")
    for name in ("a.txt", "b.txt"):
        (root / name).write_text("original\n", encoding="utf-8")
    _git(root, "add", ".")
    _git(root, "commit", "--quiet", "-m", "first")
    _git(root, "remote", "add", "origin", str(remote))
    _git(root, "push", "--quiet", "origin", "HEAD:main")
    hook = root / ".git" / "hooks" / "post-commit"
    hook.write_text(_PUSH, encoding="utf-8")
    hook.chmod(_EXECUTABLE)
    (root / "a.txt").write_text("edited a\n", encoding="utf-8")
    (root / "b.txt").write_text("edited b\n", encoding="utf-8")
    return root, remote


@dataclass
class _Failed:
    """A git answer that failed the way a held index lock does."""

    returncode: int = 128
    stdout: str = ""
    stderr: str = "fatal: Unable to create 'index.lock': File exists."


def _flaky(failures: int, calls: list[str]) -> isolated.EnvRunner:
    """Wrap the real runner so the first `failures` restores fail, and count every restore.

    Returns:
        the wrapping runner.

    """

    def run(argv: Sequence[str], env: Mapping[str, str], cwd: Path) -> isolated.Done:
        if argv[0] == "restore":
            calls.append("restore")
            if len(calls) <= failures:
                return _Failed()
        return ck.run_git_in(argv, env, cwd)

    return run


def _built(root: Path) -> tuple[str, list[str]]:
    """Build a two-entry stack on HEAD.

    Returns:
        the starting HEAD and the commits.

    """
    head = _git(root, "rev-parse", "HEAD").strip()
    entries = [stackland.Entry("one\n", ("a.txt",)), stackland.Entry("two\n", ("b.txt",))]
    stack = stackland.build(root, entries, ck.run_git_in, head)
    That(stack.failed).is_same(None)
    return head, stack.commits


def test_landing_moves_head_to_the_tip_refreshes_the_index_and_pushes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """HEAD and the remote's main both read the tip; the committed paths show no staged change."""
    root, remote = _repo(tmp_path, monkeypatch)
    head, commits = _built(root)
    paths = ["a.txt", "b.txt"]
    landing = stacklanding.land(root, commits, head, paths, ck.run_git_in)
    needed(landing.moved)
    That(_git(root, "rev-parse", "HEAD").strip()).equals(commits[-1])
    That(_git(remote, "rev-parse", "main").strip()).equals(commits[-1])
    holds(not _git(root, "diff", "--cached", "--name-only", "--", *paths).split())
    holds(not _git(root, "status", "--porcelain", "--", *paths))


def test_a_stack_frozen_elsewhere_restores_untouched_working_copies_and_names_edited_ones(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W2193: the main tree's copies are stale bytes; a is restored to HEAD, b (edited) is named."""
    root, _remote = _repo(tmp_path, monkeypatch)
    head, commits = _built(root)
    (root / "a.txt").write_text("original\n", encoding="utf-8")
    (root / "b.txt").write_text("someone's own edit\n", encoding="utf-8")
    landing = stacklanding.land(root, commits, head, ["a.txt", "b.txt"], ck.run_git_in)
    needed(landing.moved)
    That((root / "a.txt").read_text(encoding="utf-8")).equals("edited a\n")
    That((root / "b.txt").read_text(encoding="utf-8")).equals("someone's own edit\n")
    said = " ".join(landing.notes)
    Having(said).contains("working copy restored to HEAD for a.txt")
    Having(said).contains("working copy differs from HEAD and was left for b.txt")


def test_a_stack_built_in_the_main_tree_leaves_its_working_copies_alone_and_says_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The ordinary landing: the working files already equal HEAD, so no tree line is added."""
    root, _remote = _repo(tmp_path, monkeypatch)
    head, commits = _built(root)
    landing = stacklanding.land(root, commits, head, ["a.txt", "b.txt"], ck.run_git_in)
    needed(landing.moved)
    holds(not any("working copy" in note for note in landing.notes))


def test_a_copy_written_back_to_the_start_bytes_after_the_landing_is_restored_and_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W2226: the post-commit hook plays the second writer; the landing notices and restores a."""
    root, _remote = _repo(tmp_path, monkeypatch)
    head, commits = _built(root)
    hook = root / ".git" / "hooks" / "post-commit"
    hook.write_text(_PUSH + "printf 'original\\n' > a.txt\n", encoding="utf-8")
    landing = stacklanding.land(root, commits, head, ["a.txt", "b.txt"], ck.run_git_in)
    needed(landing.moved)
    That((root / "a.txt").read_text(encoding="utf-8")).equals("edited a\n")
    said = " ".join(landing.notes)
    Having(said).contains("working copy of a.txt held the start commit's bytes AFTER the landing")
    Having(said).contains("restored again")
    Having(said).lacks("b.txt held")


def test_a_restore_that_git_refuses_at_first_is_retried_and_lands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W2226: a held index lock fails the restore twice; the third try restores a.txt."""
    monkeypatch.setattr(isolated, "REFRESH_PAUSE_S", 0.0)
    root, _remote = _repo(tmp_path, monkeypatch)
    head, commits = _built(root)
    (root / "a.txt").write_text("original\n", encoding="utf-8")
    calls: list[str] = []
    landing = stacklanding.land(root, commits, head, ["a.txt", "b.txt"], _flaky(2, calls))
    needed(landing.moved)
    That((root / "a.txt").read_text(encoding="utf-8")).equals("edited a\n")
    That(len(calls)).equals(_TRIES)
    Having(" ".join(landing.notes)).contains("working copy restored to HEAD for a.txt")


def test_a_restore_that_never_succeeds_is_named_with_gits_reason_not_as_an_edit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W2226: every restore fails: the note says could not be restored and quotes git's reason."""
    monkeypatch.setattr(isolated, "REFRESH_PAUSE_S", 0.0)
    root, _remote = _repo(tmp_path, monkeypatch)
    head, commits = _built(root)
    (root / "a.txt").write_text("original\n", encoding="utf-8")
    landing = stacklanding.land(root, commits, head, ["a.txt", "b.txt"], _flaky(99, []))
    needed(landing.moved)
    That((root / "a.txt").read_text(encoding="utf-8")).equals("original\n")
    said = " ".join(landing.notes)
    Having(said).contains(
        "working copy could not be restored for a.txt (git said: fatal: Unable to create"
    )
    Having(said).lacks("differs from HEAD and was left for a.txt")


def test_a_head_that_moved_during_the_gate_is_a_race_and_nothing_changes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A peer commits after the build: the landing is refused and their commit stays at HEAD."""
    root, remote = _repo(tmp_path, monkeypatch)
    head, commits = _built(root)
    (root / "peer.txt").write_text("peer\n", encoding="utf-8")
    _git(root, "add", "peer.txt")
    _git(root, "commit", "--quiet", "-m", "peer's commit")
    peer = _git(root, "rev-parse", "HEAD").strip()
    landing = stacklanding.land(root, commits, head, ["a.txt", "b.txt"], ck.run_git_in)
    holds(not landing.moved)
    That(landing.outcome).is_same(stacklanding.Outcome.RACED)
    holds(not landing.refused)
    needed(landing.reason)
    That(_git(root, "rev-parse", "HEAD").strip()).equals(peer)
    That(_git(remote, "rev-parse", "main").strip()).equals(peer)


def test_a_directory_path_does_not_unstage_a_peers_file_staged_under_it_after_the_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W3013: the landing refreshes the files the stack committed, not the paths it was asked for.

    The stack names the directory `d`; a peer stages `d/peer.txt` after the build. Resetting `d`
    would unstage it, which the stack never committed. The control: the committed `d/f.txt` is
    refreshed (no staged change left) and the peer's file is the only one still staged.
    """
    root, _remote = _repo(tmp_path, monkeypatch)
    (root / "d").mkdir()
    (root / "d" / "f.txt").write_text("original\n", encoding="utf-8")
    _git(root, "add", "d")
    _git(root, "commit", "--quiet", "-m", "a directory")
    (root / "d" / "f.txt").write_text("edited\n", encoding="utf-8")
    head = _git(root, "rev-parse", "HEAD").strip()
    stack = stackland.build(root, [stackland.Entry("dir\n", ("d",))], ck.run_git_in, head)
    That(stack.failed).is_same(None)
    (root / "d" / "peer.txt").write_text("a peer's new file\n", encoding="utf-8")
    _git(root, "add", "d/peer.txt")
    landing = stacklanding.land(root, stack.commits, head, ["d"], ck.run_git_in)
    needed(landing.moved)
    That(_git(root, "diff", "--cached", "--name-only").split()).equals(["d/peer.txt"])
    That(_git(root, "show", "--name-only", "--format=", "HEAD").split()).equals(["d/f.txt"])


def test_a_glob_named_file_is_refreshed_alone_and_its_neighbour_stays_staged(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W3013: `a[1].txt` is read literally, so a peer's staged `a1.txt` is not unstaged with it."""
    root, _remote = _repo(tmp_path, monkeypatch)
    for name in ("a[1].txt", "a1.txt"):
        (root / name).write_text("original\n", encoding="utf-8")
    _git(root, "add", "--", "a[1].txt", "a1.txt")
    _git(root, "commit", "--quiet", "-m", "two files")
    (root / "a[1].txt").write_text("edited\n", encoding="utf-8")
    head = _git(root, "rev-parse", "HEAD").strip()
    entries = [stackland.Entry("glob\n", ("a[1].txt",))]
    stack = stackland.build(root, entries, ck.run_git_in, head)
    That(stack.failed).is_same(None)
    (root / "a1.txt").write_text("a peer's edit\n", encoding="utf-8")
    _git(root, "add", "--", "a1.txt")
    landing = stacklanding.land(root, stack.commits, head, ["a[1].txt"], ck.run_git_in)
    needed(landing.moved)
    That(_git(root, "diff", "--cached", "--name-only").split()).equals(["a1.txt"])
    Having(" ".join(landing.notes)).contains("for 1 committed path(s)")


def test_a_commit_list_git_cannot_read_leaves_the_index_alone_and_gives_the_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W3013: with no list of committed files the landing resets nothing and names the command."""
    root, _remote = _repo(tmp_path, monkeypatch)
    head, commits = _built(root)
    seen: list[str] = []

    def run(argv: Sequence[str], env: Mapping[str, str], cwd: Path) -> isolated.Done:
        seen.append(argv[0])
        if argv[0] == "diff-tree":
            return _Failed()
        return ck.run_git_in(argv, env, cwd)

    landing = stacklanding.land(root, commits, head, ["a.txt", "b.txt"], run)
    needed(landing.moved)
    Having(seen).lacks("reset")
    note = landing.notes[0]
    Having(note).contains("real index NOT refreshed and working copies NOT checked")
    Having(note).contains("Unable to create")
    where = shlex.quote(str(root))
    Having(note).contains(
        f"git -C {where} diff-tree -r -z --name-only --no-renames {head} {commits[-1]}"
    )
    # ⚑ -r: GNU xargs runs its command once on EMPTY input, and a pathless reset is the whole index.
    Having(note).contains(f"GIT_LITERAL_PATHSPECS=1 xargs -0 -r git -C {where} reset -q --")
    Having(note).lacks("a.txt")
    Having(note).lacks("b.txt")


def test_a_committed_name_that_is_not_utf8_is_reported_and_the_landing_does_not_crash(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W3013: git prints the raw bytes of the name; reading them used to raise after HEAD moved."""
    root, _remote = _repo(tmp_path, monkeypatch)
    (root / "d").mkdir()
    (root / "d" / "f.txt").write_text("original\n", encoding="utf-8")
    _git(root, "add", "d")
    _git(root, "commit", "--quiet", "-m", "a directory")
    head = _git(root, "rev-parse", "HEAD").strip()
    (root / os.fsdecode(b"d/\xff.txt")).write_bytes(b"odd\n")
    stack = stackland.build(root, [stackland.Entry("dir\n", ("d",))], ck.run_git_in, head)
    That(stack.failed).is_same(None)
    landing = stacklanding.land(root, stack.commits, head, ["d"], ck.run_git_in)
    needed(landing.moved)
    That(_git(root, "rev-parse", "HEAD").strip()).equals(stack.commits[-1])
    Having(landing.notes[0]).contains("a committed file name is not valid UTF-8")
    Having(landing.notes[0]).contains("xargs -0 -r git -C")


def test_a_stack_that_changed_nothing_resets_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W3013: an empty file list is never handed to `reset`, which would reset the whole index."""
    root, _remote = _repo(tmp_path, monkeypatch)
    head = _git(root, "rev-parse", "HEAD").strip()
    _git(root, "add", "--", "b.txt")
    landing = stacklanding.land(root, [head], head, ["a.txt"], ck.run_git_in)
    needed(landing.moved)
    That(landing.notes[0]).equals("no committed file to refresh (the stack named a.txt)")
    That(_git(root, "diff", "--cached", "--name-only").split()).equals(["b.txt"])


def test_an_exported_git_index_file_does_not_redirect_the_refresh_and_is_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W3015: the reset acts on the repository's own index, never on the one the caller exported.

    The exported index is a decoy holding the start commit and a peer's staged file. The landing
    must leave its bytes alone, refresh the REAL index (no staged change left against the new
    HEAD), and say that the exported value was overridden.
    """
    root, _remote = _repo(tmp_path, monkeypatch)
    head, commits = _built(root)
    decoy = tmp_path / "decoy.index"
    scope = {"GIT_INDEX_FILE": str(decoy)}
    That(ck.run_git_in(["read-tree", "HEAD"], scope, root).returncode).equals(0)
    (root / "peer.txt").write_text("a peer's file\n", encoding="utf-8")
    That(ck.run_git_in(["add", "--", "peer.txt"], scope, root).returncode).equals(0)
    before = decoy.read_bytes()
    monkeypatch.setenv("GIT_INDEX_FILE", str(decoy))
    landing = stacklanding.land(root, commits, head, ["a.txt", "b.txt"], ck.run_git_in)
    needed(landing.moved)
    That(decoy.read_bytes()).equals(before)
    monkeypatch.delenv("GIT_INDEX_FILE")
    holds(not _git(root, "diff", "--cached", "--name-only", "--", "a.txt", "b.txt").split())
    said = " ".join(landing.notes)
    Having(said).contains(f"GIT_INDEX_FILE={decoy}")
    Having(said).contains("overridden")


def test_an_exported_git_dir_does_not_move_another_repositorys_head(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W3015: with `GIT_DIR` at another repository the landing still moves THIS one's HEAD only."""
    root, _remote = _repo(tmp_path, monkeypatch)
    head, commits = _built(root)
    other = tmp_path / "other"
    other.mkdir()
    _git(other, "init", "--quiet", "-b", "main")
    (other / "o.txt").write_text("other\n", encoding="utf-8")
    _git(other, "add", ".")
    _git(other, "commit", "--quiet", "-m", "other")
    other_head = _git(other, "rev-parse", "HEAD").strip()
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    landing = stacklanding.land(root, commits, head, ["a.txt", "b.txt"], ck.run_git_in)
    monkeypatch.delenv("GIT_DIR")
    needed(landing.moved)
    That(_git(root, "rev-parse", "HEAD").strip()).equals(commits[-1])
    That(_git(other, "rev-parse", "HEAD").strip()).equals(other_head)
    Having(" ".join(landing.notes)).contains(f"GIT_DIR={other / '.git'}")


def test_an_exported_git_work_tree_does_not_receive_the_restored_copies(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W3015: with `GIT_WORK_TREE` at another directory the stale copy is restored in THIS tree."""
    root, _remote = _repo(tmp_path, monkeypatch)
    head, commits = _built(root)
    (root / "a.txt").write_text("original\n", encoding="utf-8")
    elsewhere = tmp_path / "else where"
    elsewhere.mkdir()
    monkeypatch.setenv("GIT_WORK_TREE", str(elsewhere))
    landing = stacklanding.land(root, commits, head, ["a.txt", "b.txt"], ck.run_git_in)
    monkeypatch.delenv("GIT_WORK_TREE")
    needed(landing.moved)
    That((root / "a.txt").read_text(encoding="utf-8")).equals("edited a\n")
    holds(not list(elsewhere.iterdir()))
    Having(" ".join(landing.notes)).contains(f"GIT_WORK_TREE={shlex.quote(str(elsewhere))}")


def test_a_working_tree_whose_git_directory_is_named_by_a_dot_git_file_lands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W3015: `.git` may be a file (`gitdir: <path>`); the pin follows it, so the index is found."""
    root, remote = _repo(tmp_path, monkeypatch)
    moved = tmp_path / "separate.git"
    shutil.move(str(root / ".git"), str(moved))
    (root / ".git").write_text(f"gitdir: {moved}\n", encoding="utf-8")
    head, commits = _built(root)
    landing = stacklanding.land(root, commits, head, ["a.txt", "b.txt"], ck.run_git_in)
    needed(landing.moved)
    That(_git(remote, "rev-parse", "main").strip()).equals(commits[-1])
    holds(not _git(root, "diff", "--cached", "--name-only").split())
    holds(not any("overridden" in note for note in landing.notes))


def test_a_dot_git_file_naming_a_relative_directory_is_read_from_the_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W3015: the submodule layout names the git directory relative to the working tree."""
    root, remote = _repo(tmp_path, monkeypatch)
    modules = root / "modules"
    modules.mkdir()
    shutil.move(str(root / ".git"), str(modules / "inner.git"))
    (root / ".git").write_text("gitdir: modules/../modules/inner.git\n", encoding="utf-8")
    head, commits = _built(root)
    landing = stacklanding.land(root, commits, head, ["a.txt", "b.txt"], ck.run_git_in)
    needed(landing.moved)
    That(_git(remote, "rev-parse", "main").strip()).equals(commits[-1])


@pytest.mark.parametrize(
    ("plant", "cause"),
    [
        (b"nothing that names a repository\n", "does not start with gitdir:"),
        (b"\xff\xfe\n", "cannot be read as a gitdir file"),
        (b"gitdir: nowhere.git\n", "which is not a directory"),
    ],
)
def test_a_working_tree_whose_git_directory_cannot_be_found_is_refused_and_nothing_moves(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, plant: bytes, cause: str
) -> None:
    """W3015: with no git directory to pin, landing under the caller's variables is the hazard.

    The caller exports `GIT_DIR`, `GIT_WORK_TREE` and `GIT_INDEX_FILE`; were the landing to run
    unpinned they would carry it, and HEAD of the repository they name would move. It is refused
    before `update-ref`: HEAD stays, the exported index keeps its bytes, and the reason names the
    root and the cause.
    """
    root, _remote = _repo(tmp_path, monkeypatch)
    head, commits = _built(root)
    decoy = tmp_path / "decoy.index"
    scope = {"GIT_INDEX_FILE": str(decoy)}
    That(ck.run_git_in(["read-tree", "HEAD"], scope, root).returncode).equals(0)
    before = decoy.read_bytes()
    kept = tmp_path / "kept.git"
    shutil.move(str(root / ".git"), str(kept))
    (root / ".git").write_bytes(plant)
    for name, value in {
        "GIT_DIR": str(kept),
        "GIT_WORK_TREE": str(root),
        "GIT_INDEX_FILE": str(decoy),
    }.items():
        monkeypatch.setenv(name, value)
    landing = stacklanding.land(root, commits, head, ["a.txt", "b.txt"], ck.run_git_in)
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE"):
        monkeypatch.delenv(name)
    holds(not landing.moved)
    That(landing.outcome).is_same(stacklanding.Outcome.REFUSED)
    needed(landing.refused)
    Having(landing.reason).contains(str(root))
    Having(landing.reason).contains(cause)
    holds(not landing.notes)
    now = ck.run_git_in(["--git-dir", str(kept), "rev-parse", "HEAD"], {}, tmp_path)
    That(now.stdout.strip()).equals(head)
    That(decoy.read_bytes()).equals(before)


@pytest.mark.parametrize(
    ("outcome", "moved", "refused"),
    [
        (stacklanding.Outcome.MOVED, True, False),
        (stacklanding.Outcome.RACED, False, False),
        (stacklanding.Outcome.REFUSED, False, True),
    ],
)
def test_each_outcome_reads_as_exactly_one_of_moved_raced_or_refused(
    outcome: stacklanding.Outcome, *, moved: bool, refused: bool
) -> None:
    """github:R1357: a landing is one outcome, and `moved` and `refused` never hold together."""
    landing = stacklanding.Landing(outcome, reason="", notes=())
    That(landing.moved).is_same(moved)
    That(landing.refused).is_same(refused)


def test_a_landing_has_one_outcome_field_with_no_default_and_no_pair_of_bools() -> None:
    """github:R1357: every constructor must name its outcome, and no bool pair can disagree."""
    signature = inspect.signature(stacklanding.Landing)
    That(list(signature.parameters)).equals(["outcome", "reason", "notes"])
    Having(str(signature)).lacks("=")
