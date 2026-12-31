# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for the ledger line: structured columns, and a refusal of anything that shifts them."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from mikemol.expect import Having, That, holds, instance, needed

from mikemol.pathsforward.ledger import (
    OPERATOR,
    Entry,
    MalformedEntryError,
    Parsed,
    Unparsed,
    actor_of,
    append,
    line,
    parse,
    read,
)

if TYPE_CHECKING:
    from pathlib import Path

_STAMP = "2026-09-23T12:00:00Z"

# The first line of mtools' own ledger, verbatim but for a shortened note: the pre-structured
# shape, `state_hash=` where `evidence=` now goes.
_LEGACY = (
    '2026-09-19T00:00:00Z  tick  --  migrated  --        "hand-rolled loop 2ddc3876 → '
    'paths-forward-loop skill"  state_hash=0ddc037d2b6bd02a'
)


def test_a_line_carries_the_mechanism_column() -> None:
    """The line is stamp, kind, symbol, outcome, mechanism, quoted note (summit's columns)."""
    got = line(Entry("tick", "W7", "advanced", "unblock", "skeleton written"), _STAMP)
    That(got.split()).equals([_STAMP, "tick", "W7", "advanced", "unblock", '"skeleton', 'written"'])


def test_evidence_is_appended_as_a_column() -> None:
    """Evidence, when given, is the last column."""
    got = line(Entry("tick", "W7", "advanced", "unblock", "n", "shapes/x.ttl@4f2a"), _STAMP)
    needed(got.endswith("  evidence=shapes/x.ttl@4f2a"))


def test_a_quote_in_the_note_is_escaped() -> None:
    """A double quote inside the note is escaped, so the note stays one quoted column."""
    needed(line(Entry("tick", "--", "idle", "--", 'say "hi"'), _STAMP).endswith('"say \\"hi\\""'))


def test_a_backslash_in_the_note_is_escaped() -> None:
    """⚑ A note ending in a backslash would make its closing quote read as escaped.

    Measured on HEAD 2026-09-25: the note was written with a single trailing backslash before
    the closing quote, which no reader can tell from an escaped quote.
    """
    needed(line(Entry("tick", "--", "idle", "--", "a\\"), _STAMP).endswith('"a\\\\"'))


@pytest.mark.parametrize(
    "entry",
    [
        Entry("tick", "W7", "two words", "sweep", "n"),
        Entry("tick", "W7", "", "sweep", "n"),
        Entry("tick", "Wx", "advanced", "sweep", "n"),
        Entry("tick", "W7", "advanced", "sweep", "two\nlines"),
    ],
)
def test_an_entry_that_would_shift_columns_is_refused(entry: Entry) -> None:
    """A spaced or empty column, a malformed symbol, or a multi-line note is refused."""
    with pytest.raises(MalformedEntryError, match="ledger"):
        line(entry, _STAMP)


@pytest.mark.parametrize(
    "entry",
    [
        Entry("tick", "W7", "advanced", "unblock", "skeleton written"),
        Entry("peer", "luthen-observability:W55", "nudged", "--", "a cross-repo edge"),
        Entry("tick", "--", "idle", "--", 'say "hi"'),
        Entry("tick", "--", "idle", "--", "a\\"),
        Entry("note", "W12", "peer", "--", "n", "commit abc; two words of evidence"),
    ],
)
def test_parse_reads_back_exactly_what_line_wrote(entry: Entry) -> None:
    """⚑⚑ `parse` inverts `line`: quotes, backslashes and spaced evidence round-trip exactly."""
    That(parse(line(entry, _STAMP))).equals(Parsed(_STAMP, entry))


_UNREADABLE_STAMPS = ("2026-09-24T", "2026-09-24", "2026-09-24T12:00:00")
"""What the reader refuses: a partial or naive stamp."""
_BAD_STAMPS = (*_UNREADABLE_STAMPS, "2026-09-24T12:00:00+02:00")
"""What the writer refuses: those, and the offset form, which the reader takes (W1506)."""


