# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""A touch is not a paydown: the pace guard reads the counted value over HEAD and the stack (W3654).

⚑ THE CONTROLS: a ratchet file rewritten to the same count (the atomicwrite 1-to-1 and importdag
3-to-3 landings) is refused; one that really lowers its count is admitted; a file git cannot read
and a ratchet new at HEAD are never a fall; a file the stack does not freeze keeps its touch.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from mikemol.expect import Having, That, holds, needed, present

from mikemol.hooks import ratchet_pace, runproc, stacksnap
from mikemol.hooks.stackrun import Item

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

_MODE = "100644"
_TXT = "corpus/exit-baseline.txt"
_TOML = "corpus/pyproject.toml"
_HEAD_TXT = "a 1\nb 2\nc 3\n"
_HEAD_TOML = (
    '[tool.ruff.lint]\nignore = ["D203", "D213"]\n\n'
    "[tool.ruff.lint.per-file-ignores]\n"
    '"tests/*" = ["S101"]\n"src/x.py" = ["T201", "S603"]\n'
)


def _git(root: Path, *args: str, text: str | None = None) -> str:
    done = runproc.run(["git", "-C", str(root), *args], stdin_text=text)
    That(done.returncode).equals(0, done.stderr)
    return done.stdout.strip()


def _repo(tmp_path: Path) -> Path:
    """Build a git repository `r` whose one commit holds a counted txt and a pyproject.

    Returns:
        the repository root.

    """
    root = tmp_path / "r"
    (root / "corpus").mkdir(parents=True)
    (root / _TXT).write_text(_HEAD_TXT, encoding="utf-8")
    (root / _TOML).write_text(_HEAD_TOML, encoding="utf-8")
    _git(root, "init", "-q")
    _git(root, "add", ".")
    _git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "head")
    return root


def _frozen(root: Path, path: str, body: str) -> list[stacksnap.Frozen]:
    blob = _git(root, "hash-object", "-w", "--stdin", text=body) if body else ""
    return [stacksnap.Frozen(path, _MODE, blob)]


def _falls(root: Path, files: Sequence[stacksnap.Frozen], ratchet: str) -> bool:
    """Ask `falls` for a stack whose paths are exactly the files it freezes.

    Returns:
        whether the ratchet's counted value falls.

    """
    return ratchet_pace.falls(root, files, ratchet, [file.path for file in files])


def test_a_text_baseline_falls_only_when_its_lines_do(tmp_path: Path) -> None:
    """3 lines to 2 falls; 3 to 3 and 3 to 4 do not; a comment line is not an entry."""
    root = _repo(tmp_path)
    needed(_falls(root, _frozen(root, _TXT, "a 1\nb 2\n"), _TXT))
    holds(not _falls(root, _frozen(root, _TXT, "a 1\nb 2\nd 4\n"), _TXT))
    holds(not _falls(root, _frozen(root, _TXT, "a 1\nb 2\nc 3\nd 4\n"), _TXT))
    holds(not _falls(root, _frozen(root, _TXT, "# why\na 1\nb 2\nc 3\n"), _TXT))
    needed(_falls(root, _frozen(root, _TXT, "# only\na 1\nb 2\n"), _TXT))


def test_a_deleted_baseline_falls_to_zero(tmp_path: Path) -> None:
    """A frozen deletion has no blob: its count is 0, below HEAD's 3."""
    root = _repo(tmp_path)
    needed(_falls(root, _frozen(root, _TXT, ""), _TXT))


def test_a_pyproject_falls_only_by_its_per_file_rules(tmp_path: Path) -> None:
    """Dropping a global ignore leaves the count at 3 (no fall); dropping a per-file rule falls."""
    root = _repo(tmp_path)
    global_only = _HEAD_TOML.replace('ignore = ["D203", "D213"]', 'ignore = ["D203"]')
    holds(not _falls(root, _frozen(root, _TOML, global_only), _TOML))
    holds(not _falls(root, _frozen(root, _TOML, _HEAD_TOML), _TOML))
    one_rule = _HEAD_TOML.replace('["T201", "S603"]', '["T201"]')
    needed(_falls(root, _frozen(root, _TOML, one_rule), _TOML))
    no_table = '[tool.ruff.lint]\nignore = ["D203"]\n'
    needed(_falls(root, _frozen(root, _TOML, no_table), _TOML))


def test_a_pyproject_that_does_not_parse_is_no_fall(tmp_path: Path) -> None:
    """An unreadable after-text cannot be counted, so it cannot be a fall."""
    root = _repo(tmp_path)
    holds(not _falls(root, _frozen(root, _TOML, "[tool.ruff\n"), _TOML))


def test_the_last_frozen_blob_of_a_path_is_the_one_counted(tmp_path: Path) -> None:
    """The landing keeps the LAST file for a path: an earlier fall hidden by a later 3 is none."""
    root = _repo(tmp_path)
    files = _frozen(root, _TXT, "a 1\n") + _frozen(root, _TXT, _HEAD_TXT)
    holds(not _falls(root, files, _TXT))
    needed(_falls(root, list(reversed(files)), _TXT))


