# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `mikemol.pycodemod.commentary`: the census, its kinds, its blocks and the gate.

⚑⚑ EVERY READER IS ASKED ABOUT A FILE IT CANNOT READ, beside one it can: an empty result must be
distinguishable from a blind one.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from mikemol.expect import Having, That, holds, needed

from mikemol.pycodemod import commentary
from mikemol.pycodemod.core import Skip

if TYPE_CHECKING:
    from pathlib import Path

_MODULE = '''"""Module doc.

⚑ A MODULE NOTE
continues here.
"""


class Box:
    """⚑ A CLASS NOTE."""

    def inner(self) -> None:
        # ⚑ INSIDE `inner` and `--flag`
        if self:
            "⚑ AN IF-BODY STRING IS PAYLOAD"
        print("⚑ PRINTED")


async def later() -> None:
    """⚑ AN ASYNC NOTE."""
'''


def _write(tmp_path: Path, name: str, text: str) -> str:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return str(path)


def _unreadable(tmp_path: Path) -> str:
    path = tmp_path / "latin.py"
    path.write_bytes(b"# \xe9\n")
    return str(path)


def test_a_mark_is_bounded_only_where_it_is_alphanumeric() -> None:
    """⚑⚑ `NB` must not fire inside "UNBALANCED"; `⚑` must still fire with no word boundary."""
    needed(commentary.mark_hit("NB", "an NB note"))
    holds(not commentary.mark_hit("NB", "UNBALANCED"))
    holds(not commentary.mark_hit("NB", "NBX"))
    needed(commentary.mark_hit("⚑", "x⚑y"))
    needed(commentary.mark_hit("⚑NB", "x⚑NB y"))
    holds(not commentary.mark_hit("⚑NB", "x⚑NBy"))
    needed(commentary.mark_hit("NB⚑", "x NB⚑y"))
    holds(not commentary.mark_hit("NB⚑", "xNB⚑y"))
    holds(not commentary.mark_hit("", "anything"))


def test_the_key_is_the_sentence_not_the_bytes() -> None:
    """A re-indented, re-commented line keys to the same sentence."""
    That(commentary.commentary_key("    # ⚑  A   note")).equals("⚑ A note")
    That(commentary.commentary_key('  """ ⚑ A note')).equals("⚑ A note")
    That(commentary.commentary_key(":'⚑ A note  ")).equals("⚑ A note")


def test_the_census_counts_every_marked_line_and_reports_the_unread(tmp_path: Path) -> None:
    """⚑ Marked lines in comments, docstrings and printed strings all count; unread is named."""
    one = _write(tmp_path, "one.py", "# ⚑ same\nx = 1\n    # ⚑ same\nprint('⚑ other')\n")
    empty = _write(tmp_path, "empty.py", "x = 1\n")
    latin = _unreadable(tmp_path)
    paths = [one, empty, latin]
    got = commentary.commentary_census(paths)
    That(got.rows).equals([commentary.CensusRow(one, 3, 2)])
    That(got.texts).equals({"⚑ same": [(one, 1), (one, 3)], "print('⚑ other')": [(one, 4)]})
    That(got.nfiles).equals(len(paths))
    That(got.skipped).equals([Skip(latin, "undecodable", "UnicodeDecodeError")])


def test_the_census_honours_a_widened_mark_set(tmp_path: Path) -> None:
    """A caller's marks replace the default; the default alone does not see them."""
    path = _write(tmp_path, "nb.py", "# NB: read me\n")
    That(commentary.commentary_census([path]).rows).equals([])
    widened = commentary.commentary_census([path], marks=("NB",))
    That(widened.rows).equals([commentary.CensusRow(path, 1, 1)])


def test_kinds_file_each_mark_where_it_lives(tmp_path: Path) -> None:
    """⚑⚑ Docstrings of module, class and def are documentation; an if-body string is payload."""
    path = _write(tmp_path, "mod.py", _MODULE)
    got = commentary.commentary_kinds([path, _unreadable(tmp_path)])
    That([h.line for h in got.docstring]).equals([3, 9, 19])
    That([h.line for h in got.comment]).equals([12])
    That([h.text for h in got.executable]).equals(
        ['⚑ AN IF-BODY STRING IS PAYLOAD"', 'print("⚑ PRINTED")']
    )
    That(got.unparsed).equals([])
    That(got.skipped).equals(
        [Skip(str(tmp_path / "latin.py"), "undecodable", "UnicodeDecodeError")]
    )


