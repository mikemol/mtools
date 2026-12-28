# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Freeze a stack at submit and carry it across the claim re-exec (W1447).

`stacksnap` freezes files; this is the part `mikemol-commit --stack` calls. At SUBMIT, before the
process queues for the lease, `at_submit` freezes every entry's files and writes them under the
repository's own ledger (`<git dir>/mtools/stack-<key>.snap`); the path rides the environment
through the re-exec. At RUN, `with_files` loads that file and puts the frozen files on the items,
so `stackland.build` places the submit-time bytes and never reads the working tree.

⚑ A MISSING OR UNUSABLE SNAPSHOT FALLS BACK TO FREEZING NOW, NEVER TO READING THE TREE LATE: a stack
that was not frozen at submit (an unlocked fallback, a ledger that could not be written, a snapshot
whose entry count no longer matches the stack file) is frozen when it runs. That is the old
behaviour's timing but still a frozen blob, and it is said where it matters by the caller.

⚑ THE SNAPSHOT FILE IS REMOVED WHEN THE RUN ENDS (`forget`): the blobs stay in git's object store,
unreachable, for `git gc` to take.

CONSUMED BY: `commit_kata.main` and `run_stack_mode`.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from mikemol.hooks import stacksnap
from mikemol.hooks.isolated import EnvRunner
from mikemol.hooks.stackrun import Item, items_of

SNAP_ENV = "MIKEMOL_STACK_SNAPSHOT"
SHORT = 12


@dataclass(frozen=True, slots=True)
class Chain:
    """A freeze ref that is one line of commits, one per entry: the merge base and the commits."""

    base: str
    commits: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class NotAChain:
    """A freeze ref git read fine that is not a chain of the stack's entries, and why."""

    why: str


@dataclass(frozen=True, slots=True)
class Unreadable:
    """A freeze ref git could not be asked about, and why: neither a chain nor known not to be."""

    why: str


@dataclass(frozen=True, slots=True)
class Refused:
    """A stack that cannot be frozen, with the lines that say why."""

    text: str


ChainReading = Chain | NotAChain | Unreadable
_NEEDS_CHAIN = "a shared path needs a freeze ref that is a chain of the entries"
_NO_COMMON_HISTORY = 1


def chain_of(source: stacksnap.Commit, count: int, run: EnvRunner) -> ChainReading:
    """Resolve a freeze ref into one reviewed commit per entry (W4145, github:W120).

    ⚑ A CHAIN GIVES EACH ENTRY ITS OWN BYTES. Commit `c_i` is entry `i`'s change on top of `c_i-1`,
    so `c_i`'s version of a path is that entry's diff applied onto the entries before it, with no
    merge to make. That holds only for ONE LINE of commits from the merge base with HEAD to the ref,
    as many as there are entries.

    ⚑ A GIT FAILURE IS NOT A SHAPE. A ref git read and found not to be a chain is `NotAChain`; a
    question git could not answer is `Unreadable`, which no caller may read as either answer.

    Returns:
        the `Chain`, `NotAChain` with the reason, or `Unreadable` with what git could not do.

    """
    done = run(["merge-base", "HEAD", source.sha], {}, source.root)
    base = done.stdout.strip()
    if done.returncode == _NO_COMMON_HISTORY and not base:
        return NotAChain(f"commit {source.sha[:SHORT]} shares no history with HEAD")
    if done.returncode != 0 or not base:
        return Unreadable(f"git could not find the merge base of HEAD and {source.sha[:SHORT]}")
    argv = ["rev-list", "--topo-order", "--reverse", "--parents", f"{base}..{source.sha}"]
    listed = run(argv, {}, source.root)
    if listed.returncode != 0:
        return Unreadable(
            f"git could not list the commits from {base[:SHORT]} to {source.sha[:SHORT]}"
        )
    rows = [line.split() for line in listed.stdout.splitlines() if line.strip()]
    before = [base, *(row[0] for row in rows)]
    if any(row[1:] != [before[place]] for place, row in enumerate(rows)):
        return NotAChain("it is not one line of commits from the merge base (a merge or a side)")
    if len(rows) != count:
        return NotAChain(f"it holds {len(rows)} commits above the merge base for {count} entries")
    return Chain(base, tuple(row[0] for row in rows))


