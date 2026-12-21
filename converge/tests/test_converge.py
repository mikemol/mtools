# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The converge loop ends clean or stuck, gives up on a repeat, or hits a ceiling (nemik:W533)."""

from __future__ import annotations

from mikemol.expect import Having, That, holds

from mikemol.converge.converge import HALT, Policy, Verdict, World, converge

_DONE = [0, 4]
_STUCK = 4
_CEILING = 5
_SAME = 3
_PAUSES = 2
POLICY = Policy(done=_DONE, max_passes=_CEILING, same_halt=_SAME, pauses=_PAUSES)
_TWO = 2


def _key(verdict: Verdict) -> str:
    """Name a halt by its why.

    Returns:
        the why, as text.

    """
    return str(verdict.get("why", ""))


def _go(
    script: list[tuple[int, Verdict]],
) -> tuple[tuple[int, Verdict], list[Verdict], list[int]]:
    """Run the loop on a scripted world with trigger "acute".

    Returns:
        the loop's (code, verdict), the rows recorded, and the pauses taken (one entry each).

    """
    todo = list(script)
    rows: list[Verdict] = []
    pauses: list[int] = []

    def run_pass() -> tuple[int, Verdict]:
        return todo.pop(0)

    def pause() -> None:
        pauses.append(1)

    world = World(run_pass=run_pass, record=rows.append, pause=pause, halt_key=_key)
    return converge(world, POLICY, "acute"), rows, pauses


def test_a_clean_first_pass_returns_at_once() -> None:
    """Exit 0 on pass 1: one row, no pause, passes added to the verdict."""
    result, rows, pauses = _go([(0, {"state": "done"})])
    That(result).equals((0, {"state": "done", "passes": 1}))
    That(len(rows)).equals(1)
    holds(not pauses)


def test_a_halt_that_clears_is_retried_with_pauses_between() -> None:
    """A halt then a clean pass: two rows, one gap of the policy's pauses."""
    (code, verdict), rows, pauses = _go([(1, {"why": "not ready"}), (0, {})])
    That(code).equals(0)
    That(verdict["passes"]).equals(len(rows))
    That(len(pauses)).equals(POLICY.pauses)


def test_the_same_halt_in_a_row_gives_up() -> None:
    """Three identical halts: HALT with the reason, not five passes."""
    (code, verdict), _, _ = _go([(1, {"why": "x"})] * _CEILING)
    That(code).equals(HALT)
    That(verdict["passes"]).equals(POLICY.same_halt)
    Having(str(verdict["converge"])).contains("cannot clear")


def test_changing_halts_run_to_the_ceiling() -> None:
    """Different halts every pass never repeat: the loop stops at the pass ceiling."""
    script: list[tuple[int, Verdict]] = [(1, {"why": str(i)}) for i in range(POLICY.max_passes)]
    (code, verdict), _, _ = _go(script)
    That(code).equals(HALT)
    That(verdict["passes"]).equals(POLICY.max_passes)
    Having(str(verdict["converge"])).contains("ceiling")


def test_every_row_names_its_trigger_and_pass() -> None:
    """Each recorded row carries trigger, n and exit."""
    _, rows, _ = _go([(1, {"why": "a"}), (_STUCK, {"state": "stuck"})])
    That([(r["trigger"], r["n"], r["exit"]) for r in rows]).equals(
        [("acute", 1, 1), ("acute", _TWO, _STUCK)]
    )


def test_the_verdict_is_nested_in_the_row() -> None:
    """The run-row reader takes verdict.state from an object, so the verdict is not flattened."""
    _, rows, _ = _go([(_STUCK, {"state": "stuck"})])
    That(rows[0]["verdict"]).equals({"state": "stuck"})
    Having(rows[0]).lacks("state")
