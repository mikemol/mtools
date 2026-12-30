# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Which parts of a record's text are a mention of someone's words, not the speaker's own (W4031).

⚑ THE OUTERMOST SPAN DECIDES, AND AN UNPAIRED MARK NAMES NOTHING: a quote that stands inside a
fence, an inline code span, a block-quote or a pair of quotation marks is a mention, and the marks
inside a span never reopen the text.
"""

from mikemol.expect import Having, That, holds, needed

from mikemol.transcriptstruct import memclaims, spans

_TICKS = "`" * 3
_LONG_TICKS = "`" * 4
_CURLY_OPEN = "“"
_CURLY_CLOSE = "”"
_ANGLE_OPEN = "«"
_ANGLE_CLOSE = "»"
_FIRST = 0


def _kinds(text: str) -> list[str]:
    return [s.kind for s in spans.spans(text)]


def _held(text: str) -> list[str]:
    return [text[s.start : s.end] for s in spans.spans(text)]


def test_a_fence_that_holds_quotation_marks_is_one_span_whose_marks_reopen_nothing() -> None:
    """The nested case: the outermost span, the fence, decides; its inner quotation is not one."""
    inside = 'the host said "flat sharding" and `more`'
    text = f"before\n{_TICKS}\n{inside}\n{_TICKS}\nafter own words\n"
    That(_kinds(text)).equals([spans.FENCE])
    found = spans.spans(text)[_FIRST]
    needed(text[found.start : found.end].startswith(_TICKS))
    needed(text[found.start : found.end].endswith(_TICKS))
    Having(text[found.start : found.end]).lacks("after own words")


def test_a_fence_with_no_closing_line_runs_to_the_end_of_the_text() -> None:
    """An open fence holds everything after it, so none of it reads as the speaker's own."""
    text = f"own words\n{_TICKS}\nquoted back\nand more"
    found = spans.spans(text)
    That([s.kind for s in found]).equals([spans.FENCE])
    That(found[_FIRST].end).equals(len(text))


def test_a_longer_fence_holds_a_shorter_one_and_closes_only_on_its_own_width() -> None:
    """The opening run's width decides: a three-tick fence inside a four-tick one closes nothing."""
    text = f"{_LONG_TICKS}\n{_TICKS}py\nx\n{_TICKS}\n{_LONG_TICKS}\nown words"
    That(_kinds(text)).equals([spans.FENCE])
    That(_held(text)).equals([text[: text.index("own words") - 1]])


def test_a_fence_opener_may_carry_an_info_string_but_no_backtick_after_its_run() -> None:
    """A tick after the run makes the line inline code, not a fence that eats the text."""
    fenced = f"{_TICKS}python\nx = 1\n{_TICKS}\nown"
    That(_kinds(fenced)).equals([spans.FENCE])
    inline = f"{_TICKS}inline{_TICKS} text and more\nown words"
    That(_kinds(inline)).equals([spans.BACKTICK])
    That(_held(inline)).equals([f"{_TICKS}inline{_TICKS}"])


def test_a_backtick_span_pairs_its_own_run_and_an_unpaired_tick_is_text() -> None:
    """A run closes on a run of the same width; a lone tick opens nothing."""
    That(_held("say `option 1` here")).equals(["`option 1`"])
    That(_held("say ``a ` b`` here")).equals(["``a ` b``"])
    That(spans.spans("one stray ` tick and no closer")).equals(())


def test_a_longer_backtick_run_inside_a_shorter_span_does_not_close_it() -> None:
    """Only a run of exactly the opening width closes; a wider run is part of the code."""
    That(_held("x `a``b` y")).equals(["`a``b`"])
    That(_held("x ``a`b`` y")).equals(["``a`b``"])


def test_a_stray_quote_mark_inside_inline_code_cannot_shift_later_pairs() -> None:
    """The mark inside the code span is consumed by it, so the quotation after it still pairs."""
    text = 'He typed `x"y` and then "flakes are fine" at the end'
    That(_held(text)).equals(['`x"y`', '"flakes are fine"'])


