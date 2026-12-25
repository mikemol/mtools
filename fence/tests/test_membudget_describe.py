# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `mikemol-membudget describe`: the defaults and the verb roster as parseable rows.

W964. ⚑ THE ROWS ARE COMPARED TO THE CODE'S OWN CONSTANTS AND DISPATCH TABLE, not to copies of
them: a describe that printed a retyped roster would pass a test that retyped it too.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from mikemol.expect import Having, That

from mikemol.fence import membudget_cli

if TYPE_CHECKING:
    from collections.abc import Sequence

    import pytest


def _rows(capsys: pytest.CaptureFixture[str]) -> list[str]:
    That(membudget_cli.main(["describe"])).equals(0)
    return capsys.readouterr().out.splitlines()


def test_describe_prints_the_defaults_and_every_verb(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The control: the two numbers are the code's, and each dispatch verb has a row."""
    # ⚑ A CEILING THAT DIFFERS FROM THE RETYPED ONE: with the real 384 a describe that printed the
    # literal "max_mb 384" passes this test too, and `describe-ceiling-retyped` survives (W2340).
    monkeypatch.setattr(membudget_cli, "CEILING_MB", membudget_cli.CEILING_MB + 1)
    monkeypatch.setattr(membudget_cli, "DEFAULT_MB", membudget_cli.DEFAULT_MB + 1)
    rows = _rows(capsys)
    Having(rows).contains(f"default_mb {membudget_cli.DEFAULT_MB}")
    Having(rows).contains(f"max_mb {membudget_cli.CEILING_MB}")
    That([r for r in rows if r.startswith("verb ")]).equals(
        [f"verb {v}" for v in membudget_cli.VERBS]
    )


def test_describe_lists_itself(capsys: pytest.CaptureFixture[str]) -> None:
    """A caller can see that the client answers describe."""
    Having(_rows(capsys)).contains("verb describe")


def _extra(_args: Sequence[str], _ctx: membudget_cli.Context) -> int:
    return 0


def test_a_verb_added_to_the_table_appears_without_editing_describe(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The roster is derived from the dispatch table, not copied."""
    monkeypatch.setitem(membudget_cli.VERBS, "zzz-new", _extra)
    Having(_rows(capsys)).contains("verb zzz-new")


def test_every_row_is_a_name_and_one_value(capsys: pytest.CaptureFixture[str]) -> None:
    """Parseable by splitting on whitespace: two fields, the number rows numeric."""
    for row in _rows(capsys):
        name, value = row.split(" ")
        Having({"default_mb", "max_mb", "verb"}).contains(name)
        That(value.isdigit()).equals(name != "verb")
