# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Name the cards a stack entry carries and the ones the live queue stores blocked (W4899).

A card in a freeze or a stack is working. A stack whose card is still stored blocked is submitted
and only then is it off the round, and the retro the round files names the cause after the fact
(`round_retro.cause`). This reads the same fact before the submit, so `--check-guards` can say it.

⚑ THE QUEUE IS READ LIVE, FROM THE NAMED CLONE'S WORKING TREE, NEVER FROM THE FREEZE. The queue
files are not frozen at submit: they are read when the stack is built, so a card updated after the
last landing is already right there (W1464, `stacksnap.QUEUE_FILES`). The queue at a ref is the one
of the landing before it was cut, and calls working every card marked since. The file is written
whole by its one writer, so a read of it is a plain read; this module never writes it.

⚑ AN ENTRY'S CARDS ARE A LIST: its `waypoint`, the `cards` its stack file lists, and the W-symbols
at the head of its subject, before the first colon (a folded entry names every card it carries
there). Order is kept and each card once.

CONSUMED BY: `guardcheck.verdicts`.
"""

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum
from pathlib import Path
from typing import cast

from mikemol.hooks.payload import as_record, text_of

QUEUE = ".claude/paths-forward.json"
NONE = "no refusal"
"""What the line says only when the queue was read and none of the cards is a problem."""
NOT_JUDGED = "no queue in this clone, not judged"
_HEAD_SYMBOL = re.compile(r"\bW\d+\b")


class State(Enum):
    """Which of three things reading the queue ended in, so a typo is an error and not a compare."""

    READ = "read"
    MISSING = "missing"
    UNREADABLE = "unreadable"


@dataclass(frozen=True, slots=True)
class Queue:
    """A repository's live cards by symbol, and the state reading it ended in.

    `State.MISSING` is no queue file in the clone and `State.UNREADABLE` a file that could not be
    read or is not a queue; `error` says why in the second and is empty in the others.
    """

    cards: dict[str, dict[str, object]]
    state: State
    error: str = ""


@dataclass(frozen=True, slots=True)
class Report:
    """The words the cards line prints, and whether the stack is clear of them."""

    text: str
    clear: bool


def subject_cards(subject: str) -> tuple[str, ...]:
    """Read the W-symbols at the head of a subject, before its first colon.

    Returns:
        the symbols in order of appearance; none when the subject has no colon head with one.

    """
    head, colon, _rest = subject.partition(":")
    return tuple(found.group() for found in _HEAD_SYMBOL.finditer(head)) if colon else ()


def cards_of(waypoint: str, listed: Sequence[str], subject: str) -> tuple[str, ...]:
    """Name every card an entry carries, each once, its waypoint first.

    Returns:
        the waypoint, then the listed cards, then the subject's head symbols.

    """
    named: dict[str, None] = dict.fromkeys((waypoint, *listed, *subject_cards(subject)))
    return tuple(named)


def read_queue(root: Path) -> Queue:
    """Read the clone's live queue file, and say which of three things happened.

    ⚑ AN UNREADABLE QUEUE IS NOT AN ABSENT ONE. A clone with no queue file has nothing to judge; a
    file that cannot be read, is not JSON or holds no waypoints list is a queue this check could not
    read, and printing it as clear would be a verdict over cards it never saw.

    Returns:
        the queue read, a missing one, or an unreadable one with the reason.

    """
    try:
        raw = cast("object", json.loads((root / QUEUE).read_text(encoding="utf-8")))
    except FileNotFoundError:
        return Queue({}, State.MISSING)
    except OSError as caught:
        return Queue({}, State.UNREADABLE, f"{QUEUE}: {caught.strerror or type(caught).__name__}")
    except ValueError as caught:
        return Queue({}, State.UNREADABLE, f"{QUEUE}: not JSON ({caught})")
    listed = as_record(raw).get("waypoints")
    if not isinstance(listed, list):
        return Queue({}, State.UNREADABLE, f"{QUEUE}: no waypoints list")
    cards = [as_record(card) for card in cast("list[object]", listed)]
    return Queue({text_of(card.get("symbol")): card for card in cards}, State.READ)


def _blocker(card: dict[str, object]) -> str:
    waits = card.get("blocked_on")
    named = [text_of(item) for item in waits] if isinstance(waits, list) else []
    return ", ".join(named) or "nothing named"


def problems(queue: Queue, entries: Sequence[tuple[int, tuple[str, ...]]]) -> tuple[str, ...]:
    """Say which of the entries' cards a read queue stores blocked or does not hold.

    Returns:
        one line per such card, naming the entry's place, the card and its blocked_on; none when
        every card is held and not blocked.

    """
    found: list[str] = []
    for place, cards in entries:
        for symbol in cards:
            card = queue.cards.get(symbol)
            if card is None:
                found.append(f"entry {place}: {symbol} is not a card of this queue")
            elif text_of(card.get("status")) == "blocked":
                found.append(f"entry {place}: {symbol} is stored blocked on {_blocker(card)}")
    return tuple(found)


def report(queue: Queue, entries: Sequence[tuple[int, tuple[str, ...]]]) -> Report:
    """Say what the cards line prints for a queue in any of its three states.

    Returns:
        a missing queue as not judged and clear, an unreadable one as its error and not clear,
        and a read one as its problems, or `NONE` when it has none.

    """
    match queue.state:
        case State.MISSING:
            return Report(NOT_JUDGED, clear=True)
        case State.UNREADABLE:
            return Report(f"the queue could not be read, {queue.error}", clear=False)
        case State.READ:
            found = problems(queue, entries)
            return Report("; ".join(found) or NONE, clear=not found)
