# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for a freeze row in the watcher: stop on the trip, resume on clear, end clean (W2358).

⚑ THE REAL-PROCESS ARM IS THE ONE THAT SHOWS A PROCESS STOPPED: a forked command with a forked
child sits under a `Guard` whose `read` blocks on a queue the test feeds, so each step is a hand-off
and no timer decides anything. The state letter `T` in `/proc/<pid>/stat` is the observation.
"""

from __future__ import annotations

import os
import queue
import signal
import threading
from pathlib import Path

from mikemol.expect import That, needed

from mikemol.fence import freeze, watcher

_INT = int(signal.SIGINT)
_OVER = 9.0
_UNDER = 1.0
_ROW = watcher.Row(
    "kine",
    above=4.0,
    hold=2,
    interval_s=0.0,
    signal=_INT,
    target="bazel",
    action="freeze",
    resume_hold=2,
    max_frozen=50,
    on_cap="kill",
)


def test_a_freeze_row_stops_on_the_streak_and_resumes_on_the_clear_run() -> None:
    """Two over samples freeze (hold=2), two clear ones resume (resume_hold=2)."""
    sent: list[tuple[int, int]] = []
    samples = iter([_OVER, _OVER, _UNDER, _UNDER, _UNDER])
    done = iter([False] * 4 + [True])
    hands = freeze.Hands(lambda: [10], lambda pid, number: sent.append((pid, number)))
    outcome = watcher.watch_freeze(_ROW, lambda: next(samples), lambda _s: next(done), hands)
    That([event.kind for event in outcome.events]).equals(["freeze", "resume:cleared"])
    needed(outcome.tripped)
    That(outcome.signalled).equals([10])
    That(sent).equals([(10, int(signal.SIGSTOP)), (10, int(signal.SIGCONT))])


def _run(steps: list[tuple[float, float]]) -> list[freeze.Stamp]:
    """Drive a freeze row through `(time, sample)` steps and return every stamp the sink heard.

    The clock is the time of the sample just read, so no timer decides anything (W3436).

    Returns:
        the stamps, in the order the sink received them.

    """
    stamps: list[freeze.Stamp] = []
    feed = iter(steps)
    now = [0.0]

    def read() -> float:
        now[0], sample = next(feed)
        return sample

    done = iter([False] * (len(steps) - 1) + [True])
    hands = freeze.Hands(lambda: [10], lambda _pid, _number: None, lambda: now[0], stamps.append)
    watcher.watch_freeze(_ROW, read, lambda _s: next(done), hands)
    return stamps


def test_each_event_is_stamped_when_it_happens_and_a_resume_carries_the_freeze_duration() -> None:
    """The freeze at 11.0 and its resume at 41.0 read as two times and 30.0 s frozen."""
    stamps = _run([(10.0, _OVER), (11.0, _OVER), (40.0, _UNDER), (41.0, _UNDER)])
    named = [
        (item.event.kind, item.at, item.frozen_s) for item in stamps if item.event.kind != "frozen"
    ]
    That(named).equals([("freeze", 11.0, 0.0), ("resume:cleared", 41.0, 30.0)])


def test_a_tree_that_stands_stopped_is_sampled_while_frozen() -> None:
    """A sample that found the tree still stopped says so, with the seconds frozen so far."""
    stamps = _run([(10.0, _OVER), (11.0, _OVER), (40.0, _UNDER), (41.0, _UNDER)])
    ticks = [
        (item.at, item.frozen_s, item.event.pids) for item in stamps if item.event.kind == "frozen"
    ]
    That(ticks).equals([(40.0, 29.0, (10,))])


def test_an_exit_while_frozen_is_stamped_with_the_time_frozen_so_far() -> None:
    """The guard ends at 25.0 with the tree stopped since 11.0: the exit resume reads 14.0 s."""
    stamps = _run([(10.0, _OVER), (11.0, _OVER), (25.0, _OVER)])
    kinds = [(item.event.kind, item.at, item.frozen_s) for item in stamps]
    That(kinds).equals([("freeze", 11.0, 0.0), ("frozen", 25.0, 14.0), ("resume:exit", 25.0, 14.0)])


def test_a_command_that_exits_while_frozen_leaves_nothing_stopped() -> None:
    """The watch ends frozen: `finish` resumes the set, and the event says it was the exit."""
    sent: list[tuple[int, int]] = []
    samples = iter([_OVER, _OVER, _OVER])
    done = iter([False, False, True])
    hands = freeze.Hands(lambda: [10], lambda pid, number: sent.append((pid, number)))
    outcome = watcher.watch_freeze(_ROW, lambda: next(samples), lambda _s: next(done), hands)
    That([event.kind for event in outcome.events]).equals(["freeze", "resume:exit"])
    That(sent[-1]).equals((10, int(signal.SIGCONT)))


def test_a_reading_that_raises_while_frozen_still_resumes_the_set() -> None:
    """github-14's cold BLOCK D1: the guard thread dying must not leave the tree stopped."""
    sent: list[tuple[int, int]] = []

    def read() -> float:
        if len(sent) >= 1:
            message = "store unreachable"
            raise RuntimeError(message)
        return _OVER

    hands = freeze.Hands(lambda: [10], lambda pid, number: sent.append((pid, number)))
    raised = False
    try:
        watcher.watch_freeze(_ROW, read, lambda _s: False, hands)
    except RuntimeError:
        raised = True
    needed(raised)
    That(sent).equals([(10, int(signal.SIGSTOP)), (10, int(signal.SIGCONT))])


