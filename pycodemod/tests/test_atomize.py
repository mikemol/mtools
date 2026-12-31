# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `atomize-imports`: a flat sibling import becomes a package import, provably.

⚑⚑ EACH REWRITE IS READ BACK AS TEXT, and each refusal is asserted to leave the file unwritten: a
rewriter whose refusals still change the file is the failure these tests exist to catch.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from mikemol.expect import Having, That, needed

from mikemol.pycodemod import atomize, cli_atomize
from mikemol.pycodemod.imports import importers

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def _package(tmp_path: Path) -> str:
    pkg = tmp_path / "pk"
    pkg.mkdir()
    for stem in ("bib", "other", "random"):
        (pkg / f"{stem}.py").write_text("X = 1\n", encoding="utf-8")
    return str(pkg)


def _consumer(tmp_path: Path, text: str) -> str:
    path = tmp_path / "pk" / "consumer.py"
    path.write_text(text, encoding="utf-8")
    return str(path)


def _plan(tmp_path: Path, text: str) -> tuple[atomize.Atomized, str]:
    pkg = _package(tmp_path)
    path = _consumer(tmp_path, text)
    return atomize.atomize([path], atomize.siblings_of(pkg), "pk"), path


def _nothing(*_args: object) -> atomize.Atomized:
    return atomize.Atomized()


def test_from_import_becomes_package_import_and_uses_are_qualified(tmp_path: Path) -> None:
    """⚑ `from bib import a, b` is one `import pk.bib`, and `a`, `b` read `pk.bib.a`, `pk.bib.b`."""
    result, path = _plan(tmp_path, "from bib import a, b\n\nprint(a, b(1))\n")
    That(result.texts[path]).equals("import pk.bib\n\nprint(pk.bib.a, pk.bib.b(1))\n")
    That([s.verdict for s in result.sites]).equals([atomize.REWRITE])


def test_bare_import_use_is_qualified(tmp_path: Path) -> None:
    """⚑ `import bib` keeps its neighbours and its uses gain the package."""
    result, path = _plan(tmp_path, "import os, bib\n\nbib.f(os.sep)\n")
    That(result.texts[path]).equals("import os, pk.bib\n\npk.bib.f(os.sep)\n")


def test_aliases_are_followed_to_their_definition(tmp_path: Path) -> None:
    """⚑ `import bib as b` and `from other import a as z` name their definition sites after."""
    result, path = _plan(tmp_path, "import bib as b\nfrom other import a as z\n\nb.f(z)\n")
    That(result.texts[path]).equals("import pk.bib\nimport pk.other\n\npk.bib.f(pk.other.a)\n")


def test_repeated_imports_of_one_module_collapse_to_one(tmp_path: Path) -> None:
    """⚑ Two `from bib import` lines in one body leave one `import pk.bib`."""
    result, path = _plan(tmp_path, "from bib import a\nfrom bib import b\n\na(b)\n")
    That(result.texts[path]).equals("import pk.bib\n\npk.bib.a(pk.bib.b)\n")


def test_a_repeat_with_a_comment_is_kept(tmp_path: Path) -> None:
    """⚑ A repeat that carries a comment line is never dropped: commentary is not tidied away."""
    result, path = _plan(tmp_path, "from bib import a\n# why\nfrom bib import b\n\na(b)\n")
    That(result.texts[path]).equals("import pk.bib\n# why\nimport pk.bib\n\npk.bib.a(pk.bib.b)\n")


def test_a_rebound_name_refuses_the_statement_and_changes_nothing(tmp_path: Path) -> None:
    """⚑⚑ A name assigned elsewhere is not provably the import, so the statement is refused."""
    result, _ = _plan(tmp_path, "from bib import a\n\na = 2\n")
    That([s.verdict for s in result.sites]).equals([atomize.REFUSED])
    That(result.texts).equals({})


