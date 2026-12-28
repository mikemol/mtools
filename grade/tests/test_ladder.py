# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for the ladder: rungs in rank order, a floor that fails closed, a flip-set graded."""

from __future__ import annotations

import pytest
from mikemol.expect import Having, That, holds, instance, needed

from mikemol.grade import grade

_ASCENDING = ["broken", "vacuous", "indeterminate", "existence", "behavioral", "imported"]


def _behavioral(key: str, tests: list[grade.Json]) -> grade.Record:
    """Build a behavioral grade record flipped by `tests`.

    Returns:
        The record.

    """
    return {"key": key, "grade": "behavioral", "tests": tests}


def test_the_ladder_ranks_are_the_documented_total_order() -> None:
    """RANK_C lists the six rungs in strictly ascending rank and GRADE_C inverts it."""
    That(list(grade.RANK_C)).equals(_ASCENDING)
    That(sorted(grade.RANK_C.values())).equals(list(grade.RANK_C.values()))
    That(len(set(grade.RANK_C.values()))).equals(len(_ASCENDING))
    That({grade.GRADE_C[v]: v for v in grade.GRADE_C}).equals(grade.RANK_C)
    That(grade.RANK_C["vacuous"]).equals(0)
    holds(grade.RANK_C["broken"] < grade.RANK_C["vacuous"])


def test_the_orthogonal_axes_hold_their_documented_values() -> None:
    """Corroboration, decisions, resolution and baseline are separate ordered axes."""
    That(grade.CORRO_C).equals({"single": 0, "correlated": 1, "distinct": 2, "independent": 3})
    That(grade.DECISIONS_C).equals({"unasserted": 0, "asserted": 1})
    That(grade.RESOLUTION_C).equals({"truncated": 0, "resolved": 1})
    That(grade.BASELINE_C).equals({"unreachable": 0, "refuted": 1, "established": 2})
    holds(grade.STRENGTH["vacuous"] < grade.STRENGTH["existence"] < grade.STRENGTH["behavioral"])
    That(grade.ORDER).equals({"existence": 1, "behavioral": 2})


def test_scopes_moved_from_bib_keep_their_values_and_order() -> None:
    """SCOPES is paperkit's `bib._SCOPES` verbatim and SCOPE_C ranks it fragment < full."""
    That(grade.SCOPES).equals(("fragment", "full"))
    That(grade.SCOPE_C).equals({"fragment": 0, "full": 1})
    Having(grade.SCOPE_C).contains("full")
    Having(grade.SCOPE_C).lacks("partial")


def test_rungs_is_the_ladder_in_display_order() -> None:
    """Highest first, and the ascending order is its reverse."""
    That(grade.rungs()).equals(list(reversed(_ASCENDING)))
    That(list(reversed(grade.rungs()))).equals(_ASCENDING)


def test_below_is_exactly_the_rungs_ranked_under_the_floor() -> None:
    """For every floor the failing set is the strictly lower rungs, lowest first."""
    for position, floor in enumerate(_ASCENDING):
        That(grade.below(floor)).equals(_ASCENDING[:position])
    Having(grade.below("behavioral")).lacks("imported")
    Having(grade.below("behavioral")).contains("indeterminate")
    Having(grade.below("behavioral")).contains("broken")


def test_below_refuses_a_floor_that_is_not_a_rung() -> None:
    """A typo'd floor raises instead of grading everything green."""
    with pytest.raises(KeyError):
        grade.below("behaviorall")


def test_a_failing_baseline_is_broken_and_refuted() -> None:
    """A check that does not pass in a pristine sandbox grades broken, baseline refuted."""
    rec = grade.grade_from_sens(grade.Baseline.REFUTED, sens=[])
    That(rec["grade"]).equals("broken")
    That(rec["baseline"]).equals("refuted")
    That(rec["tests"]).equals([])
    That(rec["why"]).equals("check does not pass in a pristine sandbox — repo is not green")
    That(rec["not_higher"]).equals("—")
    That(rec["not_lower"]).equals("—")


