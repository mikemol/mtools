# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""List the marks addressed to one repo, newest first, from its own marks ref (W4386, github:W454).

⚑ WHERE IT READS: the marks live in the addressed repository's own object store on
`refs/host/marks` (host ruling 2026-12-25; see writer), so the reader opens `root / repo`, the same
directory the writer wrote, and nothing else.

⚑⚑ THE ANSWER IS CLOSED, NEVER AN EMPTY LIST THAT MEANS TWO THINGS. `read` answers `Listed` (the
ref exists and these are ALL the marks in the window), `Truncated` (the cap bit: these are the
newest `limit`, and older ones in the window exist), `NoMarks` (the ref does not exist: nothing has
been addressed to this repo) or `Unreadable` (the repository or the ref could not be read, and
why). A reader that answered an empty list for all of them would read a repository it could not
open as one with nothing waiting, which is the false-clean class: a watchdog that wakes on a new
mark would sleep through a word.

⚑ A MARK THAT IS NOT A RECORD IS LISTED, NEVER DROPPED. A commit whose `record.json` is missing,
does not parse, or names another repo is an `Unparsed` entry in its place, with its commit and the
reason, so a reader sees that something was committed there and a record for another repo is never
returned as this repo's.

⚑ BOUNDED BY COUNT, NEVER BY A TIMER, AND THE BOUND SAYS WHEN IT BITES (host review of r1, F1):
`limit` caps how many marks come back, and one more is read than is returned, so a cut is a
`Truncated` and never a `Listed` that hides words. A cut that said nothing would be a false clean
one level down: a watchdog that last looked before `limit` marks arrived would skip a word.

⚑ A CUT KEEPS THE END A CURSOR NEEDS (host review of r2): from `Start` it keeps the NEWEST `limit`,
newest first, since a fresh look wants the latest. After a commit it keeps the OLDEST `limit`
arrivals since it, oldest first, so a caller that steps its last-seen to the last mark it got reads
every mark exactly once and `Truncated` only means "read again from here". Keeping the newest there
would let a cursor jump over the cut ones for good, and a skipped mark can be a slot word.

⚑ A WINDOW SAYS WHAT THE CALLER HAS SEEN: `Start` reads from the newest; `After(commit)` reads only
`commit..ref`, the marks that arrived since the last one the caller saw. A commit that is not an
ancestor of the ref means the ref was rewritten, and that is `Unreadable`, never "nothing new"; so
is a ref that has gone since the caller saw a mark.

⚑ IT CHANGES NOTHING. It runs `rev-parse`, `merge-base`, `log` and `cat-file`, which read objects
and refs, with every `GIT_*` variable of the caller removed as the writer does, and only on a
directory that is a repository's own top.

