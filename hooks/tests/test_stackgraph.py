# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses of the submit-time import-graph check: which dists it asks and what it refuses (W4054).

⚑ THE CONTROLS ARE THE REFUSAL AND THE SKIPS: a dist with a stale graph refuses naming the dist, a
fresh one is silent, a dist that commits no `graph.json` is never asked for the generator, and a
dist that does commit one when the snapshot holds no generator refuses, since a check that cannot
run is not a pass. The generator is a stand-in module the snapshot holds, which records its call, so
these cases prove the plumbing (the argument list, the working directory, the dist's name on each
line, which generator ran); the real generator's verdict on a real stale tree is run by hand and
quoted on the card.

⚑ THE SNAPSHOT'S GENERATOR WINS (host review R1358): the checkout has a generator of its own on the
path, answering differently, and the lint reports the snapshot's. A change to the generator, or to a
dist it names, makes the lint judge every committed graph, as the gate does.
"""

from __future__ import annotations

import shutil
import sys
from pathlib import Path
from typing import TYPE_CHECKING

from mikemol.expect import Having, That, needed

from mikemol.hooks import stackgraph
from mikemol.hooks.runproc import run_process

if TYPE_CHECKING:
    import pytest

_STALE = "graph --check: {dist}/graph.json is STALE: run --write"
_BY_DIST = (
    "import sys\n"
    "dist = sys.argv[3].rsplit('/', 1)[-1]\n"
    "if dist in {names}:\n"
    "    sys.stderr.write(f'graph --check: {{dist}}/graph.json is STALE: run --write\\n')\n"
    "    sys.exit(1)\n"
)


def _generator(base: Path, script: str, sources: str = "") -> Path:
    # A stand-in for importdag's graph module under `base/importdag`, which runs `script`.
    package = base / "importdag" / "src" / "mikemol" / "importdag"
    package.mkdir(parents=True, exist_ok=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "graph.py").write_text(script, encoding="utf-8")
    (base / "importdag" / "pyproject.toml").write_text(
        f'[project]\nname = "mikemol-importdag"\n{sources}', encoding="utf-8"
    )
    return base / "importdag"


def _dist(snapshot: Path, name: str, *packages: str, graph: bool = True) -> None:
    # The dist `name` with one package directory under src/mikemol per name given.
    (snapshot / name / "src" / "mikemol").mkdir(parents=True, exist_ok=True)
    for package in packages:
        init = snapshot / name / "src" / "mikemol" / package / "__init__.py"
        init.parent.mkdir(parents=True, exist_ok=True)
        init.write_text("", encoding="utf-8")
    if graph:
        (snapshot / name / "graph.json").write_text("{}\n", encoding="utf-8")


def test_a_dist_that_commits_no_graph_is_not_asked_for_the_generator(tmp_path: Path) -> None:
    """Estate's layout: no `graph.json`, so nothing is refused for lacking the generator."""
    _dist(tmp_path, "plain", "plain", graph=False)
    That(stackgraph.real_graph()(tmp_path, ["plain"])).equals([])


def test_a_dist_with_a_graph_and_no_generator_in_the_snapshot_refuses_naming_it(
    tmp_path: Path,
) -> None:
    """A tip that commits a graph and holds no generator cannot be judged, and says so."""
    _dist(tmp_path, "fence", "fence")
    (problem,) = stackgraph.real_graph()(tmp_path, ["fence"])
    needed(problem.startswith("fence: "))
    Having(problem).contains("importdag")
    Having(problem).contains("missing")


def test_a_stale_graph_is_named_by_its_dist_and_a_fresh_one_is_silent(tmp_path: Path) -> None:
    """The generator's own lines come back prefixed by their dist; exit 0 contributes nothing."""
    snapshot = tmp_path / "tree"
    _dist(snapshot, "hooks", "hooks")
    _generator(snapshot, "print('graph.json and dag.bzl are fresh')")
    lint = stackgraph.real_graph()
    That(lint(snapshot, ["hooks"])).equals([])
    _generator(snapshot, _BY_DIST.format(names="{'hooks'}"))
    That(lint(snapshot, ["hooks"])).equals(["hooks: " + _STALE.format(dist="hooks")])


