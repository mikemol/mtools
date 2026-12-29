# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `commit_kata`: a commit's outcome is read from HEAD and stated in one last line."""

from __future__ import annotations

import io
import os
import shutil
import threading
from pathlib import Path
from typing import TYPE_CHECKING, TextIO

from mikemol.expect import Having, That, holds, needed, present

from mikemol.hooks import commit_kata, runproc

if TYPE_CHECKING:
    import pytest

GIT = shutil.which("git") or "git"
WAYPOINT = "W832"
SUBJECT = "the subject line"
SHORT_SHA = 7
REFUSED_RC = 1
USAGE_RC = 2


def _git(root: Path, *args: str) -> str:
    """Run one git command in `root` as a fixed test identity.

    Returns:
        its stdout.

    """
    done = runproc.run([GIT, "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", *args])
    That(done.returncode).equals(0, done.stderr)
    return done.stdout


def _repo(root: Path) -> None:
    """Make a repository with one base commit holding a.txt, and an identity for later commits."""
    _git(root, "init", "-q", "-b", "main")
    _git(root, "config", "user.name", "t")
    _git(root, "config", "user.email", "t@t")
    (root / "a.txt").write_text("one\n", encoding="utf-8")
    _git(root, "add", ".")
    _git(root, "commit", "-q", "-m", "base")


def _refusing_hook(root: Path) -> None:
    """Install a pre-commit hook that refuses every commit and says why."""
    hook = root / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\necho 'the gate said no' >&2\nexit 1\n", encoding="utf-8")
    hook.chmod(0o755)


def _request(*paths: str) -> commit_kata.Request:
    """Build a request for `paths`.

    Returns:
        the request, with the default trailer.

    """
    return commit_kata.Request(waypoint=WAYPOINT, subject=SUBJECT, body="why", paths=paths)


def test_a_commit_that_lands_ends_with_committed_the_sha_and_the_subject(tmp_path: Path) -> None:
    """The last line names the repository, the short sha HEAD now has, and the subject."""
    _repo(tmp_path)
    (tmp_path / "a.txt").write_text("two\n", encoding="utf-8")
    out = io.StringIO()
    That(commit_kata.commit(tmp_path, _request("a.txt"), out)).equals(0)
    head = _git(tmp_path, "rev-parse", "HEAD").strip()
    last = out.getvalue().strip().splitlines()[-1]
    That(last).equals(f"COMMITTED {tmp_path.name} {head[:SHORT_SHA]} {SUBJECT} [no origin/main]")
    message = _git(tmp_path, "log", "-1", "--format=%B")
    Having(message).contains(f"Waypoint: {WAYPOINT}")
    Having(message).contains(commit_kata.DEFAULT_TRAILER)


def test_a_submission_names_the_waypoints_it_carries(tmp_path: Path) -> None:
    """W1586: a stack names every entry's waypoint in order, a single commit its one, else none."""
    stack = tmp_path / "stack.json"
    first = '{"waypoint": "W1", "subject": "s", "paths": ["a"]}'
    second = '{"waypoint": "W2", "subject": "s", "paths": ["b"]}'
    stack.write_text(f"[{first}, {second}]", encoding="utf-8")
    That(commit_kata.named_waypoints((tmp_path, stack), None)).equals("W1,W2")
    That(commit_kata.named_waypoints(None, (tmp_path, _request("a.txt")))).equals(WAYPOINT)
    holds(not commit_kata.named_waypoints(None, None))
    stack.write_text("not json", encoding="utf-8")
    holds(not commit_kata.named_waypoints((tmp_path, stack), None))


def test_the_waypoint_and_co_author_lines_are_one_trailer_block(tmp_path: Path) -> None:
    """W1590: git's own trailer parser sees the Waypoint line, not only a regex over the body."""
    _repo(tmp_path)
    (tmp_path / "a.txt").write_text("two\n", encoding="utf-8")
    That(commit_kata.commit(tmp_path, _request("a.txt"), io.StringIO())).equals(0)
    parsed = _git(tmp_path, "log", "-1", "--format=%(trailers:key=Waypoint,valueonly)")
    That(parsed.strip()).equals(WAYPOINT)


