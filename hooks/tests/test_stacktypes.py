# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses of the submit-time type check: which dists it checks and what it refuses (W1704).

⚑ THE CONTROLS ARE THE REFUSALS AND THE SKIPS: a declaring dist with no venv, a failing mypy and a
mypy that dies silently each refuse, a passing one is silent, and a dist with no `[tool.mypy]`
table is never asked for a venv (the lesson of W1866).

⚑ THE SIBLING CASES RUN THE REAL MYPY (W3984): a stand-in that records its environment proves only
that a variable was passed, which is a claim about the call and not about the effect. Each case
plants a snapshot where `mikemol` is a PEP 420 namespace split across two roots (the dist's `src`
and a sibling's `src`) and asks mypy itself; each carries a CONTROL that the same plant fails
without the staged sibling, so a pass is the staged sources' doing. The stale case exists because
`MYPYPATH` LOSES to an installed copy of a namespace member (see `stacktypes`), which only the real
mypy shows.
"""

from __future__ import annotations

import os
import stat
import sys
from typing import TYPE_CHECKING

import pytest

from mikemol.hooks import stackmutants, stacktypes
from mikemol.hooks.runproc import run_process

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

_CONFIG = "[tool.mypy]\nstrict = true\nfiles = ['src']\nmypy_path = 'src'\n"
_CONFIG += "explicit_package_bases = true\n"
_USES_HELPER = "from mikemol.sib import helper\n\n\ndef use() -> int:\n    return helper()\n"
_HELPER = "def helper() -> int:\n    return 1\n"


def _declare(snapshot: Path, dist: str, text: str = "[tool.mypy]\nstrict = true\n") -> None:
    (snapshot / dist).mkdir(parents=True, exist_ok=True)
    (snapshot / dist / "pyproject.toml").write_text(text, encoding="utf-8")


def _mypy(root: Path, dist: str, script: str) -> Path:
    # A stand-in for the dist's mypy: a script that records its argv and working directory.
    path = root / dist / ".venv" / "bin" / "mypy"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!{sys.executable}\n{script}\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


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
    _declare(snapshot, name, "[project]\nname = 'x'\n" + sources)
    _write(snapshot / name / "src" / "mikemol" / name / "__init__.py", body)


def _real(root: Path) -> Path:
    # The real mypy module, run by the interpreter running this test, whose import path it is given
    # at the END so a PYTHONPATH the caller sets still leads and the module is found under bazel.
    script = f"import runpy, sys\nsys.path.extend({sys.path!r})\nsys.argv[0] = 'mypy'\n"
    return _mypy(root, "typed", script + "runpy.run_module('mypy', run_name='__main__')")


def _alone(root: Path, snapshot: Path) -> tuple[int, str]:
    # The same real mypy over the same dist with NO sibling on the path: the control.
    return run_process([str(_real(root))], snapshot / "typed")


def test_only_a_dist_with_a_mypy_table_is_checked(tmp_path: Path) -> None:
    """A pyproject without the table, and a dist without a pyproject, are not asked about mypy."""
    _declare(tmp_path, "typed")
    _declare(tmp_path, "plain", "[project]\nname = 'plain'\n")
    assert stacktypes.typed_dists(tmp_path, ["plain", "typed", "absent"]) == ["typed"]


def test_a_repo_with_no_typed_dist_needs_no_mypy(tmp_path: Path) -> None:
    """Estate's layout: nothing declares the table, so nothing is refused for a missing venv."""
    _declare(tmp_path, "plain", "[project]\nname = 'plain'\n")
    assert stacktypes.real_types(tmp_path)(tmp_path, ["plain", "src", "tests"]) == []


def test_a_declaring_dist_with_no_mypy_refuses_and_says_how_to_build_it(tmp_path: Path) -> None:
    """A check that cannot run is not a pass."""
    _declare(tmp_path, "typed")
    problems = stacktypes.real_types(tmp_path)(tmp_path, ["typed"])
    assert len(problems) == 1
    assert "is missing: build it" in problems[0]


def test_mypy_lines_are_named_per_dist_and_a_clean_run_is_silent(tmp_path: Path) -> None:
    """The errors come back prefixed by their dist; exit 0 contributes nothing."""
    snapshot = tmp_path / "ns" / "repo" / "tree"
    root = tmp_path / "real"
    _declare(snapshot, "typed")
    _mypy(root, "typed", "import sys\nprint('src/a.py:1: error: bad')\nsys.exit(1)")
    lint = stacktypes.real_types(root)
    assert lint(snapshot, ["typed"]) == ["typed: src/a.py:1: error: bad"]
    _mypy(root, "typed", "print('Success: no issues found')")
    assert lint(snapshot, ["typed"]) == []


def test_mypy_runs_in_the_snapshot_dist_with_its_cache_beside_the_tree(tmp_path: Path) -> None:
    """The working directory is the tip's dist and the cache is outside the snapshot tree."""
    snapshot = tmp_path / "ns" / "repo" / "tree"
    root = tmp_path / "real"
    _declare(snapshot, "typed")
    script = "import os, sys\nprint(os.getcwd(), *sys.argv[1:])\nsys.exit(1)"
    _mypy(root, "typed", script)
    (line,) = stacktypes.real_types(root)(snapshot, ["typed"])
    cache = snapshot.parent / "mypy-cache" / "typed"
    assert line == f"typed: {snapshot / 'typed'} --cache-dir={cache}"


def test_a_mypy_that_dies_without_output_still_refuses(tmp_path: Path) -> None:
    """Exit non-zero without a word is a refusal naming the exit, never a pass."""
    snapshot = tmp_path / "ns" / "repo" / "tree"
    root = tmp_path / "real"
    _declare(snapshot, "typed")
    _mypy(root, "typed", "import sys\nsys.exit(2)")
    problems = stacktypes.real_types(root)(snapshot, ["typed"])
    assert problems == ["typed: mypy exited 2 with no output"]


def test_chain_keeps_every_lints_problems_in_order(tmp_path: Path) -> None:
    """One lint failing does not hide the next: both sets of problems come back, in order."""

    def first(_snapshot: Path, _dists: Sequence[str]) -> list[str]:
        return ["a"]

    def second(_snapshot: Path, dists: Sequence[str]) -> list[str]:
        return [f"b:{','.join(dists)}"]

    assert stackmutants.chain(first, second)(tmp_path, ["x", "y"]) == ["a", "b:x,y"]
    assert stackmutants.chain()(tmp_path, ["x"]) == []


def test_a_sibling_the_venv_lacks_is_typed_from_the_tips_own_source(tmp_path: Path) -> None:
    """ABSENT (W3468): the venv has no sibling, the snapshot does, and real mypy passes the tip."""
    snapshot, root = tmp_path / "ns" / "repo" / "tree", tmp_path / "real"
    _dist(snapshot)
    _sibling(snapshot)
    code, said = _alone(root, snapshot)
    assert code != 0
    assert "mikemol.sib" in said
    assert stacktypes.real_types(root)(snapshot, ["typed"]) == []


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
    assert code != 0
    assert "helper" in said
    assert stacktypes.real_types(root)(snapshot, ["typed"]) == []


def test_a_name_the_tips_sibling_lacks_is_refused_naming_it(tmp_path: Path) -> None:
    """The tip's sibling source is the judge: a name it does not define fails the dist's file."""
    snapshot, root = tmp_path / "ns" / "repo" / "tree", tmp_path / "real"
    _dist(snapshot)
    _sibling(snapshot, body="OTHER = 1\n")
    _real(root)
    (problem, *_) = stacktypes.real_types(root)(snapshot, ["typed"])
    assert problem.startswith("typed: src/mikemol/typed/use.py:1")
    assert "helper" in problem


def test_a_sibling_of_a_sibling_is_on_the_path_too(tmp_path: Path) -> None:
    """The set is closed over a sibling's own path sources, so a transitive import resolves."""
    snapshot, root = tmp_path / "ns" / "repo" / "tree", tmp_path / "real"
    _dist(snapshot)
    again = "from mikemol.sib2 import deep as helper\n\n__all__ = ['helper']\n"
    _sibling(snapshot, body=again)
    _sibling(snapshot, "sib2", "def deep() -> int:\n    return 2\n")
    _real(root)
    # the control: sib names no sib2, so sib2 is never staged, `helper` is Any and the dist's file
    # is refused for returning it
    staged, _why = stacktypes.sibling_sources(snapshot, "typed")
    assert [path.parent.name for path in staged] == ["sib"]
    (problem, *_) = stacktypes.real_types(root)(snapshot, ["typed"])
    assert problem.startswith("typed: src/mikemol/typed/use.py:")
    assert "Any" in problem
    _sibling(snapshot, body=again, sources=_sources("sib2"))
    found, why = stacktypes.sibling_sources(snapshot, "typed")
    assert [path.parent.name for path in found] == ["sib", "sib2"]
    assert why == []
    assert stacktypes.real_types(root)(snapshot, ["typed"]) == []


def test_two_siblings_that_name_each_other_end_the_walk(tmp_path: Path) -> None:
    """A cycle between siblings is walked once, never forever."""
    snapshot = tmp_path / "ns" / "repo" / "tree"
    _dist(snapshot)
    _sibling(snapshot, sources=_sources("sib2"))
    _sibling(snapshot, "sib2", sources=_sources("sib"))
    found, why = stacktypes.sibling_sources(snapshot, "typed")
    assert [path.parent.name for path in found] == ["sib", "sib2"]
    assert why == []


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
    _real(root)
    if setup == "ghost":
        _dist(snapshot, sources=_sources("ghost"))
    elif setup == "leaves":
        _dist(snapshot, sources="[tool.uv.sources]\nsib = { path = '../../../elsewhere' }\n")
    else:
        _dist(snapshot)
        _write(snapshot / "sib" / "src" / "mikemol" / "sib" / "__init__.py", _HELPER)
        _write(snapshot / "sib" / "pyproject.toml", "[unclosed\n")
    (problem,) = stacktypes.real_types(root)(snapshot, ["typed"])
    assert problem.startswith("typed: ")
    assert said in problem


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
    mypy = _real(root)
    # the control: followed normally, the sibling's errors would be the dist's refusal
    followed = {**os.environ, "MYPYPATH": str(snapshot / "sib" / "src")}
    loud = run_process([str(mypy)], snapshot / "typed", followed)
    assert loud[0] != 0
    assert "sib/src" in loud[1]
    assert stacktypes.real_types(root)(snapshot, ["typed"]) == []
    _write(snapshot / "typed" / "src" / "mikemol" / "typed" / "own.py", "VALUE: int = 'text'\n")
    (problem, *_) = stacktypes.real_types(root)(snapshot, ["typed"])
    assert problem.startswith("typed: src/mikemol/typed/own.py:1")
