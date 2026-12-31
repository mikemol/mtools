# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Count consecutive idle wakes with ready work, so a stuck session is a signal others read (W1899).

The watchdog wakes a quiet session (EXIT_IDLE) when ready cards wait. One wake is normal; many
wakes in a row with the queue's ledger unmoved is a session that is not working its queue. This
module is the PURE core: given the count so far and what this wake saw, it says the count now and
whether the count has reached the alert threshold. The caller reads the ledger and the ready count
and emits the two gauges (`session_idle_with_ready{repo}` as the alert, the count always); nothing
here reads a file, runs a command or looks at a clock.

⚑ A COUNT RESETS ON PROGRESS, NOT ON A TIMER: an advanced ledger line since the last wake, or no
ready card, is progress (or nothing to do) and sets it to zero. A wake that saw neither adds one.

CONSUMED BY: the watchdog's idle exit, which emits the gauges (W3409).
"""

NO_WAKES = 0


def next_count(count: int, *, ledger_advanced: bool, ready: int) -> int:
    """Say how many consecutive idle wakes with ready work there are after this wake.

    Returns:
        zero when the ledger advanced since the last wake or no card is ready, else `count + 1`.

    """
    if ledger_advanced or ready <= 0:
        return NO_WAKES
    return count + 1


def alert(count: int, threshold: int) -> bool:
    """Say whether the count has reached the threshold at which the alert gauge is emitted.

    Returns:
        True when `count` is at least `threshold`; a threshold below one never alerts, so a zero or
        negative setting cannot turn every quiet wake into an alert.

    """
    return threshold >= 1 and count >= threshold