CONSUMED BY: the watchdog's mark source (W4387) and the submit's lease check (W4388).
"""

from dataclasses import dataclass
from pathlib import Path

from mikemol.marks.records import Record, Refused, names_a_commit, names_a_repo, parse
from mikemol.marks.writer import (
    FILE,
    REF,
    NotWritten,
    Run,
    Tip,
    default_run,
    refused,
    tip_of,
    top_of,
)


@dataclass(frozen=True)
class Mark:
    """One commit on the marks ref whose record is addressed to the repo asked about.

    Attributes:
        commit: the commit that holds it, in full.
        record: the record it states.

    """

    commit: str
    record: Record


@dataclass(frozen=True)
class Unparsed:
    """One commit on the marks ref that is not a record addressed to the repo asked about.

    Attributes:
        commit: the commit, in full.
        why: what is wrong with it: git's own line, the field a parse refused, or the repo it names.

    """

    commit: str
    why: str


@dataclass(frozen=True)
class Listed:
    """The marks ref exists; these are ALL the commits in the window, newest first.

    Attributes:
        marks: one entry per commit, a `Mark` or an `Unparsed`, in the ref's own order; empty means
            nothing arrived in the window, which is an answer only because the ref was read.

    """

    marks: tuple[Mark | Unparsed, ...]


@dataclass(frozen=True)
class Truncated:
    """The cap bit: these are `limit` commits of a longer window, and more exist.

    Attributes:
        marks: `limit` entries as in `Listed`: the newest, newest first, from `Start`; the oldest
            arrivals, oldest first, after a commit, so the last one is the next cursor.

    """

    marks: tuple[Mark | Unparsed, ...]


@dataclass(frozen=True)
class Start:
    """Read the window from the newest mark."""


@dataclass(frozen=True)
class After:
    """Read only the marks that arrived after one the caller has seen.

    Attributes:
        commit: the last commit the caller saw, in full; it must be an ancestor of the ref.

    """

    commit: str


type Window = Start | After

START = Start()


@dataclass(frozen=True)
class NoMarks:
    """The marks ref does not exist: nothing has been addressed to this repo.

    Attributes:
        ref: the ref that is absent.

    """

    ref: str


@dataclass(frozen=True)
class Unreadable:
    """The marks could not be read, so nothing may be concluded about what waits.

    Attributes:
        why: the step that stopped it and git's own line.

    """

    why: str


def _address(commit: str, record: Record, repo: str) -> Mark | Unparsed:
    if record.repo != repo:
        return Unparsed(commit, f"addressed to {record.repo}, not {repo}")
    return Mark(commit, record)


def _mark(run: Run, git: tuple[str, ...], commit: str, repo: str) -> Mark | Unparsed:
    done = run([*git, "cat-file", "blob", f"{commit}:{FILE}"], "")
    if done.returncode != 0:
        return Unparsed(commit, refused("cat-file", done).why)
    record = parse(done.stdout)
    if isinstance(record, Refused):
        return Unparsed(commit, record.why)
    return _address(commit, record, repo)


@dataclass(frozen=True)
class _Open:
    # A host that is a repository's own top, and the asked repo's marks ref, which exists.
    git: tuple[str, ...]
    ref: str


def _open(run: Run, root: Path, repo: str) -> _Open | NoMarks | Unreadable:
    top = top_of(run, root / repo)
    if isinstance(top, NotWritten):
        return Unreadable(top.why)
    tip = tip_of(run, top.git, REF)
    if isinstance(tip, NotWritten):
        return Unreadable(tip.why)
    return _Open(top.git, REF) if isinstance(tip, Tip) else NoMarks(REF)


def _span(run: Run, opened: _Open, window: Window) -> str | Unreadable:
    # The revision range to walk: the whole ref, or only what came after a commit the caller saw.
    if isinstance(window, Start):
        return opened.ref
    if not names_a_commit(window.commit):
        return Unreadable(f"{window.commit!r} is not a full commit id")
    inside = run([*opened.git, "merge-base", "--is-ancestor", window.commit, opened.ref], "")
    if inside.returncode == 1:
        said = f"{window.commit} is not an ancestor of {opened.ref}"
        return Unreadable(f"{said}: the ref was rewritten")
    if inside.returncode != 0:
        return Unreadable(refused("merge-base", inside).why)
    return f"{window.commit}..{opened.ref}"


def _stop(stopped: NoMarks | Unreadable, window: Window) -> NoMarks | Unreadable:
    # A caller that saw a mark and now finds no ref has seen the ref removed, not nothing arrive.
    if isinstance(stopped, NoMarks) and isinstance(window, After):
        return Unreadable(f"{stopped.ref} is gone since {window.commit}")
    return stopped


def _walk(run: Run, opened: _Open, window: Window, span: str, limit: int) -> list[str] | Unreadable:
    # Start reads the newest limit + 1 commits, newest first. After reads the whole range, oldest
    # first, and `read` keeps the first `limit`, so a caller that steps its cursor to the last mark
    # it got reads every mark once and a cut never skips one. The extra commit only tells a cut.
    cap = ["--reverse"] if isinstance(window, After) else ["-n", str(limit + 1)]
    walked = run([*opened.git, "log", "--first-parent", *cap, "--format=%H", span], "")
    if walked.returncode != 0:
        return Unreadable(refused("log", walked).why)
    return walked.stdout.split()


def read(
    root: Path, repo: str, limit: int, window: Window = START, run: Run = default_run
) -> Listed | Truncated | NoMarks | Unreadable:
    """List the marks addressed to one repo in a window.

    One more than `limit` is read, so a cut is told as `Truncated` and never passes as complete.
    From `Start` the entries are the newest, newest first. After a commit they are the OLDEST
    arrivals since it, oldest first: the last entry is the cursor to read from next.

    Returns:
        `Listed` with every entry in the window; `Truncated` with `limit` entries of a longer
        window (read again from the last one under `After`); `NoMarks` when the repo has no marks
        ref; `Unreadable` naming the step when the repository, the ref, the window or the asked
        repo is not usable.

    """
    if not names_a_repo(repo):
        return Unreadable(f"{repo!r} is not a repository directory name")
    if limit < 1:
        return Unreadable(f"limit is {limit}, which reads no commit")
    opened = _open(run, root, repo)
    if not isinstance(opened, _Open):
        return _stop(opened, window)
    span = _span(run, opened, window)
    if isinstance(span, Unreadable):
        return span
    shas = _walk(run, opened, window, span, limit)
    if isinstance(shas, Unreadable):
        return shas
    marks = tuple(_mark(run, opened.git, sha, repo) for sha in shas[:limit])
    return Truncated(marks) if len(shas) > limit else Listed(marks)
