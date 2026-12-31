# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Build the witness query a card waiting for a mark carries (W4387, github:W454).

⚑⚑ THE WAKE IS A WITNESS, NOT A WATCHDOG SOURCE (host ruling 2026-12-25). A card that waits for a
review or a slot word carries a Rego witness, `nemik-witnesses --apply` marks it done when the
witness holds, and the unblock enters the round the watchdog already wakes on (W3359), so hooks
gains no edge to marks and no bridge. This module only builds the query text and picks the sha it
compares with.

⚑ THE OBSERVER, AS READ (nemik src/nemik/witnesses.py `_git_ref`, and witnessreads.FIELDS): the
fact is `input.git_ref["<repo>@<ref>"]` with exactly the fields `exists` and `sha`. `<repo>` must
be word characters, dots and dashes only, not be `.` or `..`, and be a directory under nemik's
root holding a `.git`, which is the directory the marks live in (W4384); the ref must not start
with `-`. The value is `git rev-parse --verify --quiet <ref>^{commit}`, so `sha` is empty while the
ref does not exist. The key here is therefore `<repo>@refs/host/marks`.

⚑ A NEW MARK IS `sha` DIFFERENT FROM THE NEWEST ONE SEEN WHEN THE WAIT BEGAN, and `exists` guards
it: a failed rev-parse also reads `sha` empty, and without the guard a transient failure would
differ from every seen sha and wake the card. With no mark yet the seen sha is empty and `exists`
alone fires on the first one.

⚑ THE SEEN SHA IS READ, NEVER GUESSED: it comes from the reader, and a repository the reader could
not open is `Unwatchable`, never an empty seen sha, which would wake on the first mark that was
already there. A sha is spliced into the query text only when it is a full commit id and the repo
only when it is a directory name, so no query text is ever built from a string that could end the
Rego string.

⚑ THE ANSWER IS `Query` OR `Unwatchable`, and an `Unwatchable` says why.

CONSUMED BY: a review-wait card's `--witness` (with `--witness-lang rego`), and the writer command
that mints one (W4400).
"""

from dataclasses import dataclass
from pathlib import Path

from mikemol.marks import reader
from mikemol.marks.records import names_a_commit, names_a_repo
from mikemol.marks.writer import REF, Run, default_run


@dataclass(frozen=True)
class Query:
    """A witness that holds once a mark newer than the one seen exists.

    Attributes:
        text: the Rego query, two expressions that must both hold.

    """

    text: str


@dataclass(frozen=True)
class Unwatchable:
    """No witness can be built, so nothing may be concluded about waiting.

    Attributes:
        why: what could not be read or is not a name.

    """

    why: str


def key_of(repo: str) -> str:
    """Name the observer key of one repository's marks ref.

    Returns:
        `<repo>@refs/host/marks`, the key nemik's git_ref observer reads.

    """
    return f"{repo}@{REF}"


def query_of(repo: str, seen: str) -> Query | Unwatchable:
    """Build the witness for a repository and the newest commit seen, empty when none.

    Returns:
        the query, or a refusal when the repo is no directory name or the sha is no commit id.

    """
    if not names_a_repo(repo):
        return Unwatchable(f"{repo!r} is not a repository directory name")
    if seen and not names_a_commit(seen):
        return Unwatchable(f"{seen!r} is not a full commit id")
    fact = f'input.git_ref["{key_of(repo)}"]'
    return Query(f'{fact}.exists; {fact}.sha != "{seen}"')


def watch(root: Path, repo: str, run: Run = default_run) -> Query | Unwatchable:
    """Build the witness that holds when a mark newer than the newest one now arrives.

    Returns:
        the query, with the newest mark read now as the sha seen (empty when the repo has no marks
        ref), or `Unwatchable` with the reader's reason when the marks could not be read.

    """
    match reader.read(root, repo, 1, run=run):
        case reader.Listed((first, *_)) | reader.Truncated((first, *_)):
            return query_of(repo, first.commit)
        case reader.NoMarks():
            return query_of(repo, "")
        case reader.Unreadable(why=why):
            return Unwatchable(why)
        case _:
            return Unwatchable("the marks ref lists no commit")
