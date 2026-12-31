# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The writer refuses the block that would take worked cards out of the round (W3358)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

from mikemol.expect import Having, That, holds

from mikemol.pathsforward import cli, strands
from mikemol.pathsforward.model import State, validate

_STATE_PATH = Path("/repo/.claude/paths-forward.json")

if TYPE_CHECKING:
    import pytest

Rec = dict[str, object]


def _card(
    symbol: str, status: str, *, enables: tuple[str, ...] = (), blocked_on: tuple[str, ...] = ()
) -> Rec:
    card: Rec = {
        "symbol": symbol,
        "title": "t",
        "status": status,
        "blocked_on": list(blocked_on),
        "blocked_kind": "agent" if blocked_on else None,
        "next_bounded_step": "step",
        "evidence": "",
        "ticks_blocked": 0,
        "enables": list(enables),
    }
    return card


def _doc(*cards: Rec) -> Rec:
    doc: Rec = {"counter": 9, "waypoints": list(cards), "residue": []}
    return doc


def _state(*cards: Rec) -> State:
    return validate(_doc(*cards), _STATE_PATH)


def test_blocking_a_choice_card_that_enables_three_worked_cards_is_refused_and_unsaved(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The witness case: the block is refused naming each pair, and the file is unchanged."""
    cards = [_card(f"W{n}", "working") for n in (1, 2, 3)]
    cards.append(_card("W4", "ready", enables=("W1", "W2", "W3")))
    path = tmp_path / "paths-forward.json"
    path.write_text(json.dumps(_doc(*cards)), encoding="utf-8")
    before = path.read_text(encoding="utf-8")
    args = ["--state", str(path), "--update", "W4", "--status", "blocked"]
    code = cli.main([*args, "--blocked-on", "operator: decide", "--blocked-kind", "human"])
    said = capsys.readouterr()
    That(code).not_equals(0)
    Having(said.err).contains("W4 -> W1, W4 -> W2, W4 -> W3")
    Having(said.err).contains("leaves the round")
    # W3604: a write that saved nothing claims nothing.
    Having(said.out).lacks("W4 updated")
    That(path.read_text(encoding="utf-8")).equals(before)


def test_a_block_with_no_edge_onto_a_held_card_is_written(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The control: a blocked card enabling a ready leaf is saved."""
    cards = [_card("W1", "ready"), _card("W4", "ready", enables=("W1",))]
    path = tmp_path / "paths-forward.json"
    path.write_text(json.dumps(_doc(*cards)), encoding="utf-8")
    args = ["--state", str(path), "--update", "W4", "--status", "blocked"]
    That(cli.main([*args, "--blocked-on", "operator: decide", "--blocked-kind", "human"])).equals(0)
    Having(capsys.readouterr().out).contains("W4 updated")


def test_held_cards_are_the_worked_ones_and_ready_non_leaf_umbrella_children() -> None:
    """Working; or ready, fed by open work and feeding an open card. Blocked and done are not."""
    state = _state(
        _card("W1", "ready"),
        _card("W2", "ready", enables=("W1",)),
        _card("W3", "ready", enables=("W2",)),
        _card("W4", "working"),
        _card("W5", "done", enables=("W6",)),
        _card("W6", "ready", enables=("W1",)),
        _card("W7", "ready", enables=("mtools:W1",), blocked_on=("mtools:W3",)),
        _card("W8", "done"),
        _card("W9", "ready", enables=("W8",), blocked_on=("W3",)),
        _card("W10", "blocked", enables=("W1",), blocked_on=("W3",)),
    )
    That(strands.held(state, "mtools")).equals(frozenset({"W2", "W4", "W7"}))


def test_only_a_new_pair_is_refused_and_it_is_judged_by_pair_not_by_card() -> None:
    """An old pair stays editable; a second edge from the same blocked card is refused."""
    before = _state(
        _card("W1", "working"), _card("W2", "working"), _card("W4", "blocked", enables=("W1",))
    )
    found = strands.blocked_edges(before, "mtools")
    holds(not strands.refusal(found, before, "mtools"))
    after = _state(
        _card("W1", "working"),
        _card("W2", "working"),
        _card("W4", "blocked", enables=("W1", "mtools:W2")),
    )
    said = strands.refusal(found, after, "mtools")
    Having(said).contains("(W4 -> W2)")


def test_a_write_that_holds_the_target_or_waits_on_it_is_not_refused() -> None:
    """A red gate blocks the worked card too; a freeze holds the source behind its ask."""
    gone = _state(
        _card("W1", "blocked", blocked_on=("W9",)),
        _card("W4", "blocked", enables=("W1",), blocked_on=("W9",)),
        _card("W9", "ready"),
    )
    holds(not strands.refusal(frozenset(), gone, "mtools"))
    frozen = _state(
        _card("W9", "working"), _card("W4", "blocked", enables=("W9",), blocked_on=("W9",))
    )
    holds(not strands.refusal(frozenset(), frozen, "mtools"))


def _written(tmp_path: Path, *cards: Rec) -> Path:
    path = tmp_path / "mtools" / ".claude" / "paths-forward.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(_doc(*cards)), encoding="utf-8")
    return path


def test_a_qualified_edge_added_to_a_blocked_card_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`--add-enables mtools:W1` in mtools is the card W1."""
    path = _written(
        tmp_path, _card("W1", "working"), _card("W4", "blocked", blocked_on=("operator: act",))
    )
    code = cli.main(["--state", str(path), "--update", "W4", "--add-enables", "mtools:W1"])
    That(code).not_equals(0)
    Having(capsys.readouterr().err).contains("W4 -> W1")


def test_the_dry_runs_refuse_where_the_write_would(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`--update-many` and `--drop --on` without `--write` give the refusal `--write` gives."""
    path = _written(
        tmp_path,
        _card("W1", "working"),
        _card("W4", "ready", enables=("W1",)),
        _card("W5", "blocked", enables=("W6",), blocked_on=("operator: act",)),
        _card("W6", "ready"),
    )
    before = path.read_text(encoding="utf-8")
    base = ["--state", str(path)]
    many = [*base, "--update-many", "W4", "--status", "blocked"]
    many += ["--blocked-on", "operator: act", "--blocked-kind", "human"]
    That(cli.main(many)).not_equals(0)
    Having(capsys.readouterr().err).contains("W4 -> W1")
    That(cli.main([*base, "--drop", "W6", "merged", "--on", "W1"])).not_equals(0)
    Having(capsys.readouterr().err).contains("W5 -> W1")
    That(path.read_text(encoding="utf-8")).equals(before)


def test_gate_red_and_freeze_are_saved_when_they_block_a_feeder_of_a_card_kept_working(
    tmp_path: Path,
) -> None:
    """R915, through the door: the edge was there, and only its source's status changes."""
    path = _written(tmp_path, _card("W1", "working"), _card("W4", "ready", enables=("W1",)))
    before = path.read_text(encoding="utf-8")
    red = ["--state", str(path), "--gate-red", "broken", "--next", "repair", "--except", "W1"]
    That(cli.main(red)).equals(0)
    That(path.read_text(encoding="utf-8")).not_equals(before)
    path.write_text(before, encoding="utf-8")
    That(cli.main(["--state", str(path), "--freeze", "W1", "--write"])).equals(0)
    That(path.read_text(encoding="utf-8")).not_equals(before)


def test_a_qualified_edge_makes_a_ready_card_a_held_umbrella_child(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """R915: the feeder of a ready child counts when its edge is written `mtools:W2`."""
    path = _written(
        tmp_path,
        _card("W1", "ready"),
        _card("W2", "ready", enables=("W1",)),
        _card("W3", "blocked", blocked_on=("operator: act",)),
    )
    code = cli.main(["--state", str(path), "--update", "W3", "--add-enables", "mtools:W2"])
    That(code).not_equals(0)
    Having(capsys.readouterr().err).contains("W3 -> W2")