def test_a_signal_row_is_not_frozen_by_the_guard() -> None:
    """The legacy action still goes through `watch`: one signal at the target, no SIGSTOP."""
    sent: list[tuple[int, int]] = []
    row = watcher.Row("kine", 4.0, 1, 0.0, _INT, "bazel")
    samples = iter([_OVER])
    outcome = watcher.watch(
        row,
        lambda: next(samples),
        lambda _s: True,
        lambda _name: [10],
        lambda pid, number: sent.append((pid, number)),
    )
    That(sent).equals([(10, _INT)])
    That(outcome.events).equals([])


def _state(pid: int) -> str:
    text = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
    return text[text.rfind(")") + 2]


def _forked_pair() -> tuple[int, int]:
    """Fork a command that forks a child, both parked on a signal; return (command, child).

    Returns:
        the two pids; the child's pid is read back through a pipe.

    """
    reader, writer = os.pipe()
    command = os.fork()
    if command == 0:
        child = os.fork()
        if child == 0:
            signal.pause()
            os._exit(0)
        os.write(writer, f"{child}\n".encode())
        signal.pause()
        os._exit(0)
    os.close(writer)
    child_pid = int(os.read(reader, 32).decode())
    os.close(reader)
    return command, child_pid


class _Handoff:
    """The two queue ends of a Guard's reader, and the way to stop it while parked (W5069).

    ⚑ THE GUARD CHECKS `done` AFTER A SAMPLE, NOT WHILE IT WAITS FOR ONE. A reader parked on
    `answers.get()` with nobody left to answer therefore holds `__exit__`'s `join()` for ever, and
    that is where the guard stands whenever the test's last answer was consumed before its
    `done.set()`: the scheduler's order when the test thread is descheduled between the two, which
    is how //fence:test_watch_freeze hung in a loaded gate (invocation 7bd9bd60). `close` makes a
    reader that has yet to ask return without waiting, and releases one already parked, so either
    order ends the guard.
    """

    def __init__(self) -> None:
        self.asked: queue.Queue[None] = queue.Queue()
        self.answers: queue.Queue[float] = queue.Queue()
        self.closing = threading.Event()

    def read(self) -> float:
        """Announce a read, then take the test's answer unless the hand-off is closed.

        Returns:
            the answer, or an under-limit sample once closed.

        """
        self.asked.put(None)
        if self.closing.is_set():
            return _UNDER
        return self.answers.get()

    def close(self) -> None:
        """Let the guard's reader return, whether it is parked or has yet to ask."""
        self.closing.set()
        self.answers.put(_UNDER)


def test_a_real_child_reads_stopped_while_frozen_and_not_after_the_clear_run() -> None:
    """Under a Guard the command's child reads `T` while frozen and not `T` once resumed."""
    hand = _Handoff()
    command, child = _forked_pair()
    try:
        with watcher.Guard(_ROW, command, hand.read) as guard:
            hand.asked.get()
            for sample in (_OVER, _OVER):
                hand.answers.put(sample)
                hand.asked.get()
            That(_state(child)).equals("T")
            for sample in (_UNDER, _UNDER):
                hand.answers.put(sample)
                hand.asked.get()
            That(_state(child)).not_equals("T")
            hand.close()
    finally:
        for pid in (child, command):
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0) if pid == command else None
    That([event.kind for event in guard.outcome.events]).equals(["freeze", "resume:cleared"])


def test_a_guard_parked_in_its_reader_stops_once_the_handoff_is_closed() -> None:
    """The forced order: the guard is parked in `read` when the `with` ends, and still exits."""
    hand = _Handoff()
    row = watcher.Row("kine", 4.0, 2, 0.0, _INT, "bazel")
    with watcher.Guard(row, os.getpid(), hand.read) as guard:
        hand.asked.get()
        hand.answers.put(_UNDER)
        hand.asked.get()
        hand.close()
    That(guard.failed).equals("")
    That(guard.outcome.samples[0]).equals(_UNDER)
