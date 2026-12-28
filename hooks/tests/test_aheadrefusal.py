# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The ahead-stack refusal names the shared paths and the way out (W2078).

⚑ NO PATHS IS NO REFUSAL: the empty case returns None, so a caller never refuses on a message.
"""

from mikemol.expect import Having, That, present

from mikemol.hooks import aheadrefusal
from mikemol.hooks.aheadrefusal import refusal


def test_no_unbuilt_path_is_no_refusal() -> None:
    """An empty list returns None, not an empty message."""
    That(refusal([])).is_same(None)
    That(refusal(())).is_same(None)


def test_the_refusal_names_the_paths_the_count_and_the_escape() -> None:
    """Two paths: both named, sorted, the count stated, the --freeze-from way out given."""
    said = refusal(["hooks/warrants.bib", "hooks/mutants.regex"])
    said = present(said)
    Having(said).contains("2 file(s)")
    Having(said).contains("hooks/mutants.regex, hooks/warrants.bib")
    Having(said).lacks("more")
    Having(said).contains("--freeze-from")


def test_a_long_list_is_capped_and_says_how_many_are_hidden() -> None:
    """Seven paths: the first five by name, two hidden."""
    paths = [f"p{n}.py" for n in range(7)]
    said = refusal(paths)
    said = present(said)
    Having(said).contains("7 file(s)")
    Having(said).contains("p4.py and 2 more")
    Having(said).lacks("p5.py")


def test_exactly_the_cap_hides_nothing() -> None:
    """Five paths show all five and no 'more'."""
    paths = [f"p{n}.py" for n in range(aheadrefusal.SHOWN)]
    said = refusal(paths)
    said = present(said)
    Having(said).lacks("more")
    Having(said).contains("p4.py")
