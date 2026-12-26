# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for the clamp: no claim is better grounded than the weakest premise it rests on."""

from __future__ import annotations

from mikemol.expect import That

from mikemol.grade import grade

_BEHAVIORAL_OVER_VACUOUS = 3
_BEHAVIORAL_OVER_EXISTENCE = 1
_BEHAVIORAL_OVER_BROKEN = 4
_IMPORTED_OVER_BROKEN = 5


def _rec(
    key: str,
    rung: str,
    rests_on: list[str] | None = None,
    delegates_to: dict[str, grade.Json] | None = None,
) -> grade.Record:
    """Build a grade record resting on `rests_on` and optionally delegating to an owner claim.

    Returns:
        The record.

    """
    rec: grade.Record = {"key": key, "grade": rung}
    if rests_on is not None:
        rec["rests-on"] = list(rests_on)
    if delegates_to is not None:
        rec["delegates_to"] = delegates_to
    return rec


_EDGE: dict[str, grade.Json] = {"owner": "o", "claim": "c"}
_OWNED: dict[tuple[str, str], grade.Json] = {("o", "c"): "vacuous"}


def test_a_claim_is_clamped_to_the_weakest_premise_it_rests_on() -> None:
    """A behavioral claim resting on a vacuous one is effectively vacuous, pinned by it."""
    above = _rec("a", "behavioral", ["b"])
    below = _rec("b", "vacuous")
    out = grade.clamp([above, below])
    That(out).equals([above, below])
    That(above["effective_grade"]).equals("vacuous")
    That(above["clamp"]).equals(_BEHAVIORAL_OVER_VACUOUS)
    That(above["clamped_by"]).equals("b")
    That(above["clamp_path"]).equals(["b"])
    That(below["effective_grade"]).equals("vacuous")
    That(below["clamp"]).equals(0)
    That(below["clamped_by"]).is_same(None)
    That(below["clamp_path"]).equals([])


def test_the_clamp_is_transitive_and_carries_the_whole_chain() -> None:
    """Claim a rests on b rests on c: a is pinned by b but its path runs on to c."""
    top = _rec("a", "behavioral", ["b"])
    mid = _rec("b", "behavioral", ["c"])
    leaf = _rec("c", "existence")
    grade.clamp([top, mid, leaf])
    That(top["effective_grade"]).equals("existence")
    That(top["clamp"]).equals(_BEHAVIORAL_OVER_EXISTENCE)
    That(top["clamped_by"]).equals("b")
    That(top["clamp_path"]).equals(["b", "c"])
    That(mid["clamped_by"]).equals("c")
    That(mid["clamp_path"]).equals(["c"])


def test_the_weakest_of_several_premises_pins_the_claim() -> None:
    """The minimum over all rests-on edges wins, not the first."""
    claim = _rec("a", "imported", ["b", "c"])
    grade.clamp([claim, _rec("b", "existence"), _rec("c", "indeterminate")])
    That(claim["effective_grade"]).equals("indeterminate")
    That(claim["clamped_by"]).equals("c")


def test_a_stronger_premise_does_not_raise_a_claim() -> None:
    """The clamp only lowers: an existence claim on a behavioral premise stays existence."""
    claim = _rec("a", "existence", ["b"])
    grade.clamp([claim, _rec("b", "behavioral")])
    That(claim["effective_grade"]).equals("existence")
    That(claim["clamp"]).equals(0)
    That(claim["clamped_by"]).is_same(None)


def test_a_cycle_and_a_self_edge_terminate_without_clamping() -> None:
    """Grounding edges that loop back are skipped on the stack."""
    first = _rec("a", "behavioral", ["b", "a"])
    second = _rec("b", "behavioral", ["a"])
    grade.clamp([first, second])
    That(first["effective_grade"]).equals("behavioral")
    That(second["effective_grade"]).equals("behavioral")
    That(first["clamped_by"]).is_same(None)


