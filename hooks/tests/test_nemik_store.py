# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The stored fleet result: its stat key, its round trip, its place and its age (W4342).

⚑ EVERY WITNESS RUNS UNDER `tmp_path`: the state directory is pointed there, so none reads or
writes the developer's real stored result.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from mikemol.hooks import nemik_store

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

T0 = 1_000_000.0
SECONDS_IN_TWO_MINUTES = 120
SECONDS_IN_THREE_HOURS = 3 * 3600


def _queue(root: Path, repo: str, body: str = "{}") -> Path:
    """Write a repo's queue file under the fleet root.

    Returns:
        the queue path.

    """
    path = root / repo / ".claude" / "paths-forward.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(body, encoding="utf-8")
    return path


def _fresh(queues: nemik_store.Signature, output: str = "OK        r\n") -> nemik_store.Fresh:
    """Build a stored output.

    Returns:
        a successful result made at T0.

    """
    return nemik_store.Fresh(T0, queues, output, cpu_s=1.5)


def _signature(root: Path) -> nemik_store.Signature:
    """Read a signature that must be readable.

    Returns:
        the signature.

    """
    got = nemik_store.queue_signature(root)
    assert not isinstance(got, nemik_store.Unreadable)
    return got


def _state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the state directory under `tmp_path`."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))


def test_the_signature_names_each_repo_that_has_a_queue_and_reads_nothing(tmp_path: Path) -> None:
    """A repo without a queue file is not in the key; one with it carries size, mtime and inode."""
    _queue(tmp_path, "alpha", "abc")
    (tmp_path / "bare").mkdir()
    got = _signature(tmp_path)
    assert list(got) == ["alpha"]
    info = (tmp_path / "alpha" / ".claude" / "paths-forward.json").stat()
    assert got["alpha"] == [3, info.st_mtime_ns, info.st_ino]


def test_the_roots_own_queue_is_in_the_signature_and_a_change_to_it_moves_it(
    tmp_path: Path,
) -> None:
    """W4609: the fleet root is a workstream, so its own queue is keyed `OWN` and is watched."""
    _queue(tmp_path, "alpha")
    assert nemik_store.OWN not in _signature(tmp_path)
    own = tmp_path / ".claude" / "paths-forward.json"
    own.parent.mkdir()
    own.write_text("aaa", encoding="utf-8")
    before = _signature(tmp_path)
    assert list(before) == [nemik_store.OWN, "alpha"]
    own.write_text("bbbb", encoding="utf-8")
    assert _signature(tmp_path) != before
    own.unlink()
    assert nemik_store.OWN not in _signature(tmp_path)


def test_a_queue_that_appears_or_vanishes_changes_the_signature(tmp_path: Path) -> None:
    """The listing is part of the key, so a new or removed queue cannot read as unchanged."""
    first = _queue(tmp_path, "alpha")
    before = _signature(tmp_path)
    _queue(tmp_path, "beta")
    assert _signature(tmp_path) != before
    after_two = _signature(tmp_path)
    first.unlink()
    assert _signature(tmp_path) != after_two


