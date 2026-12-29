# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""W4382: the pre-submit verdicts are the submit's own, read over the snapshot it would freeze.

⚑ THE CONTROL IS THE OLD READING: a stack that touches an owed ratchet and lowers nothing is
admitted when the guard is asked without a snapshot (a touch is read as paid) and refused here, and
a stack that does lower the count is clear under both. A real repository with real commits is
planted, and no guard is faked.
"""

from __future__ import annotations

import io
import json
import os
import shutil
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from mikemol.expect import Having, That, holds, needed

from mikemol.hooks import (
    commit_kata,
    guardcheck,
    ratchet_pace,
    runproc,
    stackcards,
    stacksnap,
)

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

    import pytest

_RATCHET = "corpus/exit-baseline.txt"
_BUILD = "d/BUILD.bazel"
_USAGE = 2
_REFUSED = 1


def _git(root: Path, *args: str) -> str:
    git = shutil.which("git") or "git"
    done = runproc.run([git, "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@t", *args])
    That(done.returncode).equals(0, done.stderr)
    return done.stdout.strip()


def _commit(root: Path, message: str, files: Mapping[str, str]) -> str:
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", message)
    return _git(root, "rev-parse", "HEAD")


def _queue(*cards: tuple[str, str]) -> str:
    rows: list[dict[str, object]] = [
        {"symbol": symbol, "status": status, "blocked_on": ["W9"]} for symbol, status in cards
    ]
    queue: dict[str, object] = {"waypoints": rows}
    return json.dumps(queue)


def _build(shards: int) -> str:
    return f'mutants_sharded(\n    name = "mutants",\n    shards = {shards},\n)\n'


class _Repo:
    """A repository `r` owing one payable ratchet, and a commit of each kind a stack may hold."""

    def __init__(self, tmp_path: Path) -> None:
        self.root = tmp_path / "r"
        self.root.mkdir()
        _git(self.root, "init", "-q", "-b", "main")
        queue = {".claude/paths-forward.json": _queue(("W1", "working"))}
        base = {_RATCHET: "a 1\nb 2\n", _BUILD: _build(2)}
        _commit(self.root, "base", {**queue, **base})
        self.raises = _commit(self.root, "raises", {_RATCHET: "a 1\nb 2\nc 3\n"})
        self.falls = _commit(self.root, "falls", {_RATCHET: "a 1\n"})
        self.shards = _commit(self.root, "shards", {_BUILD: _build(4)})
        _git(self.root, "reset", "-q", "--hard", "HEAD~3")
        self.pace = tmp_path / "pace.json"
        stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        row = {
            "repo": "r",
            "ratchet": _RATCHET,
            "state": "behind",
            "observed": "0",
            "required": "1",
        }
        head = f'{{"as_of": "{stamp}", "window": "10"}}'
        self.pace.write_text(f"{head}\n{json.dumps(row)}\n", encoding="utf-8")
        self.env = {ratchet_pace.ENV: str(self.pace)}
        self.tmp = tmp_path

    def live(self, *cards: tuple[str, str]) -> None:
        """Write the clone's working queue, which the cards line reads and the commit does not."""
        (self.root / ".claude" / "paths-forward.json").write_text(_queue(*cards), encoding="utf-8")

    def stack(self, name: str, *paths: str, **fields: object) -> Path:
        path = self.tmp / f"{name}.json"
        entry: dict[str, object] = {"waypoint": "W1", "subject": "s", "paths": list(paths)}
        entry.update(fields)
        entries: list[dict[str, object]] = [entry]
        path.write_text(json.dumps(entries), encoding="utf-8")
        return path

    def verdicts(self, stack: Path, sha: str) -> guardcheck.Verdicts:
        source = stacksnap.Commit(self.root, sha)
        return guardcheck.verdicts(self.root, stack, source, self.env, commit_kata.run_git_in)

    def command(self, stack: Path, sha: str) -> tuple[int, str]:
        out = io.StringIO()
        args = [str(self.root), "--stack", str(stack), "--freeze-ref", sha, "--check-guards"]
        return commit_kata.check_guards_cmd(args, self.env, out), out.getvalue()


