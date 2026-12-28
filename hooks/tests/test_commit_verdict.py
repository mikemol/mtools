# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for the verdict counter: one bounded sample per printed verdict (W1730).

⚑ NO PROGRAM IS STARTED: the spawn is a recorder. The controls are the failures the sample must
survive (no store, a child that cannot start) and the labels that must NOT carry the subject.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from mikemol.expect import Having, That, holds, needed

from mikemol.hooks import commit_verdict

if TYPE_CHECKING:
    from collections.abc import Sequence

ENV = {"MIKEMOL_OTLP_BIN": "/opt/mikemol-otlp", "MIKEMOL_ENDPOINTS": "/host/endpoints.json"}
NO_STORE = {"MIKEMOL_OTLP_BIN": "/opt/mikemol-otlp"}
COMMITTED = "COMMITTED mtools abc1234 W1: a subject that must not become a label [pushed]"
REFUSED = "REFUSED mtools (rc=1): the cause is above; HEAD is still abc1234"
MARKS = "pre-commit: phase lint 100\npre-commit: phase bazel 200\nbazel output\n"
WITHDRAWN_RC = 75


def _fields(argv: Sequence[str]) -> list[str]:
    return [argv[i + 1] for i, part in enumerate(argv) if part == "--field"]


def test_each_verdict_line_reads_as_one_of_the_named_kinds() -> None:
    """The four lines the commit prints, and the control: an unknown line is not a commit."""
    That(commit_verdict.kind_of(COMMITTED, 0)).equals("COMMITTED")
    That(commit_verdict.kind_of(REFUSED, 1)).equals("REFUSED")
    That(commit_verdict.kind_of("NOT COMMITTED mtools: exit 0 but HEAD did not move", 1)).equals(
        "NOT_COMMITTED"
    )
    That(commit_verdict.kind_of("RACED mtools: HEAD moved", 1)).equals("RACED")
    That(commit_verdict.kind_of("something else", 1)).equals("NOT_COMMITTED")


def test_a_refusal_at_the_withdraw_exit_is_withdrawn_and_any_other_is_refused() -> None:
    """The gate's exit 75 is the withdraw marker read at a phase boundary."""
    That(commit_verdict.kind_of(REFUSED, WITHDRAWN_RC)).equals("WITHDRAWN")
    That(commit_verdict.kind_of(REFUSED, 1)).equals("REFUSED")
    That(commit_verdict.kind_of(COMMITTED, WITHDRAWN_RC)).equals("COMMITTED")


def test_the_stage_is_the_last_phase_the_output_marked_or_a_dash() -> None:
    """The control for the dash: output without a mark names no stage."""
    That(commit_verdict.stage_of(MARKS)).equals("bazel")
    That(commit_verdict.stage_of("no marks here\n")).equals("-")


def test_the_sample_is_a_one_labelled_by_repo_verdict_and_stage_alone() -> None:
    """No subject, sha or check label reaches a series."""
    argv = commit_verdict.plan("/bin/otlp", "mtools", "REFUSED", "bazel")
    That(argv[:2]).equals(["/bin/otlp", "metric"])
    That(argv[argv.index("--name") + 1]).equals("mikemol.commit.verdict")
    That(argv[argv.index("--value") + 1]).equals("1")
    That(_fields(argv)).equals(["repo=mtools", "verdict=REFUSED", "stage=bazel"])


def test_the_sample_carries_its_own_description() -> None:
    """The family names what it counts, so the store's census has a row for it (W2253)."""
    argv = commit_verdict.plan("/bin/otlp", "mtools", "COMMITTED", "-")
    That(argv[argv.index("--description") + 1]).equals(commit_verdict.DESCRIPTION)
    Having(commit_verdict.DESCRIPTION).contains("verdict")


def test_emit_sends_one_sample_for_a_printed_verdict() -> None:
    """The kind and the stage come from the line, the exit and the gate's output."""
    spawned: list[Sequence[str]] = []
    needed(commit_verdict.emit("mtools", (REFUSED, 1, MARKS), ENV, spawned.append))
    That(len(spawned)).equals(1)
    That(_fields(spawned[0])).equals(["repo=mtools", "verdict=REFUSED", "stage=bazel"])


def test_no_store_or_a_failed_spawn_sends_nothing_and_raises_nothing() -> None:
    """Fire and forget: the verdict is already printed."""
    spawned: list[Sequence[str]] = []
    holds(not commit_verdict.emit("mtools", (COMMITTED, 0, ""), NO_STORE, spawned.append))
    holds(not spawned)

    def failing(_argv: Sequence[str]) -> None:
        raise OSError

    holds(not commit_verdict.emit("mtools", (COMMITTED, 0, ""), ENV, failing))