def test_an_atomic_replace_changes_the_signature_even_at_the_same_size_and_time(
    tmp_path: Path,
) -> None:
    """The writer replaces the file; a new inode is a write even when size and mtime collide."""
    queue = _queue(tmp_path, "alpha", "aaa")
    before = _signature(tmp_path)
    stat = queue.stat()
    replacement = queue.with_name("replacement")
    replacement.write_text("bbb", encoding="utf-8")
    os.utime(replacement, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    replacement.replace(queue)
    after = _signature(tmp_path)
    assert after["alpha"][:2] == before["alpha"][:2]
    assert after != before


def test_a_root_that_cannot_be_listed_is_an_unreadable_key_and_not_an_empty_one(
    tmp_path: Path,
) -> None:
    """An empty key would match an empty stored one; an unreadable key matches nothing."""
    got = nemik_store.queue_signature(tmp_path / "nowhere")
    assert isinstance(got, nemik_store.Unreadable)
    assert "nowhere" in got.why
    assert not nemik_store.is_current(_fresh({}), got)


def test_a_file_among_the_repos_holds_no_queue_and_is_not_an_error(tmp_path: Path) -> None:
    """A stray file in the root, like a repo with no queue, cannot hold one: it is left out."""
    _queue(tmp_path, "alpha")
    (tmp_path / "heartbeat").write_text("x", encoding="utf-8")
    assert list(_signature(tmp_path)) == ["alpha"]


def test_a_queue_that_cannot_be_statted_makes_the_key_unreadable_and_not_a_shorter_one(
    tmp_path: Path,
) -> None:
    """Only absence means no queue: a permission error on one repo must not drop it from the key."""
    _queue(tmp_path, "alpha")
    sealed = _queue(tmp_path, "beta")
    sealed.parent.chmod(0)
    try:
        got = nemik_store.queue_signature(tmp_path)
    finally:
        sealed.parent.chmod(0o755)
    assert isinstance(got, nemik_store.Unreadable)
    assert "beta" in got.why


def test_a_key_is_current_only_when_it_was_read_and_equals_the_stored_one(tmp_path: Path) -> None:
    """Equal keys match; a different key, and an unreadable one, do not."""
    _queue(tmp_path, "alpha")
    key = _signature(tmp_path)
    assert nemik_store.is_current(_fresh(key), key)
    assert not nemik_store.is_current(_fresh({}), key)
    assert nemik_store.is_current(_fresh({}), {})
    assert not nemik_store.is_current(_fresh(key), nemik_store.Unreadable("x"))


def test_a_result_round_trips_through_the_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What is written is what is read, for both variants, and nothing is read before a write."""
    _state(tmp_path, monkeypatch)
    assert nemik_store.read_stored() == nemik_store.NoResult("no result has been stored")
    fresh = _fresh({"r": [1, 2, 3]}, "OK        r\n  Warning   W1     x\n")
    assert nemik_store.write_stored(fresh)
    assert nemik_store.read_stored() == fresh
    failed = nemik_store.Failed(T0, {"r": [1, 2, 3]}, "exited 3", cpu_s=0.5)
    assert nemik_store.write_stored(failed)
    assert nemik_store.read_stored() == failed


def test_a_malformed_stored_result_is_no_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every way the file can be wrong reads as no result, never as a clean or failed one."""
    _state(tmp_path, monkeypatch)
    path = nemik_store.result_path()
    path.parent.mkdir(parents=True)
    good = '"as_of": 1, "cpu_s": 0, "queues": {"r": [1, 2, 3]}'
    for body in (
        "not json",
        "[1]",
        "{}",
        "{" + good + "}",
        "{" + good + ', "kind": "fresh"}',
        "{" + good + ', "kind": "fresh", "output": 3}',
        "{" + good + ', "kind": "failed"}',
        "{" + good + ', "kind": "failed", "why": 3}',
        "{" + good + ', "kind": "other", "output": "", "why": ""}',
        '{"as_of": 1, "cpu_s": 0, "kind": "fresh", "output": "", "queues": []}',
        '{"as_of": 1, "cpu_s": 0, "kind": "fresh", "output": "", "queues": {"r": "x"}}',
        '{"as_of": 1, "cpu_s": 0, "kind": "fresh", "output": "", "queues": {"r": [1.5]}}',
        '{"as_of": "x", "cpu_s": 0, "kind": "fresh", "output": "", "queues": {}}',
        '{"as_of": 1, "cpu_s": "x", "kind": "fresh", "output": "", "queues": {}}',
    ):
        path.write_text(body, encoding="utf-8")
        assert isinstance(nemik_store.read_stored(), nemik_store.NoResult), body
    path.write_text("{" + good + ', "kind": "fresh", "output": "o"}', encoding="utf-8")
    assert nemik_store.read_stored() == nemik_store.Fresh(1.0, {"r": [1, 2, 3]}, "o", cpu_s=0.0)
    path.write_text("{" + good + ', "kind": "failed", "why": "w"}', encoding="utf-8")
    assert nemik_store.read_stored() == nemik_store.Failed(1.0, {"r": [1, 2, 3]}, "w", cpu_s=0.0)


def test_a_write_replaces_atomically_and_leaves_no_scratch_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The second write replaces the first, and only the result file is left in the store."""
    _state(tmp_path, monkeypatch)
    assert nemik_store.write_stored(_fresh({}, "first"))
    assert nemik_store.write_stored(_fresh({}, "second"))
    stored = nemik_store.read_stored()
    assert isinstance(stored, nemik_store.Fresh)
    assert stored.output == "second"
    assert [path.name for path in nemik_store.store_dir().iterdir()] == [nemik_store.RESULT]


def test_an_unwritable_store_reports_false_and_raises_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A state directory that is a file cannot hold the store; the write says so."""
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setenv("XDG_STATE_HOME", str(blocker))
    assert not nemik_store.write_stored(_fresh({}))
    assert isinstance(nemik_store.read_stored(), nemik_store.NoResult)


def test_the_store_and_lock_sit_in_one_directory_under_the_state_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The result and its lock are named files of one store directory."""
    _state(tmp_path, monkeypatch)
    home = tmp_path / "state" / "mikemol" / "nemik-check"
    assert nemik_store.store_dir() == home
    assert nemik_store.result_path() == home / "fleet.json"
    assert nemik_store.lock_path() == home / "fleet.lock"


def test_two_sessions_with_different_temp_directories_share_one_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each session has its own TMPDIR; the store must not follow it, or five sessions run five."""
    _state(tmp_path, monkeypatch)
    paths = []
    for name in ("session-a", "session-b"):
        monkeypatch.setenv("TMPDIR", str(tmp_path / name))
        paths.append((nemik_store.store_dir(), nemik_store.result_path(), nemik_store.lock_path()))
    assert paths[0] == paths[1]
    assert "session-a" not in str(paths[0])


def test_without_a_state_directory_the_store_is_under_the_home_local_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No XDG_STATE_HOME, or a relative one, means ~/.local/state, which every session shares."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    expected = tmp_path / "home" / ".local" / "state" / "mikemol" / "nemik-check"
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    assert nemik_store.store_dir() == expected
    monkeypatch.setenv("XDG_STATE_HOME", "relative/state")
    assert nemik_store.store_dir() == expected


def test_age_is_said_in_the_unit_that_fits_and_never_negative() -> None:
    """Seconds under a minute, minutes under an hour, hours after; a future stamp is zero."""
    assert nemik_store.age_text(T0, T0 + 5.9) == "5 s"
    assert nemik_store.age_text(T0, T0 + SECONDS_IN_TWO_MINUTES) == "2 min"
    assert nemik_store.age_text(T0, T0 + SECONDS_IN_THREE_HOURS) == "3 h"
    assert nemik_store.age_text(T0, T0 - 10) == "0 s"


def test_a_stamp_is_utc_iso_to_the_second() -> None:
    """The stamp is the instant in UTC, ending in Z."""
    assert nemik_store.stamp(0.0) == "1970-01-01T00:00:00Z"
