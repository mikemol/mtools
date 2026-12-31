# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for the declared card namespaces: the shipped table and a reader that refuses."""

from __future__ import annotations

import json
from pathlib import Path
from typing import cast

import pytest
from mikemol.expect import Having, That, instance, needed

from mikemol.pathsforward import check, cli, ledger, namespaces, ops, store
from mikemol.pathsforward.model import State, declared_symbol

_ROOT = Path("/repo")


_ROW = {"prefix": "W", "kind": "work", "counter": "counter", "ranked": True}


def _table(tmp_path: Path, doc: object) -> Path:
    """Write a namespace table holding `doc`.

    Returns:
        the file's path.

    """
    path = tmp_path / "namespaces.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def test_the_shipped_table_declares_work_and_occurrence_and_only_work_is_ranked() -> None:
    """W is the work counter and ranked; A is an occurrence with its own counter, never ranked."""
    That(namespaces.load()).equals(
        [
            namespaces.Namespace("W", "work", "counter", ranked=True),
            namespaces.Namespace("A", "occurrence", "counters.A", ranked=False),
        ]
    )


@pytest.mark.parametrize(
    "doc",
    [{"version": 2, "rows": [_ROW]}, {"rows": [_ROW]}, [_ROW], "rows"],
)
def test_a_table_of_another_version_or_shape_is_refused_not_read(
    tmp_path: Path, doc: object
) -> None:
    """A reader that does not know the version never guesses at the rows."""
    with pytest.raises(namespaces.NamespaceError, match="version"):
        namespaces.load(_table(tmp_path, doc))


@pytest.mark.parametrize(
    "row",
    [
        {**_ROW, "prefix": "w"},
        {**_ROW, "prefix": "WW"},
        {**_ROW, "kind": ""},
        {**_ROW, "counter": ""},
        {**_ROW, "ranked": "yes"},
        {"prefix": "W", "kind": "work", "counter": "counter"},
    ],
)
def test_a_malformed_row_is_refused(tmp_path: Path, row: dict[str, object]) -> None:
    """Every field is checked: a lower-case or long prefix, an empty name, a non-boolean, a gap."""
    with pytest.raises(namespaces.NamespaceError):
        namespaces.load(_table(tmp_path, {"version": 1, "rows": [row]}))


def test_a_prefix_declared_twice_is_refused(tmp_path: Path) -> None:
    """Two rows for one letter would give one prefix two counters."""
    doc = {"version": 1, "rows": [_ROW, {**_ROW, "kind": "other"}]}
    with pytest.raises(namespaces.NamespaceError, match="twice"):
        namespaces.load(_table(tmp_path, doc))


def test_allocating_advances_only_the_rows_own_counter() -> None:
    """An occurrence takes its own number: the work counter does not move, and neither is reused."""
    work, occurrence = namespaces.load()
    doc: dict[str, object] = {"counter": 7}
    taken = [namespaces.allocate(doc, row) for row in (occurrence, occurrence, work)]
    That(taken).equals(["A1", "A2", "W8"])
    That(doc).equals({"counter": 8, "counters": {"A": 2}})


@pytest.mark.parametrize(
    "held", [{"counters": []}, {"counters": {"A": True}}, {"counters": {"A": -1}}]
)
def test_a_counter_that_is_not_a_count_is_refused(held: dict[str, object]) -> None:
    """Nothing is minted from a counter that cannot be read."""
    _, occurrence = namespaces.load()
    with pytest.raises(namespaces.NamespaceError, match="counter"):
        namespaces.allocate(held, occurrence)


_WORK = 5
_CHECKED = 3
_NEXT_WORK = _WORK + 1


def _queue(counter: int = _WORK) -> State:
    """Build an empty queue whose work counter reads `counter`.

    Returns:
        the state.

    """
    doc: dict[str, object] = {"counter": counter, "waypoints": [], "residue": []}
    return State(doc, cast("list[dict[str, object]]", doc["waypoints"]), [], counter, _ROOT)


