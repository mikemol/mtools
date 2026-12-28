# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The commit gate refuses committed mutation sites that lag the graph (W1989).

⚑ THE CONTROLS: the step runs only where `hooks/sites` exists, names the generator's own `--check`
(never `--write`, which would repair silently), and runs it through the gate's captured runner so
the stale files it names are in the refusal and not a hundred lines above it.
"""

from pathlib import Path

from mikemol.expect import Having, That, holds

_GATE = Path(__file__).parents[2] / ".githooks" / "pre-commit"
_STEP = 'run_checked "hooks/sites follow the graph (mutants_gen --check)"'


def _step() -> list[str]:
    lines = _GATE.read_text(encoding="utf-8").splitlines()
    at = [i for i, line in enumerate(lines) if _STEP in line]
    That(len(at)).equals(1)
    return lines[at[0] - 1 : at[0] + 4]


def test_the_step_is_guarded_by_the_sites_directory_and_checks_never_writes() -> None:
    """Guarded by `[ -d hooks/sites ]`, and the generator is asked to `--check` only."""
    step = _step()
    That(step[0].strip()).equals("if [ -d hooks/sites ]; then")
    joined = " ".join(step)
    Having(joined).contains("check_mutants/mutants_gen.py --dist hooks --check")
    Having(joined).lacks("--write")


def test_the_step_runs_before_the_suite_and_ends_the_run_when_it_fails() -> None:
    """W2185: the check comes before `phase bazel_test`, and its failure exits before it."""
    lines = _GATE.read_text(encoding="utf-8").splitlines()
    step = next(i for i, line in enumerate(lines) if _STEP in line)
    suite = next(i for i, line in enumerate(lines) if line.strip() == "phase bazel_test")
    holds(step < suite)
    between = "\n".join(lines[step:suite])
    Having(between).contains('if [ "$fail" -ne 0 ]; then')
    Having(between).contains("exit 1")


def test_any_cheap_check_having_failed_refuses_before_the_suite_not_only_the_sites_one() -> None:
    """W2185: the refusal tests the shared failure flag, which every earlier check sets."""
    lines = _GATE.read_text(encoding="utf-8").splitlines()
    suite = next(i for i, line in enumerate(lines) if line.strip() == "phase bazel_test")
    gate = next(i for i, line in enumerate(lines) if line.strip() == 'if [ "$fail" -ne 0 ]; then')
    holds(gate < suite)
    holds(not any("_sites_before" in line for line in lines))
    earlier = [line for line in lines[:gate] if "run_checked " in line]
    holds(len(earlier) > _CHEAP_BEFORE_THE_SUITE)


_CHEAP_BEFORE_THE_SUITE = 3


def test_the_step_runs_through_the_captured_runner_from_the_tools_root() -> None:
    """The generator needs fence and mutation on the path and the hooks interpreter of the tools."""
    joined = " ".join(_step())
    Having(joined).contains('PYTHONPATH="$tools/fence/src:$tools/mutation/src"')
    Having(joined).contains('"$tools/hooks/.venv/bin/python3"')
    Having(joined).contains("git_scrubbed")
