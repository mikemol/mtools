# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `write_atomic`: the path is replaced, permissions survive, no temp stays."""

from __future__ import annotations

import io
import os
import stat
import tempfile
from pathlib import Path

import pytest
from mikemol.expect import That, holds

from mikemol.atomicwrite import durable

_PRESERVED_MODE = 0o640
_UMASK = 0o027
_EXPECTED_NEW_MODE = 0o640  # 0o666 with _UMASK applied


def _mode(path: Path) -> int:
    """Return the permission bits of `path`.

    Returns:
        The mode with the file-type bits stripped.

    """
    return stat.S_IMODE(path.stat().st_mode)


def test_text_is_written_to_a_new_path(tmp_path: Path) -> None:
    """Text data lands as its content."""
    target = tmp_path / "out.txt"
    durable.write_atomic(target, "hello")
    That(target.read_text(encoding="utf-8")).equals("hello")


def test_bytes_are_written_to_a_new_path(tmp_path: Path) -> None:
    """Bytes data lands byte for byte, including bytes that are not text."""
    target = tmp_path / "out.bin"
    durable.write_atomic(target, b"\x00\xff\x10")
    That(target.read_bytes()).equals(b"\x00\xff\x10")


def test_an_existing_file_is_overwritten(tmp_path: Path) -> None:
    """A second write replaces the first, with no remnant of the longer old content."""
    target = tmp_path / "out.txt"
    target.write_text("a much longer old content", encoding="utf-8")
    durable.write_atomic(target, "new")
    That(target.read_text(encoding="utf-8")).equals("new")


def test_a_hardlinked_twin_keeps_its_old_bytes(tmp_path: Path) -> None:
    """The rename breaks the alias: the path gets the new bytes, the twin keeps the old."""
    target = tmp_path / "target.txt"
    twin = tmp_path / "twin.txt"
    target.write_text("old", encoding="utf-8")
    os.link(target, twin)
    durable.write_atomic(target, "new")
    That(target.read_text(encoding="utf-8")).equals("new")
    That(twin.read_text(encoding="utf-8")).equals("old")
    That(target.stat().st_ino).not_equals(twin.stat().st_ino)


def test_an_existing_files_mode_is_preserved(tmp_path: Path) -> None:
    """The temp is born at 0600; the write must not narrow the target's permissions."""
    target = tmp_path / "out.txt"
    target.write_text("old", encoding="utf-8")
    target.chmod(_PRESERVED_MODE)
    durable.write_atomic(target, "new")
    That(_mode(target)).equals(_PRESERVED_MODE)


def test_a_new_file_gets_the_umask_default_and_the_umask_is_left_as_found(tmp_path: Path) -> None:
    """A file that did not exist is created at 0666 minus the process umask."""
    target = tmp_path / "out.txt"
    previous = os.umask(_UMASK)
    try:
        durable.write_atomic(target, "new")
        after = os.umask(_UMASK)
    finally:
        os.umask(previous)
    That(after).equals(_UMASK)
    That(_mode(target)).equals(_EXPECTED_NEW_MODE)


_REASON = "a file neither git nor btrbk holds"


@pytest.mark.parametrize("data", ["new", b"new"])
def test_a_write_that_names_a_reason_is_fsynced_once_before_it_replaces_the_target(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, data: str | bytes
) -> None:
    """The fsync happens once, on the temp, while the target still holds its old content."""
    target = tmp_path / "out.txt"
    target.write_text("old", encoding="utf-8")
    seen: list[str] = []
    real = os.fsync

    def recording(fd: int) -> None:
        seen.append(target.read_text(encoding="utf-8"))
        real(fd)

    monkeypatch.setattr(os, "fsync", recording)
    durable.write_atomic(target, data, durable.Sync(_REASON))
    That(seen).equals(["old"])
    That(target.read_text(encoding="utf-8")).equals("new")


@pytest.mark.parametrize("data", ["new", b"new"])
def test_a_write_with_no_reason_is_never_fsynced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, data: str | bytes
) -> None:
    """The default pays no disk wait: a file git or btrbk holds is answered by them (W3360)."""
    target = tmp_path / "out.txt"
    seen: list[int] = []

    def recording(fd: int) -> None:
        seen.append(fd)

    monkeypatch.setattr(os, "fsync", recording)
    durable.write_atomic(target, data)
    durable.commit(durable.stage(target, data))
    durable.write_atomic(target, data, durable.NO_SYNC)
    That(seen).equals([])
    That(target.read_bytes()).equals(b"new")


@pytest.mark.parametrize("reason", ["", "   ", "\n\t"])
def test_a_sync_without_a_reason_is_refused(reason: str) -> None:
    """An opt-in cannot be made without saying why."""
    with pytest.raises(ValueError, match="reason"):
        durable.Sync(reason)