def test_an_unknown_grade_ranks_as_vacuous() -> None:
    """An unrecognised grade string reads as rank 0."""
    odd = _rec("a", "mystery")
    grade.clamp([odd])
    That(odd["effective_grade"]).equals("vacuous")
    That(odd["clamp"]).equals(0)


def test_an_empty_record_list_clamps_to_itself() -> None:
    """Nothing to grade, nothing returned."""
    That(grade.clamp([])).equals([])


def test_scope_defaults_to_full_and_discloses_a_declared_fragment() -> None:
    """`entails` is carried through as `scope`; its absence reads as full."""
    plain = _rec("a", "behavioral")
    partial = _rec("b", "behavioral")
    partial["entails"] = "fragment"
    grade.clamp([plain, partial])
    That(plain["scope"]).equals("full")
    That(partial["scope"]).equals("fragment")
    That(partial["effective_grade"]).equals("behavioral")


def test_a_premise_with_no_record_imposes_no_constraint_and_is_not_truncation() -> None:
    """Without the bib's key set, a missing premise reads as outside this argument."""
    claim = _rec("a", "behavioral", ["elsewhere"])
    grade.clamp([claim])
    That(claim["effective_grade"]).equals("behavioral")
    That(claim["unresolved"]).equals([])
    That(claim["resolution"]).equals("resolved")
    That(claim["effective_min"]).equals("behavioral")
    That(claim["effective_max"]).equals("behavioral")
    That(claim["interval_width"]).equals(0)


def test_a_premise_outside_the_key_set_is_still_outside_this_argument() -> None:
    """With keys supplied, a missing premise that is not in the bib is still no constraint."""
    claim = _rec("a", "behavioral", ["elsewhere"])
    grade.clamp([claim], keys={"a"})
    That(claim["unresolved"]).equals([])
    That(claim["resolution"]).equals("resolved")


def test_a_premise_in_the_key_set_but_never_graded_is_a_truncated_unfold() -> None:
    """The claim stays optimistically behavioral but its interval widens to the floor."""
    claim = _rec("a", "behavioral", ["ungraded"])
    grade.clamp([claim], keys={"a", "ungraded"})
    That(claim["effective_grade"]).equals("behavioral")
    That(claim["unresolved"]).equals(["ungraded"])
    That(claim["resolution"]).equals("truncated")
    That(claim["effective_min"]).equals("broken")
    That(claim["effective_max"]).equals("behavioral")
    That(claim["interval_width"]).equals(_BEHAVIORAL_OVER_BROKEN)


def test_an_unresolved_premise_is_appended_to_an_existing_unresolved_list() -> None:
    """Earlier unresolved entries are kept."""
    claim = _rec("a", "behavioral", ["ungraded"])
    claim["unresolved"] = ["earlier"]
    grade.clamp([claim], keys={"ungraded"})
    That(claim["unresolved"]).equals(["earlier", "ungraded"])


def test_truncation_is_transitive_though_the_claim_own_edges_resolve() -> None:
    """A claim resting on a truncated premise reads truncated, with a wide interval."""
    above = _rec("x", "behavioral", ["a"])
    truncated = _rec("a", "behavioral", ["ungraded"])
    grade.clamp([above, truncated], keys={"ungraded"})
    That(above["unresolved"]).equals([])
    That(above["resolution"]).equals("truncated")
    That(above["effective_grade"]).equals("behavioral")
    That(above["effective_min"]).equals("broken")


def test_truncation_walk_survives_a_cycle() -> None:
    """A loop of resolved claims is resolved, not an endless walk."""
    first = _rec("a", "behavioral", ["b"])
    second = _rec("b", "behavioral", ["a"])
    grade.clamp([first, second])
    That(first["resolution"]).equals("resolved")
    That(second["resolution"]).equals("resolved")


