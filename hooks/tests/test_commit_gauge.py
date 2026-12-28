# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for the commit gauges: two absolute values per transition (W1446).

⚑ NO PROGRAM IS STARTED: the spawn is a recorder and the git directory is a temp path. The controls
are the failures the number must survive: no store configured (the map is still kept, nothing is
spawned), a map that cannot be written (the commit sees no exception), and a child that cannot be
started (the same).
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from mikemol.expect import Having, That, holds, needed

from mikemol.hooks import commit_counts, commit_gauge

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

ENV = {"MIKEMOL_OTLP_BIN": "/opt/mikemol-otlp", "MIKEMOL_ENDPOINTS": "/host/endpoints.json"}
TWO = 2


def _ledger(tmp_path: Path) -> Path:
    # The shape of a real ledger: <repo>/.git/mtools.
    ledger = tmp_path / "myrepo" / ".git" / "mtools"
    ledger.mkdir(parents=True)
    return ledger


def _flag(argv: Sequence[str], name: str) -> str:
    return argv[argv.index(name) + 1]


def test_the_plan_is_two_absolute_gauges_carrying_the_repo() -> None:
    """Queued first, in flight second, each with its own value and the repo as namespace."""
    argvs = commit_gauge.plan("otlp", "myrepo", commit_counts.Counts(3, 1))
    That([_flag(a, "--name") for a in argvs]).equals(
        [commit_gauge.QUEUED_NAME, commit_gauge.INFLIGHT_NAME]
    )
    That([_flag(a, "--value") for a in argvs]).equals(["3", "1"])
    needed(all(_flag(a, "--namespace") == "myrepo" for a in argvs))
    needed(all(_flag(a, "--field") == "repo=myrepo" for a in argvs))


def test_a_transition_keeps_the_map_and_starts_both_gauges(tmp_path: Path) -> None:
    """The positive control: the count is returned and two children are started for it."""
    started: list[Sequence[str]] = []
    ledger = _ledger(tmp_path)
    counts = commit_gauge.note(ledger, "k1", commit_counts.QUEUED, ENV, started.append)
    That(counts).equals(commit_counts.Counts(1, 0))
    That(len(started)).equals(TWO)
    That(_flag(started[0], "--namespace")).equals("myrepo")


def test_the_waypoints_in_the_environment_reach_the_map_entry(tmp_path: Path) -> None:
    """W1586: the submission's waypoints, named in the environment, are stored in its entry."""
    ledger = _ledger(tmp_path)
    named = {**ENV, commit_counts.WAYPOINTS_ENV: "W7,W8"}
    started: list[Sequence[str]] = []
    commit_gauge.note(ledger, "k1", commit_counts.QUEUED, named, started.append)
    Having((ledger / "commit.counts").read_text(encoding="utf-8")).contains(
        '"waypoints": ["W7", "W8"]'
    )


def test_without_a_store_the_map_is_kept_and_nothing_is_started(tmp_path: Path) -> None:
    """No MIKEMOL_ENDPOINTS: the count is right for the next commit, no child is spawned."""
    started: list[Sequence[str]] = []
    ledger = _ledger(tmp_path)
    no_store = {"MIKEMOL_OTLP_BIN": "/opt/mikemol-otlp"}
    first = commit_gauge.note(ledger, "k1", commit_counts.QUEUED, no_store, started.append)
    That(first).equals(commit_counts.Counts(1, 0))
    holds(not started)
    needed((ledger / "commit.counts").is_file())


def test_an_unwritable_ledger_gives_none_and_never_raises(tmp_path: Path) -> None:
    """The control: the ledger path is a file, so the map cannot be made; the commit sees None."""
    blocked = tmp_path / "myrepo" / ".git" / "mtools"
    blocked.parent.mkdir(parents=True)
    blocked.write_text("a file where the directory should be", encoding="utf-8")
    That(commit_gauge.note(blocked, "k1", commit_counts.QUEUED, ENV)).is_same(None)


