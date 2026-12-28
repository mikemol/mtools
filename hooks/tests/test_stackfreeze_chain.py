# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""A stack frozen from a chain lands, per entry, the bytes reviewed for that entry (W4145).

⚑ REAL GIT, A REAL CHAIN, THE LANDED COMMITS BUILT BY `stackland.build`. Two entries both edit
`shared.txt`; the chain's `c_1` holds its first version and `c_2` its second. The witness is the
per-entry comparison: for every entry, the landed commit holds on each path the entry names the
blob its own chain commit holds, and the tip's landed tree is the chain tip's tree. The controls are
what must keep working or keep being refused: a ref that is not an aligned chain with a shared path,
entries that share nothing on any source, a changed path no entry names, and a queue file.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

from mikemol.expect import Having, That, instance, needed, present

from mikemol.hooks import (
    commit_counts,
    commit_kata,
    scratch,
    stackahead,
    stackfreeze,
    stackland,
    stackrun,
    stacksnap,
)
from mikemol.hooks.runproc import Result

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from mikemol.hooks.isolated import Done, EnvRunner

RUN = commit_kata.run_git_in
GIT_FAILED = 128
IDENTITY = ["-c", "user.email=t@e.invalid", "-c", "user.name=t"]
QUEUE = ".claude/paths-forward.json"


def _failing(command: str) -> EnvRunner:
    # The real runner, except that the git command named fails as git does when it cannot run.
    def run(argv: Sequence[str], env: Mapping[str, str], cwd: Path) -> Done:
        if argv[0] == command:
            return Result(GIT_FAILED, "", "fatal: could not run")
        return RUN(argv, env, cwd)

    return run


def _git(root: Path, *args: str) -> str:
    code, out = scratch.git_out(["git", "-C", str(root), *args])
    That(code).equals(0, out)
    return out.strip()


def _write(root: Path, name: str, text: str) -> None:
    (root / name).parent.mkdir(parents=True, exist_ok=True)
    (root / name).write_text(text, encoding="utf-8")


def _commit(root: Path, subject: str) -> str:
    _git(root, "add", "-A")
    _git(root, *IDENTITY, "commit", "-q", "-m", subject)
    return _git(root, "rev-parse", "HEAD")


def _chain(tmp_path: Path) -> tuple[Path, list[str]]:
    # A repository whose main holds the base, and the commits c_1 (a.txt and shared.txt) and c_2
    # (b.txt and shared.txt again) on a branch; the checkout is back on main afterwards.
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    # ⚑ THE IDENTITY IS THE REPOSITORY'S OWN: a merge, and stackland.build's commits, take none from
    # a -c flag, and the gate's sandbox has no global one (the unmutated control failed without it).
    _git(root, "config", "user.email", "t@e.invalid")
    _git(root, "config", "user.name", "t")
    for name in ("a.txt", "b.txt", "shared.txt", "other.txt"):
        _write(root, name, f"{name} v0\n")
    _commit(root, "base")
    _git(root, "checkout", "-q", "-b", "chain")
    _write(root, "a.txt", "a.txt v1\n")
    _write(root, "shared.txt", "shared.txt v1\n")
    first = _commit(root, "W1")
    _write(root, "b.txt", "b.txt v1\n")
    _write(root, "shared.txt", "shared.txt v2\n")
    second = _commit(root, "W2")
    _git(root, "checkout", "-q", "main")
    return root, [first, second]


def _stack(tmp_path: Path, *entries: tuple[str, list[str]]) -> Path:
    stack = tmp_path / "stack.json"
    doc = [{"waypoint": w, "subject": f"{w}: s", "paths": paths} for w, paths in entries]
    stack.write_text(json.dumps(doc), encoding="utf-8")
    return stack


def _sharing(tmp_path: Path) -> Path:
    return _stack(tmp_path, ("W1", ["a.txt", "shared.txt"]), ("W2", ["b.txt", "shared.txt"]))


def _from(root: Path, sha: str) -> stacksnap.Commit:
    return stacksnap.Commit(root, sha)


def test_a_chain_is_resolved_oldest_first_one_commit_per_entry(tmp_path: Path) -> None:
    """The commits above the merge base, oldest first, when they number the entries."""
    root, commits = _chain(tmp_path)
    found = stackfreeze.chain_of(_from(root, commits[1]), 2, RUN)
    That(found).equals(stackfreeze.Chain(_git(root, "rev-parse", "main"), tuple(commits)))