def test_a_work_card_is_still_minted_from_the_work_counter() -> None:
    """The default kind is work: W takes the next number and no other counter appears."""
    state = _queue()
    That(ops.add(state, ops.Draft("Land the table"), "2026-12-17T00:00:00Z")).equals("W6")
    That(state.doc["counter"]).equals(_NEXT_WORK)
    Having(state.doc).lacks("counters")


def test_an_occurrence_is_minted_from_its_own_counter_and_leaves_the_work_counter() -> None:
    """An A card takes A1 and the work counter does not move."""
    state = _queue()
    draft = ops.Draft("The gate is down", kind="occurrence")
    That(ops.add(state, draft, "2026-12-17T00:00:00Z")).equals("A1")
    That(state.doc["counter"]).equals(_WORK)
    That(state.doc["counters"]).equals({"A": 1})


def test_a_kind_nobody_declared_is_refused_and_mints_nothing() -> None:
    """The refusal names the kind, and neither counter nor queue changes."""
    state = _queue()
    with pytest.raises(ops.RefusedError, match="weather"):
        ops.add(state, ops.Draft("Rain", kind="weather"), "2026-12-17T00:00:00Z")
    That(state.doc).equals({"counter": _WORK, "waypoints": [], "residue": []})


def _held_queue(symbols: list[str], counters: object) -> State:
    """Build a queue holding `symbols` whose work counter is 3 and whose A counter is `counters`.

    Returns:
        the state.

    """
    doc: dict[str, object] = {
        "counter": _CHECKED,
        "counters": counters,
        "waypoints": [{"symbol": sym} for sym in symbols],
        "residue": [],
    }
    return State(doc, cast("list[dict[str, object]]", doc["waypoints"]), [], _CHECKED, _ROOT)


def test_a_declared_occurrence_symbol_is_not_malformed_and_an_undeclared_one_is() -> None:
    """A1 is an occurrence the table declares; B1 is a prefix nobody declared."""
    That(check.malformed(_held_queue(["W1", "A1"], {"A": 1}))).equals([])
    That(check.malformed(_held_queue(["B1"], {"A": 1}))).equals(["'B1': not a W<n> symbol"])


def test_an_occurrence_above_its_own_counter_is_reported_and_one_at_it_is_not() -> None:
    """The A counter, not the work counter, bounds an A symbol."""
    state = _held_queue(["A1", "A2", "A3"], {"A": 2})
    That(check.above_counter(state)).equals(["A3: above counter=2"])


def test_an_occurrence_issued_and_stored_nowhere_is_a_gap() -> None:
    """The coverable gate reads each declared counter, not only the work one."""
    state = _held_queue(["W1", "W2", "W3", "A1"], {"A": 2})
    That(check.coverage(state)).equals(
        ["A2: issued (counters.A) but in neither waypoints nor residue"]
    )


def test_a_counter_nobody_can_read_is_named_by_the_counter_check() -> None:
    """A boolean is no count: the symbol is reported with why, and nothing crashes."""
    found = check.above_counter(_held_queue(["A1"], {"A": True}))
    That(len(found)).equals(1)
    needed(found[0].startswith("A1: "))
    Having(found[0]).contains("counters.A")


def _queue_of(records: list[dict[str, object]]) -> State:
    """Build a queue of `records` whose work counter is 3 and whose A counter is 1.

    Returns:
        the state.

    """
    doc: dict[str, object] = {
        "counter": _CHECKED,
        "counters": {"A": 1},
        "waypoints": records,
        "residue": [],
    }
    return State(doc, records, [], _CHECKED, _ROOT)


def test_an_edge_to_an_occurrence_that_exists_resolves_and_one_that_does_not_dangles() -> None:
    """An edge into A1 is judged like an edge into a W symbol: found, or named dangling."""
    both: list[dict[str, object]] = [
        {"symbol": "A1"},
        {"symbol": "W1", "enables": ["A1"], "blocked_on": ["A9"]},
    ]
    That(check.edges(_queue_of(both))).equals(["W1 -> A9: dangling edge"])


