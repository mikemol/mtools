# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for --delivered: the version is the highest done waypoint number, derived (W803)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from mikemol.expect import That

from mikemol.pathsforward import cli, delivered
from mikemol.pathsforward.model import validate

_STATE_PATH = Path("/repo/.claude/paths-forward.json")


Rec = dict[str, object]

_HIGHEST = 12


def _wp(sym: str, status: str) -> Rec:
    """Build a waypoint with a status.

    Returns:
        the waypoint.

    """
    return {
        "symbol": sym,
        "title": sym,
        "status": status,
        "blocked_on": [],
        "blocked_kind": None,
        "next_bounded_step": "s",
        "evidence": "",
        "ticks_blocked": 0,
    }


def _doc(*waypoints: Rec) -> Rec:
    """Build a queue document.

    Returns:
        the document, whose counter is above every symbol used here.

    """
    return {
        "counter": 20,
        "waypoints": list(waypoints),
        "residue": [{"symbol": "W19", "reason": "r"}],
    }


def test_the_version_is_the_highest_done_number() -> None:
    """Ready, working, blocked and residue symbols above it do not count; only done ones do."""
    state = validate(
        _doc(
            _wp("W3", "done"),
            _wp(f"W{_HIGHEST}", "done"),
            _wp("W15", "ready"),
            _wp("W16", "working"),
            _wp("W17", "blocked"),
        ),
        _STATE_PATH,
    )
    That(delivered.highest(state)).equals(_HIGHEST)
    That(delivered.version(state)).equals(f"0.0.{_HIGHEST}")


def test_a_queue_with_nothing_done_is_zero() -> None:
    """No done waypoint delivers nothing: 0.0.0, a valid PEP 440 version."""
    state = validate(_doc(_wp("W3", "ready"), _wp("W4", "blocked")), _STATE_PATH)
    That(delivered.highest(state)).equals(0)
    That(delivered.version(state)).equals("0.0.0")


@pytest.mark.parametrize(("done", "expected"), [(["W2"], "0.0.2"), (["W2", "W10"], "0.0.10")])
def test_the_version_orders_numerically_not_as_text(done: list[str], expected: str) -> None:
    """W10 outranks W9: the component is an integer, which is what makes it monotone."""
    state = validate(_doc(*(_wp(sym, "done") for sym in done), _wp("W9", "ready")), _STATE_PATH)
    That(delivered.version(state)).equals(expected)


def test_the_cli_prints_the_version_and_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`--delivered` reads the queue and prints one line; the file is byte for byte unchanged."""
    path = tmp_path / "paths-forward.json"
    doc = _doc(_wp("W5", "done"), _wp("W6", "ready"))
    path.write_text(json.dumps(doc), encoding="utf-8")
    before = path.read_text(encoding="utf-8")
    That(cli.main(["--state", str(path), "--delivered"])).equals(cli.EXIT_OK)
    That(capsys.readouterr().out).equals("0.0.5\n")
    That(path.read_text(encoding="utf-8")).equals(before)
