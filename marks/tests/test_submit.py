# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Start and finish a run of a leased word: three checks, one write, a lost swap re-read."""

import inspect
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from mikemol.expect import Having, That, instance
from mikemol.procrun.proc import Completed, capture

from mikemol.marks import grant, guards, lease, reader, records, submit, writer

_COMMIT = "mikemol-commit"
_TREE = "a9cc431237348145c4970ef3469ab8d68b325445"
_OTHER_TREE = "b9cc431237348145c4970ef3469ab8d68b325445"
_LIMIT = 4.0
_BELOW = 0.5
_TWO = 2
_THREE = 3


def _git(where: Path, *args: str) -> str:
    argv = ["git", "-C", str(where), "-c", "user.name=t", "-c", "user.email=t@invalid", *args]
    done = capture(argv)
    That(done.returncode).equals(0)
    return done.stdout.strip()


@dataclass
class _Host:
    # The host's outside tools, as told, and how many update-ref writes still fail.
    bazel: int = 1
    losses: int = 0
    attempts: int = 0
    rival: records.Record | None = None
    root: Path | None = None

    def run(self, argv: Sequence[str], input_text: str) -> Completed:
        if argv[0] == "pgrep":
            return Completed(list(argv), self.bazel, "1 bazel test //x\n" * (1 - self.bazel), "")
        if argv[0] == _COMMIT:
            return Completed(list(argv), 0, "[]", "")
        if "update-ref" in argv:
            self.attempts += 1
            if self.losses:
                self.losses -= 1
                self._race()
                return Completed(list(argv), 1, "", "error: cannot lock ref")
        return writer.default_run(argv, input_text)

    def _race(self) -> None:
        # A rival writes while this write is in flight, so the swap is lost to a real newer mark.
        if self.rival is not None and self.root is not None:
            rival, self.rival = self.rival, None
            instance(writer.write(self.root, rival), writer.Written)


def _tools() -> guards.Tools:
    return guards.Tools(_COMMIT, lambda: _BELOW, _LIMIT)


@dataclass(frozen=True)
class _World:
    root: Path
    repo: Path
    base: str
    word: str
    submit: lease.Submit


def _world(tmp_path: Path, host: _Host) -> _World:
    origin = tmp_path / "origin.git"
    origin.mkdir()
    _git(origin, "init", "--bare", "-b", "main")
    root = tmp_path / "root"
    repo = root / "mtools"
    repo.mkdir(parents=True)
    _git(repo, "init", "-b", "main")
    (repo / ".claude").mkdir()
    (repo / ".claude" / "paths-forward.json").write_text("{}")
    _git(repo, "commit", "--allow-empty", "-m", "base")
    _git(repo, "remote", "add", "origin", str(origin))
    _git(repo, "push", "origin", "main")
    base = _git(repo, "rev-parse", "HEAD")
    entries = (records.Entry("W4568", base),)
    draft = grant.Draft(
        "mtools", "W4568", "refs/heads/main", _TREE, "mtools", base, entries, ("pre_gate", "gate")
    )
    host.root = root
    granted = instance(grant.grant(root, draft, _tools(), host.run), writer.Written)
    asked = lease.Submit("mtools", base, "refs/heads/main", _TREE, entries)
    return _World(root, repo, base, granted.commit, asked)


def _marks(world: _World) -> list[records.Record]:
    read = reader.read(world.root, "mtools", 64)
    found = instance(read, reader.Listed)
    return [mark.record for mark in found.marks if isinstance(mark, reader.Mark)]


def _runs(world: _World) -> list[tuple[str, str]]:
    return [(m.run, m.status) for m in _marks(world) if isinstance(m, records.RunMark)]


def _target(started: submit.Started) -> submit.Target:
    return submit.Target(started.repo, started.word, started.run)


def _start(world: _World, host: _Host, name: str = "pre_gate") -> submit.Started | lease.Refused:
    return submit.start(submit.Ask(world.root, "mtools", world.submit, name, _tools()), host.run)