def test_a_touch_that_lowers_nothing_is_refused_though_the_unfrozen_reading_admits_it(
    tmp_path: Path,
) -> None:
    """The red case of W4382: the old reading called a touch a paydown, the frozen one does not."""
    repo = _Repo(tmp_path)
    stack = repo.stack("touch", _RATCHET)
    That(ratchet_pace.refusal(repo.root, stack, repo.env)).is_same(None)
    found = repo.verdicts(stack, repo.raises)
    holds(not found.clear)
    needed(found.lines[0].startswith("pace: "))
    Having(found.lines[0]).lacks(guardcheck.NONE)


def test_a_stack_that_lowers_the_owed_count_is_clear(tmp_path: Path) -> None:
    """The control: the same stack with a frozen copy that counts fewer lines pays, and is clear."""
    repo = _Repo(tmp_path)
    found = repo.verdicts(repo.stack("fall", _RATCHET), repo.falls)
    That(found.lines).equals(
        (f"pace: {guardcheck.NONE}", f"shard: {guardcheck.NONE}", f"cards: {guardcheck.NONE}")
    )
    needed(found.clear)


def test_a_shards_raise_is_refused_by_the_shard_line_alone(tmp_path: Path) -> None:
    """The shard guard's word is read too: a fall in the pace does not clear a raised count."""
    repo = _Repo(tmp_path)
    found = repo.verdicts(repo.stack("shards", _RATCHET, _BUILD), repo.shards)
    pace, shard, _cards = found.lines
    That(pace).equals(f"pace: {guardcheck.NONE}")
    needed(shard.startswith("shard: "))
    Having(shard).lacks(guardcheck.NONE)
    holds(not found.clear)


def test_a_card_the_live_queue_stores_blocked_is_named_with_its_blocker_and_is_not_clear(
    tmp_path: Path,
) -> None:
    """W4899: the cards line names the entry, the card and its blocked_on; the pace is untouched."""
    repo = _Repo(tmp_path)
    repo.live(("W1", "blocked"))
    found = repo.verdicts(repo.stack("fall", _RATCHET), repo.falls)
    That(found.lines[2]).equals("cards: entry 1: W1 is stored blocked on W9")
    That(found.lines[0]).equals(f"pace: {guardcheck.NONE}")
    holds(not found.clear)


def test_a_card_the_queue_does_not_hold_is_named_and_is_not_clear(tmp_path: Path) -> None:
    """A stack whose waypoint is no card of the queue is as off the round as a blocked one."""
    repo = _Repo(tmp_path)
    repo.live(("W7", "working"))
    found = repo.verdicts(repo.stack("fall", _RATCHET), repo.falls)
    That(found.lines[2]).equals("cards: entry 1: W1 is not a card of this queue")
    holds(not found.clear)


def test_a_folded_entrys_other_cards_are_read_from_its_list_and_its_subject_head(
    tmp_path: Path,
) -> None:
    """W4899: the waypoint field checked one card of four; the list and the subject add three."""
    repo = _Repo(tmp_path)
    repo.live(("W1", "working"), ("W2", "blocked"), ("W3", "working"), ("W4", "blocked"))
    stack = repo.stack(
        "fold",
        _RATCHET,
        subject="W1 W3 W4: a folded entry that cites W2 only after its colon",
        cards=["W2", "W3"],
    )
    found = repo.verdicts(stack, repo.falls)
    That(found.lines[2]).equals(
        "cards: entry 1: W2 is stored blocked on W9; entry 1: W4 is stored blocked on W9"
    )


