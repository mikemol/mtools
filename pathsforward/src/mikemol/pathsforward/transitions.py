# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""One ledger line for every status a card changes, so ready history can be rebuilt (W1372).

⚑ THE WRITER'S SINGLE SAVE POINT IS WHERE A TRANSITION IS SEEN (nemik:W582, github-8f): a card goes
from blocked to ready because a blocker landed, a bulk update, a tick close or a plain `--update`,
and none of those left a record of the change itself, so the question 'how long was this card ready'
could not be answered from the ledger. Comparing each card's status before an edit with its status
after finds all of them in one place, whichever verb made the change.

⚑ THE LINE IS `status <symbol> <from>><to> writer "<from> -> <to>"`, kind `status` (nemik-84,
2026-10-18: it will classify the kind as bookkeeping, neither forecast nor interrupt, so the weekly
toil share does not move). A card minted by the edit has no earlier status and gets no line (its
mint is already ledgered), and a card that leaves the queue for residue is not a status change.

⚑ A LEDGER THAT CANNOT BE WRITTEN NEVER FAILS THE EDIT: the queue is already saved when this runs,
and a missing transition line is a gap in history, not a lost change.
"""

from collections.abc import Sequence

from mikemol.pathsforward.ledger import Entry, Parsed, Unparsed, own_line
from mikemol.pathsforward.model import State, text

KIND = "status"
MECHANISM = "writer"
ARROW = ">"


def snapshot(state: State) -> dict[str, str]:
    """Record every live card's status.

    Returns:
        symbol mapped to status, in queue order.

    """
    return {text(w, "symbol"): text(w, "status") for w in state.waypoints}


def changes(before: dict[str, str], state: State) -> list[tuple[str, str, str]]:
    """Find the cards whose status differs from the snapshot.

    Returns:
        (symbol, from, to) in queue order; a card with no earlier status is not a transition.

    """
    now = snapshot(state)
    return [
        (sym, before[sym], now[sym]) for sym in now if sym in before and before[sym] != now[sym]
    ]


def lines(before: dict[str, str], state: State, stamp: str, actor: str = "") -> list[str]:
    """Spell one ledger line per status change.

    Returns:
        the formatted lines, ready to append; each names `actor` when one is given (W1790).

    """
    return [
        own_line(
            Entry(KIND, sym, f"{old}{ARROW}{new}", MECHANISM, f"{old} -> {new}", actor=actor),
            stamp,
        )
        for sym, old, new in changes(before, state)
    ]


def records(entries: Sequence[Parsed | Unparsed], since: str = "") -> list[dict[str, str]]:
    """Read the status lines of a ledger back as records.

    ⚑ THE READER IS THE INVERSE OF `lines` (nemik:W2700, W3222): nemik rebuilt this parse by hand
    from the line's form, so a change to the form broke it without any test of the writer failing.
    A record is read through `ledger.parse` and the kind, mechanism and `from>to` outcome this
    module writes, so the writer and its reader move together. A line of another kind, a legacy
    line, and a status line whose outcome is not `from>to` are not records.

    Returns:
        one record per status line in file order, with `at`, `card`, `from`, `to`, `writer` and
        `session`; `session` is empty when the line names none. With `since`, only lines whose stamp
        is at or after it (both are `YYYY-MM-DDTHH:MM:SSZ`, so the text order is the time order).
        The default `since` is the empty string, which sorts before every stamp, so no line is
        skipped and there is no special case for an absent bound.

    """
    found: list[dict[str, str]] = []
    for item in entries:
        if not isinstance(item, Parsed):
            continue
        entry = item.entry
        old, _, new = entry.outcome.partition(ARROW)
        if entry.kind != KIND or entry.mechanism != MECHANISM or not (old and new):
            continue
        if item.stamp < since:
            continue
        found.append(
            {
                "at": item.stamp,
                "card": entry.symbol,
                "from": old,
                "to": new,
                "writer": entry.mechanism,
                "session": entry.session,
            }
        )
    return found