def test_a_delegation_clamps_to_the_owners_bare_grade() -> None:
    """A weak owner grade pulls an imported claim down and is carried for the reader."""
    claim = _rec("a", "imported", delegates_to=_EDGE)
    grade.clamp([claim], owner_grades=_OWNED)
    That(claim["effective_grade"]).equals("vacuous")
    That(claim["clamped_by"]).equals("o#c")
    That(claim["clamp_path"]).equals(["o#c"])
    That(claim["delegated"]).equals(
        {"grade": "vacuous", "effective_grade": "vacuous", "clamped_by": None}
    )
    That(claim["resolution"]).equals("resolved")
    That(claim["effective_min"]).equals("vacuous")
    That(claim["interval_width"]).equals(0)


def test_a_delegation_reads_the_owners_effective_grade_and_continues_its_pin() -> None:
    """The owner's pair is bounded by its EFFECTIVE grade and its own pin extends the path."""
    pair: grade.Json = {"grade": "behavioral", "effective_grade": "existence", "clamped_by": "p"}
    claim = _rec("a", "imported", delegates_to=_EDGE)
    grade.clamp([claim], owner_grades={("o", "c"): pair})
    That(claim["effective_grade"]).equals("existence")
    That(claim["clamped_by"]).equals("o#c")
    That(claim["clamp_path"]).equals(["o#c", "p"])
    That(claim["delegated"]).equals(pair)
    That(claim["effective_min"]).equals("existence")


def test_a_delegation_pair_without_an_effective_grade_falls_back_to_its_grade() -> None:
    """Only `grade` present: that is the bound."""
    claim = _rec("a", "imported", delegates_to=_EDGE)
    grade.clamp([claim], owner_grades={("o", "c"): {"grade": "indeterminate"}})
    That(claim["effective_grade"]).equals("indeterminate")


def test_a_strong_owner_imposes_no_clamp() -> None:
    """An imported owner leaves an imported claim where it was."""
    claim = _rec("a", "imported", delegates_to=_EDGE)
    grade.clamp([claim], owner_grades={("o", "c"): "imported"})
    That(claim["effective_grade"]).equals("imported")
    That(claim["clamped_by"]).is_same(None)
    That(claim["clamp_path"]).equals([])
    That(claim["resolution"]).equals("resolved")


def test_a_delegation_with_no_owner_grade_is_unresolved_and_widens_the_interval() -> None:
    """The edge imposes nothing, says so by name, and the interval records the cost."""
    claim = _rec("a", "imported", delegates_to=_EDGE)
    grade.clamp([claim])
    That(claim["effective_grade"]).equals("imported")
    That(claim["clamp"]).equals(0)
    That(claim["unresolved"]).equals(["o#c"])
    That(claim["resolution"]).equals("truncated")
    That(claim["effective_min"]).equals("broken")
    That(claim["interval_width"]).equals(_IMPORTED_OVER_BROKEN)


def test_a_half_named_delegation_cannot_be_looked_up_and_is_unresolved() -> None:
    """A delegation with no claim name is unresolved, named with None for the missing half."""
    claim = _rec("a", "imported", delegates_to={"owner": "o"})
    grade.clamp([claim], owner_grades=_OWNED)
    That(claim["unresolved"]).equals(["o#None"])


def test_an_empty_or_non_mapping_delegation_is_no_delegation() -> None:
    """Neither an empty mapping nor a stray string delegates."""
    empty = _rec("a", "imported", delegates_to={})
    stray = _rec("b", "imported")
    stray["delegates_to"] = "o#c"
    grade.clamp([empty, stray], owner_grades=_OWNED)
    That(empty["effective_grade"]).equals("imported")
    That(empty["unresolved"]).equals([])
    That(stray["effective_grade"]).equals("imported")
    That(stray["unresolved"]).equals([])


def test_a_non_string_rests_on_item_is_not_an_edge() -> None:
    """Only string premise keys are edges; a non-list rests-on holds none."""
    claim = _rec("a", "behavioral")
    claim["rests-on"] = [7, "b"]
    other = _rec("c", "behavioral")
    other["rests-on"] = "b"
    grade.clamp([claim, other, _rec("b", "vacuous")])
    That(claim["clamped_by"]).equals("b")
    That(other["clamped_by"]).is_same(None)
