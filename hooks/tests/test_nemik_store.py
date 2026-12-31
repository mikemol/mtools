# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The stored fleet result: its stat key, its round trip, its place and its age (W4342).

⚑ EVERY WITNESS RUNS UNDER `tmp_path`: the state directory is pointed there, so none reads or
writes the developer's real stored result.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import TYPE_CHECKING

from mikemol.expect import Having, That, holds, instance, needed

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
    return instance(nemik_store.queue_signature(root), dict)


def _state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Point the state directory under `tmp_path`."""
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))


def test_the_signature_names_each_repo_that_has_a_queue_and_reads_nothing(tmp_path: Path) -> None:
    """A repo without a queue file is not in the key; one with it carries size, mtime and inode."""
    _queue(tmp_path, "alpha", "abc")
    (tmp_path / "bare").mkdir()
    got = _signature(tmp_path)
    That(list(got)).equals(["alpha"])
    info = (tmp_path / "alpha" / ".claude" / "paths-forward.json").stat()
    That(got["alpha"]).equals([3, info.st_mtime_ns, info.st_ino])


def test_the_roots_own_queue_is_in_the_signature_and_a_change_to_it_moves_it(
    tmp_path: Path,
) -> None:
    """W4609: the fleet root is a workstream, so its own queue is keyed `OWN` and is watched."""
    _queue(tmp_path, "alpha")
    Having(_signature(tmp_path)).lacks(nemik_store.OWN)
    own = tmp_path / ".claude" / "paths-forward.json"
    own.parent.mkdir()
    own.write_text("aaa", encoding="utf-8")
    before = _signature(tmp_path)
    That(list(before)).equals([nemik_store.OWN, "alpha"])
    own.write_text("bbbb", encoding="utf-8")
    That(_signature(tmp_path)).not_equals(before)
    own.unlink()
    Having(_signature(tmp_path)).lacks(nemik_store.OWN)


def test_a_queue_that_appears_or_vanishes_changes_the_signature(tmp_path: Path) -> None:
    """The listing is part of the key, so a new or removed queue cannot read as unchanged."""
    first = _queue(tmp_path, "alpha")
    before = _signature(tmp_path)
    _queue(tmp_path, "beta")
    That(_signature(tmp_path)).not_equals(before)
    after_two = _signature(tmp_path)
    first.unlink()
    That(_signature(tmp_path)).not_equals(after_two)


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
    That(after["alpha"][:2]).equals(before["alpha"][:2])
    That(after).not_equals(before)


def test_a_root_that_cannot_be_listed_is_an_unreadable_key_and_not_an_empty_one(
    tmp_path: Path,
) -> None:
    """An empty key would match an empty stored one; an unreadable key matches nothing."""
    got = nemik_store.queue_signature(tmp_path / "nowhere")
    got = instance(got, nemik_store.Unreadable)
    Having(got.why).contains("nowhere")
    holds(not nemik_store.is_current(_fresh({}), got))


def test_a_file_among_the_repos_holds_no_queue_and_is_not_an_error(tmp_path: Path) -> None:
    """A stray file in the root, like a repo with no queue, cannot hold one: it is left out."""
    _queue(tmp_path, "alpha")
    (tmp_path / "heartbeat").write_text("x", encoding="utf-8")
    That(list(_signature(tmp_path))).equals(["alpha"])


@dataclass(frozen=True)
class _Child:
    """A listed child of the fleet root, as `os.scandir` would hand it over."""

    name: str
    link: bool

    def is_symlink(self) -> bool:
        """Say whether the listing reports a link.

        Returns:
            the flag the test set.

        """
        return self.link


def test_a_child_listed_as_a_link_holding_a_queue_is_left_out_of_the_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W4979: a bazel link reaches a queue it does not own; the listing is faked."""
    _queue(tmp_path, "alpha")
    _queue(tmp_path, "bazel-alpha")
    children = [_Child("alpha", link=False), _Child("bazel-alpha", link=True)]

    def listing(_root: object) -> list[_Child]:
        return children

    monkeypatch.setattr("os.scandir", listing)
    That(list(_signature(tmp_path))).equals(["alpha"])


def test_a_dot_named_child_holding_a_queue_is_left_out_of_the_key(tmp_path: Path) -> None:
    """W4979: a stacks or worktree folder holds a queue by reach: it is no workstream."""
    _queue(tmp_path, "alpha")
    _queue(tmp_path, ".nemik-stacks")
    That(list(_signature(tmp_path))).equals(["alpha"])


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
    got = instance(got, nemik_store.Unreadable)
    Having(got.why).contains("beta")


