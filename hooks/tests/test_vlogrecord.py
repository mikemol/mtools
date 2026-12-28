# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses that one line becomes one record with its fields kept, a good time, and nothing lost.

W1165. ⚑ THE FAILURE LINES ARE THE POINT: a non-JSON line, a JSON array, an over-long line and an
unreadable time must each come back as a record that says what was wrong, never as a dropped line
or a silently wrong time. ⚑ THE CONTROLS: a line with no time field falls back to `now` WITHOUT
`time_unparsed`, so that flag means "a time was there and was not understood", not "no time".
"""

from __future__ import annotations

from mikemol.expect import Having, That

from mikemol.hooks import vlogrecord as vr

_NOW = "2026-10-14T00:00:00.000000Z"
_STREAMS = {"tool": "commit", "repo": "mtools"}


def _record(line: str, how: vr.FieldMap | None = None) -> vr.Record:
    return vr.record_of(line, _STREAMS, _NOW, how)


def test_a_json_object_keeps_its_fields_and_gains_the_stream_fields() -> None:
    """Fields survive as fields, `message` becomes `_msg`, the time is RFC3339 microseconds."""
    line = '{"message": "landed", "sha": "abc1234", "time": "2026-10-13T20:11:40-04:00"}'
    got = _record(line)
    That(got["_msg"]).equals("landed")
    That(got["sha"]).equals("abc1234")
    That(got["_time"]).equals("2026-10-14T00:11:40.000000Z")
    That(got["tool"]).equals("commit")
    That(got["repo"]).equals("mtools")
    Having(got).lacks("parse_failure")


def test_a_number_is_epoch_seconds_or_the_unit_named_and_never_left_an_integer() -> None:
    """1 is one second after the epoch; 1500 ms is 1.5 s; both come back as strings."""
    That(_record('{"ts": 1, "message": "m"}')["_time"]).equals("1970-01-01T00:00:01.000000Z")
    got = _record('{"ts": 1500, "message": "m"}', vr.FieldMap(unit="ms"))
    That(got["_time"]).equals("1970-01-01T00:00:01.500000Z")


def test_a_line_that_is_not_json_is_wrapped_with_a_parse_failure_and_kept() -> None:
    """The text is the message, the time is now, the flag says why, the streams are still there."""
    got = _record("COMMITTED mtools abc1234 W1: subject [PUSHED]\n")
    That(got["_msg"]).equals("COMMITTED mtools abc1234 W1: subject [PUSHED]")
    That(got["_time"]).equals(_NOW)
    That(got["parse_failure"]).equals("not-json")
    That(got["repo"]).equals("mtools")


def test_json_that_is_not_an_object_is_wrapped_not_dropped() -> None:
    """A list parses as JSON but has no fields to keep: it is a message with its own flag."""
    got = _record("[1, 2, 3]")
    That(got["_msg"]).equals("[1, 2, 3]")
    That(got["parse_failure"]).equals("not-an-object")


def test_an_over_long_line_is_cut_and_says_so() -> None:
    """Truncated at `max_line`, flagged, and still a record."""
    short = vr.FieldMap(max_line=10)
    got = _record("x" * 50, short)
    That(got["_msg"]).equals("x" * 10)
    That(got["truncated"]).equals("true")
    Having(_record("x" * 10, short)).lacks("truncated")


def test_an_unreadable_time_falls_back_to_now_and_says_so_but_a_missing_one_does_not() -> None:
    """The control: no time field is not an error, so no `time_unparsed`."""
    bad = _record('{"time": "yesterday-ish", "message": "m"}')
    That(bad["_time"]).equals(_NOW)
    That(bad["time_unparsed"]).equals("true")
    missing = _record('{"message": "m"}')
    That(missing["_time"]).equals(_NOW)
    Having(missing).lacks("time_unparsed")


def test_the_named_keys_override_the_defaults() -> None:
    """`when` is the time and `verdict` the message when the caller says so."""
    line = '{"when": "2026-01-02T03:04:05Z", "verdict": "REFUSED", "time": "1999-01-01T00:00:00Z"}'
    got = _record(line, vr.FieldMap(time_key="when", message_key="verdict"))
    That(got["_msg"]).equals("REFUSED")
    That(got["_time"]).equals("2026-01-02T03:04:05.000000Z")


def test_a_stream_field_that_replaces_a_lines_own_key_is_flagged_with_the_keys() -> None:
    """The stream wins, as it must, but the loss is visible: both clashing keys, sorted."""
    got = _record('{"message": "m", "tool": "from-the-line", "repo": "r", "other": 1}')
    That(got["tool"]).equals("commit")
    That(got["repo"]).equals("mtools")
    That(got["stream_overrode"]).equals("repo,tool")
    That(got["other"]).equals(1)


def test_no_flag_is_set_when_no_line_key_collides_with_a_stream_field() -> None:
    """The control: a line with only its own keys has no `stream_overrode`."""
    Having(_record('{"message": "m", "sha": "1"}')).lacks("stream_overrode")


def test_a_line_without_the_message_key_keeps_its_whole_text_as_the_message() -> None:
    """No `message` field: the line itself is `_msg`, so the record is never message-less."""
    got = _record('{"sha": "abc"}')
    That(got["_msg"]).equals('{"sha": "abc"}')
    That(got["sha"]).equals("abc")
