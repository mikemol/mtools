# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""A second commit waits while the first holds the repository's claim, then lands (W1733).

⚑ THE COMMIT-LEVEL WITNESS OF BLOCK-UNTIL-HELD (luthen-observability:W1409, asked 2026-10-19). The
fence's own proof is that a `hold 0 claim:` waits for the holder (fence/tests/test_admit_holder.py);
this is the other half: that the commit path asks for that blocking claim and WAITS on it, instead
of refusing with "no commit lock" or committing unlocked. Two REAL processes, no clock: the second
is known to be waiting because it SAYS so (a marker file the stand-in creates only after its
non-blocking try failed), and it is known to proceed because it exits 0 once the holder is let go.

⚑ THE FENCE IS A STAND-IN WITH THE SAME CONTRACT, NOT THE REAL ONE: the real `mikemol-membudget`
is a console script of another distribution and is not in this one's sandbox. The stand-in takes the
argv shape `hold 0 <claim> -- <command>`, holds an exclusive file lock for the life of the command,
and creates a marker first when the lock was taken. What it proves is the commit's side of the
contract: the argv it builds is one a blocking holder can serve, and the commit blocks on it.

⚑ THE CHILDREN ARE STARTED THROUGH `runproc`, which keeps their streams until they end, so the test
reads no pipe while they run. The holder says it holds by creating a marker file and is released by
closing the write end of a named pipe it reads to its end; the second says it waits by its own
marker file. Each wait on a marker is a look at the file and at the child, never a timer.
"""

import os
import shutil
import sys
import textwrap
from pathlib import Path

import pytest
from mikemol.expect import Having, That, needed

from mikemol.hooks import runproc

_STAND_IN = textwrap.dedent(
    """\
    import fcntl
    import os
    import sys

    claim, command = sys.argv[3], sys.argv[5:]
    fd = os.open(os.environ["STAND_IN_LOCK"], os.O_CREAT | os.O_RDWR)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.stderr.write("WAITING on " + claim + "\\n")
        sys.stderr.flush()
        open(os.environ["STAND_IN_WAITING"], "w").close()
        fcntl.flock(fd, fcntl.LOCK_EX)
    os.set_inheritable(fd, True)
    os.execvp(command[0], command)
    """
)
_RUNNER = "from mikemol.hooks import commit_kata\nraise SystemExit(commit_kata.main())\n"
_HOLDER = (
    "import os\n"
    "open(os.environ['HELD_MARK'], 'w').close()\n"
    "open(os.environ['RELEASE_FIFO']).read()\n"
)
_GIT_IDENTITY = {
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@example.invalid",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@example.invalid",
    "GIT_CONFIG_NOSYSTEM": "1",
}
_EXECUTABLE = 0o755
_TWO = "2"
_WHO = ["--waypoint", "W1", "--subject", "s", "a.txt"]


def _git(repo: Path, env: dict[str, str], *args: str) -> str:
    git = shutil.which("git")
    if git is None:
        pytest.skip("git is not installed")
    done = runproc.run([git, "-C", str(repo), *args], env=env)
    That(done.returncode).equals(0, done.stderr)
    return done.stdout


def _environment(tmp_path: Path) -> dict[str, str]:
    prefixes = ("GIT_", "MIKEMOL_", "MEMBUDGET")
    base = {k: v for k, v in os.environ.items() if not k.startswith(prefixes)}
    stand_in = tmp_path / "stand-in-fence.py"
    stand_in.write_text(_STAND_IN, encoding="utf-8")
    launcher = tmp_path / "fence"
    launcher.write_text(f'#!/bin/sh\nexec {sys.executable} {stand_in} "$@"\n', encoding="utf-8")
    launcher.chmod(_EXECUTABLE)
    return {
        **base,
        **_GIT_IDENTITY,
        "HOME": str(tmp_path),
        "GIT_CEILING_DIRECTORIES": str(tmp_path),
        "PYTHONPATH": os.pathsep.join(sys.path),
        "MIKEMOL_FENCE_BIN": str(launcher),
        "MIKEMOL_COMMIT_ISOLATED": "0",
        "STAND_IN_LOCK": str(tmp_path / "claim.lock"),
        "STAND_IN_WAITING": str(tmp_path / "waiting.mark"),
        "HELD_MARK": str(tmp_path / "held.mark"),
        "RELEASE_FIFO": str(tmp_path / "release.fifo"),
    }


def _repo(tmp_path: Path, env: dict[str, str]) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, env, "init", "--quiet")
    (repo / "a.txt").write_text("one\n", encoding="utf-8")
    _git(repo, env, "add", "a.txt")
    _git(repo, env, "commit", "--quiet", "-m", "first")
    (repo / "a.txt").write_text("two\n", encoding="utf-8")
    return repo


def _until_marked(mark: Path, child: runproc.Handle) -> None:
    # Look at the marker and at its child until the marker is there; a child gone first is a fault.
    while not mark.exists():
        needed(child.running())


def test_a_second_commit_waits_on_the_held_claim_and_lands_once_it_is_released(
    tmp_path: Path,
) -> None:
    """Held: the second says WAITING and is alive. Released: it exits 0, HEAD moved, no refusal."""
    env = _environment(tmp_path)
    repo = _repo(tmp_path, env)
    runner = tmp_path / "run_commit.py"
    runner.write_text(_RUNNER, encoding="utf-8")
    os.mkfifo(env["RELEASE_FIFO"])
    # ⚑ THE TEST HOLDS THE PIPE'S WRITE END FROM THE START (read-write, which never blocks), so the
    # holder's read open returns at once and its read ends only when this descriptor closes; a test
    # killed early closes it too, and the holder then ends instead of holding the claim orphaned.
    release = os.open(env["RELEASE_FIFO"], os.O_RDWR)
    children: list[runproc.Handle] = []
    try:
        fence = [sys.executable, str(tmp_path / "stand-in-fence.py")]
        hold = [*fence, "hold", "0", "claim:test", "--", sys.executable, "-c", _HOLDER]
        holder = runproc.start(hold, cwd=repo, env=env)
        children.append(holder)
        _until_marked(Path(env["HELD_MARK"]), holder)
        second = runproc.start([sys.executable, str(runner), str(repo), *_WHO], cwd=repo, env=env)
        children.append(second)
        _until_marked(Path(env["STAND_IN_WAITING"]), second)
        needed(second.running())
        That(_git(repo, env, "rev-list", "--count", "HEAD").strip()).equals("1")
        os.close(release)
        release = -1
        That(holder.wait().returncode).equals(0)
        done = second.wait()
        That(done.returncode).equals(0)
        Having(done.stderr).contains("WAITING")
        Having(done.stdout).contains("COMMITTED")
        Having(done.stderr).lacks("no commit lock")
        That(_git(repo, env, "rev-list", "--count", "HEAD").strip()).equals(_TWO)
    finally:
        if release >= 0:
            os.close(release)
        for child in children:
            if child.running():
                child.kill()
                child.wait()
