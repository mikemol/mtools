# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `regexop`: a caller-declared regex defect, judged against a caller's suite."""

from __future__ import annotations

import pytest
from mikemol.expect import That

from mikemol.mutation import mutate, regexop

SRC = """\
def key(code, rel):
    return f"{code}::{rel}"


def other(code, rel):
    return f"{code}::{rel}"
"""
PATTERN = r'f"\{code\}::\{rel\}"'
LITERAL = 'f"{code}::{rel}"'
REPL = r'f"{code}::{rel}:{1}"'
BOTH = 2


def _pins_key_format(source: str) -> bool:
    """Play a suite that pins the exact key format of `key`.

    Returns:
        Whether the source still carries the pinned format.

    """
    return source.count('return f"{code}::{rel}"') == BOTH


def _only_calls(source: str) -> bool:
    """Play a suite that merely reaches `key` and pins no format.

    Returns:
        Whether `key` is still defined.

    """
    return "def key" in source


def test_apply_regex_rewrites_only_inside_the_named_def() -> None:
    """The def scope confines the rewrite; the sibling def stays byte-identical."""
    spec = regexop.RegexSpec("gains-line", PATTERN, REPL, def_name="key")
    out = regexop.apply_regex(SRC, spec)
    That(out).equals(SRC.replace(LITERAL, REPL, 1))


def test_apply_regex_confines_to_a_line_range_and_defaults_to_the_whole_file() -> None:
    """A range edits only its lines; with no scope every match in the file changes."""
    ranged = regexop.RegexSpec("r", PATTERN, REPL, lines=(5, 99))
    first_line_kept = regexop.apply_regex(SRC, ranged)
    That(first_line_kept).equals(SRC[::-1].replace(LITERAL[::-1], REPL[::-1], 1)[::-1])
    whole = regexop.RegexSpec("w", PATTERN, REPL)
    That(regexop.apply_regex(SRC, whole).count(REPL)).equals(BOTH)


def test_a_miss_is_unapplied_and_a_missing_scope_is_loud() -> None:
    """No match is an UnappliedError (a KeyError); an absent def or range is a KeyError."""
    with pytest.raises(regexop.UnappliedError):
        regexop.apply_regex(SRC, regexop.RegexSpec("m", "nothing-here", "x"))
    with pytest.raises(KeyError, match="not a def-site"):
        regexop.apply_regex(SRC, regexop.RegexSpec("d", PATTERN, REPL, def_name="ghost"))
    with pytest.raises(KeyError, match="past the end"):
        regexop.apply_regex(SRC, regexop.RegexSpec("l", PATTERN, REPL, lines=(50, 60)))


NESTED = """\
def outer():
    def inner():
        return 1
    return inner
"""


def test_a_nested_def_is_scoped_by_either_spelling_of_its_name() -> None:
    """The report prints `outer.<locals>.inner`, def_sites yields `outer.inner`: both name it."""
    expected = NESTED.replace("return 1", "return 2")
    for name in ("outer.<locals>.inner", "outer.inner"):
        spec = regexop.RegexSpec("n", "return 1", "return 2", def_name=name)
        That(regexop.apply_regex(NESTED, spec)).equals(expected)


def test_a_contradictory_scope_or_an_unparseable_rewrite_is_refused() -> None:
    """A def plus a range, an inverted range, and a rewrite that breaks the syntax all raise."""
    with pytest.raises(ValueError, match="not both"):
        regexop.RegexSpec("b", PATTERN, REPL, def_name="key", lines=(1, 2))
    with pytest.raises(ValueError, match="first <= last"):
        regexop.RegexSpec("i", PATTERN, REPL, lines=(3, 2))
    with pytest.raises(ValueError, match="does not parse"):
        regexop.apply_regex(SRC, regexop.RegexSpec("s", r"return", "return (("))


