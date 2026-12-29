# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""A bare path that is a declared ratchet is stored as a `file:` tag (W4932, github:W531).

⚑ THE PAYDOWN GUARD MATCHES `file:<path>` AND NOTHING ELSE. paydown_cards, operator_held and nemik's
BehindWithoutPaydownShape look for a card whose touches name the ratchet as `file:<path>`; an
unprefixed tag is a topic (tags.py), so luthen-observability's W4824, the real paydown card for
baseline_notices, stored the bare path and the guard read "no paydown card named". The writer
therefore stores the canonical spelling: a tag with no prefix that equals a path the repo declares
as a ratchet becomes `file:<path>`, and the writer says so.

⚑ ONLY A DECLARED PATH, AND ONLY AN EXACT MATCH. The repo's own `ratchets.json` is the list (the
file the census reads, `{"ratchets": [{"path": ...}]}`); a bare tag that is any other word stays a
topic, and a tag that already has a prefix is left alone. THE LIMIT: a ratchet the census finds only
by its file name (a repository with no `ratchets.json`, such as mtools itself) is not named here,
because this distribution imports no sibling to learn the name patterns; such a path stays a topic
until it is declared.

⚑ AN ABSENT OR MALFORMED LIST MEANS NONE, like generated.py: the spelling is only ever changed by a
list that parses.
"""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from mikemol.pathsforward.tags import parse_tag

FILE = "ratchets.json"
PREFIX = "file:"


def declared(root: Path) -> frozenset[str]:
    """Read the exact repo-relative paths a repo declares as ratchets.

    Returns:
        the paths, or none when the file is absent, unreadable or not in the expected shape.

    """
    try:
        doc: object = json.loads((root / FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return frozenset()
    rows = cast("dict[str, object]", doc).get("ratchets") if isinstance(doc, dict) else None
    if not isinstance(rows, list):
        return frozenset()
    named = [cast("dict[str, object]", row).get("path") for row in rows if isinstance(row, dict)]
    return frozenset(p for p in named if isinstance(p, str))


@dataclass(frozen=True)
class Qualified:
    """The tags to store, and each (as written, as stored) pair the writer respelled."""

    tags: tuple[str, ...]
    changed: tuple[tuple[str, str], ...]


def qualify(tags: Sequence[str], paths: frozenset[str]) -> Qualified:
    """Respell each bare tag that equals a declared ratchet path as a `file:` tag.

    Returns:
        the tags in order with those respelled, and the pairs that were.

    """
    stored: list[str] = []
    changed: list[tuple[str, str]] = []
    for raw in tags:
        if parse_tag(raw).grain == "topic" and raw in paths:
            stored.append(PREFIX + raw)
            changed.append((raw, PREFIX + raw))
        else:
            stored.append(raw)
    return Qualified(tuple(stored), tuple(changed))
