# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses that a stack submitted earlier commits the bytes it saw then (W1447).

⚑ REAL GIT, REAL SNAPSHOT FILE, THE RUN IN BETWEEN SIMULATED BY EDITING THE TREE: `at_submit`
writes the snapshot, a peer's stack "runs first" by changing the working tree, and `with_files`
must still hand back the submit-time blobs. The controls are the three fallbacks: no snapshot
named, a missing file, and a snapshot whose entry count no longer matches the stack file, each
freezing NOW rather than reading the tree late, and `forget` removing only what it was given.
"""

from __future__ import annotations

import json
from dataclasses import replace
from typing import TYPE_CHECKING

from mikemol.expect import That, holds, instance, needed, present

from mikemol.hooks import commit_kata, scratch, stackfreeze, stackrun, stacksnap

if TYPE_CHECKING:
    from pathlib import Path

RUN = commit_kata.run_git_in
IDENTITY = ["-c", "user.email=t@e.invalid", "-c", "user.name=t"]


def _git(root: Path, *args: str) -> str:
    code, out = scratch.git_out(["git", "-C", str(root), *args])
    That(code).equals(0, out)
    return out


def _repo(tmp_path: Path) -> tuple[Path, Path, Path]:
    # A repository, its ledger directory and a stack file naming a.txt, as the entry of W1.
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    (root / "a.txt").write_text("a.txt v0\n", encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, *IDENTITY, "commit", "-q", "-m", "base")
    stack = tmp_path / "stack.json"
    entry: dict[str, object] = {"waypoint": "W1", "subject": "s", "paths": ["a.txt"]}
    doc: list[dict[str, object]] = [entry]
    stack.write_text(json.dumps(doc), encoding="utf-8")
    return root, root / ".git" / "mtools", stack


def _items(stack: Path) -> list[stackrun.Item]:
    return instance(stackrun.items_of(stack), list)


def _framed(items: list[stackrun.Item], root: Path, env: dict[str, str]) -> list[stackrun.Item]:
    # The items with their files, which these tests expect to be given and not refused.
    return instance(stackfreeze.with_files(items, root, env, RUN), list)


def test_the_snapshot_taken_at_submit_survives_a_later_edit_of_the_tree(tmp_path: Path) -> None:
    """The control: a.txt is v1 at submit, v2 by the time the stack runs; the items carry v1."""
    root, ledger, stack = _repo(tmp_path)
    (root / "a.txt").write_text("a.txt v1\n", encoding="utf-8")
    snap = stackfreeze.at_submit(root, stack, ledger, "k1", RUN)
    snap = needed(snap)
    (root / "a.txt").write_text("a.txt v2 (a queued peer's edit)\n", encoding="utf-8")
    items = _framed(_items(stack), root, {stackfreeze.SNAP_ENV: snap})
    files = items[0].files
    files = present(files)
    That(_git(root, "cat-file", "-p", files[0].blob)).equals("a.txt v1\n")


def test_without_a_usable_snapshot_the_run_freezes_now_not_late(tmp_path: Path) -> None:
    """No variable, a vanished file, or a count mismatch: each freezes at run time."""
    root, ledger, stack = _repo(tmp_path)
    snap = stackfreeze.at_submit(root, stack, ledger, "k1", RUN)
    (root / "a.txt").write_text("a.txt v1\n", encoding="utf-8")
    for env in ({}, {stackfreeze.SNAP_ENV: str(tmp_path / "absent.snap")}):
        files = _framed(_items(stack), root, env)[0].files
        files = present(files)
        That(_git(root, "cat-file", "-p", files[0].blob)).equals("a.txt v1\n")
    first = _items(stack)[0]
    two = [first, replace(first, waypoint="W2", paths=("b.txt",))]
    mismatched = _framed(two, root, {stackfreeze.SNAP_ENV: snap})
    needed(all(item.files is not None for item in mismatched))


def test_a_stack_file_or_ledger_that_cannot_be_used_gives_no_snapshot(tmp_path: Path) -> None:
    """The controls: a malformed stack file and a missing ledger both return the empty string."""
    root, ledger, stack = _repo(tmp_path)
    broken = tmp_path / "broken.json"
    broken.write_text("{not a stack", encoding="utf-8")
    holds(not stackfreeze.at_submit(root, broken, ledger, "k1", RUN))
    holds(not stackfreeze.at_submit(root, stack, None, "k1", RUN))


def test_a_deletion_already_at_the_freeze_roots_head_is_refused_by_name(tmp_path: Path) -> None:
    """W3485: the file is gone and HEAD lacks it too, so the entry would silently drop it."""
    root, _, stack = _repo(tmp_path)
    _git(root, "rm", "-q", "a.txt")
    _git(root, *IDENTITY, "commit", "-q", "-m", "remove a")
    said = stackfreeze.dropped_refusal(root, stack, RUN)
    said = present(said)
    needed(said.startswith("W1: a.txt would be left out of the commit"))


def test_a_path_that_freezes_to_a_file_a_deletion_or_a_queue_read_is_not_refused(
    tmp_path: Path,
) -> None:
    """The controls: a present file, a tracked file now gone, a queue file and a bad stack file."""
    root, _, stack = _repo(tmp_path)
    That(stackfreeze.dropped_refusal(root, stack, RUN)).is_same(None)
    (root / "a.txt").unlink()
    That(stackfreeze.dropped_refusal(root, stack, RUN)).is_same(None)
    queue: dict[str, object] = {
        "waypoint": "W1",
        "subject": "s",
        "paths": [".claude/paths-forward.json"],
    }
    doc: list[dict[str, object]] = [queue]
    stack.write_text(json.dumps(doc), encoding="utf-8")
    That(stackfreeze.dropped_refusal(root, stack, RUN)).is_same(None)
    stack.write_text("{not a stack", encoding="utf-8")
    That(stackfreeze.dropped_refusal(root, stack, RUN)).is_same(None)


def _naming(tmp_path: Path, *paths: str) -> Path:
    # A stack file whose one entry, of W1, names `paths`.
    entry: dict[str, object] = {"waypoint": "W1", "subject": "s", "paths": list(paths)}
    doc: list[dict[str, object]] = [entry]
    stack = tmp_path / "named.json"
    stack.write_text(json.dumps(doc), encoding="utf-8")
    return stack


def test_a_misspelt_path_is_refused_by_name_and_only_it(tmp_path: Path) -> None:
    """W3485: a path nothing tracks and nothing holds freezes to nothing; its neighbour is fine."""
    root, _, _ = _repo(tmp_path)
    said = stackfreeze.dropped_refusal(root, _naming(tmp_path, "a.txt", "a.tx"), RUN)
    said = present(said)
    needed(said.startswith("W1: a.tx would be left out of the commit"))
    That(said.count("would be left out")).equals(1)


def test_a_directory_with_files_is_not_refused_and_a_wholly_removed_one_is(
    tmp_path: Path,
) -> None:
    """The control and the case: `src` with a file freezes to it; `src` removed entirely does not.

    A directory that is gone expands to its own name, which is no file and not itself tracked, so
    the tracked files under it would have been left in the landed tree: it is named too.
    """
    root, _, _ = _repo(tmp_path)
    (root / "src").mkdir()
    (root / "src" / "kept.py").write_text("kept\n", encoding="utf-8")
    _git(root, "add", "src")
    _git(root, *IDENTITY, "commit", "-q", "-m", "src")
    stack = _naming(tmp_path, "src")
    That(stackfreeze.dropped_refusal(root, stack, RUN)).is_same(None)
    (root / "src" / "kept.py").unlink()
    (root / "src").rmdir()
    said = stackfreeze.dropped_refusal(root, stack, RUN)
    said = present(said)
    needed(said.startswith("W1: src would be left out of the commit"))


def test_forget_removes_the_named_snapshot_and_nothing_else(tmp_path: Path) -> None:
    """The file it was given goes; an unset variable or an already-gone file is not an error."""
    root, ledger, stack = _repo(tmp_path)
    snap = stackfreeze.at_submit(root, stack, ledger, "k1", RUN)
    other = ledger / "stack-other.snap"
    other.write_text("[]", encoding="utf-8")
    stackfreeze.forget({stackfreeze.SNAP_ENV: snap})
    holds(not (ledger / "stack-k1.snap").exists())
    needed(other.exists())
    stackfreeze.forget({stackfreeze.SNAP_ENV: snap})
    stackfreeze.forget({})


def _side(root: Path) -> str:
    # A side commit that changes a.txt, leaving main where it was.
    _git(root, "checkout", "-q", "-b", "side")
    (root / "a.txt").write_text("a.txt side\n", encoding="utf-8")
    _git(root, *IDENTITY, "commit", "-q", "-a", "-m", "side")
    sha = _git(root, "rev-parse", "HEAD").strip()
    _git(root, "checkout", "-q", "main")
    return sha


def test_a_commit_that_would_undo_a_change_head_made_is_refused_by_name(tmp_path: Path) -> None:
    """W3619: a.txt moved on main after the side commit parted, so freezing it would revert."""
    root, _, stack = _repo(tmp_path)
    source = stacksnap.Commit(root, _side(root))
    That(stackfreeze.stale_refusal(source, stack, RUN)).is_same(None)
    That(stackfreeze.stale_refusal(root, stack, RUN)).is_same(None)
    (root / "a.txt").write_text("a.txt landed on main\n", encoding="utf-8")
    _git(root, *IDENTITY, "commit", "-q", "-a", "-m", "main moves")
    said = stackfreeze.stale_refusal(source, stack, RUN)
    said = present(said)
    needed(said.startswith("W1: a.txt changed on HEAD since"))


def test_without_a_snapshot_a_recorded_commit_is_frozen_not_the_tree(tmp_path: Path) -> None:
    """W3619: the fallback at run time reads the commit too, never the working tree."""
    root, _, stack = _repo(tmp_path)
    sha = _side(root)
    (root / "a.txt").write_text("a.txt in the live tree\n", encoding="utf-8")
    env = {stacksnap.REF_ENV: sha}
    files = _framed(_items(stack), root, env)[0].files
    files = present(files)
    That(_git(root, "cat-file", "-p", files[0].blob)).equals("a.txt side\n")


def test_a_mode_head_changed_is_not_undone_by_a_commit_with_the_same_bytes(
    tmp_path: Path,
) -> None:
    """W3619: main makes a.txt executable after the side commit parted; the bytes never moved."""
    root, _, stack = _repo(tmp_path)
    _git(root, "checkout", "-q", "-b", "side")
    _git(root, *IDENTITY, "commit", "-q", "--allow-empty", "-m", "side")
    source = stacksnap.Commit(root, _git(root, "rev-parse", "HEAD").strip())
    _git(root, "checkout", "-q", "main")
    _git(root, "update-index", "--chmod=+x", "a.txt")
    _git(root, *IDENTITY, "commit", "-q", "-m", "executable")
    said = stackfreeze.stale_refusal(source, stack, RUN)
    said = present(said)
    needed(said.startswith("W1: a.txt changed on HEAD since"))


def test_a_commit_sourced_stack_leaves_nothing_a_leader_could_join(tmp_path: Path) -> None:
    """W3619: no items copy for a commit source; a directory source still leaves one."""
    root, ledger, stack = _repo(tmp_path)
    source = stacksnap.Commit(root, _side(root))
    needed(stackfreeze.at_submit(source, stack, ledger, "k1", RUN))
    holds(not (ledger / "stack-k1.items.json").exists())
    needed(stackfreeze.at_submit(root, stack, ledger, "k2", RUN))
    needed((ledger / "stack-k2.items.json").exists())


def _entries(tmp_path: Path, *named: tuple[str, tuple[str, ...]]) -> Path:
    # A stack file with one entry per (waypoint, paths) pair, in order.
    doc: list[dict[str, object]] = [
        {"waypoint": waypoint, "subject": "s", "paths": list(paths)} for waypoint, paths in named
    ]
    stack = tmp_path / "entries.json"
    stack.write_text(json.dumps(doc), encoding="utf-8")
    return stack


def test_a_path_two_entries_name_is_refused_by_name_and_both_entries(tmp_path: Path) -> None:
    """W4145: the earlier entry would land the later one's bytes of it; the gate tests the tip."""
    stack = _entries(tmp_path, ("W1", ("a.py", "b.py")), ("W2", ("c.py", "b.py")))
    said = stackfreeze.shared_refusal(stack)
    said = present(said)
    needed(said.startswith("W2: b.py is already named by W1 (b.py)"))
    That(said.count("is already named")).equals(1)


def test_a_directory_and_a_file_under_it_in_two_entries_are_refused(tmp_path: Path) -> None:
    """W4145: a directory is every path under it, in either order, and a trailing slash is one."""
    for order in (("src/", "src/m.py"), ("src/m.py", "src")):
        stack = _entries(tmp_path, ("W1", (order[0],)), ("W2", (order[1],)))
        said = stackfreeze.shared_refusal(stack)
        said = present(said)
        needed(said.startswith(f"W2: {order[1]} is already named by W1 ({order[0]})"))


def test_entries_that_share_nothing_are_not_refused(tmp_path: Path) -> None:
    """The controls: disjoint paths, names that only start alike, a shared queue file, a repeat."""
    queue = ".claude/paths-forward.json"
    stack = _entries(
        tmp_path,
        ("W1", ("src/a.py", queue, "src/a.py")),
        ("W2", ("src/ab.py", queue)),
        ("W3", ("srcs/a.py", "src/a.pyc")),
    )
    That(stackfreeze.shared_refusal(stack)).is_same(None)
    stack.write_text("{not a stack", encoding="utf-8")
    That(stackfreeze.shared_refusal(stack)).is_same(None)
