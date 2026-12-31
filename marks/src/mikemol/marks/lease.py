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

⚑ `check` DOES NOT SPEND THE WORD: it reads, and answering `Leased` twice for one word is what the
run marks end. A word is spent run by run (W4563, host ruling 2026-12-25): `admit` reads the
`RunMark`s written after the word and says whether one named run may START now, and the submit
(W4564) writes `started` before any bazel. A run starts once, whatever its status; a later run only
after the previous run's newest mark is `passed`; a refused or crashed run needs a new word.

⚑ `admit` READS, THE SUBMIT'S WRITE IS WHAT CLAIMS: two submits can both be admitted from the same
reading, and the one that writes `started` second loses the compare-and-swap on the marks ref (the
writer's update-ref carries the tip it read) and is refused, then reads the first's mark.

CONSUMED BY: mikemol-commit's submit (W4564).
"""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from mikemol.marks import reader
from mikemol.marks.records import PASSED, Entry, RunMark, Word
from mikemol.marks.writer import Run, default_run

SCAN = 64
"""How many of the newest marks are read for a WORD; a repository's newest marks are its leases."""


@dataclass(frozen=True)
class Leased:
    """The submit matches the newest slot word.

    ⚑ THIS IS NOT ADMISSION. `check` alone does not let a submit land: admission is `check` plus the
    run state (`admit`, W4565) plus the guard readings re-read at submit, composed by W4564, and a
    caller that stops at `Leased` has asked a third of the question.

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


@dataclass(frozen=True)
class Admitted:
    """A run of the word may start now.

    Attributes:
        word: the commit of the word mark whose run it is.
        run: the run's name.

    """

    word: str
    run: str


def _states(
    marks: Sequence[reader.Mark | reader.Unparsed], word: str
) -> dict[str, RunMark] | Refused:
    # Each run of this word with its newest mark; marks arrive oldest first, so the last wins.
    states: dict[str, RunMark] = {}
    for mark in marks:
        if isinstance(mark, reader.Unparsed):
            return Refused("run", f"an unparsed mark {mark.commit} after the word may be a run")
        if isinstance(mark.record, RunMark) and mark.record.word == word:
            states[mark.record.run] = mark.record
    return states


def _admission(
    states: dict[str, RunMark], names: Sequence[str], leased: Leased, name: str
) -> Admitted | Refused:
    # A run starts once, whatever became of it, and only after the run before it passed.
    if name in states:
        return Refused("run", f"run {name!r} of this word is already {states[name].status}")
    place = names.index(name)
    if place == 0:
        return Admitted(leased.commit, name)
    before = names[place - 1]
    found = states.get(before)
    if found is None or found.status != PASSED:
        said = "not started" if found is None else found.status
        return Refused("previous", f"run {before!r} is {said}, not passed")
    return Admitted(leased.commit, name)


def _window(root: Path, repo: str, word: str, run: Run) -> dict[str, RunMark] | Refused:
    # Every run of the word with its newest mark, read after the word's own commit; a window
    # that is unreadable, cut at the scan or holds an unparsed commit is a refusal, never empty.
    read = reader.read(root, repo, SCAN, reader.After(word), run=run)
    if isinstance(read, reader.Unreadable | reader.NoMarks):
        return Refused("run", f"the marks cannot be read: {read}")
    if isinstance(read, reader.Truncated):
        return Refused("run", f"more than {SCAN} marks since the word: read them first")
    return _states(read.marks, word)


def admit(
    root: Path, repo: str, leased: Leased, name: str, run: Run = default_run
) -> Admitted | Refused:
    """Say whether one run of a leased word may start now.

    Returns:
        `Admitted` for the run, or `Refused` naming `run` (not one of the word's runs, already
        started, the marks cannot be read, or more marks than the scan since the word) or
        `previous` (the run before it has not passed).

    """
    names = leased.word.runs
    if name not in names:
        return Refused("run", f"{name!r} is not one of the word's runs {list(names)}")
    states = _window(root, repo, leased.commit, run)
    if isinstance(states, Refused):
        return states
    return _admission(states, names, leased, name)


@dataclass(frozen=True)
class Unmarked:
    """A run of the word has no mark yet.

    Attributes:
        run: the run's name.

    """

    run: str


def latest(
    root: Path, repo: str, word: str, name: str, run: Run = default_run
) -> RunMark | Unmarked | Refused:
    """Read the newest mark of one run of a word.

    Returns:
        the run's newest `RunMark` (its `status` is `started`, `passed` or `failed`, and its
        `submit` the commits the run began over), `Unmarked` when the run has no mark, or
        `Refused` naming `run` when the marks cannot be read, are cut at the scan or hold an
        unparsed commit.

    """
    states = _window(root, repo, word, run)
    if isinstance(states, Refused):
        return states
    found = states.get(name)
    return Unmarked(name) if found is None else found
