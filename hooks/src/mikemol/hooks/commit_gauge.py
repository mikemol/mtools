# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Move this commit through the live counts and start the two gauge pushes (W1446).

⚑⚑ ONE CALL PER TRANSITION, TWO ABSOLUTE GAUGES: `note` records the state in the crash-safe map
(`commit_counts`) and starts a detached `mikemol-otlp metric` for `mikemol.commit.queued` and one
for `mikemol.commit.inflight`, each carrying the repo as an attribute and the namespace. Both are
sent every time, so a panel never reads one of them as stale while the other moved.

⚑ THE MAP LIVES IN THE REPOSITORY'S OWN GIT DIRECTORY (`<git dir>/mtools/commit.counts`), beside the
commit lease's ledger, because the lease is per repository and so is the count. It is not tracked.

⚑ BEST EFFORT, NEVER RAISING INTO THE COMMIT: a read-only git directory, a missing `mikemol-otlp`
or an absent `MIKEMOL_ENDPOINTS` mean the number is not shipped; the commit goes on. With no child
or no store the map is still kept, so the counts stay right for the next commit that can ship.

⚑ A GATE THAT RUNS LONGER THAN THE STORE REMEMBERS A SAMPLE IS STILL IN FLIGHT (W4831): a push
once per transition is read by an instant query for about five minutes, so a long gate read false
after that, and a commit killed without its closing transition left its 1 in an idle repository.
So the transition into flight also starts one detached watcher (`python -m
mikemol.hooks.commit_gauge LEDGER KEY`): it asks the map through `commit_counts.beat`, pushes both
gauges, sleeps one interval, and asks again, and when the commit is no longer a live holder (it
ended, or was killed and the beat has just reaped it) it pushes the counts it last read and ends.
The interval is a push cadence, not a verdict: nothing is decided by the clock.

CONSUMED BY: `commit_kata.main` (W1446), and `python -m` for the watcher (W4883).
"""

import os
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path

from mikemol.hooks import commit_counts
from mikemol.hooks.commit_span import binary, store_named
from mikemol.hooks.vlogdetach import spawn_detached

SERVICE = "mikemol-commit"
QUEUED_NAME = "mikemol.commit.queued"
INFLIGHT_NAME = "mikemol.commit.inflight"
Spawn = Callable[[Sequence[str]], None]
Sleep = Callable[[float], None]
INTERVAL_SECONDS = 60.0
WATCH_ARGS = 2


def plan(program: str, repo: str, counts: commit_counts.Counts) -> list[list[str]]:
    """Build the two `mikemol-otlp metric` argvs for a pair of counts.

    Returns:
        the queued gauge's argv, then the in-flight gauge's.

    """
    shared = ["--service", SERVICE, "--namespace", repo, "--field", f"repo={repo}"]
    sends = ((QUEUED_NAME, counts.queued), (INFLIGHT_NAME, counts.inflight))
    return [[program, "metric", *shared, "--name", name, "--value", str(v)] for name, v in sends]


def note(
    ledger: Path,
    key: str,
    state: str | None,
    env: Mapping[str, str],
    spawn: Spawn = spawn_detached,
) -> commit_counts.Counts | None:
    """Record this commit's state and start the gauge pushes, when a child and a store exist.

    Returns:
        the live counts after the change, or None when the map could not be written.

    """
    named = tuple(w for w in env.get(commit_counts.WAYPOINTS_ENV, "").split(",") if w)
    try:
        counts = commit_counts.transition(ledger / "commit.counts", key, state, waypoints=named)
    except OSError:
        return None
    program = binary(env)
    if program is None or not store_named(env):
        return counts
    if not push(program, ledger.parent.parent.name, counts, spawn):
        return counts
    if state == commit_counts.INFLIGHT:
        watcher = [sys.executable, "-m", __name__, str(ledger), key]
        try:
            spawn(watcher)
        except OSError:
            return counts
    return counts


def push(program: str, repo: str, counts: commit_counts.Counts, spawn: Spawn) -> bool:
    """Start the two gauge pushes for `counts`, stopping at the first child that cannot start.

    Returns:
        whether both children were started.

    """
    for argv in plan(program, repo, counts):
        try:
            spawn(argv)
        except OSError:
            return False
    return True


def watch(
    ledger: Path,
    key: str,
    sender: tuple[str, Spawn],
    sleep: Sleep,
    probe: commit_counts.Probe = commit_counts.proc_start,
) -> int:
    """Push the live counts each interval while `key` holds, and once more when it no longer does.

    Returns:
        how many times the counts were pushed.

    """
    program, spawn = sender
    pushes = 0
    while True:
        seen = commit_counts.beat(ledger / "commit.counts", key, probe)
        push(program, ledger.parent.parent.name, seen.counts, spawn)
        pushes += 1
        if not seen.held:
            return pushes
        sleep(INTERVAL_SECONDS)


def main(argv: Sequence[str]) -> int:
    """Run the watcher for the commit `argv` names: the ledger path, then the submission key.

    Returns:
        0 when it ended, 2 when it was not given a ledger and a key, 0 with nothing sent when no
        child or no store can be named.

    """
    if len(argv) != WATCH_ARGS:
        return 2
    env = dict(os.environ)
    program = binary(env)
    if program is None or not store_named(env):
        return 0
    watch(Path(argv[0]), argv[1], (program, spawn_detached), time.sleep)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
