# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""List the working cards nothing backs, oldest first (W2195, github-33's census ask; W4935).

⚑ `working` MEANS IN FLIGHT OR IN SCRATCH RIGHT NOW, A HANDFUL: the count had climbed from about 32
to 72 against about ten landings, because a card taken as working and never released stays working
(`--reconcile` is a dry run in `--tick-open`). A working card is STALE when no live stack names it
and its `last_worked` stamp (its `issued_at` when it was never worked) is more than the bound old.
Several working cards are fine; no gate entry with an old stamp is the flag.

A row is `<symbol> <age>d <next step>` and the last line counts the rows. A card whose stamp does
not read is listed first with age `?` (unknown is not fresh).

CONSUMED BY: `--working-stale DAYS` (`cli._working_stale`).
"""

from collections.abc import Mapping
from datetime import UTC, datetime

from mikemol.pathsforward import lapse
from mikemol.pathsforward.model import State, text

_UNKNOWN = float("inf")


def _label(age: float) -> str:
    """Show an age for a row.

    Returns:
        the days to one decimal, or `?` when the stamp did not read.

    """
    return "?" if age == _UNKNOWN else f"{age:.1f}"


def report(
    state: State,
    days: float,
    now: datetime,
    backs: lapse.Backing,
    marked: Mapping[str, datetime] | None = None,
) -> list[str]:
    """List the working cards nothing backs whose mark is older than `days`.

    `backs` is `lapse.backing`'s answer (an active ref, a live stack or a process names the
    card), the one criterion the reconciler and the lapse use; a card whose only unlanded ref
    has gone quiet is listed with that ref and its date. `marked` is the ledger's time each
    card went working, so a card someone keeps annotating still ages (W4935).

    Returns:
        one `<symbol> <age>d [<reason>] <next step>` row per card, oldest first, where the
        reason is `no ref` or `parked <ref> <date>`, then a `# N working, none backed, older
        than Dd (A no ref, B parked)` line.

    """
    stale: list[tuple[float, str, str, str]] = []
    for w in state.waypoints:
        symbol = text(w, "symbol")
        if text(w, "status") != "working" or symbol in backs.held:
            continue
        seconds, _ = lapse.age_of(w, marked or {}, now)
        age = seconds / lapse.DAY
        if age > days:
            tip = backs.parked.get(symbol)
            why = (
                f"parked {tip.ref} {datetime.fromtimestamp(tip.at, UTC):%Y-%m-%d}"
                if tip
                else "no ref"
            )
            stale.append((age, symbol, why, text(w, "next_bounded_step")))
    stale.sort(reverse=True)
    rows = [f"{sym} {_label(age)}d [{why}] {step}" for age, sym, why, step in stale]
    parked = sum(1 for _age, _sym, why, _step in stale if why != "no ref")
    counts = f"{len(stale) - parked} no ref, {parked} parked"
    return [*rows, f"# {len(stale)} working, none backed, older than {days:g}d ({counts})"]
