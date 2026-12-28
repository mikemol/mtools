# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The earlier reviewers' findings on the W2724 forced-copy device, each answered by name.

W3498, under W3252. The source is the three warm checks of the review loop on W2724: R481 (of r4),
R493 (of r5) and R510 (of r6), their verdict files kept host-side. Every row of those files that was
not CONSISTENT is here: CONTRADICTS, UNWARRANTED and UNVERIFIED, 42 rows (12, 18 and 12). A
CONSISTENT row asked nothing of the device.

⚑ AN ANSWER IS A NAME THAT A TEST OF THIS DIRECTORY CAN LOOK UP, not a sentence. A finding is
answered by tests of the device's test module (`tests`, each a `def test_` of the pinned bytes), by
rows of the plant table (`rows`, each measured by the shard targets: the plant the finding named
is killed or, where the device is meant to be unharmed, survives), by a phrase the module no longer
contains (`absent`), or, for a half the device does not answer yet, by a card (`card`). A finding
with no test, row or absent phrase and no card must say in `note` why nothing is left to answer
(its instrument or its evidence is gone, or the claim was about the author's report and not the
device).

⚑ WHAT THIS IS NOT. It is not a re-run of the reviewers' own probes: their instruments were not
kept (R493's matrix scripts are gone, R510's are host-side scratch). The plant rows are this
directory's own re-derivation of the plants they named, measured on main's text (W3501), and where
a finding named a plant with no row it says so and carries a card. `slice2` names tests of the
change that adds the template-config witness (review/w3251-s2-r2, not landed), which join `tests`
when it lands and the table is re-pinned.

⚑ THE GAP, STATED: no input here holds the slice's bytes, so a `slice2` name is NOT checked to be a
test the slice defines; the only check is that the device's module does not yet define it. A
slice-2 name is therefore never an answer by itself: a finding resting on it alone is reported as
unanswered, and a test pins that no finding does.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Finding:
    """One non-CONSISTENT row of a warm check, and what answers it.

    Attributes:
        source: R481, R493 or R510.
        id: the row's id in the verdict file.
        verdict: CONTRADICTS, UNWARRANTED or UNVERIFIED.
        tests: tests of the device's test module that answer it.
        rows: plant rows (by label) whose measured verdict answers it.
        slice2: tests of the unlanded template-config slice that answer it.
        absent: phrases the device's test module must no longer contain.
        card: the card that holds what is still open, or "".
        note: what the finding was, and why the answer is the answer.

    """

    source: str
    id: str
    verdict: str
    tests: tuple[str, ...] = ()
    rows: tuple[str, ...] = ()
    slice2: tuple[str, ...] = ()
    absent: tuple[str, ...] = ()
    card: str = ""
    note: str = ""


_ENV = "test_every_test_of_this_module_starts_in_the_constructed_environment"
_MARK = (
    "test_every_test_of_this_module_names_the_environment_fixture_and_the_template_was_built_in_it"
)
_ALLOW = "test_the_environment_the_controls_run_under_is_built_from_an_allowlist"
_CEILING = "test_the_ceiling_hides_every_repository_at_or_above_it_and_none_below"
_GIT_MAJOR = "test_the_git_these_tests_ran_on_is_the_major_version_they_were_measured_on"
_DOUBLE = "test_a_process_the_hook_double_forks_is_found_by_descent_and_ended"
_FAMILY = "test_a_straggler_with_a_child_of_its_own_is_ended_with_it_by_a_second_sweep"
_BYSTANDER = "test_a_child_the_test_already_had_is_not_the_devices_and_is_left_alone"
_FINALLY = "test_a_failure_inside_the_forced_copy_still_ends_every_process"
_LEAK = "test_a_leaked_copy_of_the_gate_fails_the_release_by_assertion_and_never_hangs"
_WRITERS = "test_the_writer_set_is_what_separates_a_closed_gate_from_one_with_a_leaked_end"
_PIDFD = "test_the_pidfd_wait_is_one_blocking_poll_and_no_sched_yield_spin_is_made"
_BLOCKED = "test_each_wait_of_the_device_is_seen_blocked_in_the_kernel"
_HOLD_SPIN = "test_a_hold_wait_that_polls_with_no_timeout_in_a_loop_is_never_seen_blocked"
_EXIT_SPIN = "test_an_exit_wait_that_polls_wait_in_a_loop_is_never_seen_blocked"
_REAPED = "test_a_daemon_reaped_before_the_release_loop_is_released_and_not_failed"
_TEMPLATE = "test_a_repository_built_under_a_hostile_caller_has_the_config_of_one_built_under_none"
_LETS_THROUGH = "test_a_hermetic_that_lets_a_caller_variable_through_changes_the_config_it_builds"
_SUBREAPER = "test_a_refused_subreaper_call_fails_the_test_naming_the_errno"
# How many rows of each warm check were not CONSISTENT, as counted in the verdict files.
COUNTS: dict[str, int] = {"R481": 12, "R493": 18, "R510": 12}

