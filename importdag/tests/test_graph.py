# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The distribution graph: import edges derived, reads declared, one file for three consumers."""

import json
from pathlib import Path
from typing import cast

import pytest
from mikemol.expect import Having, That, needed

from mikemol.importdag import graph

_PKG = "demo.pkg"
_BETA = "src/demo/pkg/beta.py"


def _dist(tmp_path: Path) -> Path:
    src = tmp_path / "src" / "demo" / "pkg"
    src.mkdir(parents=True)
    (tmp_path / "tests").mkdir()
    (src / "__init__.py").write_text("", encoding="utf-8")
    (src / "alpha.py").write_text("from demo.pkg import beta\nimport demo.pkg.gamma\n", "utf-8")
    (src / "beta.py").write_text("from demo.pkg.gamma import thing\n", encoding="utf-8")
    (src / "gamma.py").write_text("import os\n\nthing = os.sep\n", encoding="utf-8")
    (tmp_path / "tests" / "test_alpha.py").write_text("from demo.pkg import alpha\n", "utf-8")
    return tmp_path


def _declare(dist: Path, reads: dict[str, list[str]]) -> None:
    (dist / "reads.json").write_text(json.dumps(reads), encoding="utf-8")


def _modules(doc: dict[str, object]) -> dict[str, graph.Entry]:
    return cast("dict[str, graph.Entry]", doc["modules"])


def test_all_three_spellings_of_a_package_import_are_edges(tmp_path: Path) -> None:
    """A plain import, a from-package import and a from-module import each name the module."""
    mods = _modules(graph.build(_dist(tmp_path), _PKG))
    alpha = mods["src/demo/pkg/alpha.py"]["imports"]
    That(alpha).equals([_BETA, "src/demo/pkg/gamma.py"])
    That(mods[_BETA]["imports"]).equals(["src/demo/pkg/gamma.py"])


def test_a_module_outside_the_package_is_not_an_edge(tmp_path: Path) -> None:
    """The standard library and third parties are not this graph's nodes."""
    mods = _modules(graph.build(_dist(tmp_path), _PKG))
    That(mods["src/demo/pkg/gamma.py"]["imports"]).equals([])


def test_a_module_that_names_itself_has_no_edge_to_itself(tmp_path: Path) -> None:
    """A self-import is not a dependency, and a cone must not loop on it."""
    dist = _dist(tmp_path)
    own = dist / "src" / "demo" / "pkg" / "gamma.py"
    own.write_text("import demo.pkg.gamma\n", encoding="utf-8")
    mods = _modules(graph.build(dist, _PKG))
    That(mods["src/demo/pkg/gamma.py"]["imports"]).equals([])


def _typed(dist: Path, body: str) -> graph.Entry:
    (dist / "src" / "demo" / "pkg" / "delta.py").write_text(body, encoding="utf-8")
    return _modules(graph.build(dist, _PKG))["src/demo/pkg/delta.py"]


def test_an_import_only_under_type_checking_is_marked_typing_only(tmp_path: Path) -> None:
    """The edge stays in imports, and typing_only names it, in both spellings of the guard."""
    guard = "if TYPE_CHECKING:\n    from demo.pkg import beta\n"
    plain = _typed(_dist(tmp_path / "a"), "from typing import TYPE_CHECKING\n" + guard)
    That(plain["imports"]).equals([_BETA])
    That(plain["typing_only"]).equals([_BETA])
    dotted = "import typing\nif typing.TYPE_CHECKING:\n    from demo.pkg import beta\n"
    That(_typed(_dist(tmp_path / "b"), dotted)["typing_only"]).equals([_BETA])


def test_an_import_also_made_outside_the_guard_is_not_typing_only(tmp_path: Path) -> None:
    """A real import elsewhere makes the edge a run-time one, whatever the guard says."""
    body = (
        "from typing import TYPE_CHECKING\n"
        "from demo.pkg import beta\n"
        "if TYPE_CHECKING:\n    from demo.pkg import beta, gamma\n"
    )
    entry = _typed(_dist(tmp_path), body)
    That(entry["imports"]).equals([_BETA, "src/demo/pkg/gamma.py"])
    That(entry["typing_only"]).equals(["src/demo/pkg/gamma.py"])


def test_the_conftest_is_support_with_its_own_edges_and_never_a_test(tmp_path: Path) -> None:
    """Every test loads it, so its imports are held; it is not under tests, and absent is empty."""
    dist = _dist(tmp_path)
    That(graph.build(dist, _PKG)["support"]).equals({})
    (dist / "tests" / "conftest.py").write_text("from demo.pkg import beta\n", encoding="utf-8")
    doc = graph.build(dist, _PKG)
    support = cast("dict[str, graph.Entry]", doc["support"])
    That(support["tests/conftest.py"]["imports"]).equals([_BETA])
    Having(cast("dict[str, graph.Entry]", doc["tests"])).lacks("tests/conftest.py")


def test_a_test_lists_the_modules_it_imports(tmp_path: Path) -> None:
    """The graph covers tests as well as modules, since a test is what a change must rerun."""
    doc = graph.build(_dist(tmp_path), _PKG)
    tests = cast("dict[str, graph.Entry]", doc["tests"])
    That(tests["tests/test_alpha.py"]["imports"]).equals(["src/demo/pkg/alpha.py"])