def test_a_caused_by_an_occurrence_that_does_not_exist_is_named() -> None:
    """caused_by an A symbol is judged here, as a W symbol is."""
    cards: list[dict[str, object]] = [
        {"symbol": "A1"},
        {"symbol": "W1", "caused_by": "A1"},
        {"symbol": "W2", "caused_by": "A7"},
    ]
    That(check.causes(_queue_of(cards))).equals(
        ["W2: caused_by A7 resolves to neither a waypoint nor residue"]
    )


def test_add_refuses_an_edge_to_a_declared_prefix_until_its_readers_are_widened() -> None:
    """A5 and luthen:A5 are refused as B5 is: the blocker readers parse W only."""
    state = _queue()
    for edge in ("A5", "luthen:A5", "B5"):
        with pytest.raises(ops.RefusedError, match=edge):
            ops.add(state, ops.Draft("Follow it", enables=(edge,)), "2026-12-17T00:00:00Z")
    That(state.doc["counter"]).equals(_WORK)
    That(state.waypoints).equals([])


def test_a_declared_symbol_parses_to_prefix_and_number_and_nothing_else_does() -> None:
    """A12 is (A, 12) when A is declared; an undeclared prefix, A0 and a bare A are None."""
    declared = {"W", "A"}
    That(declared_symbol("A12", declared)).equals(("A", 12))
    That(declared_symbol("W3", declared)).equals(("W", 3))
    That(declared_symbol("B12", declared)).is_same(None)
    That(declared_symbol("A0", declared)).is_same(None)
    That(declared_symbol("A", declared)).is_same(None)
    That(declared_symbol("W3", {"A"})).is_same(None)
    That(declared_symbol(7, declared)).is_same(None)


def _state_file(tmp_path: Path) -> Path:
    """Write a state whose work counter is 3, with W1 live and no occurrence yet.

    Returns:
        the state path.

    """
    doc: dict[str, object] = {
        "counter": _CHECKED,
        "project_root": str(tmp_path),
        "state_path": "/elsewhere/live/paths-forward.json",
        "waypoints": [{"symbol": "W1", "title": "tW1", "status": "ready"}],
        "residue": [],
    }
    path = tmp_path / "paths-forward.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def _read(path: Path) -> dict[str, object]:
    """Read the state file back as a document.

    Returns:
        the document.

    """
    return cast("dict[str, object]", json.loads(path.read_text(encoding="utf-8")))


def test_add_with_a_namespace_mints_that_prefix_and_leaves_the_work_counter(
    tmp_path: Path,
) -> None:
    """`--namespace occurrence` mints A1 from counters.A; without it a card is still W4."""
    path = _state_file(tmp_path)
    That(
        cli.main(["--state", str(path), "--add", "gate down", "--namespace", "occurrence"])
    ).equals(0)
    doc = _read(path)
    That(doc["counter"]).equals(_CHECKED)
    That(doc["counters"]).equals({"A": 1})
    That(cli.main(["--state", str(path), "--add", "plain"])).equals(0)
    That(_read(path)["counter"]).equals(_CHECKED + 1)


def test_a_namespace_nobody_declared_or_on_another_mode_is_refused_and_changes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """An unknown name is refused by name, and `--update` refuses the flag it does not read."""
    path = _state_file(tmp_path)
    before = path.read_text(encoding="utf-8")
    refused = cli.EXIT_REFUSED
    That(cli.main(["--state", str(path), "--add", "x", "--namespace", "weather"])).equals(refused)
    Having(capsys.readouterr().err).contains("weather")
    That(cli.main(["--state", str(path), "--update", "W1", "--namespace", "occurrence"])).equals(
        refused
    )
    Having(capsys.readouterr().err).contains("--namespace")
    That(path.read_text(encoding="utf-8")).equals(before)


