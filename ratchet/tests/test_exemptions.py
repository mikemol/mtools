# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""A pyproject's per-file exemptions are counted one per (file, rule); unread is never zero (W2138).

⚑ THE CONTROLS: an absent table is a real 0, and text that does not parse, a table that is not a
table, and a file whose rules are not a list each read as None, never as 0.
"""

from mikemol.expect import That, present

from mikemol.ratchet import exemptions

_THREE = 3
_TWO_FILES = """\
[tool.ruff.lint.per-file-ignores]
"tests/*" = ["assert", "S101"]
"src/a.py" = ["subprocess-without-shell-equals-true"]
"""


def test_two_files_holding_three_rules_count_three() -> None:
    """One per (file, rule), not one per file."""
    That(exemptions.count(_TWO_FILES)).equals(_THREE)


def test_an_absent_table_and_an_empty_one_are_a_real_zero() -> None:
    """The file parsed and holds no exemption."""
    That(exemptions.count("")).equals(0)
    That(exemptions.count("[tool.ruff]\nline-length = 100\n")).equals(0)
    That(exemptions.count("[tool.ruff.lint.per-file-ignores]\n")).equals(0)


_MARK = "# " + "noqa"
_TYPE = "# " + "type: ignore[arg-type]"
_RUFF = "# " + "ruff: ignore[assert]"
_TWO = 2


def test_a_comment_that_begins_a_suppression_counts_and_prose_does_not() -> None:
    """W2140: real COMMENT tokens count; a docstring or string that names one does not."""
    clean = 'x = 1\ny = "a ' + _MARK + ' in a string"\n'
    That(exemptions.suppressions(clean)).equals(0)
    That(exemptions.suppressions(f"x = 1  {_MARK}: E501\n")).equals(1)
    That(exemptions.suppressions(f"a = f(1)  {_TYPE}\nb = 2  {_RUFF}\nc = 3\n")).equals(_TWO)
    docstring = '"""Prose that says ' + _MARK + ' is forbidden."""\n'
    That(exemptions.suppressions(docstring)).equals(0)
    That(exemptions.suppressions("# unrelated comment about noqa\n")).equals(0)


def test_a_source_that_does_not_tokenize_is_unread_not_zero() -> None:
    """An unterminated bracket cannot be tokenized, so it reads None."""
    That(exemptions.suppressions("x = (1,\n")).is_same(None)


def test_text_that_does_not_parse_or_has_the_wrong_shape_is_unread() -> None:
    """None is UNREAD: a broken file must not look like a clean one."""
    That(exemptions.count("[tool.ruff")).is_same(None)
    That(exemptions.count('[tool]\nruff = "x"\n')).is_same(None)
    That(exemptions.count('[tool.ruff.lint]\nper-file-ignores = "x"\n')).is_same(None)
    That(exemptions.count('[tool.ruff.lint.per-file-ignores]\n"a.py" = "assert"\n')).is_same(None)


_TRACKED = ["tests/a.py", "tests/b.py", "tests/c.py", "src/a.py"]
_PER_FILE = """\
[tool.ruff.lint.per-file-ignores]
"tests/a.py" = ["assert", "S101"]
"tests/b.py" = ["assert", "S101"]
"tests/c.py" = ["assert", "S101"]
"""
_COLLAPSED = """\
[tool.ruff.lint.per-file-ignores]
"tests/*.py" = ["assert", "S101"]
"""
_NOTHING = """\
[tool.ruff.lint.per-file-ignores]
"zzz/*.py" = ["assert"]
"src/a.py" = ["assert"]
"""
_SIX = 6
_TWO = 2


def test_collapsing_entries_into_a_glob_does_not_change_the_count() -> None:
    """W2387: three files with two rules each is six, and so is one glob matching those three."""
    That(exemptions.count(_PER_FILE, _TRACKED)).equals(_SIX)
    That(exemptions.count(_COLLAPSED, _TRACKED)).equals(_SIX)
    That(exemptions.count(_COLLAPSED)).equals(_TWO)


def test_a_glob_matching_nothing_is_not_free_and_a_plain_key_counts_once() -> None:
    """At least one pair per glob key; a key with no glob character is one pair per rule."""
    That(exemptions.count(_NOTHING, _TRACKED)).equals(_TWO)


def test_a_glob_key_head_did_not_have_is_named_and_one_it_had_is_not() -> None:
    """The house `tests/*` stays when HEAD already has it; unread on either side is None."""
    That(exemptions.new_globs(_PER_FILE, _COLLAPSED)).equals(["tests/*.py"])
    That(exemptions.new_globs(_COLLAPSED, _COLLAPSED)).equals([])
    That(exemptions.new_globs(_PER_FILE, _PER_FILE)).equals([])
    That(exemptions.new_globs("[tool.ruff", _COLLAPSED)).is_same(None)
    That(exemptions.new_globs(_COLLAPSED, '[tool]\nruff = "x"\n')).is_same(None)


def test_the_exemption_entries_are_exactly_the_pairs_the_count_counts() -> None:
    """W2306 slice 2: the list is as long as the count, a glob names each file it matches."""
    for text, tracked in (
        (_PER_FILE, _TRACKED),
        (_COLLAPSED, _TRACKED),
        (_COLLAPSED, None),
        (_NOTHING, _TRACKED),
    ):
        listed = exemptions.entries(text, tracked)
        listed = present(listed)
        counted = exemptions.count(text, tracked)
        counted = present(counted)
        That(len(listed)).equals(counted)
    collapsed = exemptions.entries(_COLLAPSED, _TRACKED)
    collapsed = present(collapsed)
    That({file for file, _rule in collapsed}).equals({"tests/a.py", "tests/b.py", "tests/c.py"})
    That(exemptions.entries("[tool.ruff", _TRACKED)).is_same(None)
