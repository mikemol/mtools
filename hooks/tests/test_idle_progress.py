# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""W1901: a queue shows no progress when ready work exists and no card was worked this turn."""

from __future__ import annotations

from datetime import UTC, datetime

from mikemol.expect import That

from mikemol.hooks import idle_progress

START = datetime(2026, 10, 24, 12, 0, tzinfo=UTC)
BEFORE = "2026-10-24T11:00:00Z"
AFTER = "2026-10-24T12:30:00Z"


def _card(symbol: str, status: str, worked: str, **extra: object) -> dict[str, object]:
    return {"symbol": symbol, "status": status, "last_worked": worked, **extra}


def _queue(*cards: dict[str, object]) -> dict[str, object]:
    return {"waypoints": list(cards)}


def test_ready_work_and_no_card_worked_this_turn_names_the_top_ready_card() -> None:
    """The first ready card in queue order, when every stamp is before the turn began."""
    queue = _queue(
        _card("W1", "done", BEFORE), _card("W2", "ready", BEFORE), _card("W3", "ready", "")
    )
    That(idle_progress.idle_card(queue, START)).equals("W2")


def test_the_best_ranked_ready_card_of_the_round_is_named_before_the_queue_order() -> None:
    """W1950: a round card wins over an earlier non-round ready card; none ready falls back."""
    queue = _queue(
        _card("W2", "ready", BEFORE), _card("W5", "ready", BEFORE), _card("W7", "ready", BEFORE)
    )
    That(idle_progress.idle_card(queue, START, ["W7", "W5"])).equals("W7")
    That(idle_progress.idle_card(queue, START, ["W9", "W5"])).equals("W5")
    That(idle_progress.idle_card(queue, START, ["W9"])).equals("W2")
    That(idle_progress.idle_card(queue, START, [])).equals("W2")


def test_a_card_finished_or_blocked_with_a_named_blocker_since_the_turn_began_is_progress() -> None:
    """W1950: finishing a card, or blocking it on a named blocker, is what the hook asks for."""
    ready = _card("W2", "ready", BEFORE)
    done = _queue(_card("W1", "done", AFTER), ready)
    That(idle_progress.idle_card(done, START)).is_same(None)
    blocked = _queue(_card("W1", "blocked", AFTER, blocked_on=["W9"]), ready)
    That(idle_progress.idle_card(blocked, START)).is_same(None)


def test_a_mark_or_a_blocked_card_with_no_blocker_is_not_progress() -> None:
    """The gaming the hook ends: a working mark, an evidence note and an empty block prove nothing.

    Each moves the stamp past the turn start, so the ready card is still named.
    """
    ready = _card("W2", "ready", BEFORE)
    That(idle_progress.idle_card(_queue(_card("W1", "working", AFTER), ready), START)).equals("W2")
    That(idle_progress.idle_card(_queue(_card("W1", "ready", AFTER), ready), START)).equals("W1")
    unnamed = _queue(_card("W1", "blocked", AFTER), ready)
    That(idle_progress.idle_card(unnamed, START)).equals("W2")


def test_a_commit_since_the_turn_began_that_names_a_card_is_progress() -> None:
    """A card whose stamp moved and which a landed commit cites advanced, whatever its status.

    The control is the same card with no commit citing it, which is only a mark.
    """
    queue = _queue(_card("W1", "working", AFTER), _card("W2", "ready", BEFORE))
    That(idle_progress.idle_card(queue, START, (), {"W1"})).is_same(None)
    That(idle_progress.idle_card(queue, START, (), {"W7"})).equals("W2")


def test_nothing_ready_or_only_a_witnessed_card_is_not_idle() -> None:
    """A queue with no workable ready card does not make a session idle."""
    That(idle_progress.idle_card(_queue(_card("W1", "blocked", BEFORE)), START)).is_same(None)
    witnessed = _queue(_card("W1", "ready", BEFORE, witness="input.pid"))
    That(idle_progress.idle_card(witnessed, START)).is_same(None)


def test_a_queue_that_is_not_a_document_is_no_reading() -> None:
    """A reading that did not happen never stops a turn."""
    That(idle_progress.idle_card("garbage", START)).is_same(None)
    That(idle_progress.idle_card({"waypoints": "x"}, START)).is_same(None)
