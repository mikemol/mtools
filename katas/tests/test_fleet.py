# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `fleet`: git state per workstream, the flush decision, and the probe (W875).

⚑ EVERY CASE BUILDS ITS OWN REPOSITORIES under `tmp_path` with a real `git`, started through
`procrun.capture`; none reads the host's. The detached cases use a fake `mikemol-commit` script that
prints its argv, so what flush asked for is observed rather than inferred.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

from mikemol.expect import Having, That, holds, needed
from mikemol.procrun.proc import capture

from mikemol.katas import commits, fleet, liveness

_DEADLINE_S = 60.0
_POLL_S = 0.1
_EXECUTABLE = 0o755
_FIRST = "first subject"
_QUEUE_FILES = (".claude/paths-forward.json", ".claude/paths-forward.ledger")
_TWO_PENDING = 2
_START_INDEX = 19
_FAKE_PID = 4242
_FAKE_START = "777"


def _hold_index(repo: Path) -> None:
    """Hold the repo's index as a live `mikemol-commit` does: the lock, and an in-flight map row.

    The row names THIS process with its real start time, so it is alive and is that process.
    """
    git_dir = repo / ".git"
    (git_dir / "index.lock").touch()
    stat = Path(f"/proc/{os.getpid()}/stat").read_text(encoding="utf-8")
    start = stat.rsplit(")", 1)[1].split()[_START_INDEX]
    row: dict[str, object] = {"state": "inflight", "pid": os.getpid(), "start": start}
    rows: dict[str, dict[str, object]] = {"1": row}
    (git_dir / "mtools").mkdir(exist_ok=True)
    (git_dir / "mtools" / "commit.counts").write_text(json.dumps(rows), encoding="utf-8")


def _git(path: Path, *args: str) -> None:
    """Run git in `path` as a throwaway identity."""
    capture(("git", "-c", "user.name=t", "-c", "user.email=t@t", "-C", str(path), *args))


def _repo(root: Path, name: str) -> Path:
    """Make a repo `name` under `root` with one commit holding a queue.

    Returns:
        the repo directory.

    """
    path = root / name
    (path / ".claude").mkdir(parents=True)
    capture(("git", "init", "-q", str(path)))
    for rel in _QUEUE_FILES:
        (path / rel).write_text("{}\n", encoding="utf-8")
    _git(path, "add", "-A")
    _git(path, "commit", "-q", "-m", _FIRST)
    return path


def _fleet(tmp_path: Path, skip: frozenset[str] = frozenset()) -> fleet.Fleet:
    """Build a fleet whose root and logs are under `tmp_path`.

    Returns:
        the fleet.

    """
    return fleet.Fleet(tmp_path / "hosts", tmp_path / "logs", skip)


def _touch_queue(path: Path) -> None:
    """Change a tracked queue file so the repo has a pending queue."""
    (path / ".claude" / "paths-forward.json").write_text('{"x": 1}\n', encoding="utf-8")


def _wait(log: Path) -> str:
    """Poll a detached log until it has ended or the deadline passes.

    Returns:
        the log's state then.

    """
    deadline = time.monotonic() + _DEADLINE_S
    while commits.commit_state(log) in {"", commits.RUNNING} and time.monotonic() < deadline:
        time.sleep(_POLL_S)
    return commits.commit_state(log)


def _fake_commit(tmp_path: Path) -> Path:
    """Write a stand-in `mikemol-commit` that prints its arguments and exits 0.

    Returns:
        the script's path.

    """
    script = tmp_path / "fake-commit"
    script.write_text('#!/bin/sh\nfor a in "$@"; do echo "ARG=$a"; done\n', encoding="utf-8")
    script.chmod(_EXECUTABLE)
    return script


def test_pending_counts_changed_queue_and_inbox_paths(tmp_path: Path) -> None:
    """A modified queue file and a new inbox letter are two pending paths."""
    host = _fleet(tmp_path)
    repo = _repo(host.root, "alpha")
    _touch_queue(repo)
    (repo / "inbox").mkdir()
    (repo / "inbox" / "letter.md").write_text("hi\n", encoding="utf-8")
    That(fleet.pending(host, "alpha")).equals(_TWO_PENDING)


