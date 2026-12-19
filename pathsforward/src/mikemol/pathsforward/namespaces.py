# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The declared card namespaces: one prefix per card type, each with its own counter (W2410).

⚑ THE TABLE IS DATA, NOT A LETTER IN EACH READER. A reader (this writer, nemik) asks `load()` which
prefixes exist and whether a card of that prefix is ranked as ready work, and hard-codes no letter.
The table is package data, `data/namespaces.json`, shaped `{version, rows}`; a reader that meets a
version it does not know REFUSES (`NamespaceError`) and never guesses at the rows.

⚑ A ROW IS `{prefix, kind, counter, ranked}`. `prefix` is one capital letter, `kind` names the card
type, `counter` is where its next number lives in the queue document (`counter` for W, a dotted
path such as `counters.A` for another), and `ranked` is False for a prefix that must stay out of
ready-work ranking (an occurrence is declared and closed by its witness, never worked off a queue).

⚑ IDENTITY IS REPO-SCOPED: a symbol is unique within its repository and is cited as `repo:prefix+n`.
"""

import json
from pathlib import Path
from typing import NamedTuple, cast

VERSION = 1
TABLE = Path(__file__).with_name("data") / "namespaces.json"
_FIELDS = frozenset({"prefix", "kind", "counter", "ranked"})


class NamespaceError(ValueError):
    """The table is not one this reader knows: another version, or a row that is malformed."""


class Namespace(NamedTuple):
    """One card type: its prefix, its kind, where its counter lives, and whether it is ranked."""

    prefix: str
    kind: str
    counter: str
    ranked: bool


def _row(raw: object) -> Namespace:
    # One row, every field checked: a table nobody can read is refused, not half read.
    if not isinstance(raw, dict) or set(cast("dict[str, object]", raw)) != _FIELDS:
        msg = f"a namespace row must be an object with exactly {sorted(_FIELDS)}, got {raw!r}"
        raise NamespaceError(msg)
    fields = cast("dict[str, object]", raw)
    prefix, kind, counter, ranked = (fields[k] for k in ("prefix", "kind", "counter", "ranked"))
    if not (isinstance(prefix, str) and len(prefix) == 1 and prefix.isascii() and prefix.isupper()):
        msg = f"a namespace prefix is one capital letter, got {prefix!r}"
        raise NamespaceError(msg)
    if not (isinstance(kind, str) and kind and isinstance(counter, str) and counter):
        msg = f"namespace {prefix} needs a non-empty kind and counter path"
        raise NamespaceError(msg)
    if not isinstance(ranked, bool):
        msg = f"namespace {prefix}: ranked is true or false, got {ranked!r}"
        raise NamespaceError(msg)
    return Namespace(prefix, kind, counter, ranked)


def load(path: Path = TABLE) -> list[Namespace]:
    """Read the declared namespaces.

    Returns:
        the rows in file order, each prefix once.

    Raises:
        NamespaceError: when the version is not `VERSION`, the document or a row has the wrong
            shape, or a prefix appears twice.

    """
    doc: object = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(doc, dict) or cast("dict[str, object]", doc).get("version") != VERSION:
        msg = f"{path.name} is not a version {VERSION} namespace table"
        raise NamespaceError(msg)
    raw = cast("dict[str, object]", doc).get("rows")
    if not isinstance(raw, list):
        msg = f"{path.name} has no list of rows"
        raise NamespaceError(msg)
    rows = [_row(item) for item in cast("list[object]", raw)]
    prefixes = [row.prefix for row in rows]
    if len(set(prefixes)) != len(prefixes):
        msg = f"{path.name} declares a prefix twice: {sorted(prefixes)}"
        raise NamespaceError(msg)
    return rows


_HELD: dict[str, frozenset[str]] = {}


def prefixes() -> frozenset[str]:
    """Read the declared prefixes once per process, so a reader of many symbols reads one file.

    Returns:
        the one-letter prefixes the shipped table declares.

    """
    if "prefixes" not in _HELD:
        _HELD["prefixes"] = frozenset(row.prefix for row in load())
    return _HELD["prefixes"]


def allocate(doc: dict[str, object], row: Namespace) -> str:
    """Take the next symbol of one namespace, advancing only that namespace's counter.

    A counter that the document does not hold yet starts at nought, so a queue written before the
    namespace existed needs no migration.

    Returns:
        the symbol, the row's prefix followed by the new count.

    Raises:
        NamespaceError: when the counter, or a table on the way to it, is of the wrong type.

    """
    *tables, leaf = row.counter.split(".")
    holder = doc
    for name in tables:
        inner = holder.setdefault(name, {})
        if not isinstance(inner, dict):
            msg = f"`{name}` is {inner!r}, not a table of counters"
            raise NamespaceError(msg)
        holder = cast("dict[str, object]", inner)
    held = holder.get(leaf, 0)
    if not isinstance(held, int) or isinstance(held, bool) or held < 0:
        msg = f"`{row.counter}` is {held!r}, not a non-negative integer"
        raise NamespaceError(msg)
    holder[leaf] = held + 1
    return f"{row.prefix}{held + 1}"


def held(doc: dict[str, object], row: Namespace) -> int:
    """Read where one namespace's counter stands, without moving it.

    Returns:
        the count; 0 when the document does not hold the counter yet.

    Raises:
        NamespaceError: when the counter, or a table on the way to it, is of the wrong type.

    """
    node: object = doc
    for name in row.counter.split("."):
        if not isinstance(node, dict):
            msg = f"`{row.counter}` runs through {node!r}, not a table of counters"
            raise NamespaceError(msg)
        table = cast("dict[str, object]", node)
        if name not in table:
            return 0
        node = table[name]
    if not isinstance(node, int) or isinstance(node, bool) or node < 0:
        msg = f"`{row.counter}` is {node!r}, not a non-negative integer"
        raise NamespaceError(msg)
    return node
