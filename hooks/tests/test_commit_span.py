# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for the commit's three spans: one trace, two phases, the verdict's own status (W1440).

⚑ NO PROGRAM IS STARTED: the spawn is a recorder. The controls are what makes a trace lie: a child
span not pointing at the commit span, a phase boundary that is not shared (queued must END where
gating STARTS or the gap is time nobody accounts for), a refusal reading as OK, and a run with no
store configured or no verdict line starting anything.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from mikemol.expect import Having, That, holds, present

from mikemol.hooks import commit_kata, commit_span

if TYPE_CHECKING:
    from collections.abc import Sequence

    import pytest

COMMITTED = "COMMITTED mtools abc1234 W9: a subject [PUSHED]\n"
REFUSED = "pre-commit: gate jobs=4\nREFUSED mtools (rc=1): the cause is above\n"
MOMENTS = commit_span.Moments(100, 160, 400)
IDS = commit_span.Ids("t" * 32, "c" * 16, "q" * 16, "g" * 16)
THREE = 3
ENV = {commit_span.BIN_ENV: "/opt/mikemol-otlp", commit_span.ENDPOINTS_ENV: "/host/endpoints.json"}


def _plan(text: str) -> list[list[str]]:
    event = commit_span.verdict_of(text)
    event = present(event)
    return commit_span.plan("otlp", event, "W9", (IDS, commit_span.pieces(MOMENTS, IDS)))


def _flag(argv: Sequence[str], name: str) -> str:
    return argv[argv.index(name) + 1]


def test_the_verdict_is_the_last_verdict_line_and_nothing_else_counts() -> None:
    """Gate chatter before it is ignored; output with no verdict line gives no event."""
    event = commit_span.verdict_of(REFUSED)
    event = present(event)
    That((event["verdict"], event["repo"])).equals(("REFUSED", "mtools"))
    That(commit_span.verdict_of("pre-commit: gate jobs=4\n")).is_same(None)


def test_the_phases_meet_at_the_lease_and_together_cover_the_whole() -> None:
    """The wait ends where the gate starts, and the commit span is submit to verdict."""
    whole, queued, gating = commit_span.pieces(MOMENTS, IDS)
    That((whole.start_ns, whole.end_ns)).equals((100, 400))
    That((queued.start_ns, queued.end_ns)).equals((100, 160))
    That((gating.start_ns, gating.end_ns)).equals((160, 400))
    That(queued.end_ns).equals(gating.start_ns)


def test_three_argvs_share_one_trace_and_the_children_name_the_commit_as_parent() -> None:
    """The commit span has no parent; both phases point at it; all three carry the trace id."""
    commit, queued, gating = _plan(COMMITTED)
    Having(commit).lacks("--parent-id")
    That(_flag(queued, "--parent-id")).equals(IDS.commit)
    That(_flag(gating, "--parent-id")).equals(IDS.commit)
    That({_flag(a, "--trace-id") for a in (commit, queued, gating)}).equals({IDS.trace})
    names = [_flag(a, "--name") for a in (commit, queued, gating)]
    That(names).equals(["commit", "commit.queued", "commit.gating"])


def test_attributes_name_the_repo_waypoint_sha_and_verdict() -> None:
    """The fields a panel groups by ride on every span, and the namespace is the repo."""
    commit = _plan(COMMITTED)[0]
    That(_flag(commit, "--namespace")).equals("mtools")
    fields = [commit[i + 1] for i, word in enumerate(commit) if word == "--field"]
    That(fields).equals(["repo=mtools", "waypoint=W9", "sha=abc1234", "verdict=COMMITTED"])


def test_a_refusal_is_an_error_span_and_a_landing_is_ok() -> None:
    """The control: REFUSED must not read as OK in the trace."""
    That(_flag(_plan(COMMITTED)[0], "--status")).equals("OK")
    That(_flag(_plan(REFUSED)[0], "--status")).equals("ERROR")


def test_emit_starts_three_children_when_a_binary_and_a_store_are_configured() -> None:
    """The positive control: configured and a verdict present, three spawns."""
    started: list[Sequence[str]] = []
    That(commit_span.emit(COMMITTED, MOMENTS, "W9", ENV, started.append)).equals(THREE)
    That([a[0] for a in started]).equals(["/opt/mikemol-otlp"] * THREE)


def test_emit_starts_nothing_without_a_store_or_a_verdict() -> None:
    """No MIKEMOL_ENDPOINTS, or no verdict line: silent, nothing spawned."""
    started: list[Sequence[str]] = []
    no_store = {commit_span.BIN_ENV: "/opt/mikemol-otlp"}
    That(commit_span.emit(COMMITTED, MOMENTS, "W9", no_store, started.append)).equals(0)
    That(commit_span.emit("no verdict here\n", MOMENTS, "W9", ENV, started.append)).equals(0)
    holds(not started)


