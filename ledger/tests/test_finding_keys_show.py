# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `mikemol.ledger.finding_keys_show` — written FRESH: substrate's copy had no suite.

⚑ EVERY EXIT CODE IS A CONTRACT a filer's script branches on (free 0, taken 1, usage 2), so each
is asserted with the output that justifies it, and each refusal is a code rather than a traceback.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from mikemol.expect import Having, That

from mikemol.ledger import finding_keys_show

if TYPE_CHECKING:
    from pathlib import Path

_KEYS = ("gate-F1-first-finding", "gate-F1-second-finding", "gate-F2-only-one", "gate-O12")
_TAKEN = finding_keys_show.EXIT_TAKEN
_USAGE = finding_keys_show.EXIT_USAGE


@pytest.fixture()
def ledger(tmp_path: Path) -> Path:
    """Write a ledger-shaped roster holding exactly `_KEYS`.

    Returns:
        its path.

    """
    lines = ["WITNESSES = {", *(f'    "{k}": lambda: _standing("x"),' for k in _KEYS), "}"]
    path = tmp_path / "findings.py"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_the_census_names_the_collided_ordinal(
    ledger: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """With no ordinal, the census prints the collision and exits 0."""
    That(finding_keys_show.main(["--ledger", str(ledger)])).equals(0)
    out = capsys.readouterr().out
    Having(out).contains("1 collided ordinal(s)")
    Having(out).contains("gate-F1")


def test_a_free_ordinal_exits_zero(ledger: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """An ordinal nobody holds is FREE, exit 0 — safe to file."""
    That(finding_keys_show.main(["--ledger", str(ledger), "gate-F3"])).equals(0)
    That(capsys.readouterr().out).equals("gate-F3: FREE\n")


def test_a_taken_ordinal_exits_one_naming_its_holders(
    ledger: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A held ordinal is TAKEN, exit 1, listing every slug filed under it."""
    That(finding_keys_show.main(["--ledger", str(ledger), "gate-F1"])).equals(_TAKEN)
    out = capsys.readouterr().out
    Having(out).contains("TAKEN by 2 finding(s)")
    Having(out).contains("first-finding")
    Having(out).contains("second-finding")


def test_an_unslugged_holder_is_still_a_holder(
    ledger: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`gate-O12`, held by an unslugged key, is TAKEN — never reported FREE."""
    That(finding_keys_show.main(["--ledger", str(ledger), "gate-O12"])).equals(_TAKEN)
    Having(capsys.readouterr().out).contains("(no slug)")


def test_the_ledger_is_required_and_never_derived(capsys: pytest.CaptureFixture[str]) -> None:
    """No `--ledger`, or a dangling one, refuses with exit 2 and says why."""
    That(finding_keys_show.main(["gate-F1"])).equals(_USAGE)
    Having(capsys.readouterr().err).contains("--ledger PATH is required")
    That(finding_keys_show.main(["--ledger"])).equals(_USAGE)


def test_a_ledger_that_is_not_a_file_refuses(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A missing ledger refuses with exit 2 rather than tracing back."""
    That(finding_keys_show.main(["--ledger", str(tmp_path / "absent.py")])).equals(_USAGE)
    Having(capsys.readouterr().err).contains("is not a file")


def test_a_malformed_or_extra_ordinal_refuses(
    ledger: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A malformed ordinal, and two ordinals at once, each refuse with exit 2."""
    That(finding_keys_show.main(["--ledger", str(ledger), "gate-f1"])).equals(_USAGE)
    Having(capsys.readouterr().err).contains("is not <family>-<letter><n>")
    That(finding_keys_show.main(["--ledger", str(ledger), "gate-F1", "gate-F2"])).equals(_USAGE)


def test_help_prints_usage_and_exits_zero(capsys: pytest.CaptureFixture[str]) -> None:
    """`--help` prints the usage, which says no next number is offered."""
    That(finding_keys_show.main(["--help"])).equals(0)
    Having(capsys.readouterr().out).contains("NO NEXT NUMBER IS OFFERED")
