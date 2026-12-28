# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""W3499: the plant table of the W2724 device is whole, pinned to its file and sharded.

The table is `instruments/worktreereap_remove_plants.py`. Nothing here runs a plant: the runner is
W3500. What is tested is what the runner trusts: the bytes it is given are the bytes the patterns
were written for, each pattern means one place in them, each label the device's test cites has a
row or a declared internal plant, and each row is run in exactly one shard.
"""

import importlib.util
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Protocol, cast

import pytest
from mikemol.expect import Having, That, holds, needed


class _Row(Protocol):
    name: str
    expected: str
    edits: tuple[tuple[str, str], ...]
    transform: str
    cited: bool


class _Plants(Protocol):
    """The surface of the plant table this test reads."""

    PINNED_BLOB: str
    SURVIVED: str
    VERDICTS: frozenset[str]
    TRANSFORMS: frozenset[str]
    ROWS: tuple[_Row, ...]
    SHARDS: tuple[tuple[str, ...], ...]

    def blob_id(self, data: bytes) -> str: ...
    def pin_holds(self, data: bytes) -> bool: ...
    def label_of(self, row: _Row) -> str: ...
    def mismatches(self, text: str) -> list[str]: ...
    def shard_problems(
        self, names: Sequence[str], shards: Sequence[Sequence[str]]
    ) -> list[str]: ...


def _load() -> _Plants:
    # ⚑ LOADED BY PATH: the table is a module beside the tests, and no test of this distribution
    # imports one by name (neither the bazel test runner nor mypy has `tests` on its path).
    name = "worktreereap_remove_plants"
    path = Path(__file__).with_name("instruments") / f"{name}.py"
    spec = needed(importlib.util.spec_from_file_location(name, path))
    loader = needed(spec.loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module  # a dataclass finds its own module here
    loader.exec_module(module)
    return cast("_Plants", module)


plants = _load()
_DEVICE = Path(__file__).with_name("test_worktreereap_remove.py")
_EMPTY_BLOB = "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391"  # `git hash-object /dev/null`
_HELLO_BLOB = (
    "3b18e512dba79e4c8300dd08aeb37f8e728b8dad"  # `printf 'hello world\n' | git hash-object --stdin`
)


def _bytes() -> bytes:
    return _DEVICE.read_bytes()


def test_the_blob_id_is_the_one_git_gives() -> None:
    """W3499: `blob_id` agrees with `git hash-object` on the empty file and on one line."""
    That(plants.blob_id(b"")).equals(_EMPTY_BLOB)
    That(plants.blob_id(b"hello world\n")).equals(_HELLO_BLOB)


def test_the_table_is_pinned_to_the_device_test_it_was_built_against() -> None:
    """W3499: the committed bytes of the device's test are the pinned blob."""
    That(plants.blob_id(_bytes())).equals(plants.PINNED_BLOB)
    needed(plants.pin_holds(_bytes()))


@pytest.mark.parametrize("change", ["flip", "append", "truncate"])
def test_a_one_byte_change_to_the_device_test_breaks_the_pin(change: str) -> None:
    """W3499: one byte differing, however it differs, is a refusal and not a plant."""
    data = _bytes()
    changed = {
        "flip": bytes([data[0] ^ 1]) + data[1:],
        "append": data + b"\n",
        "truncate": data[:-1],
    }[change]
    Having({-1, 0, 1}).contains(len(changed) - len(data))
    That(changed).not_equals(data)
    holds(not plants.pin_holds(changed))


def test_the_table_matches_the_device_test_in_both_directions() -> None:
    """W3499: every pattern means one place in the file and every cited label has a home."""
    That(plants.mismatches(_DEVICE.read_text(encoding="utf-8"))).equals([])


def test_a_pattern_removed_from_the_file_is_reported() -> None:
    """W3499: the file side. The text a row replaces gone, the table says which row."""
    row = next(row for row in plants.ROWS if row.name.startswith("R6d"))
    old = row.edits[0][0]
    text = _DEVICE.read_text(encoding="utf-8").replace(old, "", 1)
    found = plants.mismatches(text)
    needed(any(line.startswith(row.name) and "0 times" in line for line in found))


