# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Mint: a queue kept in step with a plan, through the real writer, under its tick lock."""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING

import pytest
from mikemol.expect import Having, That
from mikemol.importdag.resolve import Unsettled
from mikemol.pathsforward.cli import main as pf_main
from mikemol.pathsforward.model import strlist, text
from mikemol.pathsforward.store import load

from mikemol.debtplan.mint import (
    HOW,
    TOUCHES,
    VECTOR,
    Minted,
    MintRefusedError,
    Style,
    ambiguity_step,
    ambiguity_title,
    card_title,
    mint,
    step_for,
)
from mikemol.debtplan.plan import Plan
from mikemol.debtplan.queue import Queue
from mikemol.debtplan.rows import Row

if TYPE_CHECKING:
    from pathlib import Path

    from mikemol.pathsforward.model import Json

PREFIX = "p: "
BLOCKERS = "p ambiguity: "
"""The ambiguity prefix `Style(PREFIX)` derives."""

THREE = 3
NINE = 9
OTHER_VECTOR = "WV:1/R:T/E:Y/C:L/I:L/A:L/X:P/S:U/F:U/W:N"
CANDIDATES = ("p/m.py", "q/m.py")


def _queue(tmp_path: Path) -> Queue:
    """Initialise a state file with the real writer.

    Returns:
        A queue over it.

    """
    queue = Queue(tmp_path / "pf.json")
    That(queue.run("--init")[0]).equals(0)
    return queue


def _chain() -> Plan:
    """Build a plan where b waits on a, and c waits on both (so c's wait on a is implied).

    Returns:
        The plan, in pay-down order.

    """
    return Plan(
        (
            Row("a.py", THREE, (), ("b.py", "c.py")),
            Row("b.py", 2, ("a.py",), ("c.py",)),
            Row("c.py", 1, ("a.py", "b.py"), ()),
        ),
        {},
    )


def _held() -> Plan:
    """Build a plan where x imports the ambiguous name m and y waits on x, so both are held.

    Returns:
        The plan, with the one name unsettled in x.

    """
    return Plan(
        (
            Row("x.py", 2, (), ("y.py",), ("m",)),
            Row("y.py", 1, ("x.py",), (), ("m",)),
        ),
        {"x.py": (Unsettled("m", CANDIDATES),)},
    )


def _settled() -> Plan:
    """Build the plan `_held` becomes once m is settled: the same files, nothing unsettled.

    Returns:
        The plan.

    """
    return Plan((Row("x.py", 2, (), ("y.py",)), Row("y.py", 1, ("x.py",), ())), {})


def _card(queue: Queue, symbol: str) -> Json:
    """Find a card's record in the state file.

    Returns:
        The record with that symbol; the test fails when there is none.

    """
    for record in load(queue.state).waypoints:
        if text(record, "symbol") == symbol:
            return record
    return pytest.fail(f"no card {symbol}")


def test_a_first_mint_adds_a_card_for_every_file_and_rewrites_each(tmp_path: Path) -> None:
    """Three files make three cards, each rewritten, none retired."""
    queue = _queue(tmp_path)
    That(mint(_chain(), queue, Style(PREFIX))).equals(Minted(THREE, THREE, 0))
    That(set(queue.cards(PREFIX))).equals({"a.py", "b.py", "c.py"})


def test_a_card_carries_its_title_step_tags_and_vector(tmp_path: Path) -> None:
    """A ready file says to write it; a waiting one says what to clean first."""
    queue = _queue(tmp_path)
    mint(_chain(), queue, Style(PREFIX))
    ready, waiting = _card(queue, "W1"), _card(queue, "W2")
    That(text(ready, "title")).equals("p: a.py (3 findings)")
    That(text(ready, "next_bounded_step")).equals(step_for(_chain().rows[0], HOW))
    That(text(waiting, "next_bounded_step")).equals("Waits on 1 debt file(s) to clean first")
    That(strlist(ready, "touches")).equals(list(TOUCHES))
    That(text(ready, "vector")).equals(VECTOR)
    That(text(ready, "blocked_kind")).equals("agent")


