# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Start and finish one run of a leased word: the three checks, then the one write (W4568, W4388).

⚑⚑ A RUN STARTS ONLY AFTER THE THREE CHECKS, AND THE WRITE OF `started` IS THE CLAIM. `start` runs,
in this order, the lease check (`lease.check`: the submit is what the newest word granted), the
guards read now (`guards.take`: the host is quiet), and run admission (`lease.admit`: this run has
not started and the one before it passed), and only then writes the `started` RunMark, before any
bazel. The first answer that is not clear is the refusal, naming the field or the guard.

⚑ A LOST SWAP IS RE-READ, NEVER ASSUMED. The writer's compare-and-swap loses to ANY newer mark: a
rival's `started`, a newer word, a review or a ruling. On a write that does not land `start` reads
all three checks again and writes once more, up to `tries` attempts, a COUNT and never a timer. A
rival's `started` then refuses the retry by the run-once rule, a newer word by the lease check, and
an unrelated mark lets it through. When the count is spent the refusal says so and says why the
last write failed.

⚑ `finish` WRITES THE RESULT, A NEWER MARK OF THE SAME WORD AND RUN. The newest mark per word and
run is that run's state (records.RunMark), so `passed` admits the next run and `failed` leaves the
word spent: a refused or crashed run needs a new word. It reads the run's newest mark first and
refuses unless that is `started`, so a finish with no start and a second finish are refused naming
`run`. The commits it records are READ FROM THAT `started` MARK, never passed in (host review of
W4573). Its write can lose the same swap, so it reads again and writes once more up to `tries`
attempts: a lost `passed` fails safe (the next run is never admitted) but would cost a fresh word.

CONSUMED BY: mikemol-commit's stack submit (W4569).
"""

from dataclasses import dataclass
from pathlib import Path

from mikemol.marks import guards, lease
from mikemol.marks.records import FAILED, PASSED, STARTED, RunMark
from mikemol.marks.writer import Run, Written, default_run, write

TRIES = 3
"""How many times a start reads the checks and writes before it gives up."""


@dataclass(frozen=True)
class Ask:
    """One run's request to start.

    Attributes:
        root: the directory holding the repositories.
        repo: the repository the word is granted to, by directory name.
        submit: what the submit is about to land.
        name: the run's name, one of the word's runs.
        tools: the host's own readers for the guards.

    """

    root: Path
    repo: str
    submit: lease.Submit
    name: str
    tools: guards.Tools


@dataclass(frozen=True)
class Started:
    """A run of a word has started, and its mark is written.

    Attributes:
        repo: the repository the word is granted to.
        word: the commit of the word mark whose run this is.
        run: the run's name.
        submit: the commits the run began over, oldest first.

    """

    repo: str
    word: str
    run: str
    submit: tuple[str, ...]


def _attempt(ask: Ask, run: Run) -> RunMark | lease.Refused:
    # The three checks, once; the mark to write when all are clear.
    leased = lease.check(ask.root, ask.repo, ask.submit, run)
    if isinstance(leased, lease.Refused):
        return leased
    sub = ask.submit
    taken = guards.take(
        ask.root, guards.Want(ask.repo, sub.base, sub.ref, sub.entries[-1].sha), ask.tools, run
    )
    if isinstance(taken, guards.Held):
        return lease.Refused(f"guard {taken.name}", taken.why)
    admitted = lease.admit(ask.root, ask.repo, leased, ask.name, run)
    if isinstance(admitted, lease.Refused):
        return admitted
    began = tuple(entry.sha for entry in sub.entries)
    return RunMark(ask.repo, leased.commit, ask.name, began, STARTED)


def start(ask: Ask, run: Run = default_run, tries: int = TRIES) -> Started | lease.Refused:
    """Check, then write the `started` mark of one run, re-reading when the write is lost.

    Returns:
        `Started` when the mark is written, or `Refused` naming the lease field, `guard <name>`,
        `run` or `previous` that stopped it, or `run` when the tries are spent.

    """
    last = "no attempt was made"
    for _ in range(tries):
        mark = _attempt(ask, run)
        if isinstance(mark, lease.Refused):
            return mark
        written = write(ask.root, mark, run)
        if isinstance(written, Written):
            return Started(ask.repo, mark.word, ask.name, mark.submit)
        last = written.why
    return lease.Refused("run", f"the started mark was not written after {tries} tries: {last}")


@dataclass(frozen=True)
class Target:
    """The run to finish: a word's run, named and nothing else.

    ⚑ NO COMMITS ARE NAMED HERE. The run's `started` mark already records the commits it began
    over, so `finish` reads them from that mark and a caller cannot type others.

    Attributes:
        repo: the repository the word is granted to.
        word: the commit of the word mark whose run this is.
        run: the run's name.

    """

    repo: str
    word: str
    run: str


def finish(
    root: Path, target: Target, status: str, run: Run = default_run, tries: int = TRIES
) -> Written | lease.Refused:
    """Write the result of a started run as a newer mark of the same word and run.

    Returns:
        the written mark, or `Refused` naming `status` when it is not `passed` or `failed`, and
        `run` when the run's newest mark is not `started`, the marks cannot be read, or the tries
        are spent.

    """
    if status not in {PASSED, FAILED}:
        return lease.Refused("status", f"{status!r} is not {PASSED!r} or {FAILED!r}")
    last = "no attempt was made"
    for _ in range(tries):
        current = lease.latest(root, target.repo, target.word, target.run, run)
        if isinstance(current, lease.Refused):
            return current
        if isinstance(current, lease.Unmarked) or current.status != STARTED:
            said = "not started" if isinstance(current, lease.Unmarked) else current.status
            return lease.Refused("run", f"run {target.run!r} is {said}, not started")
        mark = RunMark(target.repo, target.word, target.run, current.submit, status)
        written = write(root, mark, run)
        if isinstance(written, Written):
            return written
        last = written.why
    return lease.Refused("run", f"the {status} mark was not written after {tries} tries: {last}")