def test_a_generator_that_dies_without_a_word_still_refuses(tmp_path: Path) -> None:
    """A non-zero exit with no output is a refusal that names the code, not a pass."""
    snapshot = tmp_path / "tree"
    _dist(snapshot, "hooks", "hooks")
    _generator(snapshot, "import sys\nsys.exit(3)")
    That(stackgraph.real_graph()(snapshot, ["hooks"])).equals(
        ["hooks: graph --check exited 3 with no output"]
    )


def test_the_generator_runs_on_the_snapshot_dist_with_the_package_its_source_names(
    tmp_path: Path,
) -> None:
    """The dist directory is the tip's, in the snapshot, and the package is read from `src`."""
    snapshot = tmp_path / "tree"
    _dist(snapshot, "fence", "fence")
    seen = tmp_path / "seen.txt"
    record = f"open({str(seen)!r}, 'w').write('\\n'.join([*sys.argv[1:], os.getcwd()]))"
    _generator(snapshot, f"import os, sys\n{record}")
    That(stackgraph.real_graph()(snapshot, ["fence"])).equals([])
    *argv, cwd = seen.read_text(encoding="utf-8").splitlines()
    That(argv).equals(["--check", "--dist", str(snapshot / "fence"), "--package", "mikemol.fence"])
    That(cwd).equals(str(snapshot))


def test_a_dist_whose_package_cannot_be_named_refuses_by_name(tmp_path: Path) -> None:
    """Two package directories, or none, under `src/mikemol` leave no package to check."""
    snapshot = tmp_path / "tree"
    _generator(snapshot, "print('fresh')")
    _dist(snapshot, "two", "a", "b")
    _dist(snapshot, "none")
    two, none = stackgraph.real_graph()(snapshot, ["two", "none"])
    needed(two.startswith("two: "))
    needed(none.startswith("none: "))
    Having(two).contains("package")
    Having(none).contains("package")


def test_each_dist_is_judged_alone_and_a_clean_one_does_not_hide_a_stale_one(
    tmp_path: Path,
) -> None:
    """Two dists with graphs: only the stale one is named."""
    snapshot = tmp_path / "tree"
    _dist(snapshot, "hooks", "hooks")
    _dist(snapshot, "fence", "fence")
    _generator(snapshot, _BY_DIST.format(names="{'hooks'}"))
    That(stackgraph.real_graph()(snapshot, ["fence", "hooks"])).equals(
        ["hooks: " + _STALE.format(dist="hooks")]
    )


def test_the_snapshots_generator_wins_over_one_the_checkout_has_on_the_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R1358: the checkout's generator says fresh and the tip's says stale; the tip's is heard."""
    snapshot = tmp_path / "tree"
    checkout = tmp_path / "checkout"
    _dist(snapshot, "hooks", "hooks")
    _generator(snapshot, _BY_DIST.format(names="{'hooks'}"))
    _generator(checkout, "print('graph.json and dag.bzl are fresh')")
    monkeypatch.setenv("PYTHONPATH", str(checkout / "importdag" / "src"))
    That(stackgraph.real_graph()(snapshot, ["hooks"])).equals(
        ["hooks: " + _STALE.format(dist="hooks")]
    )


