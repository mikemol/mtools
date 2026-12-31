# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""`--tick-open` refuses when no card carries a G0 note stamped after the last tick close (W3486).

⚑ THE CONTROLS: the same queue and ledger open with a writer-form G0 stamped after the close, and
refuse without one; a G0 stamped before the close, or sitting mid-sentence, does not count; a queue
whose ledger records no close opens as it always did. A refused open holds no lock.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, cast

from mikemol.expect import Having, That, holds

from mikemol.pathsforward import cli

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

Rec = dict[str, object]

_CLOSED = "2026-12-01T10:00:00Z"
_AFTER = "2026-12-01T11:00:00Z"
_BEFORE = "2026-12-01T09:00:00Z"
_LINE = f'{_CLOSED}  tick  W1 advanced  collapse  "closed"\n'


def _queue(tmp_path: Path, evidence: str, *, closed: bool = True) -> Path:
    card: Rec = {
        "symbol": "W1",
        "title": "tW1",
        "status": "ready",
        "blocked_on": [],
        "blocked_kind": None,
        "next_bounded_step": "s",
        "evidence": evidence,
        "ticks_blocked": 0,
    }
    doc: Rec = {
        "counter": 1,
        "project_root": str(tmp_path),
        "waypoints": [card],
        "residue": [],
    }
    path = tmp_path / ".claude" / "paths-forward.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc), encoding="utf-8")
    ledger = path.with_suffix(".ledger")
    ledger.write_text(_LINE if closed else "", encoding="utf-8")
    return path


def _open(path: Path) -> int:
    return cli.main(["--state", str(path), "--tick-open", "h", "--root", str(path.parent / "x")])


def _locked(path: Path) -> bool:
    doc = cast("Rec", json.loads(path.read_text(encoding="utf-8")))
    return "lock" in doc and bool(doc["lock"])


def test_a_g0_after_the_last_close_opens_and_none_refuses_without_taking_the_lock(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The writer form `<stamp>: G0 <stamp>: text` after the close opens; a bare queue refuses."""
    bare = _queue(tmp_path / "a", "")
    That(_open(bare)).equals(cli.EXIT_REFUSED)
    Having(capsys.readouterr().out).contains("no card carries a G0 note")
    holds(not _locked(bare))
    noted = _queue(tmp_path / "b", f"{_AFTER}: G0 {_AFTER}: advance W1, edit, test, red then green")
    That(_open(noted)).equals(cli.EXIT_OK)


def test_an_old_or_mid_sentence_g0_does_not_count(tmp_path: Path) -> None:
    """A G0 stamped before the close, or after a date inside a sentence, is refused."""
    old = _queue(tmp_path / "a", f"{_BEFORE}: G0 {_BEFORE}: the previous tick")
    That(_open(old)).equals(cli.EXIT_REFUSED)
    mid = _queue(tmp_path / "b", f"{_AFTER}: the {_AFTER} G0 was written by hand")
    That(_open(mid)).equals(cli.EXIT_REFUSED)


def test_a_g0_among_several_evidence_segments_counts(tmp_path: Path) -> None:
    """Segments are joined by ' | '; the one that starts with G0 after the stamp is found."""
    evidence = f"{_BEFORE}: other note | {_AFTER}: G0 {_AFTER}: precommit"
    That(_open(_queue(tmp_path, evidence))).equals(cli.EXIT_OK)


def test_a_queue_that_records_no_close_opens_without_a_g0(tmp_path: Path) -> None:
    """There is no 'since' to compare against, so the first tick of a queue is not refused."""
    That(_open(_queue(tmp_path, "", closed=False))).equals(cli.EXIT_OK)


def _lock(path: Path, holder: str, taken_at: str) -> None:
    doc = cast("Rec", json.loads(path.read_text(encoding="utf-8")))
    doc["lock"] = {"holder": holder, "taken_at": taken_at}
    path.write_text(json.dumps(doc), encoding="utf-8")


def test_a_lock_is_not_a_close_so_a_never_closed_queue_is_not_refused(tmp_path: Path) -> None:
    """A stale lock and a same-holder reopen on a never-closed queue open; a lock is no 'since'."""
    stale = _queue(tmp_path / "a", "", closed=False)
    _lock(stale, "other", _CLOSED)
    That(_open(stale)).equals(cli.EXIT_OK)
    again = _queue(tmp_path / "b", "", closed=False)
    _lock(again, "h", _CLOSED)
    That(_open(again)).equals(cli.EXIT_OK)


def test_a_held_lock_on_a_never_closed_queue_answers_locked_not_refused(tmp_path: Path) -> None:
    """Another holder's fresh lock gives EXIT_LOCKED; the G0 gate does not pre-empt that answer."""
    held = _queue(tmp_path, "", closed=False)
    _lock(held, "other", "2999-01-01T00:00:00Z")
    That(_open(held)).equals(cli.EXIT_LOCKED)


def test_a_lock_after_a_recorded_close_still_refuses_without_a_g0(tmp_path: Path) -> None:
    """The ledger's close decides: a later lock stamp does not move 'since' or hide the refusal."""
    path = _queue(tmp_path, f"{_BEFORE}: G0 {_BEFORE}: old")
    _lock(path, "h", _AFTER)
    That(_open(path)).equals(cli.EXIT_REFUSED)
