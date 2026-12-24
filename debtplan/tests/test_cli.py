# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The command line: plan prints JSON, mint syncs the queue, and every refusal is exit 2."""

from __future__ import annotations

import json
import sys
from typing import TYPE_CHECKING, cast

import pytest
from mikemol.expect import Having, That, holds, needed
from mikemol.pathsforward.model import strlist, text
from mikemol.pathsforward.store import load

from mikemol.debtplan.cli import EXIT_CANNOT, EXIT_OK, main
from mikemol.debtplan.queue import Queue

if TYPE_CHECKING:
    from pathlib import Path

THREE = 3


def _no_worktrees(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make the walk's git question answer none, so no repository is needed."""

    def fake(_root: Path) -> list[Path]:
        return []

    monkeypatch.setattr("mikemol.pathwalk.walk.other_worktrees", fake)


def _repo(root: Path, ledger: str, files: dict[str, str]) -> Path:
    """Plant `files` (path to source) and a ledger under `root`.

    Returns:
        The ledger's path.

    """
    for name, source in files.items():
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(source, encoding="utf-8")
    path = root / "ledger.json"
    path.write_text(ledger, encoding="utf-8")
    return path


def _chain(root: Path) -> Path:
    """Plant leaf, mid and top (each importing the one before) and their ledger.

    Returns:
        The ledger's path.

    """
    files = {
        "leaf.py": "x = 1\n",
        "mid.py": "from leaf import x\n",
        "top.py": "from mid import x\n",
    }
    return _repo(root, '{"leaf.py": 2, "mid.py": 1, "top.py": 3}', files)


def _args(root: Path, ledger: Path, *extra: str) -> list[str]:
    """Build the operands every command takes.

    Returns:
        `--root`, `--ledger` and whatever else.

    """
    return ["--root", str(root), "--ledger", str(ledger), *extra]


def test_plan_prints_the_rows_in_pay_down_order_as_json(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The leaf is first and ready; each later row waits on what it imports."""
    ledger = _chain(tmp_path)
    That(main(["plan", *_args(tmp_path, ledger, "--no-universe")])).equals(EXIT_OK)
    shown = cast("object", json.loads(capsys.readouterr().out))
    That(shown).equals(
        {
            "rows": [
                {
                    "file": "leaf.py",
                    "count": 2,
                    "ready": True,
                    "waits_on": [],
                    "waited_by": ["mid.py", "top.py"],
                    "unsettled": [],
                },
                {
                    "file": "mid.py",
                    "count": 1,
                    "ready": False,
                    "waits_on": ["leaf.py"],
                    "waited_by": ["top.py"],
                    "unsettled": [],
                },
                {
                    "file": "top.py",
                    "count": THREE,
                    "ready": False,
                    "waits_on": ["leaf.py", "mid.py"],
                    "waited_by": [],
                    "unsettled": [],
                },
            ],
            "ambiguous": {},
        }
    )


def test_a_plan_with_no_universe_prints_no_walk_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Nothing was walked, so nothing is reported skipped."""
    main(["plan", *_args(tmp_path, _chain(tmp_path), "--no-universe")])
    holds(not capsys.readouterr().err)


def test_the_universe_is_walked_by_default_and_what_it_skipped_is_printed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The walk reads the tree's files and says how many, and what it left out."""
    _no_worktrees(monkeypatch)
    ledger = _chain(tmp_path)
    That(main(["plan", *_args(tmp_path, ledger)])).equals(EXIT_OK)
    That(capsys.readouterr().err).equals(
        "mikemol-debtplan: universe 3 file(s); skipped 0 worktree(s), 0 virtualenv(s), "
        "0 symlink(s), 0 excluded director(ies)\n"
    )


def test_the_closure_runs_through_a_clean_module_unless_told_not_to(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A reaches the debt file only through a clean module: the universe finds the wait."""
    _no_worktrees(monkeypatch)
    files = {"a.py": "import clean\n", "clean.py": "import debt\n", "debt.py": "x = 1\n"}
    ledger = _repo(tmp_path, '{"a.py": 1, "debt.py": 1}', files)

    def ready_of(*extra: str) -> dict[str, object]:
        main(["plan", *_args(tmp_path, ledger, *extra)])
        shown = cast("dict[str, list[dict[str, object]]]", json.loads(capsys.readouterr().out))
        return {str(row["file"]): row["ready"] for row in shown["rows"]}

    That(ready_of()).equals({"debt.py": True, "a.py": False})
    That(ready_of("--no-universe")).equals({"a.py": True, "debt.py": True})


def test_a_named_directory_is_excluded_and_counted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """`--exclude` may repeat, and each pruned directory is counted in the walk line."""
    _no_worktrees(monkeypatch)
    files = {"a.py": "x = 1\n", "build/g.py": "y = 1\n", "dist/h.py": "z = 1\n"}
    ledger = _repo(tmp_path, '{"a.py": 1}', files)
    main(["plan", *_args(tmp_path, ledger, "--exclude", "build", "--exclude", "dist")])
    Having(capsys.readouterr().err).contains(
        "universe 1 file(s); skipped 0 worktree(s), 0 virtualenv(s), 0 symlink(s), 2 excl"
    )


def test_the_arguments_default_to_the_process_command_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """With no argv given, the command line of the process is read."""
    ledger = _chain(tmp_path)
    argv = ["mikemol-debtplan", "plan", *_args(tmp_path, ledger, "--no-universe")]
    monkeypatch.setattr(sys, "argv", argv)
    That(main()).equals(EXIT_OK)
    Having(capsys.readouterr().out).contains('"file": "leaf.py"')


def test_a_malformed_ledger_is_refused_with_exit_2_and_names_the_ledger(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The refusal goes to standard error, naming the ledger, and nothing is printed to stdout."""
    ledger = _repo(tmp_path, "[]", {})
    That(main(["plan", *_args(tmp_path, ledger, "--no-universe")])).equals(EXIT_CANNOT)
    shown = capsys.readouterr()
    holds(not shown.out)
    needed(shown.err.startswith(f"mikemol-debtplan: {ledger}: expected a JSON object"))


def test_a_missing_ledger_is_refused_with_exit_2(tmp_path: Path) -> None:
    """An unreadable ledger is a refusal and not an empty plan."""
    argv = ["plan", *_args(tmp_path, tmp_path / "absent.json", "--no-universe")]
    That(main(argv)).equals(EXIT_CANNOT)


def test_a_root_git_cannot_describe_is_refused_with_exit_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """With the universe on and no worktree answer, the refusal is reported and not guessed past."""
    ledger = _chain(tmp_path)
    That(main(["plan", *_args(tmp_path, ledger)])).equals(EXIT_CANNOT)
    Having(capsys.readouterr().err).contains("refused")


def test_mint_syncs_the_queue_and_says_what_changed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A first mint adds a card per file and reports the counts."""
    ledger = _chain(tmp_path)
    (tmp_path / ".claude").mkdir()
    queue = Queue(tmp_path / ".claude" / "paths-forward.json")
    That(queue.run("--init")[0]).equals(0)
    args = ["mint", *_args(tmp_path, ledger, "--no-universe", "--prefix", "t: ")]
    That(main(args)).equals(EXIT_OK)
    That(capsys.readouterr().out).equals("mikemol-debtplan: added 3, rewrote 3, retired 0\n")
    That(set(queue.cards("t: "))).equals({"leaf.py", "mid.py", "top.py"})


def test_the_default_prefix_names_the_repository_and_the_default_state_is_its_queue(
    tmp_path: Path,
) -> None:
    """Without --prefix the title says `<repo> debt: `, and the queue is ROOT/.claude's."""
    ledger = _chain(tmp_path)
    (tmp_path / ".claude").mkdir()
    queue = Queue(tmp_path / ".claude" / "paths-forward.json")
    queue.run("--init")
    That(main(["mint", *_args(tmp_path, ledger, "--no-universe")])).equals(EXIT_OK)
    That(set(queue.cards(f"{tmp_path.name} debt: "))).equals({"leaf.py", "mid.py", "top.py"})


def test_a_named_state_file_is_the_queue_that_is_synced(tmp_path: Path) -> None:
    """`--state` points the writer elsewhere than the default."""
    ledger = _chain(tmp_path)
    queue = Queue(tmp_path / "elsewhere.json")
    queue.run("--init")
    args = ["mint", *_args(tmp_path, ledger, "--no-universe", "--prefix", "t: ")]
    That(main([*args, "--state", str(queue.state)])).equals(EXIT_OK)
    That(len(queue.cards("t: "))).equals(THREE)


def test_mint_options_set_the_step_the_tags_and_the_vector(tmp_path: Path) -> None:
    """`--how`, `--touches` and `--vector` are what the cards carry."""
    ledger = _chain(tmp_path)
    queue = Queue(tmp_path / "pf.json")
    queue.run("--init")
    vector = "WV:1/R:T/E:Y/C:L/I:L/A:L/X:P/S:U/F:U/W:N"
    options = ["--how", "so it passes", "--touches", "typing", "mypy", "--vector", vector]
    args = ["mint", *_args(tmp_path, ledger, "--no-universe", "--prefix", "t: ", *options)]
    That(main([*args, "--state", str(queue.state)])).equals(EXIT_OK)
    record = next(r for r in load(queue.state).waypoints if text(r, "title").startswith("t: leaf"))
    Having(text(record, "next_bounded_step")).contains("so it passes")
    That(strlist(record, "touches")).equals(["typing", "mypy"])
    That(text(record, "vector")).equals(vector)


def test_mint_idiom_makes_one_card_for_the_whole_ledger_and_no_card_per_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Three ledger files make ONE idiom card and no file card; the summary says so (W1370)."""
    ledger = _chain(tmp_path)
    queue = Queue(tmp_path / "pf.json")
    queue.run("--init")
    options = ["--idiom", "mypy", "--how", "run the typed-args codemod", "--prefix", "t: "]
    args = ["mint-idiom", *_args(tmp_path, ledger, "--no-universe", *options)]
    That(main([*args, "--state", str(queue.state)])).equals(EXIT_OK)
    That(capsys.readouterr().out).equals(
        "mikemol-debtplan: idiom card added 1, rewrote 1, retired 0\n"
    )
    That(set(queue.cards("t idiom: "))).equals({"mypy"})
    holds(not queue.cards("t: "))


def _minted_fold_args(tmp_path: Path) -> tuple[Queue, list[str]]:
    # Three per-file cards minted from the chain ledger, and the operands that fold them.
    ledger = _chain(tmp_path)
    queue = Queue(tmp_path / "pf.json")
    queue.run("--init")
    mint = ["mint", *_args(tmp_path, ledger, "--no-universe", "--prefix", "t: ")]
    That(main([*mint, "--state", str(queue.state)])).equals(EXIT_OK)
    options = ["--idiom", "mypy", "--how", "run the typed-args codemod", "--prefix", "t: "]
    fold = ["fold", *_args(tmp_path, ledger, "--no-universe", *options)]
    return queue, [*fold, "--state", str(queue.state)]


def test_a_fold_dry_run_reports_the_set_difference_and_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Without --write the survey is printed, the cards all stay, and no idiom card appears."""
    queue, args = _minted_fold_args(tmp_path)
    capsys.readouterr()
    That(main(args)).equals(EXIT_OK)
    Having(capsys.readouterr().out).contains(
        "3 open per-file card(s); 0 with no ledger row, 0 ledger row(s) with no card"
    )
    That(len(queue.cards("t: "))).equals(THREE)
    holds(not queue.cards("t idiom: "))


def test_a_fold_with_write_folds_the_cards_onto_one_idiom_card(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """With --write the file cards leave the queue and the idiom card stays; the summary says so."""
    queue, args = _minted_fold_args(tmp_path)
    capsys.readouterr()
    That(main([*args, "--write"])).equals(EXIT_OK)
    Having(capsys.readouterr().out).contains("folded 3 card(s) into the idiom card")
    holds(not queue.cards("t: "))
    That(set(queue.cards("t idiom: "))).equals({"mypy"})


def test_a_refused_mint_is_exit_2_and_says_why(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """With no queue file the writer refuses to lock it, and the sync stops."""
    ledger = _chain(tmp_path)
    args = ["mint", *_args(tmp_path, ledger, "--no-universe", "--prefix", "t: ")]
    That(main(args)).equals(EXIT_CANNOT)
    Having(capsys.readouterr().err).contains("cannot take the tick lock")


def _ambiguous(root: Path) -> Path:
    """Plant a file whose `import a` has two candidates and no sibling, and its ledger.

    Returns:
        The ledger's path.

    """
    files = {"scripts/a.py": "", "tools/a.py": "", "other/c.py": "import a\n"}
    return _repo(root, '{"other/c.py": 1, "tools/a.py": 1}', files)


def _shown(capsys: pytest.CaptureFixture[str]) -> dict[str, object]:
    """Read the JSON a command printed.

    Returns:
        The document.

    """
    return cast("dict[str, object]", json.loads(capsys.readouterr().out))


def test_plan_reports_an_unsettled_name_with_its_candidates_by_importer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The ambiguity lists who wrote the name and the files that could answer it."""
    _no_worktrees(monkeypatch)
    That(main(["plan", *_args(tmp_path, _ambiguous(tmp_path))])).equals(EXIT_OK)
    That(_shown(capsys)["ambiguous"]).equals(
        {"other/c.py": [{"name": "a", "candidates": ["scripts/a.py", "tools/a.py"]}]}
    )


def test_a_resolutions_file_is_read_and_applied(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Without the declaration the name blocks the file; with it the order is recalculated."""
    _no_worktrees(monkeypatch)
    ledger = _ambiguous(tmp_path)
    declared = tmp_path / "resolutions.json"
    declared.write_text('{"a": "tools/a.py"}', encoding="utf-8")

    def row_of(*extra: str) -> dict[str, object]:
        main(["plan", *_args(tmp_path, ledger, *extra)])
        rows = cast("list[dict[str, object]]", _shown(capsys)["rows"])
        return next(row for row in rows if row["file"] == "other/c.py")

    held = row_of()
    That((held["ready"], held["unsettled"], held["waits_on"])).equals((False, ["a"], []))
    free = row_of("--resolutions", str(declared))
    That((free["ready"], free["unsettled"], free["waits_on"])).equals((False, [], ["tools/a.py"]))


def test_a_malformed_resolutions_file_is_refused_with_exit_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A declaration the planner cannot read is a refusal naming the file, not an empty one."""
    ledger = _ambiguous(tmp_path)
    declared = tmp_path / "resolutions.json"
    declared.write_text("[]", encoding="utf-8")
    argv = ["plan", *_args(tmp_path, ledger, "--no-universe", "--resolutions", str(declared))]
    That(main(argv)).equals(EXIT_CANNOT)
    needed(capsys.readouterr().err.startswith(f"mikemol-debtplan: {declared}: expected"))


def test_mint_makes_a_card_for_the_ambiguous_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The file's card waits on the name's card, and the summary counts both."""
    _no_worktrees(monkeypatch)
    ledger = _ambiguous(tmp_path)
    (tmp_path / ".claude").mkdir()
    queue = Queue(tmp_path / ".claude" / "paths-forward.json")
    queue.run("--init")
    That(main(["mint", *_args(tmp_path, ledger, "--prefix", "t: ")])).equals(EXIT_OK)
    Having(capsys.readouterr().out).contains("added 3, rewrote 3, retired 0")
    That(set(queue.cards("t ambiguity: "))).equals({"a"})
    That(queue.cards("t: ")["other/c.py"].status).equals("blocked")


@pytest.mark.parametrize("argv", [["frobnicate"], [], ["plan"], ["mint", "--root", "r"]])
def test_an_unknown_command_or_missing_operand_is_a_usage_error(argv: list[str]) -> None:
    """Argparse refuses it with its own exit code 2."""
    with pytest.raises(SystemExit) as raised:
        main(argv)
    That(raised.value.code).equals(EXIT_CANNOT)
