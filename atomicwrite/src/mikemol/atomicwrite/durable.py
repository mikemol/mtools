# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The DURABLE-WRITE primitive (paperkit's "write atomic"): replace the path, never the inode.

Ported from paperkit's `durable` module, keeping its name so a caller repoints
`from paperkit import durable` to `from mikemol.atomicwrite import durable`.

Its own module rather than a function on a layout module, because the two answer to different
layers: layout owns the filesystem TOPOLOGY (which files are mutable, where a sandbox roots, which
directories are other projects), while this owns how ANY writer commits bytes. A projection must
not depend on the mutation machinery to write its own output, so this depends on nothing but the
standard library.

⚑ THE WRITE IS THREE STEPS, EXPOSED SEPARATELY (mtools:W857): `stage` writes the complete,
flushed (to the disk too, for a caller that passes a `Sync`), correctly-moded temp beside the
target, `commit` renames it over the target, and `discard` removes a temp that will not be
committed. `write_atomic` is exactly stage then commit, with the
temp removed if either fails. A writer that must put SEVERAL files in place together (ratchet's
remap stages every output before replacing any of them, so a failure while writing leaves every
file as the author left it) needs the steps apart; before this split it kept its own copy of the
first one, without the flush.
"""

import contextlib
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

_MODE_BITS = 0o7777  # permission bits plus setuid, setgid and sticky
_NEW_FILE_MODE = 0o666  # what open(path, "w") asks for before the umask strips bits


@dataclass(frozen=True)
class Sync:
    """A write's opt-in to a flush of its bytes to disk, carrying the reason it needs one (W3360).

    ⚑ DURABILITY IS NAMED, NEVER DEFAULT. A write replaces the path atomically and flushes the temp
    to the OS, and that is all a file git or btrbk holds needs: queue states, ledgers and everything
    under a repository are recoverable from one of them, so a lost write after a crash is answered
    there and an fsync on every write only costs a disk wait (settling property, github-20
    2026-12-03; it replaces the unconditional fsync W857 added). A file neither can recover opts in
    by passing a `Sync` whose `reason` the call site carries, so each opt-in is a line a reader can
    find, count and argue with.

    Attributes:
        reason: why this file is worth an fsync; never blank.

    """

    reason: str

    def __post_init__(self) -> None:
        """Refuse a blank reason, so an opt-in cannot be made without saying why.

        Raises:
            ValueError: when the reason is empty or only whitespace.

        """
        if not self.reason.strip():
            said = "a Sync names the reason the file needs an fsync"
            raise ValueError(said)


@dataclass(frozen=True)
class NoSync:
    """A write's choice of NO fsync, the default: git or btrbk holds the file (W3360).

    ⚑ A VALUE, NOT AN ABSENCE: `Durability` is `Sync | NoSync`, so a write always carries one of two
    named choices and no `None` stands for "no fsync". There is one instance, `NO_SYNC`.
    """


NO_SYNC = NoSync()
"""The default durability of a write: flushed to the OS, not fsynced."""

Durability = Sync | NoSync
"""What a write asks of the disk: a `Sync` naming its reason, or `NO_SYNC`."""


@dataclass(frozen=True)
class Staged:
    """A complete temp file beside its target, written and flushed but not yet renamed over it."""

    temp: Path
    target: Path


def _umask() -> int:
    """Read the process umask without leaving it changed (there is no read-only syscall).

    Returns:
        The current process umask.

    """
    current = os.umask(0)
    os.umask(current)
    return current


def _keep_mode(path: Path) -> int:
    """Name the permission bits a write to `path` must leave it with.

    Returns:
        The existing file's mode; for a file that does not exist, 0666 minus the process umask,
        as `open(path, "w")` would create it.

    """
    try:
        return path.stat().st_mode & _MODE_BITS
    except FileNotFoundError:
        return _NEW_FILE_MODE & ~_umask()


def _fill(fd: int, data: str | bytes, sync: Durability) -> None:
    """Write `data` to the open descriptor `fd`, flush it to the OS, and close it.

    ⚑ THE FSYNC IS AN OPT-IN, NOT THE DEFAULT (W3360, which narrows mtools:W857). A rename over the
    target is atomic to a reader, and without an fsync of the temp's bytes a crash can still leave
    the NEW name pointing at a file whose data never reached the disk. For a file git or btrbk holds
    that is answered by them, so only a caller that passes a `Sync` pays for the flush to disk.
    """
    # A LITERAL mode string per branch, not a variable: os.fdopen's overloads key on the
    # literal, so a non-literal mode collapses both branches to IO[Any] under mypy.
    if isinstance(data, bytes):
        with os.fdopen(fd, "wb") as fb:
            fb.write(data)
            fb.flush()
            if isinstance(sync, Sync):
                os.fsync(fb.fileno())
    else:
        with os.fdopen(fd, "w", encoding="utf-8") as ft:
            ft.write(data)
            ft.flush()
            if isinstance(sync, Sync):
                os.fsync(ft.fileno())


def discard(staged: Staged) -> None:
    """Remove a staged temp that will not be committed; a temp already gone is not an error."""
    with contextlib.suppress(OSError):
        staged.temp.unlink()


def stage(path: Path, data: str | bytes, sync: Durability = NO_SYNC) -> Staged:
    """Write `data` to a sibling temp of `path`, flushed and moded, without touching `path`.

    The temp is flushed to the OS; it is fsynced to disk only when `sync` names a reason (see
    `Sync`).

    The target's permissions are PRESERVED. mkstemp creates at 0600 by design (built for
    secrets), so a replace-based write would silently NARROW every file it touches. A new file
    gets the process umask default, as open(path, "w") would. The mode is set before the temp can
    be renamed, so the target is never briefly 0600.

    If anything fails the temp is removed and the original exception propagates, a
    KeyboardInterrupt included: a staged temp is the caller's to commit or discard only once this
    has returned.

    Returns:
        The staged temp, for `commit` or `discard`.

    """
    keep = _keep_mode(path)
    fd, name = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    staged = Staged(Path(name), path)
    try:
        _fill(fd, data, sync)
        staged.temp.chmod(keep)
    except BaseException:
        discard(staged)
        raise
    return staged


def commit(staged: Staged) -> None:
    """Rename a staged temp over its target: atomic within the filesystem, breaks any hardlink."""
    staged.temp.replace(staged.target)


def write_atomic(path: Path, data: str | bytes, sync: Durability = NO_SYNC) -> None:
    """Replace `path`'s CONTENT by replacing the PATH: write a sibling temp, then rename over it.

    `write_text` opens O_TRUNC and writes THROUGH the inode, which has two consequences that only
    diverge once a path is not the sole link to its inode:

      * a hardlinked twin sees the new bytes, because there is only one inode and the twin was
        never a copy. A content-addressed dedup pass creates exactly this state, silently and
        legitimately: byte-identity is its PRECONDITION, so every merge is harmless when made and
        the exposure begins at the first write.
      * a reader concurrent with the write sees a torn file, and a crash mid-write leaves one.

    `os.replace` is atomic within a filesystem, so a reader sees either the whole old file or the
    whole new one, and the rename BREAKS the alias rather than following it: the new content
    lands on a NEW inode and every twin keeps the bytes it had. The temp is a sibling because
    rename cannot cross filesystems. If anything fails the temp is removed and the original
    exception propagates.

    The target's permissions are PRESERVED (see `stage`).

    NOT for writers that must write THROUGH a path deliberately, because the check under test
    reads that exact file and a replace would hand it a different inode from the one it opened.

    Args:
        path: The file to write; an existing file keeps its permissions.
        data: The new content, text or bytes.
        sync: A `Sync` naming why the file needs an fsync, or `NO_SYNC` (the default) for none.

    """
    staged = stage(path, data, sync)
    try:
        commit(staged)
    except BaseException:
        discard(staged)
        raise