def test_kinds_file_an_untokenizable_source_as_unparsed(tmp_path: Path) -> None:
    """A file the tokenizer refuses keeps its marks, under `unparsed`."""
    path = _write(tmp_path, "open.py", 'x = """⚑ never closed\n')
    got = commentary.commentary_kinds([path])
    That(got.unparsed).equals([commentary.Hit(path, 1, 'x = """⚑ never closed')])
    That(got.comment).equals([])


def test_kinds_skip_a_file_with_no_marks(tmp_path: Path) -> None:
    """An unmarked file, even an untokenizable one, contributes nothing to any kind."""
    path = _write(tmp_path, "open.py", 'x = """never closed\n')
    That(commentary.commentary_kinds([path])).equals(commentary.Kinds())


def test_scope_index_names_the_innermost_owner() -> None:
    """Nested defs are qualified and win over their parents; module lines have no owner."""
    got = commentary.scope_index(_MODULE)
    That((got[8], got[12], got[19])).equals(("Box", "Box.inner", "later"))
    Having(got).lacks(1)
    That(commentary.scope_index("def (:\n")).equals({})


def test_cited_symbols_are_backticked_flags_and_names() -> None:
    """Backticks cite; bare capitals are emphasis."""
    text = "SEE `--roundtrip`, `-v`, `mod.fn()` and `x` but not SET or `9x`"
    That(commentary.cited_symbols(text)).equals(["--roundtrip", "-v", "mod.fn()", "x"])


def test_a_block_runs_to_a_blank_a_quote_or_the_next_mark(tmp_path: Path) -> None:
    """⚑⚑⚑ A paragraph is one incident, carrying its owner and its citations."""
    path = _write(tmp_path, "mod.py", _MODULE)
    got = commentary.commentary_blocks([path, _unreadable(tmp_path)])
    That([(b.start, b.end, b.enclosing) for b in got.found]).equals(
        [
            (3, 4, None),
            (9, 9, "Box"),
            (12, 13, "Box.inner"),
            (14, 14, "Box.inner"),
            (15, 15, "Box.inner"),
            (19, 19, "later"),
        ]
    )
    That(got.found[0].text).equals("⚑ A MODULE NOTE continues here.")
    That(got.found[2].cited).equals(["--flag", "inner"])
    latin = str(tmp_path / "latin.py")
    That(got.skipped).equals([Skip(latin, "undecodable", "UnicodeDecodeError")])


def test_consecutive_marks_are_separate_blocks(tmp_path: Path) -> None:
    """A marked line ends the block before it; an unparseable file still yields blocks."""
    path = _write(tmp_path, "two.py", "# ⚑ one\n# ⚑ two\ndef (:\n")
    got = commentary.commentary_blocks([path])
    That([(b.start, b.end, b.enclosing) for b in got.found]).equals([(1, 1, None), (2, 3, None)])


def test_the_gate_names_what_a_split_lost_and_where_it_came_from(tmp_path: Path) -> None:
    """⚑ A set difference across a revision; an absent path is listed, not an error."""
    kept = _write(tmp_path, "kept.py", "# ⚑ kept\n# ⚑ new\n")
    sibling = _write(tmp_path, "sibling.py", "# ⚑ moved\n")
    baseline = {"kept.py": "# ⚑ kept\n    # ⚑   moved\n# ⚑ dropped\n"}
    got = commentary.commentary_lost([kept, sibling], tmp_path, baseline.get)
    That(got.lost).equals(["⚑ dropped"])
    That(got.gained).equals(["⚑ new"])
    That((got.n_before, got.n_after)).equals((3, 3))
    That(got.origins["⚑ dropped"]).equals(["kept.py"])
    That(got.absent_before).equals(["sibling.py"])
    That(got.skipped).equals([])


def test_the_gate_matches_both_sides_with_one_matcher(tmp_path: Path) -> None:
    """⚑⚑ With mark `NB`, "UNBALANCED" is not a mark before OR after: nothing is lost."""
    path = _write(tmp_path, "a.py", "# UNBALANCED\n# NB kept\n")
    before = {"a.py": "# UNBALANCED\n# NB kept\n"}
    got = commentary.commentary_lost([path], tmp_path, before.get, marks=("NB",))
    That(got.lost).equals([])
    That((got.n_before, got.n_after)).equals((1, 1))


def test_the_gate_reports_an_unreadable_file(tmp_path: Path) -> None:
    """A file unreadable NOW is reported, not read as having lost everything silently."""
    latin = _unreadable(tmp_path)
    got = commentary.commentary_lost([latin], tmp_path, {"latin.py": "# ⚑ was\n"}.get)
    That(got.skipped).equals([Skip(latin, "undecodable", "UnicodeDecodeError")])
    That(got.lost).equals(["⚑ was"])