def test_a_ref_that_is_not_a_chain_of_the_entries_is_refused_with_its_reason(
    tmp_path: Path,
) -> None:
    """Too many commits for the entries, a merge commit and a side branch each say why."""
    root, commits = _chain(tmp_path)
    tip = _from(root, commits[1])
    too_few = stackfreeze.chain_of(tip, 3, RUN)
    too_few = instance(too_few, stackfreeze.NotAChain)
    Having(too_few.why).contains("2 commits")
    Having(too_few.why).contains("3 entries")
    _git(root, "checkout", "-q", "-b", "side", "main")
    _write(root, "other.txt", "other.txt v1\n")
    side = _commit(root, "side")
    _git(root, "merge", "-q", "--no-ff", "-m", "merge", commits[1])
    merged = _git(root, "rev-parse", "HEAD")
    _git(root, "checkout", "-q", "main")
    for ref in (merged, side):
        found = stackfreeze.chain_of(_from(root, ref), 2, RUN)
        found = instance(found, stackfreeze.NotAChain)
        needed("not one line of commits" in found.why or "commits above" in found.why)
    merge_only = stackfreeze.chain_of(_from(root, merged), 3, RUN)
    merge_only = instance(merge_only, stackfreeze.NotAChain)
    Having(merge_only.why).contains("not one line of commits")


def test_a_git_failure_is_unreadable_and_no_shared_history_is_only_not_a_chain(
    tmp_path: Path,
) -> None:
    """Git failing to answer is unknown, never a shape; a root commit of its own is a shape."""
    root, commits = _chain(tmp_path)
    tip = _from(root, commits[1])
    for command in ("merge-base", "rev-list"):
        failed = stackfreeze.chain_of(tip, 2, _failing(command))
        failed = instance(failed, stackfreeze.Unreadable)
        Having(failed.why).contains("could not")
    _git(root, "checkout", "-q", "--orphan", "lone")
    _git(root, "rm", "-rq", "--cached", ".")
    _write(root, "lone.txt", "lone\n")
    lone = _commit(root, "lone")
    _git(root, "checkout", "-q", "-f", "main")
    alone = stackfreeze.chain_of(_from(root, lone), 1, RUN)
    alone = instance(alone, stackfreeze.NotAChain)
    Having(alone.why).contains("shares no history")


def test_each_entry_is_frozen_from_its_own_commit_not_the_tip(tmp_path: Path) -> None:
    """The defect: both entries froze shared.txt from the tip; now W1's is v1 and W2's is v2."""
    root, commits = _chain(tmp_path)
    stack = _sharing(tmp_path)
    snap = stackfreeze.at_submit(_from(root, commits[1]), stack, root / ".git" / "mtools", "k", RUN)
    loaded = stacksnap.load(Path(snap))
    loaded = present(loaded)
    texts = [
        {f.path: _git(root, "cat-file", "-p", f.blob) for f in entry if f.blob} for entry in loaded
    ]
    That(texts[0]["shared.txt"]).equals("shared.txt v1")
    That(texts[1]["shared.txt"]).equals("shared.txt v2")
    That(texts[0]["a.txt"]).equals("a.txt v1")
    Having(texts[0]).lacks("b.txt")


def test_the_landed_commit_of_each_entry_holds_the_blobs_of_its_own_chain_commit(
    tmp_path: Path,
) -> None:
    """THE PER-ENTRY COMPARISON: L_i:path is c_i:path on every named path, and the tip's tree."""
    root, commits = _chain(tmp_path)
    stack = _sharing(tmp_path)
    items = _items(stack)
    source = _from(root, commits[1])
    framed = stackfreeze.with_files(items, root, {stacksnap.REF_ENV: source.sha}, RUN)
    with_files: list[stackrun.Item] = instance(framed, list)
    entries = [
        stackland.Entry(f"{item.waypoint}: s\n", item.paths, item.files) for item in with_files
    ]
    built = stackland.build(root, entries, RUN, _git(root, "rev-parse", "HEAD"))
    That(built.failed).is_same(None)
    That(len(built.commits)).equals(len(commits))
    for landed, chain, item in zip(built.commits, commits, with_files, strict=True):
        for path in item.paths:
            That(_git(root, "rev-parse", f"{landed}:{path}")).equals(
                _git(root, "rev-parse", f"{chain}:{path}")
            )
    That(_git(root, "rev-parse", f"{built.commits[-1]}^{{tree}}")).equals(
        _git(root, "rev-parse", f"{commits[-1]}^{{tree}}")
    )


