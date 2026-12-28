# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""`mikemol-commit REPO --stack FILE --freeze-from DIR` is read, judged and carried to the freeze.

⚑ THE CONTROLS (W2103 Part 1): the five-word form is a stack and gives the same repository and stack
file as the plain form; a directory of another repository, or one git cannot read, is refused
before the stack file is even read; and the freeze root is DIR only when the flag is given.
"""

import json
from collections.abc import Mapping
from pathlib import Path

import pytest
from mikemol.expect import Having, That, holds, needed, present

from mikemol.hooks import commit_kata, scratch, stackfreeze, stacksnap

_MAIN = Path("/r/.git")
_TABLE: dict[str, Path | None] = {"/r": _MAIN, "/same": _MAIN, "/other": Path("/x/.git")}


def _common_dir(path: Path) -> Path | None:
    return _TABLE.get(str(path))


def _no_ledger(_root: Path) -> Path | None:
    return None


def _root_of(given: str, _env: Mapping[str, str]) -> Path:
    return Path(given)


def test_the_five_word_form_is_a_stack_with_the_same_repository_and_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """`REPO --stack FILE --freeze-from DIR` reads as the stack it extends."""
    monkeypatch.setattr(commit_kata, "resolve_root", _root_of)
    plain = commit_kata.stack_target(["/r", "--stack", "s.json"], {})
    freezing = commit_kata.stack_target(["/r", "--stack", "s.json", "--freeze-from", "/d"], {})
    That(plain).equals((Path("/r"), Path("s.json")))
    That(freezing).equals(plain)
    That(commit_kata.stack_target(["/r", "--stack", "s.json", "--freeze-from"], {})).is_same(None)


def test_the_usage_text_names_the_flag_the_same_repository_rule_and_the_queue_file_note() -> None:
    """W2194 (luthen:W1857): a caller reading the usage text learns the flag and its rules."""
    usage = commit_kata.USAGE
    Having(usage).contains("mikemol-commit REPO --stack FILE --freeze-from DIR")
    Having(usage).contains("scratch worktree of the same repository")
    Having(usage).contains("should not list")
    Having(usage).contains("queue files")
    Having(usage).contains("another repository's DIR is refused")


def test_the_freeze_root_is_the_directory_only_when_the_flag_is_given() -> None:
    """Without the flag the files are frozen from the repository, as before."""
    root = Path("/r")
    That(commit_kata.freeze_root(["/r", "--stack", "s.json"], root)).equals(root)
    flagged = ["/r", "--stack", "s.json", "--freeze-from", "/d"]
    That(commit_kata.freeze_root(flagged, root)).equals(Path("/d"))


def test_a_directory_of_another_repository_or_unreadable_is_refused_before_the_stack_is_read(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A stranger's common dir and an unknown one each give the usage exit; the same one passes."""
    monkeypatch.setattr(commit_kata, "common_dir", _common_dir)
    monkeypatch.setattr(commit_kata, "ledger_of", _no_ledger)
    stacked = (Path("/r"), Path("/absent/stack.json"))

    def args_for(directory: str) -> list[str]:
        return ["/r", "--stack", "/absent/stack.json", "--freeze-from", directory]

    That(commit_kata.unreadable_stack(stacked, args_for("/other"))).equals(commit_kata.EXIT_USAGE)
    Having(capsys.readouterr().err).contains("another repository")
    That(commit_kata.unreadable_stack(stacked, args_for("/gone"))).equals(commit_kata.EXIT_USAGE)
    Having(capsys.readouterr().err).contains("not a directory git can read")
    holds(commit_kata.freeze_refused(Path("/r"), args_for("/same")) is False)
    holds(commit_kata.freeze_refused(Path("/r"), ["/r", "--stack", "s.json"]) is False)


