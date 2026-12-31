# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""A close may idle for a named reviewer, but only a reviewer that is running (W2038).

⚑ THE CONTROLS: a bare close with a ready card is refused, a typed name that is not running is
refused too, and a queue with nothing ready needs no wait named.
"""

from pathlib import Path

from mikemol.expect import Having, That, holds, needed

from mikemol.pathsforward import model
from mikemol.pathsforward.closegate import judge_reviewing

_STATE_PATH = Path("/repo/.claude/paths-forward.json")

Rec = dict[str, object]


def _card(symbol: str, status: str) -> Rec:
    return {
        "symbol": symbol,
        "title": f"t{symbol}",
        "status": status,
        "enables": [],
        "touches": [],
        "blocked_on": [],
        "blocked_kind": None,
        "next_bounded_step": "s",
        "evidence": "done" if status == "done" else "",
        "ticks_blocked": 0,
    }


def _state(cards: list[Rec]) -> model.State:
    doc: Rec = {"counter": len(cards), "project_root": "/x", "waypoints": cards, "residue": []}
    return model.validate(doc, _STATE_PATH)


def test_a_running_reviewer_lets_a_close_with_ready_cards_idle() -> None:
    """Naming a live reviewer accepts the close and records `reviewing <id>`."""
    verdict = judge_reviewing(_state([_card("W1", "ready")]), "agent-a1", ["agent-a1"])
    holds(not verdict.refused)
    That(verdict.note).equals("reviewing agent-a1")


def test_a_reviewer_that_is_not_running_is_no_block() -> None:
    """A typed name the reader does not list leaves the bare refusal standing."""
    verdict = judge_reviewing(_state([_card("W1", "ready")]), "agent-a1", ["agent-b2"])
    needed(verdict.refused)
    holds(not verdict.note)


def test_a_bare_agent_id_is_accepted_and_the_note_names_its_stem() -> None:
    """The harness says `a1`, the reader lists `agent-a1`: the close idles on the stem (W2993)."""
    verdict = judge_reviewing(_state([_card("W1", "ready")]), "a1", ["agent-a1"])
    holds(not verdict.refused)
    That(verdict.note).equals("reviewing agent-a1")


def test_an_unknown_form_is_refused_by_a_line_naming_the_accepted_forms_and_the_stems() -> None:
    """A name that is neither a stem nor a bare id of a running reviewer says what would be."""
    verdict = judge_reviewing(_state([_card("W1", "ready")]), "zz9", ["agent-a1", "agent-b2"])
    needed(verdict.refused)
    holds(not verdict.note)
    last = verdict.lines[-1]
    Having(last).contains("--reviewing zz9")
    Having(last).contains("agent-<id>")
    Having(last).contains("agent-a1, agent-b2")


def test_a_refusal_with_no_reviewer_running_says_none_are() -> None:
    """With nothing running the line names none, so the silence the card found is gone."""
    verdict = judge_reviewing(_state([_card("W1", "ready")]), "a1", [])
    needed(verdict.refused)
    needed(verdict.lines[-1].endswith("(running: none)"))


def test_a_queue_with_nothing_ready_closes_without_a_named_wait() -> None:
    """No ready card means no refusal and no note, running reviewer or not."""
    verdict = judge_reviewing(_state([_card("W1", "done")]), "agent-a1", ["agent-a1"])
    holds(not verdict.refused)
    holds(not verdict.note)
