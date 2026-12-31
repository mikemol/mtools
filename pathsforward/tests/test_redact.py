# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for W185's redaction: a literal leaves one waypoint's text, and a scan confirms it."""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

import pytest
from mikemol.expect import Having, That, holds

from mikemol.pathsforward import cli, redact
from mikemol.pathsforward.ops import RefusedError

if TYPE_CHECKING:
    from pathlib import Path

Rec = dict[str, object]

# A documentation-range address (RFC 5737), standing in for the literal a caller must remove.
_LITERAL = "192.0.2.17"
_TWICE = 2


def _wp(sym: str = "W1") -> Rec:
    """Build a waypoint whose evidence and next step each hold the literal once.

    Returns:
        the waypoint.

    """
    return {
        "symbol": sym,
        "title": f"t{sym}",
        "status": "ready",
        "blocked_on": [],
        "blocked_kind": None,
        "next_bounded_step": f"scrape {_LITERAL}:9428",
        "evidence": f"2026-09-27: applied, endpoint {_LITERAL}",
        "ticks_blocked": 0,
    }


def _file(tmp_path: Path) -> Path:
    """Write a state with W1 live, W2 clean, W3 in residue.

    Returns:
        the state path.

    """
    doc: Rec = {
        "counter": 3,
        "project_root": str(tmp_path),
        "waypoints": [_wp("W1"), {**_wp("W2"), "next_bounded_step": "s", "evidence": ""}],
        "residue": [{"symbol": "W3", "reason": "why"}],
    }
    path = tmp_path / ".claude" / "paths-forward.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def _run(path: Path, *args: str) -> int:
    """Run the CLI on a state copy.

    Returns:
        the exit code.

    """
    return cli.main(["--state", str(path), *args])


# --- the pure operation ---


def test_redact_replaces_every_occurrence_across_the_free_text_fields() -> None:
    """Both occurrences leave, one in evidence and one in the next step, and the count says two."""
    w = _wp()
    That(redact.redact(w, _LITERAL, "the Service")).equals(_TWICE)
    Having(json.dumps(w)).lacks(_LITERAL)
    Having(str(w["evidence"])).contains("the Service")


def test_a_pattern_that_matches_nothing_is_refused_and_changes_nothing() -> None:
    """A typo is a refusal, not a silent no-op.

    ⚑ THE CONTROL: the record is byte-identical after.
    """
    w = _wp()
    before = json.dumps(w)
    with pytest.raises(RefusedError, match="matches nothing"):
        redact.redact(w, "192.0.2.99", "x")
    That(json.dumps(w)).equals(before)


def test_a_replacement_holding_the_pattern_is_refused() -> None:
    """A replacement that contains the pattern would leave it in place; refused, not accepted."""
    with pytest.raises(RefusedError, match="contains the pattern"):
        redact.redact(_wp(), _LITERAL, f"was {_LITERAL}")


def test_the_refusal_names_the_pattern_by_hash_never_by_value() -> None:
    """The pattern is the disclosure: a refusal message carries its digest, not its text."""
    with pytest.raises(RefusedError) as err:
        redact.redact(_wp(), "10.43.0.1", "x")
    Having(str(err.value)).lacks("10.43.0.1")
    Having(str(err.value)).contains(redact.digest("10.43.0.1"))


def test_scan_reports_where_and_how_many_across_records_and_ledger() -> None:
    """A hit in a record field, a list field and a ledger line each shows; clean input none."""
    records: list[Rec] = [_wp("W1"), {"symbol": "W2", "touches": [f"file:{_LITERAL}"]}]
    hits = redact.scan(records, ["clean line", f"note {_LITERAL}"], _LITERAL)
    That(hits).equals(
        ["W1 next_bounded_step n=1", "W1 evidence n=1", "W2 touches n=1", "ledger line 2 n=1"]
    )
    That(redact.scan([{"symbol": "W9", "evidence": "clean"}], [], _LITERAL)).equals([])


# --- the CLI ---


def test_the_cli_redacts_ledgers_the_hash_and_the_scan_then_comes_back_clean(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Scan exits 1 on a hit; redact; the ledger holds the hash and count; render; scan exits 0.

    ⚑ BOTH ARMS OF THE SCAN ARE RUN, so a scan that always says clean cannot pass this.
    """
    path = _file(tmp_path)
    That(_run(path, "--scan-literal", _LITERAL)).equals(cli.EXIT_FAILED)
    That(_run(path, "--update", "W1", "--evidence-redact", _LITERAL)).equals(cli.EXIT_OK)
    ledger = (tmp_path / ".claude" / "paths-forward.ledger").read_text(encoding="utf-8")
    Having(ledger).contains(f"{redact.digest(_LITERAL)} n={_TWICE}")
    Having(ledger).lacks(_LITERAL)
    That(_run(path, "--render")).equals(cli.EXIT_OK)
    capsys.readouterr()
    That(_run(path, "--scan-literal", _LITERAL)).equals(cli.EXIT_OK)
    Having(capsys.readouterr().out).lacks(_LITERAL)
    That(_run(path, "--check")).equals(cli.EXIT_OK)


def test_the_scan_finds_a_literal_held_only_by_a_standing_rule(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """W2160: a literal in a stored standing rule is a hit, named by rule number and count."""
    doc: Rec = {
        "counter": 1,
        "project_root": str(tmp_path),
        "waypoints": [{**_wp("W1"), "next_bounded_step": "s", "evidence": ""}],
        "residue": [],
        "standing": ["keep this clean", f"never point at {_LITERAL}"],
    }
    path = tmp_path / ".claude" / "paths-forward.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc), encoding="utf-8")
    That(_run(path, "--scan-literal", _LITERAL)).equals(cli.EXIT_FAILED)
    out = capsys.readouterr().out
    Having(out).contains("standing rule 2 n=1")
    Having(out).lacks(_LITERAL)
    That(_run(path, "--scan-literal", "no such literal")).equals(cli.EXIT_OK)


def test_a_refused_redaction_writes_neither_state_nor_ledger(tmp_path: Path) -> None:
    """A zero-match pattern exits refused, and the state file and ledger are untouched."""
    path = _file(tmp_path)
    before = path.read_bytes()
    That(_run(path, "--update", "W1", "--evidence-redact", "192.0.2.99")).equals(cli.EXIT_REFUSED)
    That(path.read_bytes()).equals(before)
    holds(not (tmp_path / ".claude" / "paths-forward.ledger").exists())


@pytest.mark.parametrize(
    "args",
    [
        ("--evidence-redact", _LITERAL, "--status", "done"),
        ("--replacement", "x"),
    ],
    ids=["combined-with-another-field", "replacement-alone"],
)
def test_a_redaction_is_its_own_write(tmp_path: Path, args: tuple[str, ...]) -> None:
    """Combined with another field, or given only a replacement, the update is refused whole."""
    path = _file(tmp_path)
    before = path.read_bytes()
    That(_run(path, "--update", "W1", *args)).equals(cli.EXIT_REFUSED)
    That(path.read_bytes()).equals(before)
