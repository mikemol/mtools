# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Refuse `--tick-open` when no card carries a G0 note written since the last tick close (W3486).

⚑ A PROSE RULE DID NOT HOLD (nemik:W2814, 2026-12-08): nemik's reviewer found the precommit (G0)
missed again right after the rule was rewritten. The opening verb reads the queue itself, as the
closing verb does (`closegate`): a queue whose ledger records a tick close needs one evidence line
stamped after it that starts with `G0`.

⚑ THE FORM IS THE WRITER'S OWN, NOT A SEARCH. `--evidence-append "G0 <UTC stamp>: text"` is stored
as `<writer stamp>: G0 <UTC stamp>: text`, and only a segment whose first word after the writer's
stamp is `G0` counts (nemik-b2, 2026-12-08); a `G0` in the middle of a sentence does not.

⚑ A QUEUE WITH NO RECORDED CLOSE IS NOT REFUSED, LOCK OR NO LOCK. The "since" is the ledger's last
non-minted `tick` line and nothing else: the lock's `taken_at` is not a close (it is when a holder
took the lock, so a held lock or a same-holder reopen would otherwise refuse a queue that never
closed). With no ledger, an unreadable one or no close in it, the gate answers None (fail open), and
the refusal skips the watchdog, inbound and blocker lines the open would have printed.

CONSUMED BY: `cli._open_lock`, called from `cli._tick_open`.
"""

import re
from pathlib import Path

from mikemol.pathsforward import closegate
from mikemol.pathsforward.model import State, text

_SEGMENT = " | "
_STAMP = len("2026-12-01T10:00:00Z")
_G0 = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z): G0 ")


def refusal(state: State, ledger: Path | None) -> str | None:
    """Judge an open: a G0 note must follow the last tick close.

    Returns:
        the refusal line, or None when the queue records no close or a card carries a later G0.

    """
    since = closegate.last_close(ledger)
    if not since:
        return None
    for card in state.waypoints:
        for segment in text(card, "evidence").split(_SEGMENT):
            if _G0.match(segment) is not None and segment[:_STAMP] > since:
                return None
    return (
        f"REFUSED: no card carries a G0 note stamped after the last tick close ({since}).\n"
        '  write one: --update W<n> --evidence-append "G0 <UTC stamp>: <card, actuator, sensor,'
        ' expected reading>", then open again.'
    )
