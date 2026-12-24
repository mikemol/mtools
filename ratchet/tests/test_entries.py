# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""`census --entries` lists the entries behind each ratchet value, and they always agree (W2306)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

from mikemol.expect import Having, That, holds, present

from mikemol.ratchet import cli, entries, expression, kinds

if TYPE_CHECKING:
    import pytest

_BODIES = {
    "ruff-baseline.json": '{"a.py": {"D103": 3, "ANN001": 1}, "b.py": {"E501": 2}}',
    "debt-ledger.json": '{"x": "", "y": false, "z": ["k1", "k2"]}',
    "empty-baseline.json": "{}",
    "public_ratchet_baseline.txt": "# header\n\na::b\nc::d\n",
    "ratchet-preview.txt": "k1\nk2\nk3\n",
    "baseline.tsv": "letter\tmismatch\na\t1\nb\t2\n",
    "private_allowlist.txt": "one\n",
}


def test_the_entries_of_every_kind_equal_the_census_value(tmp_path: Path) -> None:
    """The contract: a list that disagreed with the value would pay down debt still counted."""
    for name, body in _BODIES.items():
        path = tmp_path / name
        path.write_text(body, encoding="utf-8")
        listed = entries.entries_of(path)
        listed = present(listed, name)
        counted = kinds.value_of(path)
        counted = present(counted, name)
        That(len(listed)).equals(counted, name)


def test_a_file_rule_count_baseline_gives_each_entry_its_file_and_rule(tmp_path: Path) -> None:
    """The first two keys of a `file -> rule -> count` baseline are the file and the rule."""
    path = tmp_path / "ruff-baseline.json"
    path.write_text(_BODIES["ruff-baseline.json"], encoding="utf-8")
    That(entries.entries_of(path)).equals(
        [
            entries.Entry("a.py/D103", "a.py", "D103"),
            entries.Entry("a.py/ANN001", "a.py", "ANN001"),
            entries.Entry("b.py/E501", "b.py", "E501"),
        ]
    )


def test_a_text_baseline_lists_its_lines_and_a_table_does_not_list_its_header(
    tmp_path: Path,
) -> None:
    """A line is its own key; blank lines, comments and a .tsv header are not entries."""
    text = tmp_path / "public_ratchet_baseline.txt"
    text.write_text(_BODIES["public_ratchet_baseline.txt"], encoding="utf-8")
    That([e.key for e in entries.entries_of(text) or []]).equals(["a::b", "c::d"])
    table = tmp_path / "baseline.tsv"
    table.write_text(_BODIES["baseline.tsv"], encoding="utf-8")
    That([e.key for e in entries.entries_of(table) or []]).equals(["a\t1", "b\t2"])


def test_an_unreadable_file_has_no_list_never_an_empty_one(tmp_path: Path) -> None:
    """None is the census's UNREAD: an empty list would read as debt paid."""
    broken = tmp_path / "ruff-baseline.json"
    broken.write_text("{nope", encoding="utf-8")
    That(entries.entries_of(broken)).is_same(None)
    That(entries.entries_of(tmp_path / "gone-baseline.json")).is_same(None)
    empty = tmp_path / "empty-baseline.json"
    empty.write_text("{}", encoding="utf-8")
    That(entries.entries_of(empty)).equals([])