def test_the_ledger_writes_and_reads_a_declared_symbol_and_refuses_an_undeclared_one() -> None:
    """A1 is a legal symbol column and parses back; B1 is neither written nor read."""
    stamp = "2026-12-17T00:00:00Z"
    written = ledger.line(ledger.Entry("tick", "A1", "minted", "-", "gate down"), stamp)
    read = ledger.parse(written)
    read = instance(read, ledger.Parsed)
    That(read.entry.symbol).equals("A1")
    with pytest.raises(ledger.MalformedEntryError, match="B1"):
        ledger.line(ledger.Entry("tick", "B1", "minted", "-", "x"), stamp)
    instance(ledger.parse(written.replace(" A1 ", " B1 ")), ledger.Unparsed)


def test_an_episode_key_mints_once_and_a_retry_returns_the_same_card() -> None:
    """The same key twice is one card and one counter step; another key is the next card."""
    state = _queue()
    now = "2026-12-17T00:00:00Z"
    draft = ops.Draft("The gate is down", kind="occurrence", episode="gate-2026-12-17")
    That(ops.add(state, draft, now)).equals("A1")
    That(ops.add(state, draft, now)).equals("A1")
    That(len(state.waypoints)).equals(1)
    That(state.doc["counters"]).equals({"A": 1})
    other = ops.Draft("The bus is down", kind="occurrence", episode="bus-2026-12-17")
    That(ops.add(state, other, now)).equals("A2")
    That(state.waypoints[0]["episode"]).equals("gate-2026-12-17")


def test_a_retried_episode_through_the_cli_saves_and_ledgers_nothing_twice(tmp_path: Path) -> None:
    """The same --episode twice is one A card and one minted line; --update refuses the flag."""
    path = _state_file(tmp_path)
    args = ["--state", str(path), "--add", "gate down", "--namespace", "occurrence"]
    That(cli.main([*args, "--episode", "gate-2026-12-17"])).equals(0)
    That(cli.main([*args, "--episode", "gate-2026-12-17"])).equals(0)
    doc = _read(path)
    That([w["symbol"] for w in cast("list[dict[str, object]]", doc["waypoints"])]).equals(
        ["W1", "A1"]
    )
    That(doc["counters"]).equals({"A": 1})
    minted = store.sibling(path, store.LEDGER).read_text(encoding="utf-8").splitlines()
    That(len(minted)).equals(1)
    Having(minted[0]).contains(" A1 ")
    refused = cli.EXIT_REFUSED
    That(cli.main(["--state", str(path), "--update", "W1", "--episode", "k"])).equals(refused)


def test_one_episode_key_under_two_kinds_is_two_cards() -> None:
    """The key is scoped by kind: a retry in either namespace returns its own card."""
    state = _queue()
    now = "2026-12-17T00:00:00Z"
    work = ops.Draft("Plain", episode="shared-key")
    occurrence = ops.Draft("The gate is down", kind="occurrence", episode="shared-key")

    def fresh() -> State:
        return State(
            state.doc, state.waypoints, state.residue, cast("int", state.doc["counter"]), _ROOT
        )

    That(ops.add(fresh(), work, now)).equals("W6")
    That(ops.add(fresh(), occurrence, now)).equals("A1")
    That(ops.add(fresh(), occurrence, now)).equals("A1")
    That(ops.add(fresh(), work, now)).equals("W6")
    That([w["symbol"] for w in state.waypoints]).equals(["W6", "A1"])


def test_prefixes_are_the_shipped_tables_prefixes_read_once() -> None:
    """The cache holds the table's one-letter prefixes, and a second call is the same object."""
    That(namespaces.prefixes()).equals(frozenset(row.prefix for row in namespaces.load()))
    That(namespaces.prefixes()).is_same(namespaces.prefixes())
