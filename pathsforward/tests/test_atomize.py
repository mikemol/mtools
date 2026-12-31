# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for ATOMIZE: a top waypoint an earlier tick already advanced is flagged to split."""

from __future__ import annotations

from mikemol.expect import That

from mikemol.pathsforward.atomize import advances, atomize
from mikemol.pathsforward.ledger import Entry, Parsed, Unparsed, parse

_STAMP = "2026-09-27T12:00:00Z"
_TWO = 2


def _tick(symbol: str, outcome: str = "advanced", kind: str = "tick") -> Parsed:
    return Parsed(_STAMP, Entry(kind, symbol, outcome, "unblock", "note"))


def test_a_top_waypoint_advanced_last_tick_is_flagged() -> None:
    """The ready top waypoint, advanced by one earlier tick, is flagged; k is that one advance."""
    waypoints: list[dict[str, object]] = [{"symbol": "W7", "status": "ready"}]
    That(atomize(waypoints, [_tick("W7")])).equals("ATOMIZE W7 (advanced 1 times without landing)")


def test_a_top_waypoint_never_advanced_is_not_flagged() -> None:
    """A fresh top waypoint owes work, not a split: no line."""
    waypoints: list[dict[str, object]] = [{"symbol": "W7", "status": "ready"}]
    That(atomize(waypoints, [_tick("W3")])).is_same(None)


def test_a_mint_is_not_an_advance() -> None:
    """The `minted` line --add writes does not count, or every new waypoint would flag at once."""
    waypoints: list[dict[str, object]] = [{"symbol": "W7", "status": "ready"}]
    That(atomize(waypoints, [_tick("W7", outcome="minted")])).is_same(None)


def test_an_interrupt_counts_like_a_tick() -> None:
    """Work done out of band on a symbol invocation advanced the item just the same."""
    That(advances("W7", [_tick("W7", kind="interrupt"), _tick("W7")])).equals(_TWO)


def test_other_kinds_and_unparsed_lines_never_count() -> None:
    """A hash or lock line, and a legacy line the reader could not parse, advance nothing."""
    entries: list[Parsed | Unparsed] = [
        _tick("W7", kind="hash"),
        Unparsed("free text about W7", "legacy"),
    ]
    That(advances("W7", entries)).equals(0)


def test_only_the_top_is_judged() -> None:
    """A waypoint below the top is not flagged even when it was advanced: one split per tick."""
    waypoints: list[dict[str, object]] = [
        {"symbol": "W7", "status": "ready"},
        {"symbol": "W8", "status": "ready"},
    ]
    That(atomize(waypoints, [_tick("W8")])).is_same(None)


def test_nothing_workable_means_no_line() -> None:
    """With every waypoint blocked there is no top to split; the idle path owes nudges instead."""
    waypoints: list[dict[str, object]] = [{"symbol": "W7", "status": "blocked"}]
    That(atomize(waypoints, [_tick("W7")])).is_same(None)


def test_it_reads_a_real_ledger_line() -> None:
    """A line as `--ledger` writes it parses and counts: the witness is the on-disk format."""
    raw = f'{_STAMP}  tick  W7   advanced  unblock   "step one"'
    waypoints: list[dict[str, object]] = [{"symbol": "W7", "status": "working"}]
    That(atomize(waypoints, [parse(raw)])).equals("ATOMIZE W7 (advanced 1 times without landing)")


def test_k_counts_advances_not_ticks_spent_on_top() -> None:
    """W112's shape: four advances spread between other work read four, not six (W188 defect 1)."""
    entries: list[Parsed | Unparsed] = [
        _tick("W112"),
        _tick("W3"),
        _tick("W112"),
        _tick("W5"),
        _tick("W112"),
        _tick("W112"),
    ]
    waypoints: list[dict[str, object]] = [{"symbol": "W112", "status": "working"}]
    That(atomize(waypoints, entries)).equals("ATOMIZE W112 (advanced 4 times without landing)")


def test_performing_the_split_resets_the_count() -> None:
    """An `atomized` line is not an advance and zeroes what came before (W188 defect 2).

    ⚑ BOTH ARMS: right after the split there is no line; one more advance brings it back at 1.
    """
    waypoints: list[dict[str, object]] = [{"symbol": "W7", "status": "ready"}]
    split: list[Parsed | Unparsed] = [_tick("W7"), _tick("W7"), _tick("W7", outcome="atomized")]
    That(advances("W7", split)).equals(0)
    That(atomize(waypoints, split)).is_same(None)
    That(atomize(waypoints, [*split, _tick("W7")])).equals(
        "ATOMIZE W7 (advanced 1 times without landing)"
    )


def test_another_symbols_split_does_not_reset_this_one() -> None:
    """The reset is per symbol: W8's split leaves W7's advances standing."""
    entries: list[Parsed | Unparsed] = [_tick("W7"), _tick("W8", outcome="atomized"), _tick("W7")]
    That(advances("W7", entries)).equals(_TWO)


def _tick_at(stamp: str, symbol: str = "W7") -> Parsed:
    return Parsed(stamp, Entry("tick", symbol, "advanced", "unblock", "note"))


def test_a_landing_resets_the_count_and_only_that_cards_landing_does() -> None:
    """W2170: three advances, a landing between the second and third: one counts; W8's does not."""
    waypoints: list[dict[str, object]] = [{"symbol": "W7", "status": "ready"}]
    entries: list[Parsed | Unparsed] = [
        _tick_at("2026-10-30T01:00:00Z"),
        _tick_at("2026-10-30T02:00:00Z"),
        _tick_at("2026-10-30T04:00:00Z"),
    ]
    landed = {"W7": "2026-10-30T03:00:00Z", "W8": "2026-10-30T09:00:00Z"}
    That(advances("W7", entries, None, landed)).equals(1)
    That(advances("W7", entries, None, {"W8": "2026-10-30T09:00:00Z"})).equals(len(entries))
    That(advances("W7", entries)).equals(len(entries))
    expected = "ATOMIZE W7 (advanced 1 times without landing)"
    That(atomize(waypoints, entries, landed_at=landed)).equals(expected)
    That(atomize(waypoints, [_tick_at("2026-10-30T02:00:00Z")], landed_at=landed)).is_same(None)


def test_an_advance_stamped_when_the_card_landed_is_spent() -> None:
    """Equal-or-before: an advance at the landing's own second is not counted."""
    entries: list[Parsed | Unparsed] = [_tick_at("2026-10-30T03:00:00Z")]
    That(advances("W7", entries, None, {"W7": "2026-10-30T03:00:00Z"})).equals(0)
