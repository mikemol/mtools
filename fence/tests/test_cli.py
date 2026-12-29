# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The command line: argument contracts and the refusals, without running a payload."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from mikemol.expect import Having, That, holds, instance, needed

from mikemol.fence import core
from mikemol.fence.cli import main
from mikemol.fence.core import Caps, Result

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

USAGE_EXIT = 2
PIDS_UNDER_TEST = 64


# ⚑ THE TESTS REACH THE COMMAND LINE THROUGH `main` AND NOTHING ELSE: an argv in, an exit code and
# the two streams out, and what the fence is HANDED read from a recorder standing in for the two
# `core` calls that need a cgroup. That is the public surface, so no private name of `cli` is
# imported (W4913), and what a flag means is read where it matters, in the caps and the command
# `core` receives, not in an intermediate record.
#
# ⚑ NO CGROUP IS NEEDED to check what the CLI hands the fence or what it reports, and requiring one
# would make these arms unrunnable in the sandbox where the suite actually runs.


def _result(mem: str, *, bound: tuple[str, ...] = ()) -> Result:
    """One rung, built directly rather than by running a fence.

    Returns:
        A `Result` for cap `mem`, bound by `bound`.

    """
    return Result(
        cmd=("true",),
        caps=Caps(mem=mem),
        duration_s=0.1,
        exit_code=0,
        memory_peak_bytes=1,
        bound_by=bound,
    )


def _record_runs(monkeypatch: pytest.MonkeyPatch) -> list[tuple[tuple[str, ...], Caps]]:
    """Stand in for the one-shot fence: record what the CLI hands it and run nothing.

    Returns:
        the list every call appends its command and its caps to.

    """
    seen: list[tuple[tuple[str, ...], Caps]] = []

    def fake(
        cmd: Sequence[str], caps: Caps | None = None, env: Mapping[str, str] | None = None
    ) -> Result:
        del env
        seen.append((tuple(cmd), caps or Caps()))
        return Result(
            cmd=tuple(cmd), caps=caps or Caps(), duration_s=0.1, exit_code=0, memory_peak_bytes=1
        )

    monkeypatch.setattr(core, "run_once", fake)
    return seen


def _sweep(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], rungs: list[Result]
) -> tuple[int, str, str]:
    """Drive `main --ratchet --json` over rungs the fence is made to report.

    Returns:
        the exit code, then what reached stdout and what reached stderr.

    """

    def fake(cmd: Sequence[str], steps: Sequence[str], base: Caps | None = None) -> list[Result]:
        del cmd, steps, base
        return rungs

    monkeypatch.setattr(core, "ratchet", fake)
    steps = ",".join(str(rung.caps.mem) for rung in rungs)
    rc = main(["--ratchet", steps, "--json", "--", "true"])
    captured = capsys.readouterr()
    return rc, captured.out, captured.err


def _payload(out: str) -> dict[str, object]:
    """Decode a sweep's stdout into its payload, naming the shape when it is not one.

    ⚑⚑ THE SHAPE IS CHECKED BEFORE IT IS INDEXED, because the defect the payload arms catch is a
    payload that is a bare LIST. Indexing a list by a string name raises `TypeError` and the
    reader gets a crash instead of the finding — measured on the F-arm, which reported *list
    indices must be integers* rather than *the answer is not in the payload*.
    ⚑ AND THE NARROWING IS ALSO WHAT KEEPS `json.loads`'s `Any` OUT of every read below it: this
    distribution runs `disallow_any_expr`, so the boundary is the one place to state it.

    Returns:
        the decoded mapping.

    """
    decoded: object = json.loads(out)
    decoded = instance(
        decoded,
        dict,
        (
            f"the emitted payload is a bare {type(decoded).__name__}, so it carries the "
            f"ladder and not the sweep's answer — a consumer must re-derive the binding "
            f"rung; got {out[:200]!r}"
        ),
    )
    payload: dict[str, object] = decoded
    return payload


# What the flags mean, checked against what the fence is handed, not against the help text.


def test_separator_is_stripped(monkeypatch: pytest.MonkeyPatch) -> None:
    """The `--` separator does not reach the payload."""
    seen = _record_runs(monkeypatch)
    That(main(["--", "true"])).equals(0)
    That(seen).equals([(("true",), Caps())])