@pytest.mark.parametrize("stamp", _BAD_STAMPS)
def test_a_stamp_that_is_not_a_whole_utc_second_is_refused(stamp: str) -> None:
    """⚑ The writer refuses a truncated, naive or offset stamp; nothing is written.

    nemik, 2026-09-25: a stamp column read `2026-09-24T`, one token, so it split as structured.
    """
    with pytest.raises(MalformedEntryError, match="stamp"):
        line(Entry("tick", "W7", "advanced", "unblock", "n"), stamp)


@pytest.mark.parametrize("stamp", _UNREADABLE_STAMPS)
def test_a_line_with_a_bad_stamp_reads_back_unparsed(stamp: str) -> None:
    """⚑ A line whose stamp names no whole aware second reads back `Unparsed`, naming the stamp.

    A numeric offset is readable (W1506, el-openglo 2026-10-17) and the writer still refuses it.
    """
    got = parse(f'{stamp}  tick  W7  advanced  unblock  "n"')
    got = instance(got, Unparsed)
    Having(got.why).contains(stamp)


@pytest.mark.parametrize(
    ("text", "why"),
    [
        (_LEGACY, "not stamp"),
        ('2026-09-19T00:00:00Z  tick  W50b  done  sweep  "historical"', "neither"),
        ("free text a human typed", "not stamp"),
    ],
)
def test_a_line_that_is_not_an_entry_comes_back_unparsed(text: str, why: str) -> None:
    """⚑ A legacy or malformed line comes back whole as `Unparsed` with its reason, never raised."""
    got = parse(text)
    got = instance(got, Unparsed)
    That(got.raw).equals(text)
    Having(got.why).contains(why)


def test_read_parses_every_line_in_order(tmp_path: Path) -> None:
    """A whole ledger reads line by line, blank lines skipped, legacy lines kept as `Unparsed`."""
    path = tmp_path / "paths-forward.ledger"
    entry = Entry("tick", "W7", "advanced", "unblock", "n")
    path.write_text(f"{_LEGACY}\n\n{line(entry, _STAMP)}\n", encoding="utf-8")
    got = read(path)
    That([type(g).__name__ for g in got]).equals(["Unparsed", "Parsed"])
    That(got[1]).equals(Parsed(_STAMP, entry))


def test_append_only_appends(tmp_path: Path) -> None:
    """Two appends leave two lines, in order."""
    path = tmp_path / "paths-forward.ledger"
    append(path, "one")
    append(path, "two")
    That(path.read_text(encoding="utf-8").splitlines()).equals(["one", "two"])


_SESSION = "0709aae6-1dba-4fe5-bfbe-24d21edd31e0"


def test_an_actor_sits_between_the_session_and_the_evidence_and_reads_back() -> None:
    """W1790 (nemik:W770): the operator is named only by `actor=operator`, in its column."""
    entry = Entry("status", "W1", "blocked>done", "writer", "n", "ev", _SESSION, OPERATOR)
    got = line(entry, _STAMP)
    needed(got.endswith(f"  session={_SESSION}  actor=operator  evidence=ev"))
    That(parse(got)).equals(Parsed(_STAMP, entry))


def test_a_line_with_no_actor_reads_as_none_and_one_with_no_session_still_parses() -> None:
    """The control: the old shape is unchanged, and an actor needs no session beside it."""
    old = Entry("tick", "W7", "advanced", "unblock", "n", "", _SESSION)
    Having(line(old, _STAMP)).lacks("actor=")
    That(parse(line(old, _STAMP))).equals(Parsed(_STAMP, old))
    bare = Entry("status", "W1", "blocked>done", "writer", "n", actor=OPERATOR)
    That(parse(line(bare, _STAMP))).equals(Parsed(_STAMP, bare))


@pytest.mark.parametrize("actor", ["Operator", "two words", "9x", "op=erator"])
def test_an_actor_that_is_not_a_lower_case_word_is_refused(actor: str) -> None:
    """A spaced, capitalised or odd actor would shift columns for a reader; nothing is written."""
    with pytest.raises(MalformedEntryError, match="actor"):
        line(Entry("tick", "W7", "advanced", "unblock", "n", actor=actor), _STAMP)


def test_only_a_lift_is_the_operators_act() -> None:
    """The writer names the operator for a signed lift and for nothing else."""
    That(actor_of({"lift": "token"})).equals(OPERATOR)
    holds(not actor_of({"update": "W1"}))
    holds(not actor_of({"lift": None}))
