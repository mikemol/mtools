# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""When a child is hung: nothing about it has advanced for K polls (W1126, W2632).

The operator's rule is to avoid wall-clock timeouts: on a host loaded far past its core count,
elapsed time measures contention, not whether work is stuck. A stuck child does nothing a slow one
does: it writes nothing, it computes nothing, it moves no bytes and it is not even waiting to be
scheduled. "Nothing advanced for K polls" is an ABSENCE WITNESS, not a deadline: the count is of
polls without progress, and any progress resets it.

⚑ HUNG MEANS NOTHING ADVANCES (github-82, 2026-11-25, widened 2026-11-27, R411): the log, the
tree's CPU, its io counters, any thread's run delay (time spent waiting to run) and its blocked-io
ticks. A tree that is LOAD moves at least one of them, whatever its state letters say, and a state
letter alone never decides: a runnable thread starved of the CPU is load that shows in its run
delay and not in its CPU. ⚑ EACH COUNTER IS CREDITED AT AN EVENT, SO THE RULE HAS A BOUND (R457
cold-13, R495): the log when the child writes; the tree's CPU ticks at clock-tick resolution; the io
bytes when a read or write call returns (rchar, wchar), when a read bio is submitted or a page is
dirtied (read_bytes, write_bytes: these can move from a page fault with no call, and none moves
while a wait is in progress); the run delay when a queued thread arrives on the CPU or is dequeued,
never while it waits; the blocked-io ticks when an io_schedule wait ends, and only while
kernel.task_delayacct is 1. So a thread that neither arrives nor is dequeued, a single D wait, or
any wait outside io_schedule, longer than the patience times the poll, moves nothing and reads
HUNG (see `proctree.progress` for the kernel's rules and the dark-signal residue). ⚑ THE TREE'S
CPU IS ONE COUNTER READ TWICE TODAY: `Reading.cpu` and the first counter of `progress` come from the
same ticks, and `cpu` is kept for what only it says, None for a tree that is gone. `step` compares
the whole `Reading`, so a change in `cpu` alone also restarts the count: it is a compared witness,
though under the default readers it carries nothing `progress` does not.

⚑ THIS MODULE DECIDES AND NEVER WAITS OR READS. A `Reading` is handed in (log size, tree CPU, the
tree's progress counters); the state that results is returned. The loop that polls, sleeps and ends
a child is the waiter's (W1130), so the decision is tested with a sequence of readings and no clock.

⚑ ANY CHANGE IS PROGRESS, INCLUDING A FALL. The tree's counters are sums over live processes, so
they fall when a descendant ends; that is activity, not stillness. A tree that is gone (`cpu` None)
is not hung either: the child ended, and the waiter's own `poll` says so.
"""

from dataclasses import dataclass

PATIENCE = 120
"""How many consecutive no-change polls count as hung (at 5 s a poll, ten silent minutes)."""


@dataclass(frozen=True)
class Reading:
    """What one poll saw: the log's size, the tree's CPU seconds (None: tree gone), its counters."""

    log_size: int
    cpu: float | None
    progress: tuple[int, ...] = ()


@dataclass(frozen=True)
class State:
    """The last reading seen and how many polls in a row have matched it."""

    last: Reading | None = None
    still: int = 0


def step(state: State, seen: Reading) -> State:
    """Fold one poll into the state.

    ⚑ A POLL THAT DIFFERS IN ANY COUNTER IS PROGRESS (W2632): the log, the CPU and every counter of
    `progress` are compared as one reading, so a tree whose only movement is a thread arriving on
    the CPU or a read returning restarts the count, and the patience measures a tree that is silent,
    idle, not arriving on a CPU and moving no bytes, bounded as the module says: a wait that credits
    no counter for the patience times the poll reads HUNG.

    Returns:
        the state with `still` one higher when `seen` equals the last reading (and the tree is
        alive), else back at zero with `seen` remembered.

    """
    if seen.cpu is None or state.last is None or seen != state.last:
        return State(seen, 0)
    return State(seen, state.still + 1)


def hung(state: State, patience: int = PATIENCE) -> bool:
    """Say whether the child has shown no progress for `patience` polls in a row.

    Returns:
        True when `still` has reached `patience`.

    """
    return state.still >= patience
