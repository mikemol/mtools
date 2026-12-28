# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""A submitted stack meets the import, build-file and grid refusals, then the round retro."""

import json
from pathlib import Path

import pytest
from mikemol.expect import That

from mikemol.hooks import commit_kata
from mikemol.hooks.stackfreeze import SNAP_ENV

_ROOT = Path("/repo")
_STACK = Path("/repo/stack.json")
_ENV = {SNAP_ENV: "snap"}


def _says(text: str | None) -> object:
    def refusal(*_args: object) -> str | None:
        return text

    return refusal


def _set(
    monkeypatch: pytest.MonkeyPatch,
    imports: str | None,
    build: str | None,
    grid: str | None,
) -> None:
    monkeypatch.setattr(commit_kata, "freeze_refusal", _says(None))
    monkeypatch.setattr(commit_kata, "dropped_refusal", _says(None))
    monkeypatch.setattr(commit_kata, "_stack_refusal", _says(imports))
    monkeypatch.setattr(commit_kata, "stack_build_refusal", _says(build))
    monkeypatch.setattr(commit_kata, "_shard_refusal", _says(grid))
    monkeypatch.setattr(commit_kata, "_round_retro", _says(None))


def test_a_path_the_freeze_would_drop_is_asked_first_and_over_the_freeze_tree(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """W3485: the dropped path is judged where files are frozen from, before the other refusals."""
    seen: list[Path] = []

    def dropped(tree: Path, *_rest: object) -> str | None:
        seen.append(tree)
        return "W1: a would be left out"

    _set(monkeypatch, "imports", "build", "grid")
    monkeypatch.setattr(commit_kata, "dropped_refusal", dropped)
    frozen = Path("/scratch/tree")
    said = commit_kata.submit_problem(_ROOT, _STACK, _ENV, frozen)
    assert said == "W1: a would be left out"
    assert seen == [frozen]


def test_a_path_two_entries_name_is_asked_before_every_other_refusal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """W4145: the freeze judgement is asked first, over the freeze tree and the stack file."""
    asked: list[tuple[Path, Path]] = []

    def freezing(tree: Path, stack: Path, *_rest: object) -> str | None:
        asked.append((tree, stack))
        return "W2: b.py is already named by W1"

    _set(monkeypatch, "imports", "build", "grid")
    monkeypatch.setattr(commit_kata, "dropped_refusal", _says("W1: a would be left out"))
    monkeypatch.setattr(commit_kata, "freeze_refusal", freezing)
    said = commit_kata.submit_problem(_ROOT, _STACK, _ENV, _ROOT)
    assert said == "W2: b.py is already named by W1"
    assert asked == [(_ROOT, _STACK)]


def test_a_stack_nothing_refuses_may_wait(monkeypatch: pytest.MonkeyPatch) -> None:
    """The control: all three refusals have nothing to say."""
    _set(monkeypatch, None, None, None)
    assert commit_kata.submit_problem(_ROOT, _STACK, _ENV, _ROOT) is None


def test_the_slow_grid_refusal_is_asked_last_and_speaks_when_the_others_do_not(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With imports and build files in order, the grid's finding is the stack's problem."""
    _set(monkeypatch, None, None, "hooks grid is past half")
    assert commit_kata.submit_problem(_ROOT, _STACK, _ENV, _ROOT) == "hooks grid is past half"


def test_an_earlier_refusal_wins_over_a_later_one(monkeypatch: pytest.MonkeyPatch) -> None:
    """The import problem is reported before the build file's, and both before the grid's."""
    _set(monkeypatch, "imports", "build", "grid")
    assert commit_kata.submit_problem(_ROOT, _STACK, _ENV, _ROOT) == "imports"
    _set(monkeypatch, None, "build", "grid")
    assert commit_kata.submit_problem(_ROOT, _STACK, _ENV, _ROOT) == "build"


def test_an_entry_that_changes_nothing_is_the_stacks_problem_after_the_imports(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """W2346: an empty entry is refused; the import finding still comes first."""
    _set(monkeypatch, None, None, None)
    monkeypatch.setattr(commit_kata, "_empty_refusal", _says("entry 1 changes nothing"))
    assert commit_kata.submit_problem(_ROOT, _STACK, _ENV, _ROOT) == "entry 1 changes nothing"
    _set(monkeypatch, "imports", None, None)
    assert commit_kata.submit_problem(_ROOT, _STACK, _ENV, _ROOT) == "imports"


def test_an_off_round_stack_is_not_refused_by_the_round_and_its_retro_is_filed_once_it_may_wait(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """W3314: the round files its retro for a stack nothing else refuses, and blocks none."""
    asked: list[tuple[Path, frozenset[str]]] = []

    def retro(root: Path, cards: frozenset[str]) -> None:
        asked.append((root, cards))

    _set(monkeypatch, None, None, "grid")
    monkeypatch.setattr(commit_kata, "_round_retro", retro)
    assert commit_kata.submit_problem(_ROOT, _STACK, _ENV, _ROOT) == "grid"
    assert not asked
    monkeypatch.setattr(commit_kata, "_shard_refusal", _says(None))
    assert commit_kata.submit_problem(_ROOT, _STACK, _ENV, _ROOT) is None
    assert asked == [(_ROOT, frozenset())]


def test_a_stack_whose_retro_card_was_not_filed_is_refused_with_the_cause(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """W4868: an admission that owes a retro and cannot file it is refused, not printed past."""
    _set(monkeypatch, None, None, None)
    monkeypatch.setattr(commit_kata, "_round_retro", _says("retro card NOT filed: no writer"))
    That(commit_kata.submit_problem(_ROOT, _STACK, _ENV, _ROOT)).equals(
        "retro card NOT filed: no writer"
    )


def test_the_paydown_pace_is_asked_after_the_grid_and_before_the_test_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """W1920: a behind repository's stack that lowers nothing is refused before bazel runs."""
    _set(monkeypatch, None, None, None)
    monkeypatch.setattr(commit_kata, "_pace_refusal", _says("behind its ratchet paydown"))
    monkeypatch.setattr(commit_kata, "_test_refusal", _says("tests fail"))
    assert commit_kata.submit_problem(_ROOT, _STACK, _ENV, _ROOT) == "behind its ratchet paydown"
    _set(monkeypatch, None, None, "grid")
    assert commit_kata.submit_problem(_ROOT, _STACK, _ENV, _ROOT) == "grid"


def test_a_stacks_own_failing_test_is_asked_after_the_cheap_refusals(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """W2055: the sandbox test run is last, because it runs bazel; an earlier finding wins."""
    _set(monkeypatch, None, None, None)
    monkeypatch.setattr(commit_kata, "_test_refusal", _says("//hooks:test_x fails"))
    assert commit_kata.submit_problem(_ROOT, _STACK, _ENV, _ROOT) == "//hooks:test_x fails"
    _set(monkeypatch, None, None, "grid")
    assert commit_kata.submit_problem(_ROOT, _STACK, _ENV, _ROOT) == "grid"


def test_the_stacks_own_tests_run_over_the_freeze_tree_not_the_live_checkout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """W2800, the failing case of b102: a stack that adds a test file carries it in the freeze tree.

    The sandbox test run is handed the tree the files are frozen from, so a target only that tree
    declares is found; with no freeze tree it keeps the repository root.
    """
    seen: list[Path] = []

    def record(tree: Path, *_rest: object) -> str | None:
        seen.append(tree)
        return None

    _set(monkeypatch, None, None, None)
    monkeypatch.setattr(commit_kata, "_test_refusal", record)
    frozen = Path("/scratch/tree")
    assert commit_kata.submit_problem(_ROOT, _STACK, _ENV, frozen) is None
    assert commit_kata.submit_problem(_ROOT, _STACK, _ENV, _ROOT) is None
    assert seen == [frozen, _ROOT]


def test_a_failing_test_in_the_freeze_tree_still_refuses_the_stack(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The control: judging the frozen tree is not admitting it; its failure refuses."""
    frozen = Path("/scratch/tree")

    def judge(tree: Path, *_rest: object) -> str | None:
        return "//hooks:test_new fails" if tree == frozen else None

    _set(monkeypatch, None, None, None)
    monkeypatch.setattr(commit_kata, "_test_refusal", judge)
    assert commit_kata.submit_problem(_ROOT, _STACK, _ENV, frozen) == "//hooks:test_new fails"


def test_a_file_shared_with_a_stack_ahead_is_refused_after_the_build_files_before_the_grid(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """W2078: the unbuilt shared paths are named, with the way out; earlier findings still win."""
    seen: list[str] = []

    def unbuilt(snap: str) -> list[str]:
        seen.append(snap)
        return ["hooks/warrants.bib"]

    _set(monkeypatch, None, None, "grid")
    monkeypatch.setattr(commit_kata, "_unbuilt_on", unbuilt)
    said = commit_kata.submit_problem(_ROOT, _STACK, _ENV, _ROOT)
    assert said is not None
    assert "hooks/warrants.bib" in said
    assert "--freeze-from" in said
    assert seen == ["snap"]
    _set(monkeypatch, None, "build", "grid")
    assert commit_kata.submit_problem(_ROOT, _STACK, _ENV, _ROOT) == "build"


def test_a_stack_sharing_nothing_with_a_stack_ahead_goes_on_to_the_grid(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """W2078: no unbuilt path is no refusal, so the next refusal speaks."""

    def nothing(snap: str) -> list[str]:
        return [snap][:0]

    _set(monkeypatch, None, None, "grid")
    monkeypatch.setattr(commit_kata, "_unbuilt_on", nothing)
    assert commit_kata.submit_problem(_ROOT, _STACK, _ENV, _ROOT) == "grid"


def test_the_round_retro_is_handed_the_waypoints_the_stack_carries(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W2322: the submit judges the stack's own cards; an unreadable file names none."""
    entries = [
        {"waypoint": "W1", "subject": "one", "paths": ["a"]},
        {"waypoint": "W2", "subject": "two", "paths": ["b"]},
    ]
    stack = tmp_path / "stack.json"
    stack.write_text(json.dumps(entries), encoding="utf-8")
    assert commit_kata.stack_cards(stack) == frozenset({"W1", "W2"})
    stack.write_text("not json", encoding="utf-8")
    assert commit_kata.stack_cards(stack) == frozenset()
    asked: list[frozenset[str]] = []

    def retro(_root: Path, cards: frozenset[str]) -> None:
        asked.append(cards)

    _set(monkeypatch, None, None, None)
    monkeypatch.setattr(commit_kata, "_round_retro", retro)
    stack.write_text(json.dumps(entries), encoding="utf-8")
    assert commit_kata.submit_problem(_ROOT, stack, _ENV, _ROOT) is None
    assert asked == [frozenset({"W1", "W2"})]
