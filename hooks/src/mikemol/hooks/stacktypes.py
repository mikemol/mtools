# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Refuse a stack at submit when mypy finds an error in a dist's tip tree (W1704).

The edit gate type-checks the file being edited, so what reaches the gate is clean file by file.
What it cannot see is an edit that breaks a file it did not touch: a signature changed here, a
caller elsewhere. The bazel mypy target finds that after a whole gate; this runs the dist's own
mypy over the snapshot of the stack's tip first, in seconds (the largest dist measured 7.9 CPU
seconds cold, 2026-10-23), so the stack that would be refused for it never costs a gate.

⚑ ONLY A DIST THAT DECLARES `[tool.mypy]` IS CHECKED (the lesson of W1866): a repo whose dists
have no mypy table, or whose pyproject sits at the root, is never refused for lacking one.

⚑ THE DIST'S OWN VENV, THE SNAPSHOT'S OWN SOURCES: the interpreter is
`<root>/<dist>/.venv/bin/mypy` (the real checkout's, untracked), run with the snapshot's dist
directory as its working directory, so the dist's own `files` and `mypy_path` read the tip and its
dependencies read the venv. A declaring dist with no venv refuses: a check that cannot run is not a
pass.

⚑ A SIBLING DIST COMES FROM THE TIP, NOT FROM THE VENV (W3984): a dist that names another dist of
the repo as a path source (`[tool.uv.sources] x = { path = "../x" }`) is typed against that
sibling's `src` in the SNAPSHOT. The live venv holds whatever sibling was installed when it was
built: ABSENT for the first stack that imports it (W3468, stack38 refused at submit) or STALE
after the sibling moved (W3967). Neither can refuse or pass a tip any more.

⚑ THE SIBLING IS STAGED AS AN INSTALL, AHEAD OF THE VENV, NOT PUT ON `MYPYPATH` (measured with the
real mypy, 2026-12-20): `mikemol` is a PEP 420 namespace split across the dist's `src` and each
sibling's, and mypy VERIFIES a `MYPYPATH` hit's parents for an `__init__`, finds none, and demotes
it to a near-miss, while an installed package is not verified and returns at once, so a stale
installed sibling beat the tip's source. The sibling's `src` is therefore copied (no links) into a
directory beside the snapshot, a `py.typed` marks each package root, and that directory leads the
`PYTHONPATH` of the mypy child: it is in the installed class, ahead of the venv's site-packages.
Being installed-class, the sibling is READ for its types and its own errors, its third-party
imports and its config stay the sibling's gate's to judge, as an installed package's do.

⚑ THE SET IS CLOSED OVER A SIBLING'S OWN PATH SOURCES. A path that leaves the snapshot, a sibling
directory the snapshot lacks, a sibling with no `src`, and a pyproject that cannot be read each
refuse BY NAME, never as an import-not-found.

⚑ THE CACHE LIVES BESIDE THE SNAPSHOT, NEVER IN IT: `--cache-dir` names a directory next to the
tree, and so does the staged sibling directory, so the gate's copy of the repo gains no file and a
second run is incremental.

CONSUMED BY: `stackrun.run_stack` through `Seams.lint`, chained with the mutant lint by
`stackmutants.chain`; `commit_kata` supplies `real_types`.
"""

import os
import shutil
import tomllib
from collections.abc import Sequence
from pathlib import Path

from mikemol.hooks.payload import as_record, text_of
from mikemol.hooks.runproc import run_process
from mikemol.hooks.stackmutants import Lint

TABLE = "[tool.mypy]"
_PYTHONPATH = "PYTHONPATH"
_INIT = "__init__.py"
_TYPED = "py.typed"


def typed_dists(snapshot: Path, dists: Sequence[str]) -> list[str]:
    """Pick the dists whose pyproject in the snapshot declares a mypy table.

    Returns:
        the declaring dists, in the order given.

    """
    found: list[str] = []
    for dist in dists:
        pyproject = snapshot / dist / "pyproject.toml"
        if pyproject.is_file() and TABLE in pyproject.read_text(encoding="utf-8").splitlines():
            found.append(dist)
    return found


def _path_sources(directory: Path) -> tuple[list[str], str]:
    # The `path` of each `[tool.uv.sources]` entry of directory/pyproject.toml, in key order, and
    # the reason the file cannot be read, empty when it can.
    try:
        table: object = tomllib.loads((directory / "pyproject.toml").read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        return [], f"{directory.name}: pyproject.toml cannot be read for path sources: {exc}"
    sources = as_record(as_record(as_record(table).get("tool")).get("uv")).get("sources")
    paths = [text_of(as_record(entry).get("path")) for entry in as_record(sources).values()]
    return [path for path in paths if path], ""


def sibling_sources(snapshot: Path, dist: str) -> tuple[list[Path], list[str]]:
    """Find the `src` directories of every sibling a dist names, closed over their own sources.

    Returns:
        the siblings' `src` directories in the snapshot, nearest first, and the problems that
        stop a sibling being read, each naming the dist and the sibling.

    """
    root = (snapshot / dist).resolve()
    inside = snapshot.resolve()
    found: list[Path] = []
    problems: list[str] = []
    seen = {root}
    queue = [root]
    while queue:
        here = queue.pop(0)
        paths, why = _path_sources(here)
        if why:
            problems.append(f"{dist}: {why}")
            continue
        for path in paths:
            sibling = (here / path).resolve()
            if sibling in seen:
                continue
            seen.add(sibling)
            if not sibling.is_relative_to(inside):
                problems.append(f"{dist}: sibling {path!r} of {here.name} leaves the snapshot")
            elif not (sibling / "src").is_dir():
                problems.append(f"{dist}: sibling {sibling.name} has no src in the snapshot")
            else:
                found.append(sibling / "src")
                queue.append(sibling)
    return found, problems


def _mark_typed(staged: Path) -> None:
    # A `py.typed` in every package root: a directory with an `__init__` whose parent has none.
    for init in sorted(staged.rglob(_INIT)):
        package = init.parent
        if not (package.parent / _INIT).is_file():
            (package / _TYPED).touch()


def stage_siblings(directory: Path, sources: Sequence[Path]) -> Path:
    """Copy the siblings' sources into one fresh directory, each package root marked typed.

    ⚑ THIS COPY DOES NOT ENFORCE "NO LINKS", IT RELIES ON THE SNAPSHOT: the sources are read from a
    snapshot whose extraction never holds a link (`snapshot._extract` writes a tracked link as the
    regular file it names, or refuses it), so `copytree` has none to follow and makes none. A
    caller handing it a tree that does hold a link would have it read through.

    Returns:
        the directory, for the front of the mypy child's `PYTHONPATH`.

    """
    shutil.rmtree(directory, ignore_errors=True)
    directory.mkdir(parents=True)
    for source in sources:
        shutil.copytree(source, directory, dirs_exist_ok=True)
    _mark_typed(directory)
    return directory


def _environment(staged: Sequence[Path]) -> dict[str, str]:
    # The caller's environment with the staged directories first on PYTHONPATH, which is left as it
    # is when nothing is staged.
    inherited = os.environ.get(_PYTHONPATH)
    leading = [*map(str, staged), *([inherited] if inherited else [])]
    return {**os.environ, **({_PYTHONPATH: os.pathsep.join(leading)} if staged else {})}


def real_types(root: Path) -> Lint:
    """Build the lint that runs each declaring dist's own mypy over the snapshot.

    Returns:
        a lint that names each mypy line prefixed by its dist, or the missing venv, or the
        sibling that cannot be read.

    """

    def lint(snapshot: Path, dists: Sequence[str]) -> list[str]:
        problems: list[str] = []
        for dist in typed_dists(snapshot, dists):
            mypy = root / dist / ".venv" / "bin" / "mypy"
            if not mypy.is_file():
                problems.append(f"{dist}: {mypy} is missing: build it (the dist declares {TABLE})")
                continue
            sources, unreadable = sibling_sources(snapshot, dist)
            if unreadable:
                problems.extend(unreadable)
                continue
            staged = (
                [stage_siblings(snapshot.parent / "mypy-siblings" / dist, sources)]
                if sources
                else []
            )
            cache = snapshot.parent / "mypy-cache" / dist
            code, said = run_process(
                [str(mypy), f"--cache-dir={cache}"], snapshot / dist, _environment(staged)
            )
            lines = [line for line in said.splitlines() if line.strip()]
            if code != 0 and not lines:
                lines = [f"mypy exited {code} with no output"]
            problems.extend(f"{dist}: {line}" for line in lines if code != 0)
        return problems

    return lint
