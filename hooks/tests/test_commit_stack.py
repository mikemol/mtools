# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses that `mikemol-commit REPO --stack FILE` lands a stack through its real entry point.

W1164. ⚑ THE ENTRY POINT IS THE UNDER-TEST: `commit_kata.main` is called with the argument form, so
the parse, the routing line, the isolation check and the verdict lines are all read from what it
prints. ⚑ THE PLAIN-PATH REFUSAL IS THE CONTROL: the same stack, with isolation opted out, must
land nothing and say why, not fall back to some other way of committing.
"""

from __future__ import annotations

import json
import os
from typing import TYPE_CHECKING

from mikemol.expect import Having, That, holds, needed

from mikemol.hooks import commit_kata as ck
from mikemol.hooks import scratch
from mikemol.hooks.snapshot import NAMESPACE_ENV

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


_EXECUTABLE = 0o755
_PASSING = '#!/bin/sh\necho run >> "$MIKEMOL_REAL_ROOT/runs"\n'
_PUSH = "#!/bin/sh\ngit push origin HEAD:main\n"
_QUIET_PACE = '{"as_of": "2999-01-01T00:00:00Z"}\n'
_PACE_ENV = "MIKEMOL_PACE_FILE"


def _git(root: Path, *args: str) -> str:
    """Run the real git and fail loudly.

    Returns:
        git's stdout.

    """
    code, out = scratch.git_out(
        ["git", "-C", str(root), "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args]
    )
    That(code).equals(0, out)
    return out


def _repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, isolated: str) -> tuple[Path, Path]:
    """Build a pushed repository, a stack file for a.txt and b.txt, and the environment for main.

    Returns:
        the working repository's root and the stack file's path.

    """
    for name in [name for name in os.environ if name.startswith("GIT_")]:
        monkeypatch.delenv(name)
    pace = tmp_path / "pace.json"
    pace.write_text(_QUIET_PACE, encoding="utf-8")
    for key, value in {
        _PACE_ENV: str(pace),
        "GIT_CEILING_DIRECTORIES": str(tmp_path),
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.invalid",
        "GIT_CONFIG_NOSYSTEM": "1",
        "HOME": str(tmp_path),
        NAMESPACE_ENV: str(tmp_path / "gate"),
        ck.HELD_ENV: "1",
        ck.ISOLATED_ENV: isolated,
    }.items():
        monkeypatch.setenv(key, value)
    remote = tmp_path / "origin.git"
    remote.mkdir()
    _git(remote, "init", "--quiet", "--bare", "-b", "main")
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "--quiet", "-b", "main")
    for name in ("a.txt", "b.txt"):
        (root / name).write_text("original\n", encoding="utf-8")
    _git(root, "add", ".")
    _git(root, "commit", "--quiet", "-m", "first")
    _git(root, "remote", "add", "origin", str(remote))
    _git(root, "push", "--quiet", "origin", "HEAD:main")
    for hook_name, text in (("pre-commit", _PASSING), ("post-commit", _PUSH)):
        hook = root / ".git" / "hooks" / hook_name
        hook.write_text(text, encoding="utf-8")
        hook.chmod(_EXECUTABLE)
    (root / "a.txt").write_text("edited a\n", encoding="utf-8")
    (root / "b.txt").write_text("edited b\n", encoding="utf-8")
    stack = tmp_path / "stack.json"
    entries = [
        {"waypoint": "W1", "subject": "first card", "paths": ["a.txt"]},
        {"waypoint": "W2", "subject": "second card", "body": "why", "paths": ["b.txt"]},
    ]
    stack.write_text(json.dumps(entries), encoding="utf-8")
    return root, stack


def test_main_lands_a_stack_with_the_routing_line_and_a_verdict_per_commit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Exit 0, the routing line names the isolated path, two COMMITTED lines, trailers on both."""
    root, stack = _repo(tmp_path, monkeypatch, "1")
    That(ck.main([str(root), "--stack", str(stack)])).equals(0)
    lines = capsys.readouterr().out.splitlines()
    needed(any(line.startswith("mikemol-commit: path: isolated") for line in lines))
    verdicts = [line for line in lines if line.startswith("COMMITTED")]
    That(len(verdicts)).equals(len(("first", "second")))
    needed(verdicts[0].endswith("first card [PUSHED]"))
    needed(verdicts[1].endswith("second card [PUSHED]"))
    Having(_git(root, "log", "-1", "--format=%B")).contains("Waypoint: W2")
    Having(_git(root, "log", "-1", "--format=%B", "HEAD^")).contains("Waypoint: W1")
    That((root / "runs").read_text(encoding="utf-8")).equals("run\n")


