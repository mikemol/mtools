# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""`--add-retro` refuses the recurring-failure shapes nemik-check flags as Violations (W3365).

⚑ THE MESSAGES ARE NEMIK'S OWN WORDS (RetroEnforcementShape, the pinned shapes.ttl): the writer and
the check are two judges of one record, so a retro the check refuses is refused at write with the
same text, and the corrected form of each is admitted beside it as the positive control.
"""

from __future__ import annotations

import pytest
from mikemol.expect import That

from mikemol.pathsforward import retros

Json = dict[str, object]

_BELOW_HOOK = (
    "a recurring failure class is fixed below the hook layer (memory, instructions or trigger): "
    "move the fix to a hook or a gate, or declare the failure a one-off (oneOff true)"
)
_UNSTATED = (
    "a recurring failure class with nothing said of what stops it: name the enforcement_layer, "
    "or the ruling that retired it (retired_by), or call it a one-off"
)
_CAUSE: Json = {"trigger": "a gate stalled", "root": "a leaked descriptor", "findings": []}


@pytest.mark.parametrize("layer", ["memory", "instructions", "trigger"])
def test_a_recurring_failure_fixed_below_the_hook_layer_is_refused_in_nemiks_words(
    layer: str,
) -> None:
    """Shape A: a reminder is what failed the first time, so these three layers are refused."""
    row: Json = {**_CAUSE, "recurring": True, "enforcement_layer": layer}
    That(retros.retro_refusals(row)).equals([_BELOW_HOOK])


@pytest.mark.parametrize("layer", ["hook", "gate"])
def test_a_recurring_failure_fixed_at_a_hook_or_a_gate_is_admitted(layer: str) -> None:
    """Shape A control: the same record at the hook layer or above has nothing to refuse."""
    row: Json = {**_CAUSE, "recurring": True, "enforcement_layer": layer}
    That(retros.retro_refusals(row)).equals([])


def test_declaring_the_failure_a_one_off_admits_a_low_layer_fix() -> None:
    """Shape A control: one_off true is the declared way out, and only true is."""
    low: Json = {**_CAUSE, "recurring": True, "enforcement_layer": "memory"}
    That(retros.retro_refusals({**low, "one_off": True})).equals([])
    That(retros.retro_refusals({**low, "one_off": False})).equals([_BELOW_HOOK])


def test_a_failure_that_has_not_recurred_is_not_judged_by_its_layer() -> None:
    """Shape A control: recurring false or absent leaves a memory-layer fix alone."""
    low: Json = {**_CAUSE, "enforcement_layer": "memory"}
    That(retros.retro_refusals(low)).equals([])
    That(retros.retro_refusals({**low, "recurring": False})).equals([])


def test_a_recurring_failure_with_nothing_said_of_what_stops_it_is_refused() -> None:
    """Shape B: no layer and no one-off says nothing; one_off true is the way out."""
    row: Json = {"trigger": "a gate stalled", "findings": [], "recurring": True}
    That(retros.retro_refusals(row)).equals([_UNSTATED])
    That(retros.retro_refusals({**row, "one_off": True})).equals([])
    That(retros.retro_refusals({**row, "one_off": False})).equals([_UNSTATED])
    That(retros.retro_refusals({"findings": [], "recurring": False})).equals([])
