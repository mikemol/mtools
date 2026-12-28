# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""A new publication wakes on a worked card's membership or a displaced head, else not (W3359)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from mikemol.expect import Having, That, holds, needed, present

from mikemol.hooks import round_wake, round_wire, watchdog

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    import pytest

    from mikemol.hooks.heartbeat import Beat

_NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)


def _publish(tmp_path: Path, minute: int, *symbols: str) -> None:
    rows = "".join(
        f'{{"repo": "mtools", "symbol": "{s}", "rank": "{n}", "salience": "1"}}\n'
        for n, s in enumerate(symbols, start=1)
    )
    head = f'{{"as_of": "2026-12-04T11:{minute:02d}:00Z"}}\n'
    (tmp_path / "round.json").write_text(head + rows, encoding="utf-8")


def _publish_others(tmp_path: Path, minute: int) -> None:
    # A round that names another repository and not this one: nemik leaves out a repository with
    # no ready card, so this is what a publication looks like while this one has none.
    row = '{"repo": "nemik", "symbol": "W9", "rank": "1", "salience": "1"}\n'
    head = f'{{"as_of": "2026-12-04T11:{minute:02d}:00Z"}}\n'
    (tmp_path / "round.json").write_text(head + row, encoding="utf-8")


def _queue(tmp_path: Path, **status: str) -> None:
    cards = [{"symbol": s, "status": v} for s, v in status.items()]
    doc: dict[str, object] = {"waypoints": cards}
    path = tmp_path / "mtools" / ".claude"
    path.mkdir(parents=True, exist_ok=True)
    (path / "paths-forward.json").write_text(json.dumps(doc), encoding="utf-8")