def test_a_ref_that_names_no_commit_is_refused_before_the_stack_is_read(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """W3619: the unknown ref gives the usage exit; the usage text names the flag."""

    def refused(_root: Path, _args: object, _run: object) -> str:
        return "NOT COMMITTED: --freeze-ref gone names no commit"

    monkeypatch.setattr(commit_kata, "_ref_refusal", refused)
    monkeypatch.setattr(commit_kata, "ledger_of", _no_ledger)
    args = ["/r", "--stack", "/absent/stack.json", "--freeze-ref", "gone"]
    stacked = (Path("/r"), Path("/absent/stack.json"))
    That(commit_kata.unreadable_stack(stacked, args)).equals(commit_kata.EXIT_USAGE)
    Having(capsys.readouterr().err).contains("--freeze-ref gone")
    Having(commit_kata.USAGE).contains("mikemol-commit REPO --stack FILE --freeze-ref REF")


def _git(root: Path, *args: str) -> str:
    identity = ["-c", "user.email=t@e.invalid", "-c", "user.name=t"]
    code, out = scratch.git_out(["git", "-C", str(root), *identity, *args])
    That(code).equals(0, out)
    return out


def test_a_submit_under_freeze_ref_snapshots_the_commit_and_not_the_tree(tmp_path: Path) -> None:
    """W3619: the ref says `side`, the live file says something else, the snapshot says `side`."""
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    (root / "a.txt").write_text("base\n", encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "base")
    _git(root, "checkout", "-q", "-b", "side")
    (root / "a.txt").write_text("side\n", encoding="utf-8")
    _git(root, "commit", "-q", "-a", "-m", "side")
    _git(root, "checkout", "-q", "main")
    (root / "a.txt").write_text("in the live tree\n", encoding="utf-8")
    stack = tmp_path / "stack.json"
    entry: dict[str, object] = {"waypoint": "W1", "subject": "s", "paths": ["a.txt"]}
    doc: list[dict[str, object]] = [entry]
    stack.write_text(json.dumps(doc), encoding="utf-8")
    env: dict[str, str] = {}
    args = [str(root), "--stack", str(stack), "--freeze-ref", "side"]
    ledger = root / ".git" / "mtools"
    snap = commit_kata.stack_snapshot(env, args, (root, stack), (ledger, "k1"))
    That(env[stacksnap.REF_ENV]).equals(_git(root, "rev-parse", "side").strip())
    loaded = stacksnap.load(Path(snap))
    loaded = present(loaded)
    That(_git(root, "cat-file", "-p", loaded[0][0].blob)).equals("side\n")


def _reverting(tmp_path: Path) -> tuple[Path, Path, str]:
    # A side commit changes a.txt, then main changes it too: the commit would undo main's change.
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    (root / "a.txt").write_text("base\n", encoding="utf-8")
    _git(root, "add", "-A")
    _git(root, "commit", "-q", "-m", "base")
    _git(root, "checkout", "-q", "-b", "side")
    (root / "a.txt").write_text("side\n", encoding="utf-8")
    _git(root, "commit", "-q", "-a", "-m", "side")
    sha = _git(root, "rev-parse", "HEAD").strip()
    _git(root, "checkout", "-q", "main")
    (root / "a.txt").write_text("landed\n", encoding="utf-8")
    _git(root, "commit", "-q", "-a", "-m", "main moves")
    entry: dict[str, object] = {"waypoint": "W1", "subject": "s", "paths": ["a.txt"]}
    doc: list[dict[str, object]] = [entry]
    stack = tmp_path / "stack.json"
    stack.write_text(json.dumps(doc), encoding="utf-8")
    return root, stack, sha


def test_a_submit_of_a_commit_that_would_undo_head_is_refused(tmp_path: Path) -> None:
    """W3619: the submit checks carry the guard, not only the function that holds it."""
    root, stack, sha = _reverting(tmp_path)
    env = {stackfreeze.SNAP_ENV: "", stacksnap.REF_ENV: sha}
    said = commit_kata.submit_problem(root, stack, env, root)
    said = present(said)
    needed(said.startswith("W1: a.txt changed on HEAD since"))


def test_the_run_asks_again_and_lands_nothing_when_head_has_moved(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """W3619: a submit that passed earlier is judged against the HEAD the run would land on."""
    root, stack, sha = _reverting(tmp_path)
    before = _git(root, "rev-parse", "HEAD")
    env = {stacksnap.REF_ENV: sha}
    code = commit_kata.run_stack_mode(root, stack, env, (0, 0), isolated=True)
    That(code).equals(commit_kata.EXIT_NOT_COMMITTED)
    Having(capsys.readouterr().out).contains("would undo that")
    That(_git(root, "rev-parse", "HEAD")).equals(before)


def test_the_run_refuses_a_shared_path_it_cannot_freeze_from_a_chain(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """W4145: no snapshot, two entries naming a.txt, a ref of one commit: refused, nothing lands."""
    root, _, sha = _reverting(tmp_path)
    shared = [{"waypoint": w, "subject": "s", "paths": ["a.txt"]} for w in ("W1", "W2")]
    stack = tmp_path / "shared.json"
    stack.write_text(json.dumps(shared), encoding="utf-8")
    before = _git(root, "rev-parse", "HEAD")
    code = commit_kata.run_stack_mode(root, stack, {stacksnap.REF_ENV: sha}, (0, 0), isolated=True)
    That(code).equals(commit_kata.EXIT_NOT_COMMITTED)
    Having(capsys.readouterr().out).contains("needs a freeze ref that is a chain")
    That(_git(root, "rev-parse", "HEAD")).equals(before)


def test_the_run_refuses_a_shared_path_frozen_from_a_directory_and_lands_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """W4145: no ref at all, two entries naming a.txt: the staleness check has no commit to judge.

    A directory source is never stale, so this refusal is the run's own; nothing after it says it.
    """
    root, _, _ = _reverting(tmp_path)
    shared = [{"waypoint": w, "subject": "s", "paths": ["a.txt"]} for w in ("W1", "W2")]
    stack = tmp_path / "shared.json"
    stack.write_text(json.dumps(shared), encoding="utf-8")
    before = _git(root, "rev-parse", "HEAD")
    code = commit_kata.run_stack_mode(root, stack, {}, (0, 0), isolated=True)
    That(code).equals(commit_kata.EXIT_NOT_COMMITTED)
    Having(capsys.readouterr().out).contains("not a directory")
    That(_git(root, "rev-parse", "HEAD")).equals(before)


def test_a_commit_source_skips_the_stacks_own_tests_and_says_so(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """W3619: with no directory to run them in, the test check is not asked."""

    def silent(*_args: object) -> None:
        return None

    def ran(*_args: object) -> str:
        return "the tests ran"

    for name in (
        "dropped_refusal",
        "stale_refusal",
        "_stack_refusal",
        "_empty_refusal",
        "stack_build_refusal",
        "_ahead_refusal",
        "_unbuilt_on",
        "_shard_refusal",
        "_flake_refusal",
        "_pace_refusal",
        "_round_retro",
    ):
        monkeypatch.setattr(commit_kata, name, silent)
    monkeypatch.setattr(commit_kata, "_test_refusal", ran)
    env = {stackfreeze.SNAP_ENV: "", stacksnap.REF_ENV: "abc"}
    root = Path("/repo")
    That(commit_kata.submit_problem(root, root / "stack.json", env, root)).is_same(None)
    Having(capsys.readouterr().err).contains("not run at submit under --freeze-ref")
    env = {stackfreeze.SNAP_ENV: ""}
    That(commit_kata.submit_problem(root, root / "stack.json", env, root)).equals("the tests ran")
