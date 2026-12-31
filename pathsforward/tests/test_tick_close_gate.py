# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses that `--tick-close` refuses while a ready, unblocked card exists (W1203).

⚑ A TICK IS A LOOP CYCLE, NOT A CARD (operator, 2026-10-14). The close reads the queue: a ready card
that waits behind nothing refuses it, and only a NAMED block (`--blocked-by W<n>`, or `--reason`
citing a card of this queue) lets it through, and is ledgered. ⚑ THE CONTROLS ARE THE CLOSES THAT
MUST STILL WORK: an all-blocked queue, a ready card behind an open enabler, and a reason that names
no card (still refused).
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, cast

from mikemol.expect import Having, That, holds, needed

from mikemol.pathsforward import cli

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

Rec = dict[str, object]

_OK = cli.EXIT_OK
_REFUSED = cli.EXIT_REFUSED
_HOLDER = "mtools-tick-opus"


def _card(symbol: str, status: str, enables: list[str] | None = None) -> Rec:
    blocked = status == "blocked"
    return {
        "symbol": symbol,
        "title": f"t{symbol}",
        "status": status,
        "enables": enables or [],
        "blocked_on": ["operator: act x"] if blocked else [],
        "blocked_kind": "human" if blocked else None,
        "next_bounded_step": "s",
        "evidence": "done" if status == "done" else "",
        "ticks_blocked": 0,
    }


def _state(tmp_path: Path, cards: list[Rec]) -> Path:
    doc: Rec = {
        "counter": len(cards),
        "project_root": str(tmp_path),
        "waypoints": cards,
        "residue": [],
    }
    path = tmp_path / ".claude" / "paths-forward.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc), encoding="utf-8")
    That(cli.main(["--state", str(path), "--lock", _HOLDER])).equals(_OK)
    return path


def _close(path: Path, *extra: str) -> int:
    close = ["--tick-close", _HOLDER, "W1", "advanced", "unblock", "the note", *extra]
    return cli.main(["--state", str(path), *close])


def _locked(path: Path) -> bool:
    doc = cast("Rec", json.loads(path.read_text(encoding="utf-8")))
    lock = doc.get("lock")
    return isinstance(lock, dict) and bool(cast("Rec", lock).get("holder"))


def _ledger(tmp_path: Path) -> str:
    ledger = tmp_path / ".claude" / "paths-forward.ledger"
    return ledger.read_text(encoding="utf-8") if ledger.exists() else ""