def entry_sources(
    source: stacksnap.Source, items: Sequence[Item], run: EnvRunner
) -> list[stacksnap.Source] | Refused:
    """Name the source each entry is frozen from, or refuse the stack.

    ⚑ EVERY ANSWER BUT A CHAIN IS JUDGED BY WHAT THE STACK SHARES. A ref that is not a chain, and a
    directory, freeze every entry from the one source, which is right only when no two entries name
    one path; a shared path there is refused, saying why the source is no chain. A ref git could not
    be asked about is refused whatever the entries share, since it may be a chain.

    Returns:
        one source per entry (the chain's commits, oldest first, or the one source repeated), or
        the `Refused` lines.

    """
    shared = _shared_lines(items)
    if not isinstance(source, stacksnap.Commit):
        return (
            Refused(f"{shared}{_NEEDS_CHAIN}, not a directory\n")
            if shared
            else [source] * len(items)
        )
    reading = chain_of(source, len(items), run)
    if isinstance(reading, Chain):
        return [stacksnap.Commit(source.root, sha) for sha in reading.commits]
    if isinstance(reading, Unreadable):
        return Refused(
            f"--freeze-ref {source.sha[:SHORT]}: {reading.why}, so it cannot be frozen\n"
        )
    if shared:
        return Refused(f"{shared}{_NEEDS_CHAIN}, and {reading.why}\n")
    return [source] * len(items)


def at_submit(
    root: stacksnap.Source, stack_file: Path, ledger: Path | None, key: str, run: EnvRunner
) -> str:
    """Freeze the stack's files now and record them in the ledger.

    Returns:
        the snapshot file's path, or the empty string when the stack file or the ledger cannot be
        used (the run then freezes when it runs).

    """
    items = items_of(stack_file)
    if isinstance(items, str) or ledger is None:
        return ""
    sources = entry_sources(root, items, run)
    if isinstance(sources, Refused):
        return ""
    entries = [
        stacksnap.freeze(own, item.paths, run) for own, item in zip(sources, items, strict=True)
    ]
    path = ledger / f"stack-{key}.snap"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        stacksnap.dump(path, entries)
        # ⚑ W1669: a copy of the entries beside the snapshot, so a lease holder can build this
        # stack's commits from the ledger alone and join it to its own run.
        # ⚑ W3619: NOT FOR A COMMIT SOURCE. A joined follower lands on its leader's tip without
        # running `stale_refusal`, so it takes its own turn and is judged against the HEAD it
        # lands on.
        if not isinstance(root, stacksnap.Commit):
            path.with_suffix(".items.json").write_text(
                stack_file.read_text(encoding="utf-8"), encoding="utf-8"
            )
    except OSError:
        return ""
    return str(path)


def dropped_refusal(root: stacksnap.Source, stack_file: Path, run: EnvRunner) -> str | None:
    """Refuse a stack naming a path that would freeze to nothing in the freeze root (W3485).

    ⚑ SUCH A PATH USED TO LEAVE THE COMMIT WITH NO WORD SAID. A worktree already sitting on the
    commit that removed a file holds neither the file nor a HEAD entry for it, so the deletion was
    left out and the landed tree still held the file (nemik:W2813). A link and a misspelt path
    freeze to nothing the same way. Queue files are read at land time and are not judged here.

    Returns:
        the findings, one line per path, or None when every named path freezes to something.

    """
    items = items_of(stack_file)
    if isinstance(items, str):
        return None
    where = f"commit {root.sha}" if isinstance(root, stacksnap.Commit) else str(root)
    found = [
        f"{item.waypoint}: {path} would be left out of the commit: under {where} it freezes to"
        " nothing (no regular file to take, no tracked file at HEAD to delete, or a link,"
        " which is never taken)\n"
        for item in items
        for path in item.paths
        if path not in stacksnap.QUEUE_FILES and not stacksnap.freeze(root, [path], run)
    ]
    return "".join(found) or None


def _overlaps(path: str, other: str) -> bool:
    # Two stack paths name the same bytes: equal, or one is a directory holding the other.
    held, whole = sorted((path.rstrip("/"), other.rstrip("/")), key=len)
    return held == whole or whole.startswith(held + "/")


