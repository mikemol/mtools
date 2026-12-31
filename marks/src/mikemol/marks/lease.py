# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Check a submit against the slot word committed for its repository (W4562, W4388, github:W454).

⚑⚑ A SLOT WORD IS A MARK, AND A SUBMIT IS CHECKED AGAINST IT, NEVER AGAINST A MESSAGE. `check`
reads the newest WORD mark of the repository through the reader (W4386) and compares what the
submit is about to land with what the word granted: holder, base, ref, tree and entries, in that
order. The first field that differs is the answer, named, with what the word says and what the
submit has, so a refusal says what to fix.

⚑ THE FREEZE IS THE LAST ENTRY (records.Word): the submit's tip commit is its last entry, so the
check compares the entries and the tree, and a stack that lands a commit the word never named
cannot agree on all of them.

⚑ NOTHING IS ASSUMED WHEN THE MARKS CANNOT BE READ. The answer is `Leased` or `Refused`, and a
reader's `Unreadable` or `NoMarks`, a window with no WORD in it, and an unparsed mark newer than
the word each refuse and say so: a missing lease is not a lease, and an unparsed commit newer than
the word may be a newer word the reader could not parse. A window the cap cut with no WORD in it
refuses by name, never as "no word".

⚑ THE HOLDER IS THE REPOSITORY'S DIRECTORY NAME, NOT HOST-WIDE EXCLUSIVITY (host ruling
2026-12-25): the string the word carries, which mikemol-commit knows from its root. Nothing here
decides that no other repository is gating. That is the guard readings a word carries (no bazel
process, `--in-gate` empty for every queue repo), which the lander RE-READS at submit and compares,
and never trusts from the mark; they are W4385's and the submit's (W4564), not this check's.

⚑ THIS DOES NOT SPEND THE WORD (W4563 is the Spent record, W4564 the submit that writes it): it
reads, and answering `Leased` twice for one word is what the spent mark will end.

CONSUMED BY: mikemol-commit's submit (W4564).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from mikemol.marks import reader
from mikemol.marks.records import Entry, Word
from mikemol.marks.writer import Run, default_run

SCAN = 64
"""How many of the newest marks are read for a WORD; a repository's newest marks are its leases."""


@dataclass(frozen=True)
class Leased:
    """The submit matches the newest slot word.

    Attributes:
        commit: the commit of the word mark that grants it.
        word: the word.

    """

    commit: str
    word: Word


@dataclass(frozen=True)
class Refused:
    """The submit is not leased.

    Attributes:
        field: the first field that differs, or `word` when there is no word to compare with.
        why: what the word says and what the submit has.

    """

    field: str
    why: str


@dataclass(frozen=True)
class Submit:
    """What a submit is about to land.

    Attributes:
        holder: who is submitting.
        base: the origin main the stack sits on, in full.
        ref: the ref the stack's tip was read from.
        tree: the tip's tree, in full.
        entries: the commits to land, oldest first.

    """

    holder: str
    base: str
    ref: str
    tree: str
    entries: Sequence[Entry]


def _differs(word: Word, submit: Submit) -> Refused | None:
    # The first field of the word that the submit does not repeat, in the order the docstring gives.
    checks = (
        ("holder", word.holder, submit.holder),
        ("base", word.base, submit.base),
        ("ref", word.ref, submit.ref),
        ("tree", word.tree, submit.tree),
        ("entries", tuple(word.entries), tuple(submit.entries)),
    )
    for field, granted, given in checks:
        if granted != given:
            return Refused(field, f"the word grants {field} {granted!r}, the submit has {given!r}")
    return None


def _newest_word(marks: Sequence[reader.Mark | reader.Unparsed], cut: bool) -> Leased | Refused:
    # The newest mark that is a WORD; an unparsed commit above it may be a newer word. `cut` says
    # the window was longer than the scan, so "no word" is only true of its newest marks.
    for mark in marks:
        if isinstance(mark, reader.Unparsed):
            return Refused("word", f"an unparsed mark {mark.commit} is newer than any word")
        if isinstance(mark.record, Word):
            return Leased(mark.commit, mark.record)
    return Refused("word", f"no word among the newest {SCAN} marks" if cut else "no word at all")


def check(root: Path, repo: str, submit: Submit, run: Run = default_run) -> Leased | Refused:
    """Check a submit against the newest WORD mark of its repository.

    Returns:
        `Leased` with the word that grants it, or `Refused` naming the first field that differs,
        or `word` when the marks cannot be read or hold no word.

    """
    read = reader.read(root, repo, SCAN, run=run)
    if isinstance(read, reader.Unreadable):
        return Refused("word", f"the marks cannot be read: {read.why}")
    if isinstance(read, reader.NoMarks):
        return Refused("word", f"{read.ref} does not exist: no word was granted")
    found = _newest_word(read.marks, isinstance(read, reader.Truncated))
    if isinstance(found, Refused):
        return found
    return _differs(found.word, submit) or found
