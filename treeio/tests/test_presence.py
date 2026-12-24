# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `presence`: the three-valued answer of a read, and its refusal of unknown names."""

from __future__ import annotations

import pytest
from mikemol.expect import Having, That, holds, needed

from mikemol.treeio.presence import Presence


def test_the_roster_is_the_definition_in_declaration_order() -> None:
    """The roster lists exactly PRESENT, ABSENT and BROKEN, so no member can be omitted."""
    That(Presence.all()).equals((Presence.PRESENT, Presence.ABSENT, Presence.BROKEN))


def test_only_broken_is_a_defect() -> None:
    """A defect is a read that did not happen: BROKEN, and neither PRESENT nor ABSENT."""
    That([p.is_defect for p in Presence.all()]).equals([False, False, True])


def test_every_member_has_its_own_gloss() -> None:
    """Each member explains itself, and the explanations differ."""
    glosses = [p.gloss for p in Presence.all()]
    That(len(set(glosses))).equals(len(glosses))
    Having(Presence.ABSENT.gloss).contains("zero-byte")
    Having(Presence.BROKEN.gloss).contains("NEVER silently a miss")
    Having(Presence.PRESENT.gloss).contains("possibly b''")


def test_a_member_equals_its_name_as_a_string() -> None:
    """A caller that has not migrated and compares to a bare name keeps working."""
    same_name = Presence.ABSENT == "ABSENT"
    other_name = Presence.ABSENT != "BROKEN"
    needed(same_name)
    needed(other_name)
    That(Presence.ABSENT).not_equals(Presence.PRESENT)
    twin = Presence("ABSENT", is_defect=True, gloss="a distinct object with the same name")
    That(twin).equals(Presence.ABSENT)
    That(twin).not_same(Presence.ABSENT)
    holds(twin.is_defect is True)
    That(twin.gloss).equals("a distinct object with the same name")


def test_a_member_hashes_like_its_name() -> None:
    """A member and its name land on the same dictionary key."""
    table: dict[object, int] = {"ABSENT": 1}
    That(table[Presence.ABSENT]).equals(1)
    That(hash(Presence.BROKEN)).equals(hash("BROKEN"))


def test_members_order_by_name_against_members_and_strings() -> None:
    """Sorting follows the names, whether the other side is a member or a string."""
    That(sorted(Presence.all())).equals([Presence.ABSENT, Presence.BROKEN, Presence.PRESENT])
    holds(Presence.ABSENT < "BROKEN")
    holds(not Presence.PRESENT < "BROKEN")
    holds(Presence.ABSENT < Presence.BROKEN)


def test_a_member_renders_as_its_name_and_reprs_as_a_constructor() -> None:
    """The string form is the bare name and the repr names the type."""
    That(str(Presence.BROKEN)).equals("BROKEN")
    That(repr(Presence.BROKEN)).equals("Presence('BROKEN')")


def test_of_round_trips_every_member() -> None:
    """Resolving a member's own name returns that member."""
    for member in Presence.all():
        That(Presence.of(member.name)).is_same(member)


def test_of_refuses_an_unknown_name_and_lists_the_known_ones() -> None:
    """An unrecognised name raises rather than defaulting, and the message names the roster."""
    with pytest.raises(KeyError) as caught:
        Presence.of("MAYBE")
    message = str(caught.value)
    Having(message).contains("unknown presence 'MAYBE'")
    Having(message).contains("known: PRESENT, ABSENT, BROKEN")