def test_a_declared_read_is_carried_beside_the_import_edges(tmp_path: Path) -> None:
    """A file read without being imported is an edge a cone can follow."""
    dist = _dist(tmp_path)
    (dist / "shapes.ttl").write_text("", encoding="utf-8")
    _declare(dist, {_BETA: ["shapes.ttl"]})
    mods = _modules(graph.build(dist, _PKG))
    That(mods[_BETA]["reads"]).equals(["shapes.ttl"])
    That(mods["src/demo/pkg/alpha.py"]["reads"]).equals([])


def test_a_declared_read_of_a_file_that_is_not_there_is_refused(tmp_path: Path) -> None:
    """A dangling edge would send a cone to nothing."""
    dist = _dist(tmp_path)
    _declare(dist, {_BETA: ["no.ttl"]})
    with pytest.raises(ValueError, match="not there"):
        graph.build(dist, _PKG)


def test_a_declaration_for_a_module_that_does_not_exist_is_refused(tmp_path: Path) -> None:
    """The owner of a read must be a module or test of the distribution."""
    dist = _dist(tmp_path)
    _declare(dist, {"src/demo/pkg/ghost.py": []})
    with pytest.raises(ValueError, match="no module or test"):
        graph.build(dist, _PKG)


def test_check_is_stale_until_written_and_fresh_after(tmp_path: Path) -> None:
    """The generated file is byte-compared, as dag.bzl is."""
    dist = _dist(tmp_path)
    args = ["--dist", str(dist), "--package", _PKG]
    That(graph.main([*args, "--check"])).equals(graph.EXIT_STALE)
    That(graph.main([*args, "--write"])).equals(0)
    That(graph.main([*args, "--check"])).equals(0)
    (dist / "src" / "demo" / "pkg" / "gamma.py").write_text("import demo.pkg.beta\n", "utf-8")
    That(graph.main([*args, "--check"])).equals(graph.EXIT_STALE)


def test_the_same_graph_is_written_as_a_file_a_build_file_can_load(tmp_path: Path) -> None:
    """dag.bzl is the header plus GRAPH = the document, so the two files cannot disagree."""
    dist = _dist(tmp_path)
    args = ["--dist", str(dist), "--package", _PKG]
    That(graph.main([*args, "--write"])).equals(0)
    bzl = (dist / graph.BZL_FILE).read_text(encoding="utf-8")
    needed(bzl.startswith("# GENERATED by mikemol.importdag.graph"))
    needed(bzl.endswith("GRAPH = " + (dist / graph.GRAPH_FILE).read_text(encoding="utf-8")))


def test_a_missing_dag_file_makes_the_check_stale_alone(tmp_path: Path) -> None:
    """Either file going stale or absent fails the check, naming it."""
    dist = _dist(tmp_path)
    args = ["--dist", str(dist), "--package", _PKG]
    graph.main([*args, "--write"])
    (dist / graph.BZL_FILE).unlink()
    That(graph.main([*args, "--check"])).equals(graph.EXIT_STALE)


def test_a_rendering_is_byte_stable(tmp_path: Path) -> None:
    """Sorted keys and a closing newline, so a regeneration changes nothing."""
    doc = graph.build(_dist(tmp_path), _PKG)
    That(graph.render(doc)).equals(graph.render(graph.build(tmp_path, _PKG)))
    needed(graph.render(doc).endswith("}\n"))


def test_an_input_mutant_is_named_for_each_test_and_each_import_or_read() -> None:
    """W2013: one pair per test and edge (reads included), sorted; a test with no edge has none."""
    tests: dict[str, dict[str, list[str]]] = {
        "tests/test_b.py": {"imports": ["src/m/x.py", "src/m/y.py"], "reads": ["data/f.txt"]},
        "tests/test_a.py": {"imports": ["src/m/x.py"], "reads": [], "typing_only": ["src/m/x.py"]},
        "tests/test_c.py": {"imports": [], "reads": []},
    }
    That(graph.input_mutants(tests)).equals(
        [
            ("tests/test_a.py", "src/m/x.py"),
            ("tests/test_b.py", "data/f.txt"),
            ("tests/test_b.py", "src/m/x.py"),
            ("tests/test_b.py", "src/m/y.py"),
        ]
    )


def test_a_file_names_the_sibling_distributions_it_imports_in_all_three_spellings() -> None:
    """A plain import, a from-namespace import and a from-module import each name the root."""
    text = "import mikemol.expect\nfrom mikemol import procrun\nfrom mikemol.fence.core import x\n"
    That(graph.sibling_imports(text, "mikemol.hooks")).equals(
        ["mikemol.expect", "mikemol.fence", "mikemol.procrun"]
    )


def test_a_files_own_package_and_other_roots_are_not_siblings() -> None:
    """The package itself, a third-party root, a relative import and the bare root are left out."""
    text = "from mikemol.hooks import a\nimport pytest\nfrom . import b\nimport mikemol\n"
    That(graph.sibling_imports(text, "mikemol.hooks")).equals([])


def test_a_file_that_does_not_parse_names_no_sibling() -> None:
    """A syntax error yields the empty list, as the package-import reader's does."""
    That(graph.sibling_imports("import mikemol.expect(", "mikemol.hooks")).equals([])


def test_every_test_entry_records_its_siblings(tmp_path: Path) -> None:
    """The graph's per-test entry carries the sibling roots the test file imports."""
    dist = _dist(tmp_path)
    (dist / "tests" / "test_alpha.py").write_text(
        "from demo.pkg import alpha\nfrom mikemol.expect import That\n", encoding="utf-8"
    )
    tests = cast("dict[str, graph.Entry]", graph.build(dist, _PKG)["tests"])
    That(tests["tests/test_alpha.py"]["siblings"]).equals(["mikemol.expect"])
