# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for the human views: the mirror says it is derived, and the queue is in rank order."""

from __future__ import annotations

import re
from pathlib import Path

from mikemol.expect import Having, That, holds

from mikemol.pathsforward import payload as pl
from mikemol.pathsforward import render
from mikemol.pathsforward.digest import v2
from mikemol.pathsforward.model import State, validate

_STATE_PATH = Path("/repo/.claude/paths-forward.json")

_PATH = Path("/scratch/paths-forward.json")
_NOW = "2026-09-23T00:00:00Z"
_BLOCKED = "blocked"
_DONE = "done"
# File order is the reverse of the rank: a blocked W22 above a ready W24 is the defect.
_FILE_ORDER = (
    ("W1", _DONE),
    ("W2", _BLOCKED),
    ("W3", "ready"),
    ("W4", _BLOCKED),
    ("W5", "working"),
    ("W6", "ready"),
)
_RANKED = ("W5", "W3", "W6", "W2", "W4", "W1")
_ROW = re.compile(r"^\| \d+ \|")
_STANZA = re.compile(r"^  (W\d+) \[", re.MULTILINE)
_LONG = " ".join(f"word{i}" for i in range(60))
_TAGISH = re.compile(r"<[A-Za-z/!?]")
_CELLS = re.compile(r"(?<!\\)\|")


def _table_widths(body: str) -> set[int]:
    """Count the unescaped cells of every table row.

    Returns:
        the set of distinct cell counts.

    """
    rows = [ln for ln in body.splitlines() if ln.startswith("|")]
    return {len(_CELLS.split(ln.strip())) - 2 for ln in rows}


def _hostile() -> State:
    """Build a state with a long title, a pipe, a tag word, a long next step and a long residue.

    Returns:
        the state.

    """
    return validate(
        {
            "counter": 2,
            "waypoints": [
                {
                    "symbol": "W1",
                    "title": f"a | b <field> {_LONG}",
                    "status": "ready",
                    "next_bounded_step": f"- {_LONG} {_LONG}",
                    "blocked_on": ["x"],
                    "evidence": [_LONG * 3],
                },
            ],
            "residue": [{"symbol": "W2", "reason": f"{_LONG} <n>", "title": "t"}],
        },
        _STATE_PATH,
    )


def _state(residue: list[dict[str, object]]) -> State:
    """Build a two-waypoint state.

    Returns:
        the state.

    """
    return validate(
        {
            "counter": 2,
            "heartbeat": "h",
            "job_id": "j",
            "waypoints": [
                {"symbol": "W2", "title": "a | b", "status": "ready", "rank_reason": "unblocks W1"},
                {"symbol": "W1", "title": "t", "status": "blocked", "blocked_on": ["mikemol"]},
            ],
            "residue": residue,
        },
        _STATE_PATH,
    )


def _mixed() -> State:
    """Build a state whose file order disagrees with the rank order, with a done one.

    Returns:
        the state.

    """
    return validate(
        {
            "counter": len(_FILE_ORDER),
            "project_root": "/proj",
            "waypoints": [
                {
                    "symbol": sym,
                    "title": sym,
                    "status": status,
                    "next_bounded_step": "s",
                    "blocked_on": ["mikemol"] if status == _BLOCKED else [],
                    "blocked_kind": "human" if status == _BLOCKED else None,
                }
                for sym, status in _FILE_ORDER
            ],
            "residue": [],
        },
        _STATE_PATH,
    )


def _queue_symbols(state: State) -> list[str]:
    """Read the symbols `--queue` lists, in its order.

    Returns:
        the symbols.

    """
    return [row.split()[1] for row in render.queue(state).splitlines()]


def _mirror_symbols(state: State) -> list[str]:
    """Read the symbols the mirror's table lists, in its order.

    Returns:
        the symbols.

    """
    rows = (ln for ln in render.mirror(state, _PATH).splitlines() if _ROW.match(ln))
    return [row.split("|")[2].strip() for row in rows]


def _payload_symbols(state: State) -> list[str]:
    """Read the symbols the payload's waypoint stanzas list, in its order.

    Returns:
        the symbols.

    """
    return [m.group(1) for m in _STANZA.finditer(pl.build(pl.Request(state, _PATH, _NOW)))]


def test_the_mirror_says_it_is_derived() -> None:
    """The mirror's first line says it is derived and must not be edited."""
    That(render.mirror(_state([]), _PATH).splitlines()[0]).equals(render.DERIVED)


def test_the_mirror_carries_the_v2_hash() -> None:
    """The mirror carries the same v2 hash the payload does."""
    state = _state([])
    Having(render.mirror(state, _PATH)).contains(f"hash `{v2(state.waypoints)}`")


def test_the_mirror_names_its_state_file_from_the_project_not_the_host() -> None:
    """amr-skills:W305: the header says `.claude/paths-forward.json`, never the home directory."""
    state_path = Path("/home/someone/github/repo/.claude/paths-forward.json")
    body = render.mirror(_state([]), state_path)
    Having(body).contains("`.claude/paths-forward.json`")
    Having(body).lacks("/home/someone")