def _shared_lines(items: Sequence[Item]) -> str:
    # One line per path an earlier entry already names; the empty string when none overlap.
    return "".join(
        f"{item.waypoint}: {path} is already named by {earlier.waypoint} ({other}); the commit of"
        f" {earlier.waypoint} would land {item.waypoint}'s bytes of it, so name it in one entry\n"
        for place, item in enumerate(items)
        for earlier in items[:place]
        for path in item.paths
        for other in earlier.paths
        if path not in stacksnap.QUEUE_FILES and _overlaps(path, other)
    )


def shared_refusal(stack_file: Path) -> str | None:
    """Refuse a stack in which two entries name the same path (W4145, github:W120).

    ⚑ EVERY ENTRY IS FROZEN FROM THE ONE FREEZE ROOT, so a path two entries list freezes to that
    root's bytes in BOTH: the earlier entry's commit lands the later entry's version, not the one
    reviewed for it, and the gate passes anyway because it tests the tip. Until each entry is
    frozen from its own reviewed ref, the only honest stack gives each path to one entry. A
    directory counts as every path under it; queue files are read at land time and are shared by
    design.

    Returns:
        one line per path an earlier entry already names, or None when no two entries overlap.

    """
    items = items_of(stack_file)
    if isinstance(items, str):
        return None
    return _shared_lines(items) or None


def stale_refusal(source: stacksnap.Source, stack_file: Path, run: EnvRunner) -> str | None:
    """Refuse a commit source that would undo what HEAD changed since the two parted (W3619).

    ⚑ A COMMIT BUILT ON AN OLDER BASE HOLDS OLDER BYTES, and freezing whole files from it would
    take back every change HEAD landed to them since, with no conflict and no word said.

    Returns:
        the findings, one line per file, or None for a directory source or when no named file
        both changed on HEAD since the merge base and differs in the commit.

    """
    items = items_of(stack_file)
    if not isinstance(source, stacksnap.Commit) or isinstance(items, str):
        return None
    done = run(["merge-base", "HEAD", source.sha], {}, source.root)
    base = done.stdout.strip()
    if done.returncode != 0 or not base:
        return f"--freeze-ref: commit {source.sha} shares no history with HEAD\n"
    found: list[str] = []
    # ⚑ W4145: EACH ENTRY IS JUDGED AGAINST THE COMMIT IT IS FROZEN FROM, its own chain commit when
    # the ref is a chain, so the verdict is about the bytes that entry will land.
    sources = entry_sources(source, items, run)
    if isinstance(sources, Refused):
        return sources.text
    for item, own in zip(items, sources, strict=True):
        ours = stacksnap.freeze(stacksnap.Commit(source.root, "HEAD"), item.paths, run)
        mine = {f.path: f for f in stacksnap.freeze(own, item.paths, run)}
        was = stacksnap.freeze(stacksnap.Commit(source.root, base), item.paths, run)
        head, old = {f.path: f for f in ours}, {f.path: f for f in was}
        sha = own.sha if isinstance(own, stacksnap.Commit) else source.sha
        found.extend(
            f"{item.waypoint}: {path} changed on HEAD since {base[:12]}, and commit "
            f"{sha[:12]} would undo that; rebase the ref onto HEAD\n"
            for path in mine
            if _held(head, path) not in {_held(old, path), _held(mine, path)}
        )
    return "".join(found) or None


def undeclared_refusal(source: stacksnap.Source, stack_file: Path, run: EnvRunner) -> str | None:
    """Refuse a chain whose commit changes a path its entry does not name (W4145).

    ⚑ AN UNNAMED CHANGE LANDS IN NO ENTRY'S COMMIT, so the landed tree would differ from the
    reviewed one. Each entry's own diff is its chain commit against the one before it (the merge
    base for the first); a path under a named directory is named, and a queue file is read at land
    time and is not judged.

    ⚑ A DIFF GIT COULD NOT READ IS NOT AN EMPTY ONE: the entry and the commit are named as unjudged.

    Returns:
        one line per unnamed or unreadable change, or None for a source that is not a chain of the
        stack's entries or when every changed path is named.

    """
    items = items_of(stack_file)
    if isinstance(items, str) or not isinstance(source, stacksnap.Commit):
        return None
    chain = chain_of(source, len(items), run)
    if not isinstance(chain, Chain):
        return None
    found: list[str] = []
    for item, parent, sha in zip(items, [chain.base, *chain.commits], chain.commits, strict=False):
        argv = ["diff-tree", "-r", "-z", "--name-only", "--no-renames", parent, sha]
        done = run(argv, {}, source.root)
        if done.returncode != 0:
            found.append(
                f"{item.waypoint}: git could not read the change of its reviewed commit "
                f"{sha[:SHORT]}, so the entry cannot be judged\n"
            )
            continue
        changed = [p for p in done.stdout.split("\0") if p]
        found.extend(
            f"{item.waypoint}: {path} changes in its reviewed commit {sha[:12]} but the entry does"
            " not name it, so it would land in no commit of the stack\n"
            for path in changed
            if path not in stacksnap.QUEUE_FILES
            and not any(_overlaps(path, named) for named in item.paths)
        )
    return "".join(found) or None


