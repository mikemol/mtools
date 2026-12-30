# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Commit one host mark into the repository it is addressed to, and touch nothing else (W4384).

⚑⚑ A MARK IS COMMITTED, NOT SENT, AND IT LIVES IN THE ADDRESSED REPOSITORY (host ruling
2026-12-25, github:W454). There is no host repository to hold every repo's marks: the root the
repositories sit under is not one. The record is a file, `record.json`, in a one-entry tree, in a
commit on `refs/host/marks` in the object store of the repository the record names (`repo`,
located under the root by directory name), whose parent is the ref's tip: the ref is a history,
newest first, and no record overwrites another. `refs/host/marks` is outside `refs/heads` and
`refs/tags`, and autopush pushes named branches only, so no push form sends it. A reader of the ref
(W4386) and the watchdog's witness (W4387) read what this wrote and need no message.

⚑ THE WRITER'S EFFECT IS OBJECTS AND ONE REF IN THE ADDRESSED REPOSITORY. It never writes a work
tree, the index, a branch or the queue: it builds the commit with `hash-object`, `mktree` and
`commit-tree`, and moves the one ref with `update-ref`. A name that is no repository creates
nothing, because it never runs `git init`, and a directory below a repository's top is refused
rather than resolved to the repository above it.

⚑ HONEST LIMIT: THE MARKS ARE A RECORD AND A WAKE SIGNAL, NOT AN ENFORCEMENT BOUNDARY. The writer
and the addressed repository's own sessions share one uid, so a session could write its own marks
ref, as it could have written a host repository's. What binds is the lease's check of base, entries
and shas at submit (W4388), not who could write the ref.

⚑ THE REF MOVES BY COMPARE-AND-SWAP: `update-ref` is given the tip this read (or, for a ref that
does not exist yet, that it must not exist), so a racing writer's mark is never overwritten; the
loser is told, and the caller writes again.

⚑ THE COMMITTER IS THE MARKS IDENTITY, GIVEN ON THE COMMAND, so the host's own git config, and any
address in it, is never written into a ref other sessions read. The child's environment has every
`GIT_*` variable removed: a hook that runs this carries `GIT_DIR` and `GIT_INDEX_FILE`, which would
send the write to the repository that hook is running in.

⚑ THE ANSWER IS `Written` OR `NotWritten`, and a `NotWritten` names the git step and its own line.

CONSUMED BY: the writer command (W4400), the guard readings a word takes (W4385), the reader
(W4386).
"""

import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from mikemol.procrun.proc import Completed, capture

from mikemol.marks.records import (
    REVIEW,
    REVIEWED,
    RULING,
    WORD,
    Record,
    Review,
    Reviewed,
    Ruling,
    Word,
    render,
)

REF = "refs/host/marks"
FILE = "record.json"
IDENTITY = ("-c", "user.name=mikemol-marks", "-c", "user.email=marks@invalid")
ENTRY_MODE = "100644"

type Run = Callable[[Sequence[str], str], Completed]
"""One git child: its argv and the text for its standard input, answered whole."""


@dataclass(frozen=True)
class Written:
    """The record is committed.

    Attributes:
        ref: the marks ref that moved.
        commit: the commit the ref now names, in full.

    """

    ref: str
    commit: str


@dataclass(frozen=True)
class NotWritten:
    """The record is not committed, and the ref is as it was.

    Attributes:
        why: the step that stopped it and git's own line.

    """

    why: str


@dataclass(frozen=True)
class _Top:
    # The argv prefix of a host that is a repository's own top, which every later step starts from.
    git: tuple[str, ...]


@dataclass(frozen=True)
class _Tip:
    sha: str


@dataclass(frozen=True)
class _Fresh:
    pass


def default_run(argv: Sequence[str], input_text: str) -> Completed:
    """Run one git child with every `GIT_*` variable of the caller removed.

    Returns:
        the finished child.

    """
    environment = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    return capture(argv, env=environment, input_text=input_text)


def _subject(record: Record) -> str:
    match record:
        case Review():
            return f"{REVIEW} {record.repo} {record.card}"
        case Reviewed():
            return f"{REVIEWED} {record.review.repo} {record.review.card}"
        case Word():
            return f"{WORD} {record.repo} {record.card}"
        case Ruling():
            return f"{RULING} {record.repo} {record.card}"


def _refused(step: str, done: Completed) -> NotWritten:
    lines = [line for line in done.stderr.splitlines() if line.strip()]
    said = lines[-1] if lines else f"exit {done.returncode} with no output"
    return NotWritten(f"{step} failed: {said}")


def _step(run: Run, argv: Sequence[str], step: str, input_text: str) -> str | NotWritten:
    done = run(argv, input_text)
    return done.stdout.strip() if done.returncode == 0 else _refused(step, done)


def _top(run: Run, host: Path) -> _Top | NotWritten:
    # The host must be a repository's own top: a directory below it would resolve upward and write
    # to the repository above, and a directory that is no repository must create nothing.
    git = ("git", "-C", str(host))
    found = run([*git, "rev-parse", "--absolute-git-dir"], "")
    if found.returncode != 0:
        return NotWritten(f"{host} is not a git repository")
    here = Path(found.stdout.strip()).resolve()
    if here not in {(host / ".git").resolve(), host.resolve()}:
        return NotWritten(f"{host} is not the top of its git repository")
    return _Top(git)


def _tip(run: Run, git: Sequence[str], ref: str) -> _Tip | _Fresh | NotWritten:
    done = run([*git, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"], "")
    if done.returncode == 0:
        return _Tip(done.stdout.strip())
    return _Fresh() if not done.stderr.strip() else _refused("rev-parse", done)


def _commit(run: Run, git: Sequence[str], record: Record, tip: _Tip | _Fresh) -> str | NotWritten:
    # The record as a blob, a one-entry tree and a commit on the tip; objects only, no ref moves.
    blob = _step(run, [*git, "hash-object", "-w", "--stdin"], "hash-object", render(record))
    if isinstance(blob, NotWritten):
        return blob
    tree = _step(run, [*git, "mktree"], "mktree", f"{ENTRY_MODE} blob {blob}\t{FILE}\n")
    if isinstance(tree, NotWritten):
        return tree
    parents = ["-p", tip.sha] if isinstance(tip, _Tip) else []
    argv = [*git, *IDENTITY, "commit-tree", tree, *parents, "-m", _subject(record)]
    return _step(run, argv, "commit-tree", "")


def write(root: Path, record: Record, run: Run = default_run) -> Written | NotWritten:
    """Commit one record to the marks ref of the repository it names, under `root`.

    Returns:
        `Written` with the ref and the new commit, or `NotWritten` naming the step that stopped
        it; the ref is unchanged then.

    """
    top = _top(run, root / record.repo)
    if isinstance(top, NotWritten):
        return top
    git = top.git
    tip = _tip(run, git, REF)
    if isinstance(tip, NotWritten):
        return tip
    commit = _commit(run, git, record, tip)
    if isinstance(commit, NotWritten):
        return commit
    expected = tip.sha if isinstance(tip, _Tip) else "0" * len(commit)
    moved = _step(run, [*git, "update-ref", REF, commit, expected], f"update-ref {REF}", "")
    return moved if isinstance(moved, NotWritten) else Written(REF, commit)
