# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for stage 4: every record gets one speaker kind, and the operator is not over-counted.

Every fixture is SYNTHETIC and built inline. Real transcript excerpts are held by substrate's
operator and do not enter this tree.
"""

from __future__ import annotations

import json

from mikemol.expect import Having, That

from mikemol.transcriptstruct.provenance import Provenance, classify
from mikemol.transcriptstruct.records import parse_line

_TICK = "[synthetic tick]"


def _user(content: object, **flags: object) -> str:
    """Build a synthetic user line, with any extra envelope flags.

    Returns:
        the JSONL line.

    """
    message: dict[str, object] = {"role": "user", "content": content}
    envelope: dict[str, object] = {"type": "user", "message": message, **flags}
    return json.dumps(envelope)


def _queued(origin: str | None, prompt: str) -> str:
    """Build a synthetic queued-command attachment line.

    Returns:
        the JSONL line.

    """
    body: dict[str, object] = {"type": "queued_command", "prompt": prompt}
    if origin is not None:
        body["origin"] = {"kind": origin}
    envelope: dict[str, object] = {"type": "attachment", "message": None, "attachment": body}
    return json.dumps(envelope)


def test_plain_user_prose_is_human() -> None:
    """Text the operator typed, with nothing wrapped around it, is `human`."""
    That(classify(parse_line(_user("drain the tier"), 1))).equals(
        Provenance("human", "drain the tier")
    )


def test_a_system_reminder_is_stripped_and_what_remains_is_human() -> None:
    """A reminder injected around the operator's words is removed; the words stay `human`."""
    text = "<system-reminder>be careful</system-reminder>go ahead"
    That(classify(parse_line(_user(text), 1))).equals(Provenance("human", "go ahead"))


def test_text_that_is_only_harness_plumbing_is_harness() -> None:
    """A task notification alone leaves nothing typed: `harness`, with no text to search."""
    text = "<task-notification><task-id>x</task-id><status>done</status></task-notification>"
    That(classify(parse_line(_user(text), 1))).equals(Provenance("harness", ""))


def test_tool_output_wearing_the_user_role_is_tool_result() -> None:
    """User-role content made only of tool_result blocks is `tool_result`, never the operator."""
    content = [{"type": "tool_result", "content": "ls output"}]
    That(classify(parse_line(_user(content), 1)).kind).equals("tool_result")


_ANSWER = 'Your questions have been answered: "May it?"="No, shard finer only". Continue.'


def _answered(result: object) -> str:
    """Build a synthetic tool_result user line carrying a `toolUseResult` envelope field.

    Returns:
        the JSONL line.

    """
    content = [{"type": "tool_result", "content": _ANSWER, "tool_use_id": "t1"}]
    return _user(content, toolUseResult=result)


def test_an_answered_question_is_the_operator_speaking_and_only_the_answers_are_its_text() -> None:
    """W3281: a tool_result whose `toolUseResult` has questions AND answers is `human`.

    ⚑ THE CONTROL IS THE SAME LINE WITHOUT THE ENVELOPE FIELD: the content is identical, and it
    stays `tool_result`, so the kind is decided by the envelope's own record of an answered
    question and not by the words "have been answered" in the text.

    ⚑ THE QUESTION IS THE MODEL'S WORDING, NOT THE OPERATOR'S: the text is the answers alone, so a
    term that appears only in the question matches no operator speech, and a multi-select answer
    contributes each of its choices.
    """
    result: dict[str, object] = {
        "questions": ["Shall the zebra be ruled?"],
        "answers": {"Shall the zebra be ruled?": "No, shard finer only", "Which?": ["a", " b "]},
    }
    found = classify(parse_line(_answered(result), 1))
    That(found).equals(Provenance("human", "No, shard finer only\na\nb"))
    Having(found.text).lacks("zebra")
    plain = [{"type": "tool_result", "content": _ANSWER, "tool_use_id": "t1"}]
    That(classify(parse_line(_user(plain), 1)).kind).equals("tool_result")


def test_a_tool_use_result_with_no_answered_question_or_no_answer_stays_tool_result() -> None:
    """W3281: half a pair, a non-object, or answers with no answer in them is tool output."""
    ask: dict[str, object] = {"questions": ["Q?"]}
    results: list[object] = [
        {"questions": []},
        {"answers": {"Q?": "No"}},
        "text",
        ["questions", "answers"],
        {**ask, "answers": {}},
        {**ask, "answers": {"Q?": ""}},
        {**ask, "answers": {"Q?": "  "}},
        {**ask, "answers": {"Q?": []}},
        {**ask, "answers": "No"},
        {**ask, "answers": {"Q?": 3}},
    ]
    for result in [*results, None]:
        That(classify(parse_line(_answered(result), 1)).kind).equals("tool_result")


def test_a_compaction_summary_is_its_own_kind() -> None:
    """An isCompactSummary envelope is `compact_summary`: a gloss, not the operator speaking."""
    line = _user("summary of earlier turns", isCompactSummary=True)
    That(classify(parse_line(line, 1)).kind).equals("compact_summary")


def test_a_queued_attachment_takes_its_nested_origin() -> None:
    """A queued command's nested `origin.kind` makes it `human` or `peer`.

    ⚑ Measured on a real transcript, 287 queued commands carried an origin and the old reader
    judged 0 of them human, so an operator's mid-turn directive did not exist to a search.
    """
    That(classify(parse_line(_queued("human", "stop"), 1))).equals(Provenance("human", "stop"))
    That(classify(parse_line(_queued("peer", "hello"), 1))).equals(Provenance("peer", "hello"))


def test_an_attachment_without_an_origin_is_harness() -> None:
    """A queued attachment with no origin was put there by the harness itself."""
    That(classify(parse_line(_queued(None, "resume"), 1)).kind).equals("harness")


def test_an_unlisted_origin_kind_is_unknown_not_human() -> None:
    """An origin kind this module does not know is `unknown`: guessing `human` would over-count."""
    That(classify(parse_line(_queued("robot", "x"), 1)).kind).equals("unknown")


def test_a_cross_session_message_in_user_text_is_peer() -> None:
    """A `<cross-session-message>` wrapper as user text is another session speaking: `peer`."""
    text = '<cross-session-message from="s">hi</cross-session-message>'
    That(classify(parse_line(_user(text), 1)).kind).equals("peer")


def test_a_declared_scheduled_prefix_is_scheduled_and_undeclared_stays_human() -> None:
    """A tick prompt is `scheduled` only when the caller names its prefix (study shape 5).

    ⚑ Nothing in the envelope marks a cron prompt, so the arm pins both sides: declared, it is
    `scheduled`; undeclared, it is `human`, which is the old behaviour and is not guessed away.
    """
    record = parse_line(_user(f"{_TICK} run one tick"), 1)
    That(classify(record, scheduled=[_TICK]).kind).equals("scheduled")
    That(classify(record).kind).equals("human")


def test_unknown_and_malformed_lines_are_unknown() -> None:
    """A record stage 1 could not decode has no speaker: `unknown`, never dropped."""
    That(classify(parse_line('{"type": "summary"}', 1)).kind).equals("unknown")
    That(classify(parse_line("{not json", 1)).kind).equals("unknown")
