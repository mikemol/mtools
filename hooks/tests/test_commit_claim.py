# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The commit claim is keyed on the repository being committed, not on the launcher (W910).

⚑ W886 wrapped `hooks/bin/mikemol-commit` in a fence claim keyed on the LAUNCHER's checkout, so a
commit to paperkit (a gate of minutes) held every mtools commit behind it. The lock now lives where
the repository is resolved, and these arms use a TARGET repository that is not where anything runs
from, a stub fence that records the claim it was asked for, and the real `main`.
"""

from __future__ import annotations

import os
import sys
from typing import TYPE_CHECKING

from mikemol.expect import Having, That, holds, instance

from mikemol.hooks import commit_kata, runproc

if TYPE_CHECKING:
    from pathlib import Path

_EXECUTABLE = 0o755
_TIMEOUT_S = 60
_IDENTITY = ("-c", "user.name=t", "-c", "user.email=t@example.invalid")
_QUEUE = ".claude/paths-forward.json"
_FENCE = '#!/bin/sh\necho "CLAIM=$3 $4" >> "$FENCE_LOG"\nshift 4\nexec "$@"\n'


def _git(cwd: Path, *args: str) -> None:
    done = runproc.run(["git", *_IDENTITY, *args], cwd=cwd, timeout=_TIMEOUT_S)
    That(done.returncode).equals(0, done.stderr)


def _repo(parent: Path, name: str) -> Path:
    """Make a repository with one tracked queue file and an uncommitted edit to it.

    Returns:
        the repository.

    """
    repo = parent / name
    (repo / ".claude").mkdir(parents=True)
    _git(parent, "init", "-q", str(repo))
    (repo / _QUEUE).write_text("{}\n", encoding="utf-8")
    _git(repo, "add", _QUEUE)
    _git(repo, "commit", "-q", "-m", "first")
    (repo / _QUEUE).write_text('{"a": 1}\n', encoding="utf-8")
    return repo


def _fence(tmp_path: Path) -> Path:
    path = tmp_path / "fence"
    path.write_text(_FENCE, encoding="utf-8")
    path.chmod(_EXECUTABLE)
    return path


def test_the_claim_names_the_target_repositorys_git_directory(tmp_path: Path) -> None:
    """The hold is on `<target>/.git/mtools/commit`, whatever checkout the launcher lives in."""
    target = _repo(tmp_path, "paperkit")
    fence = _fence(tmp_path)
    got = commit_kata.claim_of(target, {commit_kata.FENCE_ENV: str(fence)}, ["python", "x"])
    got = instance(got, commit_kata.Claim)
    gitdir = (target / ".git").resolve()
    That(got.argv[:5]).equals([str(fence), "hold", "0", f"claim:path:{gitdir}/mtools/commit", "--"])
    That(got.env["MEMBUDGET_FILE"]).equals(f"{gitdir}/mtools/commit.ledger")


def test_two_repositories_get_two_different_claims(tmp_path: Path) -> None:
    """A paperkit gate no longer holds an mtools commit: the claim labels differ."""
    env = {commit_kata.FENCE_ENV: str(_fence(tmp_path))}
    one = commit_kata.claim_of(_repo(tmp_path, "one"), env, ["x"])
    two = commit_kata.claim_of(_repo(tmp_path, "two"), env, ["x"])
    one = instance(one, commit_kata.Claim)
    two = instance(two, commit_kata.Claim)
    That(one.argv[3]).not_equals(two.argv[3])


def test_the_load_gate_is_off_and_the_wait_has_no_deadline_whatever_the_caller_sets(
    tmp_path: Path,
) -> None:
    """A busy host must not stall a commit, and the lease wait has no timer, none asked for (W1734).

    ⚑ THE KNOB IS RETIRED: `MIKEMOL_COMMIT_LOCK_TIMEOUT` was a wall-clock bound a caller could set,
    and no caller did. A caller's own `MEMBUDGET_TIMEOUT` does not reach the wait either.
    """
    target = _repo(tmp_path, "r")
    env = {commit_kata.FENCE_ENV: str(_fence(tmp_path))}
    got = commit_kata.claim_of(target, env, ["x"])
    got = instance(got, commit_kata.Claim)
    That(got.env["MEMBUDGET_MAXLOAD"]).equals("0")
    Having(got.env).lacks("MEMBUDGET_TIMEOUT")
    env["MIKEMOL_COMMIT_LOCK_TIMEOUT"] = "90"
    env["MEMBUDGET_TIMEOUT"] = "90"
    again = commit_kata.claim_of(target, env, ["x"])
    again = instance(again, commit_kata.Claim)
    Having(again.env).lacks("MEMBUDGET_TIMEOUT")


def test_the_commands_own_budget_variables_are_put_back_or_removed(tmp_path: Path) -> None:
    """Between the hold and the commit, `env` restores what the caller had and removes the rest."""
    target = _repo(tmp_path, "r")
    env = {
        commit_kata.FENCE_ENV: str(_fence(tmp_path)),
        "MEMBUDGET_FILE": "/host/b",
        "MEMBUDGET_MAXLOAD": "7",
    }
    got = commit_kata.claim_of(target, env, ["python", "x"])
    got = instance(got, commit_kata.Claim)
    inner = got.argv[got.argv.index("env") :]
    Having(inner).contains("MEMBUDGET_FILE=/host/b")
    Having(inner).contains("MEMBUDGET_MAXLOAD=7")
    # Exactly the budget names the caller did NOT have are removed, never one it did have (W1989:
    # `"-u" in inner` held for the swapped selection too, so the survivor came back SURVIVED).
    unset = {inner[at + 1] for at, arg in enumerate(inner) if arg == "-u"}
    That(unset).equals(set(commit_kata.BUDGET) - {"MEMBUDGET_FILE", "MEMBUDGET_MAXLOAD"})
    Having(inner).contains(f"{commit_kata.HELD_ENV}=1")
    That(inner[-2:]).equals(["python", "x"])


def test_a_nested_call_does_not_take_a_second_claim(tmp_path: Path) -> None:
    """With the marker set the claim is already held above: no plan, no note."""
    target = _repo(tmp_path, "r")
    holds(not commit_kata.claim_of(target, {commit_kata.HELD_ENV: "1"}, ["x"]))


def test_no_fence_or_no_git_checkout_gives_a_reason_not_a_claim(tmp_path: Path) -> None:
    """Both gaps are said, and neither is an exception."""
    target = _repo(tmp_path, "r")
    nowhere = str(tmp_path / "empty" / "python")
    Having(str(commit_kata.claim_of(target, {}, ["x"], python=nowhere))).contains("fence venv")
    plain = tmp_path / "plain"
    plain.mkdir()
    got = commit_kata.claim_of(plain, {commit_kata.FENCE_ENV: str(_fence(tmp_path))}, ["x"])
    Having(str(got)).contains("not a git checkout")


def test_the_guard_launcher_sits_between_the_claim_and_the_commit(tmp_path: Path) -> None:
    """W921: with an interpreter beside the fence, the commit runs under guard_cli."""
    target = _repo(tmp_path, "paperkit")
    fence = _fence(tmp_path)
    interpreter = tmp_path / "python3"
    interpreter.write_text("#!/bin/sh\n", encoding="utf-8")
    interpreter.chmod(_EXECUTABLE)
    got = commit_kata.claim_of(target, {commit_kata.FENCE_ENV: str(fence)}, ["python", "x"])
    got = instance(got, commit_kata.Claim)
    layer = [str(interpreter), "-m", "mikemol.fence.guard_cli", "--", "python", "x"]
    That(got.argv[-len(layer) :]).equals(layer)


def test_a_host_without_the_fence_interpreter_has_no_guard_layer(tmp_path: Path) -> None:
    """The control: no interpreter beside the fence, so the command runs bare under the claim."""
    target = _repo(tmp_path, "paperkit")
    got = commit_kata.claim_of(
        target, {commit_kata.FENCE_ENV: str(_fence(tmp_path))}, ["python", "x"]
    )
    got = instance(got, commit_kata.Claim)
    That(got.argv[-2:]).equals(["python", "x"])
    Having(got.argv).lacks("mikemol.fence.guard_cli")


def test_the_real_main_commits_under_the_target_repositorys_claim(tmp_path: Path) -> None:
    """End to end: the commit lands, and the fence saw the TARGET's claim, not the launcher's."""
    target = _repo(tmp_path, "paperkit")
    entry = tmp_path / "entry.py"
    entry.write_text(
        "from mikemol.hooks.commit_kata import main\nraise SystemExit(main())\n", encoding="utf-8"
    )
    log = tmp_path / "log"
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "PYTHONPATH": os.pathsep.join(sys.path),
        commit_kata.FENCE_ENV: str(_fence(tmp_path)),
        "FENCE_LOG": str(log),
        "HOME": str(tmp_path),
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.invalid",
    }
    argv = [sys.executable, str(entry), str(target), "--waypoint", "W9", "--subject", "s", _QUEUE]
    done = runproc.run(argv, env=env, timeout=_TIMEOUT_S)
    Having(done.stdout).contains("COMMITTED paperkit", done.stderr)
    routing = "mikemol-commit: path: plain (the repository's pre-commit does not name"
    Having(done.stdout).contains(f"{routing} MIKEMOL_REAL_ROOT); lock: held")
    gitdir = (target / ".git").resolve()
    Having(log.read_text(encoding="utf-8")).contains(f"CLAIM=claim:path:{gitdir}/mtools/commit --")


def test_a_commit_that_cannot_take_the_lease_refuses_naming_the_pin(tmp_path: Path) -> None:
    """W1696: no fence is exit 2 with the pin line, and nothing is committed."""
    target = _repo(tmp_path, "paperkit")
    entry = tmp_path / "entry.py"
    entry.write_text(
        "from mikemol.hooks.commit_kata import main\nraise SystemExit(main())\n", encoding="utf-8"
    )
    env = {
        "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
        "PYTHONPATH": os.pathsep.join(sys.path),
        commit_kata.FENCE_ENV: str(tmp_path / "no-such-fence"),
        "HOME": str(tmp_path),
    }
    argv = [sys.executable, str(entry), str(target), "--waypoint", "W9", "--subject", "s", _QUEUE]
    done = runproc.run(argv, env=env, timeout=_TIMEOUT_S)
    That(done.returncode).equals(commit_kata.EXIT_USAGE, done.stderr)
    Having(done.stderr).contains("REFUSED, no commit lock")
    Having(done.stderr).contains(commit_kata.FENCE_PIN)
    Having(done.stdout).lacks("COMMITTED")


def test_a_named_fence_wins_over_the_one_beside_the_interpreter() -> None:
    """The launcher's choice is kept: the sibling is only a fallback."""
    named = {commit_kata.FENCE_ENV: "/named/fence"}
    That(commit_kata.fence_of(named, "/venv/bin/python")).equals("/named/fence")


