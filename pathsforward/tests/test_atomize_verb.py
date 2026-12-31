# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `--atomize PARENT TITLE...`: children minted, the parent blocked (W1089)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from mikemol.expect import Having, That

from mikemol.pathsforward import cli, ops, store
from mikemol.pathsforward.model import State, validate

_STATE_PATH = Path("/repo/.claude/paths-forward.json")


Rec = dict[str, object]

_NOW = "2026-10-18T12:00:00Z"
_MINTED = 2
_BUNDLED = "first thing to do; second thing to do; " + "x" * 150


def _parent(**fields: object) -> Rec:
    base: Rec = {
        "symbol": "W1",
        "title": "a coarse card",
        "status": "ready",
        "blocked_on": [],
        "blocked_kind": None,
        "next_bounded_step": "step",
        "evidence": "",
        "ticks_blocked": 0,
        "enables": [],
    }
    return {**base, **fields}


def _state(**fields: object) -> State:
    doc: Rec = {"counter": 1, "waypoints": [_parent(**fields)], "residue": []}
    return validate(doc, _STATE_PATH)


def test_each_title_becomes_a_ready_child_that_enables_and_is_caused_by_the_parent() -> None:
    """The children are the parent's own steps, so each names it twice: the edge and the cause."""
    state = _state()
    got = ops.atomize(state, "W1", ["first step", "second step"], _NOW)
    That(got).equals(["W2", "W3"])
    child = ops.find(state, "W2")
    That((child["status"], child["enables"], child["caused_by"])).equals(("ready", ["W1"], "W1"))
    That(ops.find(state, "W3")["title"]).equals("second step")


def test_the_parent_becomes_a_blocked_umbrella_on_its_children_keeping_earlier_blockers() -> None:
    """Agent kind, since a child is this queue's own card; a blocker it already had stays."""
    state = _state(status="blocked", blocked_kind="agent", blocked_on=["W9"])
    ops.atomize(state, "W1", ["a step"], _NOW)
    parent = ops.find(state, "W1")
    That((parent["status"], parent["blocked_kind"])).equals(("blocked", "agent"))
    That(parent["blocked_on"]).equals(["W9", "W2"])


def test_children_given_a_blocker_are_blocked_on_it_not_left_ready() -> None:
    """W2380 (nemik:W2100): `--atomize ... --blocked-on X` ignored X and left the children ready."""
    state = _state()
    ops.atomize(state, "W1", ["a step", "b step"], _NOW, (("W9",), None))
    for sym in ("W2", "W3"):
        child = ops.find(state, sym)
        That((child["status"], child["blocked_on"], child["blocked_kind"])).equals(
            ("blocked", ["W9"], "agent")
        )
    human = _state()
    ops.atomize(human, "W1", ["a step"], _NOW, (("operator: act x",), "human"))
    That(ops.find(human, "W2")["blocked_kind"]).equals("human")


def test_no_title_mints_nothing() -> None:
    """An atomize with nothing to atomize into is refused, and the counter does not move."""
    state = _state()
    with pytest.raises(ops.RefusedError, match="no child titles"):
        ops.atomize(state, "W1", [], _NOW)
    That(state.counter).equals(1)


def test_a_parent_held_on_a_human_is_refused_not_turned_into_an_agent_block() -> None:
    """That hold is the operator's to lift (standing rule 5): atomizing cannot rewrite it."""
    held = _state(status="blocked", blocked_kind="human", blocked_on=["operator: decide x"])
    with pytest.raises(ops.RefusedError, match="held on a human"):
        ops.atomize(held, "W1", ["a step"], _NOW)
    That(ops.find(held, "W1")["blocked_kind"]).equals("human")
    That(held.counter).equals(1)


def test_a_parent_that_is_not_live_is_refused() -> None:
    """There is nothing to put the children under."""
    with pytest.raises(ops.RefusedError):
        ops.atomize(_state(), "W99", ["a step"], _NOW)


def _file(tmp_path: Path) -> Path:
    path = tmp_path / "repo" / ".claude" / "paths-forward.json"
    path.parent.mkdir(parents=True)
    doc: Rec = {
        "counter": 1,
        "waypoints": [_parent()],
        "residue": [],
        "project_root": str(tmp_path / "repo"),
    }
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def test_the_verb_writes_the_children_the_parent_block_and_one_minted_line_each(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """End to end: the queue file holds the new cards and the ledger records each mint."""
    path = _file(tmp_path)
    That(cli.main(["--state", str(path), "--atomize", "W1", "first step", "second step"])).equals(0)
    said = capsys.readouterr().out
    Having(said).contains("W2 added under W1")
    Having(said).contains("W1 blocked on W2, W3")
    symbols = [w["symbol"] for w in store.load(path).waypoints]
    That(symbols).equals(["W1", "W2", "W3"])
    ledger = path.with_suffix(".ledger").read_text(encoding="utf-8")
    That(ledger.count(" minted ")).equals(_MINTED)


def test_a_bundled_title_leaves_nothing_written(tmp_path: Path) -> None:
    """A refusal on the second title must not leave the first one minted."""
    path = _file(tmp_path)
    before = path.read_text(encoding="utf-8")
    code = cli.main(["--state", str(path), "--atomize", "W1", "fine step", _BUNDLED])
    That(code).not_equals(0)
    That(path.read_text(encoding="utf-8")).equals(before)


def test_the_verb_given_a_blocker_writes_its_children_blocked_not_ready(tmp_path: Path) -> None:
    """W2380: `--atomize ... --blocked-on X` reaches the children, which a bare verb left ready."""
    path = _file(tmp_path)
    argv = ["--state", str(path), "--atomize", "W1", "first step", "second step"]
    argv += ["--blocked-on", "nemik:W5", "--blocked-kind", "agent"]
    That(cli.main(argv)).equals(0)
    cards = {w["symbol"]: w for w in store.load(path).waypoints}
    for child in ("W2", "W3"):
        That(cards[child]["status"]).equals("blocked")
        That(cards[child]["blocked_on"]).equals(["nemik:W5"])
        That(cards[child]["blocked_kind"]).equals("agent")