def test_a_clean_repo_has_nothing_pending(tmp_path: Path) -> None:
    """Nothing differs from HEAD."""
    host = _fleet(tmp_path)
    _repo(host.root, "alpha")
    holds(not fleet.pending(host, "alpha"))
    holds(not fleet.queue_pending(host, "alpha"))


def test_an_inbox_letter_alone_is_not_a_pending_queue(tmp_path: Path) -> None:
    """The queue is the three files; a letter counts as pending but not as queue_pending."""
    host = _fleet(tmp_path)
    repo = _repo(host.root, "alpha")
    (repo / "inbox").mkdir()
    (repo / "inbox" / "letter.md").write_text("hi\n", encoding="utf-8")
    needed(fleet.pending(host, "alpha"))
    holds(not fleet.queue_pending(host, "alpha"))


def test_a_bare_index_lock_that_nothing_accounts_for_is_not_a_commit_in_flight(
    tmp_path: Path,
) -> None:
    """A lock left by a killed git, with no live commit and no git process, reads as idle.

    ⚑ THE PROCESS TABLE IS PLANTED (W2173): an empty directory, not the host's `/proc`, so another
    git running on the host cannot make the verdict flip.
    """
    host = _fleet(tmp_path)
    repo = _repo(host.root, "alpha")
    proc = tmp_path / "proc"
    proc.mkdir()
    holds(not fleet.in_flight(host, "alpha", proc))
    (repo / ".git" / "index.lock").touch()
    holds(not fleet.in_flight(host, "alpha", proc))


def _hold_in_planted(repo: Path, tmp_path: Path, row_start: str) -> Path:
    """Hold the repo's index with a commit row, and plant the process table that row is read in.

    The planted table has one process, `_FAKE_PID`, started at `_FAKE_START`; the row names that pid
    and says it started at `row_start`, so equal strings make it the commit and others a recycled
    pid. Nothing here reads the host's `/proc`.

    Returns:
        the planted process-table directory.

    """
    (repo / ".git" / "index.lock").touch()
    (repo / ".git" / "mtools").mkdir(exist_ok=True)
    row: dict[str, dict[str, object]] = {
        "1": {"state": "inflight", "pid": _FAKE_PID, "start": row_start}
    }
    (repo / ".git" / "mtools" / "commit.counts").write_text(json.dumps(row), encoding="utf-8")
    proc = tmp_path / "proc"
    (proc / str(_FAKE_PID)).mkdir(parents=True)
    fields = " ".join(["S", *["0"] * (_START_INDEX - 1), _FAKE_START])
    stat = f"{_FAKE_PID} (mikemol-commit) {fields}"
    (proc / str(_FAKE_PID) / "stat").write_text(stat, encoding="utf-8")
    return proc


def test_in_flight_judges_the_lock_against_the_process_table_it_is_given(tmp_path: Path) -> None:
    """W2173: a commit row whose pid exists only in the planted table is in flight there only."""
    host = _fleet(tmp_path)
    repo = _repo(host.root, "alpha")
    proc = _hold_in_planted(repo, tmp_path, _FAKE_START)
    needed(fleet.in_flight(host, "alpha", proc))
    empty = tmp_path / "empty"
    empty.mkdir()
    holds(not fleet.in_flight(host, "alpha", empty))


def test_a_live_commit_in_the_repos_own_map_accounts_for_the_lock(tmp_path: Path) -> None:
    """The lock plus an in-flight row whose pid and start time are a running process: in flight."""
    host = _fleet(tmp_path)
    repo = _repo(host.root, "alpha")
    _hold_index(repo)
    needed(fleet.in_flight(host, "alpha"))