def test_census_entries_prints_one_json_line_per_entry_of_a_named_kind_and_none_for_an_empty_table(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A pyproject with no exemption table lists nothing, and a suppression row is left out."""
    repo = tmp_path / "alpha"
    repo.mkdir()
    (repo / "ratchet-preview.txt").write_text("k1\nk2\n", encoding="utf-8")
    (repo / "pyproject.toml").write_text("[tool.ruff]\n", encoding="utf-8")
    (repo / "a.py").write_text("x = 1  # " + "noqa: E501\n", encoding="utf-8")
    That(cli.census_main(["--repo", str(repo)], lister=lambda _repo: [])).equals(0)
    Having(capsys.readouterr().out).contains("alpha *.py suppression value=1 ")
    That(cli.census_main(["--entries", "--repo", str(repo)], lister=lambda _repo: [])).equals(0)
    That(capsys.readouterr().out.splitlines()).equals(
        [
            entries.as_json("ratchet-preview.txt", "preview", entries.Entry("k1", None, None)),
            entries.as_json("ratchet-preview.txt", "preview", entries.Entry("k2", None, None)),
        ]
    )


_PYPROJECT = '[tool.ruff.lint.per-file-ignores]\n"a.py" = ["D1", "E2"]\n"tests/*" = ["S101"]\n'


def test_a_pyproject_exemption_lists_one_entry_per_file_and_rule_pair(tmp_path: Path) -> None:
    """Each (file, rule) pair is one entry keyed file and rule, a glob key staying itself."""
    path = tmp_path / "pyproject.toml"
    path.write_text(_PYPROJECT, encoding="utf-8")
    That(entries.exemption_entries(path)).equals(
        [
            entries.Entry("a.py/D1", "a.py", "D1"),
            entries.Entry("a.py/E2", "a.py", "E2"),
            entries.Entry("tests/*/S101", "tests/*", "S101"),
        ]
    )


def test_an_unparsed_or_missing_pyproject_has_no_list_and_no_table_has_an_empty_one(
    tmp_path: Path,
) -> None:
    """None is the census's UNREAD, never an empty list; an absent table is a real zero."""
    broken = tmp_path / "pyproject.toml"
    broken.write_text("[tool.ruff", encoding="utf-8")
    That(entries.exemption_entries(broken)).is_same(None)
    That(entries.exemption_entries(tmp_path / "gone" / "pyproject.toml")).is_same(None)
    broken.write_text("[tool.ruff]\n", encoding="utf-8")
    That(entries.exemption_entries(broken)).equals([])


def test_census_entries_lists_the_exemption_row_and_its_count_is_the_census_value(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The three exemption entries printed are the three the census row's value reports."""
    repo = tmp_path / "alpha"
    repo.mkdir()
    (repo / "pyproject.toml").write_text(_PYPROJECT, encoding="utf-8")
    That(cli.census_main(["--entries", "--repo", str(repo)], lister=lambda _repo: [])).equals(0)
    printed = capsys.readouterr().out.splitlines()
    That(printed[0]).equals(
        entries.as_json("pyproject.toml", "exemption", entries.Entry("a.py/D1", "a.py", "D1"))
    )
    That(len(printed)).equals(len(entries.exemption_entries(repo / "pyproject.toml") or []))
    That(cli.census_main(["--repo", str(repo)], lister=lambda _repo: [])).equals(0)
    Having(capsys.readouterr().out).contains(
        f"alpha pyproject.toml exemption value={len(printed)} "
    )


_DECLARED = {
    "plain.txt": ("rows", (), "a\nb\n"),
    "counts.json": ("file_rule_count", (), '{"a.py": {"D1": 3, "E2": 0}, "b.py": {"F3": 1}}'),
    "summed.tsv": ("sum_of_columns", ("x", "y"), "n\tx\ty\np\t2\t1\nq\t0\t0\n"),
    "failing.tsv": ("rows_where_nonzero", ("x", "y"), "n\tx\ty\np\t2\t1\nq\t0\t0\n"),
}

_LISTED = {
    "counts.json": ["a.py/D1", "a.py/D1", "a.py/D1", "b.py/F3"],
    "summed.tsv": ["p\t2\t1", "p\t2\t1", "p\t2\t1"],
}


def _named_pyproject(path: Path) -> bool:
    # Stands in for `is_symlink`: no link is ever made.
    return path.name == "pyproject.toml"


def test_a_linked_pyproject_is_unread_by_the_census_and_lists_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The census never counts through a link, so it and the list agree."""
    repo = tmp_path / "alpha"
    repo.mkdir()
    pyproject = repo / "pyproject.toml"
    pyproject.write_text(_PYPROJECT, encoding="utf-8")
    monkeypatch.setattr(Path, "is_symlink", _named_pyproject)
    That(cli.census_main(["--repo", str(repo)], lister=lambda _repo: [])).equals(0)
    Having(capsys.readouterr().out).contains("alpha pyproject.toml exemption value=UNREAD ")
    That(cli.census_main(["--entries", "--repo", str(repo)], lister=lambda _repo: [])).equals(0)
    holds(not capsys.readouterr().out)


def test_a_declared_row_is_listed_once_per_unit_of_its_expressions_value(tmp_path: Path) -> None:
    """Every expression's list is as long as the number the census computes for it."""
    for name, (how, columns, body) in _DECLARED.items():
        path = tmp_path / name
        path.write_text(body, encoding="utf-8")
        listed = entries.declared_entries(path, how, columns)
        listed = present(listed, name)
        computed = expression.evaluate(path, how, columns)
        computed = present(computed, name)
        That(len(listed)).equals(computed, name)
        if name in _LISTED:
            That([e.key for e in listed]).equals(_LISTED[name], name)


def test_a_declared_row_that_cannot_be_read_has_no_list(tmp_path: Path) -> None:
    """A missing table and a misshapen count baseline are UNREAD, never an empty list."""
    That(entries.declared_entries(tmp_path / "gone.tsv", "sum_of_columns", ("x",))).is_same(None)
    path = tmp_path / "counts.json"
    path.write_text('["a"]', encoding="utf-8")
    That(entries.declared_entries(path, "file_rule_count")).is_same(None)


def test_census_entries_lists_a_declared_row_by_its_declared_expression(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A declared table lists the row that owes, keyed by its line, and not the paid one."""
    repo = tmp_path / "alpha"
    repo.mkdir()
    (repo / "failing.tsv").write_text(_DECLARED["failing.tsv"][2], encoding="utf-8")
    declared = {
        "version": 1,
        "ratchets": [
            {
                "path": "failing.tsv",
                "kind": "debt",
                "expression": "rows_where_nonzero",
                "columns": ["x", "y"],
            }
        ],
    }
    (repo / "ratchets.json").write_text(json.dumps(declared), encoding="utf-8")
    That(cli.census_main(["--entries", "--repo", str(repo)], lister=lambda _repo: [])).equals(0)
    That(capsys.readouterr().out.splitlines()).equals(
        [entries.as_json("failing.tsv", "debt", entries.Entry("p\t2\t1", None, None))]
    )