def test_a_run_starts_with_one_started_mark_naming_the_word_the_run_and_the_commits(
    tmp_path: Path,
) -> None:
    """W4568: every check clear writes started for this word, run and submit, before any bazel."""
    host = _Host()
    world = _world(tmp_path, host)
    started = instance(_start(world, host), submit.Started)
    That((started.word, started.run)).equals((world.word, "pre_gate"))
    That(started.submit).equals((world.base,))
    newest = _marks(world)[0]
    That(newest).equals(records.RunMark("mtools", world.word, "pre_gate", (world.base,), "started"))


def test_a_run_starts_once_and_the_second_start_is_refused_as_already_started(
    tmp_path: Path,
) -> None:
    """W4568: the next submit of the same word and run reads started and is refused."""
    host = _Host()
    world = _world(tmp_path, host)
    instance(_start(world, host), submit.Started)
    again = instance(_start(world, host), lease.Refused)
    That(again.field).equals("run")
    Having(again.why).contains("already started")
    That(_runs(world)).equals([("pre_gate", "started")])


def test_a_submit_that_is_not_what_the_word_granted_writes_no_mark(tmp_path: Path) -> None:
    """W4568: the lease check refuses first, naming the field, and the marks are unchanged."""
    host = _Host()
    world = _world(tmp_path, host)
    other = replace(world.submit, tree=_OTHER_TREE)
    refused = submit.start(submit.Ask(world.root, "mtools", other, "pre_gate", _tools()), host.run)
    That(instance(refused, lease.Refused).field).equals("tree")
    That(_runs(world)).equals([])


def test_a_guard_held_writes_no_mark_and_names_the_guard(tmp_path: Path) -> None:
    """W4568: a bazel process refuses the start as guard bazel_processes."""
    host = _Host()
    world = _world(tmp_path, host)
    host.bazel = 0
    refused = instance(_start(world, host), lease.Refused)
    That(refused.field).equals("guard bazel_processes")
    That(_runs(world)).equals([])


def test_a_later_run_waits_for_the_previous_pass_and_finish_writes_the_result(
    tmp_path: Path,
) -> None:
    """W4568: gate is refused as previous until pre_gate has passed, then it starts."""
    host = _Host()
    world = _world(tmp_path, host)
    started = instance(_start(world, host), submit.Started)
    early = instance(_start(world, host, "gate"), lease.Refused)
    That(early.field).equals("previous")
    instance(submit.finish(world.root, _target(started), "passed", host.run), writer.Written)
    instance(_start(world, host, "gate"), submit.Started)
    That(_runs(world)).equals(
        [("gate", "started"), ("pre_gate", "passed"), ("pre_gate", "started")]
    )


def test_a_failed_run_leaves_the_word_spent_and_a_status_outside_the_two_is_refused(
    tmp_path: Path,
) -> None:
    """W4568: failed does not admit the next run, and finish accepts only passed or failed."""
    host = _Host()
    world = _world(tmp_path, host)
    started = instance(_start(world, host), submit.Started)
    bad = instance(submit.finish(world.root, _target(started), "started", host.run), lease.Refused)
    That(bad.field).equals("status")
    instance(submit.finish(world.root, _target(started), "failed", host.run), writer.Written)
    stuck = instance(_start(world, host, "gate"), lease.Refused)
    That(stuck.field).equals("previous")
    Having(stuck.why).contains("is failed, not passed")


def test_a_lost_swap_is_read_again_and_written_once_more(tmp_path: Path) -> None:
    """W4568: an unrelated newer mark makes the swap lose; the retry re-reads and lands."""
    host = _Host()
    world = _world(tmp_path, host)
    host.losses = 1
    host.attempts = 0
    host.rival = records.Ruling("mtools", "W4568", "an unrelated ruling")
    instance(_start(world, host), submit.Started)
    That(host.attempts).equals(_TWO)
    That(_runs(world)).equals([("pre_gate", "started")])


def test_a_rival_started_that_wins_the_swap_refuses_the_retry(tmp_path: Path) -> None:
    """W4568: the rival's started is read on the retry, so this run is refused, not doubled."""
    host = _Host()
    world = _world(tmp_path, host)
    host.losses = 1
    host.rival = records.RunMark("mtools", world.word, "pre_gate", (world.base,), "started")
    refused = instance(_start(world, host), lease.Refused)
    Having(refused.why).contains("already started")
    That(_runs(world)).equals([("pre_gate", "started")])