def test_a_row_whose_start_time_is_not_the_process_is_a_recycled_pid_and_accounts_for_nothing(
    tmp_path: Path,
) -> None:
    """A pid that exists but started at another time is not the commit: the lock is stale.

    ⚑ THE TABLE IS PLANTED (W2173): the host's `/proc` is not read, so a git running there cannot
    make the bare-lock fallback answer True.
    """
    host = _fleet(tmp_path)
    repo = _repo(host.root, "alpha")
    proc = _hold_in_planted(repo, tmp_path, "9" + _FAKE_START)
    holds(not fleet.in_flight(host, "alpha", proc))


def test_no_lock_is_not_in_flight_whatever_the_map_says(tmp_path: Path) -> None:
    """The map is consulted only for a lock that exists."""
    host = _fleet(tmp_path)
    repo = _repo(host.root, "alpha")
    _hold_index(repo)
    (repo / ".git" / "index.lock").unlink()
    holds(not fleet.in_flight(host, "alpha"))


def test_a_status_row_names_the_repo_its_pending_count_and_head(tmp_path: Path) -> None:
    """The row carries the name, `pending=` and the HEAD subject."""
    host = _fleet(tmp_path)
    repo = _repo(host.root, "alpha")
    _touch_queue(repo)
    row = fleet.status_row(host, "alpha")
    needed(row.startswith("alpha"))
    Having(row).contains("pending=  1")
    Having(row).contains(_FIRST)


def test_a_status_row_shows_in_flight_and_a_probe(tmp_path: Path) -> None:
    """A held index shows IN-FLIGHT, and a probe log shows its state beside it."""
    host = _fleet(tmp_path)
    repo = _repo(host.root, "alpha")
    _hold_index(repo)
    host.logs.mkdir()
    fleet.log_of(host, "alpha", ".probe").write_text("out\n\nrc=1\n", encoding="utf-8")
    row = fleet.status_row(host, "alpha")
    Having(row).contains(fleet.IN_FLIGHT)
    Having(row).contains("probe:FAILED rc=1")


def test_status_has_one_row_per_workstream_in_order(tmp_path: Path) -> None:
    """Sorted, and only directories with a queue."""
    host = _fleet(tmp_path)
    _repo(host.root, "zulu")
    _repo(host.root, "alpha")
    (host.root / "plain").mkdir()
    rows = fleet.status(host)
    That([row.split()[0] for row in rows]).equals(["alpha", "zulu"])


def test_flush_targets_are_the_repos_with_a_pending_queue(tmp_path: Path) -> None:
    """A clean repo is not a target; a repo with a changed queue file is."""
    host = _fleet(tmp_path)
    _repo(host.root, "clean")
    _touch_queue(_repo(host.root, "dirty"))
    That(fleet.flush_targets(host)).equals(["dirty"])


def test_the_fleet_skip_list_and_the_callers_both_exclude(tmp_path: Path) -> None:
    """The host's policy list and a one-off skip each keep a repo out."""
    host = _fleet(tmp_path, frozenset({"policy"}))
    for name in ("policy", "oneoff", "wanted"):
        _touch_queue(_repo(host.root, name))
    That(fleet.flush_targets(host, ["oneoff"])).equals(["wanted"])


def test_a_repo_with_a_commit_in_flight_is_not_a_target(tmp_path: Path) -> None:
    """An index lock means someone is committing: do not start another."""
    host = _fleet(tmp_path)
    repo = _repo(host.root, "busy")
    _touch_queue(repo)
    _hold_index(repo)
    holds(not fleet.flush_targets(host))


def test_a_repo_whose_detached_commit_is_running_is_not_a_target(tmp_path: Path) -> None:
    """A log with no rc line yet and a live waiter is our own commit still going."""
    host = _fleet(tmp_path)
    _touch_queue(_repo(host.root, "going"))
    host.logs.mkdir()
    log = fleet.log_of(host, "going")
    log.write_text("working\n", encoding="utf-8")
    me = os.getpid()
    commits.pid_file(log).write_text(
        f"{me} {liveness.start_of(liveness.PROC, me)}\n", encoding="utf-8"
    )
    holds(not fleet.flush_targets(host))