def test_caps_parse(monkeypatch: pytest.MonkeyPatch) -> None:
    """Cap flags land on their fields, with `--pids` typed as an int."""
    seen = _record_runs(monkeypatch)
    main(["--mem", "2G", "--pids", "64", "--", "true"])
    That(seen).equals([(("true",), Caps(mem="2G", pids=PIDS_UNDER_TEST))])


def test_observe_defaults_off(monkeypatch: pytest.MonkeyPatch) -> None:
    """`--observe` is opt-in; its absence is not a cap, and a cap without it is not refused."""
    seen = _record_runs(monkeypatch)
    That(main(["--mem", "1G", "--", "true"])).equals(0)
    That(len(seen)).equals(1)


# ⚑ EVERY REFUSAL IS A `SystemExit(2)` FROM argparse, not a silent precedence rule.


def test_no_command_is_refused() -> None:
    """A fence with nothing to fence is a usage error, not an empty success."""
    with pytest.raises(SystemExit) as e:
        main([])
    That(e.value.code).equals(USAGE_EXIT)


@pytest.mark.parametrize(
    "extra",
    [
        ["--mem", "1G"],
        ["--swap", "0"],
        ["--pids", "8"],
        ["--io", "259:0 wbps=1048576"],
        ["--ratchet", "2G,1G"],
    ],
)
def test_observe_refuses_to_combine_with_a_cap(extra: list[str]) -> None:
    """Refuse rather than resolve an incoherent instruction.

    ⚑ NOT A PRECEDENCE RULE. "observe" plus "cap this" has two bad resolutions: a fence that
    does not fence, or a run the caller believed was read-only that quietly kills its
    payload. Guessing between them is how either happens, so it refuses.
    """
    with pytest.raises(SystemExit) as e:
        main([*extra, "--observe", "--", "true"])
    That(e.value.code).equals(USAGE_EXIT)


def test_observe_alone_is_accepted_by_the_parser(monkeypatch: pytest.MonkeyPatch) -> None:
    """The T-arm: `--observe` with no cap is accepted and the fence is handed no cap."""
    seen = _record_runs(monkeypatch)
    needed(main(["--observe", "--", "true"]) == 0)
    That(seen).equals([(("true",), Caps())])


# The sweep's ANSWER must be in the machine-readable stream, not only in prose.
#
# ⚑⚑⚑ REPORTED BY `cassian-observability` FROM THE CONSUMING SIDE, and the route is the finding.
# They tracked OOM kills on their host for four ticks and reported a load incident, then read the
# enforced limits out of the KERNEL's own OOM dumps and recognised a clean descending ladder —
# 1 GiB, 512, 256, 128, 64, 32, 16, 8, 4 — which is a `--ratchet` sweep doing exactly what it is
# designed to do. Their measurement of this tool's own voice: **zero** `BOUND BY` lines in 24h,
# against 34 journal lines mentioning "fence" that were all the kernel's records rather than ours.
#
# ⚑⚑ AND THE GAP IS NARROWER AND SHARPER THAN *the information is missing*. Per-rung `bound_by`
# was already in the payload; what was absent is the SYNTHESIS — which rung bound, the one thing
# a sweep exists to compute. A consumer received the ladder and had to re-derive the answer the
# tool had already rendered for humans. Measured before the repair: `--json --ratchet 64M,32M`
# emitted a bare array with no synthesis field anywhere.
#
# ⚑ THEIR OWN FRAMING IS THE JUSTIFICATION: *"the binding constraint is the answer a ratchet
# sweep exists to produce"*, and it was on a stream nobody collects. They explicitly offered
# that the gap might be theirs to close by capturing stderr — it is not; the payload is the right
# home, because a caller already parsing stdout should not need a second channel for the answer.
#
# ⚑⚑⚑ EVERY ARM BELOW READS THE STREAM `main` WRITES. Arms that called the payload builder
# directly all passed with the emit line reverted to the bare array: an unwired payload, the
# synthesis computed and then not shipped, satisfied every one of them. The subject is what a
# consumer RECEIVES, and nothing short of reading the stream measures that.


