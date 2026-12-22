# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for stage 1: every physical line in exactly one record, malformed lines carried.

The six `.ics` fixtures are life's SYNTHETIC set (life 4a652ec, UIDs @life.invalid), copied
verbatim with their CRLF terminators. Inline fixtures are synthetic too. Nothing from a real
calendar enters this tree.
"""

from __future__ import annotations

from pathlib import Path

import pytest
from mikemol.expect import Having, That, holds, instance, needed

from mikemol.icsstruct.lexical import (
    ContentLine,
    Malformed,
    Record,
    lex,
    physical_lines,
    split_content_line,
)

_FIXTURES = Path(__file__).parent / "fixtures"
_ALL = sorted(p.name for p in _FIXTURES.glob("*.ics"))
_WELL_FORMED = [name for name in _ALL if not name.startswith("06-")]
_LIFE_SENT = 6
_TWO_EVENTS = (
    "BEGIN:VCALENDAR\n"
    "BEGIN:VEVENT\n"
    "UID:a@life.invalid\n"
    "END:VEVENT\n"
    "BEGIN:VEVENT\n"
    "UID:b@life.invalid\n"
    "END:VEVENT\n"
    "END:VCALENDAR\n"
)


def _read(name: str) -> str:
    """Read a fixture with its terminators intact (no newline translation).

    Returns:
        the file text.

    """
    return (_FIXTURES / name).read_bytes().decode("utf-8")


def _spans(records: tuple[Record, ...]) -> list[int]:
    """Flatten every record's span into the physical line numbers it claims.

    Returns:
        the line numbers, in record order.

    """
    return [n for r in records for n in range(r.first, r.last + 1)]


def _malformed(text: str) -> list[tuple[int, str]]:
    """Lex and keep only the malformed records, as (first line, reason).

    Returns:
        the malformed records, in input order.

    """
    return [(r.first, r.reason) for r in lex(text) if isinstance(r, Malformed)]


def test_fixture_set_is_the_six_life_sent() -> None:
    """The fixture glob sees all six files, so a parametrize over it cannot pass empty."""
    That(len(_ALL)).equals(_LIFE_SENT)


@pytest.mark.parametrize("name", _ALL)
def test_every_physical_line_is_in_exactly_one_record(name: str) -> None:
    """Record spans partition the physical lines in order: no gap, no overlap, nothing dropped."""
    text = _read(name)
    lines = physical_lines(text)
    records = lex(text)
    That(_spans(records)).equals(list(range(1, len(lines) + 1)))
    needed(all(r.raw == tuple(lines[r.first - 1 : r.last]) for r in records))


@pytest.mark.parametrize("name", _WELL_FORMED)
def test_a_well_formed_fixture_yields_no_malformed_record(name: str) -> None:
    """The positive control: the reader does not report damage where there is none."""
    holds(not _malformed(_read(name)))


def test_the_malformed_fixture_yields_exactly_its_three_defects() -> None:
    """Fixture 06: a stray END, a line with no colon, and a VEVENT an outer END closes over.

    ⚑ `END:VCALENDAR` over an open VEVENT closes the VCALENDAR and reports the VEVENT unclosed.
    Treating it as a stray instead would report the calendar unclosed too — a fourth defect the
    file does not have.
    """
    That(_malformed(_read("06-malformed.ics"))).equals(
        [
            (11, "END:VTODO with no open BEGIN"),
            (12, "BEGIN:VEVENT is never closed"),
            (15, "no colon outside quotes, so no value"),
        ]
    )


def test_crlf_and_bare_lf_lex_identically() -> None:
    """A hand-edited LF file yields the same records as the CRLF export it came from."""
    crlf = _read("01-weekly-rrule-exdate.ics")
    Having(crlf).contains("\r\n")
    That(lex(crlf.replace("\r\n", "\n"))).equals(lex(crlf))


def test_a_folded_line_unfolds_into_one_record_spanning_both_lines() -> None:
    """A continuation's one leading blank is removed and the rest joins the line before it."""
    (rec,) = lex("SUMMARY:Synthetic long\r\n  title\r\n")
    rec = instance(rec, ContentLine)
    That((rec.first, rec.last, rec.value)).equals((1, 2, "Synthetic long title"))


def test_a_tab_led_continuation_unfolds_as_a_space_led_one_does() -> None:
    """A continuation may begin with a tab: its one leading blank goes and the rest joins on."""
    (rec,) = lex("SUMMARY:Synthetic long\r\n\ttitle\r\n")
    rec = instance(rec, ContentLine)
    That((rec.first, rec.last, rec.value)).equals((1, 2, "Synthetic longtitle"))