def test_edges_are_the_direct_waits_and_not_the_whole_closure(tmp_path: Path) -> None:
    """C waits on a through b, so c lists b alone and a lists only b as what it is in front of."""
    queue = _queue(tmp_path)
    mint(_chain(), queue, Style(PREFIX))
    a, b, c = (_card(queue, f"W{n}") for n in (1, 2, THREE))
    That(strlist(a, "enables")).equals(["W2"])
    That(strlist(b, "enables")).equals(["W3"])
    That(strlist(c, "enables")).equals([])
    That(strlist(a, "blocked_on")).equals([])
    That(strlist(b, "blocked_on")).equals(["W1"])
    That(strlist(c, "blocked_on")).equals(["W2"])


def test_a_file_that_waits_is_blocked_and_one_that_does_not_is_ready(tmp_path: Path) -> None:
    """Status follows the direct waits."""
    queue = _queue(tmp_path)
    mint(_chain(), queue, Style(PREFIX))
    got = {file: card.status for file, card in queue.cards(PREFIX).items()}
    That(got).equals({"a.py": "ready", "b.py": "blocked", "c.py": "blocked"})


def test_minting_again_is_a_sync_not_a_duplicate(tmp_path: Path) -> None:
    """The second run adds nothing, rewrites each card, and leaves one card per file."""
    queue = _queue(tmp_path)
    mint(_chain(), queue, Style(PREFIX))
    That(mint(_chain(), queue, Style(PREFIX))).equals(Minted(0, THREE, 0))
    That(len(queue.cards(PREFIX))).equals(THREE)


def test_a_card_being_worked_keeps_its_status_and_is_still_rewritten(tmp_path: Path) -> None:
    """A re-mint does not demote the card in hand, but its title and step follow the plan."""
    queue = _queue(tmp_path)
    mint(_chain(), queue, Style(PREFIX))
    queue.run("--update", "W1", "--status", "working")
    grown = Plan((Row("a.py", NINE, (), ("b.py",)), *_chain().rows[1:]), {})
    mint(grown, queue, Style(PREFIX))
    card = _card(queue, "W1")
    That(text(card, "status")).equals("working")
    That(text(card, "title")).equals("p: a.py (9 findings)")


def test_a_card_whose_file_left_the_plan_is_retired_once(tmp_path: Path) -> None:
    """The file's card is marked done with a reason, and a third run does not retire it again."""
    queue = _queue(tmp_path)
    mint(_chain(), queue, Style(PREFIX))
    smaller = Plan(_chain().rows[:1], {})
    That(mint(smaller, queue, Style(PREFIX))).equals(Minted(0, 1, 2))
    That(queue.cards(PREFIX)["b.py"].status).equals("done")
    Having(text(_card(queue, "W2"), "evidence")).contains("ledger row gone")
    That(mint(smaller, queue, Style(PREFIX))).equals(Minted(0, 1, 0))


def test_a_done_card_whose_file_returns_is_reopened(tmp_path: Path) -> None:
    """A file back in the ledger is work again: its done card is rewritten to ready or blocked."""
    queue = _queue(tmp_path)
    mint(_chain(), queue, Style(PREFIX))
    mint(Plan(_chain().rows[:1], {}), queue, Style(PREFIX))
    mint(_chain(), queue, Style(PREFIX))
    That(queue.cards(PREFIX)["b.py"].status).equals("blocked")


def test_a_lock_held_by_another_refuses_the_mint_and_is_left_held(tmp_path: Path) -> None:
    """The mint does not take over a tick, and does not release a lock that is not its own."""
    queue = _queue(tmp_path)
    That(queue.run("--lock", "someone")[0]).equals(0)
    with pytest.raises(MintRefusedError, match="cannot take the tick lock"):
        mint(_chain(), queue, Style(PREFIX))
    That(queue.run("--lock", "someone-else")[0]).not_equals(0)
    That(queue.cards(PREFIX)).equals({})


