# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for stage 2: the walk yields every string in a record, and only strings.

Every fixture is SYNTHETIC and built inline. Real transcript excerpts are held by substrate's
operator and do not enter this tree.
"""

from __future__ import annotations

from mikemol.expect import Having, That, holds, instance

from mikemol.transcriptstruct.records import AttachmentRecord, parse_line
from mikemol.transcriptstruct.walk import Leaf, render, strings

_HIDDEN = "synthetic directive the typed reader never looks for"


def test_a_string_nested_in_an_unknown_field_is_yielded_with_its_path() -> None:
    """A string under a field no decoder knows is still found, at the path that reaches it.

    ⚑ This is the backstop's whole job: the old reader was blind to three shapes because it
    read only the fields it knew. The walk knows none, so it cannot be blind to one.
    """
    env = {"type": "novel", "deep": {"list": [0, {"note": _HIDDEN}]}}
    That(list(strings(env))).equals(
        [Leaf(("type",), "novel"), Leaf(("deep", "list", 1, "note"), _HIDDEN)]
    )


def test_non_string_scalars_yield_nothing() -> None:
    """Numbers, booleans and null are not strings: a record of only scalars yields no leaves."""
    That(list(strings({"a": 1, "b": True, "c": None, "d": [2.5]}))).equals([])


def test_leaves_come_in_document_order() -> None:
    """Keys are walked in file order and list items in index order, so output order is stable."""
    env = {"z": "first", "a": ["second", "third"], "m": "fourth"}
    That([leaf.text for leaf in strings(env)]).equals(["first", "second", "third", "fourth"])


def test_the_walk_reaches_an_attachment_prompt_through_record_raw() -> None:
    """A decoded attachment's `raw` walks to its prompt: stage 1 and stage 2 compose."""
    line = (
        '{"type": "attachment", "message": null,'
        ' "attachment": {"type": "queued_command", "prompt": "' + _HIDDEN + '"}}'
    )
    record = parse_line(line, 1)
    record = instance(record, AttachmentRecord)
    Having(list(strings(record.raw))).contains(Leaf(("attachment", "prompt"), _HIDDEN))


def test_render_spells_a_path_as_it_is_grepped() -> None:
    """`("a", "b", 2, "c")` renders as `a.b[2].c`, and the root as the empty string."""
    That(render(("a", "b", 2, "c"))).equals("a.b[2].c")
    holds(not render(()))


def test_a_path_that_starts_with_an_index_renders_without_a_leading_dot() -> None:
    """A top-level list's leaf renders `[0].x`, not `.[0].x` or `0.x`."""
    That(render((0, "x"))).equals("[0].x")