def test_a_star_import_is_refused(tmp_path: Path) -> None:
    """⚑ A star import binds names no scope can resolve, so it is refused."""
    result, _ = _plan(tmp_path, "from bib import *\n")
    That([s.verdict for s in result.sites]).equals([atomize.REFUSED])
    That(result.texts).equals({})


def test_a_local_that_shadows_the_name_is_left_alone(tmp_path: Path) -> None:
    """⚑⚑ A parameter named like the import keeps its name; only the true reference moves."""
    result, path = _plan(tmp_path, "from bib import a\n\n\ndef f(a):\n    return a\n\n\nf(a)\n")
    That(result.texts[path]).equals("import pk.bib\n\n\ndef f(a):\n    return a\n\n\nf(pk.bib.a)\n")


def test_a_string_reference_refuses_the_statement(tmp_path: Path) -> None:
    """⚑ An `__all__` entry names the import by string, which no rewrite can follow."""
    result, _ = _plan(tmp_path, 'from bib import a\n\n__all__ = ["a"]\n')
    That([s.verdict for s in result.sites]).equals([atomize.REFUSED])
    That(result.texts).equals({})


def test_a_module_of_the_same_name_beside_the_consumer_refuses_the_import(tmp_path: Path) -> None:
    """⚑⚑ A consumer whose own directory holds a `bib` is ambiguous: that `bib` is not ours."""
    pkg = _package(tmp_path)
    elsewhere = tmp_path / "render"
    elsewhere.mkdir()
    (elsewhere / "bib.py").write_text("Y = 2\n", encoding="utf-8")
    path = elsewhere / "check.py"
    path.write_text("import bib\n\nbib.f()\n", encoding="utf-8")
    result = atomize.atomize([str(path)], atomize.siblings_of(pkg), "pk")
    That([s.verdict for s in result.sites]).equals([atomize.REFUSED])
    That(result.texts).equals({})


def test_a_sibling_that_shadows_the_stdlib_is_not_rewritten(tmp_path: Path) -> None:
    """⚑ A sibling called `random` is reported as shadowing, and `import random` is untouched."""
    pkg = _package(tmp_path)
    siblings = atomize.siblings_of(pkg)
    That(siblings.shadowing).equals(frozenset({"random"}))
    path = _consumer(tmp_path, "import random\n")
    That(atomize.atomize([path], siblings, "pk").sites).equals([])


def test_a_write_leaves_only_what_was_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """⚑⚑ After a write the census finds exactly the refused sites, and the exit says unfinished."""
    pkg = _package(tmp_path)
    path = _consumer(tmp_path, "from bib import a\nfrom other import *\n\nprint(a)\n")
    flags = cli_atomize.AtomizeFlags(package="pk", package_dir=pkg, write=True)
    That(cli_atomize.print_atomize([path], flags)).equals(1)
    out = capsys.readouterr().out
    Having(out).lacks("delta")
    Having(out).contains("atomize wrote 1 files")
    That([r.line for r in importers([path], "other").rows]).equals([2])
    That(importers([path], "bib").rows).equals([])


