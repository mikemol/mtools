# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""An off-round stack commits and leaves a retro card saying why its cards were left out (W3314).

The operator's ruling on the round check (github:W371): "it shouldn't block. It should trigger a
retro." So the stack submit asks the round, and what the round would refuse becomes a card in the
committing repository's queue, minted through the queue's one writer, and a note on stderr. The
card is what the session answers, with the graph defect that kept the work out of the round or its
reason for leaving the rank.

⚑ EACH OUTSIDE CARD GETS A CAUSE READ FROM THE QUEUE (W3357), by the ranker's own two tests
(nemik `rank.require_ranked`): only ready and working cards are ranked, and a card with open work
under it (an open card that enables it, or that it waits for) is an umbrella the ranker leaves out.
A card neither test explains is said to be unexplained by the queue, with the readings left.

⚑ ONE CARD PER SET OF OUTSIDE CARDS: a stack is resubmitted after a red gate, so an open card of
the same title is not minted again.

⚑ THE ROUND REFUSES NOTHING, BUT AN ADMISSION WITHOUT ITS RETRO IS REFUSED (W4868). A missing
writer or a writer that fails is said on stderr and `admit` hands the note back as the refusal,
so the stack is not admitted on a retro that was never filed.
"""

import json
import sys
from collections.abc import Sequence
from pathlib import Path

from mikemol.hooks import runproc
from mikemol.hooks.payload import as_record, text_of
from mikemol.hooks.round_check import round_symbols
from mikemol.hooks.round_wire import CO_LANDER, now_reason, round_path
from mikemol.hooks.tick_release import find_writer

_QUEUE = ".claude/paths-forward.json"
NOT_FILED = "retro card NOT filed"
_RANKED = ("ready", "working")
_UNEXPLAINED = (
    "the queue does not say why: ranked below the round's width, a fruit-class member behind its "
    "stand-in, or taken after the round was published"
)


def _cards(queue: object) -> list[dict[str, object]]:
    raw = as_record(queue).get("waypoints")
    return [as_record(card) for card in raw] if isinstance(raw, list) else []


def _listed(card: dict[str, object], key: str) -> list[str]:
    raw = card.get(key)
    return [text_of(item) for item in raw] if isinstance(raw, list) else []


def cause(queue: object, symbol: str, repo: str) -> str:
    """Say why the ranker would not hold `symbol`, as far as the queue itself shows.

    Returns:
        the card's absence, its unranked status, the open cards directly under it, or that
        the queue does not say.

    """
    cards = {text_of(card.get("symbol")): card for card in _cards(queue)}
    card = cards.get(symbol)
    if card is None:
        return "not a card of this queue"
    status = text_of(card.get("status"))
    if status not in _RANKED:
        return f"stored {status}, and only ready and working cards are ranked"
    # R912: `mtools:W7` in mtools is W7.
    mine = f"{repo}:"
    waits = {edge.removeprefix(mine) for edge in _listed(card, "blocked_on")}
    under = [
        f"{name} ({text_of(other.get('status'))})"
        for name, other in cards.items()
        if other.get("status") != "done"
        and (
            symbol in {edge.removeprefix(mine) for edge in _listed(other, "enables")}
            or name in waits
        )
    ]
    if under:
        listed = ", ".join(under)
        return f"an umbrella, which is not ranked, with open work directly under it: {listed}"
    return _UNEXPLAINED


def _minted(queue: object, title: str) -> bool:
    return any(
        card.get("title") == title and card.get("status") != "done" for card in _cards(queue)
    )


def _mint(directory: Path, argv: Sequence[str]) -> str:
    writer = find_writer(directory)
    if writer is None:
        return f"{NOT_FILED}: no mikemol-paths-forward was found"
    # R912: a retro that cannot be filed is said; it never ends the submit.
    try:
        done = runproc.run([str(writer), "--state", str(directory / _QUEUE), *argv])
    except (OSError, UnicodeDecodeError) as caught:
        return f"{NOT_FILED}: the writer could not be run: {caught}"
    if done.returncode != 0:
        return f"{NOT_FILED}: the writer exited {done.returncode}: {done.stderr.strip()}"
    return f"retro card filed: {done.stdout.strip()}"


def retro(directory: Path, stack: frozenset[str]) -> str | None:
    """File the retro for a stack the round check finds off-round.

    Returns:
        the note to show, naming each outside card's cause and what became of the retro card;
        None when the round has nothing against the stack.

    """
    found = now_reason(directory, stack)
    if found is None:
        return None
    try:
        text = round_path().read_text(encoding="utf-8")
        queue: object = json.loads((directory / _QUEUE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return f"off-round stack admitted; {NOT_FILED}, inputs unreadable: {found}"
    held = round_symbols(text, directory.name)
    outside = sorted(((stack - {CO_LANDER}) or stack) - set(held))
    # R912: the round may be republished between the judgement and this read; a stack the new
    # one holds has nothing to retro.
    if not outside:
        return None
    ready = {text_of(c.get("symbol")) for c in _cards(queue) if c.get("status") in _RANKED}
    passed = ", ".join(s for s in held if s in ready and s not in stack)
    why = "; ".join(f"{symbol}: {cause(queue, symbol, directory.name)}" for symbol in outside)
    said = f"off-round stack admitted. Outside the round: {why}. Round cards passed over: {passed}"
    title = f"Retro: off-round stack {', '.join(outside)} left the published round"
    if _minted(queue, title):
        return f"{said}. A retro card for it is already open"
    ask = (
        "Answer with a retro root: the graph defect that kept the card out of the round, or the "
        f"reason for leaving the rank. {said}. Round file: {round_path().name}. Filed at submit, "
        "before the gate: the stack may not have landed."
    )
    filed = _mint(directory, ["--add", title, "--next", ask, "--caused-by", outside[0]])
    return f"{said}. {filed}"


def admit(directory: Path, stack: frozenset[str]) -> str | None:
    """Show the retro note of an off-round stack on stderr; refuse it when no retro was filed.

    ⚑ AN OFF-ROUND ADMISSION OWES ITS RETRO (W4868): the operator's ruling is that the round does
    not block but triggers a retro, so a stack whose retro card could not be filed is not admitted
    on a printed line (23 admissions went through that way). The refusal names the cause.

    Returns:
        the note when the retro card was not filed, else None.

    """
    note = retro(directory, stack)
    if note is None:
        return None
    sys.stderr.write(f"mikemol-commit: {note}\n")
    return note if NOT_FILED in note else None
