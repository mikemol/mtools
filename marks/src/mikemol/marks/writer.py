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

⚑ A RECORD IS WRITTEN ONLY IF THE READER WOULD READ IT BACK AS ITSELF (host review of W4571).
`write` parses the text it is about to commit with the record's own parser and compares the result
with the record, before it runs any git step. A text field that breaks the format (a newline in a
free-text field or in a guard reading, a short sha, a backtick) is a `NotWritten` naming the field,
because a mark the reader cannot parse is an unparsed mark newer than any word, which refuses every
later lease check until someone repairs the ref. This is one schema for every record kind and every
caller, so no command re-checks its own draft.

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
    RUN,
    WORD,
    Record,
    Refused,
    Review,
    Reviewed,
    Ruling,
    RunMark,
    Word,
    parse,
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
class Top:
    """A directory that is a repository's own top.

    Attributes:
        git: the argv prefix every later git step starts from.

    """

    git: tuple[str, ...]


@dataclass(frozen=True)
class Tip:
    """A marks ref that exists.

    Attributes:
        sha: the commit the ref names, in full.

    """

    sha: str


@dataclass(frozen=True)
class Fresh:
    """A marks ref that does not exist yet."""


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
        case RunMark():
            return f"{RUN} {record.repo} {record.run} {record.status}"


def refused(step: str, done: Completed) -> NotWritten:
    """Name the step that failed and the last line git said.

    Returns:
        the refusal, its reason naming the step and git's own line.

    """
    lines = [line for line in done.stderr.splitlines() if line.strip()]
    said = lines[-1] if lines else f"exit {done.returncode} with no output"
    return NotWritten(f"{step} failed: {said}")


def _step(run: Run, argv: Sequence[str], step: str, input_text: str) -> str | NotWritten:
    done = run(argv, input_text)
    return done.stdout.strip() if done.returncode == 0 else refused(step, done)


def top_of(run: Run, where: Path) -> Top | NotWritten:
    """Check a directory is a repository's own top.

    A directory below it would resolve upward and be written to the repository above, and a
    directory that is no repository must create nothing.

    Returns:
        the top, or a refusal naming the directory.

    """
    git = ("git", "-C", str(where))
    found = run([*git, "rev-parse", "--absolute-git-dir"], "")
    if found.returncode != 0:
        return NotWritten(f"{where} is not a git repository")
    here = Path(found.stdout.strip()).resolve()
    if here not in {(where / ".git").resolve(), where.resolve()}:
        return NotWritten(f"{where} is not the top of its git repository")
    return Top(git)


def tip_of(run: Run, git: Sequence[str], ref: str) -> Tip | Fresh | NotWritten:
    """Read the commit a marks ref names.

    An error reading it is not an absent ref: `--quiet` makes a missing ref exit non-zero with
    nothing on standard error, and anything said there is a failure.

    Returns:
        the tip, `Fresh` when the ref does not exist, or a refusal naming git's line.

    """
    done = run([*git, "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"], "")
    if done.returncode == 0:
        return Tip(done.stdout.strip())
    return Fresh() if not done.stderr.strip() else refused("rev-parse", done)


def _commit(run: Run, git: Sequence[str], record: Record, tip: Tip | Fresh) -> str | NotWritten:
    # The record as a blob, a one-entry tree and a commit on the tip; objects only, no ref moves.
    blob = _step(run, [*git, "hash-object", "-w", "--stdin"], "hash-object", render(record))
    if isinstance(blob, NotWritten):
        return blob
    tree = _step(run, [*git, "mktree"], "mktree", f"{ENTRY_MODE} blob {blob}\t{FILE}\n")
    if isinstance(tree, NotWritten):
        return tree
    parents = ["-p", tip.sha] if isinstance(tip, Tip) else []
    argv = [*git, *IDENTITY, "commit-tree", tree, *parents, "-m", _subject(record)]
    return _step(run, argv, "commit-tree", "")


@dataclass(frozen=True)
class Readable:
    """The record reads back as itself."""


def _readback(record: Record) -> Readable | NotWritten:
    # The text that would be committed, read by the one parser; a refusal names the field, and a
    # record that parses to something else is a refusal too, never a quiet change on the way in.
    parsed = parse(render(record))
    if isinstance(parsed, Refused):
        return NotWritten(f"the record would not read back: {parsed.why}")
    if parsed != record:
        return NotWritten("the record would read back as another record")
    return Readable()


def write(root: Path, record: Record, run: Run = default_run) -> Written | NotWritten:
    """Commit one record to the marks ref of the repository it names, under `root`.

    Returns:
        `Written` with the ref and the new commit, or `NotWritten` naming the field the reader
        would refuse or the step that stopped it; the ref is unchanged then.

    """
    unread = _readback(record)
    if isinstance(unread, NotWritten):
        return unread
    top = top_of(run, root / record.repo)
    if isinstance(top, NotWritten):
        return top
    git = top.git
    tip = tip_of(run, git, REF)
    if isinstance(tip, NotWritten):
        return tip
    commit = _commit(run, git, record, tip)
    if isinstance(commit, NotWritten):
        return commit
    expected = tip.sha if isinstance(tip, Tip) else "0" * len(commit)
    moved = _step(run, [*git, "update-ref", REF, commit, expected], f"update-ref {REF}", "")
    return moved if isinstance(moved, NotWritten) else Written(REF, commit)
