# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The `touched` selector of --update-many names the cards this session's current tick wrote."""

import json
from pathlib import Path
from typing import cast

import pytest
from mikemol.expect import That

from mikemol.pathsforward import bulkblock, cli, ledger
from mikemol.pathsforward.model import RefusedError

_MINE = "11111111-1111-4111-8111-111111111111"
_PEER = "22222222-2222-4222-8222-222222222222"
_BLOCK = ("--status", "blocked", "--blocked-on", "W9", "--blocked-kind", "agent", "--write")


def _row(kind: str, symbol: str, session: str, minute: int) -> str:
    entry = ledger.Entry(kind, symbol, "ok", "writer", "a line", "", session)
    return ledger.line(entry, f"2026-12-24T09:{minute:02d}:00Z")


def _queue(tmp_path: Path, rows: list[str]) -> Path:
    state = tmp_path / "repo" / ".claude" / "paths-forward.json"
    state.parent.mkdir(parents=True)
    cards = [{"symbol": f"W{n}", "title": f"card {n}", "status": "ready"} for n in range(1, 6)]
    cards.append({"symbol": "W9", "title": "the card they wait on", "status": "ready"})
    doc: dict[str, object] = {"counter": 9, "waypoints": cards, "residue": []}
    state.write_text(json.dumps(doc), encoding="utf-8")
    state.with_suffix(".ledger").write_text("\n".join(rows) + "\n", encoding="utf-8")
    return state


def _status(state: Path) -> dict[str, str]:
    doc = cast("dict[str, list[dict[str, object]]]", json.loads(state.read_text(encoding="utf-8")))
    return {str(w["symbol"]): str(w["status"]) for w in doc["waypoints"]}


def _touch(state: Path, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    monkeypatch.setenv(ledger.SESSION_ENV, _MINE)
    argv = ["--state", str(state), "--update-many", "touched", *_BLOCK]
    That(cli.main(argv)).equals(0)
    return [s for s, status in _status(state).items() if status == "blocked"]


def test_a_tick_that_wrote_three_cards_selects_exactly_those_three(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The three cards the session wrote since its last tick line, and no other card."""
    rows = [
        _row("tick", "W5", _MINE, 1),
        _row("status", "W1", _MINE, 2),
        _row("update", "W2", _MINE, 3),
        _row("update", "W2", _MINE, 4),
        _row("interrupt", "W3", _MINE, 5),
    ]
    That(_touch(_queue(tmp_path, rows), monkeypatch)).equals(["W1", "W2", "W3"])


def test_a_tick_that_wrote_no_card_selects_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A tick line is the last line: nothing was touched since it, so nothing is selected."""
    rows = [_row("status", "W1", _MINE, 1), _row("tick", "W1", _MINE, 2)]
    That(_touch(_queue(tmp_path, rows), monkeypatch)).equals([])


def test_cards_written_before_the_sessions_last_tick_line_are_not_selected() -> None:
    """The window opens at the last tick line, not the first."""
    rows = [
        _row("status", "W1", _MINE, 1),
        _row("tick", "W1", _MINE, 2),
        _row("status", "W2", _MINE, 3),
        _row("tick", "W2", _MINE, 4),
        _row("status", "W4", _MINE, 5),
    ]
    got = bulkblock.touched_by([ledger.parse(r) for r in rows], _MINE)
    That(got).equals(("W4",))


def test_a_peers_lines_neither_count_nor_end_the_window() -> None:
    """A peer's tick line does not cut this session's window, and its cards are not mine."""
    rows = [
        _row("status", "W1", _MINE, 1),
        _row("tick", "W3", _PEER, 2),
        _row("status", "W3", _PEER, 3),
        _row("status", "W2", _MINE, 4),
    ]
    got = bulkblock.touched_by([ledger.parse(r) for r in rows], _MINE)
    That(got).equals(("W1", "W2"))


def test_with_no_session_touched_refuses_and_names_why() -> None:
    """No session id: a tick's cards cannot be told from a peer's, so the selector refuses."""
    rows = [_row("tick", "W1", _MINE, 1), _row("status", "W2", _PEER, 2)]
    with pytest.raises(RefusedError, match=r"touched needs a session id"):
        bulkblock.touched_by([ledger.parse(r) for r in rows], "")


def test_with_no_session_in_the_environment_the_write_changes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Two sessions' lines, no session set: --update-many touched --write refuses, byte for byte.

    The queue file and the ledger are the same bytes after, and the exit is the refused code.
    """
    rows = [_row("status", "W1", _MINE, 1), _row("status", "W2", _PEER, 2)]
    state = _queue(tmp_path, rows)
    ledger_file = state.with_suffix(".ledger")
    before = (state.read_bytes(), ledger_file.read_bytes())
    monkeypatch.delenv(ledger.SESSION_ENV, raising=False)
    argv = ["--state", str(state), "--update-many", "touched", *_BLOCK]
    That(cli.main(argv)).equals(cli.EXIT_REFUSED)
    That((state.read_bytes(), ledger_file.read_bytes())).equals(before)


def test_a_card_written_twice_is_named_once_in_the_order_first_seen() -> None:
    """Two lines for W2 and one for W1: each card once, W2 first as the ledger names it."""
    rows = [_row("status", "W2", _MINE, 1), _row("update", "W1", _MINE, 2)]
    rows.append(_row("update", "W2", _MINE, 3))
    That(bulkblock.touched_by([ledger.parse(r) for r in rows], _MINE)).equals(("W2", "W1"))


def test_a_line_naming_no_card_or_another_repo_is_not_a_card() -> None:
    """The no-symbol marker and a cited repo:W<n> are not cards of this queue."""
    rows = [_row("note", "--", _MINE, 1), _row("note", "other:W7", _MINE, 2)]
    That(bulkblock.touched_by([ledger.parse(r) for r in rows], _MINE)).equals(())


def test_a_legacy_line_that_does_not_parse_is_skipped() -> None:
    """An unparsed line is data and names no card."""
    rows = [ledger.parse("free text with no columns"), ledger.parse(_row("status", "W1", _MINE, 1))]
    That(bulkblock.touched_by(rows, _MINE)).equals(("W1",))


def test_a_touched_card_that_left_the_queue_is_dropped_from_the_selection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The selector expands to cards the queue still holds, W77 having been dropped."""
    rows = [_row("status", "W77", _MINE, 1), _row("status", "W1", _MINE, 2)]
    That(_touch(_queue(tmp_path, rows), monkeypatch)).equals(["W1"])


def test_the_call_leaves_a_peers_cards_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Through the CLI: the session id of the environment filters the ledger's lines."""
    rows = [_row("status", "W1", _MINE, 1), _row("status", "W2", _PEER, 2)]
    That(_touch(_queue(tmp_path, rows), monkeypatch)).equals(["W1"])


def test_a_queue_with_no_ledger_has_touched_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No ledger file: the selector is empty and the call still succeeds."""
    state = _queue(tmp_path, [_row("status", "W1", _MINE, 1)])
    state.with_suffix(".ledger").unlink()
    That(_touch(state, monkeypatch)).equals([])
