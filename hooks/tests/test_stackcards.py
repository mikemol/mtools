# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for the cards a stack entry carries and the queue's word on them (W4899)."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from mikemol.expect import Having, That

from mikemol.hooks import stackcards

if TYPE_CHECKING:
    from pathlib import Path


def test_the_symbols_are_read_from_the_subject_head_before_its_first_colon_only() -> None:
    """A folded subject names its cards before the colon; a symbol in the body is not a card."""
    That(stackcards.subject_cards("W1769 W1865 W1880: fold, and W9 later")).equals(
        ("W1769", "W1865", "W1880")
    )
    That(stackcards.subject_cards("W7: only one")).equals(("W7",))


def test_a_subject_with_no_colon_or_no_symbol_before_it_names_no_card() -> None:
    """The control: without a colon head nothing is read, nor words that merely look like one."""
    That(stackcards.subject_cards("W1 W2 with no colon")).equals(())
    That(stackcards.subject_cards("a subject: W5 after its colon")).equals(())
    That(stackcards.subject_cards("WW12 and W: nothing")).equals(())


def test_an_entrys_cards_are_its_waypoint_then_its_list_then_its_head_each_once() -> None:
    """The ordered union: the waypoint stays first and a card named twice is read once."""
    got = stackcards.cards_of("W3", ["W5", "W3", "W8"], "W8 W1: two more")
    That(got).equals(("W3", "W5", "W8", "W1"))
    That(stackcards.cards_of("W3", [], "plain")).equals(("W3",))


def test_a_queue_read_whole_is_read_a_missing_file_is_missing_and_nothing_else_is(
    tmp_path: Path,
) -> None:
    """W4899: three states: read, missing (no file at all), unreadable (anything else)."""
    That(stackcards.read_queue(tmp_path).state).equals(stackcards.State.MISSING)
    (tmp_path / ".claude").mkdir()
    rows: list[dict[str, object]] = [{"symbol": "W1"}]
    queue_file: dict[str, object] = {"waypoints": rows}
    (tmp_path / stackcards.QUEUE).write_text(json.dumps(queue_file), encoding="utf-8")
    queue = stackcards.read_queue(tmp_path)
    That((queue.state, sorted(queue.cards))).equals((stackcards.State.READ, ["W1"]))


def test_a_queue_that_cannot_be_read_is_unreadable_with_its_reason_never_missing(
    tmp_path: Path,
) -> None:
    """The first cut failed open: a torn file, a directory, non-text bytes and no list all count."""
    (tmp_path / ".claude").mkdir()
    target = tmp_path / stackcards.QUEUE
    target.write_text("{", encoding="utf-8")
    torn = stackcards.read_queue(tmp_path)
    That(torn.state).equals(stackcards.State.UNREADABLE)
    Having(torn.error).contains("not JSON")
    target.write_bytes(b"\xff\xfe")
    That(stackcards.read_queue(tmp_path).state).equals(stackcards.State.UNREADABLE)
    target.write_text('{"waypoints": "none"}', encoding="utf-8")
    Having(stackcards.read_queue(tmp_path).error).contains("no waypoints list")
    target.unlink()
    target.mkdir()
    folder = stackcards.read_queue(tmp_path)
    That(folder.state).equals(stackcards.State.UNREADABLE)
    Having(folder.error).contains(stackcards.QUEUE)


def test_the_report_prints_no_refusal_only_for_a_queue_that_was_read() -> None:
    """W4899: missing is not judged and clear, unreadable names its error and is not clear."""
    asked = [(1, ("W1",))]
    card: dict[str, object] = {"symbol": "W1", "status": "working"}
    read = stackcards.report(stackcards.Queue({"W1": card}, stackcards.State.READ), asked)
    That((read.text, read.clear)).equals((stackcards.NONE, True))
    missing = stackcards.report(stackcards.Queue({}, stackcards.State.MISSING), asked)
    That((missing.text, missing.clear)).equals((stackcards.NOT_JUDGED, True))
    broken = stackcards.report(
        stackcards.Queue({}, stackcards.State.UNREADABLE, "q.json: not JSON (x)"), asked
    )
    That((broken.text, broken.clear)).equals(
        ("the queue could not be read, q.json: not JSON (x)", False)
    )


def test_a_blocked_card_with_no_blocker_says_so_and_a_read_queue_is_judged_by_its_cards() -> None:
    """A blocked card whose blocked_on is empty is still named, with the entry's place."""
    card: dict[str, object] = {"symbol": "W1", "status": "blocked", "blocked_on": []}
    queue = stackcards.Queue({"W1": card}, stackcards.State.READ)
    found = stackcards.problems(queue, [(2, ("W1",))])
    That(found).equals(("entry 2: W1 is stored blocked on nothing named",))
    said = stackcards.report(queue, [(2, ("W1",))])
    That((said.text, said.clear)).equals((found[0], False))
