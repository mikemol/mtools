# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The queue's tick lock: read it, and say what a landing learns about it.

⚑ ONE READER OF THE LOCK, IN A LEAF (W2850, github-82's reading): the Stop hook, the tick gate, the
session-end release and the commit tool all read the queue's tick lock. The reading lived inside
`host_facts`, whose closure brings the facts-gatherer and the subprocess runner with it, so a
consumer that wanted only the lock paid for both. This module imports nothing of the fleet's but
`payload` (which imports `os`) and `stamps` (which imports `datetime`). It holds two things because
both are answers to one question about one file: `queue_doc` and `host_lock` read the lock, and
`tick_reading` and `tick_line` spell what a landing is told about it.

⚑ THE LOCK IS READ, NEVER WRITTEN. The queue has one writer, mikemol-paths-forward; reading its JSON
directly is what `standing_facts` already does (held_symbols, embargoes), through `queue_doc` below.

⚑ A FACT THAT CANNOT BE READ IS ABSENT, NEVER "NOBODY HOLDS IT": `host_lock` returns None for an
unreadable queue, and `tick_reading` makes that its own state so the two are never confused.

⚑ TWO DIFFERENT QUESTIONS, ANSWERED DIFFERENTLY ON PURPOSE. `fresh` asks whether a holder can still
be running and answers by a clock (younger than LOCK_STALE_S): it is the tick hooks' own rule and is
moved here unchanged. It is NOT the writer's rule, which asks whether the recorded session process
is alive (pathsforward/lock.py), and hooks cannot import the writer at run time. So the landing note
(`tick_reading`) never judges whether a holder is dead: it says only that a holder is recorded
(HELD), that none is (FREE), or that the queue could not be read (UNREAD), with no clock.

CONSUMED BY: tick_stop, tick_gate and tick_release (the lock and `fresh`), standing_facts
(`queue_doc`), commit_kata (the landing note).
"""

import json
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path

from mikemol.hooks.payload import as_record, text_of
from mikemol.hooks.stamps import parse_time

# A lock older than this is a dead holder's: `tick begin` takes it over (the loop's own bound).
LOCK_STALE_S = 30 * 60


@dataclass(frozen=True, slots=True)
class HostLock:
    """The queue's tick lock, or the reading that nobody holds it."""

    holder: str | None
    taken_at: str | None

    def held(self) -> bool:
        """Report whether anyone holds the lock.

        Returns:
            True when the queue names a holder.

        """
        return self.holder is not None


def queue_doc(state: Path) -> dict[str, object] | None:
    """Return a queue file's top-level record, or None when it cannot be read as JSON.

    Public so standing_facts reads the queue the same way (a read-only parse: the one-writer rule
    is about writes).

    Returns:
        the record; None for a missing or malformed file.

    """
    try:
        with state.open(encoding="utf-8") as handle:
            raw: object = json.load(handle)
    except Exception as caught:
        if not isinstance(caught, (OSError, ValueError)):
            raise
        return None
    return as_record(raw)


def host_lock(state: Path) -> HostLock | None:
    """Read the tick lock out of a queue file.

    Returns:
        the lock (holder and taken_at None when the queue records none); None when the queue
        cannot be read, which is not the same fact as "nobody holds it".

    """
    doc = queue_doc(state)
    if doc is None:
        return None
    record = as_record(doc.get("lock"))
    holder = text_of(record.get("holder"))
    if not holder:
        return HostLock(holder=None, taken_at=None)
    return HostLock(holder=holder, taken_at=text_of(record.get("taken_at")) or None)


def fresh(lock: HostLock | None, now: datetime) -> bool:
    """Say whether a lock is held by a holder that can still be running, by the clock.

    Returns:
        True when the lock is held, its stamp reads, and it is younger than LOCK_STALE_S; False
        for an absent reading, an unheld lock, an unreadable stamp, or a dead holder's old lock.

    """
    if lock is None or not lock.held() or lock.taken_at is None:
        return False
    taken = parse_time(lock.taken_at)
    return taken is not None and (now - taken).total_seconds() < LOCK_STALE_S


class TickState(Enum):
    """The three things a landing can learn about the queue's tick lock (W2850).

    ⚑ A CLOSED SET, SO "NOT CHECKED" CAN NEVER BE READ AS "NO TICK": an absent reading is its own
    state, and the caller chooses which states say something. No state means "dead holder".
    """

    HELD = "held"
    FREE = "free"
    UNREAD = "unread"


@dataclass(frozen=True, slots=True)
class TickReading:
    """What the queue showed about its tick lock at one moment, always present.

    `who` is the recorded holder's name when the state is HELD, and the empty string otherwise.
    """

    state: TickState
    who: str


def tick_reading(state: Path) -> TickReading:
    """Read whether the queue records a holder of its tick lock, with no clock (skills:W36).

    Returns:
        HELD with the holder's name when the queue records one, FREE when it records none, UNREAD
        when the queue cannot be read.

    """
    lock = host_lock(state)
    if lock is None:
        return TickReading(TickState.UNREAD, "")
    if lock.holder is None:
        return TickReading(TickState.FREE, "")
    return TickReading(TickState.HELD, lock.holder)


def tick_line(reading: TickReading, name: str) -> str:
    """Spell a reading as the line a landing prints about the repository `name`.

    ⚑ A NOTE, NOT A REFUSAL: a landing made outside a loop tick is legitimate (a person typing, a
    session with no queue), so the first rung only SAYS it, and the caller decides which states
    print. An unreadable queue is said as "not checked", never as "no tick".

    Returns:
        one line for each of the three states.

    """
    if reading.state is TickState.UNREAD:
        return f"mikemol-commit: the tick lock of {name} could not be read: not checked"
    if reading.state is TickState.HELD:
        return f"mikemol-commit: a tick is held on {name} by {reading.who}"
    return f"mikemol-commit: this landing has no open tick on {name}: the tick lock is free"
