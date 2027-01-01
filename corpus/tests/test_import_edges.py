# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `mikemol.corpus.import_edges`: substrate's `import_edges_selftest` arms, ported.

The live-file positive control read substrate's own tree through `corpus.ROOT`; it becomes a
synthetic file with a known local import, since there is no root to read from.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from mikemol.expect import Having, That

from mikemol.corpus import import_edges

if TYPE_CHECKING:
    from pathlib import Path

# Every shape that DOES execute on import, and several that do not (substrate's fixture).
_SRC = """
import plain
from pkg.sub import thing
import dotted.name

if True:
    import in_if

try:
    import in_try
except ImportError:
    import in_handler
finally:
    import in_finally

for _x in ():
    import in_for

with open("/dev/null") as _fh:
    import in_with

def fn():
    import in_function
    from deferred.pkg import other

class K:
    import in_class

    def method(self):
        import in_method

from . import relative
"""

# Names that execute when the module is imported.
_EAGER = frozenset(
    {
        "plain",
        "pkg",
        "dotted",
        "in_if",
        "in_try",
        "in_handler",
        "in_finally",
        "in_for",
        "in_with",
        # ⚑ A CLASS BODY RUNS AT DEFINITION (W861), so an import directly in it fires on import.
        "in_class",
    }
)

# Names that fire only when something is called; a method's import is deferred, a class body's not.
_LAZY = frozenset({"in_function", "deferred", "in_method"})
_NONE: frozenset[str] = frozenset()


def _fixture(tmp_path: Path) -> str:
    """Write the shape fixture.

    Returns:
        its path.

    """
    path = tmp_path / "shapes.py"
    path.write_text(_SRC, encoding="utf-8")
    return str(path)


def test_every_module_scope_import_shape_is_an_eager_edge(tmp_path: Path) -> None:
    """Imports at module scope, including inside if/try/except/finally/for/with, are all seen.

    ⚑ Those bodies DO execute on import; a walk that skipped them under-reports, the worse
    direction: a suite certified as not reaching a store that aborts when run.
    """
    got = import_edges.module_level(_fixture(tmp_path))
    That(_EAGER - got).equals(_NONE)


def test_imports_inside_definitions_never_leak_into_module_level(tmp_path: Path) -> None:
    """An import inside a def (a method included) is NOT a module-level edge.

    ⚑⚑⚑ The arm that would have caught substrate's measured 54-of-99 false positive: a lazy import
    read as eager made a lexer and a text gate both "reach" a store.
    """
    That(import_edges.module_level(_fixture(tmp_path)) & _LAZY).equals(_NONE)


def test_deferred_imports_are_reported_separately(tmp_path: Path) -> None:
    """Imports inside definitions are returned by `deferred`, not merged into module level."""
    That(_LAZY - import_edges.deferred(_fixture(tmp_path))).equals(_NONE)


def test_a_relative_import_is_not_an_edge(tmp_path: Path) -> None:
    """`from . import x` contributes no name: it names nothing an index can resolve."""
    got = import_edges.module_level(_fixture(tmp_path))
    Having(got).lacks("")
    Having(got).lacks("relative")


def test_an_unparseable_or_missing_file_yields_no_edges(tmp_path: Path) -> None:
    """A syntax error or a vanished file degrades to no edges rather than raising.

    ⚑ A census asks every discovered file; the failure surfaces when the file is RUN.
    """
    broken = tmp_path / "broken.py"
    broken.write_text("def (:\n", encoding="utf-8")
    That(import_edges.module_level(str(broken))).equals(_NONE)
    That(import_edges.deferred(str(tmp_path / "absent.py"))).equals(_NONE)


def test_a_known_local_import_is_seen(tmp_path: Path) -> None:
    """A file with a known local import has that edge: the positive control.

    ⚑ Zero edges is what a broken reader returns AND what a stdlib-only module returns; naming a
    file whose imports are known separates the two.
    """
    path = tmp_path / "user.py"
    path.write_text("from mypkg import helper\n", encoding="utf-8")
    Having(import_edges.module_level(str(path))).contains("mypkg")


_BRANCHES = """
if True:
    pass
else:
    import in_else

match 1:
    case 1:
        import in_case

if True:
    def inner():
        import deferred_in_if

from .sibling import thing
"""


def test_else_and_match_bodies_are_eager_and_a_def_inside_an_if_is_deferred(
    tmp_path: Path,
) -> None:
    """The else branch and a match case execute on import; a def under an `if` waits for a call."""
    path = tmp_path / "branches.py"
    path.write_text(_BRANCHES, encoding="utf-8")
    eager = import_edges.module_level(str(path))
    Having(eager).contains("in_else")
    Having(eager).contains("in_case")
    Having(eager).lacks("deferred_in_if")
    That(import_edges.deferred(str(path))).equals(frozenset({"deferred_in_if"}))


def test_a_relative_import_with_a_module_name_is_no_edge_in_either_spelling(
    tmp_path: Path,
) -> None:
    """`from .sibling import thing` names `sibling` only relative to a package: no edge at all."""
    path = tmp_path / "branches.py"
    path.write_text(_BRANCHES, encoding="utf-8")
    flat = import_edges.module_level(str(path))
    dotted = import_edges.module_level_dotted(str(path))
    Having(flat).lacks("sibling")
    That([name for name in dotted if name.startswith("sibling")]).equals([])


def test_the_dotted_reading_names_submodule_candidates(tmp_path: Path) -> None:
    """`from X import Y` yields `X` and the candidate `X.Y`; the top-level reading yields `X`.

    ⚑ Every file in a package imports the package, so only the dotted reading can tell which
    module an intra-package edge points at.
    """
    path = tmp_path / "pkgfile.py"
    path.write_text("from mypkg.sub import helper\n", encoding="utf-8")
    That(import_edges.module_level_dotted(str(path))).equals(
        frozenset({"mypkg.sub", "mypkg.sub.helper"})
    )
    That(import_edges.module_level(str(path))).equals(frozenset({"mypkg"}))
    That(import_edges.deferred_dotted(str(path))).equals(_NONE)