def test_an_unreachable_baseline_is_broken_but_does_not_claim_the_repo_is_red() -> None:
    """The same grade, a different axis value, and a why that names the toolchain."""
    rec = grade.grade_from_sens(grade.Baseline.UNREACHABLE, sens=["x.tex"])
    That(rec["grade"]).equals("broken")
    That(rec["baseline"]).equals("unreachable")
    That(rec["tests"]).equals([])
    why = instance(rec["why"], str)
    needed(why.startswith("check could not be REACHED in a pristine sandbox"))
    needed(why.endswith("(this is NOT a statement that the repo is red)"))


def test_a_flip_set_grades_behavioral_and_keeps_the_flipped_tests() -> None:
    """Some mutation flipping the check proves it falsifiable."""
    rec = grade.grade_from_sens(grade.Baseline.ESTABLISHED, sens=["a.tex", "b.tex"])
    That(rec["grade"]).equals("behavioral")
    That(rec["tests"]).equals(["a.tex", "b.tex"])
    That(rec["baseline"]).equals("established")
    That(rec["why"]).equals("falsifiable — corrupting 2 input(s) flips it red")
    That(rec["not_lower"]).equals(
        "not indeterminate/vacuous: a mutation DOES flip it (sensitive to 2 input(s))"
    )
    not_higher = instance(rec["not_higher"], str)
    needed(not_higher.startswith("behavioral is the top tier"))


def test_an_empty_flip_set_grades_indeterminate_without_a_baseline_value() -> None:
    """No mutation flips it: indeterminate, no tests, and the record names no baseline."""
    rec = grade.grade_from_sens(grade.Baseline.ESTABLISHED, sens=[])
    That(rec["grade"]).equals("indeterminate")
    That(rec["tests"]).equals([])
    Having(rec).lacks("baseline")
    why = instance(rec["why"], str)
    needed(why.startswith("no generic mutation flips it"))
    not_higher = instance(rec["not_higher"], str)
    needed(not_higher.startswith("to rise: a targeted counter-fixture"))
    That(rec["not_lower"]).equals("not provably vacuous: it runs a cmd:, not a presupposed file:")


def test_the_baseline_members_are_the_baseline_axis_words() -> None:
    """Each `Baseline` member's value is a key of `BASELINE_C`, and every key has a member."""
    That({member.value for member in grade.Baseline}).equals(set(grade.BASELINE_C))
    That(grade.Baseline.UNREACHABLE.value).equals("unreachable")
    That(grade.Baseline.REFUTED.value).equals("refuted")
    That(grade.Baseline.ESTABLISHED.value).equals("established")


def test_the_two_failed_baselines_grade_alike_and_differ_only_in_their_words() -> None:
    """Refuted and unreachable are both `broken`; the axis word and the why are what differ."""
    refuted = grade.grade_from_sens(grade.Baseline.REFUTED, sens=["a"])
    unreachable = grade.grade_from_sens(grade.Baseline.UNREACHABLE, sens=["a"])
    That(refuted["grade"]).equals(unreachable["grade"])
    That(refuted["tests"]).equals(unreachable["tests"])
    needed(refuted["baseline"] != unreachable["baseline"])
    needed(refuted["why"] != unreachable["why"])


def test_content_sensitivity_marks_only_behavioral_records_flipped_by_content() -> None:
    """A behavioral check flipped by the document's own file is content sensitive."""
    own = _behavioral("own", ["sandbox/warrants.bib"])
    engine = _behavioral("engine", ["engine/grader.py"])
    mixed = _behavioral("mixed", ["engine/grader.py", "paper/rubric.tsv"])
    weak: grade.Record = {"key": "weak", "grade": "indeterminate", "tests": ["warrants.bib"]}
    records = [own, engine, mixed, weak]
    out = grade.mark_content_sensitive(records, {"warrants.bib", "rubric.tsv"})
    That(out).is_same(records)
    holds(own["content_sensitive"] is True)
    holds(engine["content_sensitive"] is False)
    holds(mixed["content_sensitive"] is True)
    Having(weak).lacks("content_sensitive")


def test_content_sensitivity_of_a_record_without_a_test_list_is_false() -> None:
    """A tests value that is not a list holds no test files."""
    odd: grade.Record = {"key": "odd", "grade": "behavioral", "tests": "warrants.bib"}
    grade.mark_content_sensitive([odd], {"warrants.bib"})
    holds(odd["content_sensitive"] is False)
