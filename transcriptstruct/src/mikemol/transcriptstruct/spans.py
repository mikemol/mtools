# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The spans of a record's text that are not the speaker's own sentence (W4031, of W2961).

A quote that stands inside a code fence, an inline code span, a block-quote or a pair of quotation
marks is a MENTION of someone's words, not the speaker's own: the operator's quote-back of the
host's option, set in backticks, is the case that passed as the operator's words. This module finds
those spans and nothing else. It reads no transcript and decides nothing; the verifier asks where a
quote stands.

CONSUMED BY: W4032 (`--verify --quote` asks `mentioned`), W4033 (the quotation-mark repeat rule),
W4034 (origin tracing) and W4035 (`commitments._MENTION` moves onto `spans`).

⚑ THE OUTERMOST SPAN DECIDES. A fence that holds a quotation holds ONE span, and the marks inside
it never reopen the text: a stray quote mark inside inline code cannot shift the pairs after it,
and a quotation mark inside a code span inside a quotation does not close the quotation.

⚑ A STRAIGHT QUOTE MARK'S SHAPE IS `opens` AND `closes`, THE ONE RULE (W1551): a mark opens when no
letter or digit stands before it and no space after it, and closes when no space stands before it
and no letter or digit after it. `memclaims.quote_spans` pairs its marks with these two, so a mark
glued to a word, or loose in the gap between two quotations, opens nothing in either place. Curly
and angle quotes are unambiguous and pair with their own closer; a nested one closes at the first
closer.

⚑ A FENCE IS A LINE OF THREE OR MORE BACKTICKS WITH NO BACKTICK AFTER THEM, and it closes on a line
of at least as many backticks and nothing else, so a longer fence holds a shorter one. A fence with
no closing line runs to the end of the text. A run of backticks that closes on its own line is
inline code. Block-quote lines that follow one another are ONE span.

⚑ AN UNPAIRED MARK IS NOT A SPAN. A backtick run with no matching run on its line, and a quote mark
with no closer, are text.
"""

from dataclasses import dataclass

FENCE = "fence"
BACKTICK = "backtick"
BLOCKQUOTE = "blockquote"
QUOTATION = "quotation"

_TICK = "`"
_FENCE_MIN = 3
_QUOTE_MARK = ">"
_STRAIGHT = '"'
_PAIRS = {"“": "”", "«": "»"}
_BLANK = " "
_EOL = "\r\n"


@dataclass(frozen=True, slots=True)
class Span:
    """One outermost span: its kind and the half-open range of the text it covers."""

    kind: str
    start: int
    end: int


def _beside(text: str, at: int) -> tuple[str, str]:
    # The character before and after the one at `at`; a blank stands past either end.
    before = text[at - 1] if at else _BLANK
    after = text[at + 1] if at + 1 < len(text) else _BLANK
    return before, after


def opens(text: str, at: int) -> bool:
    """Say whether the straight mark at `at` can open a quotation.

    Returns:
        True when no letter or digit stands before the mark and no space stands after it.

    """
    before, after = _beside(text, at)
    return not before.isalnum() and not after.isspace()


def closes(text: str, at: int) -> bool:
    """Say whether the straight mark at `at` can close a quotation.

    Returns:
        True when no space stands before the mark and no letter or digit stands after it.

    """
    before, after = _beside(text, at)
    return not before.isspace() and not after.isalnum()


def _run(line: str, at: int) -> int:
    # How many backticks stand in a row from `at`.
    width = 0
    while at + width < len(line) and line[at + width] == _TICK:
        width += 1
    return width


def _backtick_end(line: str, at: int) -> int:
    # The end of the inline code span that opens at `at`: the next run of exactly as many ticks.
    # `at` itself when nothing closes it.
    width = _run(line, at)
    scan = at + width
    while scan < len(line):
        if line[scan] != _TICK:
            scan += 1
            continue
        here = _run(line, scan)
        if here == width:
            return scan + here
        scan += here
    return at


def _quote_end(line: str, at: int) -> int:
    # The end of the quotation that opens at `at`, or `at` itself when the mark opens nothing.
    # A code span inside the quotation is stepped over whole, so a mark inside it closes nothing.
    char = line[at]
    shut = _STRAIGHT if char == _STRAIGHT else _PAIRS.get(char, "")
    if not shut or (char == _STRAIGHT and not opens(line, at)):
        return at
    scan = at + 1
    while scan < len(line):
        if line[scan] == _TICK:
            scan = max(_backtick_end(line, scan), scan + _run(line, scan))
            continue
        if line[scan] == shut and (shut != _STRAIGHT or closes(line, scan)):
            return scan + 1
        scan += 1
    return at


def _line_spans(line: str, base: int) -> list[Span]:
    found: list[Span] = []
    at = 0
    while at < len(line):
        tick = line[at] == _TICK
        end = _backtick_end(line, at) if tick else _quote_end(line, at)
        if end == at:
            at += _run(line, at) if tick else 1
            continue
        found.append(Span(BACKTICK if tick else QUOTATION, base + at, base + end))
        at = end
    return found


def _fence_width(line: str) -> int:
    # The width of the fence this line opens, or 0 when it opens none.
    body = line.lstrip()
    width = _run(body, 0)
    return width if width >= _FENCE_MIN and _TICK not in body[width:] else 0


def _fence_closes(line: str, width: int) -> bool:
    # A closing fence is a line of at least `width` backticks and nothing else.
    body = line.strip()
    return len(body) >= width and body == _TICK * len(body)


def spans(text: str) -> tuple[Span, ...]:
    """Find the outermost spans of a text, in order.

    Returns:
        every fence, inline code span, block-quote and quotation, none inside another.

    """
    found: list[Span] = []
    width = 0
    opened = 0
    quoting = False
    offset = 0
    for line in text.splitlines(keepends=True):
        lead = len(line) - len(line.lstrip())
        end = offset + len(line.rstrip(_EOL))
        if width:
            if _fence_closes(line, width):
                found.append(Span(FENCE, opened, end))
                width = 0
        elif _fence_width(line):
            width = _fence_width(line)
            opened = offset + lead
        elif line[lead : lead + 1] == _QUOTE_MARK:
            start = found.pop().start if quoting else offset + lead
            found.append(Span(BLOCKQUOTE, start, end))
            quoting = True
            offset += len(line)
            continue
        else:
            found.extend(_line_spans(line, offset))
        quoting = False
        offset += len(line)
    if width:
        found.append(Span(FENCE, opened, len(text)))
    return tuple(found)


def gaps(text: str) -> tuple[tuple[int, int], ...]:
    """Find the ranges of a text that stand outside every span: the speaker's own words.

    Returns:
        the half-open (start, end) ranges between the spans, in order, none empty.

    """
    found: list[tuple[int, int]] = []
    at = 0
    for span in spans(text):
        if span.start > at:
            found.append((at, span.start))
        at = span.end
    if at < len(text):
        found.append((at, len(text)))
    return tuple(found)


def mentioned(text: str, start: int, end: int) -> bool:
    """Say whether a range of the text stands wholly inside spans, none of it the speaker's own.

    Returns:
        True when no gap overlaps the range [start, end); a sentence that holds a quotation also
        holds words of its own, so it is not mentioned.

    """
    return not any(low < end and start < high for low, high in gaps(text))
