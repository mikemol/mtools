# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `bb_log`: chunks fold into one log, and a log not read is never an empty one."""

from __future__ import annotations

import io

from mikemol.expect import Having, That, holds, needed

from mikemol.buildtel import bb_log, bb_records

INVOCATION = "17ce7707-ce45-42af-9b37-923da143a152"
URL = f"http://buildbuddy-web.buildbuddy.svc.cluster.local:8080/invocation/{INVOCATION}"
THREE_LINES = "alpha\nbeta\ngamma\n"
TAIL_TWO = 2
BAD_COMMAND_LINES: tuple[tuple[str, ...], ...] = (
    (),
    ("--all",),
    (INVOCATION, "--tail"),
    (INVOCATION, "--tail", "x"),
    (INVOCATION, "x"),
)


def _pages(*chunks: str) -> bb_log.Fetch:
    """Build a fetch that serves `chunks` in order, then empty chunks.

    Returns:
        a fetch whose chunk ids are the index of the next chunk.

    """

    def fetch(invoked: str, chunk_id: str) -> tuple[str, str]:
        del invoked
        index = int(chunk_id or "0")
        if index >= len(chunks):
            return "", str(index)
        return chunks[index], str(index + 1)

    return fetch


def _refusing(invoked: str, chunk_id: str) -> tuple[str, str]:
    """Fail as an unknown invocation does.

    Raises:
        OSError: always, as the service's non-200 answer does.

    """
    del invoked, chunk_id
    msg = "HTTP 500: no such invocation"
    raise OSError(msg)


def _stuck(invoked: str, chunk_id: str) -> tuple[str, str]:
    """Answer a chunk whose next id never advances.

    Returns:
        one line and the id it was asked for.

    """
    del invoked
    return "again\n", chunk_id


def test_the_id_is_taken_from_a_url_or_given_bare() -> None:
    """The URL bazel prints and the bare id name the same invocation."""
    That(bb_log.invocation_id(URL)).equals(INVOCATION)
    That(bb_log.invocation_id(INVOCATION)).equals(INVOCATION)


def test_chunks_are_followed_in_order_until_one_is_empty() -> None:
    """Every chunk is read and joined, and the empty one ends it."""
    whole = bb_log.collect(INVOCATION, _pages("one\n", "two\n", "three\n"))
    That(whole).equals("one\ntwo\nthree\n")


def test_a_next_id_that_does_not_advance_ends_the_read() -> None:
    """A service that repeats its id cannot hold the reader: one chunk, then stop."""
    That(bb_log.collect(INVOCATION, _stuck)).equals("again\n")


def test_the_last_lines_are_kept_in_order() -> None:
    """Tail keeps the end of the log, a zero or negative count keeps nothing."""
    That(bb_log.last_lines(THREE_LINES, TAIL_TWO)).equals("beta\ngamma\n")
    holds(not bb_log.last_lines(THREE_LINES, 0))
    holds(not bb_log.last_lines("", TAIL_TWO))


def test_the_default_prints_the_tail_and_all_prints_everything() -> None:
    """No flag prints the last DEFAULT_TAIL lines; --all every line; --tail N the last N."""
    many = "".join(f"line {number}\n" for number in range(bb_log.DEFAULT_TAIL + 5))
    out, err = io.StringIO(), io.StringIO()
    That(bb_log.main([INVOCATION], _pages(many), out, err)).equals(0)
    That(len(out.getvalue().splitlines())).equals(bb_log.DEFAULT_TAIL)
    needed(out.getvalue().endswith(f"line {bb_log.DEFAULT_TAIL + 4}\n"))
    everything = io.StringIO()
    That(bb_log.main([INVOCATION, "--all"], _pages(many), everything, err)).equals(0)
    That(everything.getvalue()).equals(many)
    last = io.StringIO()
    That(bb_log.main([URL, "--tail", "2"], _pages(many), last, err)).equals(0)
    That(len(last.getvalue().splitlines())).equals(TAIL_TWO)


