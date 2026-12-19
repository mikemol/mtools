# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""A second domain witness on one victim WAITS for the first and does not refuse (W1692, W1688).

⚑ THE RESIDUE GUARD CANNOT TELL A PEER'S LIVE PROBE FROM AN ABANDONED ONE, so two gates reaching the
same fixed victim list made the second exit 2 while the first behaved correctly. The witness now
takes an advisory lock keyed by the victim, before that guard, and holds it until it exits.

⚑ THE WITNESS RUNS FROM A COPY INSIDE THE SCRATCH REPOSITORY, because it `cd`s to its own
directory first: run from the source tree it would work on the real repository, not the fixture.

⚑ THE FIXTURE NEEDS NO BAZEL: the lock is taken before any arm runs, and a victim that already
carries the probe marker makes the run end at the residue guard right after it, with exit 2. So the
test holds the lock itself, starts the witness, waits until the kernel lists the witness as BLOCKED
on that lock (`/proc/locks`, a waiter shows a `->`), then releases it and expects the residue
refusal. Without the lock the run would have exited at once and never been seen waiting.
"""

import fcntl
import os
import shutil
from pathlib import Path

import pytest

from mikemol.hooks import runproc

pytestmark = pytest.mark.stages("//:domain_witness.sh", "//:git_env.sh")
_SCRIPT = Path(__file__).absolute().parents[2] / "domain_witness.sh"
_VICTIM = "victim.py"
_RESIDUE = "x = 1\n# transient domain probe 1\n"
_REFUSED = 2
_FAKE_BAZEL = """#!/bin/sh
ls -l /proc/$$/fd > "$FD_REPORT"
echo "ERROR: fixture bazel"
exit 1
"""


def _git(repo: Path, *args: str, text: str | None = None) -> str:
    done = runproc.run(["git", *args], cwd=repo, stdin_text=text)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def _finished(child: runproc.Handle) -> runproc.Result | None:
    # The child's result when it has already exited, else None: a zero wait is a look, not a limit.
    try:
        return child.wait(timeout=0)
    except runproc.TimeoutExpired:
        return None


def _blocked_on(inode: int) -> bool:
    # Whether /proc/locks lists a waiter (a line with `->`) on this inode.
    for line in Path("/proc/locks").read_text(encoding="utf-8").splitlines():
        if "->" in line and f":{inode} " in line + " ":
            return True
    return False


def test_the_bazel_the_witness_starts_does_not_inherit_the_lock(tmp_path: Path) -> None:
    """W2367: a daemon that inherits fd 9 holds the victim's lock for life and wedges the next.

    ⚑ THE FIXTURE BAZEL IS A SCRIPT THAT LISTS ITS OWN OPEN FILES and fails; the witness stops at
    its control run, the first bazel it starts. The report must not name the lock file.
    """
    _git(tmp_path, "init", "-q")
    (tmp_path / _VICTIM).write_text("x = 1\n", encoding="utf-8")
    for name in (_SCRIPT.name, "git_env.sh"):
        shutil.copy(_SCRIPT.parent / name, tmp_path / name)
    _git(tmp_path, "add", _VICTIM)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fake = bin_dir / "bazel"
    fake.write_text(_FAKE_BAZEL, encoding="utf-8")
    fake.chmod(0o755)
    report = tmp_path / "fds.txt"
    env = {**os.environ, "PATH": f"{bin_dir}:{os.environ['PATH']}", "FD_REPORT": str(report)}
    runproc.run(["bash", _SCRIPT.name, "dist", "//dist:t", _VICTIM], cwd=tmp_path, env=env)
    listing = report.read_text(encoding="utf-8")
    # ⚑ A POSITIVE CONTROL (github-cb, n1): the fixture bazel really listed its open files, so an
    # absent lock name is a finding about the lock and not a blank or an unreadable listing.
    assert " -> " in listing
    assert "domain-witness" not in listing


def test_a_second_witness_waits_on_the_first_and_then_runs(tmp_path: Path) -> None:
    """Blocked while the lock is held; after release it reaches the residue guard and exits 2."""
    _git(tmp_path, "init", "-q")
    (tmp_path / _VICTIM).write_text(_RESIDUE, encoding="utf-8")
    for name in (_SCRIPT.name, "git_env.sh"):
        shutil.copy(_SCRIPT.parent / name, tmp_path / name)
    _git(tmp_path, "add", _VICTIM)
    key = _git(tmp_path, "hash-object", "--stdin", text=_VICTIM)
    lock = tmp_path / ".git" / "mtools" / f"domain-witness-{key}.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    with lock.open("w", encoding="utf-8") as held:
        fcntl.flock(held, fcntl.LOCK_EX)
        run = runproc.start(["bash", _SCRIPT.name, "dist", "//dist:t", _VICTIM], cwd=tmp_path)
        early = _finished(run)
        while early is None and not _blocked_on(lock.stat().st_ino):
            early = _finished(run)
        assert early is None, early
        fcntl.flock(held, fcntl.LOCK_UN)
    done = run.wait()
    assert done.returncode == _REFUSED
    assert "already carries probe residue" in done.stderr
