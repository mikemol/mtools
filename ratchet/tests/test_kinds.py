# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Which files are ratchet state and how much debt each records (W1906)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, cast

from mikemol.expect import That, holds, present

from mikemol.ratchet import entries, kinds

if TYPE_CHECKING:
    from collections.abc import Sized

    import pytest

_RUFF_ENTRIES = 3
_SIX_FIELDS: dict[str, int] = {"a": 1, "b": 2, "c": 3, "d": 4, "e": 5, "f": 6}
# The shapes of luthen-observability's dict ratchets as shipped (W4818, github:W529), each a
# documentation key under `_` beside its declared entry list: name -> (declared key, file body).
LUTHEN_SHAPES: dict[str, tuple[str, dict[str, object]]] = {
    "exposition_baseline.json": ("admitted", {"_": ["n1", "n2", "n3"], "admitted": []}),
    "metric_freshness_baseline.json": (
        "admitted_without",
        {"_": "one long note", "admitted_without": []},
    ),
    "vlogs_replayed_baseline.json": (
        "rules",
        {"_": ["n1", "n2", "n3", "n4", "n5"], "rules": {"r1": 1, "r2": 1, "r3": 1}},
    ),
    "known_holes.json": ("holes", {"_": "note", "holes": [_SIX_FIELDS]}),
    "portage_inert_baseline.json": ("inert", {"_": "note", "inert": ["a", "b"]}),
    "inline_debt.json": ("inline_debt", {"_": ["n1", "n2"], "inline_debt": [_SIX_FIELDS] * 6}),
}


def _a_link(_path: Path) -> bool:
    return True


def test_a_file_name_is_a_ratchet_kind_or_nothing() -> None:
    """The four kinds by name; a README and a source file are not ratchet state."""
    That(kinds.kind_of("ratchet-preview.txt")).equals("preview")
    That(kinds.kind_of("ruff-baseline.json")).equals("baseline")
    That(kinds.kind_of("public_ratchet_baseline.txt")).equals("baseline")
    That(kinds.kind_of("debt-ledger.json")).equals("debt")
    That(kinds.kind_of("debtplan.json")).is_same(None)
    That(kinds.kind_of("debt-resolutions.json")).is_same(None)
    That(kinds.kind_of("rebaselines.json")).is_same(None)
    That(kinds.kind_of("private_symbol_import_allowlist.txt")).equals("allowlist")
    That(kinds.kind_of("README.md")).is_same(None)
    That(kinds.kind_of("baseline.py")).is_same(None)


def test_a_json_baseline_is_weighed_by_its_recorded_counts(tmp_path: Path) -> None:
    """Ruff's file -> rule -> count shape counts entries, not counts; empty is 0, not unread."""
    ruff = tmp_path / "ruff-baseline.json"
    ruff.write_text('{"a.py": {"ANN001": 3, "D103": 19}, "b.py": {"E501": 2}}', encoding="utf-8")
    empty = tmp_path / "debt-ledger.json"
    empty.write_text("{}", encoding="utf-8")
    listed = tmp_path / "exit-baseline.json"
    listed.write_text('["x", "y", "z"]', encoding="utf-8")
    That(kinds.value_of(ruff)).equals(_RUFF_ENTRIES)
    That(kinds.value_of(empty)).equals(0)
    That(kinds.value_of(listed)).equals(len(["x", "y", "z"]))


def test_an_empty_string_or_false_leaf_counts_nothing_and_a_numeric_zero_still_counts(
    tmp_path: Path,
) -> None:
    """W1979: module -> first error or empty (empty means it compiles); false is no debt too."""
    codon = tmp_path / "codon-baseline.json"
    codon.write_text(
        '{"a": "", "b": "SyntaxError", "c": false, "d": true, "e": 0}', encoding="utf-8"
    )
    That(kinds.value_of(codon)).equals(len(["SyntaxError", True, 0]))


def test_a_text_baseline_counts_entries_not_blanks_or_comments(tmp_path: Path) -> None:
    """One entry per line; a blank line and a # comment record nothing."""
    text = tmp_path / "public_ratchet_baseline.txt"
    text.write_text("# header\n\na::b\nc::d\n", encoding="utf-8")
    That(kinds.value_of(text)).equals(len(["a::b", "c::d"]))
    (tmp_path / "ratchet-preview.txt").write_text("", encoding="utf-8")
    That(kinds.value_of(tmp_path / "ratchet-preview.txt")).equals(0)


def test_a_tab_separated_table_counts_its_rows_and_not_its_header_line(tmp_path: Path) -> None:
    """W1992: a 3-row table with a header reads 3, a header alone and an empty file read 0."""
    table = tmp_path / "baseline.tsv"
    table.write_text("letter\tmismatch\na\t1\nb\t2\nc\t3\n", encoding="utf-8")
    That(kinds.value_of(table)).equals(len(["a", "b", "c"]))
    table.write_text("letter\tmismatch\n", encoding="utf-8")
    That(kinds.value_of(table)).equals(0)
    table.write_text("", encoding="utf-8")
    That(kinds.value_of(table)).equals(0)
    plain = tmp_path / "baseline.txt"
    plain.write_text("letter\na\n", encoding="utf-8")
    That(kinds.value_of(plain)).equals(len(["letter", "a"]))