def test_a_key_is_current_only_when_it_was_read_and_equals_the_stored_one(tmp_path: Path) -> None:
    """Equal keys match; a different key, and an unreadable one, do not."""
    _queue(tmp_path, "alpha")
    key = _signature(tmp_path)
    needed(nemik_store.is_current(_fresh(key), key))
    holds(not nemik_store.is_current(_fresh({}), key))
    needed(nemik_store.is_current(_fresh({}), {}))
    holds(not nemik_store.is_current(_fresh(key), nemik_store.Unreadable("x")))


def test_a_result_round_trips_through_the_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """What is written is what is read, for both variants, and nothing is read before a write."""
    _state(tmp_path, monkeypatch)
    That(nemik_store.read_stored(tmp_path)).equals(
        nemik_store.NoResult("no result has been stored")
    )
    fresh = _fresh({"r": [1, 2, 3]}, "OK        r\n  Warning   W1     x\n")
    needed(nemik_store.write_stored(fresh, tmp_path))
    That(nemik_store.read_stored(tmp_path)).equals(fresh)
    failed = nemik_store.Failed(T0, {"r": [1, 2, 3]}, "exited 3", cpu_s=0.5)
    needed(nemik_store.write_stored(failed, tmp_path))
    That(nemik_store.read_stored(tmp_path)).equals(failed)


