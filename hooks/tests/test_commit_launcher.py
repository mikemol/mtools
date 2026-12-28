# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""`hooks/bin/mikemol-commit`: a stable path to the commit kata, or a refusal naming the repair.

⚑ Each arm runs the real launcher with `MIKEMOL_ROOT` naming a fake checkout in `tmp_path`. The
fake venv's `python3` is a script that prints its argument count and each argument, so what the exec
received is observed rather than inferred (mtools:W796).
"""

from __future__ import annotations

import os
from pathlib import Path

from mikemol.expect import Having, That, holds, needed

from mikemol.hooks import runproc

_LAUNCHER = Path(__file__).parent.parent / "bin" / "mikemol-commit"
_EXECUTABLE = 0o755
_TIMEOUT_S = 30
_STUB = '#!/bin/sh\necho "ARGC=$#"\nfor a in "$@"; do echo "ARG=$a"; done\n'
_REFUSED = 1
_ARGS = ("fx", "--waypoint", "W9", "--subject", "a subject")


def _project(tmp_path: Path, *, venv: bool) -> Path:
    """Write a fake checkout, optionally with a built venv whose python3 echoes its argv.

    Returns:
        the fake project directory.

    """
    root = tmp_path / "project"
    root.mkdir()
    if venv:
        bindir = root / "bazel-bin" / "hooks" / ".venv" / "bin"
        bindir.mkdir(parents=True)
        python = bindir / "python3"
        python.write_text(_STUB, encoding="utf-8")
        python.chmod(_EXECUTABLE)
        (bindir / "mikemol-commit").write_text("# entry\n", encoding="utf-8")
    return root


def _run(root: Path, *args: str) -> runproc.Result:
    """Run the real launcher with only PATH and MIKEMOL_ROOT in its environment.

    Returns:
        the finished process.

    """
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "MIKEMOL_ROOT": str(root)}
    return runproc.run([str(_LAUNCHER), *args], env=env, timeout=_TIMEOUT_S)


def test_every_argument_reaches_the_console_script(tmp_path: Path) -> None:
    """The exec'd script gets the entry path then each argument, none dropped or re-split."""
    proc = _run(_project(tmp_path, venv=True), *_ARGS)
    lines = proc.stdout.splitlines()
    That(lines[0]).equals(f"ARGC={len(_ARGS) + 1}", proc.stdout)
    needed(lines[1].endswith("/bin/mikemol-commit"), proc.stdout)
    That(lines[2:]).equals([f"ARG={a}" for a in _ARGS], proc.stdout)


def test_another_repository_is_refused_naming_its_pinned_tool(tmp_path: Path) -> None:
    """W2114: a first word naming a directory beside this checkout is not served from this tree.

    The controls are the checkout itself (by absolute path and by its own name) and a word that
    names no directory: each still reaches the console script.
    """
    root = _project(tmp_path, venv=True)
    (tmp_path / "peer").mkdir()
    proc = _run(root, "peer", "--waypoint", "W9")
    That(proc.returncode).equals(_REFUSED)
    holds(not proc.stdout)
    Having(proc.stderr).contains("NOT COMMITTED: peer is not this checkout")
    Having(proc.stderr).contains(str(tmp_path / "peer" / ".venv" / "bin" / "mikemol-commit"))
    Having(_run(root, str(root), "--waypoint", "W9").stdout).contains("ARGC=")
    Having(_run(root, "project", "--waypoint", "W9").stdout).contains("ARGC=")
    Having(_run(root, "nowhere", "--waypoint", "W9").stdout).contains("ARGC=")


def test_an_absent_venv_refuses_and_names_the_repair(tmp_path: Path) -> None:
    """No built venv is a NOT COMMITTED line on stderr and exit 1, never a silent success."""
    proc = _run(_project(tmp_path, venv=False), *_ARGS)
    That(proc.returncode).equals(_REFUSED)
    holds(not proc.stdout)
    Having(proc.stderr).contains("NOT COMMITTED")
    Having(proc.stderr).contains("bazel build //hooks:.venv")


def test_a_venv_without_the_console_script_refuses(tmp_path: Path) -> None:
    """A venv built before the script existed (the dev venv's state) is refused the same way."""
    root = _project(tmp_path, venv=True)
    (root / "bazel-bin" / "hooks" / ".venv" / "bin" / "mikemol-commit").unlink()
    proc = _run(root, *_ARGS)
    That(proc.returncode).equals(_REFUSED)
    Having(proc.stderr).contains("NOT COMMITTED")


def test_a_venv_that_cannot_import_the_entry_module_refuses_and_names_the_module(
    tmp_path: Path,
) -> None:
    """A stale venv (a module the entry imports is missing): one refusal, the repair, the cause.

    ⚑ THE STUB FAILS ONLY WHEN IT IS ASKED TO IMPORT (`-c`), like a venv whose entry module needs a
    file it lacks; the same stub run as the entry would have echoed its arguments, so a launcher
    that skipped the probe would exit 0 here and this arm fails.
    """
    root = _project(tmp_path, venv=True)
    python = root / "bazel-bin" / "hooks" / ".venv" / "bin" / "python3"
    failing = (
        '#!/bin/sh\nif [ "$1" = "-c" ]; then\n'
        "  echo \"ModuleNotFoundError: No module named 'mikemol.hooks.verdictlog'\" >&2\n"
        "  exit 1\nfi\n"
    )
    python.write_text(failing + _STUB.split("\n", 1)[1], encoding="utf-8")
    proc = _run(root, *_ARGS)
    That(proc.returncode).equals(_REFUSED)
    holds(not proc.stdout)
    Having(proc.stderr).contains("NOT COMMITTED")
    Having(proc.stderr).contains("bazel build //hooks:.venv")
    Having(proc.stderr).contains("mikemol.hooks.verdictlog")
