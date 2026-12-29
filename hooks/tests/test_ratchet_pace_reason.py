# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""A behind repository's stack must lower a ratchet it owes, or be queue state alone (W1920).

⚑ THE CONTROLS ARE THE WAYS A REFUSAL CAN TRAP A TURN: a stack that touches an owed ratchet is the
paydown, a stack of queue files is admitted, a stale or absent pace file refuses nothing, and a
requirement nobody can pay (more than the file holds) is never owed. The refusal itself names the
ratchet, what was required and observed, and the open cards that pay it down.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from mikemol.expect import Having, That, present

from mikemol.hooks import ratchet_pace

if TYPE_CHECKING:
    from pathlib import Path

_NOW = datetime(2026, 10, 26, 14, 0, tzinfo=UTC)
_FRESH = "2026-10-26T13:00:00Z"
_RATCHET = "corpus/exit-baseline.txt"


def _repo(tmp_path: Path, as_of: str = _FRESH, required: int = 1) -> tuple[Path, Path]:
    """Build a repository `r` with one owed ratchet of two entries and its pace file.

    Returns:
        the repository root and the pace file.

    """
    root = tmp_path / "r"
    (root / ".claude").mkdir(parents=True)
    (root / "corpus").mkdir()
    (root / _RATCHET).write_text("a 1\nb 2\n", encoding="utf-8")
    card = {
        "symbol": "W9",
        "status": "ready",
        "touches": [f"file:{_RATCHET}!w", "velocity"],
    }
    queue = {"waypoints": [card, {**card, "symbol": "W8", "status": "done"}]}
    (root / ".claude" / "paths-forward.json").write_text(json.dumps(queue), encoding="utf-8")
    row = {
        "repo": "r",
        "ratchet": _RATCHET,
        "state": "behind",
        "observed": "0",
        "required": str(required),
    }
    head = f'{{"as_of": "{as_of}", "window": "10"}}'
    pace = tmp_path / "pace.json"
    pace.write_text(f"{head}\n{json.dumps(row)}\n", encoding="utf-8")
    return root, pace


def test_a_stack_that_lowers_nothing_is_refused_naming_the_ratchet_and_the_cards(
    tmp_path: Path,
) -> None:
    """The reason names the owed ratchet, required against observed, and the open paydown card."""
    root, pace = _repo(tmp_path)
    reason = ratchet_pace.stack_reason(root, ["hooks/x.py"], _NOW, pace)
    reason = present(reason)
    Having(reason).contains(_RATCHET)
    Having(reason).contains("required fall 1, observed 0")
    Having(reason).contains("W9")
    Having(reason).lacks("W8")


def test_a_stack_touching_the_ratchet_or_holding_queue_files_alone_is_admitted(
    tmp_path: Path,
) -> None:
    """The paydown itself, a directory holding it, and a queue-state stack all wait."""
    root, pace = _repo(tmp_path)
    queue = [".claude/paths-forward.json", ".claude/paths-forward.ledger"]
    That(ratchet_pace.stack_reason(root, [_RATCHET, "hooks/x.py"], _NOW, pace)).is_same(None)
    That(ratchet_pace.stack_reason(root, ["corpus"], _NOW, pace)).is_same(None)
    That(ratchet_pace.stack_reason(root, queue, _NOW, pace)).is_same(None)


def test_a_file_of_the_ratchets_per_module_directory_is_the_paydown_and_a_lookalike_is_not(
    tmp_path: Path,
) -> None:
    """W2192: `exit-baseline.d/<module>.json` counts for `exit-baseline.txt`; a stranger no."""
    root, pace = _repo(tmp_path)
    That(ratchet_pace.split_dir(_RATCHET)).equals("corpus/exit-baseline.d/")
    That(ratchet_pace.split_dir("mypy-baseline.json")).equals("mypy-baseline.d/")
    That(ratchet_pace.split_dir("noext")).equals("noext.d/")
    mine = ["corpus/exit-baseline.d/m.json", "hooks/x.py"]
    That(ratchet_pace.stack_reason(root, mine, _NOW, pace)).is_same(None)
    for other in ("corpus/other.d/m.json", "corpus/exit-baseline.dx/m.json", "exit-baseline.d/m"):
        present(ratchet_pace.stack_reason(root, [other], _NOW, pace))