def freeze_refusal(source: stacksnap.Source, stack_file: Path, run: EnvRunner) -> str | None:
    """Refuse a stack whose entries would not land the bytes reviewed for each (W4145).

    ⚑ TWO ENTRIES MAY SHARE A PATH ONLY ON AN ALIGNED CHAIN, where each is frozen from its own
    commit. On any other source a shared path is refused and the line says why the ref is not a
    chain, so the stack is re-cut as one; entries that share nothing go through from any source,
    and a ref git could not be asked about is refused (`entry_sources`). On a chain, a path changed
    but not named is refused (`undeclared_refusal`).

    Returns:
        the findings, or None when the stack may be frozen.

    """
    items = items_of(stack_file)
    if isinstance(items, str):
        return None
    sources = entry_sources(source, items, run)
    if isinstance(sources, Refused):
        return sources.text
    return undeclared_refusal(source, stack_file, run)


def _held(files: Mapping[str, stacksnap.Frozen], path: str) -> tuple[str, str]:
    # The mode and blob a tree holds at `path` (a chmod is a change too), or the deletion mark.
    found = files.get(path)
    if found is None or not found.blob:
        return ("", stacksnap.DELETION)
    return (found.mode, found.blob)


def at_submit_paths(
    root: Path, paths: Sequence[str], ledger: Path | None, key: str, run: EnvRunner
) -> str:
    """Freeze a plain commit's files now and record them as a one-entry snapshot (W2120).

    Returns:
        the snapshot file's path, or the empty string when there is no ledger or it cannot be
        written (the commit then reads the tree when it runs, as it always did).

    """
    if ledger is None:
        return ""
    path = ledger / f"stack-{key}.snap"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        stacksnap.dump(path, [stacksnap.freeze(root, paths, run)])
    except OSError:
        return ""
    return str(path)


def plain_plan(env: Mapping[str, str]) -> list[list[str]]:
    """Plan the `update-index` calls that place a plain commit's submit-time files.

    Returns:
        the calls, or none when no snapshot was named, it is unreadable, or it is not one entry.

    """
    named = env.get(SNAP_ENV, "")
    loaded = stacksnap.load(Path(named)) if named else None
    return stacksnap.apply_argv(loaded[0]) if loaded is not None and len(loaded) == 1 else []


def with_files(
    items: list[Item], root: Path, env: Mapping[str, str], run: EnvRunner
) -> list[Item] | Refused:
    """Put frozen files on the items: the submit-time snapshot if usable, else frozen now.

    ⚑ FROZEN NOW IS FROZEN BY THE SAME RULE AS AT SUBMIT: a stack that shares a path and whose ref
    cannot be read as a chain is refused here, never frozen from the tip with nothing said.

    Returns:
        the items, each carrying `files`, or the `Refused` lines.

    """
    named = env.get(SNAP_ENV, "")
    loaded = stacksnap.load(Path(named)) if named else None
    if loaded is None or len(loaded) != len(items):
        sources = entry_sources(stacksnap.source_of(root, env), items, run)
        if isinstance(sources, Refused):
            return sources
        loaded = [
            stacksnap.freeze(own, item.paths, run) for own, item in zip(sources, items, strict=True)
        ]
    return [replace(item, files=tuple(files)) for item, files in zip(items, loaded, strict=True)]


def forget(env: Mapping[str, str]) -> None:
    """Remove the snapshot file this run was given, if any; a vanished file is not an error."""
    named = env.get(SNAP_ENV, "")
    if named:
        Path(named).unlink(missing_ok=True)
        Path(named).with_suffix(".items.json").unlink(missing_ok=True)
