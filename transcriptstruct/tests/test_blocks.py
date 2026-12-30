# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for stage 3: content decodes whole, attachments too, and nothing unread passes as read.

Every fixture is SYNTHETIC and built inline. Real transcript excerpts are held by substrate's
operator and do not enter this tree.
"""

from __future__ import annotations

import json

from mikemol.expect import Having, That, holds, instance, needed

from mikemol.transcriptstruct.blocks import Block, blocks
from mikemol.transcriptstruct.records import AssistantRecord, parse_line
from mikemol.transcriptstruct.walk import strings

_OLD_TOOL_USE_CAP = 20_000
_OLD_UNKNOWN_CAP = 4_000
_CONTENT = ("message", "content")


def _user(content: object) -> str:
    """Build a synthetic user line.

    Returns:
        the JSONL line.

    """
    message: dict[str, object] = {"role": "user", "content": content}
    envelope: dict[str, object] = {"type": "user", "message": message}
    return json.dumps(envelope)


def _assistant(content: object) -> str:
    """Build a synthetic assistant line.

    Returns:
        the JSONL line.

    """
    message: dict[str, object] = {"role": "assistant", "content": content}
    envelope: dict[str, object] = {"type": "assistant", "message": message}
    return json.dumps(envelope)


def test_a_string_content_is_one_text_block() -> None:
    """A bare string `content` is one decoded text block at `message.content`."""
    expected = (Block("text", "hello", _CONTENT, decoded=True),)
    That(blocks(parse_line(_user("hello"), 1))).equals(expected)


def test_text_and_thinking_blocks_decode_at_their_field_paths() -> None:
    """Typed text and thinking blocks decode to their text, at `[i].thinking` and `[i].text`."""
    content = [{"type": "thinking", "thinking": "t"}, {"type": "text", "text": "x"}]
    That(blocks(parse_line(_assistant(content), 1))).equals(
        (
            Block("thinking", "t", (*_CONTENT, 0, "thinking"), decoded=True),
            Block("text", "x", (*_CONTENT, 1, "text"), decoded=True),
        )
    )


def test_a_queued_command_prompt_decodes_as_content() -> None:
    """An attachment's prompt is content; the old reader, keyed on `message`, decoded nothing."""
    attachment = {"type": "queued_command", "prompt": [{"type": "text", "text": "drain it"}]}
    envelope: dict[str, object] = {"type": "attachment", "message": None, "attachment": attachment}
    line = json.dumps(envelope)
    That(blocks(parse_line(line, 1))).equals(
        (Block("text", "drain it", ("attachment", "prompt", 0, "text"), decoded=True),)
    )


def test_a_long_tool_use_input_is_not_truncated() -> None:
    """A tool_use input past the old 20,000-character cap decodes whole.

    ⚑ The old reader cut it at 20,000 with no mark, so a finding past that point was invisible
    and its absence looked like a fact about the transcript.
    """
    tail = "the finding at the very end"
    content = [{"type": "tool_use", "input": {"command": "x" * _OLD_TOOL_USE_CAP + tail}}]
    (block,) = blocks(parse_line(_assistant(content), 1))
    That(block.kind).equals("tool_use")
    Having(block.text).contains(tail)


def test_an_unknown_block_is_kept_whole_and_marked_undecoded() -> None:
    """A block type nobody decodes is kept whole with `decoded=False`, not cut to 4,000."""
    big = "y" * (_OLD_UNKNOWN_CAP + 10)
    (block,) = blocks(parse_line(_user([{"type": "image_note", "note": big}]), 1))
    That(block.kind).equals("image_note")
    holds(not block.decoded)
    Having(block.text).contains(big)


def test_tool_result_text_sub_blocks_decode_and_others_are_undecoded() -> None:
    """A tool_result list decodes its text parts; an image part is undecoded."""
    parts = [{"type": "text", "text": "out"}, {"type": "image", "source": {}}]
    text, image = blocks(parse_line(_user([{"type": "tool_result", "content": parts}]), 1))
    That(text).equals(
        Block("tool_result", "out", (*_CONTENT, 0, "content", 0, "text"), decoded=True)
    )
    That(image.kind).equals("tool_result:image")
    holds(not image.decoded)


