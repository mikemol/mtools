# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `mikemol.pycodemod.core`: the origin's selftest arms, ported as pytest cases.

⚑⚑ EVERY NEGATIVE HAS ITS POSITIVE: an unread file is asserted beside a found escape, an UNKNOWN
beside a value, so no case passes by an instrument that sees nothing.
"""

from __future__ import annotations

import ast
import io
import tarfile
from typing import TYPE_CHECKING

import libcst as cst
import pytest
from mikemol.expect import Having, That, holds, instance, needed, present

from mikemol.pycodemod import core

if TYPE_CHECKING:
    from pathlib import Path


def _expr(src: str) -> cst.BaseExpression:
    return cst.parse_expression(src)


def _rows(path: str) -> list[str]:
    """Stand in for a query: module-level, so a process pool can carry it.

    Returns:
        two rows per file, so order and completeness are both visible.

    """
    return [path, path.upper()]


def _add(archive: tarfile.TarFile, name: str, data: bytes) -> None:
    info = tarfile.TarInfo(name)
    info.size = len(data)
    archive.addfile(info, io.BytesIO(data))


def _raise_inside(tar: Path, seen: list[Path]) -> None:
    with core.corpus(str(tar)) as tree:
        seen.append(tree)
        raise LookupError


def test_double_dash_ends_flag_recognition() -> None:
    """⚑⚑ `--literal -- --selftest` must NOT see `--selftest` as a flag: THE ORIGIN'S DEFECT."""
    argv = ["prog", "--literal", "--", "--selftest", "x"]
    That(core.flagged_argv(argv)).equals(["--literal"])
    That(core.operand_tail(argv)).equals(["--selftest", "x"])


def test_without_double_dash_every_token_is_flag_side() -> None:
    """With no `--`, the whole tail is flag-side and there are no operands after it."""
    argv = ["prog", "--calls", "f"]
    That(core.flagged_argv(argv)).equals(["--calls", "f"])
    That(core.operand_tail(argv)).equals([])


def test_an_invalid_escape_is_found_and_an_unreadable_file_is_reported(tmp_path: Path) -> None:
    """⚑ The found escape and the unread files are returned TOGETHER: an empty `found` is a fact."""
    good = tmp_path / "esc.py"
    good.write_text('ok = 1\nx = "a\\ b"\n', encoding="utf-8")
    latin = tmp_path / "latin.py"
    latin.write_bytes(b'x = "\xe9"\n')
    broken = tmp_path / "broken.py"
    broken.write_text("def (:\n", encoding="utf-8")
    missing = str(tmp_path / "absent.py")
    got = core.escapes([str(good), str(latin), str(broken), missing])
    That(got.found).equals([core.Escape(str(good), 2, 'x = "a\\ b"', "\\ ")])
    That(got.skipped).equals(
        [
            core.Skip(str(latin), "undecodable", "UnicodeDecodeError"),
            core.Skip(str(broken), "uncompilable", "SyntaxError"),
            core.Skip(missing, "unreadable", "FileNotFoundError"),
        ]
    )


def test_a_clean_file_yields_nothing_and_is_read(tmp_path: Path) -> None:
    """A file with valid escapes only is neither found nor unread."""
    clean = tmp_path / "clean.py"
    clean.write_text('x = "a\\n"\n', encoding="utf-8")
    That(core.escapes([str(clean)])).equals(core.Escapes())


def test_escape_seq_names_the_sequence_or_a_question_mark() -> None:
    """The escape is read out of the warning text; a text naming none reads "?"."""
    That(core.escape_seq('invalid escape sequence "\\d"')).equals("\\d")
    That(core.escape_seq("invalid escape sequence '\\d'")).equals("\\d")
    That(core.escape_seq("no sequence here")).equals("?")


def test_a_package_resolves_to_its_directory() -> None:
    """⚑ A package is its DIRECTORY, not its `__init__.py`."""
    where, detail = core.package_root("libcst")
    where = present(where)
    needed(where.endswith("libcst"))
    Having(detail).contains(where)


def test_a_plain_module_resolves_to_its_file() -> None:
    """A single-file module resolves to its own source file."""
    where, detail = core.package_root("tarfile")
    where = present(where)
    needed(where.endswith("tarfile.py"))
    That(detail).equals(where)


def test_an_absent_or_sourceless_module_says_why() -> None:
    """No such module, a malformed name and a built-in each return None WITH a reason."""
    That(core.package_root("no_such_module_anywhere")).equals(
        (None, "not importable here: no such module")
    )
    where, why = core.package_root(".relative")
    That(where).is_same(None)
    needed(why.startswith("not importable here: "))
    That(core.package_root("sys")).equals(
        (None, "importable but has no source on disk (built-in or frozen)")
    )


def test_roundtrip_reports_identity_and_each_failure(tmp_path: Path) -> None:
    """Identical source round-trips; unreadable and unparseable files say which they were."""
    ok = tmp_path / "ok.py"
    ok.write_text("x  =  1  # spacing kept\n", encoding="utf-8")
    That(core.roundtrip(str(ok))).equals((True, "identical"))
    bad = tmp_path / "bad.py"
    bad.write_text("def (:\n", encoding="utf-8")
    That(core.roundtrip(str(bad))).equals((False, "parse failed: ParserSyntaxError"))
    ok_flag, why = core.roundtrip(str(tmp_path / "absent.py"))
    holds(not ok_flag)
    needed(why.startswith("unreadable: "))


def test_parse_file_returns_the_tree_of_a_good_file(tmp_path: Path) -> None:
    """A readable Python file comes back as its module, not a Skip."""
    good = tmp_path / "good.py"
    good.write_text("x = 1\n", encoding="utf-8")
    tree = core.parse_file(str(good))
    parsed = instance(tree, ast.Module)
    That(len(parsed.body)).equals(1)


