# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for the live commit counts: one entry per commit, dead ones dropped (W1446).

⚑ THE PROBE IS PLANTED: a dict stands in for `/proc`, so a dead pid, a recycled pid (running, but
started later than the entry says) and a live peer are each a line of the test. The controls are
the ways a count drifts: a killed commit left counted, a recycled pid keeping it counted, and a
commit that changes state being counted twice. A planted stat line with spaces and parentheses in
its name pins the parse.
"""

from __future__ import annotations

import json
import os
from typing import TYPE_CHECKING, cast

from mikemol.expect import Having, That, holds, instance, needed, present

from mikemol.hooks import commit_counts

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

ME = os.getpid()
PEER = 4242
Map = dict[str, dict[str, object]]


def _probe(running: Mapping[int, str]) -> commit_counts.Probe:
    def probe(pid: int) -> str | None:
        return running.get(pid)

    return probe


def _plant(path: Path, entries: Mapping[str, Mapping[str, object]]) -> None:
    path.write_text(json.dumps(entries), encoding="utf-8")


def _read(path: Path) -> Map:
    return cast("Map", json.loads(path.read_text(encoding="utf-8")))


def test_a_commit_is_one_entry_that_changes_state_and_then_ends(tmp_path: Path) -> None:
    """Queued, then in flight under the same key, then gone: never counted twice."""
    path = tmp_path / "commit.counts"
    probe = _probe({ME: "10"})
    queued = commit_counts.transition(path, "k1", commit_counts.QUEUED, probe)
    That(queued).equals(commit_counts.Counts(1, 0))
    inflight = commit_counts.transition(path, "k1", commit_counts.INFLIGHT, probe)
    That(inflight).equals(commit_counts.Counts(0, 1))
    That(commit_counts.transition(path, "k1", None, probe)).equals(commit_counts.Counts(0, 0))


def test_an_entry_records_the_waypoints_it_names_and_stays_readable_without_them(
    tmp_path: Path,
) -> None:
    """W1586: waypoints ride in the entry beside state, pid and start; none given, none stored."""
    path = tmp_path / "commit.counts"
    probe = _probe({ME: "10"})
    commit_counts.transition(path, "k1", commit_counts.QUEUED, probe, ("W1", "W2"))
    commit_counts.transition(path, "k2", commit_counts.QUEUED, probe)
    entries = _read(path)
    That(entries["k1"]["waypoints"]).equals(["W1", "W2"])
    Having(entries["k2"]).lacks("waypoints")
    That(entries["k1"]["state"]).equals(commit_counts.QUEUED)


def test_live_lists_the_live_entries_with_their_waypoints_and_not_the_dead(tmp_path: Path) -> None:
    """W1587: a live peer with waypoints, an old entry with none; a dead and a recycled one go."""
    path = tmp_path / "commit.counts"
    _plant(
        path,
        {
            "1": {"state": "inflight", "pid": PEER, "start": "7", "waypoints": ["W1", "W2"]},
            "2": {"state": "queued", "pid": ME, "start": "10"},
            "3": {"state": "queued", "pid": 99, "start": "5", "waypoints": ["W9"]},
            "4": {"state": "queued", "pid": ME, "start": "11", "waypoints": ["W8"]},
            "5": {"pid": PEER, "start": "7"},
        },
    )
    got = commit_counts.live(path, _probe({PEER: "7", ME: "10"}))
    That(got).equals(
        [commit_counts.Live("1", "inflight", ("W1", "W2")), commit_counts.Live("2", "queued", ())]
    )


def test_live_of_a_missing_map_is_empty_and_the_json_has_the_agreed_shape(tmp_path: Path) -> None:
    """No file, no entries; the list prints key, state and waypoints for each."""
    That(commit_counts.live(tmp_path / "absent")).equals([])
    text = commit_counts.live_json([commit_counts.Live("1", "queued", ("W1",))])
    decoded = cast("list[dict[str, object]]", json.loads(text))
    That(decoded).equals([{"key": "1", "state": "queued", "waypoints": ["W1"], "began_ns": None}])


def test_a_gate_records_when_it_began_and_a_queued_entry_does_not(tmp_path: Path) -> None:
    """W1653: the in-flight entry carries the clock at the transition; queued carries none."""
    path = tmp_path / "commit.counts"
    probe = _probe({ME: "10"})
    commit_counts.transition(path, "k1", commit_counts.QUEUED, probe)
    Having(_read(path)["k1"]).lacks("began_ns")
    before = commit_counts.NOW()
    commit_counts.transition(path, "k1", commit_counts.INFLIGHT, probe)
    after = commit_counts.NOW()
    began = _read(path)["k1"]["began_ns"]
    began = instance(began, int)
    holds(before <= began <= after)
    That(commit_counts.live(path, probe)).equals([commit_counts.Live("k1", "inflight", (), began)])


def test_a_live_peer_is_counted_beside_this_commit(tmp_path: Path) -> None:
    """A peer whose pid and start time both match stays in the count."""
    path = tmp_path / "commit.counts"
    _plant(path, {"peer": {"state": commit_counts.INFLIGHT, "pid": PEER, "start": "7"}})
    probe = _probe({ME: "10", PEER: "7"})
    counts = commit_counts.transition(path, "mine", commit_counts.QUEUED, probe)
    That(counts).equals(commit_counts.Counts(1, 1))


def test_a_killed_commit_stops_being_counted_at_the_next_transition(tmp_path: Path) -> None:
    """The control: the peer's pid is gone, so its entry is dropped and the file is rewritten."""
    path = tmp_path / "commit.counts"
    _plant(path, {"dead": {"state": commit_counts.QUEUED, "pid": PEER, "start": "7"}})
    counts = commit_counts.transition(path, "mine", commit_counts.QUEUED, _probe({ME: "10"}))
    That(counts).equals(commit_counts.Counts(1, 0))
    That(list(_read(path))).equals(["mine"])


