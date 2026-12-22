# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `mikemol.ledger.finding_entry`: substrate's suite, with the anchor supplied.

⚑⚑ THE DOUBLE-QUOTED KEY IS ASSERTED DIRECTLY, because `repr` gets it wrong and the failure is
invisible from inside this module.

⚑ THE REJOIN IS CHECKED THROUGH `ast.parse`, NEVER `eval`: the wrapper's output is source text,
and a suite that executed it would run the very agent-supplied string `repr` exists to neutralise.
Walking the parsed expression for string constants also asserts the wrapper emitted STRING
literals rather than anything that merely parses.
"""

from __future__ import annotations

import ast
from typing import Protocol, cast

import pytest
from mikemol.expect import Having, That, holds, needed, present

from mikemol.ledger import finding_entry, finding_kindspec

_LONG = (
    "This note is deliberately long enough that the wrapper must break it across more than one "
    "literal, so the trailing-space rejoin is exercised rather than assumed, and it carries a "
    "quote-free body so the comparison is about wrapping alone."
)
_SHORT = "a short note"
# ⚑ A NOTE THAT WOULD BREAK AN UNQUOTED EMIT — the reason the note goes through `repr`.
_HOSTILE = 'it said "no" and used a backslash \\ and a single \' quote'

# A roster terminator, as a caller whose roster ends this way would pass it.
_ANCHOR = "}\n\n\ndef _bib_keys():"


class _SpliceWithoutAnchor(Protocol):
    """`splice` as a caller who supplied no anchor would call it."""

    def __call__(self, source: str, entry: str) -> tuple[str, str]: ...


def _text_of(node: ast.Constant) -> str:
    """Return a constant's string value, or a marker when it is not a string.

    Returns:
        the text, or a marker that cannot equal any note.

    """
    return node.value if isinstance(node.value, str) else "<NOT-A-STRING>"


def _rejoined(wrapped: str) -> str:
    """Return the text the emitted literals concatenate back to.

    Returns:
        the rejoined text, or a marker when the source does not parse.

    """
    try:
        tree = ast.parse("(" + wrapped + ")", mode="eval")
    except SyntaxError:
        return "<DOES-NOT-PARSE>"
    return "".join(_text_of(node) for node in ast.walk(tree) if isinstance(node, ast.Constant))


def _spec(kind: str) -> finding_kindspec.Spec:
    """Parse a kind the fixtures know to be well formed.

    Returns:
        the spec.

    """
    spec, why = finding_kindspec.parse(kind)
    return present(spec, why)


def test_the_key_is_double_quoted_never_single() -> None:
    """The key is DOUBLE-quoted, which the resolver regex requires, and never `repr`-quoted."""
    row = finding_entry.render("k-bare", _spec("standing"), _SHORT)
    needed(row.startswith('    "k-bare":'))
    Having(row).lacks("'k-bare'")


def test_each_kind_renders_its_own_builder_and_arguments() -> None:
    """A bare kind renders its builder; a command kind its argv; a mode kind tool, flag, no note."""
    bare = finding_entry.render("k-bare", _spec("standing"), _SHORT)
    cmd = finding_entry.render("k-cmd", _spec("selftest:python3 -m some.suite"), _SHORT)
    moded = finding_entry.render("k-mode", _spec("mode:toolmodes.py:--divergence"), _SHORT)
    Having(bare).contains("lambda: _standing(")
    Having(cmd).contains("'python3'")
    Having(cmd).contains("lambda: _selftest(")
    Having(moded).contains("'toolmodes.py'")
    Having(moded).contains("'--divergence'")
    Having(moded).lacks(_SHORT)
    needed(all(r.startswith("    ") and r.endswith(",\n") for r in (bare, cmd, moded)))


def test_a_long_note_wraps_and_rejoins() -> None:
    """A long note breaks across literals that concatenate back to it; a short one does not."""
    wrapped = finding_entry.wrap_note(_LONG)
    Having(wrapped).contains(finding_entry.CONT)
    Having(finding_entry.wrap_note(_SHORT)).lacks(finding_entry.CONT)
    That(_rejoined(wrapped)).equals(" ".join(_LONG.split()))
    That(_rejoined(finding_entry.wrap_note(_SHORT))).equals(_SHORT)


def test_a_hostile_note_survives_the_round_trip() -> None:
    """Quotes and a backslash survive: an unquoted emit would write a file that does not parse."""
    That(_rejoined(finding_entry.wrap_note(_HOSTILE))).equals(_HOSTILE)


def test_an_empty_note_still_emits_a_literal() -> None:
    """An empty note emits `''`: emitting nothing, as the original did, splices a syntax error."""
    That(finding_entry.wrap_note("")).equals("''")


def test_a_unique_anchor_splices_the_entry_ahead_of_it() -> None:
    """The entry lands before the terminator, and the original content survives."""
    body = 'WITNESSES = {\n    "a": 1,\n' + _ANCHOR
    entry = '    "b": 2,\n'
    spliced, why = finding_entry.splice(body, entry, anchor=_ANCHOR)
    holds(not why)
    holds(spliced.index(entry) < spliced.index(_ANCHOR))
    Having(spliced).contains('"a": 1')


def test_a_missing_or_duplicated_anchor_refuses() -> None:
    """Zero or two anchors REFUSE, saying how many and why a guess is unsafe."""
    body = 'WITNESSES = {\n    "a": 1,\n' + _ANCHOR
    entry = '    "b": 2,\n'
    missing, missing_why = finding_entry.splice("no terminator here", entry, anchor=_ANCHOR)
    doubled, doubled_why = finding_entry.splice(body + body, entry, anchor=_ANCHOR)
    holds(not missing)
    Having(missing_why).contains("0 occurrence")
    holds(not doubled)
    Having(doubled_why).contains("2 occurrence")
    Having(doubled_why).contains("can still parse")


def test_the_anchor_is_the_callers_with_no_default() -> None:
    """No module anchor remains, and a splice without one is a TypeError."""
    holds(not hasattr(finding_entry, "ANCHOR"))
    unanchored = cast("_SpliceWithoutAnchor", finding_entry.splice)
    with pytest.raises(TypeError, match="anchor"):
        unanchored("x", "y")
