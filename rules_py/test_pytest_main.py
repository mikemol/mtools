# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for the per-test duration ceiling in the py_test entry point (mtools:W935).

⚑ THE FAST MODULE IS THE POSITIVE CONTROL: without it, a run that fails over the ceiling cannot be
told from an entry point that fails everything. Each arm runs pytest on a module written into
tmp_path, with a ceiling small enough that a short sleep crosses it.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

import pytest_main
from mikemol.expect import Having, That, holds, needed

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

_CEILING = 0.05
_SLEEP = 0.2
_SMALL_TIMEOUT_S = 60
_MEDIUM_CEILING_S = 75.0
_PASSED = 0
_FAILED = 1
_ARGS = ["-q", "-p", "no:cacheprovider"]
_SLOW = (
    "import time\n\n\ndef test_slow():\n"
    f"    end = time.process_time() + {_SLEEP}\n"
    "    while time.process_time() < end:\n"
    "        pass\n"
)
_WAITS = f"import time\n\n\ndef test_waits():\n    time.sleep({_SLEEP})\n"
_FAST = "def test_fast():\n    assert True\n"
_RED = "def test_red():\n    assert False\n"


def _module(tmp_path: Path, body: str) -> str:
    """Write a one-test module under a name no other arm uses, and name it for pytest.

    ⚑ ONE BASENAME PER ARM: the nested runs share this process's module table, and a second
    `test_probe` is "import file mismatch" at collection, which exits 2 and reads as the code under
    test.

    Returns:
        the module's path as a string.

    """
    path = tmp_path / f"test_{tmp_path.name}.py"
    path.write_text(body, encoding="utf-8")
    return str(path)


def test_a_fast_green_module_passes(tmp_path: Path) -> None:
    """The positive control: under the ceiling the exit code is pytest's own."""
    That(pytest_main.main([*_ARGS, _module(tmp_path, _FAST)], _CEILING)).equals(_PASSED)


def test_a_green_module_with_a_slow_test_fails_and_names_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A passing test over the ceiling fails the target, with its node id on stderr."""
    code = pytest_main.main([*_ARGS, _module(tmp_path, _SLOW)], _CEILING)
    That(code).equals(_FAILED)
    Having(capsys.readouterr().err).contains("::test_slow")


def test_a_test_that_only_waits_costs_no_cpu_and_passes(tmp_path: Path) -> None:
    """⚑ THE LOAD-INDEPENDENCE ARM: a test that sleeps past the ceiling in wall time is not slow."""
    That(pytest_main.main([*_ARGS, _module(tmp_path, _WAITS)], _CEILING)).equals(_PASSED)


def test_a_red_module_keeps_its_own_exit_code(tmp_path: Path) -> None:
    """A real failure is reported as pytest reports it, not folded into the ceiling's."""
    That(pytest_main.main([*_ARGS, _module(tmp_path, _RED)], _CEILING)).equals(_FAILED)


def test_the_default_ceiling_is_a_quarter_of_a_small_targets_timeout_at_most() -> None:
    """15s against the 60s a `size = "small"` target allows: room for four such tests, not one."""
    holds(pytest_main.CEILING_S * pytest_main.FRACTION <= _SMALL_TIMEOUT_S)


_MIXED = (
    "import pytest\n\n\ndef test_ran():\n    assert True\n\n\n"
    '@pytest.mark.skip(reason="needs the sandbox")\ndef test_skipped():\n    assert False\n'
)
_TWO_CASES = 2


def test_the_junit_file_bazel_names_is_passed_to_pytest_and_absent_otherwise() -> None:
    """XML_OUTPUT_FILE becomes --junitxml; unset or empty adds nothing."""
    That(pytest_main.xml_args({pytest_main.XML_ENV: "/out/test.xml"})).equals(
        ["--junitxml=/out/test.xml"]
    )
    That(pytest_main.xml_args({})).equals([])
    That(pytest_main.xml_args({pytest_main.XML_ENV: ""})).equals([])