def test_parse_file_skips_an_undecodable_file(tmp_path: Path) -> None:
    """Bytes that are not UTF-8 are an `undecodable` skip naming the exception."""
    path = tmp_path / "latin.py"
    path.write_bytes(b"x = '\xff'\n")
    That(core.parse_file(str(path))).equals(
        core.Skip(str(path), "undecodable", "UnicodeDecodeError")
    )


def test_parse_file_skips_an_unreadable_file(tmp_path: Path) -> None:
    """A missing file is an `unreadable` skip naming the OS error."""
    path = str(tmp_path / "absent.py")
    That(core.parse_file(path)).equals(core.Skip(path, "unreadable", "FileNotFoundError"))


def test_parse_file_skips_an_unparseable_file(tmp_path: Path) -> None:
    """Text that is not Python is an `unparseable` skip naming the syntax error."""
    path = tmp_path / "bad.py"
    path.write_text("def (:\n", encoding="utf-8")
    That(core.parse_file(str(path))).equals(core.Skip(str(path), "unparseable", "SyntaxError"))


def test_unknown_renders_as_a_word() -> None:
    """The sentinel prints as UNKNOWN, never as data."""
    That(repr(core.UNKNOWN)).equals("UNKNOWN")


@pytest.mark.parametrize(
    ("src", "want"),
    [
        ("3", 3),
        ("-3", -3),
        ("+3", 3),
        ("~3", -4),
        ("-1.5", -1.5),
        ("2j", 2j),
        ("'s'", "s"),
        ("'a' 'b'", "ab"),
        ("f'plain'", "plain"),
        ("True", True),
        ("None", None),
        ("not True", False),
        ("not 0", True),
    ],
)
def test_value_of_a_constant(src: str, want: core.Value) -> None:
    """A constant expression returns its value, and its shape is "literal"."""
    node = _expr(src)
    That(core.value_of(node)).equals(want)
    That(core.shape_of(node)).equals("literal")


@pytest.mark.parametrize(
    "src",
    [
        "flag",
        "a.b",
        "f()",
        "[1]",
        "b'x'",
        "f'{x}'",
        "-'abc'",
        "~1.5",
        "not flag",
        "'a' f'{x}'",
        "-flag",
    ],
)
def test_value_of_a_computed_expression_is_unknown(src: str) -> None:
    """⚑ Anything that is not a scalar constant is UNKNOWN — including `-"abc"`, which parses."""
    node = _expr(src)
    That(core.value_of(node)).is_same(core.UNKNOWN)
    That(core.shape_of(node)).equals("computed")


def test_src_of_collapses_whitespace_and_marks_truncation() -> None:
    """⚑ The grouping key is bounded, and a clipped key says it was clipped."""
    node = _expr("f(a,\n    b)")
    That(core.src_of(node)).equals("f(a, b)")
    That(core.src_of(node, limit=7)).equals("f(a, b)")
    That(core.src_of(node, limit=6)).equals("f(a, b…")
    That(core.src_of(_expr("x" * (core.SRC_LIMIT + 1)))).equals("x" * core.SRC_LIMIT + "…")
    That(core.src_of(_expr("x" * core.SRC_LIMIT))).equals("x" * core.SRC_LIMIT)


def test_src_of_empty_text_is_unknown() -> None:
    """A node that renders to no text is UNKNOWN, not an empty key."""
    That(core.src_of(cst.Module(body=[]))).is_same(core.UNKNOWN)


def test_corpus_yields_a_directory_itself(tmp_path: Path) -> None:
    """A directory is its own tree: yielded absolute, and left in place afterwards."""
    with core.corpus(str(tmp_path)) as tree:
        That(tree).equals(tmp_path.absolute())
    needed(tmp_path.is_dir())


def test_corpus_extracts_an_archive_safely_and_removes_it(tmp_path: Path) -> None:
    """⚑ `..` and absolute members are dropped; the temp tree is gone after the scope."""
    tar = tmp_path / "t.tar"
    with tarfile.open(tar, "w") as archive:
        _add(archive, "pkg/mod.py", b"x = 1\n")
        _add(archive, "pkg/../../escaped.py", b"y = 2\n")
        _add(archive, "/abs.py", b"z = 3\n")
    with core.corpus(str(tar)) as tree:
        That((tree / "pkg" / "mod.py").read_text(encoding="utf-8")).equals("x = 1\n")
        That(sorted(p.name for p in tree.rglob("*.py"))).equals(["mod.py"])
        needed(tree.name.startswith("pycodemod-corpus-"))
    holds(not tree.exists())
    holds(not (tmp_path / "escaped.py").exists())


def test_corpus_removes_the_tree_on_the_error_path(tmp_path: Path) -> None:
    """The temp tree is removed when the body fails, too."""
    tar = tmp_path / "t.tar"
    with tarfile.open(tar, "w") as archive:
        _add(archive, "m.py", b"")
    seen: list[Path] = []
    with pytest.raises(LookupError):
        _raise_inside(tar, seen)
    seen = needed(seen)
    holds(not seen[0].exists())


def test_per_file_keeps_file_order_serially_and_pooled() -> None:
    """Below and above the pool threshold, every row arrives in file order."""
    few = [f"f{i}" for i in range(core.POOL_THRESHOLD - 1)]
    many = [f"f{i}" for i in range(core.POOL_THRESHOLD * 2)]
    for files in (few, many):
        want = [row for path in files for row in _rows(path)]
        That(core.per_file(_rows, files, workers=2)).equals(want)