def test_a_write_that_always_fails_is_tried_a_count_of_times_and_then_refused(
    tmp_path: Path,
) -> None:
    """W4568: three attempts, then a refusal saying so and why, never a wait."""
    host = _Host()
    world = _world(tmp_path, host)
    host.losses = _THREE + _TWO
    host.attempts = 0
    refused = instance(_start(world, host), lease.Refused)
    That(refused.field).equals("run")
    Having(refused.why).contains(f"not written after {_THREE} tries")
    Having(refused.why).contains("cannot lock ref")
    That(host.attempts).equals(_THREE)
    That(_runs(world)).equals([])


def test_finish_records_the_commits_the_started_mark_recorded_not_any_the_caller_names(
    tmp_path: Path,
) -> None:
    """W4568: the result mark carries the started mark's commits; a Target has no field for them."""
    host = _Host()
    world = _world(tmp_path, host)
    started = instance(_start(world, host), submit.Started)
    instance(submit.finish(world.root, _target(started), "passed", host.run), writer.Written)
    newest = _marks(world)[0]
    That(newest).equals(records.RunMark("mtools", world.word, "pre_gate", (world.base,), "passed"))
    That(sorted(inspect.signature(submit.Target).parameters)).equals(["repo", "run", "word"])


def test_a_finish_with_no_start_is_refused_naming_the_run_and_writes_no_mark(
    tmp_path: Path,
) -> None:
    """W4568: a run that never started has no newest started mark, so finish refuses it."""
    host = _Host()
    world = _world(tmp_path, host)
    ghost = submit.Target("mtools", world.word, "pre_gate")
    refused = instance(submit.finish(world.root, ghost, "passed", host.run), lease.Refused)
    That(refused.field).equals("run")
    Having(refused.why).contains("not started")
    That(_runs(world)).equals([])


def test_a_second_finish_is_refused_because_the_newest_mark_is_no_longer_started(
    tmp_path: Path,
) -> None:
    """W4568: a double finish cannot turn failed into passed, and it names the run."""
    host = _Host()
    world = _world(tmp_path, host)
    started = instance(_start(world, host), submit.Started)
    instance(submit.finish(world.root, _target(started), "failed", host.run), writer.Written)
    again = instance(submit.finish(world.root, _target(started), "passed", host.run), lease.Refused)
    That(again.field).equals("run")
    Having(again.why).contains("is failed, not started")
    That(_runs(world)).equals([("pre_gate", "failed"), ("pre_gate", "started")])


def test_a_finish_that_loses_the_swap_reads_again_and_writes_once_more(tmp_path: Path) -> None:
    """W4568: an unrelated newer mark makes the passed write lose; the retry lands it."""
    host = _Host()
    world = _world(tmp_path, host)
    started = instance(_start(world, host), submit.Started)
    host.losses = 1
    host.attempts = 0
    host.rival = records.Ruling("mtools", "W4568", "an unrelated ruling")
    instance(submit.finish(world.root, _target(started), "passed", host.run), writer.Written)
    That(host.attempts).equals(_TWO)
    That(_runs(world)).equals([("pre_gate", "passed"), ("pre_gate", "started")])


def test_a_finish_whose_write_always_fails_is_tried_a_count_of_times_then_refused(
    tmp_path: Path,
) -> None:
    """W4568: three attempts, then a refusal naming the run, the status and why, never a wait."""
    host = _Host()
    world = _world(tmp_path, host)
    started = instance(_start(world, host), submit.Started)
    host.losses = _THREE + _TWO
    host.attempts = 0
    refused = instance(
        submit.finish(world.root, _target(started), "passed", host.run), lease.Refused
    )
    That(refused.field).equals("run")
    Having(refused.why).contains(f"passed mark was not written after {_THREE} tries")
    Having(refused.why).contains("cannot lock ref")
    That(host.attempts).equals(_THREE)
    That(_runs(world)).equals([("pre_gate", "started")])