def test_a_run_with_the_junit_file_records_each_test_and_a_skip_with_its_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The point of it: two testcases, not one, and the skip names why it did not run."""
    out = tmp_path / "result.xml"
    monkeypatch.setenv(pytest_main.XML_ENV, str(out))
    That(pytest_main.main([*_ARGS, _module(tmp_path, _MIXED)], _CEILING)).equals(_PASSED)
    text = out.read_text(encoding="utf-8")
    That(text.count("<testcase")).equals(_TWO_CASES)
    Having(text).contains('message="needs the sandbox"')


def test_the_ceiling_follows_the_targets_timeout_when_bazel_names_it() -> None:
    """A medium target (300s) gets 75s; no timeout, a non-number or a non-positive one gets 15s."""
    env = pytest_main.TIMEOUT_ENV
    That(pytest_main.ceiling_from({env: "300"})).equals(_MEDIUM_CEILING_S)
    That(pytest_main.ceiling_from({env: "60"})).equals(pytest_main.CEILING_S)
    That(pytest_main.ceiling_from({})).equals(pytest_main.CEILING_S)
    That(pytest_main.ceiling_from({env: "soon"})).equals(pytest_main.CEILING_S)
    That(pytest_main.ceiling_from({env: "0"})).equals(pytest_main.CEILING_S)


_RAISED_S = 400
_RAISED_CEILING_S = 400.0
_BELOW_S = 40
_BELOW_S_CEILING = 40.0
_MEDIUM_S = "300"


def test_a_declared_budget_raises_the_ceiling_and_never_lowers_it() -> None:
    """W3524: 400 declared on a 300s timeout is a 400s ceiling; 40 declared leaves the 75s one."""
    raised = {pytest_main.TIMEOUT_ENV: _MEDIUM_S, pytest_main.CPU_ENV: str(_RAISED_S)}
    That(pytest_main.ceiling_from(raised)).equals(_RAISED_CEILING_S)
    That(pytest_main.budget_from(raised)).equals(_RAISED_S)
    below = {pytest_main.TIMEOUT_ENV: _MEDIUM_S, pytest_main.CPU_ENV: str(_BELOW_S)}
    That(pytest_main.ceiling_from(below)).equals(_MEDIUM_CEILING_S)
    That(pytest_main.budget_from(below)).equals(_BELOW_S)
    That(pytest_main.ceiling_from({pytest_main.CPU_ENV: str(_BELOW_S)})).equals(_BELOW_S_CEILING)
    for declared in ("0", "soon", "1.5", "-3", ""):
        fallen = {pytest_main.TIMEOUT_ENV: _MEDIUM_S, pytest_main.CPU_ENV: declared}
        That(pytest_main.ceiling_from(fallen)).equals(_MEDIUM_CEILING_S)
        That(pytest_main.budget_from(fallen)).equals(int(_MEDIUM_S) * pytest_main.BUDGET_FACTOR)


_SPIN = "def test_spins():\n    while True:\n        pass\n"
_BUDGET_S = 2
_CHILD_BROKEN = 70


def test_the_budget_is_the_targets_timeout_in_cpu_seconds_times_the_factor() -> None:
    """A small target (60s) gets 120 CPU seconds; no timeout, a non-number or zero arms nothing."""
    env = pytest_main.TIMEOUT_ENV
    That(pytest_main.budget_from({env: "60"})).equals(60 * pytest_main.BUDGET_FACTOR)
    That(pytest_main.budget_from({})).is_same(None)
    That(pytest_main.budget_from({env: "soon"})).is_same(None)
    That(pytest_main.budget_from({env: "0"})).is_same(None)


def test_a_budget_the_target_declares_wins_over_the_timeout_derived_one() -> None:
    """A declared CPU budget is taken as given, so the wall timeout can be a raised backstop."""
    declared = 45
    env = {pytest_main.TIMEOUT_ENV: "900", pytest_main.CPU_ENV: str(declared)}
    That(pytest_main.budget_from(env)).equals(declared)


def test_the_cpu_line_has_the_shape_the_gates_per_target_emit_reads() -> None:
    """`shard cpu=S workers=1 idle_wall=W`, so a py_test gets a CPU series of its own."""
    head, _, tail = pytest_main.cpu_line(2.34).partition(" workers=")
    needed(head.startswith("shard cpu="))
    needed(head.endswith("s"))
    idle, _, peak = tail.partition(" peak_rss_mb=")
    That(idle).equals("1 idle_wall=2.3s")
    holds(float(head.removeprefix("shard cpu=").removesuffix("s")) >= 0.0)
    holds(peak.isdigit())
    holds(int(peak) > 0)


def test_a_declared_budget_that_is_not_a_positive_whole_number_is_ignored() -> None:
    """Zero, a word or a fraction falls back to the timeout's budget, never to nothing armed."""
    timeout = {pytest_main.TIMEOUT_ENV: "60"}
    expected = 60 * pytest_main.BUDGET_FACTOR
    for declared in ("0", "soon", "1.5", "-3", ""):
        That(pytest_main.budget_from({**timeout, pytest_main.CPU_ENV: declared})).equals(expected)


