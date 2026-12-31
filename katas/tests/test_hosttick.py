# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `hosttick`: the lock, and the order in which a tick closes (W877)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from mikemol.expect import That, holds, needed

from mikemol.katas import hosttick
from mikemol.katas.hosttick import Closing, HostQueue

if TYPE_CHECKING:
    from pathlib import Path

_EXECUTABLE = 0o755
_TODAY = "2026-10-09"


def _queue(tmp_path: Path) -> tuple[HostQueue, Path]:
    """Build a host queue whose tool records each call's arguments, one line per call.

    Returns:
        the queue, and the file the tool appends its calls to.

    """
    record = tmp_path / "calls.txt"
    tool = tmp_path / "pf"
    tool.write_text(
        f'#!/bin/sh\necho "$*" >> {record}\necho "ok: $*"\n',
        encoding="utf-8",
    )
    tool.chmod(_EXECUTABLE)
    return HostQueue(tool, tmp_path / "state.json", "github-b3"), record


def _calls(record: Path) -> list[str]:
    """Read the recorded calls back.

    Returns:
        one string per call, the arguments after the tool's own name.

    """
    return record.read_text(encoding="utf-8").splitlines()


def test_begin_takes_the_lock_under_the_holders_name(tmp_path: Path) -> None:
    """The one call is `--lock HOLDER` on the host state file."""
    queue, record = _queue(tmp_path)
    out = hosttick.begin(queue)
    needed(out.startswith("ok:"))
    That(_calls(record)).equals([f"--state {queue.state} --lock github-b3"])


def test_gate_asks_the_queue_with_only_the_flags_it_was_given(tmp_path: Path) -> None:
    """A bare gate is `--close-gate`; a named block adds `--blocked-by` and `--reason` (W1202)."""
    queue, record = _queue(tmp_path)
    status, said = hosttick.gate(queue)
    That(status).equals(0)
    needed(said.startswith("ok:"))
    hosttick.gate(queue, "W5", "waiting")
    steps = [call.replace(f"--state {queue.state} ", "") for call in _calls(record)]
    That(steps).equals(["--close-gate", "--close-gate --blocked-by W5 --reason waiting"])


def test_end_runs_arm_ledger_evidence_and_unlock_in_that_order(tmp_path: Path) -> None:
    """The four steps, observed in one record, with nothing between the evidence and the unlock."""
    queue, record = _queue(tmp_path)
    job = tmp_path / "cron.job"
    job.write_text("abc123\n", encoding="utf-8")
    hosttick.end(queue, Closing(_TODAY, "did a thing", "next thing", job))
    steps = [call.replace(f"--state {queue.state} ", "") for call in _calls(record)]
    That(steps).equals(
        [
            "--armed abc123",
            "--ledger W2 advanced sweep did a thing",
            f"--update W2 --evidence-append {_TODAY} did a thing --next next thing",
            "--unlock github-b3",
        ]
    )


def test_end_without_a_note_only_unlocks(tmp_path: Path) -> None:
    """No ledger and no evidence when there is nothing to say."""
    queue, record = _queue(tmp_path)
    hosttick.end(queue, Closing(_TODAY))
    That(_calls(record)).equals([f"--state {queue.state} --unlock github-b3"])


def test_close_releases_the_lock_and_writes_nothing_else(tmp_path: Path) -> None:
    """The close verb is one `--unlock HOLDER` and no ledger, evidence or arming (W2164 (a))."""
    queue, record = _queue(tmp_path)
    out = hosttick.close(queue)
    needed(out.startswith("ok:"))
    That(_calls(record)).equals([f"--state {queue.state} --unlock github-b3"])


def test_end_without_a_next_step_leaves_the_next_step_alone(tmp_path: Path) -> None:
    """`--next` is passed only when the caller gave one."""
    queue, record = _queue(tmp_path)
    hosttick.end(queue, Closing(_TODAY, "did a thing"))
    holds(not any("--next" in call for call in _calls(record)))


def test_a_missing_job_file_arms_nothing(tmp_path: Path) -> None:
    """A tick with no cron job file records no `--armed`."""
    queue, record = _queue(tmp_path)
    hosttick.end(queue, Closing(_TODAY, "x", job_file=tmp_path / "absent"))
    holds(not any("--armed" in call for call in _calls(record)))


def test_the_standing_waypoint_is_the_queues_not_a_constant(tmp_path: Path) -> None:
    """A queue naming another standing waypoint gets its ledger line there."""
    queue, record = _queue(tmp_path)
    other = HostQueue(queue.tool, queue.state, queue.holder, "W7")
    hosttick.end(other, Closing(_TODAY, "x"))
    needed(any("--ledger W7 " in call for call in _calls(record)))