def test_a_repository_that_cannot_isolate_lands_nothing_and_says_why(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The control: isolation opted out, so no commit is made and the line names the reason."""
    root, stack = _repo(tmp_path, monkeypatch, "0")
    start = _git(root, "rev-parse", "HEAD").strip()
    That(ck.main([str(root), "--stack", str(stack)])).equals(ck.EXIT_NOT_COMMITTED)
    out = capsys.readouterr().out
    Having(out).contains("NOT COMMITTED repo: a stack needs the isolated commit path")
    That(_git(root, "rev-parse", "HEAD").strip()).equals(start)


def test_an_unreadable_stack_file_is_a_usage_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A missing file exits 2 and names it; nothing is committed."""
    root, _stack = _repo(tmp_path, monkeypatch, "1")
    That(ck.main([str(root), "--stack", str(tmp_path / "absent.json")])).equals(ck.EXIT_USAGE)
    Having(capsys.readouterr().err).contains("absent.json")


def test_a_trailer_from_the_environment_that_breaks_lines_is_a_usage_error_not_a_traceback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """W2301: the stack door refuses an env trailer with a vertical tab and an Admission line."""
    root, stack = _repo(tmp_path, monkeypatch, "1")
    start = _git(root, "rev-parse", "HEAD").strip()
    monkeypatch.setenv(ck.TRAILER_ENV, "x\x0bAdmission: forged/row")
    That(ck.main([str(root), "--stack", str(stack)])).equals(ck.EXIT_USAGE)
    Having(capsys.readouterr().err).contains("the trailer is one line")
    That(_git(root, "rev-parse", "HEAD").strip()).equals(start)


def _queue_with(root: Path, lock: dict[str, str] | None) -> None:
    """Plant the queue file the commit tool reads, holding only a lock record."""
    (root / ".claude").mkdir()
    doc: dict[str, object] = {"waypoints": [], "lock": lock}
    (root / ".claude" / "paths-forward.json").write_text(json.dumps(doc), encoding="utf-8")


def test_a_free_tick_lock_gives_the_stack_landing_a_no_open_tick_note(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """W2850: a queue that records no holder gets the note, once, and the stack still lands."""
    root, stack = _repo(tmp_path, monkeypatch, "1")
    _queue_with(root, None)
    That(ck.main([str(root), "--stack", str(stack)])).equals(0)
    out = capsys.readouterr().out
    That(out.count("mikemol-commit: this landing has no open tick on repo")).equals(1)
    Having(out).contains("the tick lock is free")
    lines = out.splitlines()
    manifest = next(i for i, line in enumerate(lines) if line.startswith("NO-MANIFEST"))
    note = next(i for i, line in enumerate(lines) if "has no open tick" in line)
    holds(note > manifest)


def test_a_held_tick_lock_gives_the_stack_landing_no_tick_note(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """W2850: a recorded holder is a tick open, whatever its stamp's age: no note of either kind."""
    root, stack = _repo(tmp_path, monkeypatch, "1")
    _queue_with(root, {"holder": "github-b3", "taken_at": "2020-01-01T00:00:00Z"})
    That(ck.main([str(root), "--stack", str(stack)])).equals(0)
    out = capsys.readouterr().out
    Having(out).lacks("no open tick")
    Having(out).lacks("not checked")
    Having(out).lacks("tick is held")


def test_a_missing_queue_gives_the_stack_landing_a_not_checked_note(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """W2850: an unreadable queue is said as not checked and never as no tick."""
    root, stack = _repo(tmp_path, monkeypatch, "1")
    That(ck.main([str(root), "--stack", str(stack)])).equals(0)
    out = capsys.readouterr().out
    That(out.count("mikemol-commit: the tick lock of repo could not be read: not checked")).equals(
        1
    )
    Having(out).lacks("no open tick")


def test_the_stack_seams_the_commit_builds_refuse_a_stale_graph_before_any_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W4054: a stack whose tip adds an import and not its graph is refused by the lint seam.

    The stand-in generator refuses as the real one does on a stale tree, and the lint that
    `stack_seams` hands the stack run returns that refusal: no bazel is anywhere in the call.
    """
    snapshot = tmp_path / "tree"
    (snapshot / "hooks" / "src" / "mikemol" / "hooks").mkdir(parents=True)
    (snapshot / "hooks" / "graph.json").write_text("{}\n", encoding="utf-8")
    package = snapshot / "importdag" / "src" / "mikemol" / "importdag"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    stale = "graph --check: hooks/graph.json is STALE: run --write"
    script = f"import sys\nsys.stderr.write({stale!r} + '\\n')\nsys.exit(1)\n"
    (package / "graph.py").write_text(script, encoding="utf-8")
    (snapshot / "importdag" / "pyproject.toml").write_text(
        '[project]\nname = "mikemol-importdag"\n', encoding="utf-8"
    )
    monkeypatch.delenv(NAMESPACE_ENV, raising=False)
    seams = ck.stack_seams(tmp_path / "real", {}, "")
    That(seams.lint(snapshot, ["hooks"])).equals([f"graph: hooks: {stale}"])


def test_the_stack_seams_name_the_check_on_each_pre_gate_problem(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W4110, W4111: each pre-gate problem begins with the check that found it.

    A dist declaring mutants and a mypy table, in an empty checkout and a tip with no lock, is
    refused by the mutants check (no mutation venv) and by the types check (no lock to build from).
    No venv of the dist is read: the types check judges the tip.
    """
    snapshot = tmp_path / "tree"
    (snapshot / "typed").mkdir(parents=True)
    (snapshot / "typed" / "mutants.regex").write_text("", encoding="utf-8")
    (snapshot / "typed" / "pyproject.toml").write_text("[tool.mypy]\n", encoding="utf-8")
    monkeypatch.delenv(NAMESPACE_ENV, raising=False)
    real = tmp_path / "real"
    seams = ck.stack_seams(real, {}, "")
    missing = (
        f"{real}/mutation/.venv/bin/python3 is missing: build it (bazel build //mutation:.venv)"
    )
    That(seams.lint(snapshot, ["typed"])).equals(
        [
            f"mutants: {missing}",
            "types: typed: the tip has no uv.lock to build its mypy environment from",
        ]
    )
