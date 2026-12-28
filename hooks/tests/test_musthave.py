# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for the must-have fixes list and the `mikemol-repin --must-have` verb (W1137).

⚑ THE CONTROLS: a short sha, no dists, a two-line reason, a repeated sha and a sha git cannot find
are each refused; a dry run writes nothing and `--write` writes once; adding the same fix again
changes nothing; and the check names every entry git cannot resolve.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, cast

from mikemol.expect import Having, That, holds, instance, needed

from mikemol.hooks import musthave, musthave_cli, repin_cli

if TYPE_CHECKING:
    from collections.abc import Sequence

    import pytest

_A = "a" * 40
_B = "b" * 40
_C = "c" * 40
_REFUSED = 2


def _runner(missing: frozenset[str] = frozenset()) -> musthave.Runner:
    def run(argv: Sequence[str], _repo: Path) -> tuple[int, str]:
        sha = argv[-1].removesuffix("^{commit}")
        return (1, "unknown") if sha in missing else (0, "")

    return run


def _file(root: Path) -> Path:
    return root / musthave.FILE


def _read(root: Path) -> list[dict[str, object]]:
    return cast("list[dict[str, object]]", json.loads(_file(root).read_text(encoding="utf-8")))


def _verb(root: Path, *words: str, missing: frozenset[str] = frozenset()) -> int:
    valued: dict[str, list[str]] = {}
    flags: set[str] = set()
    rest = list(words)
    while rest:
        name = rest.pop(0)
        if name in {"--write", "--check-must-have"}:
            flags.add(name)
        else:
            valued.setdefault(name, []).append(rest.pop(0))
    return musthave_cli.run(root, valued, frozenset(flags), _runner(missing))


def test_a_sound_entry_has_no_shape_problem_and_each_defect_is_named() -> None:
    """A short sha, empty dists, a two-line reason, a bad requires and a repeated sha each fail."""
    good: dict[str, object] = {
        "sha": _A,
        "dists": ["hooks"],
        "reason": "one line",
        "requires": [_B],
    }
    That(musthave.shape_problems([good])).equals([])
    bad: list[dict[str, object]] = [
        {"sha": "abc", "dists": ["hooks"], "reason": "r", "requires": []},
        {"sha": _B, "dists": [], "reason": "r", "requires": []},
        {"sha": _C, "dists": ["hooks"], "reason": "two\nlines", "requires": ["short"]},
        good,
        good,
    ]
    said = "\n".join(musthave.shape_problems(bad))
    Having(said).contains("entry 0: sha must be a full")
    Having(said).contains("dists must be a non-empty list")
    Having(said).contains("reason must be one non-empty line")
    Having(said).contains("requires must be a list of full")
    Having(said).contains("sha appears twice")


def test_adding_is_idempotent_on_sha_and_merges_dists_and_requires() -> None:
    """added, then unchanged on a rerun, then updated when a dist or the reason differs."""
    first, status = musthave.add([], _A, ["hooks"], "why", [])
    That(status).equals("added")
    again, status = musthave.add(first, _A, ["hooks"], "why", [])
    That((status, again)).equals(("unchanged", first))
    more, status = musthave.add(again, _A, ["fence"], "why", [_B])
    That(status).equals("updated")
    That((more[0]["dists"], more[0]["requires"])).equals((["fence", "hooks"], [_B]))
    reworded, status = musthave.add(more, _A, ["fence"], "better why", [])
    That((status, reworded[0]["reason"])).equals(("updated", "better why"))


def test_a_missing_file_is_empty_a_bad_one_is_a_reason_and_save_is_stable(tmp_path: Path) -> None:
    """Absent loads as no entries; a non-list is refused with its path; save orders by sha."""
    path = tmp_path / "must_have.json"
    That(musthave.load(path)).equals([])
    path.write_text("{}", encoding="utf-8")
    Having(str(musthave.load(path))).contains("not a JSON list")
    path.write_text("[", encoding="utf-8")
    Having(str(musthave.load(path))).contains("cannot read")
    entries, _ = musthave.add([], _B, ["x"], "r", [])
    entries, _ = musthave.add(entries, _A, ["x"], "r", [])
    musthave.save(path, entries)
    loaded = musthave.load(path)
    rows: list[musthave.Entry] = instance(loaded, list)
    That([instance(e["sha"], str) for e in rows]).equals([_A, _B])
    holds(not path.with_name(path.name + ".tmp").exists())


