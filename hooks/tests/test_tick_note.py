# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for the tick reading a landing is told, and for `fresh`, now beside it (W2850)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from mikemol.expect import Having, That, holds, needed

from mikemol.hooks.ticklock import (
    LOCK_STALE_S,
    HostLock,
    TickState,
    fresh,
    tick_line,
    tick_reading,
)

if TYPE_CHECKING:
    from pathlib import Path

NOW = datetime(2026, 11, 29, 12, 0, 0, tzinfo=UTC)
STAMP = "%Y-%m-%dT%H:%M:%SZ"
REPO = "demo"


def _queue(path: Path, lock: dict[str, str] | None) -> Path:
    """Write a queue file whose only content is the given lock record.

    Returns:
        `path`.

    """
    doc: dict[str, dict[str, str] | None] = {"lock": lock}
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def _held(age_s: int) -> dict[str, str]:
    """Spell a lock held by one session, taken `age_s` seconds before NOW.

    Returns:
        the lock record.

    """
    taken = (NOW - timedelta(seconds=age_s)).strftime(STAMP)
    return {"holder": "github-b3", "taken_at": taken}


def test_a_recorded_holder_reads_as_held_whatever_the_age_of_its_stamp(tmp_path: Path) -> None:
    """The note has no clock: a young, an old and a stampless lock are all HELD by their holder."""
    for index, record in enumerate(
        (
            _held(60),
            _held(LOCK_STALE_S * 10),
            {"holder": "github-b3", "taken_at": "garbage"},
            {"holder": "github-b3"},
        )
    ):
        reading = tick_reading(_queue(tmp_path / f"q{index}.json", record))
        That(reading.state).is_same(TickState.HELD)
        That(reading.who).equals("github-b3")


def test_a_lock_with_no_holder_reads_as_free(tmp_path: Path) -> None:
    """No holder is a readable fact: FREE, no name, and the line says the lock is free."""
    reading = tick_reading(_queue(tmp_path / "q.json", None))
    That(reading.state).is_same(TickState.FREE)
    holds(not reading.who)
    Having(tick_line(reading, REPO)).contains("no open tick on demo")
    Having(tick_line(reading, REPO)).contains("the tick lock is free")


def test_an_unreadable_queue_is_its_own_state_and_never_no_tick(tmp_path: Path) -> None:
    """A missing queue is an absent reading: UNREAD, said as "not checked", never "no tick"."""
    reading = tick_reading(tmp_path / "no-such-queue.json")
    That(reading.state).is_same(TickState.UNREAD)
    Having(tick_line(reading, REPO)).contains("not checked")
    Having(tick_line(reading, REPO)).lacks("no open tick")


def test_every_state_has_its_own_line(tmp_path: Path) -> None:
    """The three states are a closed set: each spells a line, and the lines differ."""
    readings = (
        tick_reading(_queue(tmp_path / "a.json", _held(60))),
        tick_reading(_queue(tmp_path / "b.json", None)),
        tick_reading(tmp_path / "missing.json"),
    )
    That({r.state for r in readings}).equals(set(TickState))
    lines = [tick_line(r, REPO) for r in readings]
    That(len(set(lines))).equals(len(TickState))
    Having(lines[0]).contains("held on demo by github-b3")


def test_the_bound_is_exclusive_at_exactly_the_stale_age() -> None:
    """`fresh`, moved here unchanged: one second under the bound is fresh, the bound is not."""
    under = HostLock("github-b3", _held(LOCK_STALE_S - 1)["taken_at"])
    at = HostLock("github-b3", _held(LOCK_STALE_S)["taken_at"])
    needed(fresh(under, NOW))
    holds(not fresh(at, NOW))