def test_a_clone_with_no_queue_file_is_not_judged_and_the_committed_queue_is_not_read(
    tmp_path: Path,
) -> None:
    """The controls: no queue is no verdict; a card committed blocked but live working is clear."""
    repo = _Repo(tmp_path)
    (repo.root / ".claude" / "paths-forward.json").unlink()
    found = repo.verdicts(repo.stack("fall", _RATCHET), repo.falls)
    That(found.lines[2]).equals(f"cards: {stackcards.NOT_JUDGED}")
    needed(found.clear)
    repo.live(("W1", "blocked"))
    _git(repo.root, "add", "-A")
    _git(repo.root, "commit", "-q", "-m", "queue")
    committed = _git(repo.root, "rev-parse", "HEAD")
    repo.live(("W1", "working"))
    working = repo.verdicts(repo.stack("fall2", _RATCHET), committed)
    That(working.lines[2]).equals(f"cards: {guardcheck.NONE}")


def test_a_queue_that_cannot_be_read_is_named_on_the_cards_line_and_is_not_clear(
    tmp_path: Path,
) -> None:
    """W4899: torn JSON must not print no refusal, which says the cards were read and were fine."""
    repo = _Repo(tmp_path)
    (repo.root / ".claude" / "paths-forward.json").write_text("{", encoding="utf-8")
    found = repo.verdicts(repo.stack("fall", _RATCHET), repo.falls)
    Having(found.lines[2]).contains("the queue could not be read")
    Having(found.lines[2]).lacks(guardcheck.NONE)
    That(found.lines[0]).equals(f"pace: {guardcheck.NONE}")
    holds(not found.clear)


def test_a_stack_file_the_reader_rejects_is_not_clear(tmp_path: Path) -> None:
    """An unreadable stack says why and is never read as clear."""
    repo = _Repo(tmp_path)
    torn = tmp_path / "torn.json"
    torn.write_text("{", encoding="utf-8")
    found = repo.verdicts(torn, repo.falls)
    holds(not found.clear)
    needed(found.lines[0].startswith("stack: "))


def test_the_command_exits_by_the_verdict_and_prints_both_lines(tmp_path: Path) -> None:
    """Exit 0 for a clear stack and 1 for a refused one, a line per guard either way."""
    repo = _Repo(tmp_path)
    code, text = repo.command(repo.stack("fall", _RATCHET), repo.falls)
    That((code, text.splitlines()[0])).equals((0, f"pace: {guardcheck.NONE}"))
    code, text = repo.command(repo.stack("touch", _RATCHET), repo.raises)
    That(code).equals(_REFUSED)
    That([line.split(":")[0] for line in text.splitlines()]).equals(["pace", "shard", "cards"])


def test_the_command_queues_nothing_and_leaves_no_snapshot(tmp_path: Path) -> None:
    """A check is a read: the repository's ledger is not created and HEAD does not move."""
    repo = _Repo(tmp_path)
    before = _git(repo.root, "rev-parse", "HEAD")
    repo.command(repo.stack("fall", _RATCHET), repo.falls)
    That(_git(repo.root, "rev-parse", "HEAD")).equals(before)
    holds(not (repo.root / ".git" / "mtools").exists())


def test_the_command_refuses_arguments_that_are_not_a_stack_form(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Without `--stack FILE` there is nothing to freeze: a usage error, naming the usage."""
    repo = _Repo(tmp_path)
    out = io.StringIO()
    That(commit_kata.check_guards_cmd([str(repo.root), "--check-guards"], repo.env, out)).equals(
        _USAGE
    )
    holds(not out.getvalue())
    Having(capsys.readouterr().err).contains("--check-guards")


def test_main_routes_the_flag_to_the_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The admin mode takes the flag before any submit step, so a check never queues."""
    repo = _Repo(tmp_path)
    stack = repo.stack("fall", _RATCHET)
    # Only what git needs and the pace file: no metrics store of the host's reaches the shard guard.
    kept = {name: os.environ[name] for name in ("PATH", "HOME") if name in os.environ}
    monkeypatch.setattr(os, "environ", {**kept, ratchet_pace.ENV: str(repo.pace)})
    args = [str(repo.root), "--stack", str(stack), "--freeze-ref", repo.falls, "--check-guards"]
    That(commit_kata.main(args)).equals(0)
    needed(capsys.readouterr().out.startswith("pace: "))
