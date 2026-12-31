# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `--update-many`: one set of field flags over many cards, all or none, dry first.

W974 (el-openglo:W484). ⚑ THE WRITE RUN IS THE POSITIVE CONTROL: the dry run, the unknown-symbol
refusal and the stray-flag refusal only mean something beside a run that does change the cards.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from mikemol.expect import Having, That, holds, needed

from mikemol.pathsforward import cli

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

Rec = dict[str, object]
_VEC = "WV:1/R:C/E:N/C:L/I:L/A:N/X:P/S:U/F:K/W:Y"
_OLD = "WV:1/R:H/E:N/C:H/I:H/A:N/X:N/S:C/F:K/W:N"


def _card(sym: str, status: str = "ready", **extra: object) -> Rec:
    card: Rec = {
        "symbol": sym,
        "title": f"card {sym}",
        "status": status,
        "blocked_on": [],
        "blocked_kind": None,
        "next_bounded_step": "s",
        "evidence": "",
        "ticks_blocked": 0,
    }
    card.update(extra)
    return card


def _state(tmp_path: Path) -> Path:
    cards = [
        _card("W1"),
        _card("W2", "blocked", blocked_on=["W1"], blocked_kind="agent"),
        _card("W3", "done"),
        _card("W4", vector=_OLD, vector_source="agent"),
        _card("W5"),
    ]
    doc: Rec = {"counter": 5, "project_root": str(tmp_path), "waypoints": cards, "residue": []}
    path = tmp_path / "paths-forward.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def _run(path: Path, *rest: str) -> int:
    return cli.main(["--state", str(path), *rest])


def _vectors(path: Path) -> dict[str, object]:
    doc: dict[str, list[Rec]] = json.loads(path.read_text(encoding="utf-8"))
    return {str(w["symbol"]): w.get("vector") for w in doc["waypoints"]}


def test_write_applies_the_flags_to_every_named_symbol(tmp_path: Path) -> None:
    """The control: W1 and W5 both get the vector and its source in one call."""
    path = _state(tmp_path)
    argv = ["--update-many", "W1", "W5", "--vector", _VEC, "--vector-source", "signal", "--write"]
    That(_run(path, *argv)).equals(0)
    That(_vectors(path)).equals({"W1": _VEC, "W2": None, "W3": None, "W4": _OLD, "W5": _VEC})


def test_a_dry_run_names_what_would_change_and_saves_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Without --write the lines say WOULD UPDATE, no card changes, and the advice is recorded."""
    path = _state(tmp_path)
    before = _vectors(path)
    argv = ["--update-many", "W1", "W5", "--vector", _VEC, "--vector-source", "signal"]
    That(_run(path, *argv)).equals(0)
    That(capsys.readouterr().out.splitlines()).equals(
        ["WOULD UPDATE W1", "WOULD UPDATE W5", "advice: 2 proposed, 0 rejected, 2 new"]
    )
    That(_vectors(path)).equals(before)
    doc: dict[str, list[Rec]] = json.loads(path.read_text(encoding="utf-8"))
    That([r["subject"] for r in doc["advice"]]).equals(["W1", "W5"])


def test_the_unscored_selector_takes_every_live_card_without_a_vector(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Not W3 (done) and not W4 (already scored); W2 is live and unscored, so it is taken."""
    path = _state(tmp_path)
    argv = ["--update-many", "unscored", "--vector", _VEC, "--vector-source", "default", "--write"]
    That(_run(path, *argv)).equals(0)
    That(capsys.readouterr().out.splitlines()).equals(["UPDATED W1", "UPDATED W2", "UPDATED W5"])
    That(_vectors(path)["W4"]).equals(_OLD)


def test_an_unknown_operand_refuses_the_whole_call_and_changes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """W1 is valid but comes before the unknown W99: neither is changed, and nothing is reported.

    ⚑ The refusal's own words tell a refusal made BEFORE the plan from one made partway: a
    selector that let W99 through would still fail, in `ops.update`, but with that function's
    words and not the selector's. The output used to carry the difference (the EXCLUDED line
    for W5 printed first); an edit that fails now says nothing on stdout of what it held
    (W3604), so the stderr text is what is read.
    """
    path = _state(tmp_path)
    before = path.read_bytes()
    argv = ["--update-many", "W1", "W99", "--vector", _VEC, "--vector-source", "agent", "--write"]
    argv += ["--except", "W5=later"]
    That(_run(path, *argv)).equals(cli.EXIT_REFUSED)
    That(path.read_bytes()).equals(before)
    said = capsys.readouterr()
    holds(not said.out)
    Having(said.err).contains("W99 is neither a waypoint of this queue nor a selector")