def test_a_pipe_in_a_title_does_not_break_the_table() -> None:
    """A pipe in a title never reaches the table, so no row can gain a cell."""
    That(_table_widths(render.mirror(_state([]), _PATH))).equals({3})


def test_a_pipe_in_a_cell_is_escaped() -> None:
    """The cell helper escapes a pipe and flattens a newline."""
    That(render.cell("a | b\nc")).equals("a \\| b c")


def test_an_empty_cell_is_a_dash() -> None:
    """An empty cell renders as an em dash."""
    That(render.cell("")).equals("\u2014")


def test_no_line_is_over_the_width() -> None:
    """Long title, next step, blocked-on and residue wrap at the width."""
    lines = render.mirror(_hostile(), _PATH).splitlines()
    holds(max(len(ln) for ln in lines) <= render.WIDTH)


def test_wrapping_drops_no_word() -> None:
    """Every word of a long title survives the wrap, in order."""
    flat = " ".join(render.mirror(_hostile(), _PATH).split())
    Having(flat).contains(" ".join(_LONG.split()))


def test_no_raw_tag_outside_backticks() -> None:
    """A `<field>` word is backticked, so no raw `<` plus a letter remains outside code."""
    body = render.mirror(_hostile(), _PATH)
    outside = "".join(render.SPAN.split(body.split("\n", 1)[1])[0::2])
    That((_TAGISH.search(outside), "`<field>`" in body)).equals((None, True))


def test_safe_leaves_a_code_span_alone() -> None:
    """A tag already inside backticks is not wrapped a second time."""
    That(render.safe("a `<x>` and <y>")).equals("a `<x>` and `<y>`")


def test_a_continuation_that_opens_a_list_is_escaped() -> None:
    """A wrapped line must not begin with a list marker that would change the structure."""
    lines = render.wrap("head", "x" * 114 + " - tail", "  ")
    That(lines).equals(["head " + "x" * 114, "  \\- tail"])


def test_wrap_of_a_short_value_is_one_line() -> None:
    """A value that fits stays on its head line."""
    That(render.wrap("- a", "b c", "  ")).equals(["- a b c"])


def test_the_table_rows_all_have_the_declared_cells() -> None:
    """Every table row has as many cells as the header declares."""
    That(_table_widths(render.mirror(_hostile(), _PATH))).equals({3})


def test_the_hostile_mirror_still_says_it_is_derived() -> None:
    """The first line stays the derived marker."""
    That(render.mirror(_hostile(), _PATH).splitlines()[0]).equals(render.DERIVED)


def test_the_hostile_mirror_keeps_the_pipe_title_text() -> None:
    """The pipe title is present in the detail list, unescaped."""
    Having(render.mirror(_hostile(), _PATH)).contains("a | b")


def test_an_empty_residue_says_none() -> None:
    """An empty residue renders as (none); a populated one lists its reasons."""
    full = render.mirror(_state([{"symbol": "W3", "reason": "why", "title": "x"}]), _PATH)
    That(("- (none)" in render.mirror(_state([]), _PATH), "x: why" in full)).equals((True, True))


def test_the_queue_is_numbered_in_array_order() -> None:
    """The queue numbers its rows and carries each waypoint's rank reason."""
    rows = render.queue(_state([])).splitlines()
    That((rows[0].split()[:2], rows[1].split()[:2], rows[0].endswith("unblocks W1"))).equals(
        (["1.", "W2"], ["2.", "W1"], True)
    )


def test_the_queue_lists_working_then_ready_then_blocked() -> None:
    """--queue lists working, ready, blocked, then done, each group in file order."""
    That(_queue_symbols(_mixed())).equals(list(_RANKED))


def test_the_mirror_lists_working_then_ready_then_blocked() -> None:
    """The mirror's table lists working, ready, blocked, then done, each group in file order."""
    That(_mirror_symbols(_mixed())).equals(list(_RANKED))


def test_queue_mirror_and_payload_agree_on_order() -> None:
    """--queue, the mirror and the payload list the live waypoints in one order."""
    state = _mixed()
    done = {sym for sym, status in _FILE_ORDER if status == _DONE}
    queue = [sym for sym in _queue_symbols(state) if sym not in done]
    mirror = [sym for sym in _mirror_symbols(state) if sym not in done]
    That((queue, mirror)).equals((_payload_symbols(state), _payload_symbols(state)))


def test_the_mirror_renders_retros_only_when_the_document_has_them() -> None:
    """A document with a retro gets a retros section; one without renders as it always did."""
    plain = _state([])
    Having(render.mirror(plain, _PATH)).lacks("## retros")
    retro: dict[str, object] = {
        "id": "mtools:R1",
        "trigger": "a late catch",
        "root": "a gate nobody ran",
        "enforcement_layer": "gate",
        "findings": [{"finding_card": "W9"}, {"certify_change": "x"}],
    }
    doc = dict(plain.doc)
    doc["retros"] = [retro, "not a retro"]
    body = render.mirror(validate(doc, _STATE_PATH), _PATH)
    Having(body).contains("## retros")
    Having(body).contains(
        "- **mtools:R1** (gate) a late catch: root a gate nobody ran; 2 finding(s)"
    )