def test_a_ready_unblocked_card_refuses_the_close_and_the_lock_stays_held(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Two ready cards and a bare close: refused, nothing ledgered, the lock kept, count shown."""
    path = _state(tmp_path, [_card("W1", "working"), _card("W2", "ready"), _card("W3", "ready")])
    That(_close(path)).equals(_REFUSED)
    out = capsys.readouterr().out
    Having(out).contains("ready and unblocked: 2; top: W2, W3")
    Having(out).contains("a tick is a loop cycle")
    needed(_locked(path))
    Having(_ledger(tmp_path)).lacks("the note")


def test_the_top_three_are_shown_of_many(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Five ready cards: the count is five and only the first three are named."""
    cards = [_card("W1", "working"), *[_card(f"W{n}", "ready") for n in range(2, 7)]]
    path = _state(tmp_path, cards)
    That(_close(path)).equals(_REFUSED)
    Having(capsys.readouterr().out).contains("ready and unblocked: 5; top: W2, W3, W4")


def test_an_all_blocked_queue_closes_as_before(tmp_path: Path) -> None:
    """The control: nothing ready, so the close is unchanged and the lock is released."""
    path = _state(tmp_path, [_card("W1", "working"), _card("W2", "blocked")])
    That(_close(path)).equals(_OK)
    holds(not _locked(path))
    Having(_ledger(tmp_path)).contains("the note")


def test_a_ready_card_behind_an_open_enabler_is_not_counted(tmp_path: Path) -> None:
    """The control: W2 is ready but W1 (open) enables it, so no tick can work it yet."""
    path = _state(tmp_path, [_card("W1", "working", ["W2"]), _card("W2", "ready")])
    That(_close(path)).equals(_OK)
    holds(not _locked(path))


def test_blocked_by_a_live_card_closes_and_is_ledgered(tmp_path: Path) -> None:
    """`--blocked-by W2` (not done) lets the close through, and the ledger carries it."""
    path = _state(tmp_path, [_card("W1", "working"), _card("W2", "blocked"), _card("W3", "ready")])
    That(_close(path, "--blocked-by", "W2")).equals(_OK)
    holds(not _locked(path))
    Having(_ledger(tmp_path)).contains("blocked by W2")


def test_a_reason_citing_a_card_of_the_queue_closes_and_is_ledgered(tmp_path: Path) -> None:
    """`--reason` that names W2 lets it through, and the reason is in the ledger line."""
    path = _state(tmp_path, [_card("W1", "working"), _card("W2", "blocked"), _card("W3", "ready")])
    That(_close(path, "--reason", "waiting on W2 to land")).equals(_OK)
    Having(_ledger(tmp_path)).contains("waiting on W2 to land")


def test_close_gate_says_the_verdict_and_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`--close-gate` is the read half (W1202): refused with ready cards, ok when named."""
    path = _state(tmp_path, [_card("W1", "working"), _card("W2", "ready"), _card("W3", "blocked")])
    before = path.read_text(encoding="utf-8")
    gate = ["--state", str(path), "--close-gate"]
    That(cli.main(gate)).equals(_REFUSED)
    Having(capsys.readouterr().out).contains("ready and unblocked: 1; top: W2")
    That(cli.main([*gate, "--reason", "waiting on W2"])).equals(_REFUSED)
    That(cli.main([*gate, "--reason", "waiting on W3"])).equals(_OK)
    That(cli.main([*gate, "--blocked-by", "W1"])).equals(_OK)
    That(path.read_text(encoding="utf-8")).equals(before)
    holds(not (tmp_path / ".claude" / "paths-forward.ledger").exists())


def test_a_reason_citing_the_card_just_worked_is_refused_and_a_peers_card_is_not(
    tmp_path: Path,
) -> None:
    """W1247: W1 is the card the tick worked, so a suite running for W1 is no block on W2.

    The control is the same close naming W3 (open, not worked) or a peer's `luthen:W9`, which a
    gate-running prose reason does not do.
    """
    path = _state(tmp_path, [_card("W1", "working"), _card("W2", "ready"), _card("W3", "blocked")])
    That(_close(path, "--reason", "the suite is running and the W1 commit follows it")).equals(
        _REFUSED
    )
    That(_close(path, "--blocked-by", "W1")).equals(_REFUSED)
    needed(_locked(path))
    That(_close(path, "--reason", "waiting on luthen:W9 to land")).equals(_OK)
    holds(not _locked(path))


def test_a_done_card_is_no_block_even_when_it_is_not_the_one_worked(tmp_path: Path) -> None:
    """The worked card is W1; W2 is done, so `--blocked-by W2` names nothing that is waiting."""
    path = _state(tmp_path, [_card("W1", "working"), _card("W2", "done"), _card("W3", "ready")])
    That(_close(path, "--blocked-by", "W2")).equals(_REFUSED)
    needed(_locked(path))


def test_a_reason_naming_an_open_card_other_than_the_one_worked_still_closes(
    tmp_path: Path,
) -> None:
    """The control: W3 is open and not the card worked, so citing it alongside W1 is accepted."""
    path = _state(tmp_path, [_card("W1", "working"), _card("W2", "ready"), _card("W3", "blocked")])
    That(_close(path, "--reason", "W1 gate runs; the rest waits on W3")).equals(_OK)


def test_a_reason_or_blocker_that_names_no_card_of_the_queue_is_refused(tmp_path: Path) -> None:
    """The control for the escape hatch: prose, a missing card and a done one all stay refused."""
    path = _state(tmp_path, [_card("W1", "done"), _card("W2", "ready")])
    That(_close(path, "--reason", "I am tired")).equals(_REFUSED)
    That(_close(path, "--reason", "waiting on W99")).equals(_REFUSED)
    That(_close(path, "--blocked-by", "W99")).equals(_REFUSED)
    That(_close(path, "--blocked-by", "W1")).equals(_REFUSED)
    needed(_locked(path))


def test_a_reason_saying_a_card_needs_a_fresh_session_is_refused_with_atomize(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """github-8f 2026-10-15: needing a fresh session or more context is an atomize signal.

    The close still cites an open card (W3), which would pass alone; the control is the same
    close with prose that names no such need.
    """
    path = _state(tmp_path, [_card("W1", "working"), _card("W2", "ready"), _card("W3", "blocked")])
    That(_close(path, "--reason", "W2 needs a fresh session; waits on W3")).equals(_REFUSED)
    Having(capsys.readouterr().out).contains("atomize W1")
    That(_close(path, "--reason", "more context is needed for W2 after W3")).equals(_REFUSED)
    needed(_locked(path))
    That(_close(path, "--reason", "the rest waits on W3")).equals(_OK)
    holds(not _locked(path))


def test_the_close_says_how_many_cards_the_tick_advanced(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """github-8f 2026-10-15: a one-card tick shows in its own output, and a two-card tick differs.

    The lock is taken at a stamp before any work; a card whose `last_worked` is at or after it
    counts, one worked earlier does not.
    """
    cards = [_card("W1", "working"), _card("W2", "ready"), _card("W3", "ready")]
    cards[0]["last_worked"] = "2026-10-15T10:00:00Z"
    cards[1]["last_worked"] = "2026-10-15T12:00:00Z"
    cards[2]["last_worked"] = "2026-10-14T09:00:00Z"
    path = _state(tmp_path, cards)
    doc = cast("Rec", json.loads(path.read_text(encoding="utf-8")))
    doc["lock"] = {"holder": _HOLDER, "taken_at": "2026-10-15T09:00:00Z"}
    path.write_text(json.dumps(doc), encoding="utf-8")
    gate = ["--state", str(path), "--close-gate"]
    That(cli.main(gate)).equals(_REFUSED)
    Having(capsys.readouterr().out).contains("this tick advanced 2")
    doc["lock"] = {"holder": _HOLDER, "taken_at": "2026-10-15T11:00:00Z"}
    path.write_text(json.dumps(doc), encoding="utf-8")
    That(cli.main(gate)).equals(_REFUSED)
    Having(capsys.readouterr().out).contains("this tick advanced 1")


def test_cards_worked_before_a_close_time_lock_count_from_the_last_tick_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """github-8f 2026-10-15: a host `tick end` locks at the close, so the lock time is too late.

    The ledger's last `tick` line (10:00) is when the previous tick closed. W2 was worked and W3
    dropped after it, W4 was worked before it, and the lock is only taken at 12:00: the count is
    two (a worked card and a dropped one), where counting from the lock gave zero.
    """
    cards = [_card("W1", "working"), _card("W2", "ready"), _card("W4", "ready")]
    cards[1]["last_worked"] = "2026-10-15T10:30:00Z"
    cards[2]["last_worked"] = "2026-10-15T09:00:00Z"
    path = _state(tmp_path, cards)
    doc = cast("Rec", json.loads(path.read_text(encoding="utf-8")))
    doc["residue"] = [{"symbol": "W3", "title": "t", "dropped_at": "2026-10-15T11:00:00Z"}]
    doc["lock"] = {"holder": _HOLDER, "taken_at": "2026-10-15T12:00:00Z"}
    path.write_text(json.dumps(doc), encoding="utf-8")
    ledger = tmp_path / ".claude" / "paths-forward.ledger"
    older = '2026-10-15T08:00:00Z  tick  W8  advanced  unblock  "older"\n'
    previous = '2026-10-15T10:00:00Z  tick  W9  advanced  unblock  "before"\n'
    minted = '2026-10-15T11:59:00Z  tick  W7  minted  -  "a card minted late in this tick"\n'
    ledger.write_text(older + previous + minted, encoding="utf-8")
    That(cli.main(["--state", str(path), "--close-gate"])).equals(_REFUSED)
    Having(capsys.readouterr().out).contains("this tick advanced 2")
