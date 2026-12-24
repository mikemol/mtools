# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for the shared git post-commit, run against a DECOY repository in tmp_path.

The shell hook (substrate's `.githooks/post-commit`) is the specification. ⚑ Every GIT_* variable
is removed first, so nothing inherited can point a probe at a real repository, and
GIT_CEILING_DIRECTORIES stops a non-repository probe from discovering one above tmp_path.
"""

from __future__ import annotations

import os
import shutil
import time
from pathlib import Path

import pytest
from mikemol.expect import Having, That, holds, needed, present

from mikemol.hooks import runproc
from mikemol.hooks.githook_post_commit import (
    GUARD,
    HEADER,
    MARKER,
    GitUnavailableError,
    advisory,
    folded,
    in_flight,
    main,
    run_git,
)

_REPO_HOOK = Path(__file__).parent.parent.parent / ".githooks" / "post-commit"


def _g(*args: str) -> str:
    """Run the real git (resolved, not by partial path) and fail loudly.

    Returns:
        git's stdout.

    """
    git = shutil.which("git")
    if git is None:
        pytest.skip("git is not installed")
    done = runproc.run([git, *args])
    That(done.returncode).equals(0, done.stderr)
    return done.stdout


def _clean_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove inherited GIT_* variables and fence repository discovery at tmp_path."""
    for name in [name for name in os.environ if name.startswith("GIT_")]:
        monkeypatch.delenv(name)
    monkeypatch.delenv(GUARD, raising=False)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))


def _decoy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Build a decoy repository holding one commit, and work inside it.

    Returns:
        the repository's root.

    """
    _clean_env(tmp_path, monkeypatch)
    repo = tmp_path / "decoy"
    repo.mkdir()
    monkeypatch.chdir(repo)
    _g("init", "--quiet")
    _g("config", "user.name", "Decoy")
    _g("config", "user.email", "decoy@example.invalid")
    _g("commit", "--quiet", "--allow-empty", "-m", "first")
    return repo


def _message() -> str:
    """Read the tip's commit message in the current directory.

    Returns:
        the message.

    """
    return _g("log", "-1", "--format=%B")


def _local(repo: Path, body: str, *, executable: bool = True) -> None:
    """Write the repo's post-commit.local."""
    (repo / ".githooks").mkdir(exist_ok=True)
    hook = repo / ".githooks" / "post-commit.local"
    hook.write_text("#!/usr/bin/env bash\n" + body, encoding="utf-8")
    hook.chmod(0o755 if executable else 0o644)


