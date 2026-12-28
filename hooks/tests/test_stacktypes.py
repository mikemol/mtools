# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses of the submit-time type check: which dists it checks and what it refuses (W1704).

⚑ THE CONTROLS ARE THE REFUSALS AND THE SKIPS: a declaring dist whose environment cannot be built,
a failing mypy and a mypy that dies silently each refuse, a passing one is silent, and a dist with
no `[tool.mypy]` table is never asked for an environment (the lesson of W1866).

⚑ THE ENVIRONMENT COMES FROM THE TIP'S LOCK, AND NOTHING IN THE REAL CHECKOUT IS READ (W4110):
each case hands the check a stand-in `uv` that writes the environment's `mypy` where uv was told
to and records the argv, working directory, environment variable and lock bytes it saw. There is
no checkout here at all, which is the first witness: a new dist with no venv anywhere is judged,
where it used to be refused for lacking one. The stale case plants an environment a previous run
left and shows it replaced from the lock now in the tip.

⚑ THE SIBLING CASES RUN THE REAL MYPY (W3984): a stand-in that records its environment proves only
that a variable was passed, which is a claim about the call and not about the effect. Each case
plants a snapshot where `mikemol` is a PEP 420 namespace split across two roots (the dist's `src`
and a sibling's `src`) and asks mypy itself; each carries a CONTROL that the same plant fails
without the staged sibling, so a pass is the staged sources' doing. The stale case exists because
`MYPYPATH` LOSES to an installed copy of a namespace member (see `stacktypes`), which only the real
mypy shows.
"""

from __future__ import annotations

import json
import os
import stat
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from mikemol.expect import Having, That, holds, needed

from mikemol.hooks import stackmutants, stacktypes
from mikemol.hooks.payload import as_record
from mikemol.hooks.runproc import run_process

if TYPE_CHECKING:
    from collections.abc import Sequence

_CONFIG = "[tool.mypy]\nstrict = true\nfiles = ['src']\nmypy_path = 'src'\n"
_CONFIG += "explicit_package_bases = true\n"
_USES_HELPER = "from mikemol.sib import helper\n\n\ndef use() -> int:\n    return helper()\n"
_HELPER = "def helper() -> int:\n    return 1\n"
_QUIET = "print('Success: no issues found')"
_LOCK = "version = 1\n"
_LEFTPAD = "error: Failed to download `leftpad==1.0.0`: no cached wheel and the network is off"


def _declare(
    snapshot: Path, dist: str, text: str = "[tool.mypy]\nstrict = true\n", lock: str = _LOCK
) -> None:
    (snapshot / dist).mkdir(parents=True, exist_ok=True)
    (snapshot / dist / "pyproject.toml").write_text(text, encoding="utf-8")
    if lock:
        (snapshot / dist / "uv.lock").write_text(lock, encoding="utf-8")


def _executable(path: Path, body: str) -> str:
    # A script run by the interpreter running this test.
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!{sys.executable}\n{body}\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return str(path)


def _uv(root: Path, mypy_body: str) -> str:
    # A stand-in for `uv sync`: it writes `mypy_body` as the `mypy` of the environment it is told to
    # build (UV_PROJECT_ENVIRONMENT) and records what it saw, in `root/uv.json`.
    mypy = _executable(root / "mypy-body", mypy_body)
    body = (
        "import json, os, pathlib, sys\n"
        "here = pathlib.Path.cwd()\n"
        "environment = pathlib.Path(os.environ['UV_PROJECT_ENVIRONMENT'])\n"
        "(environment / 'bin').mkdir(parents=True, exist_ok=True)\n"
        "made = environment / 'bin' / 'mypy'\n"
        f"made.write_text(pathlib.Path({mypy!r}).read_text())\n"
        "made.chmod(0o755)\n"
        "seen = {'argv': sys.argv[1:], 'cwd': str(here), 'environment': str(environment),\n"
        "        'lock': (here / 'uv.lock').read_text()}\n"
        f"pathlib.Path({str(root / 'uv.json')!r}).write_text(json.dumps(seen))\n"
    )
    return _executable(root / "uv", body)


def _failing_uv(root: Path, said: str, code: int = 2) -> str:
    # A stand-in for a `uv sync` that fails the way uv does: its reason on standard error.
    body = f"import sys\nsys.stderr.write({said!r} + '\\n')\nsys.exit({code})"
    return _executable(root / "uv", body)


def _saw(root: Path) -> dict[str, object]:
    loaded: object = json.loads((root / "uv.json").read_text(encoding="utf-8"))
    return as_record(loaded)


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _sources(*names: str) -> str:
    return "[tool.uv.sources]\n" + "".join(f"{n} = {{ path = '../{n}' }}\n" for n in names)


_ON_SIB = _sources("sib")


def _dist(snapshot: Path, body: str = _USES_HELPER, sources: str = _ON_SIB) -> None:
    # The dist `typed` under `mikemol`, importing `mikemol.sib`, naming `sib` as a path source.
    _declare(snapshot, "typed", _CONFIG + sources)
    _write(snapshot / "typed" / "src" / "mikemol" / "typed" / "use.py", body)


def _sibling(snapshot: Path, name: str = "sib", body: str = _HELPER, sources: str = "") -> None:
    _declare(snapshot, name, f"[project]\nname = 'mikemol-{name}'\n" + sources)
    _write(snapshot / name / "src" / "mikemol" / name / "__init__.py", body)


def _real_body() -> str:
    # The real mypy module, run by the interpreter running this test, whose import path it is given
    # at the END so a PYTHONPATH the caller sets still leads and the module is found under bazel.
    script = f"import runpy, sys\nsys.path.extend({sys.path!r})\nsys.argv[0] = 'mypy'\n"
    return script + "runpy.run_module('mypy', run_name='__main__')"


def _real(root: Path) -> str:
    # A stand-in uv whose environment holds the real mypy.
    return _uv(root, _real_body())


def _alone(root: Path, snapshot: Path) -> tuple[int, str]:
    # The same real mypy over the same dist with NO sibling on the path: the control.
    return run_process([_executable(root / "alone" / "mypy", _real_body())], snapshot / "typed")


def test_only_a_dist_with_a_mypy_table_is_checked(tmp_path: Path) -> None:
    """A pyproject without the table, and a dist without a pyproject, are not asked about mypy."""
    _declare(tmp_path, "typed")
    _declare(tmp_path, "plain", "[project]\nname = 'plain'\n")
    That(stacktypes.typed_dists(tmp_path, ["plain", "typed", "absent"])).equals(["typed"])


def test_a_repo_with_no_typed_dist_needs_no_environment(tmp_path: Path) -> None:
    """Estate's layout: nothing declares the table, so no environment is built and uv never runs."""
    _declare(tmp_path, "plain", "[project]\nname = 'plain'\n")
    lint = stacktypes.real_types(str(tmp_path / "no-uv-here"))
    That(lint(tmp_path, ["plain", "src", "tests"])).equals([])


def test_a_new_dist_with_no_checkout_venv_is_judged_from_its_own_lock(tmp_path: Path) -> None:
    """W4110, witness (i): no venv exists anywhere, and the dist is still typed, from its lock."""
    snapshot, root = tmp_path / "ns" / "repo" / "tree", tmp_path / "real"
    _declare(snapshot, "typed", lock="version = 1\n# the tip's own lock\n")
    That(stacktypes.real_types(_uv(root, _QUIET))(snapshot, ["typed"])).equals([])
    saw = _saw(root)
    That(saw["argv"]).equals(["sync", "--offline", "--frozen", "--no-install-project"])
    That(Path(str(saw["cwd"])).resolve()).equals((snapshot / "typed").resolve())
    That(saw["environment"]).equals(str(snapshot.parent / "mypy-venv" / "typed"))
    That(saw["lock"]).equals("version = 1\n# the tip's own lock\n")


def test_an_environment_an_earlier_run_left_is_rebuilt_from_the_tips_lock(tmp_path: Path) -> None:
    """W4110, witness (ii): the STALE case. A leftover environment is replaced, never read."""
    snapshot, root = tmp_path / "ns" / "repo" / "tree", tmp_path / "real"
    _declare(snapshot, "typed", lock="version = 1\n# the lock now in the tip\n")
    left = snapshot.parent / "mypy-venv" / "typed"
    _executable(left / "bin" / "mypy", "import sys\nprint('src/a.py:1: error: stale')\nsys.exit(1)")
    (left / "leftover").write_text("from the earlier run", encoding="utf-8")
    That(stacktypes.real_types(_uv(root, _QUIET))(snapshot, ["typed"])).equals([])
    holds(not (left / "leftover").exists())
    That(_saw(root)["lock"]).equals("version = 1\n# the lock now in the tip\n")


def test_a_wheel_the_offline_cache_lacks_refuses_naming_the_package(tmp_path: Path) -> None:
    """W4110, witness (iii): uv's own line, with the package in it, is the refusal. Not a pass."""
    snapshot, root = tmp_path / "ns" / "repo" / "tree", tmp_path / "real"
    _declare(snapshot, "typed")
    problems = stacktypes.real_types(_failing_uv(root, _LEFTPAD))(snapshot, ["typed"])
    That(problems).equals([f"typed: {_LEFTPAD}"])


def test_a_dist_with_no_lock_in_the_tip_refuses_and_runs_no_uv(tmp_path: Path) -> None:
    """Nothing to build from: refused by name, and uv is never asked."""
    snapshot, root = tmp_path / "ns" / "repo" / "tree", tmp_path / "real"
    _declare(snapshot, "typed", lock="")
    problems = stacktypes.real_types(_uv(root, _QUIET))(snapshot, ["typed"])
    That(problems).equals(["typed: the tip has no uv.lock to build its mypy environment from"])
    holds(not (root / "uv.json").exists())


def test_a_uv_that_dies_silently_still_refuses(tmp_path: Path) -> None:
    """A silent failure says nothing about why, so the refusal says what it can: the exit code."""
    snapshot, root = tmp_path / "ns" / "repo" / "tree", tmp_path / "real"
    _declare(snapshot, "typed")
    silent = stacktypes.real_types(_failing_uv(root, "", 3))(snapshot, ["typed"])
    That(silent).equals(["typed: uv exited 3 with no output"])


@pytest.mark.parametrize("name", ["no-such-uv-anywhere-w4110", "no-uv-dir/no-such-uv"])
def test_a_uv_that_resolves_to_nothing_is_refused_as_not_installed_for_each_dist(
    tmp_path: Path, name: str
) -> None:
    """W4110 review F1: a bare name that resolves to nothing used to read as 127 with no output.

    The name is resolved once, before any dist is judged, so the line says uv is missing and names
    every declaring dist, and no environment is attempted for any of them.
    """
    snapshot = tmp_path / "ns" / "repo" / "tree"
    _declare(snapshot, "typed")
    _declare(snapshot, "other")
    absolute = str(tmp_path / "absent" / "uv")
    for asked in (name, absolute):
        problems = stacktypes.real_types(asked)(snapshot, ["typed", "other"])
        That(problems).equals(
            [
                f"typed: uv is not installed: `{asked}` resolves to no executable",
                f"other: uv is not installed: `{asked}` resolves to no executable",
            ]
        )
    holds(not (snapshot.parent / "mypy-venv").exists())


def test_a_lock_that_builds_an_environment_without_mypy_refuses(tmp_path: Path) -> None:
    """A dist whose dev group lacks mypy is told so, not passed and not left to a missing file."""
    snapshot, root = tmp_path / "ns" / "repo" / "tree", tmp_path / "real"
    _declare(snapshot, "typed")
    idle = _executable(root / "uv", "pass")
    problems = stacktypes.real_types(idle)(snapshot, ["typed"])
    That(problems).equals(["typed: its uv.lock builds an environment with no mypy in it"])


def test_mypy_lines_are_named_per_dist_and_a_clean_run_is_silent(tmp_path: Path) -> None:
    """The errors come back prefixed by their dist; exit 0 contributes nothing."""
    snapshot = tmp_path / "ns" / "repo" / "tree"
    _declare(snapshot, "typed")
    failing = "import sys\nprint('src/a.py:1: error: bad')\nsys.exit(1)"
    lint = stacktypes.real_types(_uv(tmp_path / "bad", failing))
    That(lint(snapshot, ["typed"])).equals(["typed: src/a.py:1: error: bad"])
    That(stacktypes.real_types(_uv(tmp_path / "good", _QUIET))(snapshot, ["typed"])).equals([])


def test_mypy_runs_in_the_snapshot_dist_with_its_cache_beside_the_tree(tmp_path: Path) -> None:
    """The working directory is the tip's dist and the cache is outside the snapshot tree."""
    snapshot = tmp_path / "ns" / "repo" / "tree"
    _declare(snapshot, "typed")
    script = "import os, sys\nprint(os.getcwd(), *sys.argv[1:])\nsys.exit(1)"
    (line,) = stacktypes.real_types(_uv(tmp_path / "real", script))(snapshot, ["typed"])
    cache = snapshot.parent / "mypy-cache" / "typed"
    That(line).equals(f"typed: {snapshot / 'typed'} --cache-dir={cache}")


def test_a_mypy_that_dies_without_output_still_refuses(tmp_path: Path) -> None:
    """Exit non-zero without a word is a refusal naming the exit, never a pass."""
    snapshot = tmp_path / "ns" / "repo" / "tree"
    _declare(snapshot, "typed")
    lint = stacktypes.real_types(_uv(tmp_path / "real", "import sys\nsys.exit(2)"))
    That(lint(snapshot, ["typed"])).equals(["typed: mypy exited 2 with no output"])


def test_chain_keeps_every_lints_problems_in_order(tmp_path: Path) -> None:
    """One lint failing does not hide the next: both sets of problems come back, in order."""

    def first(_snapshot: Path, _dists: Sequence[str]) -> list[str]:
        return ["a"]

    def second(_snapshot: Path, dists: Sequence[str]) -> list[str]:
        return [f"b:{','.join(dists)}"]

    That(stackmutants.chain(first, second)(tmp_path, ["x", "y"])).equals(["a", "b:x,y"])
    That(stackmutants.chain()(tmp_path, ["x"])).equals([])


def test_a_sibling_is_left_out_of_the_sync_by_the_name_its_own_pyproject_gives(
    tmp_path: Path,
) -> None:
    """The lock may name a sibling's wheel, stale or unbuildable offline: typed from source."""
    snapshot, root = tmp_path / "ns" / "repo" / "tree", tmp_path / "real"
    _dist(snapshot)
    _sibling(snapshot, sources=_sources("sib2"))
    _sibling(snapshot, "sib2", "def deep() -> int:\n    return 2\n")
    That(stacktypes.real_types(_uv(root, _QUIET))(snapshot, ["typed"])).equals([])
    That(_saw(root)["argv"]).equals(
        [
            *["sync", "--offline", "--frozen", "--no-install-project"],
            *["--no-install-package", "mikemol-sib"],
            *["--no-install-package", "mikemol-sib2"],
        ]
    )


def test_a_sibling_whose_table_names_no_project_adds_nothing_to_leave_out(tmp_path: Path) -> None:
    """There is no name to pass `--no-install-package`, so the sibling contributes none."""
    snapshot = tmp_path / "ns" / "repo" / "tree"
    _declare(snapshot, "named", "[project]\nname = 'mikemol-named'\n")
    _declare(snapshot, "bare", "[tool.other]\nx = 1\n")
    sources = [snapshot / "bare" / "src", snapshot / "named" / "src"]
    That(stacktypes.sibling_names(sources)).equals(["mikemol-named"])


def test_a_sibling_the_lock_lacks_is_typed_from_the_tips_own_source(tmp_path: Path) -> None:
    """ABSENT (W3468): the environment has no sibling, the snapshot does, and real mypy passes."""
    snapshot, root = tmp_path / "ns" / "repo" / "tree", tmp_path / "real"
    _dist(snapshot)
    _sibling(snapshot)
    code, said = _alone(root, snapshot)
    That(code).not_equals(0)
    Having(said).contains("mikemol.sib")
    That(stacktypes.real_types(_real(root))(snapshot, ["typed"])).equals([])


def test_a_stale_installed_sibling_loses_to_the_staged_copy_ahead_of_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """STALE (W3967): the venv's copy lacks a name the tip uses; the staged copy leads it."""
    snapshot, root = tmp_path / "ns" / "repo" / "tree", tmp_path / "real"
    installed = tmp_path / "site"
    _write(installed / "mikemol" / "sib" / "__init__.py", "OLD = 1\n")
    _write(installed / "mikemol" / "sib" / "py.typed", "")
    monkeypatch.setenv("PYTHONPATH", os.pathsep.join([str(installed), *sys.path]))
    _dist(snapshot)
    _sibling(snapshot)
    code, said = _alone(root, snapshot)
    That(code).not_equals(0)
    Having(said).contains("helper")
    That(stacktypes.real_types(_real(root))(snapshot, ["typed"])).equals([])


def test_a_name_the_tips_sibling_lacks_is_refused_naming_it(tmp_path: Path) -> None:
    """The tip's sibling source is the judge: a name it does not define fails the dist's file."""
    snapshot, root = tmp_path / "ns" / "repo" / "tree", tmp_path / "real"
    _dist(snapshot)
    _sibling(snapshot, body="OTHER = 1\n")
    (problem, *_) = stacktypes.real_types(_real(root))(snapshot, ["typed"])
    needed(problem.startswith("typed: src/mikemol/typed/use.py:1"))
    Having(problem).contains("helper")


def test_a_sibling_of_a_sibling_is_on_the_path_too(tmp_path: Path) -> None:
    """The set is closed over a sibling's own path sources, so a transitive import resolves."""
    snapshot, root = tmp_path / "ns" / "repo" / "tree", tmp_path / "real"
    _dist(snapshot)
    again = "from mikemol.sib2 import deep as helper\n\n__all__ = ['helper']\n"
    _sibling(snapshot, body=again)
    _sibling(snapshot, "sib2", "def deep() -> int:\n    return 2\n")
    lint = stacktypes.real_types(_real(root))
    # the control: sib names no sib2, so sib2 is never staged, `helper` is Any and the dist's file
    # is refused for returning it
    staged, _why = stacktypes.sibling_sources(snapshot, "typed")
    That([path.parent.name for path in staged]).equals(["sib"])
    (problem, *_) = lint(snapshot, ["typed"])
    needed(problem.startswith("typed: src/mikemol/typed/use.py:"))
    Having(problem).contains("Any")
    _sibling(snapshot, body=again, sources=_sources("sib2"))
    found, why = stacktypes.sibling_sources(snapshot, "typed")
    That([path.parent.name for path in found]).equals(["sib", "sib2"])
    That(why).equals([])
    That(lint(snapshot, ["typed"])).equals([])


def test_two_siblings_that_name_each_other_end_the_walk(tmp_path: Path) -> None:
    """A cycle between siblings is walked once, never forever."""
    snapshot = tmp_path / "ns" / "repo" / "tree"
    _dist(snapshot)
    _sibling(snapshot, sources=_sources("sib2"))
    _sibling(snapshot, "sib2", sources=_sources("sib"))
    found, why = stacktypes.sibling_sources(snapshot, "typed")
    That([path.parent.name for path in found]).equals(["sib", "sib2"])
    That(why).equals([])


@pytest.mark.parametrize(
    ("setup", "said"),
    [
        ("ghost", "sibling ghost has no src in the snapshot"),
        ("leaves", "leaves the snapshot"),
        ("broken", "pyproject.toml cannot be read for path sources"),
    ],
    ids=["no-src", "leaves-the-snapshot", "unreadable-pyproject"],
)
def test_a_sibling_that_cannot_be_read_refuses_by_name(
    tmp_path: Path, setup: str, said: str
) -> None:
    """A sibling absent, outside the snapshot or unreadable is named, never import-not-found."""
    snapshot, root = tmp_path / "ns" / "repo" / "tree", tmp_path / "real"
    if setup == "ghost":
        _dist(snapshot, sources=_sources("ghost"))
    elif setup == "leaves":
        _dist(snapshot, sources="[tool.uv.sources]\nsib = { path = '../../../elsewhere' }\n")
    else:
        _dist(snapshot)
        _write(snapshot / "sib" / "src" / "mikemol" / "sib" / "__init__.py", _HELPER)
        _write(snapshot / "sib" / "pyproject.toml", "[unclosed\n")
    (problem,) = stacktypes.real_types(_real(root))(snapshot, ["typed"])
    needed(problem.startswith("typed: "))
    Having(problem).contains(said)


def test_an_error_in_a_sibling_is_not_the_dists_verdict_but_the_dists_own_is(
    tmp_path: Path,
) -> None:
    """The sibling's own strictness and third-party imports are its gate's; the dist's are ours."""
    snapshot, root = tmp_path / "ns" / "repo" / "tree", tmp_path / "real"
    _dist(snapshot)
    _sibling(
        snapshot,
        body=_HELPER + "\nimport not_installed_anywhere\n\n\ndef bad() -> int:\n    return 'x'\n",
    )
    lint = stacktypes.real_types(_real(root))
    # the control: followed normally, the sibling's errors would be the dist's refusal
    followed = {**os.environ, "MYPYPATH": str(snapshot / "sib" / "src")}
    mypy = _executable(root / "alone" / "mypy", _real_body())
    loud = run_process([mypy], snapshot / "typed", followed)
    That(loud[0]).not_equals(0)
    Having(loud[1]).contains("sib/src")
    That(lint(snapshot, ["typed"])).equals([])
    _write(snapshot / "typed" / "src" / "mikemol" / "typed" / "own.py", "VALUE: int = 'text'\n")
    (problem, *_) = lint(snapshot, ["typed"])
    needed(problem.startswith("typed: src/mikemol/typed/own.py:1"))