def _armed_status(tmp_path: Path, body: str, ceiling: float | None = None) -> int:
    """Run the entry point over one module in a forked child armed with a `_BUDGET_S` CPU budget.

    ⚑ A FORK, SO THE LIMIT IS LOWERED IN THE CHILD AND NEVER IN THIS PROCESS, and the child ends
    through `os._exit`. The safety net is the arm's own hard limit `GRACE_S` after the soft one,
    which is CPU and not a timer, so a handler that failed to run still ends the child.

    Returns:
        the child's exit status.

    """
    pid = os.fork()
    if pid == 0:
        code = _CHILD_BROKEN
        try:
            code = pytest_main.main(
                [*_ARGS, _module(tmp_path, body)], ceiling=ceiling, budget=_BUDGET_S
            )
        finally:
            os._exit(code)
    _, status = os.waitpid(pid, 0)
    return os.waitstatus_to_exitcode(status)


def test_a_spinning_test_is_ended_at_the_cpu_budget_and_named(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """The kernel ends the loop at the budget: exit 1 and the running test on stderr."""
    That(_armed_status(tmp_path, _SPIN)).equals(_FAILED)
    err = capfd.readouterr().err
    Having(err).contains("CPU budget of")
    Having(err).contains("::test_spins")


_CHILD_CPU_S = 1.3
_KIDS = (
    "import subprocess\nimport sys\n\n\ndef test_kids():\n"
    "    spin = (\n"
    '        "import time\\nend = time.process_time() + '
    f'{_CHILD_CPU_S}\\nwhile time.process_time() < end:\\n    pass"\n'
    "    )\n"
    "    kids = [subprocess.Popen([sys.executable, '-c', spin]) for _ in range(2)]\n"
    "    for kid in kids:\n"
    "        kid.wait()\n"
)


def test_children_cpu_over_the_ceiling_fails_where_the_kernel_limit_stays_quiet(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """W3524: two 1.3s children under a 2s budget: the kernel counts only this process's own CPU.

    ⚑ THE CEILING COUNTS WAITED-FOR CHILDREN, THE KERNEL LIMIT DOES NOT, so the ceiling is not
    redundant with the budget. The ceiling a target declaring 2s on a 8s timeout gets is 2s: the
    test is red on it, and the budget's own message never prints. The ceiling of a target that
    declares nothing on a 60s timeout is 15s: the same module is green there.
    """
    declared = {pytest_main.TIMEOUT_ENV: "8", pytest_main.CPU_ENV: str(_BUDGET_S)}
    That(_armed_status(tmp_path, _KIDS, pytest_main.ceiling_from(declared))).equals(_FAILED)
    err = capfd.readouterr().err
    Having(err).contains("::test_kids")
    Having(err).lacks("CPU budget of")
    quiet = {pytest_main.TIMEOUT_ENV: str(_SMALL_TIMEOUT_S)}
    That(_armed_status(tmp_path, _KIDS, pytest_main.ceiling_from(quiet))).equals(_PASSED)


def test_the_armed_entry_point_still_passes_a_fast_module(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """The control: arming the budget changes nothing for a test that finishes."""
    That(_armed_status(tmp_path, _FAST)).equals(_PASSED)
    Having(capfd.readouterr().err).lacks("CPU budget of")


_SEVEN_CASES = 7
_SEVEN = "".join(f"def test_case_{n}():\n    assert True\n\n\n" for n in range(_SEVEN_CASES))
_SHARDS = 3
_BALANCED = [3, 2, 2]
_ONCE = 1
_NO_TESTS = 5
_UNSHARDED = (0, 1)
_SECOND_OF_FOUR = (1, 4)


def _assign(monkeypatch: pytest.MonkeyPatch, index: int, total: int) -> None:
    """Say, as bazel does for one copy of a sharded target, which shard of how many this is."""
    monkeypatch.setenv(pytest_main.SHARD_INDEX_ENV, str(index))
    monkeypatch.setenv(pytest_main.SHARD_TOTAL_ENV, str(total))


def test_bazels_shard_assignment_is_read_and_a_garbled_one_runs_the_whole_module() -> None:
    """(index, total) when the total is above one and the index is inside it; else (0, 1)."""
    index, total = pytest_main.SHARD_INDEX_ENV, pytest_main.SHARD_TOTAL_ENV
    That(pytest_main.shard_from({index: "1", total: "4"})).equals(_SECOND_OF_FOUR)
    That(pytest_main.shard_from({})).equals(_UNSHARDED)
    for garbled in [("0", "1"), ("4", "4"), ("x", "4"), ("1", "y"), ("", ""), ("0", "0")]:
        That(pytest_main.shard_from({index: garbled[0], total: garbled[1]})).equals(_UNSHARDED)


def test_every_test_runs_in_exactly_one_shard_and_the_shards_are_level(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The partition is complete and disjoint: each of seven cases runs once over three shards."""
    module = _module(tmp_path, _SEVEN)
    texts: list[str] = []
    for index in range(_SHARDS):
        out = tmp_path / f"shard{index}.xml"
        monkeypatch.setenv(pytest_main.XML_ENV, str(out))
        _assign(monkeypatch, index, _SHARDS)
        That(pytest_main.main([*_ARGS, module], _CEILING)).equals(_PASSED)
        texts.append(out.read_text(encoding="utf-8"))
    for case in range(_SEVEN_CASES):
        named = f'name="test_case_{case}"'
        That(sum(named in text for text in texts)).equals(_ONCE)
    That([text.count('name="test_case_') for text in texts]).equals(_BALANCED)


def test_a_shard_holding_no_test_passes_over_a_module_that_has_some_and_not_an_empty_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One test over three shards leaves the last shard empty, which is not a failure."""
    _assign(monkeypatch, _SHARDS - _ONCE, _SHARDS)
    That(pytest_main.main([*_ARGS, _module(tmp_path, _FAST)], _CEILING)).equals(_PASSED)
    empty = tmp_path / "empty"
    empty.mkdir()
    That(pytest_main.main([*_ARGS, _module(empty, "x = 1\n")], _CEILING)).equals(_NO_TESTS)


def test_the_status_file_bazel_names_is_created_when_sharded_and_not_otherwise(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A runner that does not touch it is taken by bazel to ignore sharding."""
    status = tmp_path / "status"
    module = _module(tmp_path, _FAST)
    monkeypatch.setenv(pytest_main.SHARD_STATUS_ENV, str(status))
    monkeypatch.delenv(pytest_main.SHARD_TOTAL_ENV, raising=False)
    monkeypatch.delenv(pytest_main.SHARD_INDEX_ENV, raising=False)
    That(pytest_main.main([*_ARGS, module], _CEILING)).equals(_PASSED)
    holds(not status.exists())
    _assign(monkeypatch, 0, _SHARDS)
    That(pytest_main.main([*_ARGS, module], _CEILING)).equals(_PASSED)
    holds(status.exists())