def test_every_decoded_path_is_a_string_path_the_walk_finds() -> None:
    """Each decoded block's path is one of the walk's leaf paths, so a later stage can subtract."""
    content = [{"type": "text", "text": "a"}, {"type": "tool_result", "content": "b"}]
    record = parse_line(_assistant(content), 1)
    record = instance(record, AssistantRecord)
    walked = {leaf.path for leaf in strings(record.raw)}
    decoded = [block for block in blocks(record) if block.decoded]
    That(len(decoded)).equals(len(content))
    needed(all(block.path in walked for block in decoded))


def test_an_unknown_record_has_no_blocks() -> None:
    """A record this package does not decode yields no blocks; the walk still sees its strings."""
    That(blocks(parse_line('{"type": "summary", "summary": "s"}', 1))).equals(())


def test_a_tool_reference_decodes_to_its_tool_name() -> None:
    """A tool_result's `tool_reference` part decodes to the tool it names, at `.tool_name`.

    ⚑ Measured: 80 of these were the whole undecoded-block population of a real transcript.
    Each is a `tool_reference` object carrying only a `tool_name`, a tool a tool search loaded,
    so the name is the whole content and nothing is left unread.
    """
    parts = [{"type": "tool_reference", "tool_name": "CronCreate"}]
    (block,) = blocks(parse_line(_user([{"type": "tool_result", "content": parts}]), 1))
    where = (*_CONTENT, 0, "content", 0, "tool_name")
    That(block).equals(Block("tool_result:tool_reference", "CronCreate", where, decoded=True))


def _reference_beside_good(bad: dict[str, object]) -> tuple[Block, Block]:
    """Decode a content list holding `bad` and then a well-formed tool_reference.

    Returns:
        the blocks for the bad part and for the neighbouring good part.

    """
    good = {"type": "tool_reference", "tool_name": "CronCreate"}
    content = [{"type": "tool_result", "content": [bad, good]}]
    first, second = blocks(parse_line(_user(content), 1))
    return first, second


def _assert_good_neighbour_decodes(good: Block) -> None:
    """Assert the well-formed neighbour decoded to its tool name, untouched by the bad part."""
    where = (*_CONTENT, 0, "content", 1, "tool_name")
    That(good).equals(Block("tool_result:tool_reference", "CronCreate", where, decoded=True))


def test_a_tool_reference_without_a_tool_name_is_undecoded_and_kept_whole() -> None:
    """A tool_reference with no `tool_name` is undecoded and keeps its whole JSON."""
    bad: dict[str, object] = {"type": "tool_reference", "other": "x"}
    first, good = _reference_beside_good(bad)
    That(first).equals(
        Block(
            "tool_result:tool_reference",
            json.dumps(bad),
            (*_CONTENT, 0, "content", 0),
            decoded=False,
        )
    )
    _assert_good_neighbour_decodes(good)


def test_a_tool_reference_with_a_numeric_tool_name_is_undecoded_and_kept_whole() -> None:
    """A tool_reference whose `tool_name` is a number is undecoded with its whole JSON."""
    bad: dict[str, object] = {"type": "tool_reference", "tool_name": 7}
    first, good = _reference_beside_good(bad)
    That(first).equals(
        Block(
            "tool_result:tool_reference",
            json.dumps(bad),
            (*_CONTENT, 0, "content", 0),
            decoded=False,
        )
    )
    _assert_good_neighbour_decodes(good)


def test_a_tool_reference_with_an_empty_tool_name_decodes_as_an_empty_string() -> None:
    """An empty-string `tool_name` is still a string, so it decodes (to ""), unlike the others.

    The guard is `isinstance(text, str)`, not truthiness; this pins that the empty name is read
    as read, with nothing left unread, and does not disturb its neighbour.
    """
    bad: dict[str, object] = {"type": "tool_reference", "tool_name": ""}
    first, good = _reference_beside_good(bad)
    where = (*_CONTENT, 0, "content", 0, "tool_name")
    That(first).equals(Block("tool_result:tool_reference", "", where, decoded=True))
    _assert_good_neighbour_decodes(good)
