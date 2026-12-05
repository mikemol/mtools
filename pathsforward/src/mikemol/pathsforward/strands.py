# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""A blocked card's `enables` onto a card being worked takes that card out of the round (W3358).

⚑ THE RANKER LEAVES OUT A CARD WITH OPEN WORK UNDER IT (nemik's umbrella rule): an open card that
enables it makes it an umbrella, and an umbrella is not ranked, so it is not in the published round.
When the feeder is BLOCKED nothing under the card can be worked either, and the session working it
learns this only at the round check. This refuses at the write that creates the pair instead.

⚑ THE QUEUE IS JUDGED AS THE WRITE WOULD LEAVE IT (github:R912): only a card the ranker could still
hold afterwards is protected, one being worked, or a ready umbrella child that has open work under
it. A card the same write blocks is not rankable anyway.

⚑ `--gate-red` AND `--freeze` ARE NOT JUDGED AT ALL (github:R915): they block the work wholesale,
and a repair card or an ask they keep unblocked may be one a blocked card already enables. A gate
that cannot be recorded red is the worst failure this writer has.

⚑ A SOURCE WAITING ON THE VERY CARD IT ENABLES is not refused. `--add-blocker` can widen that into
a pair this would otherwise refuse, through a two-card cycle (github:R915, accepted); the retro at
submit names the exclusion.

⚑ ONLY A NEW PAIR IS REFUSED: a blocked card already enabling a card stays editable, and marking a
card working is not refused for an edge that was there.

⚑ A QUALIFIED EDGE TO THIS REPOSITORY IS THE SAME CARD (R912): `mtools:W1` in mtools names W1.

⚑ NOT REFUSED, BY RULING (github-20, 2026-12-04): a new blocked edge onto a ready card that
enables no open card. That card becomes an umbrella over blocked work and the ranker drops it
(nemik 2449eb3f, src/nemik/rank.py: 427-450 `frontier` walks every open feeder, 508-525
`children` and `is_umbrella` ask no status of a feeder, 615-624 an umbrella is not a row). The
edge is a true dependency, so it is written, and an off-round submit's retro card names it
(`mikemol.hooks.round_retro.cause`). Open blocked-to-ready pairs of that kind in the committed
queues on 2026-12-04: mtools 6 (345b56da4), nemik 1 (2449eb3f), luthen-observability 1
(175e7fef); mtools had 4 more onto cards this rule does hold.

⚑ NOT COVERED: `--atomize` does not pass through this check.
"""

from mikemol.pathsforward.model import Json, State, strlist, text

_RANKABLE = ("ready", "working")


def _edges(card: Json, key: str, repo: str) -> list[str]:
    return [edge.removeprefix(f"{repo}:") for edge in strlist(card, key)]


def held(state: State, repo: str) -> frozenset[str]:
    """Name the cards a blocked card must not newly enable, as `state` stands.

    Returns:
        the working cards, and the ready cards that both have open work under them and enable an
        open card.

    """
    open_cards = [w for w in state.waypoints if text(w, "status") != "done"]
    names = {text(w, "symbol") for w in open_cards}
    fed = {edge for w in open_cards for edge in _edges(w, "enables", repo)}
    fed |= {
        text(w, "symbol") for w in open_cards if names.intersection(_edges(w, "blocked_on", repo))
    }
    return frozenset(
        text(w, "symbol")
        for w in open_cards
        if text(w, "status") == "working"
        or (
            text(w, "status") in _RANKABLE
            and text(w, "symbol") in fed
            and names.intersection(_edges(w, "enables", repo))
        )
    )


def blocked_edges(state: State, repo: str) -> frozenset[tuple[str, str]]:
    """List each blocked card's `enables` edges.

    Returns:
        (blocked card, enabled symbol) pairs.

    """
    return frozenset(
        (text(w, "symbol"), edge)
        for w in state.waypoints
        if text(w, "status") == "blocked"
        for edge in _edges(w, "enables", repo)
    )


def refusal(before: frozenset[tuple[str, str]], after: State, repo: str) -> str:
    """Judge a write by the blocked pairs it adds onto cards still rankable after it.

    Args:
        before: `blocked_edges` of the queue as the write found it.
        after: The queue as the write would leave it.
        repo: The queue's repository name.

    Returns:
        the refusal, naming each pair and the effect; empty when the write adds none.

    """
    kept = held(after, repo)
    waits = {text(w, "symbol"): _edges(w, "blocked_on", repo) for w in after.waypoints}
    added = sorted(
        (source, target)
        for source, target in blocked_edges(after, repo) - before
        if target in kept and target not in waits[source]
    )
    if not added:
        return ""
    named = ", ".join(f"{source} -> {target}" for source, target in added)
    return (
        f"this write leaves a blocked card enabling a card being worked or an umbrella's child "
        f"({named}): the enabled card is then not ranked and leaves the round. Release or re-aim "
        f"that card first, or drop the edge"
    )