def test_an_unread_pace_holds_the_stack_and_names_the_file_and_the_reason(tmp_path: Path) -> None:
    """W4911: an absent or stale pace is an unknown, so the stack is held and says what it read."""
    root, pace = _repo(tmp_path)
    absent = tmp_path / "absent.json"
    gone = present(ratchet_pace.stack_reason(root, ["x.py"], _NOW, absent))
    That(gone).equals(
        f"{root.name}: the paydown pace was not read, so this stack is held, not cleared "
        f"(no readable pace file: {absent})"
    )
    stale = (_NOW - timedelta(hours=4)).strftime("%Y-%m-%dT%H:%M:%SZ")
    _, old = _repo(tmp_path / "s", stale)
    old_reason = present(ratchet_pace.stack_reason(root, ["x.py"], _NOW, old))
    Having(old_reason).contains("the pace file is stale, published 2026-10-26T10:00:00+00:00")
    Having(old_reason).contains(str(old))
    present(ratchet_pace.stack_reason(root, ["x.py"], _NOW, pace))


def test_a_queue_state_stack_passes_over_an_unread_pace(tmp_path: Path) -> None:
    """The one exception: a stack of queue files alone may be the commit that repairs the read."""
    root, _ = _repo(tmp_path)
    queue = [".claude/paths-forward.json", ".claude/paths-forward.ledger"]
    That(ratchet_pace.stack_reason(root, queue, _NOW, tmp_path / "absent.json")).is_same(None)


def test_a_queue_is_read_only_once_the_repository_owes_something(tmp_path: Path) -> None:
    """A repository with nothing behind and no queue file is not held; once behind, it is."""
    root, pace = _repo(tmp_path)
    queue = root / ".claude" / "paths-forward.json"
    queue.unlink()
    held = present(ratchet_pace.stack_reason(root, ["x.py"], _NOW, pace))
    That(held).equals(
        f"{root.name}: the paydown pace was not read, so this stack is held, not cleared "
        f"(the queue could not be read: {queue})"
    )
    head = pace.read_text(encoding="utf-8").splitlines()[0]
    pace.write_text(head + "\n", encoding="utf-8")
    That(ratchet_pace.stack_reason(root, ["x.py"], _NOW, pace)).is_same(None)


def test_no_payable_debt_refuses_nothing(tmp_path: Path) -> None:
    """A fresh pace whose requirement exceeds the entries the file holds asks for nothing."""
    root, _ = _repo(tmp_path)
    _, unpayable = _repo(tmp_path / "u", required=9)
    That(ratchet_pace.stack_reason(root, ["x.py"], _NOW, unpayable)).is_same(None)


def test_a_glob_row_is_named_unmatchable_and_a_pace_of_only_a_glob_refuses_nothing(
    tmp_path: Path,
) -> None:
    """W2244: the refusal names the real ratchet and notes the glob as UNMATCHABLE, not owed."""
    root, pace = _repo(tmp_path)
    glob_row = {
        "repo": "r",
        "ratchet": "*.py",
        "state": "behind",
        "observed": "0",
        "required": "1",
    }
    pace.write_text(
        pace.read_text(encoding="utf-8") + json.dumps(glob_row) + "\n", encoding="utf-8"
    )
    reason = ratchet_pace.stack_reason(root, ["hooks/x.py"], _NOW, pace)
    reason = present(reason)
    Having(reason).contains("required fall 1, observed 0; paydown cards: W9")
    Having(reason).lacks("*.py: required fall")
    Having(reason).contains("(UNMATCHABLE, not owed: *.py)")
    only = pace.read_text(encoding="utf-8").splitlines()
    pace.write_text("\n".join([only[0], json.dumps(glob_row)]) + "\n", encoding="utf-8")
    That(ratchet_pace.stack_reason(root, ["hooks/x.py"], _NOW, pace)).is_same(None)