def test_a_shared_path_is_allowed_on_a_chain_and_refused_on_any_other_source(
    tmp_path: Path,
) -> None:
    """A chain freezes each entry from its own commit; a longer ref or a directory cannot."""
    root, commits = _chain(tmp_path)
    stack = _sharing(tmp_path)
    That(stackfreeze.freeze_refusal(_from(root, commits[1]), stack, RUN)).is_same(None)
    _git(root, "checkout", "-q", "chain")
    _write(root, "other.txt", "other.txt v1\n")
    longer = _commit(root, "W3")
    _git(root, "checkout", "-q", "main")
    refused = stackfreeze.freeze_refusal(_from(root, longer), stack, RUN)
    refused = present(refused)
    Having(refused).contains("shared.txt is already named by W1")
    Having(refused).contains("3 commits")
    in_a_directory = stackfreeze.freeze_refusal(root, stack, RUN)
    in_a_directory = present(in_a_directory)
    Having(in_a_directory).contains("directory")


def test_entries_that_share_nothing_pass_from_any_source(tmp_path: Path) -> None:
    """The control: disjoint entries need no chain, on a directory or on a ref of any shape."""
    root, commits = _chain(tmp_path)
    disjoint = _stack(tmp_path, ("W1", ["a.txt"]), ("W2", ["b.txt"]))
    That(stackfreeze.freeze_refusal(root, disjoint, RUN)).is_same(None)
    That(stackfreeze.freeze_refusal(_from(root, commits[0]), disjoint, RUN)).is_same(None)


def test_a_chain_commit_that_changes_a_path_its_entry_does_not_name_is_refused(
    tmp_path: Path,
) -> None:
    """It would land in no commit; the line names the entry, the path and the commit."""
    root, commits = _chain(tmp_path)
    _git(root, "checkout", "-q", "chain")
    _write(root, "other.txt", "other.txt v1\n")
    _git(root, "add", "-A")
    _git(root, *IDENTITY, "commit", "-q", "--amend", "--no-edit")
    amended = _git(root, "rev-parse", "HEAD")
    _git(root, "checkout", "-q", "main")
    refused = stackfreeze.freeze_refusal(_from(root, amended), _sharing(tmp_path), RUN)
    refused = present(refused)
    Having(refused).contains("W2: other.txt changes in its reviewed commit")
    Having(refused).lacks("W1:")
    Having(refused).lacks(commits[0])


def test_a_queue_file_and_a_path_under_a_named_directory_are_not_unnamed(tmp_path: Path) -> None:
    """The controls: the queue is read at land time, and a directory names what is under it."""
    root, _ = _chain(tmp_path)
    _git(root, "checkout", "-q", "-b", "queued", "main")
    _write(root, "dir/x.txt", "x\n")
    _write(root, QUEUE, "{}\n")
    first = _commit(root, "W1")
    _git(root, "checkout", "-q", "main")
    stack = _stack(tmp_path, ("W1", ["dir"]))
    That(stackfreeze.freeze_refusal(_from(root, first), stack, RUN)).is_same(None)


def test_a_stack_is_judged_against_main_per_entry_commit(tmp_path: Path) -> None:
    """Main moved a named path: refused naming the entry whose own bytes differ, not the other."""
    root, commits = _chain(tmp_path)
    _write(root, "shared.txt", "shared.txt v1\n")
    _commit(root, "main now holds W1's version")
    refused = stackfreeze.stale_refusal(_from(root, commits[1]), _sharing(tmp_path), RUN)
    refused = present(refused)
    Having(refused).contains("W2: shared.txt changed on HEAD")
    Having(refused).lacks("W1:")
    _write(root, "other.txt", "other.txt v1\n")
    _commit(root, "main moved something no entry names")
    again = stackfreeze.stale_refusal(_from(root, commits[1]), _sharing(tmp_path), RUN)
    again = present(again)
    Having(again).lacks("other.txt")


def test_a_stack_whose_ref_git_cannot_read_is_refused_by_the_staleness_check_too(
    tmp_path: Path,
) -> None:
    """The merge base is found, the commits cannot be listed: the refusal's own text comes back."""
    root, commits = _chain(tmp_path)
    refused = stackfreeze.stale_refusal(
        _from(root, commits[1]), _sharing(tmp_path), _failing("rev-list")
    )
    refused = present(refused)
    Having(refused).contains("cannot be frozen")
    Having(refused).contains("could not list")


