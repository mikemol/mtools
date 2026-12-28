# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The find-the-tool pointer is written in two refusals and must stay one sentence (W2852).

⚑ NOTHING IN PRODUCTION HOLDS THE TWO COPIES EQUAL, ON PURPOSE: a shared constant would make
`no_chaining` import a module it does not otherwise reach, and widen its cone for one sentence.
This test module's own cone is both modules, so the drift guard costs no production import.
"""

from __future__ import annotations

from mikemol.expect import Having, That

from mikemol.hooks import no_chaining, structural_query

_CLAIMS: dict[str, tuple[str, str]] = {".py": ("python source", "pycodemod.py")}
_START = "and the find-the-tool skill"


def _pointer(text: str) -> str:
    """Cut the pointer sentence out of a refusal: from its first words to the text's end.

    Returns:
        the text from `and the find-the-tool skill` on, the pointer being each refusal's tail.

    """
    Having(text).contains(_START, "the refusal carries no find-the-tool pointer")
    return text[text.index(_START) :]


def test_the_two_refusals_carry_the_same_find_the_tool_sentence() -> None:
    """A change to one copy of the pointer that misses the other fails here."""
    chaining = no_chaining.refusal(no_chaining.analyze("make | tail -5"))
    structural = structural_query.refusal(structural_query.verdict("wc -l a.py", _CLAIMS)[1])
    That(_pointer(chaining)).equals(_pointer(structural))