def test_a_refused_commit_ends_with_refused_and_head_has_not_moved(tmp_path: Path) -> None:
    """A gate that refuses is REFUSED with its status, its own words above, HEAD unchanged."""
    _repo(tmp_path)
    _refusing_hook(tmp_path)
    before = _git(tmp_path, "rev-parse", "HEAD").strip()
    (tmp_path / "a.txt").write_text("two\n", encoding="utf-8")
    out = io.StringIO()
    That(commit_kata.commit(tmp_path, _request("a.txt"), out)).equals(REFUSED_RC)
    lines = out.getvalue().strip().splitlines()
    Having(out.getvalue()).contains("the gate said no")
    needed(lines[-1].startswith(f"REFUSED {tmp_path.name} (rc={REFUSED_RC})"))
    Having(lines[-1]).contains(before[:SHORT_SHA])
    That(_git(tmp_path, "rev-parse", "HEAD").strip()).equals(before)


def test_exit_zero_over_an_unmoved_head_is_not_committed() -> None:
    """The case no gate output shows: success status, no new commit. Said, never inferred."""
    line = commit_kata.verdict(Path("/x/repo"), "a" * 40, "a" * 40, 0)
    needed(line.startswith("NOT COMMITTED repo"))
    Having(line).contains("HEAD did not move")


class _TooSlow:
    """A stand-in git child that never finishes inside the limit, and is killed."""

    def __init__(self, *_args: object, **_kwargs: object) -> None:
        self.killed = threading.Event()
        self.pid = 0

    def wait(self, timeout: float | None = None) -> int:
        # An untimed wait blocks until the kill, as a real child's does; a timed one runs on.
        if timeout is None:
            self.killed.wait()
        if self.killed.is_set():
            return -1
        raise runproc.TimeoutExpired(cmd="git", timeout=timeout or 0)

    def poll(self) -> int | None:
        # What the file handle looks at before it kills: a child not yet killed has no status.
        return -1 if self.killed.is_set() else None

    def kill(self) -> None:
        self.killed.set()


# ⚑ THE BOUND IS A COUNT OF LOOKS THE TEST CONTROLS, NOT A CLOCK (W2806, github-00): a mutant that
# makes the watch never give up (commitprogress "if stalled(seen, looks)" to "if False") would
# keep looking at this child until the runner's 120 s CPU cap killed the suite (measured: this
# module alone read 119.5 s under that mutant). Each look reads the child's two output files once
# through commit_kata.sized, so counting those calls counts looks. WHY 20: with
# MIKEMOL_COMMIT_STALL_LOOKS=2 the correct watch gives up after exactly _STALL_LOOKS = 2 looks
# (MEASURED: this child's tree reads no ticks and its files no bytes from the start, so every look
# is flat); 20 is the ceiling, ten times that, and the at-the-bound test below plants the passing
# case at exactly 2.
_STALL_LOOKS = 2
_MOST_LOOKS = 20
_FILES_PER_LOOK = 2


class _LookedTooLongError(BaseException):
    """The watch kept looking past the bound; a BaseException so no handler swallows it."""


class _CountedLooks:
    """commit_kata.sized, counted: fails the test once more than `most` looks were taken."""

    def __init__(self, most: int) -> None:
        self.most = most
        self.reads = 0

    @property
    def looks(self) -> int:
        """How many looks the watch has taken."""
        return self.reads // _FILES_PER_LOOK

    def __call__(self, handle: TextIO) -> int:
        self.reads += 1
        if self.looks > self.most:
            raise _LookedTooLongError
        return os.fstat(handle.fileno()).st_size


def test_a_gate_that_makes_no_progress_is_a_verdict_not_a_traceback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """mtools:W844, W1804: a stalled git reads NOT COMMITTED and names the phase, never raises."""
    monkeypatch.setattr("subprocess.Popen", _TooSlow)
    monkeypatch.setattr(commit_kata, "sized", _CountedLooks(_MOST_LOOKS))
    monkeypatch.setenv("MIKEMOL_COMMIT_STALL_LOOKS", str(_STALL_LOOKS))
    monkeypatch.setenv("MIKEMOL_COMMIT_LOOK_S", "0.01")
    done = commit_kata.run_git(["commit"])
    That(done.returncode).equals(commit_kata.TIMED_OUT)
    line = commit_kata.verdict(Path("/x/repo"), "a" * 40, "a" * 40, done.returncode)
    needed(line.startswith("NOT COMMITTED repo: stalled, no CPU and no output"))
    Having(line).contains("HEAD is still")


