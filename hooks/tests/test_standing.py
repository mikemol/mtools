# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""W4426: the standing hook as a console script, closed on failure.

The real opa judges the real shipped policy for the two decisions it must make (a staged file's
checkout is denied, an unstaged file's is not), and every way the check can fail to run has a
witness that the answer is a deny naming why, never an empty output the harness reads as allow.
"""

from __future__ import annotations

import io
import json
import logging
import os
import re
import shutil
import sys
from importlib import resources
from pathlib import Path
from typing import cast

import pytest
from mikemol.expect import Having, That, holds, needed, present

from mikemol.hooks import beat, entry, hook_argv, runproc, standing

pytestmark = pytest.mark.stages("//hooks:src/mikemol/hooks/policy/standing.rego")

_DIST = Path(__file__).parent.parent
_OPA = os.environ.get("OPA_BIN") or shutil.which("opa") or "opa"


def _verdict(out: str) -> tuple[str, str]:
    """Read a hook's stdout as the harness does.

    Returns:
        the permission decision and its reason.

    """
    body = cast("dict[str, dict[str, str]]", json.loads(out))["hookSpecificOutput"]
    return body["permissionDecision"], body["permissionDecisionReason"]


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


def _checkout(name: str, repo: Path) -> str:
    payload: dict[str, str | dict[str, str]] = {
        "tool_name": "Bash",
        "tool_input": {"command": f"git checkout -- {name}"},
        "cwd": str(repo),
    }
    return json.dumps(payload)


def _run(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    payload: str,
    project: Path | None,
    opa: str,
) -> tuple[int, str]:
    monkeypatch.setattr(sys, "stdin", io.StringIO(payload))
    monkeypatch.setenv("OPA_BIN", opa)
    if project is None:
        monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    else:
        monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project))
    code = standing.main()
    return code, capsys.readouterr().out


def test_the_entry_denies_a_staged_checkout_and_says_nothing_of_an_unstaged_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """End to end through the package's own policy: rule 9 denies a staged file, not a loose one."""
    repo = _repo(tmp_path)
    project = tmp_path / "project"
    project.mkdir()
    code, out = _run(monkeypatch, capsys, _checkout("staged.py", repo), project, _OPA)
    That(code).equals(0)
    decision, reason = _verdict(out)
    That(decision).equals("deny")
    needed(reason.startswith("standing 9:"))
    code, out = _run(monkeypatch, capsys, _checkout("loose.py", repo), project, _OPA)
    That(code).equals(0)
    holds(not out)


def test_the_policy_ships_as_package_data_beside_the_module() -> None:
    """The file the hook evaluates is the wheel's own, found by package and not by checkout."""
    source = resources.files("mikemol.hooks").joinpath("policy", "standing.rego")
    needed(source.is_file())
    Having(source.read_text(encoding="utf-8")).contains("package mtools.hook")


def test_the_policy_judges_every_tool_the_edit_hooks_watch_as_an_edit() -> None:
    """W3350: a tool in beat.HOOK_TOOLS is in the policy's edit_tools, so no edit skips a rule."""
    source = resources.files("mikemol.hooks").joinpath("policy", "standing.rego")
    text = source.read_text(encoding="utf-8")
    listed = text.partition("\nedit_tools := {")[2].partition("}")[0]
    listed = needed(listed)
    named = {part.strip().strip('"') for part in listed.split(",") if part.strip()}
    holds(named >= beat.HOOK_TOOLS)


def test_the_distribution_declares_the_script_and_the_policy_data() -> None:
    """The console script and the package data are declared, or a wheel would carry neither."""
    text = (_DIST / "pyproject.toml").read_text(encoding="utf-8")
    script = 'mikemol-hook-standing = "mikemol.hooks.entry:standing_main"'
    needed(re.search(rf"^{re.escape(script)}$", text, re.MULTILINE))
    needed(re.search(r'^"mikemol\.hooks" = \[[^\]]*"policy/standing\.rego"', text, re.MULTILINE))


def test_without_opa_the_answer_is_a_deny_naming_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A missing opa is a refusal on stdout with exit 0, never an empty allow."""
    code, out = _run(monkeypatch, capsys, "{}", tmp_path, str(tmp_path / "absent-opa"))
    That(code).equals(0)
    decision, reason = _verdict(out)
    That(decision).equals("deny")
    Having(reason).contains("(opa not on PATH)")


def test_opa_is_found_on_path_when_no_binary_is_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With OPA_BIN unset the lookup is `opa` on PATH; one set wins over it."""
    stub = tmp_path / "opa"
    stub.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    stub.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.delenv("OPA_BIN", raising=False)
    That(standing.opa_path()).equals(str(stub))
    other = tmp_path / "named"
    other.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    other.chmod(0o755)
    monkeypatch.setenv("OPA_BIN", str(other))
    That(standing.opa_path()).equals(str(other))


def test_without_a_project_the_answer_is_a_deny_naming_it(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """No project means no queue to read the facts from: refused, not a guess at the cwd."""
    code, out = _run(monkeypatch, capsys, "{}", None, _OPA)
    That(code).equals(0)
    decision, reason = _verdict(out)
    That(decision).equals("deny")
    Having(reason).contains("(CLAUDE_PROJECT_DIR is unset)")


def test_a_payload_that_is_not_json_is_a_deny_naming_the_facts_step(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A payload the facts step cannot read is refused, as the launcher refused it."""
    code, out = _run(monkeypatch, capsys, "not json", tmp_path, _OPA)
    That(code).equals(0)
    decision, reason = _verdict(out)
    That(decision).equals("deny")
    Having(reason).contains("(the facts step failed)")


def test_an_opa_that_exits_nonzero_is_a_deny_not_an_allow(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """An eval that errored says so in a deny; its empty output is never read as no decision."""
    broken = tmp_path / "broken-opa"
    broken.write_text("#!/bin/sh\nexit 3\n", encoding="utf-8")
    broken.chmod(0o755)
    code, out = _run(monkeypatch, capsys, "{}", tmp_path, str(broken))
    That(code).equals(0)
    decision, reason = _verdict(out)
    That(decision).equals("deny")
    Having(reason).contains("(opa eval failed)")


def test_a_policy_the_install_does_not_carry_is_a_deny_naming_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A wheel built without the policy refuses every call and says why, not fails open."""
    monkeypatch.setattr(standing, "POLICY_FILE", ("policy", "absent.rego"))
    code, out = _run(monkeypatch, capsys, "{}", tmp_path, _OPA)
    That(code).equals(0)
    decision, reason = _verdict(out)
    That(decision).equals("deny")
    Having(reason).contains("(no policy shipped at policy/absent.rego)")


def test_a_crash_of_the_check_is_a_deny_with_the_traceback_logged(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Any other exception ends in a deny too, and its traceback is logged rather than swallowed."""

    def boom(_text: str) -> str:
        msg = "boom"
        raise RuntimeError(msg)

    monkeypatch.setattr(standing, "decide", boom)
    with caplog.at_level(logging.ERROR):
        code, out = _run(monkeypatch, capsys, "{}", tmp_path, _OPA)
    That(code).equals(0)
    decision, reason = _verdict(out)
    That(decision).equals("deny")
    Having(reason).contains("(the check crashed, traceback on stderr)")
    That([r.getMessage() for r in caplog.records]).equals(["standing hook crashed"])
    present(caplog.records[0].exc_info)


def test_the_refusal_is_one_line_naming_its_reason() -> None:
    """The deny is one JSON line; its reason carries the cause and the fail-closed statement."""
    line = standing.refusal("because")
    needed(line.endswith("\n"))
    That(line.count("\n")).equals(1)
    decision, reason = _verdict(line)
    That(decision).equals("deny")
    Having(reason).contains("because")
    Having(reason).contains("refusing rather than failing open")
    event = cast("dict[str, dict[str, str]]", json.loads(line))["hookSpecificOutput"]
    That(event["hookEventName"]).equals("PreToolUse")


def test_the_console_entry_refuses_an_argument_before_reading_stdin(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The argv contract: a hook takes no arguments, and the refusal names the program."""
    monkeypatch.setattr(sys, "argv", ["mikemol-hook-standing", "--help"])
    That(entry.standing_main()).equals(hook_argv.EXIT_REFUSED)
    Having(capsys.readouterr().err).contains("mikemol-hook-standing")


def test_the_console_entry_runs_the_hook_when_given_no_argument(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """With no argument the entry reads stdin and answers: here a refusal, the payload unread."""
    monkeypatch.setattr(sys, "argv", ["mikemol-hook-standing"])
    monkeypatch.setattr(sys, "stdin", io.StringIO("not json"))
    monkeypatch.setenv("OPA_BIN", _OPA)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path))
    That(entry.standing_main()).equals(0)
    Having(_verdict(capsys.readouterr().out)[1]).contains("(the facts step failed)")