def test_sources_are_the_chain_commits_or_the_one_source_repeated(tmp_path: Path) -> None:
    """A chain gives each entry a commit; a directory or a mismatched ref gives the same source."""
    root, commits = _chain(tmp_path)
    tip = _from(root, commits[1])
    sharing = _items(_sharing(tmp_path))
    three = _items(_stack(tmp_path, ("W1", ["a.txt"]), ("W2", ["b.txt"]), ("W3", ["other.txt"])))
    That(stackfreeze.entry_sources(tip, sharing, RUN)).equals([_from(root, c) for c in commits])
    That(stackfreeze.entry_sources(tip, three, RUN)).equals([tip, tip, tip])
    That(stackfreeze.entry_sources(root, three, RUN)).equals([root, root, root])
    instance(stackfreeze.entry_sources(root, sharing, RUN), stackfreeze.Refused)


def _items(stack: Path) -> list[stackrun.Item]:
    return instance(stackrun.items_of(stack), list)


def test_a_run_that_cannot_ask_git_refuses_whatever_the_stack_shares(tmp_path: Path) -> None:
    """The fail-open path: no snapshot, rev-list failing, a shared path froze from the tip, unsaid.

    Now it is refused naming why, and so is a stack that shares nothing, since an unreadable ref
    may be a chain. The controls are a ref git read as not a chain: disjoint entries fall back to
    the tip, a shared path is refused with the chain reason.
    """
    root, commits = _chain(tmp_path)
    env = {stacksnap.REF_ENV: commits[1]}
    # ⚑ THE ITEMS ARE READ AT ONCE: `_stack` always writes the one stack.json, so a path kept
    # for later names whichever stack was written last, and the disjoint arm was the sharing one.
    disjoint = _items(_stack(tmp_path, ("W1", ["a.txt"]), ("W2", ["b.txt"])))
    sharing = _items(_sharing(tmp_path))
    for items in (sharing, disjoint):
        framed = stackfreeze.with_files(items, root, env, _failing("rev-list"))
        framed = instance(framed, stackfreeze.Refused)
        Having(framed.text).contains("could not list")
    instance(stackfreeze.with_files(disjoint, root, env, RUN), list)
    short = _stack(tmp_path, ("W1", ["a.txt", "shared.txt"]))
    instance(stackfreeze.with_files(_items(short), root, env, RUN), list)
    refused = stackfreeze.with_files(_items(_sharing(tmp_path)), root, {}, RUN)
    refused = instance(refused, stackfreeze.Refused)
    Having(refused.text).contains("not a directory")


def test_a_chain_commit_whose_diff_git_cannot_read_is_refused_not_read_as_empty(
    tmp_path: Path,
) -> None:
    """A failed diff-tree names no paths, which must not read as every changed path being named."""
    root, commits = _chain(tmp_path)
    refused = stackfreeze.freeze_refusal(
        _from(root, commits[1]), _sharing(tmp_path), _failing("diff-tree")
    )
    refused = present(refused)
    Having(refused).contains(
        f"W1: git could not read the change of its reviewed commit {commits[0][:12]}"
    )
    Having(refused).contains(
        f"W2: git could not read the change of its reviewed commit {commits[1][:12]}"
    )


def test_a_shared_path_is_matched_by_the_last_entrys_blob_against_the_stack_ahead(
    tmp_path: Path,
) -> None:
    """`unbuilt_on` keeps the tip's blob for a path two entries share: unchanged (W4145)."""
    ahead = tmp_path / "stack-1000.snap"
    mine = tmp_path / "stack-2000.snap"
    mode = "100644"
    frozen = stacksnap.Frozen
    stacksnap.dump(ahead, [[frozen("shared.txt", mode, "tip")]])
    stacksnap.dump(mine, [[frozen("shared.txt", mode, "mid")], [frozen("shared.txt", mode, "tip")]])
    commit_counts.transition(tmp_path / "commit.counts", "1000", commit_counts.QUEUED)
    That(stackahead.unbuilt_on(str(mine))).equals([])
    stacksnap.dump(mine, [[frozen("shared.txt", mode, "tip")], [frozen("shared.txt", mode, "mid")]])
    That(stackahead.unbuilt_on(str(mine))).equals(["shared.txt"])