_TIME_BOUND = "W3251"  # slice 6: the device's own non-wall bound

_NOT_REPLAYED = "the reviewer's own instrument or evidence was not kept"
_RESULT = "CONTRADICTS"

FINDINGS: tuple[Finding, ...] = (
    # R481, the warm check of r4 (5bc337bb)
    Finding(
        "R481",
        "ROOT",
        _RESULT,
        tests=(_ALLOW, _ENV),
        rows=("M1",),
        note="the environment is an allowlist, and a GIT_ prefix strip is killed",
    ),
    Finding(
        "R481",
        "V7",
        "UNWARRANTED",
        tests=(_ENV,),
        note=(
            "the invariant is stated in the module; the pinned names include GIT_ATTR_NOSYSTEM; "
            "the hook interpreter is /bin/sh by absolute path"
        ),
    ),
    Finding(
        "R481",
        "V8",
        _RESULT,
        absent=("under load",),
        note="the phrase 'under load' left the module's comments and docstrings",
    ),
    Finding(
        "R481",
        "V11",
        _RESULT,
        tests=(_MARK,),
        rows=("P2",),
        note=(
            "every test names the environment fixture; a module mark replaced by per-test marks "
            "that skip one test is killed"
        ),
    ),
    Finding(
        "R481",
        "V12",
        _RESULT,
        tests=(_DOUBLE, _FAMILY),
        rows=("P4", "P4b", "P4c"),
        note=(
            "liveness is by descent under a subreaper, not by working directory; P4 (setsid) "
            "survives by design because the subreaper still finds it"
        ),
    ),
    Finding(
        "R481",
        "V14",
        "UNWARRANTED",
        tests=(_FINALLY,),
        rows=("M3",),
        note=(
            "a forced failure after the daemon is held still ends every process, and a close "
            "outside the finally is killed"
        ),
    ),
    Finding(
        "R481",
        "V15",
        _RESULT,
        tests=(_LEAK,),
        rows=("A-M6",),
        note=(
            "a device that never releases fails by assertion; the 'no deterministic mutant' "
            "residue is gone"
        ),
    ),
    Finding(
        "R481",
        "V19",
        "UNWARRANTED",
        tests=(_PIDFD, _BLOCKED),
        note=(
            "the waits are a pidfd poll and a wait4 through the syscall, and each is seen blocked "
            "in the kernel"
        ),
    ),
    Finding(
        "R481",
        "V20",
        _RESULT,
        tests=(_HOLD_SPIN, _EXIT_SPIN),
        rows=("P3", "P3b"),
        card=_TIME_BOUND,
        note=(
            "the busy waits are gone and a return to a spin is killed; what a daemon that never "
            "ends is decided by in the device's own target is the time bound, open"
        ),
    ),
    Finding(
        "R481",
        "V21",
        "UNWARRANTED",
        tests=(_ALLOW,),
        card="W3502",
        note=(
            "PATH is pinned to system directories and a wrapper first on the caller's PATH is "
            "planted; which git binary it is, by version and realpath, is not asserted"
        ),
    ),
    Finding(
        "R481",
        "V24",
        "UNVERIFIED",
        note=f"R433's matrix scripts: {_NOT_REPLAYED}; the allowlist is witnessed in-suite, by M1",
    ),
    Finding(
        "R481",
        "V27",
        "UNVERIFIED",
        note=(
            "the author's pytest and BES run, read here through a stub; the device's tests and the "
            "plants now run as bazel targets (W3501)"
        ),
    ),
    # R493, the warm check of r5 (d29af5d6)
    Finding(
        "R493",
        "ROOT",
        _RESULT,
        tests=(_CEILING, _FAMILY),
        rows=("R6a", "R6b", "P4c"),
        note=(
            "the ceiling is the case directory's parent and a lower one is killed; the sweep runs "
            "to a fixpoint and a one-pass sweep is killed"
        ),
    ),
    Finding(
        "R493",
        "V5",
        "UNWARRANTED",
        tests=(_GIT_MAJOR,),
        rows=("R6d",),
        card="W3502",
        note=(
            "the major is asserted and a moved major is killed; the version and realpath are not "
            "recorded"
        ),
    ),
    Finding(
        "R493",
        "V7",
        _RESULT,
        tests=(_ENV,),
        note=(
            "PYTEST_CURRENT_TEST is named in the module as pytest's own and excluded from the "
            "exact-names check"
        ),
    ),
    Finding(
        "R493",
        "V9",
        "UNWARRANTED",
        tests=(_REAPED,),
        rows=("A-subreaper", "P1"),
        note=(
            "the daemon being the test's child is asserted, and a subreaper never set or set after "
            "the fork is killed"
        ),
    ),
    Finding(
        "R493",
        "V10",
        _RESULT,
        tests=(_FAMILY,),
        rows=("P4b", "P4c"),
        note="a straggler's own child is ended by the second pass",
    ),
    Finding(
        "R493",
        "V11",
        _RESULT,
        tests=(_FAMILY,),
        rows=("P4c",),
        note="no process the device started outlives it, including the straggler's child",
    ),
    Finding(
        "R493",
        "V15",
        _RESULT,
        tests=(_LEAK,),
        rows=("A-M6", "A-M6b"),
        note=(
            "a device that never releases is killed by assertion, not by a wall clock; this "
            "instrument ends a suite only by the absence witness"
        ),
    ),
    Finding(
        "R493",
        "V17",
        "UNWARRANTED",
        rows=("A-M6", "A-M6b"),
        note=(
            "the absence witness's rule held; on main A-M6 and A-M6b are KILLED by assertion, so "
            "the HUNG path is not exercised by any row"
        ),
    ),
    Finding(
        "R493",
        "V18",
        "UNWARRANTED",
        tests=(_LEAK, _WRITERS),
        rows=("A-M6", "A-M6b", "A-M6c"),
        note=(
            "the item 2 ruling: killed in-suite by an assertion over the gate's writers read from "
            "/proc, with no wall bound"
        ),
    ),
    Finding(
        "R493",
        "V22",
        "UNVERIFIED",
        note=(
            "the author's BES and recut checks, not read there; the shard targets and the "
            "instrument tests are bazel runs of committed bytes (W3501)"
        ),
    ),
    Finding(
        "R493",
        "P2",
        "UNWARRANTED",
        tests=(_MARK,),
        rows=("P2",),
        note=(
            "the mark removed from one test is killed, and the witness covers every collected test"
        ),
    ),
    Finding(
        "R493",
        "P3",
        "UNWARRANTED",
        tests=(_HOLD_SPIN, _EXIT_SPIN),
        rows=("P3", "P3b"),
        note=(
            "a spin in either wait is killed by the observer that sees the wait blocked in the "
            "kernel"
        ),
    ),
    Finding(
        "R493",
        "C-ROOT",
        "UNWARRANTED",
        tests=(_MARK, _TEMPLATE, _LETS_THROUGH),
        rows=("P2", "P2b"),
        note=(
            "tests and the template fixture are pinned; the template's config bytes under a "
            "hostile caller are pinned by slice 2 (W4676), which landed"
        ),
    ),
    Finding(
        "R493",
        "C-V12",
        _RESULT,
        tests=(_FAMILY, _BYSTANDER),
        rows=("P4c", "P5"),
        note=(
            "a straggler's child is ended and a bystander child is left alone, both ways of the "
            "class"
        ),
    ),
    Finding(
        "R493",
        "C-V15",
        _RESULT,
        tests=(_LEAK,),
        rows=("A-M6",),
        note="the lifetime assertion has a deterministic kill that is not a wall clock",
    ),
    Finding(
        "R493",
        "C-V20",
        _RESULT,
        tests=(_HOLD_SPIN, _EXIT_SPIN),
        rows=("P3", "P3b"),
        card=_TIME_BOUND,
        note=(
            "a return to the spin is killed; a process that never ends is still the bazel wall "
            "timeout's in the device's own target, which the time bound slice owns"
        ),
    ),
    Finding(
        "R493",
        "C-V7",
        "UNWARRANTED",
        tests=(_ENV, _ALLOW),
        note=(
            "the invariant is stated with PYTEST_CURRENT_TEST named and the ceiling at the case "
            "directory's parent"
        ),
    ),
    Finding(
        "R493",
        "C-V21",
        "UNWARRANTED",
        tests=(_ALLOW,),
        card="W3502",
        note="the wrapper first on PATH is closed; which git decides the verdict is the open class",
    ),
    # R510, the warm check of r6 (93cc673c)
    Finding(
        "R510",
        "F1b-class",
        _RESULT,
        tests=(_MARK, _TEMPLATE, _LETS_THROUGH),
        rows=("P2b",),
        note=(
            "the template's config under a hostile GIT_CONFIG_PARAMETERS or GIT_DIR is slice 2's "
            "witness (W4676, landed), with plants P2c and P2d"
        ),
    ),
    Finding(
        "R510",
        "F1c",
        _RESULT,
        tests=(_GIT_MAJOR,),
        rows=("R6d",),
        card="W3502",
        note="the realpath and the full version are not recorded; only the major is asserted",
    ),
    Finding(
        "R510",
        "F2b",
        _RESULT,
        tests=(_BYSTANDER, _FINALLY),
        rows=("P5",),
        note=(
            "the sweep is scoped to the device and the witness compares against the test's "
            "children before the device; P5 survives on main, as the test says"
        ),
    ),
    Finding(
        "R510",
        "F2d-class",
        _RESULT,
        tests=(_WRITERS, _LEAK),
        rows=("A-M6", "A-M6b", "A-M6c"),
        note=(
            "the release is closing the write end and is asserted from the gate's writers in "
            "/proc; the dropped-flag and duplicate-end mutants are killed by assertion, none hangs"
        ),
    ),
    Finding(
        "R510",
        "C-residue-a",
        "UNWARRANTED",
        tests=(_WRITERS,),
        rows=("A-M6b",),
        note=(
            "the in-suite construction the reviewer named is the landed device: the hook opens the "
            "gate before it signals"
        ),
    ),
    Finding(
        "R510",
        "C-instr-wall",
        _RESULT,
        note=(
            "the instrument that decided a suite by subprocess timeout=120 is replaced: this one "
            "ends a suite only by mutate_runner's absence witness and imports no subprocess; the "
            "kept r6 instrument is not a deliverable"
        ),
    ),
    Finding(
        "R510",
        "C-instr-provenance",
        "UNWARRANTED",
        note=(
            "the quoted verdicts came from a pre-cut tree; the verdicts here come from the "
            "committed blob named by the table's pin, run by bazel targets"
        ),
    ),
    Finding(
        "R510",
        "C-bystanders",
        _RESULT,
        card="W3503",
        note=(
            "_children does not reap and says so (R510), but no test pins that an exited bystander "
            "is still its owner's to reap"
        ),
    ),
    Finding(
        "R510",
        "C-spin-test",
        "UNWARRANTED",
        tests=(_HOLD_SPIN, _EXIT_SPIN),
        rows=("P3", "P3b"),
        note=(
            "the spy test is replaced by an observer; P3c (a WNOHANG spin) and P3d (a poll(0) "
            "spin) are planted inside the module and killed"
        ),
    ),
    Finding(
        "R510",
        "C-bazel",
        "UNVERIFIED",
        note=(
            "BES 9979ced7 was not read by the reviewer; the targets here are the bazel runs of "
            "W3501"
        ),
    ),
    Finding(
        "R510",
        "C-recut",
        "UNVERIFIED",
        note="the reviewer read the graph delta; graph_fresh is a bazel target of this change",
    ),
    Finding(
        "R510",
        "C-stale-docs",
        _RESULT,
        tests=(_SUBREAPER,),
        absent=("what the device started is exactly the test's",),
        note=(
            "settled by W4677: the _set_subreaper docstring says the children are a superset of "
            "what the device started, and a refused call fails naming the flag and the errno"
        ),
    ),
)