def test_a_repo_whose_detached_commit_was_abandoned_is_a_target_again(tmp_path: Path) -> None:
    """W3159: a log with no rc line and no live waiter must not hold the flush back for good."""
    host = _fleet(tmp_path)
    _touch_queue(_repo(host.root, "going"))
    host.logs.mkdir()
    fleet.log_of(host, "going").write_text("working\n", encoding="utf-8")
    That(fleet.flush_targets(host)).equals(["going"])


def test_flush_starts_a_detached_commit_with_the_sync_request(tmp_path: Path) -> None:
    """The fake commit tool receives the repo, the `none` waypoint and the sync subject."""
    host = _fleet(tmp_path)
    _touch_queue(_repo(host.root, "dirty"))
    started = fleet.flush(host, _fake_commit(tmp_path))
    log = fleet.log_of(host, "dirty")
    That(started).equals(["dirty"])
    That(_wait(log)).equals(commits.DONE)
    text = log.read_text(encoding="utf-8")
    Having(text).contains("ARG=dirty")
    Having(text).contains("ARG=none")
    Having(text).contains(f"ARG={fleet.SYNC_SUBJECT}")


def test_flush_commits_a_repo_through_its_own_pinned_tool_and_others_through_the_default(
    tmp_path: Path,
) -> None:
    """W2164 (b): a repo with its own pinned `mikemol-commit` uses it; the rest use `binary`."""
    host = _fleet(tmp_path)
    pinned = _repo(host.root, "pinned")
    _touch_queue(pinned)
    _touch_queue(_repo(host.root, "plain"))
    own = pinned / fleet.PINNED
    own.parent.mkdir(parents=True)
    own.write_text('#!/bin/sh\necho "OWN-PIN"\n', encoding="utf-8")
    own.chmod(_EXECUTABLE)
    That(fleet.flush(host, _fake_commit(tmp_path))).equals(["pinned", "plain"])
    That(_wait(fleet.log_of(host, "pinned"))).equals(commits.DONE)
    That(_wait(fleet.log_of(host, "plain"))).equals(commits.DONE)
    Having(fleet.log_of(host, "pinned").read_text(encoding="utf-8")).contains("OWN-PIN")
    Having(fleet.log_of(host, "plain").read_text(encoding="utf-8")).contains("ARG=plain")
    That(fleet.pinned_commit(host, "plain", Path("dflt"))).equals(Path("dflt"))


def test_probe_refuses_a_repo_with_no_hook(tmp_path: Path) -> None:
    """Nothing to probe is a refusal naming the missing hook."""
    host = _fleet(tmp_path)
    _repo(host.root, "alpha")
    Having(fleet.probe(host, "alpha")).contains("no .githooks/pre-commit")


def test_probe_refuses_while_a_commit_is_in_flight(tmp_path: Path) -> None:
    """The probe would collide with the live commit's lock."""
    host = _fleet(tmp_path)
    repo = _repo(host.root, "alpha")
    (repo / ".githooks").mkdir()
    (repo / ".githooks" / "pre-commit").write_text("exit 0\n", encoding="utf-8")
    (repo / ".git" / "index.lock").touch()
    Having(fleet.probe(host, "alpha")).contains("not probing")


def test_probe_runs_the_hook_under_a_temp_index_and_cleans_up(tmp_path: Path) -> None:
    """The hook sees a GIT_INDEX_FILE, and the temp index and the held lock are gone after."""
    host = _fleet(tmp_path)
    repo = _repo(host.root, "alpha")
    (repo / ".githooks").mkdir()
    hook = 'echo "INDEX=$GIT_INDEX_FILE"\ntest -e .git/index.lock && echo "LOCK=held"\n'
    (repo / ".githooks" / "pre-commit").write_text(hook, "utf-8")
    holds(not fleet.probe(host, "alpha"))
    log = fleet.log_of(host, "alpha", ".probe")
    That(_wait(log)).equals(commits.DONE)
    text = log.read_text(encoding="utf-8")
    Having(text).contains("next-index-probe.lock")
    Having(text).contains("LOCK=held")
    holds(not (repo / ".git" / "next-index-probe.lock").exists())
    holds(not (repo / ".git" / "index.lock").exists())
