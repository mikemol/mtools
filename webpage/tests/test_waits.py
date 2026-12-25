# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The codemod leaves no wait_for_function call with a wall-clock bound (nemik:W706, W1684)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from mikemol.expect import Having, That

from mikemol.webpage import waits

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

BOUNDED = "page.wait_for_function(READY, timeout=60000)\n"
BARE = "page.wait_for_function(READY)\n"
MULTILINE = "page.wait_for_function(\n    '() => ready',\n    arg=1,\n)\n"
OTHER = "page.wait_for_selector('#x', timeout=500)\nx = {'timeout': 5}\n"


def test_a_timeout_value_becomes_zero() -> None:
    """The bound is replaced in place."""
    That(waits.rewrite(BOUNDED)).equals("page.wait_for_function(READY, timeout=0)\n")


def test_a_call_without_one_gains_it() -> None:
    """A bare call gets timeout=0 after its last argument."""
    That(waits.rewrite(BARE)).equals("page.wait_for_function(READY, timeout=0)\n")


def test_a_multiline_call_keeps_its_arguments() -> None:
    """A call split over lines gains timeout=0 after the trailing comma."""
    out = waits.rewrite(MULTILINE)
    Having(out).contains("arg=1,")
    Having(out).contains("timeout=0,")
    That(out.count("wait_for_function")).equals(1)


def test_nothing_else_is_touched() -> None:
    """Other calls and a plain dict with a timeout key stay as written."""
    That(waits.rewrite(OTHER)).equals(OTHER)


def test_a_second_run_changes_nothing() -> None:
    """The rewrite is idempotent over every shape."""
    source = BOUNDED + BARE + MULTILINE + OTHER
    once = waits.rewrite(source)
    That(waits.rewrite(once)).equals(once)


def test_a_dry_run_prints_the_diff_and_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Without --write the file is as it was, the diff is printed and the count says would."""
    target = tmp_path / "test_x.py"
    target.write_text(BOUNDED, encoding="utf-8")
    That(waits.main([str(target)])).equals(0)
    out = capsys.readouterr().out
    Having(out).contains("-page.wait_for_function(READY, timeout=60000)")
    Having(out).contains("+page.wait_for_function(READY, timeout=0)")
    Having(out).contains("1 file(s) would change")
    That(target.read_text(encoding="utf-8")).equals(BOUNDED)


def test_write_rewrites_the_file_and_a_clean_file_is_not_counted(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """--write applies the rewrite; a file with nothing to change adds nothing to the count."""
    target = tmp_path / "test_x.py"
    clean = tmp_path / "test_y.py"
    target.write_text(BOUNDED, encoding="utf-8")
    clean.write_text(OTHER, encoding="utf-8")
    That(waits.main(["--write", str(target), str(clean)])).equals(0)
    Having(capsys.readouterr().out).contains("1 file(s) rewritten")
    That(target.read_text(encoding="utf-8")).equals("page.wait_for_function(READY, timeout=0)\n")
    That(clean.read_text(encoding="utf-8")).equals(OTHER)