def test_drop_path_retires_the_bootstrap_the_rewrite_made_idle(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """⚑⚑ With `--drop-path`, the insert that put the package directory on `sys.path` goes too."""
    pkg = _package(tmp_path)
    src = "import sys\n\nsys.path.insert(0, PKG)\nfrom bib import a\n\nprint(a)\n"
    path = _consumer(tmp_path, src)
    flags = cli_atomize.AtomizeFlags(package="pk", package_dir=pkg, write=True, drop_path="PKG")
    That(cli_atomize.print_atomize([path], flags)).equals(0)
    Having(capsys.readouterr().out).contains("atomize dropped-path")
    got = (tmp_path / "pk" / "consumer.py").read_text(encoding="utf-8")
    That(got).equals("\nimport pk.bib\n\nprint(pk.bib.a)\n")


def test_a_read_through_a_re_export_is_pointed_at_the_definition(tmp_path: Path) -> None:
    """⚑⚑ `resolver.PATH`, where resolver only imported PATH, reads the module that defines it."""
    pkg = _package(tmp_path)
    middle = tmp_path / "pk" / "middle.py"
    middle.write_text("from bib import PATH\n", encoding="utf-8")
    reader = _consumer(tmp_path, "import middle\n\nprint(middle.PATH)\n")
    result = atomize.atomize([str(middle), reader], atomize.siblings_of(pkg), "pk")
    That(result.texts[reader]).equals("import pk.middle\nimport pk.bib\n\nprint(pk.bib.PATH)\n")


def test_a_function_level_import_stays_local_and_brings_the_modules_it_reads(
    tmp_path: Path,
) -> None:
    """⚑⚑ `import pk.bib` in a function binds `pk` for all of it, so the function imports the rest.

    The other read of the package, `pk.other`, gets its own local import ahead of the first
    statement; the module-level import is not touched, and nothing is hoisted (W846).
    """
    src = "import other\n\n\ndef f():\n    print(other.X)\n    import bib\n    return bib.Y\n"
    result, path = _plan(tmp_path, src)
    That(result.texts[path]).equals(
        "import pk.other\n\n\ndef f():\n    import pk.bib\n    import pk.other\n"
        "    print(pk.other.X)\n    return pk.bib.Y\n"
    )


def test_the_local_imports_go_after_the_docstring(tmp_path: Path) -> None:
    """⚑ A docstring stays the first statement of the function, or it stops being the docstring."""
    src = 'import other\n\n\ndef f():\n    """Doc."""\n    import bib\n    return other.X + bib.Y\n'
    result, path = _plan(tmp_path, src)
    Having(result.texts[path]).contains('    """Doc."""\n    import pk.bib\n    import pk.other\n')


def test_a_function_that_reads_the_package_only_through_its_own_import_is_unchanged(
    tmp_path: Path,
) -> None:
    """⚑ Nothing is added when the function has no other read of the package to protect."""
    src = "def f():\n    import bib\n    return bib.Y\n"
    result, path = _plan(tmp_path, src)
    That(result.texts[path]).equals("def f():\n    import pk.bib\n    return pk.bib.Y\n")


def test_a_function_without_a_local_import_gets_none_for_a_plain_read(tmp_path: Path) -> None:
    """⚑ A module-level import read in a function is left alone: `pk` is not local there."""
    src = "import other\n\n\ndef f():\n    return other.X\n"
    result, path = _plan(tmp_path, src)
    That(result.texts[path]).equals("import pk.other\n\n\ndef f():\n    return pk.other.X\n")


def test_a_re_exported_read_in_a_function_imports_the_definition_there(tmp_path: Path) -> None:
    """⚑⚑ A redirect inside a function is imported by that function, not by the module (W846)."""
    pkg = _package(tmp_path)
    middle = tmp_path / "pk" / "middle.py"
    middle.write_text("from bib import PATH\n", encoding="utf-8")
    reader = _consumer(tmp_path, "import middle\n\n\ndef f():\n    return middle.PATH\n")
    result = atomize.atomize([str(middle), reader], atomize.siblings_of(pkg), "pk")
    That(result.texts[reader]).equals(
        "import pk.middle\n\n\ndef f():\n    import pk.bib\n    return pk.bib.PATH\n"
    )


def test_a_re_exported_read_at_module_level_is_still_imported_by_the_module(
    tmp_path: Path,
) -> None:
    """⚑ The module-level read keeps the module-level import: only function reads moved."""
    pkg = _package(tmp_path)
    middle = tmp_path / "pk" / "middle.py"
    middle.write_text("from bib import PATH\n", encoding="utf-8")
    reader = _consumer(
        tmp_path, "import middle\n\nX = middle.PATH\n\n\ndef f():\n    return middle.PATH\n"
    )
    result = atomize.atomize([str(middle), reader], atomize.siblings_of(pkg), "pk")
    needed(result.texts[reader].startswith("import pk.middle\nimport pk.bib\n\nX = pk.bib.PATH\n"))
    Having(result.texts[reader]).contains("def f():\n    import pk.bib\n    return pk.bib.PATH\n")


def test_two_functions_each_import_what_they_read(tmp_path: Path) -> None:
    """⚑ One function's local imports do not leak into another's."""
    src = (
        "import other\n\n\ndef f():\n    import bib\n    return other.X + bib.Y\n\n\n"
        "def g():\n    return other.X\n"
    )
    result, path = _plan(tmp_path, src)
    Having(result.texts[path]).contains("def g():\n    return pk.other.X\n")
    Having(result.texts[path]).contains("def f():\n    import pk.bib\n    import pk.other\n")


def test_a_lazy_import_with_no_other_read_of_the_package_stays_lazy(tmp_path: Path) -> None:
    """⚑⚑ Hoisting is for the UnboundLocalError only: a lazy import usually is lazy on purpose."""
    src = "def f():\n    import bib\n    return bib.Y\n"
    result, path = _plan(tmp_path, src)
    That(result.texts[path]).equals("def f():\n    import pk.bib\n    return pk.bib.Y\n")


def test_a_read_of_a_module_through_another_module_is_pointed_at_the_module(
    tmp_path: Path,
) -> None:
    """⚑⚑ `middle.bib.Y`, where middle only imported bib, reads `pk.bib.Y` once middle stops."""
    pkg = _package(tmp_path)
    middle = tmp_path / "pk" / "middle.py"
    middle.write_text("import bib\n", encoding="utf-8")
    reader = _consumer(tmp_path, "import middle\n\nprint(middle.bib.Y)\n")
    result = atomize.atomize([str(middle), reader], atomize.siblings_of(pkg), "pk")
    That(result.texts[reader]).equals("import pk.middle\nimport pk.bib\n\nprint(pk.bib.Y)\n")


def test_a_from_import_of_a_re_exported_name_binds_the_definition(tmp_path: Path) -> None:
    """⚑⚑ `from middle import PATH`, where middle only re-exports it, reads `pk.bib.PATH`."""
    pkg = _package(tmp_path)
    middle = tmp_path / "pk" / "middle.py"
    middle.write_text("from bib import PATH\n", encoding="utf-8")
    reader = _consumer(tmp_path, "from middle import PATH\n\nprint(PATH)\n")
    result = atomize.atomize([str(middle), reader], atomize.siblings_of(pkg), "pk")
    That(result.texts[reader]).equals("import pk.middle\nimport pk.bib\n\nprint(pk.bib.PATH)\n")


def test_a_dotted_package_names_its_modules_and_follows_its_re_exports(tmp_path: Path) -> None:
    """⚑⚑ The package may be `pk.sub`: modules are `pk.sub.bib`, and a re-export still ends."""
    pkg = _package(tmp_path)
    middle = tmp_path / "pk" / "middle.py"
    middle.write_text("from bib import PATH\n", encoding="utf-8")
    reader = _consumer(tmp_path, "from middle import PATH\n\nprint(PATH)\n")
    result = atomize.atomize([str(middle), reader], atomize.siblings_of(pkg), "pk.sub")
    want = "import pk.sub.middle\nimport pk.sub.bib\n\nprint(pk.sub.bib.PATH)\n"
    That(result.texts[reader]).equals(want)


def test_a_write_is_refused_when_the_sets_disagree(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """⚑⚑⚑ A planner that misses a site the census finds writes nothing: A Δ B must be empty."""
    pkg = _package(tmp_path)
    path = _consumer(tmp_path, "from bib import a\n")
    flags = cli_atomize.AtomizeFlags(package="pk", package_dir=pkg, write=True)
    monkeypatch.setattr(atomize, "atomize", _nothing)
    That(cli_atomize.print_atomize([path], flags)).equals(1)
    Having(capsys.readouterr().out).contains("census-only bib")
    That((tmp_path / "pk" / "consumer.py").read_text(encoding="utf-8")).equals(
        "from bib import a\n"
    )
