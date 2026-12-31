# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for the store: refusal of a bad file, atomic replace, and a flock that excludes.

⚑ THE EXCLUSION AND TORN-READ ARMS USE REAL PROCESSES and bounded waits: the survey's torn read
was a second process decoding a file the first was truncate-writing.
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from pathlib import Path

import pytest
from mikemol.expect import That, needed
from mikemol.procrun.proc import TimeoutExpired, spawn

from mikemol import pathsforward
from mikemol.pathsforward import store
from mikemol.pathsforward.model import validate

_STATE_PATH = Path("/repo/.claude/paths-forward.json")

_BLOCKED_S = 1.0
_WAIT_S = 60.0
_WRITES = 200
_PAD = 20000
_OK = 0

_WRITER = """
import json, sys
from pathlib import Path
from mikemol.pathsforward import store
path, writes, pad = Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3])
for i in range(writes):
    doc = {"counter": 0, "waypoints": [], "residue": [], "pad": str(i % 10) * pad}
    store.write_atomic(path, json.dumps(doc))
"""


def _env() -> dict[str, str]:
    """Build a child environment that imports THIS copy of the package first.

    Returns:
        the environment.

    """
    src = str(Path(pathsforward.__file__).resolve().parents[2])
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(p for p in (src, env.get("PYTHONPATH", "")) if p)
    return env


def _write(path: Path, doc: dict[str, object]) -> Path:
    """Write a document as JSON.

    Returns:
        the path.

    """
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def _doc() -> dict[str, object]:
    """Build a minimal document with a key the tool does not know and non-ASCII text.

    Returns:
        the document.

    """
    return {"counter": 1, "goal": "café", "waypoints": [{"symbol": "W1"}], "residue": []}


def test_a_missing_file_is_refused(tmp_path: Path) -> None:
    """A missing state file is refused, naming the path."""
    with pytest.raises(store.UnreadableStateError, match="REFUSED"):
        store.load(tmp_path / "absent.json")


def test_an_unparseable_file_is_refused(tmp_path: Path) -> None:
    """An unparseable state file is refused."""
    path = tmp_path / "s.json"
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(store.UnreadableStateError, match="REFUSED"):
        store.load(path)


def test_a_malformed_file_is_refused(tmp_path: Path) -> None:
    """A structurally malformed state file is refused."""
    with pytest.raises(store.UnreadableStateError, match="not a list"):
        store.load(_write(tmp_path / "s.json", {"counter": 1, "waypoints": "x"}))


def test_a_save_round_trips_every_key(tmp_path: Path) -> None:
    """A save keeps keys the tool does not know, and writes UTF-8 rather than escapes."""
    path = _write(tmp_path / "s.json", _doc())
    store.save(path, store.load(path))
    That((store.load(path).doc, "café" in path.read_text(encoding="utf-8"))).equals((_doc(), True))


def test_a_write_replaces_rather_than_truncates(tmp_path: Path) -> None:
    """A write lands as a new inode (temp then replace) and leaves no temp file behind."""
    path = _write(tmp_path / "s.json", _doc())
    before = path.stat().st_ino
    store.save(path, validate(_doc(), _STATE_PATH))
    That((path.stat().st_ino != before, sorted(p.name for p in tmp_path.iterdir()))).equals(
        (True, ["s.json"])
    )


def _identity(path: Path) -> tuple[str, int, int]:
    """Read what a watcher of the file can see.

    Returns:
        its sha256, inode and mtime in nanoseconds.

    """
    seen = path.stat()
    return hashlib.sha256(path.read_bytes()).hexdigest(), seen.st_ino, seen.st_mtime_ns


def _canonical(tmp_path: Path) -> Path:
    """Write a state file in the form a save produces.

    Returns:
        its path.

    """
    path = tmp_path / "s.json"
    store.save(path, validate(_doc(), _STATE_PATH))
    return path


def test_a_save_of_the_bytes_already_there_leaves_the_file_alone(tmp_path: Path) -> None:
    """Same sha256, inode and mtime after an equal save (W3003)."""
    path = _canonical(tmp_path)
    os.utime(path, ns=(1_000_000_000, 1_000_000_000))
    before = _identity(path)
    store.save(path, store.load(path))
    That(_identity(path)).equals(before)


def test_a_save_that_changes_the_state_replaces_the_file(tmp_path: Path) -> None:
    """The control: a different document changes the sha256, the inode and the mtime."""
    path = _canonical(tmp_path)
    os.utime(path, ns=(1_000_000_000, 1_000_000_000))
    before = _identity(path)
    state = store.load(path)
    state.doc["counter"] = 2
    store.save(path, state)
    after = _identity(path)
    That([a != b for a, b in zip(after, before, strict=True)]).equals([True, True, True])


def test_a_save_of_the_bytes_already_there_still_refreshes_an_existing_export(
    tmp_path: Path,
) -> None:
    """An export that fell behind is rewritten even when the state file itself is left alone."""
    path = _canonical(tmp_path)
    export = path.with_suffix(store.EXPORT)
    export.write_text("stale\n", encoding="utf-8")
    before = _identity(path)
    store.save(path, store.load(path))
    That((_identity(path), export.read_text(encoding="utf-8") != "stale\n")).equals((before, True))


def test_a_save_creates_the_file_when_there_is_none(tmp_path: Path) -> None:
    """No file is not 'the same bytes': the first save writes it."""
    path = tmp_path / "new.json"
    store.save(path, validate(_doc(), _STATE_PATH))
    needed(path.is_file())


def test_the_siblings_follow_the_state_path(tmp_path: Path) -> None:
    """The mirror, ledger and flock sidecar sit beside the state file."""
    path = tmp_path / "paths-forward.json"
    got = [store.sibling(path, s).name for s in (store.MIRROR, store.LEDGER, store.FLOCK)]
    That(got).equals(["paths-forward.md", "paths-forward.ledger", "paths-forward.flock"])


def test_the_flock_excludes_another_process(tmp_path: Path) -> None:
    """While the flock is held a locker in another process waits; on release it proceeds."""
    path = _write(tmp_path / "paths-forward.json", {"counter": 0, "waypoints": []})
    with store.exclusive(path):
        child = spawn(
            [sys.executable, "-m", "mikemol.pathsforward", "--state", str(path), "--lock", "B"],
            env=_env(),
            output="discard",
        )
        with pytest.raises(TimeoutExpired):
            child.wait(timeout=_BLOCKED_S)
    That(child.wait(timeout=_WAIT_S)).equals(_OK)


def test_a_reader_never_sees_a_torn_write(tmp_path: Path) -> None:
    """A reader racing a writer decodes every read; the count of reads is the positive control."""
    path = _write(tmp_path / "s.json", {"counter": 0, "waypoints": [], "residue": []})
    writer = spawn([sys.executable, "-c", _WRITER, str(path), str(_WRITES), str(_PAD)], env=_env())
    reads, torn = 0, 0
    while writer.poll() is None:
        try:
            store.load(path)
        except store.UnreadableStateError:
            torn += 1
        reads += 1
    That((writer.wait(timeout=_WAIT_S), torn, reads > 0)).equals((_OK, 0, True))