def test_a_child_that_cannot_start_never_raises_into_the_commit(tmp_path: Path) -> None:
    """A spawn raising OSError: the counts come back and the exception does not."""

    def broken(argv: Sequence[str]) -> None:
        del argv
        raise OSError

    counts = commit_gauge.note(_ledger(tmp_path), "k1", commit_counts.INFLIGHT, ENV, broken)
    That(counts).equals(commit_counts.Counts(0, 1))


ME = 4242
BEATS_ALIVE = 2


def _hold(ledger: Path) -> None:
    # One in-flight commit "k1" whose pid and start time the probes below answer for.
    held = {"k1": {"state": commit_counts.INFLIGHT, "pid": ME, "start": "10"}}
    (ledger / "commit.counts").write_text(json.dumps(held), encoding="utf-8")


def _alive_for(beats: int) -> commit_counts.Probe:
    # The holder is running for the first `beats` looks at the map and gone after: the clock is
    # never asked, so a mutant that stops sleeping or stops looking cannot loop forever.
    looked = [0]

    def probe(_pid: int) -> str | None:
        looked[0] += 1
        return "10" if looked[0] <= beats else None

    return probe


def test_a_watcher_pushes_each_interval_while_the_commit_holds_and_once_more_after(
    tmp_path: Path,
) -> None:
    """The positive control: two looks while it runs, one after it is gone, a sleep between each."""
    ledger = _ledger(tmp_path)
    _hold(ledger)
    started: list[Sequence[str]] = []
    slept: list[float] = []
    sender = ("otlp", started.append)
    pushes = commit_gauge.watch(ledger, "k1", sender, slept.append, _alive_for(BEATS_ALIVE))
    That(pushes).equals(BEATS_ALIVE + 1)
    That(slept).equals([commit_gauge.INTERVAL_SECONDS] * BEATS_ALIVE)
    That(len(started)).equals(TWO * (BEATS_ALIVE + 1))
    That([_flag(a, "--value") for a in started[:TWO]]).equals(["0", "1"])
    That([_flag(a, "--value") for a in started[-TWO:]]).equals(["0", "0"])


def test_a_watcher_of_a_dead_holder_reaps_it_pushes_zero_and_ends(tmp_path: Path) -> None:
    """The reaper: the killed commit's 1 is dropped from the map and 0 is pushed, with no sleep."""
    ledger = _ledger(tmp_path)
    _hold(ledger)
    started: list[Sequence[str]] = []
    slept: list[float] = []
    sender = ("otlp", started.append)
    pushes = commit_gauge.watch(ledger, "k1", sender, slept.append, _alive_for(0))
    That(pushes).equals(1)
    That(slept).equals([])
    That([_flag(a, "--value") for a in started]).equals(["0", "0"])
    That((ledger / "commit.counts").read_text(encoding="utf-8")).equals("{}")


def test_the_transition_into_flight_starts_one_watcher_after_the_two_gauges(
    tmp_path: Path,
) -> None:
    """The watcher is `python -m` this module with the ledger and the key; queued has none."""
    started: list[Sequence[str]] = []
    ledger = _ledger(tmp_path)
    commit_gauge.note(ledger, "k1", commit_counts.INFLIGHT, ENV, started.append)
    That(len(started)).equals(TWO + 1)
    watcher = started[TWO]
    That(watcher[1:]).equals(["-m", "mikemol.hooks.commit_gauge", str(ledger), "k1"])


def test_a_watcher_that_cannot_start_does_not_reach_the_commit(tmp_path: Path) -> None:
    """A child that fails to start is the commit's non-event: the counts still come back."""

    def refuse(_argv: Sequence[str]) -> None:
        raise OSError

    counts = commit_gauge.note(_ledger(tmp_path), "k1", commit_counts.INFLIGHT, ENV, refuse)
    That(counts).equals(commit_counts.Counts(0, 1))


def test_the_watcher_wants_a_ledger_and_a_key() -> None:
    """Too few arguments is a usage error, never a silent no-op."""
    That(commit_gauge.main(["only-a-ledger"])).equals(TWO)
