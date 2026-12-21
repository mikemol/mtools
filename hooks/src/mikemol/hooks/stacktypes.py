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

⚑ THE TIP'S OWN LOCK, NOT THE CHECKOUT'S VENV (W4110): the interpreter is the `mypy` of an
environment built beside the snapshot from the TIP's `<dist>/uv.lock`, offline and frozen
(`uv sync --offline --frozen --no-install-project`, `UV_PROJECT_ENVIRONMENT` naming the directory),
and run with the snapshot's dist directory as its working directory, so the dist's own `files` and
`mypy_path` read the tip and its dependencies read the lock. The check used to read the real
checkout's untracked `<dist>/.venv`, which a nothing-reads-a-working-tree gate cannot do: it was
ABSENT for the first stack that creates a dist (stack64's `expect`, refused at submit) and STALE
for any dist whose venv lags its own lock. The lock settles both, the pair W3984 settled for a
sibling. The environment is rebuilt on every run, so a leftover from an earlier run is never read.

⚑ A BUILD THAT CANNOT RUN REFUSES, NEVER PASSES. A declaring dist with no `uv.lock` in the tip, a
wheel the offline cache lacks (uv names the package in the line the refusal carries), a missing
`uv`, and a built environment with no `mypy` in it each refuse by name. The check is not skipped
for a new dist: it would be the one stack the check never saw.

⚑ A SIBLING DIST COMES FROM THE TIP, NOT FROM THE VENV (W3984): a dist that names another dist of
the repo as a path source (`[tool.uv.sources] x = { path = "../x" }`) is typed against that
sibling's `src` in the SNAPSHOT. The environment built from the lock holds whatever the sibling's
wheel was when the lock was written, which is stale for a sibling the same stack changes and is
not built at all for one the stack creates. The sibling is therefore left out of the sync
(`--no-install-package`, by the name its own pyproject gives it) and typed from its source.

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

⚑ THE CACHE AND THE ENVIRONMENT LIVE BESIDE THE SNAPSHOT, NEVER IN IT: `--cache-dir`, the staged
sibling directory and the built environment each name a directory next to the tree, so the gate's
copy of the repo gains no file and a second run of mypy is incremental.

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
UV = "uv"
_PYTHONPATH = "PYTHONPATH"
_ENVIRONMENT = "UV_PROJECT_ENVIRONMENT"
_INIT = "__init__.py"
_TYPED = "py.typed"
_LOCK = "uv.lock"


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


def sibling_names(sources: Sequence[Path]) -> list[str]:
    """Name the distribution each sibling `src` directory belongs to, as its own pyproject does.

    ⚑ THE SIBLINGS WERE READ ALREADY: `sibling_sources` returns a sibling only after its parent's
    pyproject was read, and a sibling it cannot read comes back as a problem, never as a source,
    so every directory given here has a pyproject that parses. A sibling whose table names no
    project contributes nothing: there is no name to leave out of the sync.

    Returns:
        the names, in the order given.

    """
    names: list[str] = []
    for source in sources:
        text = (source.parent / "pyproject.toml").read_text(encoding="utf-8")
        table: object = tomllib.loads(text)
        name = text_of(as_record(as_record(table).get("project")).get("name"))
        if name:
            names.append(name)
    return names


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


def build_environment(
    uv: str, snapshot: Path, dist: str, siblings: Sequence[str]
) -> tuple[Path, list[str]]:
    """Build the dist's mypy environment from the tip's own lock, beside the snapshot.

    The sync is `--offline --frozen`: it reads the lock as written and the wheel cache as it is,
    and never resolves, so the environment is the lock's and a wheel the cache lacks fails by name.
    `--no-install-project` leaves the dist's own package out (its `src` is on `mypy_path`) and each
    sibling is left out by name (it is typed from the tip's source, see the module note).

    Returns:
        the environment's `mypy`, and the problems that stopped it being built, empty when it is.

    """
    environment = snapshot.parent / "mypy-venv" / dist
    mypy = environment / "bin" / "mypy"
    if not (snapshot / dist / _LOCK).is_file():
        return mypy, [f"{dist}: the tip has no {_LOCK} to build its mypy environment from"]
    shutil.rmtree(environment, ignore_errors=True)
    skipped = [flag for name in siblings for flag in ("--no-install-package", name)]
    code, said = run_process(
        [uv, "sync", "--offline", "--frozen", "--no-install-project", *skipped],
        snapshot / dist,
        {**os.environ, _ENVIRONMENT: str(environment)},
    )
    lines = [line for line in said.splitlines() if line.strip()]
    if code != 0:
        return mypy, [f"{dist}: {line}" for line in lines or [f"uv exited {code} with no output"]]
    if not mypy.is_file():
        return mypy, [f"{dist}: its {_LOCK} builds an environment with no mypy in it"]
    return mypy, []


def _environment(staged: Sequence[Path]) -> dict[str, str]:
    # The caller's environment with the staged directories first on PYTHONPATH, which is left as it
    # is when nothing is staged.
    inherited = os.environ.get(_PYTHONPATH)
    leading = [*map(str, staged), *([inherited] if inherited else [])]
    return {**os.environ, **({_PYTHONPATH: os.pathsep.join(leading)} if staged else {})}


def real_types(uv: str = UV) -> Lint:
    """Build the lint that runs each declaring dist's own mypy over the snapshot.

    Returns:
        a lint that names each mypy line prefixed by its dist, or the environment that cannot be
        built, or the sibling that cannot be read, or, for each declaring dist, that `uv` is not
        installed when the name resolves to no executable.

    """

    def lint(snapshot: Path, dists: Sequence[str]) -> list[str]:
        declaring = typed_dists(snapshot, dists)
        resolved = shutil.which(uv)
        if resolved is None:
            # A bare name `run_process` cannot find answers 127 with no output, which says nothing
            # about uv: resolve it once here and refuse each declaring dist by name.
            return [
                f"{dist}: uv is not installed: `{uv}` resolves to no executable"
                for dist in declaring
            ]
        problems: list[str] = []
        for dist in declaring:
            sources, unreadable = sibling_sources(snapshot, dist)
            if unreadable:
                problems.extend(unreadable)
                continue
            mypy, unbuilt = build_environment(resolved, snapshot, dist, sibling_names(sources))
            if unbuilt:
                problems.extend(unbuilt)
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
