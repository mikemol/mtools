# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The writer leaves the session heartbeat the watchdog reads (W1484)."""

import json
import time
from pathlib import Path
from typing import cast

from mikemol.expect import That, holds, needed

from mikemol.pathsforward import beat, cli

_FIRST = 1_000_000_000
_SECOND = 3_000_000_000


def _repo(tmp_path: Path) -> Path:
    state = tmp_path / "myrepo" / ".claude" / "paths-forward.json"
    state.parent.mkdir(parents=True)
    (tmp_path / "myrepo" / ".git").mkdir()
    doc: dict[str, object] = {"counter": 0, "waypoints": []}
    state.write_text(json.dumps(doc), encoding="utf-8")
    return state


def _record(state: Path) -> dict[str, object]:
    stamp = beat.path_of(state.parent.parent / ".git")
    return cast("dict[str, object]", json.loads(stamp.read_text(encoding="utf-8")))


def test_a_beat_names_the_writer_and_keeps_the_gap_since_the_last(tmp_path: Path) -> None:
    """The record is the one the reading side parses: tool, time, and the gaps between beats."""
    state = _repo(tmp_path)
    needed(beat.try_beat(state, _FIRST))
    needed(beat.try_beat(state, _SECOND))
    want: dict[str, object] = {"tool": beat.TOOL, "at_ns": _SECOND, "gaps_ns": [_SECOND - _FIRST]}
    That(_record(state)).equals(want)


def test_a_gap_that_is_not_positive_is_not_kept(tmp_path: Path) -> None:
    """Two beats in one instant say nothing about how long a session stays quiet."""
    state = _repo(tmp_path)
    beat.try_beat(state, _FIRST)
    beat.try_beat(state, _FIRST)
    That(_record(state)["gaps_ns"]).equals([])


def test_only_the_last_gaps_are_kept(tmp_path: Path) -> None:
    """The history is bounded at the number the reading side keeps."""
    state = _repo(tmp_path)
    for step in range(beat.KEEP + 5):
        beat.try_beat(state, _FIRST + step * _FIRST)
    gaps = cast("list[int]", _record(state)["gaps_ns"])
    That(len(gaps)).equals(beat.KEEP)


def test_a_record_that_does_not_parse_starts_a_fresh_history(tmp_path: Path) -> None:
    """A torn file is a missed sample, never a refused call."""
    state = _repo(tmp_path)
    stamp = beat.path_of(state.parent.parent / ".git")
    stamp.parent.mkdir(parents=True)
    stamp.write_text("{not json", encoding="utf-8")
    needed(beat.try_beat(state, _FIRST))
    That(_record(state)["gaps_ns"]).equals([])


def test_a_checkout_without_a_git_directory_is_skipped(tmp_path: Path) -> None:
    """A worktree's .git is a file, and the beat is not guessed at."""
    state = tmp_path / "wt" / ".claude" / "paths-forward.json"
    state.parent.mkdir(parents=True)
    (tmp_path / "wt" / ".git").write_text("gitdir: elsewhere", encoding="utf-8")
    holds(not beat.try_beat(state, _FIRST))


def test_a_checkout_with_no_git_entry_at_all_is_skipped_and_gets_none_made(tmp_path: Path) -> None:
    """The control for the worktree case: nothing is a repository, so no `.git` is created."""
    state = tmp_path / "plain" / ".claude" / "paths-forward.json"
    state.parent.mkdir(parents=True)
    holds(not beat.try_beat(state, _FIRST))
    holds(not (tmp_path / "plain" / ".git").exists())


def test_a_git_directory_that_will_not_take_the_file_raises_nothing(tmp_path: Path) -> None:
    """A beat that cannot be written is a missed sample."""
    state = _repo(tmp_path)
    blocker = state.parent.parent / ".git" / "mtools"
    blocker.write_text("a file, not a directory", encoding="utf-8")
    holds(not beat.try_beat(state, _FIRST))


def test_the_ready_count_question_is_not_a_beat(tmp_path: Path) -> None:
    """The watchdog asks it, and asking must not reset the silence the watchdog measures."""
    state = _repo(tmp_path)
    cli.main(["--state", str(state), "--ready-count"])
    holds(not beat.path_of(state.parent.parent / ".git").exists())


def test_reading_a_card_with_show_is_not_a_beat(tmp_path: Path) -> None:
    """W2168: a peer or a reviewer reading a card must not make the repo look alive to its watchdog.

    ⚑ THE CONTROL IS THE NEXT TEST: a mode that does not read (`--hash`) still beats.
    """
    state = _repo(tmp_path)
    cli.main(["--state", str(state), "--show", "W1"])
    holds(not beat.path_of(state.parent.parent / ".git").exists())


def test_every_writer_call_beats(tmp_path: Path) -> None:
    """Even a read leaves a beat, because using the tool is the heartbeat."""
    state = _repo(tmp_path)
    before = time.time_ns()
    cli.main(["--state", str(state), "--hash"])
    holds(cast("int", _record(state)["at_ns"]) >= before)