def test_judge_kills_a_defect_the_suite_pins_and_spares_one_it_does_not() -> None:
    """The same defect is KILLED by a format-pinning suite and SURVIVES a reach-only suite."""
    spec = regexop.RegexSpec("gains-line", PATTERN, REPL, def_name="key")
    That(regexop.judge(SRC, spec, _pins_key_format)).is_same(regexop.Verdict.KILLED)
    That(regexop.judge(SRC, spec, _only_calls)).is_same(regexop.Verdict.SURVIVED)


def test_judge_reports_unapplied_never_killed_or_survived_for_a_miss() -> None:
    """A regex that matches nothing is UNAPPLIED whatever the suite says."""
    spec = regexop.RegexSpec("m", "nothing-here", "x")
    That(regexop.judge(SRC, spec, _only_calls)).is_same(regexop.Verdict.UNAPPLIED)


def test_judge_demands_a_passing_positive_control() -> None:
    """When the unmutated source fails the suite, nothing is concluded, even for a miss."""
    spec = regexop.RegexSpec("gains-line", PATTERN, REPL, def_name="key")
    broken = "def z(): pass\n"
    That(regexop.judge(broken, spec, _pins_key_format)).is_same(regexop.Verdict.CONTROL_FAILED)
    miss = regexop.RegexSpec("m", "nothing-here", "x")
    That(regexop.judge(broken, miss, _pins_key_format)).is_same(regexop.Verdict.CONTROL_FAILED)


def test_parse_regex_spec_round_trips_every_field_and_scope_form() -> None:
    """Name, pattern and replacement survive; the scope is empty, a def or a line range."""
    whole = regexop.parse_regex_spec("n|a.b|c d|")
    That(whole).equals(regexop.RegexSpec("n", "a.b", "c d"))
    scoped = regexop.parse_regex_spec("n|p|r|def=Cls.meth")
    That(scoped).equals(regexop.RegexSpec("n", "p", "r", def_name="Cls.meth"))
    ranged = regexop.parse_regex_spec("n|p|r|lines=3-9")
    That(ranged).equals(regexop.RegexSpec("n", "p", "r", lines=(3, 9)))


def test_parse_regex_spec_decodes_the_escaped_delimiter_and_percent() -> None:
    """`%7C` is a literal pipe and `%25` a literal percent, in pattern and in replacement."""
    spec = regexop.parse_regex_spec("n|a%7Cb%25|x%7C%7Cy%25%7C|")
    That(spec.pattern).equals("a|b%")
    That(spec.replacement).equals("x||y%|")


def test_parse_regex_spec_refuses_every_malformed_string() -> None:
    """A missing or extra field, empty name, bad escape, bad scope or bad range raises."""
    bad = [
        "n|p|r",
        "n|p|r|def=x|extra",
        "|p|r|",
        "n|p%|r|",
        "n|p%zz|r|",
        "n|p|r|def=",
        "n|p|r|file=x",
        "n|p|r|lines=3",
        "n|p|r|lines=a-b",
        "n|p|r|lines=3-x",
        "n|p|r|lines=-3",
        "n|p|r|lines=9-3",
        "n|p|r|lines=0-3",
    ]
    for text in bad:
        with pytest.raises(ValueError, match="regex spec"):
            regexop.parse_regex_spec(text)


def test_emit_mutant_applies_a_regex_spec_end_to_end() -> None:
    """`regex:<...>` rewrites inside its scope; a miss stays UnappliedError; others unchanged."""
    spec = r'gains-line|f"\{code\}::\{rel\}"|f"{code}%7C{rel}"|def=key'
    out = mutate.emit_mutant(SRC, "regex:" + spec)
    That(out).equals(SRC.replace(LITERAL, 'f"{code}|{rel}"', 1))
    with pytest.raises(regexop.UnappliedError):
        mutate.emit_mutant(SRC, "regex:m|nothing-here|x|")
    with pytest.raises(ValueError, match="regex spec"):
        mutate.emit_mutant(SRC, "regex:only-a-name")