def test_with_no_fence_named_the_one_beside_the_interpreter_is_used() -> None:
    """A repo with the hooks and fence wheels in one venv has no launcher; its own script serves."""
    expected = "/venv/bin/mikemol-membudget"
    That(commit_kata.fence_of({}, "/venv/bin/python")).equals(expected)
    That(commit_kata.fence_of({commit_kata.FENCE_ENV: ""}, "/venv/bin/python")).equals(expected)


def test_a_fence_installed_beside_the_interpreter_takes_the_claim(tmp_path: Path) -> None:
    """The linux-sources shape: no MIKEMOL_FENCE_BIN, a fence in the interpreter's bin/."""
    target = _repo(tmp_path, "linux-sources")
    bindir = tmp_path / "venv" / "bin"
    bindir.mkdir(parents=True)
    fence = bindir / "mikemol-membudget"
    fence.write_text(_FENCE, encoding="utf-8")
    fence.chmod(_EXECUTABLE)
    got = commit_kata.claim_of(target, {}, ["python", "x"], python=str(bindir / "python"))
    got = instance(got, commit_kata.Claim)
    That(got.argv[0]).equals(str(fence))


def _bazel_bin(tmp_path: Path) -> tuple[str, Path]:
    """Lay out the bazel build: a hooks venv with no fence, and a fence venv beside it.

    Returns:
        the hooks venv's interpreter path, and the fence venv's script (made executable).

    """
    top = tmp_path / "bazel-bin"
    fence = top / "fence" / ".venv" / "bin" / "mikemol-membudget"
    fence.parent.mkdir(parents=True)
    fence.write_text(_FENCE, encoding="utf-8")
    fence.chmod(_EXECUTABLE)
    return str(top / "hooks" / ".venv" / "bin" / "python3"), fence