def test_a_commit_gains_the_marker_and_the_header(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """After a commit, main amends the tip so its message carries the marker, and prints it."""
    _decoy(tmp_path, monkeypatch)
    That(main()).equals(0)
    message = _message()
    needed(message.startswith("first\n"))
    Having(message).contains(f"{MARKER}:\n    {HEADER}")
    Having(capsys.readouterr().out).contains(HEADER)


def test_the_amend_leaves_other_staged_work_staged_and_out_of_the_tip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A file staged by someone else stays staged: the amend rewrites the message only (W1437)."""
    repo = _decoy(tmp_path, monkeypatch)
    (repo / "peer.txt").write_text("not this commit's\n", encoding="utf-8")
    _g("add", "peer.txt")
    That(main()).equals(0)
    Having(_g("show", "--name-only", "--format=", "HEAD")).lacks("peer.txt")
    That(_g("diff", "--cached", "--name-only").split()).equals(["peer.txt"])


def test_the_local_hooks_output_is_folded_into_the_message(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """post-commit.local's stdout becomes the advisory body beneath the marker."""
    repo = _decoy(tmp_path, monkeypatch)
    _local(repo, "echo grounding: 3 findings\n")
    That(main()).equals(0)
    Having(_message()).contains("    grounding: 3 findings")


def test_a_failing_local_hook_is_recorded_not_hidden(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A post-commit.local that exits 4 still gets the marker, and the advisory says it failed."""
    repo = _decoy(tmp_path, monkeypatch)
    _local(repo, "echo partial\nexit 4\n")
    That(main()).equals(0)
    message = _message()
    Having(message).contains("    partial")
    Having(message).contains("post-commit.local FAILED (exit 4)")


def test_a_second_run_does_not_append_twice(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Idempotent: a tip that already carries the marker is left alone."""
    _decoy(tmp_path, monkeypatch)
    That(main()).equals(0)
    once = _message()
    That(main()).equals(0)
    That(_message()).equals(once)
    That(once.count(MARKER)).equals(1)


def test_an_operation_in_flight_prints_but_does_not_amend(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """With MERGE_HEAD present, the advisory prints and the commit is not rewritten."""
    repo = _decoy(tmp_path, monkeypatch)
    (repo / ".git" / "MERGE_HEAD").write_text("0" * 40 + "\n", encoding="utf-8")
    That(main()).equals(0)
    Having(_message()).lacks(MARKER)
    Having(capsys.readouterr().out).contains(HEADER)


def test_the_amends_own_refire_does_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """With the guard variable set, main prints nothing and writes nothing."""
    _decoy(tmp_path, monkeypatch)
    monkeypatch.setenv(GUARD, "1")
    That(main()).equals(0)
    Having(_message()).lacks(MARKER)
    holds(not capsys.readouterr().out)


def test_outside_a_repository_nothing_is_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Not in a repository: exit 1, the reason on stderr, nothing on stdout, no file created."""
    _clean_env(tmp_path, monkeypatch)
    bare = tmp_path / "not-a-repo"
    bare.mkdir()
    monkeypatch.chdir(bare)
    That(main()).equals(1)
    seen = capsys.readouterr()
    Having(seen.err).contains("not in a git repository")
    holds(not seen.out)
    holds(not list(bare.iterdir()))


def test_a_failed_amend_is_reported_not_swallowed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """An index.lock makes git refuse the amend: exit 1, the failure on stderr, no marker."""
    repo = _decoy(tmp_path, monkeypatch)
    (repo / ".git" / "index.lock").touch()
    That(main()).equals(1)
    Having(capsys.readouterr().err).contains("amend FAILED")
    Having(_message()).lacks(MARKER)


def test_no_git_on_path_is_reported(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Without git on PATH, main exits 1 and says why, rather than skipping silently."""
    _decoy(tmp_path, monkeypatch)
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    That(main()).equals(1)
    Having(capsys.readouterr().err).contains("no git on PATH")


def test_run_git_returns_a_result_and_raises_without_git(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """run_git returns the result whatever its status, and raises when git is absent."""
    _decoy(tmp_path, monkeypatch)
    That(run_git("rev-parse", "--git-dir").returncode).equals(0)
    That(run_git("no-such-subcommand").returncode).not_equals(0)
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    with pytest.raises(GitUnavailableError):
        run_git("rev-parse", "--git-dir")


def test_the_hook_never_pushes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """With a remote configured, a post-commit run leaves the remote without any ref."""
    _decoy(tmp_path, monkeypatch)
    remote = tmp_path / "remote.git"
    _g("init", "--quiet", "--bare", str(remote))
    _g("remote", "add", "origin", str(remote))
    That(main()).equals(0)
    holds(not _g("-C", str(remote), "for-each-ref"))
    Having(_message()).contains(MARKER)


def test_in_flight_names_the_first_marker(tmp_path: Path) -> None:
    """in_flight is None for a clean git dir and names a present marker otherwise."""
    That(in_flight(tmp_path)).is_same(None)
    (tmp_path / "REVERT_HEAD").touch()
    That(in_flight(tmp_path)).equals("REVERT_HEAD")


def test_index_lock_is_not_an_in_flight_marker(tmp_path: Path) -> None:
    """Unlike pre-push, post-commit does not treat index.lock as in flight (the shell did not)."""
    (tmp_path / "index.lock").touch()
    That(in_flight(tmp_path)).is_same(None)


def test_advisory_is_the_header_alone_without_a_local_hook(tmp_path: Path) -> None:
    """With no post-commit.local, or a non-executable one, the advisory is just the header."""
    That(advisory(tmp_path)).equals(HEADER)
    _local(tmp_path, "echo ignored\n", executable=False)
    That(advisory(tmp_path)).equals(HEADER)


def test_advisory_appends_the_local_hooks_stdout(tmp_path: Path) -> None:
    """An executable post-commit.local's stdout follows the header, trailing newlines trimmed."""
    _local(tmp_path, "printf 'one\\ntwo\\n\\n'\n")
    That(advisory(tmp_path)).equals(f"{HEADER}\none\ntwo")


def test_folded_indents_the_advisory_under_the_marker() -> None:
    """The marker follows the message after a blank line, and each advisory line is indented."""
    That(folded("subject\n\n", "a\nb")).equals(f"subject\n\n{MARKER}:\n    a\n    b\n")


def _pushing_decoy(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    """Build a decoy with a bare origin and a gate witness for its tip, for mtools' own hook.

    Returns:
        the repository and its bare remote.

    """
    repo = _decoy(tmp_path, monkeypatch)
    remote = tmp_path / "remote.git"
    _g("init", "--quiet", "--bare", "--initial-branch=main", str(remote))
    _g("remote", "add", "origin", str(remote))
    tree = _g("rev-parse", "HEAD^{tree}").strip()
    (repo / ".git" / "mtools").mkdir()
    (repo / ".git" / "mtools" / "gate-verified").write_text(tree + "\n", encoding="utf-8")
    return repo, remote


def _run_repo_hook(repo: Path, **env: str) -> runproc.Result:
    """Run mtools' `.githooks/post-commit` inside `repo`.

    Returns:
        the completed process, stdout and stderr captured.

    """
    bash = shutil.which("bash")
    bash = present(bash)
    return runproc.run([bash, str(_REPO_HOOK)], cwd=repo, env={**os.environ, **env})


_ARRIVALS = 400
_POLL_S = 0.05
_EMITTED = 4


def _real_root_with_emit(tmp_path: Path) -> tuple[Path, Path]:
    """Build a stand-in real checkout whose ratchet-emit tool records what it was started with.

    Returns:
        the stand-in root and the file the tool writes its environment and arguments to.

    """
    real = tmp_path / "real"
    tool = real / "bazel-bin" / "hooks" / ".venv" / "bin" / "mikemol-ratchet-emit"
    tool.parent.mkdir(parents=True)
    script = '#!/bin/sh\nprintf \'%s\\n\' "$RATCHET_BIN" "$@" > "$EMIT_OUT"\n'
    tool.write_text(script, encoding="utf-8")
    tool.chmod(0o755)
    return real, tmp_path / "emitted.txt"


def _arrived(path: Path) -> list[str]:
    """Wait, by counted looks, for the detached emit to write its record.

    Returns:
        the lines it wrote, or none when it never did.

    """
    for _ in range(_ARRIVALS):
        if path.is_file() and path.read_text(encoding="utf-8").count("\n") >= _EMITTED:
            return path.read_text(encoding="utf-8").splitlines()
        time.sleep(_POLL_S)
    return []


def test_a_gate_verified_commit_sends_the_ratchet_values_as_the_landed_sample(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W2171: after the push, the emit tool starts with the repository, its tree and `landed`."""
    repo, _remote = _pushing_decoy(tmp_path, monkeypatch)
    real, out = _real_root_with_emit(tmp_path)
    done = _run_repo_hook(repo, MIKEMOL_REAL_ROOT=str(real), EMIT_OUT=str(out))
    That(done.returncode).equals(0)
    reader = real / "ratchet" / ".venv" / "bin" / "mikemol-ratchet"
    That(_arrived(out)).equals([str(reader), real.name, str(repo.resolve()), "landed"])


def test_a_commit_the_gate_did_not_verify_sends_no_landed_sample(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W2171: no witness for the tree means nothing landed through the gate, so nothing is sent."""
    repo, _remote = _pushing_decoy(tmp_path, monkeypatch)
    (repo / ".git" / "mtools" / "gate-verified").write_text("not-this-tree\n", encoding="utf-8")
    real, out = _real_root_with_emit(tmp_path)
    done = _run_repo_hook(repo, MIKEMOL_REAL_ROOT=str(real), EMIT_OUT=str(out))
    That(done.returncode).equals(0)
    Having(done.stdout).contains("THE GATE DID NOT RUN")
    holds(not _arrived(out))


def test_a_missing_emit_tool_sends_nothing_and_leaves_the_hook_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W2171: with no tool built the hook still pushes and exits 0, and starts nothing."""
    repo, remote = _pushing_decoy(tmp_path, monkeypatch)
    empty = tmp_path / "empty-real"
    empty.mkdir()
    done = _run_repo_hook(repo, MIKEMOL_REAL_ROOT=str(empty))
    That(done.returncode).equals(0)
    Having(done.stdout).contains("post-commit: pushed")
    needed(_g("-C", str(remote), "for-each-ref"))
    holds(not (repo / ".git" / "mtools" / "ratchet-emit.log").exists())


def test_a_failing_pre_push_is_named_not_blamed_on_the_remote(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W661: the push abandoned by pre-push says so, quotes pre-push, and never says it moved."""
    repo, remote = _pushing_decoy(tmp_path, monkeypatch)
    hook = repo / ".git" / "hooks" / "pre-push"
    hook.write_text("#!/usr/bin/env bash\necho 'pre-push: tip is not gated' >&2\nexit 1\n")
    hook.chmod(0o755)
    done = _run_repo_hook(repo)
    That(done.returncode).equals(0)
    Having(done.stdout).contains("PUSH ABANDONED")
    Having(done.stdout).contains("pre-push: tip is not gated")
    Having(done.stdout).lacks("remote has moved")
    holds(not _g("-C", str(remote), "for-each-ref"))


def test_a_moved_remote_is_still_reported_as_moved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W661: a ref the remote rejected keeps the reconcile advice, and is not 'abandoned'."""
    repo, remote = _pushing_decoy(tmp_path, monkeypatch)
    peer = tmp_path / "peer"
    _g("clone", "--quiet", str(remote), str(peer))
    for key, value in (("user.name", "Peer"), ("user.email", "peer@example.invalid")):
        _g("-C", str(peer), "config", key, value)
    _g("-C", str(peer), "commit", "--quiet", "--allow-empty", "-m", "peer")
    _g("-C", str(peer), "push", "--quiet", "origin", "HEAD:main")
    done = _run_repo_hook(repo)
    That(done.returncode).equals(0)
    Having(done.stdout).contains("the remote has moved")
    Having(done.stdout).lacks("PUSH ABANDONED")


def test_a_clean_push_reports_the_sha_and_reaches_the_remote(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The unchanged path: a verified tip is pushed and the hook says so."""
    repo, remote = _pushing_decoy(tmp_path, monkeypatch)
    done = _run_repo_hook(repo)
    That(done.returncode).equals(0)
    Having(done.stdout).contains("post-commit: pushed")
    That(_g("-C", str(remote), "rev-parse", "main")).equals(_g("rev-parse", "HEAD"))


def test_the_amends_refire_does_not_push(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """W662: with the guard set the hook exits 0 silently and nothing reaches the remote."""
    repo, remote = _pushing_decoy(tmp_path, monkeypatch)
    done = _run_repo_hook(repo, **{GUARD: "1"})
    That(done.returncode).equals(0)
    holds(not done.stdout)
    holds(not done.stderr)
    holds(not _g("-C", str(remote), "for-each-ref"))