def test_a_pattern_that_has_become_two_places_is_reported() -> None:
    """W3499: a replacement that would plant in the wrong place is refused as ambiguous."""
    row = next(row for row in plants.ROWS if row.name.startswith("R6d"))
    old = row.edits[0][0]
    text = _DEVICE.read_text(encoding="utf-8") + old
    needed(any(line.startswith(row.name) and "2 times" in line for line in plants.mismatches(text)))


def test_a_label_the_file_stops_citing_is_reported() -> None:
    """W3499: the file side of the labels. A row claims a citation the module no longer makes."""
    text = _DEVICE.read_text(encoding="utf-8").replace("A-M6b", "A-X6b")
    Having(plants.mismatches(text)).contains("label A-M6b is in the table and not cited")


def test_an_internal_plant_the_file_stops_citing_is_reported() -> None:
    """W3499: the file side, for the plants the module makes inside itself."""
    text = _DEVICE.read_text(encoding="utf-8").replace("P3c", "Q3c")
    Having(plants.mismatches(text)).contains("label P3c is in the table and not cited")


def test_a_label_the_file_begins_citing_is_reported() -> None:
    """W3499: the table side. A plant added to the module with no row for it."""
    text = _DEVICE.read_text(encoding="utf-8") + "\n# the P9 plant\n"
    Having(plants.mismatches(text)).contains("label P9 is cited and has no row")


def test_a_row_removed_from_the_table_is_reported(monkeypatch: pytest.MonkeyPatch) -> None:
    """W3499: the table side, in the table. A cited plant with its row gone."""
    kept = tuple(row for row in plants.ROWS if plants.label_of(row) != "P5")
    monkeypatch.setattr(plants, "ROWS", kept)
    Having(plants.mismatches(_DEVICE.read_text(encoding="utf-8"))).contains(
        "label P5 is cited and has no row"
    )


def test_every_row_has_a_known_verdict_and_a_unique_name_and_a_change() -> None:
    """W3499: a row is a change, a named transform or the control, with a verdict to match."""
    names = [row.name for row in plants.ROWS]
    That(len(set(names))).equals(len(names))
    for row in plants.ROWS:
        Having(plants.VERDICTS).contains(row.expected)
        holds(not (row.edits and row.transform))
        needed(not row.transform or row.transform in plants.TRANSFORMS)
        needed(all(old != new for old, new in row.edits))
        if not row.edits and not row.transform:
            That(row.name).equals("R6 unmutated (control)")
            That(row.expected).equals(plants.SURVIVED)


def test_every_row_is_in_exactly_one_shard_and_the_shards_are_four_or_five_rows() -> None:
    """W3499: the sharding of the real table is whole."""
    That(plants.shard_problems([row.name for row in plants.ROWS], plants.SHARDS)).equals([])


def test_a_row_in_no_shard_is_reported() -> None:
    """W3499: a shard that dropped a row would run a grid that silently lacks it."""
    names = [row.name for row in plants.ROWS]
    shards = [list(shard) for shard in plants.SHARDS]
    shards[0].remove(names[0])
    found = plants.shard_problems(names, shards)
    Having(found).contains(f"{names[0]} is in 0 shards, not one: []")


def test_a_row_in_two_shards_is_reported() -> None:
    """W3499: a row run twice is a verdict counted twice."""
    names = [row.name for row in plants.ROWS]
    shards = [list(shard) for shard in plants.SHARDS]
    shards[1].append(names[0])
    found = plants.shard_problems(names, shards)
    Having(found).contains(f"{names[0]} is in 2 shards, not one: [0, 1]")
    Having(found).contains("shard 1 has 6 rows, not four or five")


def test_a_shard_naming_no_row_is_reported() -> None:
    """W3499: a renamed row leaves its old name in a shard, and the shard is refused."""
    names = [row.name for row in plants.ROWS]
    shards = [list(shard) for shard in plants.SHARDS]
    shards[2][0] = "P2 renamed"
    found = plants.shard_problems(names, shards)
    Having(found).contains("shard 2 names P2 renamed, which is no row")
    needed(any("is in 0 shards" in line for line in found))