def test_a_regular_mikemol_package_on_the_callers_path_does_not_hide_the_snapshots_generator(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """N1: a path with `mikemol/__init__.py` would end the namespace search, so it is not passed."""
    snapshot = tmp_path / "tree"
    decoy = tmp_path / "decoy" / "mikemol"
    decoy.mkdir(parents=True)
    (decoy / "__init__.py").write_text("", encoding="utf-8")
    _dist(snapshot, "hooks", "hooks")
    _generator(snapshot, _BY_DIST.format(names="{'hooks'}"))
    monkeypatch.setenv("PYTHONPATH", str(decoy.parent))
    That(stackgraph.real_graph()(snapshot, ["hooks"])).equals(
        ["hooks: " + _STALE.format(dist="hooks")]
    )


def _interpreter_whose_site_holds_a_regular_mikemol(root: Path) -> Path:
    # The shape of bazel's test venv, built by hand (a copy of the interpreter, a pyvenv.cfg beside
    # it and a site-packages with `mikemol/__init__.py`), because the venv module makes a link.
    version = f"python{sys.version_info.major}.{sys.version_info.minor}"
    site = root / "lib" / version / "site-packages"
    (site / "mikemol").mkdir(parents=True)
    (site / "mikemol" / "__init__.py").write_text("", encoding="utf-8")
    (root / "bin").mkdir()
    python = root / "bin" / "python"
    shutil.copy2(sys.executable, python)
    (root / "pyvenv.cfg").write_text(
        f"home = {Path(sys.base_prefix) / 'bin'}\ninclude-system-site-packages = false\n",
        encoding="utf-8",
    )
    return python


def test_a_regular_mikemol_in_the_child_interpreters_own_site_does_not_hide_the_generator(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stack55: bazel's test venv holds a regular `mikemol`, found after the staged sources.

    PEP 420 lets a regular package found anywhere on `sys.path` beat the namespace portions found
    before it, so without `-S` the child cannot find the snapshot's `mikemol.importdag`. The first
    assertion shows the decoy reaches a child that reads its site (the bare interpreter, given the
    staged path, fails exactly so); the second, that the lint's child, which reads none, still
    hears the snapshot's generator.
    """
    python = _interpreter_whose_site_holds_a_regular_mikemol(tmp_path / "venv")
    snapshot = tmp_path / "tree"
    _dist(snapshot, "hooks", "hooks")
    _generator(snapshot, _BY_DIST.format(names="{'hooks'}"))
    staged = {"PYTHONPATH": str(snapshot / "importdag" / "src")}
    code, said = run_process([str(python), "-m", "mikemol.importdag.graph"], snapshot, staged)
    That(code).not_equals(0)
    Having(said).contains("No module named 'mikemol.importdag'")
    monkeypatch.setattr(sys, "executable", str(python))
    That(stackgraph.real_graph()(snapshot, ["hooks"])).equals(
        ["hooks: " + _STALE.format(dist="hooks")]
    )


def test_a_stack_that_changes_the_generator_has_every_committed_graph_judged(
    tmp_path: Path,
) -> None:
    """The gate re-judges every graph with the new generator, so touching importdag asks for all."""
    snapshot = tmp_path / "tree"
    _dist(snapshot, "hooks", "hooks")
    _dist(snapshot, "fence", "fence")
    _dist(snapshot, "importdag", "importdag", graph=False)
    _dist(snapshot, "notes", graph=False)
    _generator(snapshot, _BY_DIST.format(names="{'hooks', 'fence'}"))
    That(stackgraph.real_graph()(snapshot, ["importdag"])).equals(
        ["fence: " + _STALE.format(dist="fence"), "hooks: " + _STALE.format(dist="hooks")]
    )


def test_a_stack_that_changes_a_dist_the_generator_names_has_every_graph_judged(
    tmp_path: Path,
) -> None:
    """A path source of importdag, closed over, is the generator's: touching it asks for all."""
    snapshot = tmp_path / "tree"
    _dist(snapshot, "hooks", "hooks")
    _dist(snapshot, "atomicwrite", "atomicwrite", graph=False)
    (snapshot / "atomicwrite" / "pyproject.toml").write_text(
        '[project]\nname = "mikemol-atomicwrite"\n', encoding="utf-8"
    )
    _generator(
        snapshot,
        _BY_DIST.format(names="{'hooks'}"),
        '[tool.uv.sources]\nmikemol-atomicwrite = { path = "../atomicwrite" }\n',
    )
    That(stackgraph.real_graph()(snapshot, ["atomicwrite"])).equals(
        ["hooks: " + _STALE.format(dist="hooks")]
    )


def test_a_stack_that_leaves_the_generator_alone_judges_only_the_dists_it_touches(
    tmp_path: Path,
) -> None:
    """Touching `fence` alone does not ask about `hooks`, whose stale graph is not this stack's."""
    snapshot = tmp_path / "tree"
    _dist(snapshot, "hooks", "hooks")
    _dist(snapshot, "fence", "fence")
    _generator(snapshot, _BY_DIST.format(names="{'hooks'}"))
    That(stackgraph.real_graph()(snapshot, ["fence"])).equals([])
