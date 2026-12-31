# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""A bare dry run of three writer modes leaves the state file alone.

The modes are `--clear-dead-enables`, `--close-umbrellas` and `--reconcile`.

W3003. Each of the three goes through `_mutate`, which saves on every success; a save of the bytes
already on disk now writes nothing, so a dry run changes neither the state file's sha256, nor its
inode, nor its mtime. ⚑ THE CONTROL IS A REAL `--write` RUN, which changes all three: without it a
suite that never looked at the file would pass.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest
from mikemol.expect import That

from mikemol.pathsforward import cli, store
from mikemol.pathsforward.model import validate

_STATE_PATH = Path("/repo/.claude/paths-forward.json")


Rec = dict[str, object]

_STAMP_NS = 1_000_000_000
_MODES = ["--clear-dead-enables", "--close-umbrellas", "--reconcile"]


def _card(symbol: str, status: str, enables: list[str], blocked_on: list[str]) -> Rec:
    blocked = status == "blocked"
    return {
        "symbol": symbol,
        "title": f"title of {symbol}",
        "status": status,
        "enables": enables,
        "touches": [],
        "blocked_on": blocked_on,
        "blocked_kind": "agent" if blocked else None,
        "next_bounded_step": "s",
        "evidence": "commit abc1234" if status == "done" else "",
        "issued_at": "2026-10-01T00:00:00Z",
        "ticks_blocked": 0,
    }


def _project(tmp_path: Path) -> Path:
    """Make a project whose state file is in the form a save writes, with a dead edge in it.

    Returns:
        the state file's path.

    """
    (tmp_path / ".git").mkdir()
    (tmp_path / ".claude").mkdir()
    state = tmp_path / ".claude" / "paths-forward.json"
    doc: Rec = {
        "counter": 2,
        "project_root": str(tmp_path),
        "waypoints": [_card("W1", "ready", ["W2"], []), _card("W2", "ready", [], [])],
        "residue": [],
    }
    store.save(state, validate(doc, _STATE_PATH))
    os.utime(state, ns=(_STAMP_NS, _STAMP_NS))
    return state


def _identity(path: Path) -> tuple[str, int, int]:
    """Read what a watcher of the file can see.

    Returns:
        its sha256, inode and mtime in nanoseconds.

    """
    seen = path.stat()
    return hashlib.sha256(path.read_bytes()).hexdigest(), seen.st_ino, seen.st_mtime_ns


def _nothing_to_reconcile(_state: object, _root: object, *, write: bool) -> list[str]:
    """Stand in for the reconciler, which needs the real gate tool; it judges no card.

    Returns:
        the count line a run over no working card prints.

    """
    return [f"0 working; 0 changed{'' if write else ' (dry run)'}"]


@pytest.mark.parametrize("mode", _MODES)
def test_a_bare_dry_run_leaves_the_state_file_untouched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    """The file's sha256, inode and mtime are the same after the dry run.

    The reconciler's seam is replaced so `--reconcile` runs without the gate tool or a git log.
    """
    monkeypatch.setattr(cli, "RECONCILE", _nothing_to_reconcile)
    state = _project(tmp_path)
    before = _identity(state)
    That(cli.main(["--state", str(state), mode])).equals(0)
    That(_identity(state)).equals(before)


def test_a_state_file_that_is_not_utf8_is_replaced_and_not_raised_on(tmp_path: Path) -> None:
    """A save compares bytes, so a file of invalid UTF-8 is overwritten with the state's bytes.

    A comparison of decoded text would raise UnicodeDecodeError out of the save instead.
    """
    state = _project(tmp_path)
    loaded = store.load(state)
    good = state.read_bytes()
    state.write_bytes(b"\xff\xfe not utf-8")
    store.save(state, loaded)
    That(state.read_bytes()).equals(good)


def test_a_real_write_run_changes_the_file_and_is_the_control(tmp_path: Path) -> None:
    """`--clear-dead-enables --write` drops the dead edge: sha256, inode and mtime all move."""
    state = _project(tmp_path)
    before = _identity(state)
    That(cli.main(["--state", str(state), "--clear-dead-enables", "--write"])).equals(0)
    after = _identity(state)
    That([a != b for a, b in zip(after, before, strict=True)]).equals([True, True, True])