def test_the_lock_is_released_after_a_sync(tmp_path: Path) -> None:
    """After a mint the lock is free for the next holder."""
    queue = _queue(tmp_path)
    mint(_chain(), queue, Style(PREFIX))
    That(queue.run("--lock", "next")[0]).equals(0)


def test_a_refused_step_stops_the_sync_names_it_and_releases_the_lock(tmp_path: Path) -> None:
    """The writer's own words are in the error, and the lock is free afterwards."""
    state = _queue(tmp_path).state

    def refusing(argv: list[str]) -> int:
        if "--update" in argv:
            sys.stderr.write("no way\n")
            return 2
        return pf_main(argv)

    with pytest.raises(MintRefusedError, match=r"--update refused \(exit 2\): no way"):
        mint(_chain(), Queue(state, refusing), Style(PREFIX))
    That(Queue(state).run("--lock", "next")[0]).equals(0)


def test_an_added_card_that_cannot_be_read_back_is_refused(tmp_path: Path) -> None:
    """A writer that says it added a card it did not add must not read as a queue in step."""
    state = _queue(tmp_path).state

    def forgetful(argv: list[str]) -> int:
        return 0 if "--add" in argv else pf_main(argv)

    with pytest.raises(MintRefusedError, match=r"card for a\.py was added and could not be read"):
        mint(_chain(), Queue(state, forgetful), Style(PREFIX))


def test_the_style_overrides_the_step_the_tags_and_the_vector(tmp_path: Path) -> None:
    """A caller's wording, tags and vector are what the card carries."""
    queue = _queue(tmp_path)
    style = Style(PREFIX, how="so it passes ruff", touches=("typing", "mypy"), vector=OTHER_VECTOR)
    mint(_chain(), queue, style)
    card = _card(queue, "W1")
    Having(text(card, "next_bounded_step")).contains("so it passes ruff")
    That(strlist(card, "touches")).equals(["typing", "mypy"])
    That(text(card, "vector")).equals(OTHER_VECTOR)


def test_the_title_and_step_for_a_ready_and_a_waiting_row() -> None:
    """The title carries the count; the ready step names the count, the other the waits."""
    That(card_title("a.py", THREE, PREFIX)).equals("p: a.py (3 findings)")
    That(step_for(Row("a.py", THREE, (), ()), "x")).equals(
        "Whole-file Write clearing 3 finding(s) x, then lower the ledger row"
    )
    That(step_for(Row("a.py", 1, ("b.py", "c.py"), ()), "x")).equals(
        "Waits on 2 debt file(s) to clean first"
    )


def test_the_step_for_a_row_held_by_an_unsettled_name_says_so() -> None:
    """A name alone, and a name with files, each say what is to be settled."""
    That(step_for(Row("a.py", 1, (), (), ("m",)), "x")).equals(
        "Waits on 1 ambiguous import(s) to settle first"
    )
    That(step_for(Row("a.py", 1, ("b.py", "c.py"), (), ("m",)), "x")).equals(
        "Waits on 2 debt file(s) to clean and 1 ambiguous import(s) to settle first"
    )


def test_the_ambiguity_title_and_step_name_the_count_the_candidates_and_the_way_out() -> None:
    """The title counts the candidate files; the step lists them and the two ways to settle."""
    That(ambiguity_title("m", 2, BLOCKERS)).equals("p ambiguity: m (2 files)")
    That(ambiguity_step("m", CANDIDATES)).equals(
        "Decide which of p/m.py, q/m.py the import `m` means: change the importer, "
        "or declare it in the resolutions file, then re-run the mint to recalculate the order"
    )


