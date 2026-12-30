# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for stage 1: every line yields one tagged record, and the blind shapes decode.

Every fixture is SYNTHETIC and built inline, shaped after census-kit's transcript-shapes
reference. Real transcript excerpts are held by substrate's operator and do not enter this tree.
"""

from __future__ import annotations

import json
from dataclasses import replace
from typing import TYPE_CHECKING

from mikemol.expect import Having, That, instance, needed

from mikemol.transcriptstruct import records
from mikemol.transcriptstruct.records import (
    AssistantRecord,
    AttachmentRecord,
    MalformedLine,
    UnknownRecord,
    UserRecord,
    decode,
    parse_line,
    parse_lines,
    read_path,
    read_path_reversed,
)

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    import pytest

    from mikemol.transcriptstruct.records import Record

_DIRECTIVE = "synthetic directive typed mid-turn: drain the tier"
_PEER = "synthetic cross-session message from a peer"
# Line numbers other than 1, so a record numbered from its own position cannot pass by accident.
_ATTACHMENT_AT = 7
_UNKNOWN_AT = 3
_TORN_AT = 2


def _line(env: dict[str, object]) -> str:
    """Serialise one synthetic envelope as a JSONL line.

    Returns:
        the JSON text.

    """
    return json.dumps(env)


def _queued(prompt: object, origin: object) -> dict[str, object]:
    """Build a shape-1 envelope: `type: attachment`, `queued_command`, `message: null`.

    Returns:
        the envelope.

    """
    return {
        "type": "attachment",
        "message": None,
        "attachment": {"type": "queued_command", "prompt": prompt, "origin": origin},
    }


def test_shape1_a_queued_command_with_null_message_is_an_attachment_record() -> None:
    """Shape 1: an attachment with `message: null` decodes, and its prompt text is kept."""
    rec = parse_line(_line(_queued(_DIRECTIVE, {"kind": "human"})), _ATTACHMENT_AT)
    rec = instance(rec, AttachmentRecord)
    That(rec.line).equals(_ATTACHMENT_AT)
    That(rec.attachment_type).equals("queued_command")
    That(rec.prompt).equals(_DIRECTIVE)


def test_shape2_origin_is_read_where_it_is_nested() -> None:
    """Shape 2: `origin.kind` is read from inside `attachment`, where the harness puts it."""
    rec = parse_line(_line(_queued(_PEER, {"kind": "peer"})), 1)
    rec = instance(rec, AttachmentRecord)
    That(rec.origin_kind).equals("peer")


def test_shape2_a_top_level_origin_is_not_mistaken_for_the_nested_one() -> None:
    """Shape 2 contrast: a top-level `origin` is not the provenance; the nested absence stands."""
    env = _queued(_DIRECTIVE, None)
    env["origin"] = {"kind": "human"}
    rec = parse_line(_line(env), 1)
    rec = instance(rec, AttachmentRecord)
    That(rec.origin_kind).is_same(None)


def test_shape3_a_list_prompt_decodes_to_its_blocks() -> None:
    """Shape 3: a LIST prompt is kept as its blocks, so the text is content, not a dict repr."""
    blocks = [{"type": "text", "text": _DIRECTIVE}]
    rec = parse_line(_line(_queued(blocks, {"kind": "human"})), 1)
    rec = instance(rec, AttachmentRecord)
    That(rec.prompt).equals(({"type": "text", "text": _DIRECTIVE},))


def test_an_attachment_without_a_prompt_decodes_with_prompt_none() -> None:
    """An attachment of another kind, with no prompt, still decodes rather than vanishing."""
    env: dict[str, object] = {"type": "attachment", "attachment": {"type": "hook_output"}}
    rec = parse_line(_line(env), 1)
    rec = instance(rec, AttachmentRecord)
    That(rec.prompt).is_same(None)
    That(rec.attachment_type).equals("hook_output")


def test_a_user_record_keeps_tool_result_blocks_as_content() -> None:
    """Shape 4: tool output wearing the user role is a UserRecord whose blocks are kept whole."""
    block = {"type": "tool_result", "tool_use_id": "t1", "content": "ok"}
    env: dict[str, object] = {"type": "user", "message": {"role": "user", "content": [block]}}
    rec = parse_line(_line(env), 1)
    rec = instance(rec, UserRecord)
    That(rec.content).equals((block,))


def test_a_compact_summary_is_flagged() -> None:
    """Shape 6: `isCompactSummary` is carried on the record, so stage 4 can label it testimony."""
    env: dict[str, object] = {
        "type": "user",
        "isCompactSummary": True,
        "message": {"role": "user", "content": "summary text"},
    }
    rec = parse_line(_line(env), 1)
    rec = instance(rec, UserRecord)
    needed(rec.is_compact_summary)
    That(rec.content).equals("summary text")


def test_an_assistant_record_keeps_tool_use_interiors() -> None:
    """Shape 7: `tool_use` inputs stay in the assistant content, whole and untruncated."""
    big = "x" * 50_000
    block = {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": big}}
    env: dict[str, object] = {
        "type": "assistant",
        "isSidechain": True,
        "message": {"role": "assistant", "content": [block]},
    }
    rec = parse_line(_line(env), 1)
    rec = instance(rec, AssistantRecord)
    needed(rec.is_sidechain)
    That(rec.content).equals((block,))


def test_an_unknown_type_yields_an_unknown_record() -> None:
    """An undecoded `type` becomes an explicit UnknownRecord carrying the type and the envelope."""
    env: dict[str, object] = {"type": "file-history-snapshot", "snapshot": {}}
    rec = parse_line(_line(env), _UNKNOWN_AT)
    rec = instance(rec, UnknownRecord)
    That(rec.type).equals("file-history-snapshot")
    That(rec.line).equals(_UNKNOWN_AT)
    That(rec.raw).equals(env)


def test_a_missing_type_and_a_non_object_are_unknown() -> None:
    """A line with no `type`, and a JSON value that is not an object, are Unknown, not dropped."""
    no_type = decode({"message": None}, 1)
    array = decode([1, 2], 2)
    no_type = instance(no_type, UnknownRecord)
    That(no_type.type).is_same(None)
    array = instance(array, UnknownRecord)
    That(array.raw).equals([1, 2])


def test_a_known_type_with_a_wrong_shape_is_unknown_with_the_reason() -> None:
    """A user record whose `message` is null is Unknown with a reason, not a silent empty user."""
    rec = decode({"type": "user", "message": None}, 1)
    bad_att = decode({"type": "attachment", "attachment": {"prompt": 5}}, 2)
    rec = instance(rec, UnknownRecord)
    That(rec.type).equals("user")
    Having(rec.reason).contains("message")
    bad_att = instance(bad_att, UnknownRecord)
    Having(bad_att.reason).contains("attachment.prompt")


def test_malformed_json_is_reported_with_its_line_number() -> None:
    """A torn line is a MalformedLine at its 1-based number; the lines around it still decode."""
    good = _line(_queued(_DIRECTIVE, {"kind": "human"}))
    torn = good[: len(good) // 2]
    records = list(parse_lines([good + "\n", torn + "\n", good + "\n"]))
    That([type(r) for r in records]).equals([AttachmentRecord, MalformedLine, AttachmentRecord])
    bad = records[1]
    bad = instance(bad, MalformedLine)
    That(bad.line).equals(_TORN_AT)
    That(bad.text).equals(torn)
    needed(bad.error)


def test_a_blank_line_is_malformed_not_skipped() -> None:
    """A blank line is counted as malformed, so output count equals input line count."""
    records = list(parse_lines(["\n"]))
    That([type(r) for r in records]).equals([MalformedLine])


def test_every_line_of_a_file_yields_exactly_one_record(tmp_path: Path) -> None:
    """Positive control: a mixed file of N lines reads back as N records, in order, numbered."""
    lines = [
        _line({"type": "user", "message": {"role": "user", "content": "hi"}}),
        _line(_queued([{"type": "text", "text": _DIRECTIVE}], {"kind": "human"})),
        "{not json",
        _line({"type": "system", "subtype": "x"}),
        _line({"type": "assistant", "message": {"role": "assistant", "content": []}}),
    ]
    path = tmp_path / "t.jsonl"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    records = list(read_path(path))
    That([r.line for r in records]).equals(list(range(1, len(lines) + 1)))
    That([type(r) for r in records]).equals(
        [UserRecord, AttachmentRecord, MalformedLine, UnknownRecord, AssistantRecord]
    )


def test_an_undecodable_line_is_reported_not_replaced(tmp_path: Path) -> None:
    """A line of invalid UTF-8 is a MalformedLine naming the byte; its neighbours still decode.

    ⚑⚑ TS1-d: replacement characters would parse into a silently altered record reading as
    genuine. Reported per line, so one torn line does not cost the file.
    """
    good = _line({"type": "user", "message": {"role": "user", "content": "hi"}}).encode()
    torn = b'{"type": "user", "text": "caf\xe9"}'
    path = tmp_path / "t.jsonl"
    path.write_bytes(b"\n".join([good, torn, good]) + b"\n")
    records = list(read_path(path))
    That([type(r) for r in records]).equals([UserRecord, MalformedLine, UserRecord])
    torn_record = records[1]
    torn_record = instance(torn_record, MalformedLine)
    That(torn_record.line).equals(_TORN_AT)
    Having(torn_record.error).contains("invalid UTF-8 at byte")


_USER = b'{"type": "user", "message": {"role": "user", "content": "hi"}}'
_SHAPES = {
    "ends with a newline": b'{"type": "system"}\n{bad\n' + _USER + b"\n",
    "has no final newline": b'{"type": "system"}\n{bad',
    "has blank lines": b'\n{"type": "system"}\n\n',
    "has an undecodable line": b'{"a": 1}\n{"text": "caf\xe9"}\n' + _USER + b"\n",
    "is one line": b'{"type": "system"}',
    "is a lone newline": b"\n",
    "is empty": b"",
}
_THREE = 3


def _flat(found: Iterable[Record]) -> list[Record]:
    """Erase every record's line number, so two readings compare by content alone.

    Returns:
        the records with their line numbers erased.

    """
    return [replace(record, line=0) for record in found]


def test_reading_backwards_is_reading_forwards_reversed_whatever_the_chunk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W4341: the same records, last first, for every file shape and a chunk that cuts a line."""
    path = tmp_path / "t.jsonl"
    for chunk in (records.TAIL_CHUNK, 5, 1):
        monkeypatch.setattr(records, "TAIL_CHUNK", chunk)
        for shape, data in _SHAPES.items():
            path.write_bytes(data)
            forward = _flat(read_path(path))
            That(_flat(read_path_reversed(path))).equals(forward[::-1], f"{chunk} {shape}")


def test_a_backward_reading_numbers_lines_from_the_end(tmp_path: Path) -> None:
    """W4341: the last line is -1 and the one before it -2, since the start is not known."""
    path = tmp_path / "t.jsonl"
    path.write_bytes(b'{"a": 1}\n{"b": 2}\n{"c": 3}\n')
    That([record.line for record in read_path_reversed(path)]).equals([-1, -2, -_THREE])