def test_the_fence_venv_beside_the_hooks_venv_in_a_bazel_build_is_found(tmp_path: Path) -> None:
    """The build keeps the fence in `bazel-bin/fence/.venv`, not in the hooks venv's bin/."""
    python, fence = _bazel_bin(tmp_path)
    That(commit_kata.fence_of({}, python)).equals(str(fence))


def test_the_script_beside_the_interpreter_wins_over_the_bazel_sibling(tmp_path: Path) -> None:
    """When both exist the nearer one is used."""
    python, _ = _bazel_bin(tmp_path)
    near = tmp_path / "bazel-bin" / "hooks" / ".venv" / "bin" / "mikemol-membudget"
    near.parent.mkdir(parents=True)
    near.write_text(_FENCE, encoding="utf-8")
    near.chmod(_EXECUTABLE)
    That(commit_kata.fence_of({}, python)).equals(str(near))


def test_a_checkout_venv_finds_the_fence_in_the_checkouts_bazel_bin(tmp_path: Path) -> None:
    """`<checkout>/hooks/.venv` with no fence of its own uses `<checkout>/bazel-bin/fence/.venv`."""
    _, fence = _bazel_bin(tmp_path)
    python = tmp_path / "hooks" / ".venv" / "bin" / "python3"
    That(commit_kata.fence_of({}, str(python))).equals(str(fence))


def test_a_shallow_interpreter_path_has_no_bazel_sibling_and_does_not_raise() -> None:
    """A path too short to have a `bazel-bin` above it falls back to the script beside it."""
    That(commit_kata.fence_of({}, "/bin/python")).equals("/bin/mikemol-membudget")