def test_a_child_that_cannot_start_never_raises_into_the_commit() -> None:
    """The control: the first spawn raising OSError gives 0 started and no exception."""

    def broken(argv: Sequence[str]) -> None:
        del argv
        raise OSError

    That(commit_span.emit(COMMITTED, MOMENTS, "W9", ENV, broken)).equals(0)


STACK_OK = (
    "COMMITTED mtools aaa1111 W1: first [PUSHED]\nCOMMITTED mtools bbb2222 W2: second [PUSHED]\n"
)
STACK_BAD = (
    "COMMITTED mtools aaa1111 W1: first [LOCAL]\nREFUSED mtools (rc=1): the cause is above\n"
)


def test_a_stack_folds_into_one_event_committed_only_when_every_entry_is() -> None:
    """Two COMMITTED lines make one COMMITTED event with both shas and the count."""
    event = commit_span.stack_event(STACK_OK)
    event = present(event)
    That(event["verdict"]).equals("COMMITTED")
    That(event["sha"]).equals("aaa1111,bbb2222")
    That(event["entries"]).equals("2")


def test_a_stack_with_one_refusal_reads_as_that_refusal() -> None:
    """The control: a COMMITTED then a REFUSED is REFUSED, so the trace is an ERROR."""
    event = commit_span.stack_event(STACK_BAD)
    event = present(event)
    That(event["verdict"]).equals("REFUSED")
    That(commit_span.stack_event("no verdict\n")).is_same(None)


def test_a_stack_is_one_trace_named_commit_stack_with_its_waypoints_joined() -> None:
    """Three spans, not one per entry: the shared gate is counted once."""
    started: list[Sequence[str]] = []
    count = commit_span.emit_stack(STACK_OK, MOMENTS, ["W1", "W2"], ENV, started.append)
    That(count).equals(THREE)
    names = [_flag(a, "--name") for a in started]
    That(names).equals(["commit.stack", "commit.stack.queued", "commit.stack.gating"])
    fields = [started[0][i + 1] for i, word in enumerate(started[0]) if word == "--field"]
    Having(fields).contains("waypoint=W1,W2")
    Having(fields).contains("entries=2")


INV_ONE = "83efeedc-ab75-4cd5-a1d4-8a667410852a"
INV_TWO = "9761e453-aeb8-47a9-ad60-16f86145de39"
BUILT = (
    f"Streaming build results to: http://h:8080/invocation/{INV_ONE}\n"
    f"Streaming build results to: http://h:8080/invocation/{INV_TWO}\n"
    f"Streaming build results to: http://h:8080/invocation/{INV_ONE}\n"
)


def test_the_gates_bazel_invocations_are_named_once_each_in_order() -> None:
    """A gate runs the prebuild and the test run: each distinct id once, nothing when none."""
    That(commit_span.invocations_of(BUILT)).equals(f"{INV_ONE},{INV_TWO}")
    holds(not commit_span.invocations_of("http://h/invocation/not-a-uuid\n"))


def test_the_verdict_event_carries_the_invocations_only_when_the_output_prints_any() -> None:
    """The key is absent for a gate that printed none, so older panels read the same event."""
    event = commit_span.verdict_of(BUILT + COMMITTED)
    event = present(event)
    That(event["invocations"]).equals(f"{INV_ONE},{INV_TWO}")
    plain = commit_span.verdict_of(COMMITTED)
    plain = present(plain)
    Having(plain).lacks("invocations")


def test_a_stack_event_carries_the_invocations_too() -> None:
    """One gate is one trace, so its bazel invocations ride on the stack's event."""
    event = commit_span.stack_event(BUILT + STACK_OK)
    event = present(event)
    That(event["invocations"]).equals(f"{INV_ONE},{INV_TWO}")
    plain = commit_span.stack_event(STACK_OK)
    plain = present(plain)
    Having(plain).lacks("invocations")


def test_the_invocations_ride_on_every_span_of_the_trace_as_a_field() -> None:
    """The field is how a gate's span is joined to BuildBuddy: it is on all three spans."""
    for argv in _plan(BUILT + COMMITTED):
        fields = [argv[i + 1] for i, word in enumerate(argv) if word == "--field"]
        Having(fields).contains(f"invocations={INV_ONE},{INV_TWO}")


def test_the_tee_buffer_writes_through_and_keeps_a_copy(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Live output is unchanged: standard output sees each write at once, the buffer keeps it."""
    tee = commit_kata.TeeBuffer()
    That(tee.write("COMMITTED x\n")).equals(len("COMMITTED x\n"))
    That(capsys.readouterr().out).equals("COMMITTED x\n")
    That(tee.getvalue()).equals("COMMITTED x\n")