def test_the_history_check_names_every_sha_and_required_sha_git_cannot_find() -> None:
    """One entry's own sha and its requires are both looked up; only the unknown ones are named."""
    entries, _ = musthave.add([], _A, ["hooks"], "r", [_B, _C])
    found = musthave.history_problems(entries, Path("/x"), _runner(frozenset({_A, _C})))
    That(len(found)).equals(_REFUSED)
    needed(any(_A in line for line in found))
    needed(any(f"requires {_C[:12]}" in line for line in found))
    That(musthave.history_problems(entries, Path("/x"), _runner())).equals([])


def test_a_dry_run_writes_nothing_and_write_writes_once(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """WOULD ADDED without --write and no file; ADDED with it; the rerun says UNCHANGED."""
    words = ["--must-have", _A, "--dists", "hooks", "--reason", "why", "--requires", _B]
    That(_verb(tmp_path, *words)).equals(0)
    Having(capsys.readouterr().out).contains("WOULD ADDED aaaaaaaaaaaa")
    holds(not _file(tmp_path).exists())
    That(_verb(tmp_path, *words, "--write")).equals(0)
    Having(capsys.readouterr().out).contains("ADDED aaaaaaaaaaaa")
    That(_read(tmp_path)[0]["requires"]).equals([_B])
    That(_verb(tmp_path, *words, "--write")).equals(0)
    Having(capsys.readouterr().out).contains("UNCHANGED")


def test_a_refused_entry_exits_two_and_leaves_the_file_alone(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A short sha, no dists, and a sha git cannot find are each refused; nothing is written."""
    short = ["--must-have", "abc", "--dists", "hooks", "--reason", "r", "--write"]
    That(_verb(tmp_path, *short)).equals(_REFUSED)
    That(_verb(tmp_path, "--must-have", _A, "--reason", "r", "--write")).equals(_REFUSED)
    words = ["--must-have", _A, "--dists", "hooks", "--reason", "r", "--write"]
    That(_verb(tmp_path, *words, missing=frozenset({_A}))).equals(_REFUSED)
    holds(not _file(tmp_path).exists())
    Having(capsys.readouterr().err).contains("is not a commit in this history")


def test_the_check_exits_one_naming_a_problem_and_zero_when_sound(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A file whose sha git cannot find fails the check; the same file with it present passes."""
    That(_verb(tmp_path, "--must-have", _A, "--dists", "hooks", "--reason", "r", "--write")).equals(
        0
    )
    capsys.readouterr()
    That(_verb(tmp_path, "--check-must-have")).equals(0)
    Having(capsys.readouterr().out).contains("1 fix(es), 0 problem(s)")
    That(_verb(tmp_path, "--check-must-have", missing=frozenset({_A}))).equals(1)
    Having(capsys.readouterr().out).contains("PROBLEM aaaaaaaaaaaa")


def test_repin_main_routes_the_must_have_modes_to_the_verb(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The shell hands `--must-have` and `--check-must-have` over with the --mtools directory."""
    seen: list[str] = []

    def runner(argv: Sequence[str], _repo: Path) -> tuple[int, str]:
        seen.append(argv[-1])
        return 0, ""

    words = ["--must-have", _A, "--dists", "hooks", "--reason", "r", "--mtools", str(tmp_path)]
    That(repin_cli.main([*words, "--write"], runner)).equals(0)
    That(_read(tmp_path)[0]["sha"]).equals(_A)
    That(seen).equals([f"{_A}^{{commit}}"])
    That(repin_cli.main(["--check-must-have", "--mtools", str(tmp_path)], runner)).equals(0)
    Having(capsys.readouterr().out).contains("1 fix(es), 0 problem(s)")