_CARD_WIDTH = 40  # a finding with no reference and no card must say in more than a word why


def problems(
    findings: tuple[Finding, ...],
    device: str,
    labels: frozenset[str],
) -> list[str]:
    """Return what is wrong between the findings, the device's test module and the plant table.

    Args:
        findings: the table.
        device: the device's test module, as text.
        labels: the plant table's row labels.

    Returns:
        one line for each duplicated finding, wrong count, unknown verdict, test that is no `def` of
        the module, row that is no label of the table, phrase still in the module, slice-2 name
        already in the module (it belongs in `tests` now; no name is checked AGAINST the slice,
        which no input here holds), malformed card, and finding with nothing
        to answer it and no stated reason.

    """
    found: list[str] = []
    seen: set[tuple[str, str]] = set()
    for item in findings:
        key = (item.source, item.id)
        if key in seen:
            found.append(f"{item.source} {item.id}: listed twice")
        seen.add(key)
        if item.verdict not in {"CONTRADICTS", "UNWARRANTED", "UNVERIFIED"}:
            found.append(f"{item.source} {item.id}: verdict {item.verdict} is not one of the three")
        found.extend(
            f"{item.source} {item.id}: test {name} is no def of the device's test module"
            for name in item.tests
            if f"def {name}(" not in device
        )
        found.extend(
            f"{item.source} {item.id}: row {label} is no row of the plant table"
            for label in item.rows
            if label not in labels
        )
        found.extend(
            f"{item.source} {item.id}: the module still contains {phrase!r}"
            for phrase in item.absent
            if phrase in device
        )
        found.extend(
            f"{item.source} {item.id}: {name} is in the module now: move it to tests"
            for name in item.slice2
            if f"def {name}(" in device
        )
        if item.card and not (item.card[0] == "W" and item.card[1:].isdigit()):
            found.append(f"{item.source} {item.id}: card {item.card!r} is not a symbol")
        answered = item.tests or item.rows or item.absent or item.card
        if not answered and len(item.note) <= _CARD_WIDTH:
            found.append(f"{item.source} {item.id}: nothing answers it and no reason is given")
    for source, count in COUNTS.items():
        have = len([item for item in findings if item.source == source])
        if have != count:
            found.append(f"{source}: {have} findings listed, {count} in its verdict file")
    return found
