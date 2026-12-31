# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""A bulk writer mode never changes a card's last_worked; only work on that card does (W3364).

⚑ THE SINGLE UPDATE IS THE POSITIVE CONTROL: a bulk run that leaves every stamp alone only means
something beside an `--update` that does move exactly one card's stamp, so a writer that never
stamps at all cannot pass.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from mikemol.expect import That

from mikemol.pathsforward import cli

if TYPE_CHECKING:
    from pathlib import Path

Rec = dict[str, object]
_THEN = "2026-01-01T00:00:00Z"


def _card(sym: str, status: str = "ready", **extra: object) -> Rec:
    card: Rec = {
        "symbol": sym,
        "title": f"card {sym}",
        "status": status,
        "blocked_on": [],
        "blocked_kind": None,
        "next_bounded_step": "s",
        "evidence": "",
        "ticks_blocked": 0,
        "last_worked": _THEN,
    }
    card.update(extra)
    return card


def _state(tmp_path: Path) -> Path:
    cards = [
        _card("W1"),
        _card("W2", "blocked", blocked_on=["W1"], blocked_kind="agent"),
        _card("W3", "blocked", blocked_on=["W1"], blocked_kind="agent"),
        _card("W4"),
    ]
    doc: Rec = {"counter": 4, "project_root": str(tmp_path), "waypoints": cards, "residue": []}
    path = tmp_path / "paths-forward.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def _stamps(path: Path) -> dict[str, object]:
    doc: dict[str, list[Rec]] = json.loads(path.read_text(encoding="utf-8"))
    return {str(w["symbol"]): w.get("last_worked") for w in doc["waypoints"]}


def _statuses(path: Path) -> dict[str, object]:
    doc: dict[str, list[Rec]] = json.loads(path.read_text(encoding="utf-8"))
    return {str(w["symbol"]): w["status"] for w in doc["waypoints"]}


def test_one_update_moves_exactly_that_cards_stamp(tmp_path: Path) -> None:
    """The control: work on W1 stamps W1 and no other card."""
    path = _state(tmp_path)
    argv = ["--state", str(path), "--update", "W1", "--evidence-append", "worked on it"]
    That(cli.main(argv)).equals(0)
    stamps = _stamps(path)
    That(stamps["W1"]).not_equals(_THEN)
    That({sym: stamp for sym, stamp in stamps.items() if sym != "W1"}).equals(
        {"W2": _THEN, "W3": _THEN, "W4": _THEN}
    )


def test_update_many_changes_the_status_and_leaves_every_stamp_byte_identical(
    tmp_path: Path,
) -> None:
    """A bulk release writes W2 and W3 to ready; it is not work on either, so no stamp moves."""
    path = _state(tmp_path)
    argv = ["--state", str(path), "--update-many", "W2", "W3", "--status", "ready", "--write"]
    That(cli.main(argv)).equals(0)
    That(_statuses(path)).equals({"W1": "ready", "W2": "ready", "W3": "ready", "W4": "ready"})
    That(_stamps(path)).equals({"W1": _THEN, "W2": _THEN, "W3": _THEN, "W4": _THEN})