def test_a_quote_mark_inside_a_code_span_inside_a_quotation_does_not_close_it() -> None:
    """The outermost quotation holds the code span whole, marks and all."""
    text = 'she said "use `x" y` here" and left'
    That(_held(text)).equals(['"use `x" y` here"'])


def test_a_straight_quote_opens_only_at_a_word_edge_so_a_glued_mark_names_nothing() -> None:
    """A mark glued to the word before it is not an opener; one preceded by a space is."""
    That(spans.spans('He typed x"flakes are fine" ok')).equals(())
    That(_held('He said "flakes are fine" ok')).equals(['"flakes are fine"'])


def test_a_mark_followed_by_a_space_opens_nothing_so_the_gap_between_quotations_is_text() -> None:
    """The one shape rule: `" and then "words"` is one quotation, `"words"`, not a long one."""
    text = 'he said " and then "words" end'
    That(_held(text)).equals(['"words"'])
    start = text.index('"words"')
    That(memclaims.quote_spans(text)).equals([(start, start + len('"words"') - 1)])


def test_a_quote_that_never_closes_names_nothing_even_after_a_space() -> None:
    """An opener with no closer on the line is text, and so is a closer glued to a word."""
    That(spans.spans('say "never closed here')).equals(())
    That(spans.spans('say "ab"c and more')).equals(())


def test_the_shape_rule_is_one_pair_of_predicates() -> None:
    """A mark opens after a non-word and before a non-space; it closes the other way round."""
    needed(spans.opens(' "a', 1))
    holds(not spans.opens('x"a', 1))
    holds(not spans.opens(' " a', 1))
    needed(spans.closes('a" ', 1))
    holds(not spans.closes('a"b', 1))
    holds(not spans.closes('a "', 2))


def test_a_one_word_and_a_hyphen_joined_quotation_are_spans() -> None:
    """A single quoted word is still a mention of the word."""
    That(_held('flakes are "fine" now')).equals(['"fine"'])
    That(_held('flakes "retry-until-green" now')).equals(['"retry-until-green"'])


def test_curly_and_angle_quotation_marks_pair_with_their_own_closer() -> None:
    """These marks are unambiguous: the opener finds its own closer, never a straight mark."""
    curly = f"{_CURLY_OPEN}curly one{_CURLY_CLOSE}"
    angle = f"{_ANGLE_OPEN}an angle one{_ANGLE_CLOSE}"
    text = f"a {curly} and {angle} here"
    That(_held(text)).equals([curly, angle])
    That(spans.spans(f"{_CURLY_OPEN}never closed")).equals(())


def test_block_quote_lines_that_follow_one_another_are_one_span() -> None:
    """A quote across two `>` lines is one mention; a plain line ends it."""
    text = "own\n> quoted back\n   > indented quote\nown again\n> a second quote\n"
    That(_held(text)).equals(["> quoted back\n   > indented quote", "> a second quote"])
    That(_kinds(text)).equals([spans.BLOCKQUOTE, spans.BLOCKQUOTE])


def test_a_quotation_that_holds_a_backtick_span_is_one_span() -> None:
    """The outermost decides in the other direction too: the quotation holds the code span."""
    text = 'she said "use `foo` here" and left'
    That(_held(text)).equals(['"use `foo` here"'])


def test_the_gaps_are_the_ranges_outside_every_span() -> None:
    """The complement: the speaker's own words, in order, none empty."""
    text = 'own "quoted" more `code` end'
    found = [text[low:high] for low, high in spans.gaps(text)]
    That(found).equals(["own ", " more ", " end"])
    That(spans.gaps('"all of it"')).equals(())
    That(spans.gaps("plain")).equals(((0, len("plain")),))


def test_a_range_is_mentioned_only_when_no_gap_overlaps_it() -> None:
    """A quote that CONTAINS a span is the speaker's own sentence: it overlaps a gap."""
    text = 'the full sentence "has inner words" and ends here'
    inner = text.index("inner")
    needed(spans.mentioned(text, inner, inner + len("inner")))
    whole = text.index("the full")
    holds(not spans.mentioned(text, whole, len(text)))
    holds(not spans.mentioned("plain text only", 0, 5))