def test_a_stalled_git_is_given_up_on_in_exactly_the_looks_the_correct_watch_needs(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The passing case AT the bound: a ceiling of the 2 looks it takes still gives up.

    The bound cannot sit below what the real watch uses and fail the good path under load.
    """
    counted = _CountedLooks(_STALL_LOOKS)
    monkeypatch.setattr("subprocess.Popen", _TooSlow)
    monkeypatch.setattr(commit_kata, "sized", counted)
    monkeypatch.setenv("MIKEMOL_COMMIT_STALL_LOOKS", str(_STALL_LOOKS))
    monkeypatch.setenv("MIKEMOL_COMMIT_LOOK_S", "0.01")
    That(commit_kata.run_git(["commit"]).returncode).equals(commit_kata.TIMED_OUT)
    That(counted.looks).equals(_STALL_LOOKS)


def test_a_stalled_verdict_names_the_last_gate_phase_and_other_lines_are_untouched() -> None:
    """W1804: the NOT COMMITTED line says where the gate was; a COMMITTED line is not edited."""
    stalled = f"NOT COMMITTED repo: {commit_kata.STALLED} (no verdict); HEAD is still aaaaaaa"
    shown = "pre-commit: phase lint 100\npre-commit: phase bazel 200\n"
    said = commit_kata.with_phase(stalled, shown)
    Having(said).contains("stalled in gate phase bazel, no CPU and no output")
    That(commit_kata.with_phase(stalled, "").count("none marked")).equals(1)
    landed = "COMMITTED repo aaaaaaa subject [PUSHED]"
    That(commit_kata.with_phase(landed, shown)).equals(landed)


def test_a_new_file_is_added_and_committed_by_its_path(tmp_path: Path) -> None:
    """An untracked path is staged first, so a brand-new file lands in the commit."""
    _repo(tmp_path)
    (tmp_path / "new.txt").write_text("fresh\n", encoding="utf-8")
    out = io.StringIO()
    That(commit_kata.commit(tmp_path, _request("new.txt"), out)).equals(0)
    Having(_git(tmp_path, "show", "--stat", "--format=", "HEAD")).contains("new.txt")


def test_no_tracked_path_commits_nothing_and_does_not_sweep_in_what_is_staged(
    tmp_path: Path,
) -> None:
    """With no tracked pathspec the old kata ran `git commit --`, which commits all staged work."""
    _repo(tmp_path)
    (tmp_path / "staged.txt").write_text("keep out\n", encoding="utf-8")
    _git(tmp_path, "add", "staged.txt")
    before = _git(tmp_path, "rev-parse", "HEAD").strip()
    out = io.StringIO()
    code = commit_kata.commit(tmp_path, _request("does-not-exist.txt"), out)
    That(code).equals(commit_kata.EXIT_NOT_COMMITTED)
    needed(out.getvalue().startswith(f"NOT COMMITTED {tmp_path.name}"))
    That(_git(tmp_path, "rev-parse", "HEAD").strip()).equals(before)


def test_a_staged_deletion_is_committed_not_refused(tmp_path: Path) -> None:
    """`git rm` takes the path out of the index; it stays in the pathspec so the commit lands."""
    _repo(tmp_path)
    (tmp_path / "b.txt").write_text("gone soon\n", encoding="utf-8")
    _git(tmp_path, "add", "b.txt")
    _git(tmp_path, "commit", "-q", "-m", "b")
    _git(tmp_path, "rm", "-q", "b.txt")
    That(commit_kata.commit(tmp_path, _request("b.txt"), io.StringIO())).equals(0)
    That(_git(tmp_path, "show", "--name-status", "--format=", "HEAD").split()).equals(
        ["D", "b.txt"]
    )


def test_an_unstaged_deletion_is_committed_too(tmp_path: Path) -> None:
    """A file removed from the tree only is in the index and is committed as a deletion."""
    _repo(tmp_path)
    (tmp_path / "a.txt").unlink()
    That(commit_kata.commit(tmp_path, _request("a.txt"), io.StringIO())).equals(0)
    That(_git(tmp_path, "show", "--name-status", "--format=", "HEAD").split()).equals(
        ["D", "a.txt"]
    )


def test_a_path_in_neither_the_index_nor_head_is_still_untracked(tmp_path: Path) -> None:
    """The widening is HEAD only: a path git never saw stays out of the pathspec."""
    _repo(tmp_path)
    needed(commit_kata.tracked(tmp_path, "a.txt", commit_kata.run_git))
    holds(not commit_kata.tracked(tmp_path, "never.txt", commit_kata.run_git))


def test_a_modified_tracked_bazel_lock_rides_along(tmp_path: Path) -> None:
    """A bazel gate rewrites its own lock; a tracked, modified one joins the commit."""
    _repo(tmp_path)
    (tmp_path / commit_kata.LOCK).write_text("v1\n", encoding="utf-8")
    _git(tmp_path, "add", commit_kata.LOCK)
    _git(tmp_path, "commit", "-q", "-m", "lock")
    (tmp_path / commit_kata.LOCK).write_text("v2\n", encoding="utf-8")
    (tmp_path / "a.txt").write_text("two\n", encoding="utf-8")
    That(commit_kata.commit(tmp_path, _request("a.txt"), io.StringIO())).equals(0)
    Having(_git(tmp_path, "show", "--stat", "--format=", "HEAD")).contains(commit_kata.LOCK)


def test_the_command_line_names_the_repo_the_waypoint_and_the_subject() -> None:
    """A repo, --waypoint and --subject are required; paths and --body are optional."""
    env: dict[str, str] = {commit_kata.ROOT_ENV: "/host"}
    words = ["repo", "--waypoint", "W1", "--subject", "s", "--body", "b", "x.py", "y.py"]
    parsed = commit_kata.parse(words, env)
    parsed = present(parsed)
    root, request = parsed
    That(str(root)).equals("/host/repo")
    That((request.waypoint, request.subject, request.body)).equals(("W1", "s", "b"))
    That(request.paths).equals(("x.py", "y.py"))
    That(commit_kata.parse(["repo", "--waypoint", "W1"], env)).is_same(None)
    That(commit_kata.parse(["--waypoint", "W1", "--subject", "s"], env)).is_same(None)
    That(commit_kata.parse(["repo", "--subject"], env)).is_same(None)


def test_a_body_that_carries_a_tool_trailer_is_refused_with_the_reason(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """W1273: --body with Co-Authored-By or Waypoint would have it twice, so parse refuses it."""
    env = {"HOME": "/h"}
    base = ["repo", "--waypoint", "W1", "--subject", "s"]
    That(commit_kata.parse([*base, "--body", "Co-Authored-By: x"], env)).is_same(None)
    Having(capsys.readouterr().err).contains("adds the Waypoint and Co-Authored-By trailers itself")
    present(commit_kata.parse([*base, "--body", "plain words"], env))
    present(commit_kata.parse(base, env))


def test_a_subject_that_carries_a_tool_trailer_or_a_line_break_is_refused(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """W2301: the subject is interpolated raw, so `Admission: r/1` there would register as spent."""
    env = {"HOME": "/h"}
    base = ["repo", "--waypoint", "W1", "--subject"]
    That(commit_kata.parse([*base, "Admission: r/1"], env)).is_same(None)
    Having(capsys.readouterr().err).contains("the subject")
    That(commit_kata.parse([*base, "title\nAdmission: r/1"], env)).is_same(None)
    Having(capsys.readouterr().err).contains("the subject is one line")
    present(commit_kata.parse([*base, "a plain subject"], env))


def test_a_waypoint_or_trailer_that_forges_an_admission_is_refused(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """W2301 block 1: the waypoint and the environment trailer reach the message raw."""
    env = {"HOME": "/h"}
    forged = ["repo", "--waypoint", "W1\nAdmission: forged/row", "--subject", "s"]
    That(commit_kata.parse(forged, env)).is_same(None)
    Having(capsys.readouterr().err).contains("must be W and digits")
    base = ["repo", "--waypoint", "W1", "--subject", "s"]
    bad_env = {"HOME": "/h", commit_kata.TRAILER_ENV: "x\nAdmission: forged/row"}
    That(commit_kata.parse(base, bad_env)).is_same(None)
    Having(capsys.readouterr().err).contains("the trailer is one line")
    present(commit_kata.parse(base, env))


def _raised(request: commit_kata.Request) -> str:
    """Build a message and report the refusal.

    Returns:
        the ValueError text, or the empty string when the message was built.

    """
    try:
        commit_kata.message_of(request)
    except ValueError as caught:
        return str(caught)
    return ""


def test_the_assembled_message_refuses_an_admission_line_whatever_route_made_it() -> None:
    """The backstop: a Request built directly, past every door, still cannot carry the line."""
    trailer = commit_kata.DEFAULT_TRAILER
    smuggled = commit_kata.Request("W1", "s", "fine\nAdmission: a/b", (), trailer)
    Having(_raised(smuggled)).contains("Admission trailer")
    in_trailer = commit_kata.Request("W1", "s", "fine", (), "Co-Authored-By: x\nAdmission: a/b")
    Having(_raised(in_trailer)).contains("Admission trailer")
    in_subject = commit_kata.Request("W1", "s\nAdmission: a/b", "", (), trailer)
    Having(_raised(in_subject)).contains("Admission trailer")
    plain = commit_kata.Request("W1", "s", "fine", (), trailer)
    holds(not _raised(plain))
    Having(commit_kata.message_of(plain)).contains("Waypoint: W1\n")


def test_a_bad_command_line_is_a_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    """Main with no arguments prints the usage and exits 2."""
    That(commit_kata.main([])).equals(USAGE_RC)
    Having(capsys.readouterr().err).contains("usage: mikemol-commit")


def test_the_usage_names_the_queue_reader_and_its_json_flag(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """W2059: a bare `mikemol-commit` names --in-gate [--json], which a cold reader had missed."""
    That(commit_kata.main([])).equals(USAGE_RC)
    usage = capsys.readouterr().err
    Having(usage).contains("--in-gate [--json]")
    Having(usage).contains("key")


def test_an_unrecognised_flag_is_refused_not_taken_as_a_path(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """W2116: a mistyped `--subjct` used to become a path; now the parse refuses it, naming it."""
    good = ["repo", "--waypoint", "W1", "--subject", "s", "a.py"]
    present(commit_kata.parse(good, {}))
    That(commit_kata.parse([*good, "--subjct", "x"], {})).is_same(None)
    Having(capsys.readouterr().err).contains("unrecognised flag --subjct")


def test_a_stack_file_the_reader_rejects_is_refused_at_submit_with_its_reason(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """W2116: paperkit's shape, an entry body ending in Co-Authored-By, never enters the queue."""
    bad = tmp_path / "bad.json"
    bad.write_text(
        '[{"waypoint": "W1", "subject": "s", "body": "x\\n\\nCo-Authored-By: a", "paths": ["a"]}]',
        encoding="utf-8",
    )
    good = tmp_path / "good.json"
    good.write_text('[{"waypoint": "W1", "subject": "s", "paths": ["a"]}]', encoding="utf-8")
    That(commit_kata.unreadable_stack((tmp_path, good))).is_same(None)
    That(commit_kata.unreadable_stack(None)).is_same(None)
    That(commit_kata.main([str(tmp_path), "--stack", str(bad)])).equals(USAGE_RC)
    Having(capsys.readouterr().err).contains("Co-Authored-By")


def test_a_submit_time_refusal_emits_a_not_committed_verdict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W2128: the refusal at submit used to return with no emit; now its verdict line is shipped."""
    seen: list[str] = []

    def record(text: str, moments: object, waypoints: object, env: object) -> int:
        del moments, waypoints, env
        seen.append(text)
        return 0

    monkeypatch.setattr("mikemol.hooks.commit_kata._emit_stack", record)
    code = commit_kata.unordered(tmp_path / "repo", None, "k", {}, "first finding\nsecond finding")
    That(code).equals(commit_kata.EXIT_NOT_COMMITTED)
    That(seen).equals(["NOT COMMITTED repo: refused at submit: first finding\n"])


def test_a_repository_and_its_worktree_share_one_common_directory_and_a_plain_directory_has_none(
    tmp_path: Path,
) -> None:
    """The git common directory is absolute and shared with a worktree; no repository gives None."""
    repo = tmp_path / "repo"
    repo.mkdir()
    _repo(repo)
    tree = tmp_path / "tree"
    _git(repo, "worktree", "add", "-q", "-b", "side", str(tree))
    plain = tmp_path / "plain"
    plain.mkdir()
    shared = commit_kata.common_dir(repo)
    That(shared).equals((repo / ".git").resolve())
    That(commit_kata.common_dir(tree)).equals(shared)
    That(commit_kata.common_dir(plain)).is_same(None)
