# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Name what a new round publication changes about the work in hand (W3359).

The operator, as github relayed it: wake "when a round publishes that would change what agent needs
to be working on". Two publications are compared, never two polls of one:

- a card the queue stored `working` at both, that entered or left the round;
- the ready head (the round's best-ranked card the queue stores `ready`) changing while the old
  head is still ready.

⚑ THE SESSION'S OWN ACTS DO NOT WAKE IT. A card it marked working since the last publication was
not working at both, so its entering is silent; a head it took, blocked or closed is no longer
ready, so the next card becoming head is silent. So is a head appearing where there was none:
it is what closing the last round card looks like (github:R912), and the silence alarm covers
an idle session.
Order below the head never wakes. Several changes in one publication make one line.
The limit that comes with this: a head a PEER's write on this queue took out of
`ready` does not wake either.

⚑ AN INPUT THAT CANNOT BE READ CHANGES NOTHING: no file, a torn queue or a stale round is no wake,
and the last good reading is kept.

⚑ A ROUND THAT DOES NOT NAME THE REPOSITORY IS NO READING (W4061, github:W120): nemik writes the
round for every repository that has ready cards, so a publication made while this one has none lists
no row for it, and its worked cards are unlisted, not out of the round. Read as a membership, it
made every worked card "leave" and then "enter" with each publication, and a watch restarted on
such a round took the next listing for an entering: seven exits 8 in 73 minutes with the
membership unchanged. The baseline is the first publication that names the repository. The limit
that comes with this: the last round card going away looks like such a publication and wakes
nothing.

CONSUMED BY: `watchdog.main`.
"""

import json
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

from mikemol.hooks.payload import as_record, text_of
from mikemol.hooks.round_check import round_symbols
from mikemol.hooks.round_wire import STALE, published_at, round_path

_QUEUE = ".claude/paths-forward.json"


class Seen(NamedTuple):
    """One publication as the queue stood when it was first read."""

    stamp: datetime
    working: dict[str, bool]
    ready: frozenset[str]
    head: str


def reading(root: Path, now: datetime) -> Seen | None:
    """Read the round and the queue of the repository at `root`.

    Returns:
        the publication; None when it is absent, unreadable, unstamped, stale or names no card
        of this repository.

    """
    try:
        text = round_path().read_text(encoding="utf-8")
        queue: object = json.loads((root / _QUEUE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    stamp = published_at(text)
    if stamp is None or now - stamp > STALE:
        return None
    raw = as_record(queue).get("waypoints")
    cards = [as_record(card) for card in raw] if isinstance(raw, list) else []
    status = {text_of(card.get("symbol")): text_of(card.get("status")) for card in cards}
    held = round_symbols(text, root.name)
    if not held:
        return None
    ready = frozenset(s for s, v in status.items() if v == "ready")
    working = {s: s in held for s, v in status.items() if v == "working"}
    return Seen(stamp, working, ready, next((s for s in held if s in ready), ""))


def changes(before: Seen, after: Seen) -> list[str]:
    """Name what `after` changes about the work in hand.

    Returns:
        one phrase per working card that entered or left the round, then one for a displaced
        ready head; empty when nothing that matters changed.

    """
    found = [
        f"{card} {'entered' if inside else 'left'} the round"
        for card, inside in after.working.items()
        if before.working.get(card, inside) != inside
    ]
    if after.head and after.head != before.head and before.head in after.ready:
        found.append(f"ready head {before.head} -> {after.head}")
    return found


class RoundWake:
    """Remember the last publication and say what the next one changes."""

    def __init__(self, root: Path, now: Callable[[], datetime]) -> None:
        """Watch the round for the repository at `root`, judging staleness by `now`."""
        self._root = root
        self._now = now
        self._last: Seen | None = None
        # The last line that woke, for the exit's explanation (R912).
        self.said = ""

    def __call__(self) -> str:
        """Poll the round once.

        Returns:
            the line naming the changes of a new publication; empty otherwise.

        """
        seen = reading(self._root, self._now())
        if seen is None or (self._last is not None and seen.stamp == self._last.stamp):
            return ""
        found = [] if self._last is None else changes(self._last, seen)
        self._last = seen
        if not found:
            return ""
        self.said = f"round {seen.stamp.isoformat()}: {'; '.join(found)}"
        return self.said