def test_a_colon_inside_a_quoted_parameter_is_not_the_split() -> None:
    """The split is the first colon OUTSIDE quotes; a naive `partition(':')` cuts the CN."""
    split = split_content_line('ATTENDEE;cn="Room: 4";ROLE=CHAIR:mailto:x@life.invalid')
    if isinstance(split, str):
        pytest.fail(split)
    That((split.name, split.params, split.value)).equals(
        ("ATTENDEE", (("CN", '"Room: 4"'), ("ROLE", "CHAIR")), "mailto:x@life.invalid")
    )


def test_a_lower_case_property_name_is_upper_cased() -> None:
    """RFC 5545 §3.1 names are case-insensitive, so the split carries the upper-case form."""
    split = split_content_line("summary:Lunch")
    if isinstance(split, str):
        pytest.fail(split)
    That(split.name).equals("SUMMARY")


def test_an_empty_property_name_is_malformed_with_its_reason() -> None:
    """A line that starts at its colon names nothing, so it is a reason and not a split."""
    That(split_content_line(":value")).equals("empty property name")
    That(split_content_line(";CN=x:value")).equals("empty property name")


def test_a_parameter_without_a_key_or_without_an_equals_is_malformed() -> None:
    """Each half of NAME=VALUE is needed on its own: no `=`, and no name before the `=`."""
    That(split_content_line("X;FOO:v")).equals("parameter 'FOO' is not NAME=VALUE")
    That(split_content_line("X;=v:v")).equals("parameter '=v' is not NAME=VALUE")


def test_sibling_components_are_told_apart_by_ordinal() -> None:
    """Two VEVENTs in one calendar give their properties distinct paths."""
    uids = [
        (r.value, r.path)
        for r in lex(_TWO_EVENTS)
        if isinstance(r, ContentLine) and r.name == "UID"
    ]
    That(uids).equals(
        [
            ("a@life.invalid", (("VCALENDAR", 1), ("VEVENT", 1))),
            ("b@life.invalid", (("VCALENDAR", 1), ("VEVENT", 2))),
        ]
    )


def test_a_lower_case_begin_and_end_name_the_same_component_as_upper_case() -> None:
    """Component names are case-insensitive: a lower-case BEGIN opens VCALENDAR, END closes it."""
    records = lex("begin:vcalendar\nX-A:1\nend:vcalendar\n")
    That([r.path for r in records if isinstance(r, ContentLine) and r.name == "X-A"]).equals(
        [(("VCALENDAR", 1),)]
    )
    holds(not _malformed("begin:vcalendar\nend:vcalendar\n"))
    holds(not _malformed("BEGIN:VCALENDAR\nEND:vcalendar\n"))


def test_an_end_closes_the_innermost_of_two_same_named_components() -> None:
    """With BEGIN:X twice and one END:X, the outer one is the one left open."""
    That(_malformed("BEGIN:X\nBEGIN:X\nEND:X\n")).equals([(1, "BEGIN:X is never closed")])


def test_a_component_still_open_at_the_end_of_the_text_is_malformed() -> None:
    """An unclosed BEGIN at end of input is reported, not silently accepted."""
    That(_malformed("BEGIN:VCALENDAR\n")).equals([(1, "BEGIN:VCALENDAR is never closed")])


def test_ordinals_restart_under_each_parent() -> None:
    """The second VEVENT's only VALARM is VALARM 1 of that VEVENT, not VALARM 2 of the file."""
    text = (
        "BEGIN:VCALENDAR\nBEGIN:VEVENT\nBEGIN:VALARM\nEND:VALARM\nEND:VEVENT\n"
        "BEGIN:VEVENT\nBEGIN:VALARM\nX-A:1\nEND:VALARM\nEND:VEVENT\nEND:VCALENDAR\n"
    )
    paths = [r.path for r in lex(text) if isinstance(r, ContentLine) and r.name == "X-A"]
    That(paths).equals([(("VCALENDAR", 1), ("VEVENT", 2), ("VALARM", 1))])


def test_an_orphan_continuation_and_an_empty_line_are_records() -> None:
    """An orphan continuation and an empty line cannot be content lines, and neither is dropped."""
    That(_malformed(" orphan\r\n\r\nX-OK:1\r\n")).equals(
        [(1, "continuation with nothing to fold onto"), (2, "empty line")]
    )


def test_a_form_feed_inside_a_value_does_not_split_the_line() -> None:
    """`str.splitlines` would split here and invent a physical line; the reader does not."""
    That(physical_lines("DESCRIPTION:a\x0cb\r\n")).equals(["DESCRIPTION:a\x0cb"])