def test_a_flag_the_mode_does_not_read_is_refused(tmp_path: Path) -> None:
    """--status takes a lease per card and --attach pins one file; neither applies in bulk."""
    path = _state(tmp_path)
    That(_run(path, "--update-many", "W1", "--status", "working")).equals(cli.EXIT_REFUSED)
    That(_run(path, "--update-many", "W1", "--attach", "x")).equals(cli.EXIT_REFUSED)


def test_a_malformed_vector_refuses_and_writes_nothing(tmp_path: Path) -> None:
    """The per-card checks of --update still run, so a bad vector is exit 2 and no write."""
    path = _state(tmp_path)
    before = path.read_bytes()
    argv = ["--update-many", "W1", "W5", "--vector", "WV:1/R:H", "--vector-source", "agent"]
    That(_run(path, *argv, "--write")).equals(cli.EXIT_REFUSED)
    That(path.read_bytes()).equals(before)


def test_the_open_selector_takes_every_card_not_done_less_the_excluded_with_their_reasons(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """W1 to W5 less W3 (done) and W2 (excluded, reason printed); W4 is taken though scored.

    ⚑ W4 is the control against `unscored`: `open` does not look at the vector.
    """
    path = _state(tmp_path)
    argv = ["--update-many", "open", "--except", "W2=held on W1", "--vector", _VEC]
    That(_run(path, *argv, "--vector-source", "signal", "--write")).equals(0)
    That(capsys.readouterr().out.splitlines()).equals(
        ["EXCLUDED W2 (held on W1)", "UPDATED W1", "UPDATED W4", "UPDATED W5"]
    )
    That(_vectors(path)).equals({"W1": _VEC, "W2": None, "W3": None, "W4": _VEC, "W5": _VEC})


def test_an_except_is_remembered_and_a_later_dry_run_prints_the_reason_not_the_proposal(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """W1158: `--except W2=reason` once; the next dry run without it prints EXCLUDED W2: reason.

    ⚑ THE FIRST RUN IS A DRY RUN TOO: the exclusion is stored by the command that states it, write
    or not, and a card with no reason (`--except W3`) is not stored because there is nothing to say.
    """
    path = _state(tmp_path)
    flags = ["--vector", _VEC, "--vector-source", "signal"]
    That(_run(path, "--update-many", "open", "--except", "W2=held on W1", *flags)).equals(0)
    capsys.readouterr()
    That(_run(path, "--update-many", "open", *flags)).equals(0)
    out = capsys.readouterr().out.splitlines()
    Having(out).contains("EXCLUDED W2: held on W1")
    Having(out).lacks("WOULD UPDATE W2")
    Having(out).contains("WOULD UPDATE W1")
    That(out[-1]).equals("advice: 3 proposed, 1 rejected, 0 new")
    doc: dict[str, list[Rec]] = json.loads(path.read_text(encoding="utf-8"))
    That([(r["subject"], r["status"]) for r in doc["advice"] if r["status"] == "rejected"]).equals(
        [("W2", "rejected")]
    )


def test_an_except_with_no_reason_is_not_stored(tmp_path: Path) -> None:
    """The control: `--except W5` (no `=reason`) leaves the advice list without a rejected row."""
    path = _state(tmp_path)
    flags = ["--vector", _VEC, "--vector-source", "signal"]
    That(_run(path, "--update-many", "open", "--except", "W5", *flags)).equals(0)
    doc: dict[str, list[Rec]] = json.loads(path.read_text(encoding="utf-8"))
    needed(all(r["status"] != "rejected" for r in doc["advice"]))


def test_an_excluded_symbol_that_is_no_card_refuses_and_changes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A typo in --except must not silently exclude nothing."""
    path = _state(tmp_path)
    before = path.read_bytes()
    argv = ["--update-many", "open", "--except", "W99=typo", "--vector", _VEC]
    That(_run(path, *argv, "--vector-source", "signal", "--write")).equals(cli.EXIT_REFUSED)
    That(path.read_bytes()).equals(before)
    holds(not capsys.readouterr().out)
