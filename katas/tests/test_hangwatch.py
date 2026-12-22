# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `hangwatch`: hung only after K polls in which neither the log nor the CPU moved.

W1126. ⚑ THE SLOW CHILD IS THE CONTROL: a child whose CPU advances a little every poll (a loaded
host still gives it a share) is never hung however many polls pass, so the verdict is about
absence of progress and not about how long it has been. No clock, no process, no file: a sequence
of readings goes in and a verdict comes out.
"""

from __future__ import annotations

from mikemol.expect import That, holds, needed

from mikemol.katas import hangwatch
from mikemol.katas.hangwatch import Reading, State

_PATIENCE = 3
_STILL = Reading(log_size=100, cpu=2.0)


def _fold(readings: list[Reading]) -> State:
    state = State()
    for seen in readings:
        state = hangwatch.step(state, seen)
    return state


def test_a_child_that_advances_its_cpu_every_poll_is_never_hung() -> None:
    """The control: one hundred polls, each with a little more CPU, and still not hung."""
    state = _fold([Reading(100, 2.0 + 0.01 * tick) for tick in range(100)])
    holds(not hangwatch.hung(state, _PATIENCE))


def test_a_child_with_nothing_new_for_the_patience_is_hung_and_one_poll_earlier_is_not() -> None:
    """The first reading is remembered; K further identical polls make it hung, K-1 do not."""
    holds(not hangwatch.hung(_fold([_STILL] * _PATIENCE), _PATIENCE))
    needed(hangwatch.hung(_fold([_STILL] * (_PATIENCE + 1)), _PATIENCE))


def test_any_progress_resets_the_count() -> None:
    """Log growth alone resets it, and CPU alone resets it."""
    grown = Reading(log_size=101, cpu=2.0)
    cooler = Reading(log_size=100, cpu=2.5)
    for moved in (grown, cooler):
        state = _fold([_STILL] * _PATIENCE + [moved])
        That(state.still).equals(0)
        holds(not hangwatch.hung(state, _PATIENCE))


def test_a_fall_in_the_trees_cpu_is_progress_because_a_descendant_ended() -> None:
    """The sum falls when a process ends; that is activity, not stillness."""
    state = _fold([Reading(100, 5.0)] * _PATIENCE + [Reading(100, 4.0)])
    That(state.still).equals(0)


def test_a_gone_tree_is_never_hung() -> None:
    """Cpu None means the child ended; the waiter's own poll says so, this does not call it hung."""
    gone = Reading(log_size=100, cpu=None)
    state = _fold([gone] * (_PATIENCE * 3))
    holds(not hangwatch.hung(state, _PATIENCE))


_COUNTERS = (7, 8, 500, 0)  # ticks, io bytes, run delay (ns waiting to run), blocked-io ticks


def test_a_starved_tree_whose_only_movement_is_its_run_delay_is_never_hung() -> None:
    """W2632: log and CPU frozen, a thread waiting to run longer every poll: load, not a hang.

    ⚑ A STARVED RUNNABLE THREAD MOVES ITS RUN DELAY AND NOT ITS CPU (github-82, 2026-11-25, widened
    2026-11-27, R411): ten times the patience of polls, each with more nanoseconds spent waiting to
    run than the last, never counts as stalled; no state letter is read at all.
    """
    waiting = [Reading(100, 2.0, (7, 8, 500 + tick, 0)) for tick in range(_PATIENCE * 10)]
    state = _fold(waiting)
    That(state.still).equals(0)
    holds(not hangwatch.hung(state, _PATIENCE))


def test_each_counter_alone_restarts_the_count_and_a_tuple_that_stands_still_is_hung() -> None:
    """W2632: the control is the same polls with every counter frozen, which ARE hung.

    One reading at a time has one counter (ticks, io, run delay, blocked io) one higher, so each is
    shown to reset the count by itself, and nothing but the numbers differs from the hung case.
    """
    frozen = Reading(100, 2.0, _COUNTERS)
    needed(hangwatch.hung(_fold([frozen] * (_PATIENCE + 1)), _PATIENCE))
    for index in range(len(_COUNTERS)):
        moved = list(_COUNTERS)
        moved[index] += 1
        state = _fold([frozen] * _PATIENCE + [Reading(100, 2.0, tuple(moved))])
        That(state.still).equals(0)
        holds(not hangwatch.hung(state, _PATIENCE))


def test_a_wait_crediting_no_counter_for_the_patience_is_hung_until_its_credit_arrives() -> None:
    """W2632 (R495 B-run_delay, B-blkio, B-dark): the bound, stated as the code reads it.

    ⚑ HUNG BY THE CREDITING RULES, NOT BY A CLOCK: each counter is credited at an EVENT, so a wait
    that credits none of them for the patience times the poll reads HUNG, and that is what these
    three members say, at the layer that decides (a Reading sequence fed to `step`, no process).
    B-run_delay: a runnable thread that neither arrives on a CPU nor is dequeued (a cgroup
    throttle, SCHED_IDLE behind saturating work) leaves the run delay where it was. B-blkio: a
    single D wait, or any wait outside io_schedule, leaves the blocked-io ticks where they were
    until it ends. B-dark: with kernel.task_delayacct=0 the blocked-io ticks read 0 for ever
    (W3066). Each case is the same frozen tree, then the event that credits its counter, which
    restarts the count: the verdict is about the absence of an event, so one arriving reads as
    progress.
    """
    frozen = Reading(100, 2.0, _COUNTERS)
    for slot in (2, 3):
        credited = list(_COUNTERS)
        credited[slot] += 1
        needed(hangwatch.hung(_fold([frozen] * (_PATIENCE + 1)), _PATIENCE), str(slot))
        arrived = _fold([frozen] * (_PATIENCE + 1) + [Reading(100, 2.0, tuple(credited))])
        That(arrived.still).equals(0, str(slot))
        holds(not hangwatch.hung(arrived, _PATIENCE), str(slot))
    That(frozen.progress[3]).equals(0)


def test_a_fall_in_a_counter_is_progress_because_a_descendant_ended() -> None:
    """W2632: the sums fall when a process leaves the tree; that is a change, never stillness."""
    state = _fold([Reading(100, 2.0, _COUNTERS)] * _PATIENCE + [Reading(100, 2.0, (7, 8, 100, 0))])
    That(state.still).equals(0)


def test_the_default_patience_is_many_polls_not_a_few() -> None:
    """A guard on the constant: a handful of silent polls is a pause, not a hang."""
    holds(hangwatch.PATIENCE >= _PATIENCE * 10)