def test_a_staged_write_carries_its_reason_to_the_fsync(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`stage` takes the same opt-in as `write_atomic`, so a multi-file writer can ask for it."""
    seen: list[int] = []
    monkeypatch.setattr(os, "fsync", seen.append)
    durable.discard(durable.stage(tmp_path / "a.txt", "x", durable.Sync(_REASON)))
    That(len(seen)).equals(1)


def test_an_interrupt_mid_write_removes_the_temp_and_keeps_the_original(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A KeyboardInterrupt is not an Exception, and still must not leave its sibling behind."""
    target = tmp_path / "out.txt"
    target.write_text("old", encoding="utf-8")

    def interrupted(fd: int) -> None:
        del fd
        raise KeyboardInterrupt

    monkeypatch.setattr(os, "fsync", interrupted)
    with pytest.raises(KeyboardInterrupt):
        durable.write_atomic(target, "new", durable.Sync(_REASON))
    That([p.name for p in tmp_path.iterdir()]).equals(["out.txt"])
    That(target.read_text(encoding="utf-8")).equals("old")


def test_staging_leaves_the_target_alone_until_the_commit(tmp_path: Path) -> None:
    """The temp holds the new bytes beside the target, which still reads as it did."""
    target = tmp_path / "out.txt"
    target.write_text("old", encoding="utf-8")
    staged = durable.stage(target, "new")
    That(staged.target).equals(target)
    That(staged.temp.parent).equals(tmp_path)
    That(staged.temp.read_text(encoding="utf-8")).equals("new")
    That(target.read_text(encoding="utf-8")).equals("old")
    durable.commit(staged)
    That(target.read_text(encoding="utf-8")).equals("new")
    holds(not staged.temp.exists())


def test_a_staged_temp_carries_the_targets_mode_before_any_commit(tmp_path: Path) -> None:
    """A writer that commits several files later still gets each one's permissions kept."""
    target = tmp_path / "out.txt"
    target.write_text("old", encoding="utf-8")
    target.chmod(_PRESERVED_MODE)
    staged = durable.stage(target, b"new")
    That(_mode(staged.temp)).equals(_PRESERVED_MODE)


def test_discarding_removes_the_temp_and_leaves_the_target(tmp_path: Path) -> None:
    """A staged write that is not committed leaves nothing behind; discarding twice is fine."""
    target = tmp_path / "out.txt"
    target.write_text("old", encoding="utf-8")
    staged = durable.stage(target, "new")
    durable.discard(staged)
    durable.discard(staged)
    That([p.name for p in tmp_path.iterdir()]).equals(["out.txt"])
    That(target.read_text(encoding="utf-8")).equals("old")


def test_an_interrupt_at_the_commit_removes_the_temp_and_keeps_the_original(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """write_atomic cleans up after a commit that dies on a BaseException, not only an Exception."""
    target = tmp_path / "out.txt"
    target.write_text("old", encoding="utf-8")

    def interrupted(staged: durable.Staged) -> None:
        del staged
        raise KeyboardInterrupt

    monkeypatch.setattr(durable, "commit", interrupted)
    with pytest.raises(KeyboardInterrupt):
        durable.write_atomic(target, "new")
    That([p.name for p in tmp_path.iterdir()]).equals(["out.txt"])
    That(target.read_text(encoding="utf-8")).equals("old")


def test_text_is_opened_as_utf8_whatever_the_process_locale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Text is encoded as UTF-8 by name, never by the locale's default, and lands as those bytes."""
    seen: list[str | None] = []

    def spy(fd: int, mode: str, *, encoding: str | None = None) -> io.TextIOWrapper:
        seen.append(encoding)
        return io.TextIOWrapper(io.FileIO(fd, mode), encoding=encoding)

    monkeypatch.setattr(os, "fdopen", spy)
    target = tmp_path / "out.txt"
    durable.write_atomic(target, "café")
    That(seen).equals(["utf-8"])
    That(target.read_bytes()).equals("café".encode())


def test_a_failed_write_leaves_no_temp_and_reraises(tmp_path: Path) -> None:
    """A rename that cannot happen (the target is a directory) removes the temp and raises."""
    target = tmp_path / "occupied"
    target.mkdir()
    with pytest.raises(OSError, match="directory"):
        durable.write_atomic(target, "new")
    That([p.name for p in tmp_path.iterdir()]).equals(["occupied"])


def test_the_temp_is_a_sibling_in_the_targets_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The temp is made beside the target, since rename cannot cross filesystems."""
    seen: list[str] = []
    real = tempfile.mkstemp

    def spy(**kwargs: str) -> tuple[int, str]:
        fd, name = real(dir=kwargs["dir"], prefix=kwargs["prefix"], suffix=kwargs["suffix"])
        seen.append(name)
        return fd, name

    monkeypatch.setattr(tempfile, "mkstemp", spy)
    sub = tmp_path / "sub"
    sub.mkdir()
    durable.write_atomic(sub / "out.txt", "x")
    That(len(seen)).equals(1)
    That(Path(seen[0]).parent).equals(sub)