def test_a_recycled_pid_does_not_keep_a_dead_commit_counted(tmp_path: Path) -> None:
    """The control (github-8f): the pid runs again but started later, so the entry is not live."""
    path = tmp_path / "commit.counts"
    _plant(path, {"old": {"state": commit_counts.INFLIGHT, "pid": PEER, "start": "7"}})
    probe = _probe({ME: "10", PEER: "999"})
    counts = commit_counts.transition(path, "mine", commit_counts.QUEUED, probe)
    That(counts).equals(commit_counts.Counts(1, 0))


def test_a_torn_or_foreign_file_reads_as_empty_and_is_replaced(tmp_path: Path) -> None:
    """Garbage in the map never raises: the commit starts a fresh one."""
    path = tmp_path / "commit.counts"
    path.write_text("{not json", encoding="utf-8")
    counts = commit_counts.transition(path, "mine", commit_counts.INFLIGHT, _probe({ME: "10"}))
    That(counts).equals(commit_counts.Counts(0, 1))
    That(_read(path)["mine"]["pid"]).equals(ME)


def test_the_start_time_is_read_from_after_the_last_parenthesis() -> None:
    """A name with spaces and parentheses must not shift the fields: field 22 is still found."""
    after = " ".join(["S", *[str(n) for n in range(4, 22)], "98765", "23", "24"])
    That(commit_counts.start_of_stat(f"123 (a b) c) {after}")).equals("98765")
    That(commit_counts.start_of_stat("123 (short) S 1")).is_same(None)


def test_this_process_has_a_start_time_and_a_missing_pid_has_none() -> None:
    """The real probe: our own pid answers with digits, an impossible pid with nothing."""
    own = commit_counts.proc_start(ME)
    own = present(own)
    needed(own.isdigit())
    That(commit_counts.proc_start(2**31 - 1)).is_same(None)


def test_a_beat_reaps_a_dead_holder_and_reports_the_live_counts(tmp_path: Path) -> None:
    """The reaper: a killed commit's entry is dropped and the counts read what is still live."""
    path = tmp_path / "commit.counts"
    _plant(path, {"dead": {"state": commit_counts.INFLIGHT, "pid": PEER, "start": "7"}})
    seen = commit_counts.beat(path, "dead", _probe({ME: "10"}))
    That(seen).equals(commit_counts.Beat(commit_counts.Counts(0, 0), held=False))
    That(_read(path)).equals({})


def test_a_beat_leaves_a_live_holder_and_a_live_peer_alone(tmp_path: Path) -> None:
    """The control: nothing is reaped and nothing is rewritten while both holders are running."""
    path = tmp_path / "commit.counts"
    mine = {"state": commit_counts.INFLIGHT, "pid": ME, "start": "10"}
    peer = {"state": commit_counts.QUEUED, "pid": PEER, "start": "7"}
    _plant(path, {"peer": peer, "mine": mine})
    before = path.read_text(encoding="utf-8")
    seen = commit_counts.beat(path, "mine", _probe({ME: "10", PEER: "7"}))
    That(seen).equals(commit_counts.Beat(commit_counts.Counts(1, 1), held=True))
    That(path.read_text(encoding="utf-8")).equals(before)


def test_a_beat_of_an_absent_key_is_not_held_and_adds_nothing(tmp_path: Path) -> None:
    """A watcher whose commit already ended learns it, and the map gains no entry for it."""
    path = tmp_path / "commit.counts"
    peer = {"state": commit_counts.QUEUED, "pid": PEER, "start": "7"}
    _plant(path, {"peer": peer})
    seen = commit_counts.beat(path, "gone", _probe({PEER: "7"}))
    That(seen).equals(commit_counts.Beat(commit_counts.Counts(1, 0), held=False))
    That(list(_read(path))).equals(["peer"])
