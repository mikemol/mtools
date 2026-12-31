# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `liveness.held`: a fresh tick lock or an open gate-red card keeps a flush away.

W1098. ⚑ THE REPO WITH NEITHER IS THE POSITIVE CONTROL: it is read by the same walk and is not
held, so the held repos are held for their lock or their card and not because every queue is.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from mikemol.expect import That, holds

from mikemol.katas import liveness

if TYPE_CHECKING:
    from pathlib import Path

_NOW = datetime(2026, 10, 13, 12, 0, tzinfo=UTC)
_FRESH = "2026-10-13T11:45:00Z"
_STALE = "2026-10-13T10:00:00Z"
_RED_TITLE = "mtools commit gate is red: the suite times out"


def _queue(root: Path, repo: str, body: dict[str, object]) -> None:
    path = root / repo / liveness.QUEUE
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(body), encoding="utf-8")


def _card(title: str, status: str) -> dict[str, object]:
    return {"symbol": "W1", "title": title, "status": status}


def _held(root: Path, *repos: str) -> frozenset[str]:
    return liveness.held(root, repos, _NOW)


def test_a_fresh_tick_lock_holds_the_repo_and_an_unheld_repo_is_not(tmp_path: Path) -> None:
    """The positive control: the lock-free repo beside it is read the same way and goes free."""
    _queue(tmp_path, "busy", {"lock": {"holder": "s1", "taken_at": _FRESH}, "waypoints": []})
    _queue(tmp_path, "quiet", {"lock": None, "waypoints": []})
    That(_held(tmp_path, "busy", "quiet")).equals(frozenset({"busy"}))


def test_a_stale_lock_does_not_hold_the_repo(tmp_path: Path) -> None:
    """Older than the window the holder is taken to be dead: the loop's own takeover rule."""
    _queue(tmp_path, "old", {"lock": {"holder": "s1", "taken_at": _STALE}, "waypoints": []})
    That(_held(tmp_path, "old")).equals(frozenset())


def test_a_lock_with_no_holder_or_an_unreadable_time_holds_nothing(tmp_path: Path) -> None:
    """An empty holder and a garbled stamp are no claim."""
    _queue(tmp_path, "empty", {"lock": {"holder": "", "taken_at": _FRESH}, "waypoints": []})
    _queue(tmp_path, "garbled", {"lock": {"holder": "s1", "taken_at": "soon"}, "waypoints": []})
    That(_held(tmp_path, "empty", "garbled")).equals(frozenset())


def test_an_open_gate_red_card_holds_the_repo_and_a_done_one_does_not(tmp_path: Path) -> None:
    """The card holds the flush while it is open and releases it when it is done or dropped."""
    _queue(tmp_path, "red", {"waypoints": [_card(_RED_TITLE, "ready")]})
    _queue(tmp_path, "fixed", {"waypoints": [_card(_RED_TITLE, "done")]})
    _queue(tmp_path, "gone", {"waypoints": [_card(_RED_TITLE, "dropped")]})
    That(_held(tmp_path, "red", "fixed", "gone")).equals(frozenset({"red"}))


def test_an_unrelated_open_card_does_not_hold_the_repo(tmp_path: Path) -> None:
    """Only the gate-red words hold it."""
    _queue(tmp_path, "plain", {"waypoints": [_card("add a flag", "ready")]})
    That(_held(tmp_path, "plain")).equals(frozenset())


def test_a_missing_or_malformed_queue_holds_nothing(tmp_path: Path) -> None:
    """No queue, a non-object queue and a non-list card set are no claim, and none raises."""
    (tmp_path / "bare").mkdir()
    path = tmp_path / "array" / liveness.QUEUE
    path.parent.mkdir(parents=True)
    path.write_text("[1]", encoding="utf-8")
    _queue(tmp_path, "odd", {"lock": "x", "waypoints": "y"})
    That(_held(tmp_path, "bare", "array", "odd")).equals(frozenset())


_NOW_NS = int(_NOW.timestamp() * 1e9)
_BOUND_S = 900.0


def _beat(git_dir: Path, text: str) -> None:
    path = git_dir / "mtools" / "heartbeat"
    path.parent.mkdir(parents=True)
    path.write_text(text, encoding="utf-8")


def _stamped(*, at_ns: object) -> str:
    body: dict[str, object] = {"tool": "Bash", "at_ns": at_ns}
    return json.dumps(body)


def _beat_at(seconds_before: float) -> str:
    return _stamped(at_ns=_NOW_NS - int(seconds_before * 1e9))


def _fresh(git_dir: Path, now_ns: int = _NOW_NS) -> bool:
    return liveness.beat_is_fresh(git_dir, now_ns, _BOUND_S)


def test_a_beat_younger_than_the_bound_is_fresh_and_an_older_one_is_not(tmp_path: Path) -> None:
    """W3405: a live session leaves <git dir>/mtools/heartbeat; its age decides."""
    _beat(tmp_path / "fresh", _beat_at(100))
    _beat(tmp_path / "stale", _beat_at(2000))
    holds(_fresh(tmp_path / "fresh"))
    holds(not _fresh(tmp_path / "stale"))


def test_a_beat_at_the_bound_is_fresh_and_one_nanosecond_past_it_is_not(tmp_path: Path) -> None:
    """The boundary belongs to fresh, as the tick lock's window does."""
    _beat(tmp_path / "edge", _beat_at(_BOUND_S))
    _beat(tmp_path / "past", _stamped(at_ns=_NOW_NS - int(_BOUND_S * 1e9) - 1))
    holds(_fresh(tmp_path / "edge"))
    holds(not _fresh(tmp_path / "past"))


def test_a_missing_unreadable_or_malformed_beat_is_not_fresh(tmp_path: Path) -> None:
    """No file, not JSON, not an object, no at_ns and a non-integer at_ns are no claim."""
    (tmp_path / "none").mkdir()
    cases = {
        "junk": "not json",
        "array": "[1]",
        "absent": '{"tool": "Bash"}',
        "text": _stamped(at_ns="soon"),
        "flag": _stamped(at_ns=True),
    }
    for name, text in cases.items():
        _beat(tmp_path / name, text)
    for name in ("none", *cases):
        holds(not _fresh(tmp_path / name))
    # A boolean is an int in Python: at `now` one nanosecond after the epoch, `true` would read
    # as a beat taken this instant, so only the explicit refusal keeps it out.
    holds(not _fresh(tmp_path / "flag", 1))


def test_a_future_dated_beat_reads_as_fresh(tmp_path: Path) -> None:
    """Clock skew must not release a repo whose session is beating."""
    _beat(tmp_path / "skew", _beat_at(-300))
    holds(_fresh(tmp_path / "skew"))


def test_a_fresh_beat_holds_a_lockless_repo_and_a_stale_one_does_not(tmp_path: Path) -> None:
    """The positive control is the repo beside it with the same quiet queue and an old beat."""
    _queue(tmp_path, "beating", {"lock": None, "waypoints": []})
    _queue(tmp_path, "idle", {"lock": None, "waypoints": []})
    _beat(tmp_path / "beating" / ".git", _beat_at(60))
    _beat(tmp_path / "idle" / ".git", _beat_at(5000))
    That(_held(tmp_path, "beating", "idle")).equals(frozenset({"beating"}))


def test_a_beating_repo_with_no_readable_queue_is_still_held(tmp_path: Path) -> None:
    """The beat is its own record: a repo with no queue file is held while its session beats."""
    _beat(tmp_path / "noqueue" / ".git", _beat_at(10))
    That(_held(tmp_path, "noqueue")).equals(frozenset({"noqueue"}))
