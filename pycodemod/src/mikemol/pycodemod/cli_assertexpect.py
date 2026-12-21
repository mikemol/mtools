# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
r"""`assert-expect`: the `assertexpect` planner under the shared judge (see `cli_typedargs`).

⚑⚑ THE MEASURE IS MYPY'S MESSAGES AND THE `assert` STATEMENTS THEMSELVES (W4106, W4075). Mypy
alone cannot judge this rewrite: a test that asserts nothing mypy dislikes would read every
candidate as no better. So the measure adds ruff's S101 (use of `assert`), run `--isolated` so a
project that exempts `tests/*` still has its asserts counted. A candidate is accepted when it has no
message the original lacked and strictly fewer in all, which means each `assert` went and none of
the rewrite's calls raised a type error: `That(a).equals(b)` is an `arg-type` error where `a == b`
was a `comparison-overlap` one, and a rebind keeps `x` narrowed for the lines that follow.

⚑ EVERY STATEMENT THE PLANNER COULD NOT CONVERT TO A VALUE-RETURNING FORM IS A WORKLIST ROW WITH ITS
LINE, even where the file is written: a member expression read again, and an `isinstance` with a
tuple of types, stay `holds(...)` calls and exit 1 so a hand settles them.

    mikemol-pycodemod assert-expect --root PROJECT [--write] FILE...
"""

from collections import Counter
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

from mikemol.pycodemod import assertexpect
from mikemol.pycodemod.cli_typedargs import (
    Plan,
    Runner,
    TypedArgsFlags,
    mypy_messages,
    print_judged,
    run_tool,
)
from mikemol.pycodemod.measure import ruff_measure

LABEL = "assert-expect"
ASSERT_RULE = "S101"


def measure(root: Path, rel: Path, run: Runner) -> Counter[str] | str:
    """Count mypy's messages and ruff's S101 findings for one file.

    Returns:
        the multiset of both, or why either tool could not judge the file.

    """
    typed = mypy_messages(root, rel, run)
    if isinstance(typed, str):
        return typed
    asserts = ruff_measure(ASSERT_RULE)(root, rel, run)
    if isinstance(asserts, str):
        return asserts
    return typed + asserts


def plan_assert_expect(text: str) -> Plan:
    """Plan `assert-expect` for one file's text through assertexpect.plan.

    Returns:
        the Plan: the candidate text, the statements converted, and each one left for a hand.

    """
    planned = assertexpect.plan(text)
    return Plan(planned.text, planned.converted, planned.listed)


def print_assert_expect(paths: Sequence[str], flags: TypedArgsFlags, run: Runner = run_tool) -> int:
    """Run `assert-expect` over files under the shared judge, measured by mypy and S101.

    Returns:
        the exit code `print_judged` computed (0 done, 1 worklist, 2 a tool could not run).

    """
    return print_judged(paths, replace(flags, measure=measure), (LABEL, plan_assert_expect), run)
