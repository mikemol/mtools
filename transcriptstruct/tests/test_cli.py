# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for stage 6: the CLI refuses what it does not know and prints its denominators.

Every fixture is SYNTHETIC and written into pytest's tmp_path. Real transcript excerpts are held
by substrate's operator and do not enter this tree.
"""

from __future__ import annotations

import io
import json
from typing import TYPE_CHECKING, cast

import pytest
from mikemol.expect import That

from mikemol.transcriptstruct.cli import main

if TYPE_CHECKING:
    from pathlib import Path

_USAGE_ERROR = 2


def _user(content: str) -> str:
    """Build a synthetic user line.

    Returns:
        the JSONL line.

    """
    message: dict[str, object] = {"role": "user", "content": content}
    envelope: dict[str, object] = {"type": "user", "message": message}
    return json.dumps(envelope)


def _transcript(tmp_path: Path) -> Path:
    """Write a three-line synthetic transcript: human prose, a reminder, a torn line.

    Returns:
        its path.

    """
    lines = [
        _user("please drain the tier"),
        _user("<system-reminder>drain</system-reminder>"),
        "{torn",
    ]
    path = tmp_path / "t.jsonl"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def _object(line: str) -> dict[str, object]:
    """Parse one printed JSON line as an object.

    Returns:
        the object.

    """
    return cast("dict[str, object]", json.loads(line))


def _run(*argv: str) -> list[str]:
    """Run the CLI and capture what it prints.

    Returns:
        the output lines.

    """
    out = io.StringIO()
    That(main(list(argv), out=out)).equals(0)
    return out.getvalue().splitlines()


def test_an_unknown_flag_is_refused_not_ignored(tmp_path: Path) -> None:
    """A flag the CLI does not know exits 2; it is not silently dropped from the query.

    ⚑ substrate's `_arg` ignored unknown flags, so a mistyped `--timestamps` ran the default
    query and its answer read as the answer to the question actually asked.
    """
    with pytest.raises(SystemExit) as refused:
        main([str(_transcript(tmp_path)), "--timestamps"], out=io.StringIO())
    That(refused.value.code).equals(_USAGE_ERROR)


def test_the_bare_invocation_is_the_stats_read(tmp_path: Path) -> None:
    """With no mode, the CLI prints one JSON line of population counts, never a dump."""
    (line,) = _run(str(_transcript(tmp_path)))
    counts = _object(line)
    That((counts["total"], counts["malformed"])).equals((3, 1))


def test_human_search_prints_hits_and_the_denominator_line(tmp_path: Path) -> None:
    """`--human` finds the operator's words, not the reminder, and ends with its n-of-m line."""
    *hits, footer = _run(str(_transcript(tmp_path)), "--human", "drain")
    That([_object(hit)["line"] for hit in hits]).equals([1])
    That(footer).equals("# 1 hit(s) in 2 searched of 3 record(s), 1 malformed")


def test_extract_prints_null_for_a_missing_line(tmp_path: Path) -> None:
    """`--extract` prints every requested line, with null blocks where no record exists."""
    printed = [_object(line) for line in _run(str(_transcript(tmp_path)), "--extract", "1", "9")]
    That([(entry["line"], entry["blocks"] is None) for entry in printed]).equals(
        [(1, False), (9, True)]
    )


def _tool(command: str) -> str:
    """Build a synthetic assistant line holding one Bash tool_use block.

    Returns:
        the JSONL line.

    """
    block: dict[str, object] = {"type": "tool_use", "id": "t", "name": "Bash"}
    block["input"] = {"command": command}
    message: dict[str, object] = {"role": "assistant", "content": [block]}
    envelope: dict[str, object] = {"type": "assistant", "message": message}
    return json.dumps(envelope)


def test_since_last_starts_after_the_last_matching_tool_use(tmp_path: Path) -> None:
    """W2161: two closes, a typed 'about' time between and one after: only the later is a hit."""
    lines = [
        _tool("writer --tick-close github-42 first"),
        _tool("note about 21:10Z"),
        _tool("writer --tick-close github-42 second"),
        _tool("note about 22:58Z"),
        _user("a mention of --tick-close github-42 that is prose, not a call"),
    ]
    path = tmp_path / "close.jsonl"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    grep = ("--grep", "about [0-9]{2}:[0-9]", "--kinds", "tool_use")
    *every, _ = _run(str(path), *grep)
    That([_object(hit)["line"] for hit in every]).equals([2, 4])
    *since, _ = _run(str(path), "--since-last", "--tick-close github-42", *grep)
    That([_object(hit)["line"] for hit in since]).equals([4])
    *none, _ = _run(str(path), "--since-last", "no such close", *grep)
    That([_object(hit)["line"] for hit in none]).equals([2, 4])


def test_since_last_nth_skips_the_probes_own_record_that_matches_its_regex(tmp_path: Path) -> None:
    """W2176: the probe carries its own regex, so the last match is itself; --nth 2 starts earlier.

    ⚑ THE PROBE IS A RECORD IN THE TRANSCRIPT (github-42, 2026-10-30): a tick-open hook searches
    for 'tick-open' in a transcript whose last tool_use is the invoking command, which contains it.
    """
    lines = [
        _tool("writer --tick-open previous"),
        _tool("note about 21:10Z"),
        _tool("writer --tick-open current"),
        _tool("note about 22:58Z"),
        _tool("mikemol-transcriptstruct --since-last tick-open"),
    ]
    path = tmp_path / "open.jsonl"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    grep = ("--grep", "about [0-9]{2}:[0-9]", "--kinds", "tool_use")
    *last, _ = _run(str(path), "--since-last", "tick-open", *grep)
    That([_object(hit)["line"] for hit in last]).equals([])
    *second, _ = _run(str(path), "--since-last", "tick-open", "--nth", "2", *grep)
    That([_object(hit)["line"] for hit in second]).equals([4])
    *third, _ = _run(str(path), "--since-last", "tick-open", "--nth", "3", *grep)
    That([_object(hit)["line"] for hit in third]).equals([2, 4])
    *beyond, _ = _run(str(path), "--since-last", "tick-open", "--nth", "9", *grep)
    That([_object(hit)["line"] for hit in beyond]).equals([2, 4])


def test_raw_prints_whole_records_of_a_type(tmp_path: Path) -> None:
    """`--raw user` prints each user record whole, then the denominator line."""
    *hits, footer = _run(str(_transcript(tmp_path)), "--raw", "user")
    That([_object(hit)["kind"] for hit in hits]).equals(["user", "user"])
    That(footer).equals("# 2 hit(s) in 2 searched of 3 record(s), 1 malformed")
