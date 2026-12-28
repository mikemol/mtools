# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""A JSON baseline of `<repo>:<id>` strings charges a repository only for its own ids (W2937).

⚑ THE CONTROLS: nemik's `retro-sustain-baseline.json` held nine ids none of them nemik's, and the
guard refused every nemik stack for a fall only the owners could pay (nemik:W2546). A mixed list is
CAPPED at the repo's own share (2 own of 9, required 3, owes 2); a list of all own ids counts whole
as before; an id with no prefix is the repo's own; a document that is not a flat list of strings
stays unknown and its requirement stands; and a baseline held wholly by others is skipped with a
note naming them, never silently.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from mikemol.expect import Having, That, present

from mikemol.hooks import ratchet_pace

if TYPE_CHECKING:
    from pathlib import Path

_NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
_FRESH = "2026-12-09T11:00:00Z"
_BASELINE = "data/retro-baseline.json"
_PLAIN = "data/plain.txt"
_TWO = 2
_THREE = 3
_NINE = 9


def _root(tmp_path: Path, ids: object) -> Path:
    root = tmp_path / "r"
    (root / "data").mkdir(parents=True)
    (root / ".claude").mkdir()
    (root / _BASELINE).write_text(json.dumps(ids), encoding="utf-8")
    (root / _PLAIN).write_text("a 1\nb 2\n", encoding="utf-8")
    (root / ".claude" / "paths-forward.json").write_text('{"waypoints": []}', encoding="utf-8")
    return root


def _row(ratchet: str, required: int) -> ratchet_pace.Row:
    return ratchet_pace.Row("r", ratchet, "behind", 0, required)


def _pace_line(row: ratchet_pace.Row) -> str:
    record: dict[str, str] = {
        "repo": row.repo,
        "ratchet": row.ratchet,
        "state": row.state,
        "observed": "0",
        "required": str(row.required),
    }
    return json.dumps(record)


def test_a_mixed_list_is_capped_at_the_repos_own_share(tmp_path: Path) -> None:
    """2 own ids and 7 foreign, required 3: the repo owes 2, not 3 and not nothing."""
    ids = ["r:R1", "r:R2"] + [f"other:R{n}" for n in range(7)]
    root = _root(tmp_path, ids)
    That(len(ids)).equals(_NINE)
    That(ratchet_pace.entries_in(root, _BASELINE, "r")).equals(_TWO)
    got = ratchet_pace.owed([_row(_BASELINE, _THREE)], "r", root)
    That([(o.ratchet, o.required, o.entries) for o in got]).equals([(_BASELINE, _TWO, _TWO)])


def test_all_own_ids_count_whole_and_an_unprefixed_id_is_own(tmp_path: Path) -> None:
    """The control: a list of the repo's own ids owes the full requirement; `R7` has no prefix."""
    root = _root(tmp_path, ["r:R1", "r:R2", "r:R3"])
    got = ratchet_pace.owed([_row(_BASELINE, _TWO)], "r", root)
    That([(o.required, o.entries) for o in got]).equals([(_TWO, _THREE)])
    bare = _root(tmp_path / "bare", ["R7", "other:R1"])
    That(ratchet_pace.entries_in(bare, _BASELINE, "r")).equals(1)


def test_a_list_every_id_of_which_is_foreign_is_not_owed_and_the_refusal_names_the_owners(
    tmp_path: Path,
) -> None:
    """Nothing owed on it; with another ratchet owed, the refusal says who holds the ids."""
    root = _root(tmp_path, ["github:R242", "luthen-observability:R5", "github:R244"])
    That(ratchet_pace.owed([_row(_BASELINE, 1)], "r", root)).equals([])
    That(ratchet_pace.foreign_owners(root, _BASELINE, "r")).equals(
        ["github", "luthen-observability"]
    )
    rows = [_row(_BASELINE, 1), _row(_PLAIN, 1)]
    lines = "\n".join([f'{{"as_of": "{_FRESH}", "window": "10"}}'] + [_pace_line(r) for r in rows])
    pace = tmp_path / "pace.json"
    pace.write_text(lines + "\n", encoding="utf-8")
    reason = ratchet_pace.stack_reason(root, ["hooks/x.py"], _NOW, pace)
    reason = present(reason)
    Having(reason).contains(_PLAIN)
    Having(reason).contains("every id is another repo's")
    Having(reason).contains("github, luthen-observability")


def test_a_document_that_is_not_a_flat_list_of_strings_stays_unknown(tmp_path: Path) -> None:
    """A dict, a list holding a number and a non-JSON file are None: the requirement stands."""
    for body in ({"a": 1}, ["r:R1", 7]):
        root = _root(tmp_path / str(len(str(body))), body)
        That(ratchet_pace.entries_in(root, _BASELINE, "r")).is_same(None)
        got = ratchet_pace.owed([_row(_BASELINE, _THREE)], "r", root)
        That([(o.required, o.entries) for o in got]).equals([(_THREE, None)])
    broken = _root(tmp_path / "broken", [])
    (broken / _BASELINE).write_text("[not json", encoding="utf-8")
    That(ratchet_pace.entries_in(broken, _BASELINE, "r")).is_same(None)
    That(ratchet_pace.entries_in(broken, _BASELINE)).is_same(None)