FAILED_RUN = (
    "INFO: Analyzed target\n"
    "[1 / 9] progress noise\n"
    "==================== Test output for //hooks:suite:\n"
    "hooks/tests/test_x.py:11: resolves out of the runfiles tree\n"
    f"{'=' * 80}\n"
    "[2 / 9] more progress noise\n"
    "ERROR: build failed in //hooks:suite\n"
    "//hooks:suite                                      FAILED in 1.1s\n"
    "INFO: Build completed\n"
)


def test_failures_pick_the_test_output_block_and_the_failed_lines_only() -> None:
    """The framed block, the ERROR line and the FAILED target stay; progress lines do not."""
    picked = bb_log.failures(FAILED_RUN)
    Having(picked).contains("resolves out of the runfiles tree")
    Having(picked).contains("ERROR: build failed")
    Having(picked).contains("FAILED in 1.1s")
    Having(picked).lacks("progress noise")
    Having(picked).lacks("Analyzed target")


def test_a_passing_log_has_no_failures_and_the_flag_prints_only_them() -> None:
    """A log with nothing failed yields nothing; --failures prints just the picked lines."""
    holds(not bb_log.failures("INFO: all good\n[1 / 1] done\n"))
    out, err = io.StringIO(), io.StringIO()
    That(bb_log.main([INVOCATION, "--failures"], _pages(FAILED_RUN), out, err)).equals(0)
    That(out.getvalue()).equals(bb_log.failures(FAILED_RUN))


def test_a_log_that_could_not_be_read_is_exit_three_and_never_empty() -> None:
    """An unknown invocation or a dead service exits 3 on stderr with nothing on stdout."""
    out, err = io.StringIO(), io.StringIO()
    code = bb_log.main([INVOCATION], _refusing, out, err)
    That(code).equals(bb_records.EXIT_UNREACHABLE)
    holds(not out.getvalue())
    Having(err.getvalue()).contains("could not be read")


def test_a_log_read_with_no_lines_says_so_and_exits_zero() -> None:
    """Reading nothing successfully is stated, so it cannot be mistaken for the failure above."""
    out, err = io.StringIO(), io.StringIO()
    That(bb_log.main([INVOCATION], _pages(), out, err)).equals(0)
    holds(not out.getvalue())
    Having(err.getvalue()).contains("holds no lines")


def test_anything_but_an_id_with_one_known_flag_is_a_usage_error() -> None:
    """No id, a flag first, a bad count and extra words all exit 2 and name the usage."""
    for argv in BAD_COMMAND_LINES:
        out, err = io.StringIO(), io.StringIO()
        That(bb_log.main(list(argv), _pages("x\n"), out, err)).equals(bb_records.EXIT_USAGE)
        Having(err.getvalue()).contains("usage: mikemol-buildlog")


def test_a_trailing_slash_after_the_id_in_a_url_is_dropped() -> None:
    """The id is the text after `invocation/` without the slash a pasted URL may end in."""
    That(bb_log.invocation_id(f"{URL}/")).equals(INVOCATION)


def test_a_repeating_next_id_is_read_once_more_and_then_stops() -> None:
    """An id that advanced once and then repeats ends the read at its second sight."""

    def repeating(invoked: str, chunk_id: str) -> tuple[str, str]:
        del invoked, chunk_id
        return "again\n", "same"

    That(bb_log.collect(INVOCATION, repeating)).equals("again\nagain\n")


def test_each_picked_failure_line_ends_its_own_line() -> None:
    """Two failure lines come back as two lines, not run together."""
    That(bb_log.failures("ERROR: a\nFAILED: b\n")).equals("ERROR: a\nFAILED: b\n")


def test_a_url_with_no_id_after_it_is_a_usage_error() -> None:
    """`invocation/` with nothing after it names no invocation, so nothing is fetched."""
    out, err = io.StringIO(), io.StringIO()
    That(bb_log.main(["invocation/"], _pages("x\n"), out, err)).equals(bb_records.EXIT_USAGE)
    holds(not out.getvalue())


def test_a_count_after_a_flag_that_is_not_tail_is_a_usage_error() -> None:
    """Only `--tail` takes a count: any other word with a number after it is refused."""
    out, err = io.StringIO(), io.StringIO()
    code = bb_log.main([INVOCATION, "--bogus", "5"], _pages("x\n"), out, err)
    That(code).equals(bb_records.EXIT_USAGE)