def test_a_file_that_cannot_be_read_is_unread_never_zero(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A broken baseline must not read as paid-down debt; a link and a missing file are unread."""
    broken = tmp_path / "ruff-baseline.json"
    broken.write_text("{not json", encoding="utf-8")
    That(kinds.value_of(broken)).is_same(None)
    That(kinds.value_of(tmp_path / "absent-baseline.json")).is_same(None)
    fine = tmp_path / "fine-baseline.json"
    fine.write_text("{}", encoding="utf-8")
    That(kinds.value_of(fine)).equals(0)
    monkeypatch.setattr(Path, "is_symlink", _a_link)
    That(kinds.value_of(fine)).is_same(None)


_RUFF_SUM = 3 + 19 + 2


def test_only_a_file_rule_count_baseline_has_a_sum(tmp_path: Path) -> None:
    """W1922: ruff's shape sums its counts; line-number shapes, lists and empty files do not."""
    shaped = tmp_path / "ruff-baseline.json"
    shaped.write_text('{"a.py": {"ANN001": 3, "D103": 19}, "b.py": {"E501": 2}}', encoding="utf-8")
    That(kinds.sum_of(shaped)).equals(_RUFF_SUM)
    refused = {
        "flat-baseline.json": '{"a.py": 3}',
        "list-baseline.json": "[1, 2]",
        "negative-baseline.json": '{"a.py": {"X": -1}}',
        "boolean-baseline.json": '{"a.py": {"X": true}}',
        "text-baseline.json": '{"a.py": {"X": "3"}}',
        "hollow-baseline.json": '{"a.py": {}}',
        "broken-baseline.json": "{nope",
    }
    for name, body in refused.items():
        (tmp_path / name).write_text(body, encoding="utf-8")
        That(kinds.sum_of(tmp_path / name)).is_same(None, name)
    plain = tmp_path / "public_ratchet_baseline.txt"
    plain.write_text("a::b\n", encoding="utf-8")
    That(kinds.sum_of(plain)).is_same(None)


def test_an_empty_object_baseline_sums_to_zero_so_its_series_keeps_emitting(
    tmp_path: Path,
) -> None:
    """W2295: nemik's mypy baseline went empty and its sum series ended; empty is no debt."""
    empty = tmp_path / "mypy-baseline.json"
    empty.write_text("{}", encoding="utf-8")
    That(kinds.sum_of(empty)).equals(0)
    That(kinds.value_of(empty)).equals(0)
    ledger = tmp_path / "debt-ledger.json"
    ledger.write_text("{}", encoding="utf-8")
    That(kinds.sum_of(ledger)).is_same(None)
    That(kinds.value_of(ledger)).equals(0)


def test_a_dict_ratchet_counts_its_declared_entry_list_whatever_its_documentation_key_says(
    tmp_path: Path,
) -> None:
    """W4930: luthen's six shapes count the length of their entry list, and `_` changes nothing."""
    for name, (key, body) in LUTHEN_SHAPES.items():
        path = tmp_path / name
        declared = len(cast("Sized", body[key]))
        notes: list[object] = [body["_"], "", [], ["a much longer note", "of three", "lines"]]
        for note in notes:
            noted: dict[str, object] = {**body, "_": note}
            path.write_text(json.dumps(noted), encoding="utf-8")
            That(kinds.value_of(path)).equals(declared, name)
        bare: dict[str, object] = {key: body[key]}
        path.write_text(json.dumps(bare), encoding="utf-8")
        That(kinds.value_of(path)).equals(declared, name)


def test_an_underscore_key_below_the_top_level_is_data_and_still_counts(tmp_path: Path) -> None:
    """Only the top-level documentation key is skipped (W4924): a nested `_` is an entry."""
    nested = tmp_path / "debt-ledger.json"
    nested.write_text('{"_": "note", "a": {"_": "x", "b": "y"}}', encoding="utf-8")
    That(kinds.value_of(nested)).equals(len(["x", "y"]))
    bare = tmp_path / "bare-baseline.json"
    bare.write_text('["_", "z"]', encoding="utf-8")
    That(kinds.value_of(bare)).equals(len(["_", "z"]))


def test_a_list_item_that_is_an_object_is_one_entry_whatever_its_fields(tmp_path: Path) -> None:
    """W4930: a six-field row read 6 and is one row; a scalar item and a nested list still sum."""
    rows = tmp_path / "rows-baseline.json"
    body: dict[str, object] = {"rows": [_SIX_FIELDS, _SIX_FIELDS], "ids": ["a", ["b", "c"]]}
    rows.write_text(json.dumps(body), encoding="utf-8")
    That(kinds.value_of(rows)).equals(len([1, 2]) + len(["a", "b", "c"]))


def test_a_dict_ratchets_entries_skip_the_documentation_key_and_list_a_row_once(
    tmp_path: Path,
) -> None:
    """W4930: the list agrees with the census for luthen's shapes, rows keyed by position."""
    for name, (_key, body) in LUTHEN_SHAPES.items():
        path = tmp_path / name
        path.write_text(json.dumps(body), encoding="utf-8")
        listed = present(entries.entries_of(path), name)
        That(len(listed)).equals(present(kinds.value_of(path), name), name)
        holds(all(not entry.key.startswith("_") for entry in listed), name)
    rows = tmp_path / "rows-baseline.json"
    first: dict[str, int] = {"a": 1, "b": 2}
    second: dict[str, int] = {"a": 3}
    two_rows: dict[str, object] = {"_": "n", "inline_debt": [first, second]}
    rows.write_text(json.dumps(two_rows), encoding="utf-8")
    keys = [entry.key for entry in present(entries.entries_of(rows), "rows")]
    That(keys).equals(["inline_debt/0", "inline_debt/1"])