def test_a_ratchet_the_head_cannot_read_or_that_is_new_is_never_a_fall(tmp_path: Path) -> None:
    """A birth is judged by its row; a HEAD git cannot read is no evidence of a fall."""
    root = _repo(tmp_path)
    new = "corpus/new-baseline.txt"
    holds(not _falls(root, _frozen(root, new, "a 1\n"), new))
    holds(not _falls(tmp_path / "no-repo", _frozen(root, _TXT, "a 1\n"), _TXT))


def test_a_ratchet_the_stack_does_not_freeze_or_nobody_counts_keeps_its_touch(
    tmp_path: Path,
) -> None:
    """A directory touch has no blob to count; a kind with no count keeps the touch it had."""
    root = _repo(tmp_path)
    needed(_falls(root, [], _TXT))
    needed(_falls(root, _frozen(root, _TXT, "a 1\n"), "corpus/other-baseline.txt"))
    That(ratchet_pace.counted("corpus/x.cfg", "[]")).is_same(None)
    odd = "corpus/odd.cfg"
    (root / odd).write_text("[1]", encoding="utf-8")
    _git(root, "add", odd)
    _git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "odd")
    needed(_falls(root, _frozen(root, odd, "[1, 2]"), odd))


def _pace(tmp_path: Path, ratchet: str) -> Path:
    stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    row = {"repo": "r", "ratchet": ratchet, "state": "behind", "observed": "0", "required": "1"}
    pace = tmp_path / "pace.json"
    head = f'{{"as_of": "{stamp}", "window": "10"}}'
    pace.write_text(f"{head}\n{json.dumps(row)}\n", encoding="utf-8")
    return pace


def test_stack_reason_admits_a_touch_only_when_the_count_falls(tmp_path: Path) -> None:
    """A touching stack whose `falling` says no is refused; yes admits; none keeps the touch."""
    root = _repo(tmp_path)
    (root / ".claude").mkdir()
    (root / ".claude" / "paths-forward.json").write_text('{"waypoints": []}', encoding="utf-8")
    pace = _pace(tmp_path, _TXT)
    now = datetime.now(UTC)
    paths = ["hooks/x.py", _TXT]
    That(ratchet_pace.stack_reason(root, paths, now, pace)).is_same(None)
    yes = ratchet_pace.Clearance(falling=lambda _r: True)
    no = ratchet_pace.Clearance(falling=lambda _r: False)
    That(ratchet_pace.stack_reason(root, paths, now, pace, yes)).is_same(None)
    reason = ratchet_pace.stack_reason(root, paths, now, pace, no)
    reason = present(reason)
    Having(reason).contains(_TXT)


def test_the_landing_refuses_a_touch_that_lowers_nothing_and_admits_a_fall(tmp_path: Path) -> None:
    """W3654 on the landing path: the frozen blob's count against HEAD's decides."""
    root = _repo(tmp_path)
    (root / ".claude").mkdir()
    (root / ".claude" / "paths-forward.json").write_text('{"waypoints": []}', encoding="utf-8")
    pace = _pace(tmp_path, _TXT)
    env = {ratchet_pace.ENV: str(pace)}

    def land(body: str) -> list[Item]:
        files = _frozen(root, _TXT, body)
        return [Item("W1", "s", "", (_TXT,), tuple(files))]

    present(ratchet_pace.landing_refusal(root, land("a 1\nb 2\nc 3\n"), env, []))
    That(ratchet_pace.landing_refusal(root, land("a 1\nb 2\n"), env, [])).is_same(None)
    needed(ratchet_pace.needs_admission(root, land("a 1\nb 2\nc 3\n"), env))
    holds(not ratchet_pace.needs_admission(root, land("a 1\n"), env))


def test_a_dict_ratchet_counts_its_entries_not_its_documentation_key_or_a_rows_fields() -> None:
    """W4930: luthen's empty baselines read 0 (held 0 is not owed), rows and rules by length."""
    note = ["n1", "n2", "n3"]
    row: dict[str, int] = {"a": 1, "b": 2, "c": 3, "d": 4, "e": 5, "f": 6}
    shapes: dict[str, tuple[dict[str, object], int]] = {
        "exposition_baseline.json": ({"_": note, "admitted": []}, 0),
        "metric_freshness_baseline.json": ({"_": "one note", "admitted_without": []}, 0),
        "vlogs_replayed_baseline.json": ({"_": note, "rules": {"r1": 1, "r2": 1, "r3": 1}}, 3),
        "known_holes.json": ({"_": "note", "holes": [row]}, 1),
        "inline_debt.json": ({"_": note, "inline_debt": [row] * 6}, 6),
    }
    for name, (body, entries) in shapes.items():
        That(ratchet_pace.counted(name, json.dumps(body))).equals(entries, name)
        longer = {**body, "_": [*note, "n4", "n5"]}
        That(ratchet_pace.counted(name, json.dumps(longer))).equals(entries, name)
    inner: dict[str, str] = {"_": "x", "b": "y"}
    doc: dict[str, object] = {"_": "note", "a": inner}
    nested = json.dumps(doc)
    That(ratchet_pace.counted("debt-ledger.json", nested)).equals(len(["x", "y"]))
    That(ratchet_pace.counted("x-baseline.json", '["_", "z"]')).equals(len(["_", "z"]))
    both: dict[str, object] = {"ids": ["a", ["b", "c"]], "rows": [row, row]}
    mixed = json.dumps(both)
    That(ratchet_pace.counted("rows-baseline.json", mixed)).equals(len(["a", "b", "c", 1, 2]))
