# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The state file is written by a unique temp and a rename, and never fsynced (W2492).

⚑ THE OPERATOR'S RULING (2026-11-28, host L266578, uuid 4ddca266): drop the state file's fsync;
if durability matters, git holds it. What stays is reader atomicity: a reader sees the old file
or the whole new one, and a write that fails leaves the old file and no temp.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from mikemol.expect import That, holds

from mikemol.pathsforward import ownership, store

_OLD = "old\n"
_NEW = "new body\n"
_SYNCS = ("fsync", "fdatasync", "sync")


def _target(tmp_path: Path) -> Path:
    target = tmp_path / "q.json"
    target.write_text(_OLD, encoding="utf-8")
    return target


def _strays(directory: Path) -> list[str]:
    return sorted(p.name for p in directory.iterdir() if p.name != "q.json")


def test_the_write_never_asks_the_disk_to_sync(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No fsync, fdatasync or sync is called: the bytes land and the old file is replaced."""
    target = _target(tmp_path)

    def refuse(*_args: object) -> None:
        msg = "the writer asked the disk to sync"
        raise AssertionError(msg)

    for name in _SYNCS:
        monkeypatch.setattr(os, name, refuse)
    store.write_atomic(target, _NEW)
    That(target.read_text(encoding="utf-8")).equals(_NEW)
    holds(not _strays(tmp_path))


def test_the_temp_holds_the_whole_body_when_it_is_renamed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A reader that opens the file right after the rename reads the new body, not a buffer."""
    target = _target(tmp_path)
    seen: list[str] = []
    real = Path.replace

    def spy(self: Path, destination: Path) -> Path:
        seen.append(self.read_text(encoding="utf-8"))
        return real(self, destination)

    monkeypatch.setattr(Path, "replace", spy)
    store.write_atomic(target, _NEW)
    That(seen).equals([_NEW])


def test_a_failure_before_the_rename_keeps_the_old_file_and_leaves_no_temp(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The adoption of the old owner and mode fails: the target is untouched and nothing stays."""
    target = _target(tmp_path)

    def fail(*_args: object, **_kwargs: object) -> None:
        msg = "adopt failed"
        raise OSError(msg)

    monkeypatch.setattr(ownership, "adopt", fail)
    with pytest.raises(OSError, match="adopt failed"):
        store.write_atomic(target, _NEW)
    That(target.read_text(encoding="utf-8")).equals(_OLD)
    holds(not _strays(tmp_path))


def test_an_unencodable_body_keeps_the_old_file_and_leaves_no_temp(tmp_path: Path) -> None:
    """A lone surrogate cannot be written as UTF-8: the error surfaces and the temp is removed."""
    target = _target(tmp_path)
    with pytest.raises(UnicodeEncodeError):
        store.write_atomic(target, "\ud800")
    That(target.read_text(encoding="utf-8")).equals(_OLD)
    holds(not _strays(tmp_path))
