# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The typed JSON boundary narrows without raising and gives empty for what is not there (W1845).

⚑ ABSENT IS EMPTY, NEVER A GUESS: a missing key, a non-object step, or a value of the wrong shape
reads as an empty object or list (or None for a parse), so a policy verdict that finds nothing
reads as nothing.
"""

from mikemol.expect import That, instance

from mikemol.waldo import planjson

_DOC = {"result": [{"expressions": [{"value": ["a", "b"]}]}], "n": 3}


def test_a_text_is_parsed_only_when_it_is_json_and_an_object_only_when_it_is_one() -> None:
    """Not JSON is None; JSON that is not an object is None for parse_object, a value for parse."""
    That(planjson.parse("{")).is_same(None)
    That(planjson.parse("[1, 2]")).equals([1, 2])
    That(planjson.parse_object("[1, 2]")).is_same(None)
    That(planjson.parse_object('{"a": 1}')).equals({"a": 1})


def test_a_value_is_viewed_as_a_list_or_an_object_or_empty() -> None:
    """The right shape passes through; any other is the empty one."""
    That(planjson.as_list([1])).equals([1])
    That(planjson.as_list({"a": 1})).equals([])
    That(planjson.as_object({"a": 1})).equals({"a": 1})
    That(planjson.as_object([1])).equals({})


def test_a_path_is_followed_through_objects_and_a_broken_step_is_empty() -> None:
    """list_at and obj_at follow nested objects and give empty at the first missing or odd step."""
    result = _DOC["result"]
    result = instance(result, list)
    That(planjson.list_at(_DOC, "result")).equals(result)
    That(planjson.obj_at(_DOC, "missing")).equals({})
    That(planjson.list_at(_DOC, "n", "deeper")).equals([])
    That(planjson.list_at(_DOC, "result", "deeper")).equals([])
    That(planjson.list_at(None, "result")).equals([])
