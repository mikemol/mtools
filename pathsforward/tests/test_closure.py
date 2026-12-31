# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for --mint-residue: one claimable card per waypoint and gate, never duplicated."""

from __future__ import annotations

import json
from pathlib import Path
from typing import cast

import pytest
from mikemol.expect import Having, That, needed

from mikemol.pathsforward import cli, closure, opa_eval, store
from mikemol.pathsforward.model import RefusedError, validate

_STATE_PATH = Path("/repo/.claude/paths-forward.json")


Rec = dict[str, object]

_CLOSES = "--population SOURCE BOUND"
_WAYPOINT: Rec = {
    "symbol": "W1",
    "title": "one bounded thing",
    "status": "ready",
    "blocked_on": [],
    "blocked_kind": None,
    "touches": ["pin", "gate"],
    "next_bounded_step": "run it",
    "evidence": "it printed OK",
    "ticks_blocked": 0,
}


def _queue(tmp_path: Path, *extra: Rec) -> Path:
    """Write `<tmp>/home/.claude/paths-forward.json`: W1 with no population, plus any extras.

    Returns:
        the queue's path.

    """
    path = tmp_path / "home" / ".claude" / "paths-forward.json"
    path.parent.mkdir(parents=True)
    doc: Rec = {"counter": 1 + len(extra), "waypoints": [_WAYPOINT, *extra], "residue": []}
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def _mint(path: Path, root: Path, symbol: str, gate: str) -> int:
    """Run `--mint-residue` on a queue.

    Returns:
        the exit code.

    """
    return cli.main(["--state", str(path), "--mint-residue", symbol, gate, "--root", str(root)])


def _live(path: Path) -> list[Rec]:
    """Read the live waypoints of a queue.

    Returns:
        the waypoints.

    """
    doc = cast("Rec", json.loads(path.read_text(encoding="utf-8")))
    return cast("list[Rec]", doc["waypoints"])


def test_the_title_starts_with_the_symbol_and_gate_and_is_clipped() -> None:
    """The prefix is the idempotency key, and a long closes_by stays under the bundled limit."""
    That(closure.prefix("W9", "observable")).equals("W9 observable: ")
    short = closure.title_for("W9", "coverable", "name a\n finite  source")
    That(short).equals("W9 coverable: name a finite source")
    long = closure.title_for("W9", "coverable", "x" * 500)
    That(len(long)).equals(closure.TITLE_CHARS)
    needed(long.startswith("W9 coverable: "))
    needed(long.endswith("…"))


def test_the_entry_at_a_gate_is_found_and_a_missing_one_is_refused() -> None:
    """Only a gate the verdict has residue at can be minted for."""
    residue: list[Rec] = [{"gate": "observable", "closes_by": "a"}, {"gate": "coverable"}]
    That(closure.entry_at(residue, "coverable")).equals({"gate": "coverable"})
    with pytest.raises(RefusedError, match="no residue at reachable"):
        closure.entry_at(residue, "reachable")


def test_an_existing_card_is_found_by_cause_and_title_prefix() -> None:
    """Only a live waypoint caused by the symbol with the gate's prefix counts as the card."""
    state = validate(
        {
            "counter": 4,
            "waypoints": [
                {**_WAYPOINT, "symbol": "W2", "caused_by": "W1", "title": "W1 coverable: x"},
                {**_WAYPOINT, "symbol": "W3", "caused_by": "W9", "title": "W1 observable: y"},
                {**_WAYPOINT, "symbol": "W4", "caused_by": "W1", "title": "W1 observable: z"},
            ],
            "residue": [],
        },
        _STATE_PATH,
    )
    That(closure.existing(state, "W1", "coverable")).equals("W2")
    That(closure.existing(state, "W1", "observable")).equals("W4")
    That(closure.existing(state, "W1", "reachable")).is_same(None)


def test_minting_creates_one_claimable_card_caused_by_the_waypoint(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The real policy's closes_by becomes the card's title and next step, with the touches."""
    path = _queue(tmp_path)
    That(_mint(path, tmp_path, "W1", "coverable")).equals(cli.EXIT_OK)
    Having(capsys.readouterr().out).contains("W1 coverable: minting a card for:")
    card = _live(path)[-1]
    That(card["symbol"]).equals("W2")
    That(card["title"]).equals(f"W1 coverable: {_CLOSES}")
    That((card["next_bounded_step"], card["caused_by"])).equals((_CLOSES, "W1"))
    That(card["touches"]).equals(["pin", "gate"])
    That(card["status"]).equals("ready")
    ledger = store.sibling(path, store.LEDGER).read_text(encoding="utf-8")
    Having(ledger).contains("W2")
    Having(ledger).contains("minted")


def test_a_rerun_finds_the_card_and_mints_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """One card per waypoint and gate: the second call names the first and changes nothing."""
    path = _queue(tmp_path)
    That(_mint(path, tmp_path, "W1", "coverable")).equals(cli.EXIT_OK)
    capsys.readouterr()
    before = path.read_text(encoding="utf-8")
    That(_mint(path, tmp_path, "W1", "coverable")).equals(cli.EXIT_OK)
    Having(capsys.readouterr().out).contains("already minted as W2")
    That(path.read_text(encoding="utf-8")).equals(before)


def test_an_entry_that_names_a_closes_ref_mints_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A deferral that already cites the card that closes it points at a card that exists."""
    deferral = {
        "gate": "coverable",
        "reference_arm": "host:luthen",
        "what": "population is unbounded",
        "closes_by": "name a finite source",
        "closes_ref": "W9",
    }
    # W5 has no population, so the policy derives its own coverable entry too: the cited card
    # closes the gap for both, and the derived entry does not draw a duplicate.
    path = _queue(tmp_path, {**_WAYPOINT, "symbol": "W2", "deferred": [deferral]})
    That(_mint(path, tmp_path, "W2", "coverable")).equals(cli.EXIT_OK)
    Having(capsys.readouterr().out).contains("closes_ref W9 already names the card")
    That(len(_live(path))).equals(len(("W1", "W2")))


def test_no_residue_at_the_gate_or_a_symbol_not_live_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Nothing is minted for a gate the waypoint has no gap at, or for an unknown waypoint."""
    path = _queue(tmp_path)
    That(_mint(path, tmp_path, "W1", "reachable")).equals(cli.EXIT_REFUSED)
    That(_mint(path, tmp_path, "W77", "coverable")).equals(cli.EXIT_REFUSED)
    That(len(_live(path))).equals(1)
    That(capsys.readouterr().err.count("not minted")).equals(len(("gate", "symbol")))


def test_nothing_is_minted_unjudged(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without the pinned opa the residue cannot be known, so the command is exit 2."""
    path = _queue(tmp_path)
    monkeypatch.setenv(opa_eval.OPA_ENV, str(tmp_path / "absent"))
    That(_mint(path, tmp_path, "W1", "coverable")).equals(cli.EXIT_REFUSED)
    Having(capsys.readouterr().err).contains("not minted")
    That(len(_live(path))).equals(1)
