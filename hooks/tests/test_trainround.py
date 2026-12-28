# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""A train round is recorded as it ends, with what the admission step held its gate to (W1715)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from mikemol.expect import That, holds, needed

from mikemol.hooks import trainround

if TYPE_CHECKING:
    from collections.abc import Sequence

OUTPUT = (
    "gate jobs=2 cores=24 load1=39.4 floor=2 (held at the floor)\n"
    "INFO: Invocation ID: 8064a6a1-39a4-40a5-8a60-dfb4d255af0e\n"
)
FACTS = trainround.GateFacts("2", "24", "39.4", "8064a6a1-39a4-40a5-8a60-dfb4d255af0e")
RED = trainround.RoundRecord(3, 4, "red", "bazel_test; check_hooks", 2, FACTS, (1_000, 2_000))
GREEN = trainround.RoundRecord(1, 2, "green", "", 1, trainround.GateFacts(), (1_000, 2_000))
ENV = {"MIKEMOL_ENDPOINTS": "x", "MIKEMOL_OTLP_BIN": "/bin/otlp"}
NO_STORE = {"MIKEMOL_OTLP_BIN": "/bin/otlp", "HOME": "/nonexistent"}
THREE = 3
TWO = 2


def _flag(argv: Sequence[str], name: str) -> str:
    return argv[argv.index(name) + 1]


def _fields(argv: Sequence[str]) -> dict[str, str]:
    pairs = [argv[i + 1] for i, part in enumerate(argv) if part == "--field"]
    return dict(pair.split("=", 1) for pair in pairs)


def test_the_gates_own_output_gives_the_admitted_jobs_the_load_and_the_invocation() -> None:
    """The throttle is read, not inferred: jobs, cores and load from the admission line."""
    That(trainround.facts_of(OUTPUT)).equals(FACTS)


def test_output_that_says_nothing_gives_empty_facts_not_zeros() -> None:
    """The control: an older hook's output has no admission line, and that is not 0 jobs."""
    That(trainround.facts_of("pre-commit: phase lint 1\n")).equals(trainround.GateFacts())


def test_a_round_span_carries_the_round_the_verdict_the_failures_and_the_throttle() -> None:
    """A red round is an ERROR span over its own window, with every question's answer a field."""
    argv = trainround.span_argv("/bin/otlp", "mtools", RED)
    That(_flag(argv, "--status")).equals("ERROR")
    That(_flag(argv, "--name")).equals("train.round")
    That((_flag(argv, "--start-ns"), _flag(argv, "--end-ns"))).equals(("1000", "2000"))
    fields = _fields(argv)
    That((fields["round"], fields["members"], fields["verdict"])).equals(("3", "4", "red"))
    That(fields["failed"]).equals("bazel_test; check_hooks")
    That((fields["jobs"], fields["load1"])).equals(("2", "39.4"))
    That(fields["invocation"]).equals(FACTS.invocation)


def test_a_green_round_is_an_ok_span() -> None:
    """The control for the error status."""
    argv = trainround.span_argv("/bin/otlp", "mtools", GREEN)
    That(_flag(argv, "--status")).equals("OK")


def test_the_plan_is_the_span_the_round_sample_and_the_jobs_sample() -> None:
    """Three children when the gate said its jobs; two when it did not."""
    sends = trainround.plan("/bin/otlp", "mtools", RED)
    That(len(sends)).equals(THREE)
    That(_flag(sends[1], "--name")).equals("mikemol.train.round")
    That(_fields(sends[1])).equals({"repo": "mtools", "verdict": "red"})
    That(_flag(sends[2], "--value")).equals("2")
    That(_fields(sends[2])).equals({"repo": "mtools", "cores": "24"})
    That(len(trainround.plan("/bin/otlp", "mtools", GREEN))).equals(TWO)


def test_each_metric_sample_carries_its_own_description() -> None:
    """W2227: the round sample and the jobs sample are described, and not by the same words."""
    sends = trainround.plan("/bin/otlp", "mtools", RED)
    round_text = _flag(sends[1], "--description")
    jobs_text = _flag(sends[2], "--description")
    That(round_text).equals(trainround.DESCRIPTIONS[trainround.ROUND_METRIC])
    That(jobs_text).equals(trainround.DESCRIPTIONS[trainround.JOBS_METRIC])
    round_text = needed(round_text)
    That(round_text).not_equals(jobs_text)


def test_emit_starts_every_child_and_is_silent_without_a_store_or_on_a_failed_spawn() -> None:
    """Fire and forget: the record never changes a verdict."""
    spawned: list[Sequence[str]] = []
    needed(trainround.emit("mtools", RED, ENV, spawned.append))
    That(len(spawned)).equals(THREE)
    holds(not trainround.emit("mtools", RED, NO_STORE, spawned.append))
    That(len(spawned)).equals(THREE)

    def failing(_argv: Sequence[str]) -> None:
        raise OSError

    holds(not trainround.emit("mtools", RED, ENV, failing))