def _wake(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> round_wake.RoundWake:
    monkeypatch.setenv(round_wire.ENV, str(tmp_path / "round.json"))
    return round_wake.RoundWake(tmp_path / "mtools", lambda: _NOW)


def test_a_worked_card_leaving_the_round_wakes_once_naming_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Plant (a): the first publication is remembered; the next names the card that left."""
    wake = _wake(tmp_path, monkeypatch)
    _queue(tmp_path, W1="ready", W7="working")
    _publish(tmp_path, 1, "W7", "W1")
    holds(not wake())
    _publish(tmp_path, 9, "W1")
    That(wake()).equals("round 2026-12-04T11:09:00+00:00: W7 left the round")
    holds(not wake())
    _publish(tmp_path, 17, "W7", "W1")
    needed(wake().endswith("W7 entered the round"))


def test_an_outranked_head_wakes_naming_both_and_a_reorder_below_it_does_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Plants (b) and the non-wake: only the head of the ready list counts."""
    wake = _wake(tmp_path, monkeypatch)
    _queue(tmp_path, W1="ready", W2="ready", W3="ready")
    _publish(tmp_path, 1, "W1", "W2", "W3")
    holds(not wake())
    _publish(tmp_path, 9, "W1", "W3", "W2")
    holds(not wake())
    _publish(tmp_path, 17, "W2", "W1", "W3")
    needed(wake().endswith("ready head W1 -> W2"))


def test_both_changes_in_one_publication_make_one_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Coalesced: a card leaving and a displaced head are one wake."""
    wake = _wake(tmp_path, monkeypatch)
    _queue(tmp_path, W1="ready", W2="ready", W7="working")
    _publish(tmp_path, 1, "W7", "W1", "W2")
    holds(not wake())
    _publish(tmp_path, 9, "W2", "W1")
    needed(wake().endswith("W7 left the round; ready head W1 -> W2"))


def test_the_sessions_own_acts_do_not_wake_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Taking the head, its entering, and closing it are silent, a head from none too."""
    wake = _wake(tmp_path, monkeypatch)
    _queue(tmp_path, W1="ready", W2="ready", W9="ready")
    _publish(tmp_path, 1, "W1", "W2")
    holds(not wake())
    _queue(tmp_path, W1="working", W2="ready", W9="working")
    _publish(tmp_path, 9, "W1", "W9", "W2")
    holds(not wake())
    _queue(tmp_path, W2="blocked")
    _publish(tmp_path, 17)
    holds(not wake())
    _queue(tmp_path, W2="ready")
    _publish(tmp_path, 25, "W2")
    holds(not wake())
    holds(not wake.said)


def test_a_queue_change_under_the_same_publication_is_not_compared(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only a new publication wakes: the queue moving between polls is the session's own."""
    wake = _wake(tmp_path, monkeypatch)
    _queue(tmp_path, W1="ready", W2="ready")
    _publish(tmp_path, 1, "W2")
    holds(not wake())
    _publish(tmp_path, 1, "W1", "W2")
    holds(not wake())
    _publish(tmp_path, 9, "W1", "W2")
    needed(wake().endswith("ready head W2 -> W1"))
    needed(wake.said.endswith("ready head W2 -> W1"))


def test_an_unreadable_or_stale_input_changes_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No file, a stale round and an unstamped one are no reading."""
    wake = _wake(tmp_path, monkeypatch)
    holds(not wake())
    _queue(tmp_path, W1="ready")
    _publish(tmp_path, 1, "W1")
    root = tmp_path / "mtools"
    present(round_wake.reading(root, _NOW))
    That(round_wake.reading(root, _NOW + timedelta(hours=9))).is_same(None)
    (tmp_path / "round.json").write_text("{}", encoding="utf-8")
    That(round_wake.reading(root, _NOW)).is_same(None)
    (tmp_path / "round.json").unlink()
    That(round_wake.reading(root, _NOW)).is_same(None)


def test_a_round_that_does_not_name_the_repository_is_no_reading(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W4061: the same worked cards published again around a round without the repository.

    nemik leaves out a repository with no ready card, so its worked cards are not "out of the
    round" in that publication: they are unlisted. The membership before and after is the same,
    and a card that really left still wakes.
    """
    wake = _wake(tmp_path, monkeypatch)
    _queue(tmp_path, W1="working", W2="working", W3="working")
    _publish(tmp_path, 1, "W1", "W2", "W3")
    holds(not wake())
    _publish_others(tmp_path, 9)
    holds(not wake())
    _publish(tmp_path, 17, "W1", "W2", "W3")
    holds(not wake())
    holds(not wake.said)
    _publish(tmp_path, 25, "W1", "W2")
    needed(wake().endswith("W3 left the round"))


def test_a_watch_started_on_a_round_without_the_repository_baselines_the_first_that_names_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W4061: the first publication that lists the repository is the baseline, not an entering."""
    wake = _wake(tmp_path, monkeypatch)
    _queue(tmp_path, W1="working", W2="working", W3="working")
    _publish_others(tmp_path, 1)
    holds(not wake())
    _publish(tmp_path, 9, "W1", "W2", "W3")
    holds(not wake())
    _publish(tmp_path, 17, "W1", "W2", "W3")
    holds(not wake())
    _publish(tmp_path, 25, "W1", "W2", "W3", "W4")
    holds(not wake())
    _publish(tmp_path, 33, "W1", "W3")
    needed(wake().endswith("W2 left the round"))


def _watch_over(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, later: Sequence[tuple[int, tuple[str, ...]]]
) -> int:
    """Run the watch, publishing each of `later` as the watch sleeps, after the first round.

    Returns:
        the exit code: EXIT_IDLE for a wake, 0 once the parent is gone.

    """
    wake = _wake(tmp_path, monkeypatch)
    pending = iter(later)

    def no_beat() -> Beat | None:
        return None

    def publish_next(_seconds: float) -> None:
        step = next(pending, None)
        if step is not None:
            _publish(tmp_path, step[0], *step[1])

    lives = iter([True] * (len(later) + 2))
    seams: watchdog.Seams = (
        no_beat,
        lambda: 0,
        lambda: 0,
        publish_next,
        lambda: next(lives, False),
    )
    return watchdog.watch(seams, lambda _beat: 1e9, 1.0, exits=watchdog.Exits(wake=wake))


def test_the_watch_restarted_on_a_round_that_is_published_again_does_not_exit_8(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W4061: three worked cards, the round re-published with a new stamp and again without them.

    The watch stays up through every publication that keeps the membership, and exits 8 for the
    one that changes it.
    """
    _queue(tmp_path, W1="working", W2="working", W3="working")
    _publish(tmp_path, 1, "W1", "W2", "W3")
    same = [(9, ("W1", "W2", "W3")), (17, ("W1", "W2", "W3")), (25, ("W1", "W2", "W3"))]
    That(_watch_over(tmp_path, monkeypatch, same)).equals(0)
    _publish(tmp_path, 1, "W1", "W2", "W3")
    around = [(9, ()), (17, ("W1", "W2", "W3")), (25, ("W1", "W2", "W3"))]
    That(_watch_over(tmp_path, monkeypatch, around)).equals(0)
    _publish(tmp_path, 1, "W1", "W2", "W3")
    moved = [(9, ("W1", "W2", "W3")), (17, ("W1", "W2"))]
    That(_watch_over(tmp_path, monkeypatch, moved)).equals(watchdog.EXIT_IDLE)


def test_an_exit_for_a_changed_round_is_not_remembered_as_a_quiet_one(tmp_path: Path) -> None:
    """R912: the kept explanation names the change; a silent one keeps the quiet words."""
    watchdog.remember_exit(tmp_path, watchdog.EXIT_IDLE, "restart-cmd", None, "W7 left")
    said = watchdog.take_last(tmp_path)
    Having(said).contains("a new round publication")
    Having(said).contains("W7 left")
    Having(said).contains("restart-cmd")
    Having(said).lacks("quiet past the window")
    watchdog.remember_exit(tmp_path, watchdog.EXIT_IDLE, "restart-cmd")
    Having(watchdog.take_last(tmp_path)).contains("quiet past the window")


def test_the_watch_exits_with_the_change_before_any_silence_has_passed(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The watchdog takes the line as its wake, with the usual exit code."""

    def no_beat() -> Beat | None:
        return None

    def no_sleep(_seconds: float) -> None:
        return None

    # R912: the parent is gone after three polls, so a watch that does not end on the change
    # returns 0 and fails here instead of running on.
    lives = iter((True, True, True))
    seams: watchdog.Seams = (no_beat, lambda: 0, lambda: 0, no_sleep, lambda: next(lives, False))
    exits = watchdog.Exits(wake=lambda: "round x: W7 left the round")
    That(watchdog.watch(seams, 1.0, 1.0, exits=exits)).equals(watchdog.EXIT_IDLE)
    Having(capsys.readouterr().out).contains("mikemol-watchdog: round x: W7 left the round")
