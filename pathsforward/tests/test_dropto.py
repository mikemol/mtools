# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""`--drop W REASON --on SURVIVOR`: every edge naming the dropped card moves to the survivor."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, cast

from mikemol.expect import Having, That

from mikemol.pathsforward import cli

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

type Rec = dict[str, object]

_DROP = "--drop"
_REFUSED = cli.EXIT_REFUSED


def _card(symbol: str, **extra: object) -> Rec:
    card: Rec = {
        "symbol": symbol,
        "title": f"title of {symbol}",
        "status": "ready",
        "enables": [],
        "touches": [],
        "blocked_on": [],
        "blocked_kind": None,
        "next_bounded_step": "",
        "evidence": "",
        "issued_at": "2026-10-16T08:00:00Z",
        "ticks_blocked": 0,
    }
    card.update(extra)
    return card


def _file(tmp_path: Path, *cards: Rec) -> Path:
    path = tmp_path / "paths-forward.json"
    doc: Rec = {"counter": 99, "waypoints": list(cards), "residue": []}
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def _cards(path: Path) -> dict[str, Rec]:
    doc = cast("Rec", json.loads(path.read_text(encoding="utf-8")))
    return {str(c["symbol"]): c for c in cast("list[Rec]", doc["waypoints"])}


def _blocked(symbol: str, on: list[str]) -> Rec:
    return _card(symbol, status="blocked", blocked_kind="agent", blocked_on=on)


def test_a_dry_run_names_each_repoint_and_drops_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """W3 waits on W1: the line says WOULD REPOINT onto W2, and W1 is still in the file."""
    path = _file(tmp_path, _card("W1", enables=["W9"]), _card("W2"), _blocked("W3", ["W1"]))
    argv = ["--state", str(path), _DROP, "W1", "duplicate of W2", "--on", "W2"]
    That(cli.main(argv)).equals(0)
    out = capsys.readouterr().out
    Having(out).contains("WOULD REPOINT W3 blocked_on: W1 -> W2")
    Having(out).contains("WOULD DROP W1 onto W2")
    Having(_cards(path)).contains("W1")


def test_write_repoints_both_lists_and_drops_the_card(tmp_path: Path) -> None:
    """blocked_on and enables both move to the survivor; the dropped card is in residue."""
    path = _file(
        tmp_path,
        _card("W1"),
        _card("W2", enables=["W1"]),
        _blocked("W3", ["W1", "W9"]),
        _card("W4", enables=["W1", "W5"]),
    )
    argv = ["--state", str(path), _DROP, "W1", "duplicate of W2", "--on", "W2", "--write"]
    That(cli.main(argv)).equals(0)
    cards = _cards(path)
    Having(cards).lacks("W1")
    That(cards["W3"]["blocked_on"]).equals(["W2", "W9"])
    That(cards["W4"]["enables"]).equals(["W2", "W5"])
    That(cards["W2"]["enables"]).equals([])


def test_a_survivor_already_named_is_not_listed_twice(tmp_path: Path) -> None:
    """W3 waits on both: after the drop it waits on W2 once."""
    path = _file(tmp_path, _card("W1"), _card("W2"), _blocked("W3", ["W1", "W2"]))
    argv = ["--state", str(path), _DROP, "W1", "duplicate of W2", "--on", "W2", "--write"]
    That(cli.main(argv)).equals(0)
    That(_cards(path)["W3"]["blocked_on"]).equals(["W2"])


def test_a_survivor_that_is_dropped_closed_or_absent_is_refused(tmp_path: Path) -> None:
    """The controls: itself, a done card and a card that is not in the queue all refuse."""
    path = _file(tmp_path, _card("W1"), _card("W2", status="done"))
    before = path.read_text(encoding="utf-8")
    for survivor in ("W1", "W2", "W9"):
        argv = ["--state", str(path), _DROP, "W1", "dup", "--on", survivor, "--write"]
        That(cli.main(argv)).equals(_REFUSED)
    That(path.read_text(encoding="utf-8")).equals(before)


def test_write_without_a_survivor_is_refused(tmp_path: Path) -> None:
    """A plain drop is already written, so --write there would be accepted in silence."""
    path = _file(tmp_path, _card("W1"))
    That(cli.main(["--state", str(path), _DROP, "W1", "reason", "--write"])).equals(_REFUSED)
    Having(_cards(path)).contains("W1")


def test_a_plain_drop_takes_the_card_out_of_blocked_on_and_readies_what_it_alone_held(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """W3 waited only on W1 and is ready again; W4 also waits on W9 and keeps that one (W1645)."""
    path = _file(
        tmp_path, _card("W1"), _blocked("W3", ["W1"]), _blocked("W4", ["W1", "W9"]), _card("W9")
    )
    That(cli.main(["--state", str(path), _DROP, "W1", "gone"])).equals(0)
    cards = _cards(path)
    Having(cards).lacks("W1")
    That((cards["W3"]["blocked_on"], cards["W3"]["status"])).equals(([], "ready"))
    That(cards["W3"]["blocked_kind"]).is_same(None)
    That((cards["W4"]["blocked_on"], cards["W4"]["status"])).equals((["W9"], "blocked"))
    Having(capsys.readouterr().out).contains("W1 removed from the blocked_on of W3, W4")


def _lease(waypoint: str, tag: str) -> Rec:
    return {
        "tag": tag,
        "holder": "tick-a",
        "waypoint": waypoint,
        "base_sha": "abc",
        "taken_at": "2026-10-16T08:00:00Z",
        "renewed_at": "2026-10-16T08:00:00Z",
        "expires_at": "2099-01-01T00:00:00Z",
    }


def _held(path: Path) -> list[str]:
    doc = cast("Rec", json.loads(path.read_text(encoding="utf-8")))
    return [str(x["waypoint"]) for x in cast("list[Rec]", doc.get("leases", []))]


def test_a_drop_releases_the_leases_the_card_held_and_no_other_cards(tmp_path: Path) -> None:
    """nemik:W2847: a residue card cannot take --update; a neighbour's lease is the control."""
    path = _file(tmp_path, _card("W1", status="working"), _card("W2", status="working"))
    doc = cast("Rec", json.loads(path.read_text(encoding="utf-8")))
    doc["leases"] = [
        _lease("W1", "file:a.py!w"),
        _lease("W1", "file:b.py!w"),
        _lease("W2", "file:c.py!w"),
    ]
    path.write_text(json.dumps(doc), encoding="utf-8")
    That(_held(path)).equals(["W1", "W1", "W2"])
    That(cli.main(["--state", str(path), _DROP, "W1", "gone"])).equals(0)
    That(_held(path)).equals(["W2"])


def test_a_plain_drop_leaves_the_enables_edges_alone(tmp_path: Path) -> None:
    """Only blocked_on is released: a card the dropped one enabled keeps its own edge list."""
    path = _file(tmp_path, _card("W1"), _card("W2", enables=["W1"]))
    That(cli.main(["--state", str(path), _DROP, "W1", "gone"])).equals(0)
    That(_cards(path)["W2"]["enables"]).equals(["W1"])
