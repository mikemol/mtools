# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""W238: the facts the standing policy's (b) rules read, gathered before opa runs.

Each fact has a witness (a fixture where it must appear with a known value) and a control (a
fixture where it must be absent), and the launcher is run end to end so a fact gathered here is
proven to reach the policy rather than merely to be computed.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

import pytest
from mikemol.expect import Having, That, instance

from mikemol.hooks import runproc, standing_facts
from mikemol.hooks.standing_facts import (
    baseline_lines,
    embargoes,
    gather,
    held_symbols,
    staged_paths,
)

pytestmark = pytest.mark.stages(
    "//hooks:bin/mikemol-hook-standing", "//hooks:src/mikemol/hooks/policy/standing.rego"
)

_DIST = Path(__file__).parent.parent
_LAUNCHER = _DIST / "bin" / "mikemol-hook-standing"
# W4426: the policy is package data, where the launcher and the console script both read it.
_POLICY_REL = Path("src") / "mikemol" / "hooks" / "policy" / "standing.rego"
_POLICY = _DIST / _POLICY_REL
_SRC = Path(standing_facts.__file__).parent.parent.parent


def _queue(path: Path, rows: list[dict[str, str | None]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    doc: dict[str, list[dict[str, str | None]]] = {"waypoints": rows}
    path.write_text(json.dumps(doc), encoding="utf-8")
    return path


def _git(repo: Path, *args: str) -> str:
    git = shutil.which("git") or "git"
    proc = runproc.run([git, "-C", str(repo), *args])
    That(proc.returncode).equals(0, proc.stderr)
    return proc.stdout


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "repo"
    repo.mkdir()
    _git(repo, "init", "-q")
    (repo / "staged.py").write_text("x = 1\n", encoding="utf-8")
    (repo / "loose.py").write_text("y = 1\n", encoding="utf-8")
    _git(repo, "add", "staged.py")
    return repo


def test_held_symbols_are_the_blocked_human_rows(tmp_path: Path) -> None:
    """Only a row blocked on a human is held; agent-blocked and ready rows are not."""
    state = _queue(
        tmp_path / "q.json",
        [
            {"symbol": "W1", "status": "blocked", "blocked_kind": "human"},
            {"symbol": "W2", "status": "blocked", "blocked_kind": "agent"},
            {"symbol": "W3", "status": "ready", "blocked_kind": None},
        ],
    )
    That(held_symbols(state)).equals(["W1"])


def test_an_unreadable_queue_is_no_fact(tmp_path: Path) -> None:
    """A missing or malformed queue yields no fact rather than an empty hold list."""
    That(held_symbols(tmp_path / "absent.json")).is_same(None)
    bad = tmp_path / "bad.json"
    bad.write_text("{", encoding="utf-8")
    That(held_symbols(bad)).is_same(None)


def test_staged_paths_are_absolute_and_exclude_unstaged_files(tmp_path: Path) -> None:
    """The staged fact names the index's files as absolute paths, and not an untracked one."""
    repo = _repo(tmp_path)
    top = _git(repo, "rev-parse", "--show-toplevel").strip()
    That(staged_paths(repo)).equals([f"{top}/staged.py"])


def test_outside_a_repository_there_is_no_staged_fact(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A cwd in no git repository yields no staged fact, not an empty one."""
    plain = tmp_path / "plain"
    plain.mkdir()
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path))
    That(staged_paths(plain)).is_same(None)


def test_a_git_that_outlasts_its_bound_is_no_staged_fact_not_a_hang(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A hung git leaves the fact out (None), as a refusing one does; it never raises or waits."""
    hanger = tmp_path / "git"
    hanger.write_text("#!/bin/sh\nsleep 30\n", encoding="utf-8")
    hanger.chmod(0o755)

    def fake_which(_name: str) -> str:
        return str(hanger)

    monkeypatch.setattr("shutil.which", fake_which)
    monkeypatch.setattr(standing_facts, "_GIT_TIMEOUT_S", 0.2)
    That(staged_paths(tmp_path)).is_same(None)


def test_gather_reads_the_payload_cwd_and_the_project_queue(tmp_path: Path) -> None:
    """Facts come from the payload's cwd (git) and the project's own queue file."""
    repo = _repo(tmp_path)
    project = tmp_path / "project"
    state = _queue(
        project / ".claude" / "paths-forward.json",
        [{"symbol": "W9", "status": "blocked", "blocked_kind": "human"}],
    )
    facts = gather({"cwd": str(repo)}, project)
    That(facts["queue"]).equals({"path": str(state), "held": ["W9"]})
    staged = facts["staged"]
    staged = instance(staged, list)
    That([Path(str(p)).name for p in staged]).equals(["staged.py"])


def test_a_baseline_write_carries_the_files_current_size(tmp_path: Path) -> None:
    """A Write to the ratchet baseline gathers its non-blank line count; another file does not."""
    baseline = tmp_path / "ratchet-preview.txt"
    keys = ["a:1", "b:2"]
    baseline.write_text("\n\n".join(keys) + "\n", encoding="utf-8")
    write: dict[str, object] = {"tool_name": "Write", "tool_input": {"file_path": str(baseline)}}
    That(gather(write, tmp_path)["target_lines"]).equals(len(keys))
    rubric = str(tmp_path / "rubric.tsv")
    other: dict[str, object] = {"tool_name": "Write", "tool_input": {"file_path": rubric}}
    Having(gather(other, tmp_path)).lacks("target_lines")
    edit: dict[str, object] = {"tool_name": "Edit", "tool_input": {"file_path": str(baseline)}}
    That(gather(edit, tmp_path)["target_lines"]).equals(len(keys))
    read: dict[str, object] = {"tool_name": "Read", "tool_input": {"file_path": str(baseline)}}
    Having(gather(read, tmp_path)).lacks("target_lines")


def test_a_baseline_edit_carries_its_path_and_the_declared_rises(tmp_path: Path) -> None:
    """The door's facts (W1977): the file's path under the project and each declared rise."""
    baseline = tmp_path / "mdstruct" / "ratchet-preview.txt"
    baseline.parent.mkdir()
    baseline.write_text("a:1\n", encoding="utf-8")
    rise = '{"ratchet": "mdstruct/ratchet-preview.txt", "old": 1, "new": 2, "reason": "r"}'
    doc = f'{{"rebaselines": [{rise}]}}'
    (tmp_path / "rebaselines.json").write_text(doc, encoding="utf-8")
    edit: dict[str, object] = {"tool_name": "Edit", "tool_input": {"file_path": str(baseline)}}
    facts = gather(edit, tmp_path)
    That(facts["target_rel"]).equals("mdstruct/ratchet-preview.txt")
    That(facts["rebaselines"]).equals(
        [{"ratchet": "mdstruct/ratchet-preview.txt", "old": 1, "new": 2}]
    )


def test_declared_rises_read_absent_empty_malformed_and_unreadable_apart(tmp_path: Path) -> None:
    """No file is no rise; a malformed entry is skipped; an unreadable file is no fact."""
    That(standing_facts.declared_rises(tmp_path)).equals([])
    path = tmp_path / "rebaselines.json"
    bad = '{"rebaselines": [{"ratchet": "x", "old": "1", "new": 2}, "junk"]}'
    path.write_text(bad, encoding="utf-8")
    That(standing_facts.declared_rises(tmp_path)).equals([])
    path.write_text("{not json", encoding="utf-8")
    That(standing_facts.declared_rises(tmp_path)).is_same(None)
    path.write_text('{"ratchet": "x"}', encoding="utf-8")
    That(standing_facts.declared_rises(tmp_path)).is_same(None)
    path.write_text('[{"ratchet": "x", "old": 0, "new": 1}]', encoding="utf-8")
    That(standing_facts.declared_rises(tmp_path)).is_same(None)


def test_an_unwritten_baseline_has_size_zero(tmp_path: Path) -> None:
    """A baseline that does not exist yet measures 0, so any first content is growth."""
    That(baseline_lines(tmp_path / "ratchet-preview.txt")).equals(0)


def _project(tmp_path: Path) -> Path:
    project = tmp_path / "project"
    planted = project / "hooks" / _POLICY_REL
    planted.parent.mkdir(parents=True)
    shutil.copyfile(_POLICY, planted)
    return project


def _launch(stdin: str, project: Path) -> str:
    env = {
        **os.environ,
        "CLAUDE_PROJECT_DIR": str(project),
        "STANDING_PYTHON": sys.executable,
        "PYTHONPATH": str(_SRC),
        "OPA_BIN": os.environ.get("OPA_BIN") or shutil.which("opa") or "opa",
    }
    bash = shutil.which("bash") or "bash"
    proc = runproc.run([bash, str(_LAUNCHER)], env=env, stdin_text=stdin)
    That(proc.returncode).equals(0, proc.stderr)
    return proc.stdout


def _checkout(path: str, repo: Path) -> str:
    command = f"git checkout -- {path}"
    payload: dict[str, str | dict[str, str]] = {
        "tool_name": "Bash",
        "tool_input": {"command": command},
        "cwd": str(repo),
    }
    return json.dumps(payload)


def test_launcher_feeds_gathered_facts_to_the_policy(tmp_path: Path) -> None:
    """End to end: a staged file's checkout is denied, an unstaged file's is not."""
    repo = _repo(tmp_path)
    project = _project(tmp_path)
    Having(_launch(_checkout("staged.py", repo), project)).contains("standing 9:")
    Having(_launch(_checkout("loose.py", repo), project)).lacks("standing 9:")


def test_launcher_refuses_when_facts_cannot_be_gathered(tmp_path: Path) -> None:
    """A payload the facts step cannot parse is refused, never allowed by an empty decision."""
    out = _launch("not json", _project(tmp_path))
    Having(out).contains('"permissionDecision": "deny"')
    Having(out).contains("facts")


_EMBARGOED = "findings/CENSUS-deps-build-ANALYSIS.md"


def _embargo_queue(project: Path, embargoes: object) -> Path:
    state = project / ".claude" / "paths-forward.json"
    state.parent.mkdir(parents=True, exist_ok=True)
    doc: dict[str, object] = {"waypoints": [], "embargoes": embargoes}
    state.write_text(json.dumps(doc), encoding="utf-8")
    return state


def test_embargoes_are_read_from_the_queue_field_as_absolute_paths(tmp_path: Path) -> None:
    """W511: each `embargoes` record reaches the facts with its path made absolute."""
    _embargo_queue(tmp_path, [{"path": _EMBARGOED, "reason": "freeze held", "since": "t"}])
    That(gather({"cwd": str(tmp_path)}, tmp_path)["embargoes"]).equals(
        [{"path": f"{tmp_path}/{_EMBARGOED}", "rel": _EMBARGOED, "reason": "freeze held"}]
    )


def test_a_queue_without_the_field_reads_as_no_embargo(tmp_path: Path) -> None:
    """W511: a readable queue with no `embargoes` is a reading of none: an empty list."""
    _queue(tmp_path / ".claude" / "paths-forward.json", [])
    That(embargoes(tmp_path / ".claude" / "paths-forward.json", tmp_path)).equals([])


def test_an_unreadable_queue_or_malformed_field_is_no_embargo_fact(tmp_path: Path) -> None:
    """W511: a missing queue, or a field that is not a list of records, is absent, not empty."""
    Having(gather({"cwd": str(tmp_path)}, tmp_path)).lacks("embargoes")
    state = _embargo_queue(tmp_path, "findings/x.md")
    That(embargoes(state, tmp_path)).is_same(None)
    _embargo_queue(tmp_path, [{"path": "", "reason": "r"}])
    That(embargoes(state, tmp_path)).is_same(None)


def test_launcher_denies_an_edit_to_an_embargoed_path(tmp_path: Path) -> None:
    """W511 end to end: the queue's embargo reaches rule 6; another file is not denied."""
    project = _project(tmp_path)
    _embargo_queue(project, [{"path": _EMBARGOED, "reason": "freeze held", "since": "t"}])

    def edit(name: str) -> str:
        payload: dict[str, object] = {
            "tool_name": "Edit",
            "tool_input": {"file_path": str(project / name)},
            "cwd": str(project),
        }
        return json.dumps(payload)

    Having(_launch(edit(_EMBARGOED), project)).contains("standing 6:")
    Having(_launch(edit("findings/other.md"), project)).lacks("standing 6:")