def test_a_result_for_another_root_leaves_the_first_roots_result_as_it_was(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W4874: a refresh over a repo taken for the fleet writes its own file, not the fleet's."""
    _state(tmp_path, monkeypatch)
    fleet, repo = tmp_path / "fleet", tmp_path / "fleet" / "nemik"
    repo.mkdir(parents=True)
    first = _fresh({"alpha": [1, 2, 3]}, "OK        alpha\n")
    needed(nemik_store.write_stored(first, fleet))
    needed(nemik_store.write_stored(nemik_store.Failed(T0, {}, "exited 3", cpu_s=0.5), repo))
    That(nemik_store.read_stored(fleet)).equals(first)
    That(nemik_store.result_path(repo)).not_equals(nemik_store.result_path(fleet))


def test_one_root_spelled_two_ways_is_one_key(tmp_path: Path) -> None:
    """W4874, the host's condition: the key is the RESOLVED root, so a spelling splits nothing."""
    (tmp_path / "sub").mkdir()
    That(nemik_store.result_path(tmp_path / "sub" / "..")).equals(nemik_store.result_path(tmp_path))


def test_the_record_names_the_root_it_was_read_over(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W4874: the stored record carries the resolved root beside its digest."""
    _state(tmp_path, monkeypatch)
    needed(nemik_store.write_stored(_fresh({}), tmp_path))
    record: object = json.loads(nemik_store.result_path(tmp_path).read_text(encoding="utf-8"))
    That(str(instance(record, dict)["root"])).equals(str(tmp_path.resolve()))


def test_a_kept_failure_and_the_session_id_round_trip_with_the_finished_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W4874: the failure rides on the Fresh it did not replace, and a result names its caller."""
    _state(tmp_path, monkeypatch)
    failure = nemik_store.Failure(T0 + 5, "sess-2", "exited 3")
    kept = nemik_store.Fresh(T0, {"r": [1, 2, 3]}, "o", cpu_s=0.5, caller="sess-1", failure=failure)
    needed(nemik_store.write_stored(kept, tmp_path))
    That(nemik_store.read_stored(tmp_path)).equals(kept)
    failed = nemik_store.Failed(T0, {}, "w", cpu_s=0.5, caller="sess-3")
    needed(nemik_store.write_stored(failed, tmp_path))
    That(nemik_store.read_stored(tmp_path)).equals(failed)


def test_a_malformed_kept_failure_is_dropped_and_the_finished_result_still_reads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A failure record that is not one reads as none; it never turns the result into no result."""
    _state(tmp_path, monkeypatch)
    path = nemik_store.result_path(tmp_path)
    path.parent.mkdir(parents=True)
    good = '"as_of": 1, "cpu_s": 0, "queues": {}, "kind": "fresh", "output": "o"'
    for kept in (
        '"failure": 3',
        '"failure": {"as_of": "x", "caller": "", "why": "w"}',
        '"failure": {}',
    ):
        path.write_text("{" + good + ", " + kept + "}", encoding="utf-8")
        got = instance(nemik_store.read_stored(tmp_path), nemik_store.Fresh, kept)
        That(got.failure).equals(nemik_store.NoFailure())


def test_a_malformed_stored_result_is_no_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every way the file can be wrong reads as no result, never as a clean or failed one."""
    _state(tmp_path, monkeypatch)
    path = nemik_store.result_path(tmp_path)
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
        instance(nemik_store.read_stored(tmp_path), nemik_store.NoResult, body)
    path.write_text("{" + good + ', "kind": "fresh", "output": "o"}', encoding="utf-8")
    That(nemik_store.read_stored(tmp_path)).equals(
        nemik_store.Fresh(1.0, {"r": [1, 2, 3]}, "o", cpu_s=0.0)
    )
    path.write_text("{" + good + ', "kind": "failed", "why": "w"}', encoding="utf-8")
    That(nemik_store.read_stored(tmp_path)).equals(
        nemik_store.Failed(1.0, {"r": [1, 2, 3]}, "w", cpu_s=0.0)
    )


def test_a_write_replaces_atomically_and_leaves_no_scratch_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The second write replaces the first, and only the result file is left in the store."""
    _state(tmp_path, monkeypatch)
    needed(nemik_store.write_stored(_fresh({}, "first"), tmp_path))
    needed(nemik_store.write_stored(_fresh({}, "second"), tmp_path))
    stored = nemik_store.read_stored(tmp_path)
    stored = instance(stored, nemik_store.Fresh)
    That(stored.output).equals("second")
    That([path.name for path in nemik_store.store_dir().iterdir()]).equals(
        [nemik_store.result_path(tmp_path).name]
    )


def test_an_unwritable_store_reports_false_and_raises_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A state directory that is a file cannot hold the store; the write says so."""
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setenv("XDG_STATE_HOME", str(blocker))
    holds(not nemik_store.write_stored(_fresh({}), tmp_path))
    instance(nemik_store.read_stored(tmp_path), nemik_store.NoResult)


def test_the_store_and_lock_sit_in_one_directory_under_the_state_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The result and its lock are named files of one store directory."""
    _state(tmp_path, monkeypatch)
    home = tmp_path / "state" / "mikemol" / "nemik-check"
    That(nemik_store.store_dir()).equals(home)
    That(nemik_store.result_path(tmp_path).parent).equals(home)
    Having(nemik_store.result_path(tmp_path).name).contains("fleet-")
    That(nemik_store.lock_path()).equals(home / "fleet.lock")


def test_two_sessions_with_different_temp_directories_share_one_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each session has its own TMPDIR; the store must not follow it, or five sessions run five."""
    _state(tmp_path, monkeypatch)
    paths = []
    for name in ("session-a", "session-b"):
        monkeypatch.setenv("TMPDIR", str(tmp_path / name))
        paths.append(
            (nemik_store.store_dir(), nemik_store.result_path(tmp_path), nemik_store.lock_path())
        )
    That(paths[0]).equals(paths[1])
    Having(str(paths[0])).lacks("session-a")


def test_without_a_state_directory_the_store_is_under_the_home_local_state(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No XDG_STATE_HOME, or a relative one, means ~/.local/state, which every session shares."""
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    expected = tmp_path / "home" / ".local" / "state" / "mikemol" / "nemik-check"
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    That(nemik_store.store_dir()).equals(expected)
    monkeypatch.setenv("XDG_STATE_HOME", "relative/state")
    That(nemik_store.store_dir()).equals(expected)


def test_age_is_said_in_the_unit_that_fits_and_never_negative() -> None:
    """Seconds under a minute, minutes under an hour, hours after; a future stamp is zero."""
    That(nemik_store.age_text(T0, T0 + 5.9)).equals("5 s")
    That(nemik_store.age_text(T0, T0 + SECONDS_IN_TWO_MINUTES)).equals("2 min")
    That(nemik_store.age_text(T0, T0 + SECONDS_IN_THREE_HOURS)).equals("3 h")
    That(nemik_store.age_text(T0, T0 - 10)).equals("0 s")


def test_a_stamp_is_utc_iso_to_the_second() -> None:
    """The stamp is the instant in UTC, ending in Z."""
    That(nemik_store.stamp(0.0)).equals("1970-01-01T00:00:00Z")
