# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""W1861: the FLEET preset of plan admission's exit numbers, one assertion per field."""

from mikemol.expect import That

from mikemol.waldo import planflow

# The table's spelling (corpus/exit-table.json): REFUSE, CANNOT, WITHHELD and the decided witness.
_REFUSE = 4
_CANNOT = 7
_WITHHELD = 6
_WITNESS = 4


def test_each_field_of_the_fleet_preset_is_the_tables_number() -> None:
    """REFUSE 4, CANNOT 7, WITHHELD 6 and the decided witness-failed 4, field by field."""
    fleet = planflow.FLEET
    That(fleet.deny).equals(_REFUSE)
    That(fleet.stopped).equals(_CANNOT)
    That(fleet.withheld).equals(_WITHHELD)
    That(fleet.witness).equals(_WITNESS)


def test_the_fleet_preset_is_not_luthens_and_luthens_is_unchanged() -> None:
    """The two spellings are two contracts: luthen's stays exactly as it was."""
    That(planflow.ExitCodes()).equals(planflow.LUTHEN)
    That(planflow.ExitCodes()).not_equals(planflow.FLEET)


def test_the_named_constants_are_the_fields() -> None:
    """The preset is built from the named constants, not from literals beside them."""
    built = planflow.ExitCodes(
        deny=planflow.FLEET_DENY,
        stopped=planflow.FLEET_STOPPED,
        withheld=planflow.FLEET_WITHHELD,
        witness=planflow.FLEET_WITNESS,
    )
    That(built).equals(planflow.FLEET)
