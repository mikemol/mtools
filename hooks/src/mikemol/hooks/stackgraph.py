# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Refuse a stack at submit when a dist's committed import graph differs from its tip (W4054).

A dist that commits `graph.json` and `dag.bzl` (W1503) fails `//<dist>:graph_fresh` on any byte
of difference, so a stack that adds an import and not the regenerated graph is refused by the
gate, after every other target has run: stack46 cost about 100 minutes of gate before a check
that takes seconds said so, and stack39 had the same miss caught only in review. This runs the
generator's own `--check` over the snapshot of the stack's tip, before a gate slot is taken, in
the time the generator takes.

⚑ ONLY A DIST THAT COMMITS A `graph.json` IS CHECKED, as only a dist that declares `[tool.mypy]` is
type-checked (the lesson of W1866): a repo with no committed graph is never refused for lacking the
generator. A dist that commits one with no generator to run refuses: a check that cannot run is not
a pass.

⚑ THE GENERATOR IS THE TIP'S, NOT THE CHECKOUT'S (host review R1358): `//<dist>:graph_fresh` runs
`//importdag:graph`, built from the tip, so this runs `mikemol.importdag.graph` from the snapshot's
own `importdag/src` and the sources of every sibling it names, and nothing the caller had on its
`PYTHONPATH` (the staging of `stacktypes`, W3984, but replacing the path, not extending it: a
regular `mikemol/__init__.py` anywhere on an inherited path would end the namespace search). A
checkout's own generator agrees only while it happens to match the tip, and a stack that changes the
generator and regenerates with it must land.

⚑ THE CHILD READS NO SITE (`-S`; stack55, host ruling): the path above is only half of what the
interpreter searches. A venv whose site-packages hold a regular `mikemol/__init__.py` (bazel's test
venv does, through its created `__init__.py` files) is found AFTER the staged sources, and PEP 420
still lets a regular package found anywhere on `sys.path` beat the namespace portions found before
it, so `mikemol.importdag` was not found there and nine of twelve tests failed under bazel. Under
`-S` the child has no site, no site-packages, no `.pth` and no user site: only the standard library
and the staged sources, the same in production and under bazel.

⚑ A CHANGED GENERATOR RE-JUDGES EVERY GRAPH. When the stack touches `importdag` or a dist it names
(its path sources, closed), every dist that commits a `graph.json` is checked, because the gate
checks them all with the new generator; otherwise only the touched dists that commit one.

⚑ THE PACKAGE IS READ FROM THE TIP, NOT GUESSED FROM THE DIST'S NAME: the one directory under
`<dist>/src/mikemol`. Two or none leave no package to name and refuse BY NAME.

CONSUMED BY: `stackrun.run_stack` through `Seams.lint`, chained with the mutant lint and the type
check by `stackmutants.chain`; `commit_kata` supplies `real_graph`.
"""

import os
import sys
from collections.abc import Sequence
from pathlib import Path

from mikemol.hooks.runproc import run_process
from mikemol.hooks.stackmutants import Lint
from mikemol.hooks.stacktypes import sibling_sources

GRAPH_FILE = "graph.json"
GENERATOR_DIST = "importdag"
_NAMESPACE = "mikemol"
_PYTHONPATH = "PYTHONPATH"


def graph_dists(snapshot: Path, dists: Sequence[str]) -> list[str]:
    """Pick the dists whose tip commits a `graph.json`.

    Returns:
        the committing dists, in the order given.

    """
    return [dist for dist in dists if (snapshot / dist / GRAPH_FILE).is_file()]


def committing(snapshot: Path) -> list[str]:
    """Name every top-level dist of the snapshot that commits a `graph.json`.

    Returns:
        the dist directories, sorted.

    """
    return sorted(
        entry.name
        for entry in snapshot.iterdir()
        if entry.is_dir() and (entry / GRAPH_FILE).is_file()
    )


def package_of(snapshot: Path, dist: str) -> tuple[str, str]:
    """Name the one package a dist's `src/mikemol` holds.

    Returns:
        the dotted package name and an empty reason, or an empty name and the reason there is none.

    """
    root = snapshot / dist / "src" / _NAMESPACE
    entries = root.iterdir() if root.is_dir() else iter(())
    found = sorted(entry.name for entry in entries if entry.is_dir())
    if len(found) != 1:
        names = ", ".join(found) or "none"
        return "", f"no single package under {dist}/src/{_NAMESPACE} to check the graph of: {names}"
    return f"{_NAMESPACE}.{found[0]}", ""


def _environment(sources: Sequence[Path]) -> dict[str, str]:
    # The caller's environment with PYTHONPATH REPLACED by the staged sources alone. An inherited
    # path could hold a regular `mikemol/__init__.py`, which ends the namespace search and hides
    # the snapshot's `mikemol.importdag` (the W4016 class, host review N1), and a copy named by the
    # caller must not beat the snapshot's own.
    staged = os.pathsep.join(map(str, sources))
    return {**os.environ, _PYTHONPATH: staged, "PYTHONDONTWRITEBYTECODE": "1"}


def real_graph() -> Lint:
    """Build the lint that runs the snapshot's own graph `--check` over each dist it must judge.

    Returns:
        a lint that names each generator line prefixed by its dist, or the generator the snapshot
        lacks, or the dist whose package cannot be named.

    """

    def lint(snapshot: Path, dists: Sequence[str]) -> list[str]:
        own = snapshot / GENERATOR_DIST / "src"
        siblings, unreadable = (
            sibling_sources(snapshot, GENERATOR_DIST) if own.is_dir() else ([], [])
        )
        changed = {GENERATOR_DIST, *(source.parent.name for source in siblings)} & set(dists)
        wanted = committing(snapshot) if changed else graph_dists(snapshot, dists)
        if not wanted:
            return []
        if not own.is_dir():
            return [
                f"{dist}: {own} is missing: the snapshot holds no graph generator"
                for dist in wanted
            ]
        if unreadable:
            return unreadable
        problems: list[str] = []
        for dist in wanted:
            package, why = package_of(snapshot, dist)
            if why:
                problems.append(f"{dist}: {why}")
                continue
            code, said = run_process(
                [
                    sys.executable,
                    "-S",
                    "-m",
                    "mikemol.importdag.graph",
                    "--check",
                    "--dist",
                    str(snapshot / dist),
                    "--package",
                    package,
                ],
                snapshot,
                _environment([own, *siblings]),
            )
            lines = [line for line in said.splitlines() if line.strip()]
            if code != 0 and not lines:
                lines = [f"graph --check exited {code} with no output"]
            problems.extend(f"{dist}: {line}" for line in lines if code != 0)
        return problems

    return lint