def test_an_unsettled_name_gets_a_card_of_its_own(tmp_path: Path) -> None:
    """Two file cards and one ambiguity card; the ambiguity prefix keys a separate set of cards."""
    queue = _queue(tmp_path)
    That(mint(_held(), queue, Style(PREFIX))).equals(Minted(THREE, THREE, 0))
    That(set(queue.cards(PREFIX))).equals({"x.py", "y.py"})
    That(set(queue.cards(BLOCKERS))).equals({"m"})
    That(text(_card(queue, "W3"), "title")).equals("p ambiguity: m (2 files)")


def test_the_file_cards_wait_on_the_ambiguity_card_and_it_enables_them(tmp_path: Path) -> None:
    """X waits on the name; y waits on x alone, which already carries the name to it."""
    queue = _queue(tmp_path)
    mint(_held(), queue, Style(PREFIX))
    x, y, name = (_card(queue, f"W{n}") for n in (1, 2, THREE))
    That(strlist(x, "blocked_on")).equals(["W3"])
    That(strlist(y, "blocked_on")).equals(["W1"])
    That(strlist(name, "enables")).equals(["W1"])
    That((text(x, "status"), text(y, "status"))).equals(("blocked", "blocked"))
    Having(text(x, "next_bounded_step")).contains("ambiguous import(s) to settle")


def test_the_ambiguity_card_is_ready_work_that_says_what_settles_it(tmp_path: Path) -> None:
    """Nothing blocks the decision: the card is ready, with the candidates and the tags."""
    queue = _queue(tmp_path)
    mint(_held(), queue, Style(PREFIX))
    name = _card(queue, "W3")
    That(text(name, "status")).equals("ready")
    That(text(name, "next_bounded_step")).equals(ambiguity_step("m", CANDIDATES))
    That(strlist(name, "touches")).equals(list(TOUCHES))
    That(strlist(name, "blocked_on")).equals([])
    That(text(name, "vector")).equals(VECTOR)


def test_an_ambiguity_card_being_worked_keeps_its_status(tmp_path: Path) -> None:
    """A re-mint does not demote the decision in hand."""
    queue = _queue(tmp_path)
    mint(_held(), queue, Style(PREFIX))
    queue.run("--update", "W3", "--status", "working")
    That(mint(_held(), queue, Style(PREFIX))).equals(Minted(0, THREE, 0))
    That(text(_card(queue, "W3"), "status")).equals("working")


def test_a_name_that_is_settled_retires_its_card_once_and_frees_the_files(tmp_path: Path) -> None:
    """The card is marked done with a reason; the file it held becomes ready."""
    queue = _queue(tmp_path)
    mint(_held(), queue, Style(PREFIX))
    That(mint(_settled(), queue, Style(PREFIX))).equals(Minted(0, 2, 1))
    That(queue.cards(BLOCKERS)["m"].status).equals("done")
    Having(text(_card(queue, "W3"), "evidence")).contains("no longer ambiguous")
    That(queue.cards(PREFIX)["x.py"].status).equals("ready")
    That(mint(_settled(), queue, Style(PREFIX))).equals(Minted(0, 2, 0))


def test_an_ambiguity_card_that_cannot_be_read_back_is_refused(tmp_path: Path) -> None:
    """A writer that says it added the decision card and did not must not read as in step."""
    state = _queue(tmp_path).state

    def forgetful(argv: list[str]) -> int:
        added = "--add" in argv and any(arg.startswith(BLOCKERS) for arg in argv)
        return 0 if added else pf_main(argv)

    with pytest.raises(MintRefusedError, match=r"ambiguity card for m was added and could not be"):
        mint(_held(), Queue(state, forgetful), Style(PREFIX))


def test_the_ambiguity_prefix_is_the_file_prefix_without_its_colon_then_ambiguity() -> None:
    """`p: ` gives `p ambiguity: `, which neither starts with nor is started by the file prefix."""
    That(Style(PREFIX).ambiguity).equals(BLOCKERS)


def test_a_prefix_that_would_swallow_its_ambiguity_prefix_is_refused() -> None:
    """With no `: ` to strip, the ambiguity cards would be read as file cards and retired."""
    with pytest.raises(ValueError, match="overlap"):
        Style("p")
