# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Find another distribution's console script by one fixed order, for hooks that shell out to it.

The hooks distribution depends on no other mtools package, so a hook that needs another tool
(`mikemol-debtplan`, `mikemol-buildlog`, `mikemol-paths-forward`) runs its console script as a
subprocess. The order is the same each time, and this is the one place it is written (W818 had it
inline for debtplan; W829 is the second caller): an environment variable naming the binary, then
the project's own venv, then PATH.

⚑ A TOOL THAT IS NOT FOUND IS NONE, NEVER A GUESS: the caller says so or stays silent; it does not
fall back to a different tool.

CONSUMED BY: `pycheck_closure` and `build_failure`.
"""

import shutil
import sys
from collections.abc import Mapping, Sequence
from itertools import pairwise
from pathlib import Path

PINNED_PARENT = "luthen-tools"
PINNED_ROOTS = frozenset({"live", "by-sha"})


def in_pinned_install(executable: Path) -> bool:
    """Say whether an interpreter's path lies under the pinned install (`live` or `by-sha`).

    ⚑ BY WHERE THE INTERPRETER LIVES, NOT BY WHAT IS BESIDE IT (W5074, host condition 2027-01-01):
    a checkout venv's python has a `bin` too, and a tool built there is the checkout's copy. The
    path is read as given, never resolved: a venv's python resolves to the system interpreter.

    Returns:
        True when the path holds `luthen-tools` directly followed by `live` or `by-sha`.

    """
    return any(
        head == PINNED_PARENT and tail in PINNED_ROOTS for head, tail in pairwise(executable.parts)
    )


def beside_interpreter(name: str) -> Path | None:
    """Find the console script `name` in the directory of the interpreter that is running.

    Returns:
        the file beside `sys.executable`, or None when there is none. It is the pinned install's
        only when `in_pinned_install` says so; a checkout venv has one beside it as well.

    """
    beside = Path(sys.executable).parent / name
    return beside if beside.is_file() else None


def pinned_beside(name: str) -> Path | None:
    """Find the console script `name` beside the running interpreter, only from the pinned install.

    ⚑ THE PINNED INSTALL ANSWERS FOR ITSELF (W5074, host ruling 2027-01-01): a program run from
    the pinned install has its sibling tools in the same `bin`, so this is the pinned copy and not
    a working tree's. No search path is consulted and no checkout is looked at.

    Returns:
        the file beside `sys.executable` when that interpreter is in the pinned install, else None.

    """
    if not in_pinned_install(Path(sys.executable)):
        return None
    return beside_interpreter(name)


def find(name: str, env_var: str, root: Path, env: Mapping[str, str]) -> Path | None:
    """Find the console script `name`: the env override, the project's venv, then PATH.

    Returns:
        the first candidate that is a file, or None.

    """
    return find_under(name, env_var, (root,), env)


def find_under(
    name: str, env_var: str, roots: Sequence[Path], env: Mapping[str, str]
) -> Path | None:
    """Find the console script `name`: the env override, each root's venvs in order, then PATH.

    ⚑ A GATE'S STAGED TREE IS A ROOT WITH NO VENV (W5074): its snapshot holds tracked files only,
    so the tool lives under the REAL checkout the gate names, and a caller that knows one passes
    the staged tree first and the real checkout after it.

    Returns:
        the first candidate that is a file, or None.

    """
    named = env.get(env_var)
    candidates = [Path(named)] if named else []
    for root in roots:
        candidates.append(root / ".venv" / "bin" / name)
        # ⚑ THE BAZEL-BUILT VENV OF THE DISTRIBUTION THAT OWNS THE SCRIPT (W1714): this repository
        # builds each distribution's venv under `bazel-bin/<dist>/.venv`, and `mikemol-membudget`
        # lives in `fence`'s, never in the checkout root's own `.venv` nor on PATH, so bazel-admit
        # and the commit lease both missed it. Only a root with a `bazel-bin` has any.
        candidates.extend(sorted((root / "bazel-bin").glob(f"*/.venv/bin/{name}")))
    # The PATH searched is the one in the `env` handed in, never the ambient process one: a caller
    # (or a test) that passes an environment is asking about THAT environment, and a venv another
    # session happens to put on the ambient PATH must not answer for it.
    on_path = shutil.which(name, path=env.get("PATH", ""))
    if on_path:
        candidates.append(Path(on_path))
    return next((each for each in candidates if each.is_file()), None)