def test_the_binding_rung_is_named_in_the_payload(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """⚑⚑⚑ THE ANSWER, AS A FIELD RATHER THAN AS PROSE.

    Without it a consumer scans the ladder for the last entry with a non-empty `bound_by` —
    re-deriving what the tool already computed and rendered for humans.
    """
    rungs = [_result("64M"), _result("8M", bound=("MEMORY, THROTTLED",))]
    _, out, _ = _sweep(monkeypatch, capsys, rungs)
    payload = _payload(out)
    That(payload["bound_at"]).equals(
        "8M",
        (
            f"the sweep's answer is not in its payload; got {payload.get('bound_at')!r} — a "
            f"consumer must then re-derive the binding rung from the ladder"
        ),
    )
    That(payload["bound_by"]).equals(
        ["MEMORY, THROTTLED"],
        (f"the binding rung is named but not WHY it bound; got {payload.get('bound_by')!r}"),
    )
    holds(payload["completed_within_all"] is False)


def test_nothing_binding_reports_null_rather_than_omitting_the_key(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """⚑⚑ ABSENT AND NULL ARE DIFFERENT CLAIMS TO A PARSER.

    A missing key reads as *this tool does not report that*; a null reads as *it reports there
    was none*. The first sends a consumer looking for another source — which is exactly the
    trip `cassian-observability` made to the kernel's OOM dumps — and the second closes the
    question. This repository's absence-versus-unavailable distinction, at a JSON boundary.
    """
    _, out, _ = _sweep(monkeypatch, capsys, [_result("64M"), _result("32M")])
    payload = _payload(out)
    Having(payload).contains(
        "bound_at",
        (
            "the key is absent when nothing bound, so a consumer cannot distinguish "
            "*no binding constraint* from *this tool does not report one*"
        ),
    )
    That(payload["bound_at"]).is_same(None)
    holds(payload["completed_within_all"] is True)


def test_every_rung_survives_beside_the_synthesis(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """⚑ THE LADDER IS NOT REPLACED BY ITS SUMMARY, and this is the control.

    A payload carrying only the answer would be smaller and worse: the rungs are what let a
    reader check the synthesis rather than trust it, and `cassian-observability` reconstructed
    an entire sweep from rung-level evidence alone. Summarising IS the repair; summarising
    INSTEAD would be the truncation defect this tree has already measured in its own arms.
    """
    rungs = [_result("64M"), _result("32M"), _result("8M", bound=("MEM",))]
    _, out, _ = _sweep(monkeypatch, capsys, rungs)
    payload = _payload(out)
    got = payload["rungs"]
    got = instance(got, list, f"the rungs are not a list; payload was {payload!r}")
    # ⚑ NARROWED BY ASSERTION, NOT BY A SUPPRESSION. `ResultJSON` is `dict[str, object]`, so
    # indexing into a rung leaks through `disallow_any_expr` unless each hop is checked. A
    # `type: ignore` here would be this repository's first suppression, bought to save a line.
    caps: list[object] = []
    for item in got:
        rung = instance(item, dict, f"a rung is not a mapping: {item!r}")
        entry = rung["caps"]
        entry = instance(entry, dict, f"a rung's caps are not a mapping: {entry!r}")
        caps.append(entry["mem"])
    That(caps).equals(
        ["64M", "32M", "8M"],
        (f"the ladder did not survive into the payload beside its summary; got {caps!r}"),
    )


def test_the_payload_the_sweep_emits_is_the_one_with_the_answer(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """⚑⚑⚑ THE STREAM SPLIT: JSON on stdout, narration on stderr, exit code 0.

    ⚑ IT ASSERTS THE STREAM SPLIT, because the payload landing on stderr would satisfy a looser
    check while breaking the contract this CLI states in `_note`: narration on stderr,
    machine-readable on stdout, so a caller piping stdout into a parser gets JSON and nothing
    else.
    """
    rungs = [_result("64M"), _result("8M", bound=("MEMORY, THROTTLED",))]
    rc, out, err = _sweep(monkeypatch, capsys, rungs)
    That(rc).equals(
        0,
        (
            "a completed sweep reports success even when a cap bound — the binding cap is the "
            "ANSWER, so a nonzero code would conflate it with a failure to measure"
        ),
    )
    payload = _payload(out)
    That(payload["bound_at"]).equals(
        "8M",
        (
            f"the EMITTED payload does not carry the sweep's answer — the synthesis exists "
            f"but is not what reaches stdout; got {out!r}"
        ),
    )
    Having(err).lacks(
        "bound_at",
        (
            "the machine-readable payload leaked onto stderr, which breaks the stream split a "
            "caller relies on when piping stdout into a parser"
        ),
    )
