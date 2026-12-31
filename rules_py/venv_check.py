# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Check one distribution's built venv: the properties venv.bzl promises, run, not inspected.

W341: these were tests in hooks/tests/test_venv_artifact.py, each sweeping every distribution from
the repo root. Here they are one check a distribution runs over its own `.venv`, so each repo after
the split (W317) carries it without needing the others' trees.

    venv_check.py VENV DIST [SUITE_DIR]

Exit 0 when every check holds; 1 with one line per finding otherwise. Each check RUNS the thing it
claims, because venv.bzl's first draft built a well-formed link to nothing and the target was green.
"""

from __future__ import annotations

import os
import resource
import signal
import subprocess
import sys
from pathlib import Path

# ⚑ CPU SECONDS DECIDE, NEVER A WALL CLOCK (W3374). A 60 s wall timeout refused a six-commit
# stack under gate load: `mikemol-audio` imports torch and transformers before argparse can refuse,
# and costs 11.4 CPU s (user 8.46, sys 2.95; 13.2 s wall) on the host. Collecting that suite costs
# 12.8, so the bound is about nine times the larger, because CPU time inflates under contention.
# A child that hangs without spending CPU is not judged here: bazel's own test timeout reports it,
# as TIMEOUT rather than as a finding, and under heavy contention a runaway child can read so too.
_CPU_S = 120
# A kill counts as the bound's own only when the CPU read is at least this share of the bound: soft
# and hard limits are equal, so the bound kills with the same SIGKILL an OOM killer sends.
_NEAR = 0.9
_USAGE = "usage: venv_check.py VENV DIST [SUITE_DIR]"
_MIN_ARGS = 2
_MAX_ARGS = 3
# W350: a collection failure carries this many lines of pytest's own output, so the finding names
# its cause (an ImportError, a syntax error) instead of only `rc=2`.
_TAIL_LINES = 8


class _StoppedError(Exception):
    """A child reached the CPU bound, alone or with its children, or was killed short of it."""


def _cpu_bound() -> int:
    """Bound a child by `_CPU_S`, held under any hard limit this process inherited.

    `ulimit -t N` sets the soft and the hard limit, and a process may not raise its hard limit.
    A checker that a gate wrapper started under a lower `prlimit --cpu` would therefore fail
    every child with `cannot modify limit` before it ran (W3375, github's R6).

    Returns:
        `_CPU_S`, or the inherited hard limit when that is lower.

    """
    _, hard = resource.getrlimit(resource.RLIMIT_CPU)
    return _CPU_S if hard == resource.RLIM_INFINITY else min(_CPU_S, hard)


def _children_cpu_s() -> float:
    used = resource.getrusage(resource.RUSAGE_CHILDREN)
    return used.ru_utime + used.ru_stime


def _run(
    argv: list[str],
    *,
    cwd: Path | None = None,
    stdin: str | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run one child under the CPU bound, waiting on its exit and its pipes.

    `ulimit -t` sets RLIMIT_CPU, which every descendant inherits and the kernel enforces per
    process. The sum over the descendants that were waited for is read afterwards, so CPU spent
    below a child that then exits 0 is counted too.

    Returns:
        the finished process.

    Raises:
        _StoppedError: when the sum reached the bound, or the child was killed.

    """
    bound = _cpu_bound()
    before = _children_cpu_s()
    proc = subprocess.run(
        ["/bin/sh", "-c", 'ulimit -t "$0" && exec "$@"', str(bound), *argv],
        capture_output=True,
        text=True,
        check=False,
        cwd=cwd,
        input=stdin,
        env=env,
    )
    spent = _children_cpu_s() - before
    killed = proc.returncode in {-signal.SIGXCPU, -signal.SIGKILL}
    if spent >= bound or (killed and spent >= _NEAR * bound):
        msg = f"spent {spent:.1f} CPU s against the CPU bound {bound} s (rc={proc.returncode})"
        raise _StoppedError(msg)
    if killed:
        number = -proc.returncode
        msg = f"killed by signal {number} after {spent:.1f} CPU s, short of its {bound} s budget"
        raise _StoppedError(msg)
    return proc


def check_link(venv: Path) -> list[str]:
    """Check the interpreter and the PYTHONHOME note beside it.

    Under `bazel-bin` the interpreter is a symlink, and it must be ABSOLUTE: a relative one is
    valid at one depth only and dangled inside a runfiles tree (measured 2026-09-19). Under a
    sandbox bazel hardlinks the resolved file instead, so a regular file is accepted, and either
    form needs `pythonhome.runfiles`, the repo name the checker sets PYTHONHOME from.

    Returns:
        one finding per failed property; empty when all hold.

    """
    py = venv / "bin" / "python3"
    if not py.is_symlink() and not py.is_file():
        return [f"{py}: no interpreter (does the BUILD call venv_from_hub?)"]
    note = venv / "pythonhome.runfiles"
    if not note.is_file():
        return [f"{note}: missing; a sandboxed run has no PYTHONHOME to set"]
    repo = note.read_text(encoding="utf-8").strip()
    if not repo or "/" in repo:
        return [f"{note}: holds {repo!r}, not a repo name"]
    if not py.is_symlink():
        return []
    target = str(py.readlink())
    findings = []
    if not target.startswith("/"):
        findings.append(f"{py}: relative link {target!r}; it dangles at another depth")
    if f"/{repo}/bin/python3" not in target:
        findings.append(f"{py}: links to {target!r}, but the note names {repo!r}")
    return findings


def check_runs(venv: Path, dist: str) -> list[str]:
    """Check the interpreter starts, and imports the distribution's own package.

    A venv built from `deps` alone holds the dependencies but not the project; `srcs` supplies it,
    and this is where that substitution is shown to have worked.

    Returns:
        one finding per failed property; empty when both hold.

    """
    py = str(venv / "bin" / "python3")
    version = _run([py, "-c", "import sys; print(sys.version.split()[0])"])
    if version.returncode != 0 or not version.stdout.startswith("3."):
        return [f"{py}: did not run (rc={version.returncode}): {version.stderr.strip()[:200]}"]
    own = _run([py, "-c", f"import mikemol.{dist}"])
    if own.returncode != 0:
        last = own.stderr.strip().splitlines()[-1:]
        return [f"{py}: cannot import mikemol.{dist} (does venv_from_hub pass srcs?) {last}"]
    return []


def check_entries(venv: Path, dist: str) -> list[str]:
    """Check every console script runs under Python, through a shell, as a person types it.

    A shebang-less entry is run by the shell as a script (`import: command not found`, measured
    2026-09-23). `PYTHONPROFILEIMPORTTIME` makes a CPython write `import time:` to stderr, which
    proves an interpreter ran the file and shows whether it reached the distribution's package.

    Returns:
        one finding per failing entry; empty when every entry holds, or there are none.

    """
    findings = []
    env = {"PATH": "/usr/bin:/bin", "PYTHONPROFILEIMPORTTIME": "1"}
    # ⚑ Under a sandbox the interpreter is a hardlink that finds its stdlib only through
    # PYTHONHOME, which venv_check.sh sets (W342). The minimal env must carry it, or every entry
    # fails for a reason that is the harness's, not the venv's.
    if "PYTHONHOME" in os.environ:
        env["PYTHONHOME"] = os.environ["PYTHONHOME"]
    for script in sorted((venv / "bin").glob("*")):
        if script.name == "python3" or script.is_symlink():
            continue
        try:
            proc = _run(["/bin/sh", "-c", 'exec "$0"', str(script)], stdin="{}", env=env)
        except _StoppedError as stopped:
            findings.append(f"{script}: {stopped}")
            continue
        if "command not found" in proc.stderr or "import time:" not in proc.stderr:
            findings.append(f"{script}: no Python interpreter ran it: {proc.stderr.strip()[:200]}")
        elif f"mikemol.{dist}" not in proc.stderr:
            findings.append(f"{script}: ran, but never imported mikemol.{dist}")
    return findings


def check_suite(venv: Path, suite: Path) -> list[str]:
    """Check the venv collects the distribution's own suite, as the host venv would.

    Returns:
        one finding when collection fails; empty when it succeeds.

    """
    py = str(venv / "bin" / "python3")
    proc = _run(
        [py, "-m", "pytest", "tests/", "-q", "--no-header", "-p", "no:cacheprovider", "--co"],
        cwd=suite,
    )
    # ⚑ pytest says "1 test collected" for exactly one test: a scaffold's single smoke test made
    # the plural-only match refuse a venv that collected fine (htmlstruct, 2026-10-10).
    collected = "tests collected" in proc.stdout or "1 test collected" in proc.stdout
    if proc.returncode != 0 or not collected:
        tail = (proc.stdout + proc.stderr).strip().splitlines()[-_TAIL_LINES:]
        return [
            f"{py}: could not collect {suite}/tests (rc={proc.returncode}):\n  " + "\n  ".join(tail)
        ]
    return []


def check(venv: Path, dist: str, suite: Path | None = None) -> list[str]:
    """Run every check on one distribution's venv.

    Returns:
        every finding, in check order; empty when the venv holds all of them.

    """
    findings = check_link(venv)
    if findings:
        return findings
    try:
        findings = check_runs(venv, dist)
        if findings:
            return findings
        findings = check_entries(venv, dist)
        if suite is not None:
            findings += check_suite(venv, suite)
    except _StoppedError as stopped:
        return [*findings, f"{venv}: {stopped}"]
    return findings


def main(argv: list[str]) -> int:
    """Check the venv named on the command line.

    Returns:
        0 when every check holds, 1 on findings, 2 on a usage error.

    """
    if not _MIN_ARGS <= len(argv) <= _MAX_ARGS:
        sys.stderr.write(_USAGE + "\n")
        return 2
    suite = Path(argv[2]).absolute() if len(argv) == _MAX_ARGS else None
    # ⚑ ABSOLUTE, NEVER RESOLVED. check_suite runs with cwd=SUITE_DIR, where a relative venv path
    # names nothing (measured W342: `gmailstruct/.venv/bin/python3` not found). resolve() would
    # instead follow the interpreter link to the base python and lose the venv.
    findings = check(Path(argv[0]).absolute(), argv[1], suite)
    for finding in findings:
        sys.stderr.write(finding + "\n")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
