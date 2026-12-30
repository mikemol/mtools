# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The git log is asked for in UTC ISO stamps, and `--git-repo` feeds `--intents` from it (W1934).

⚑ THE QUESTION IS A VALUE (`command`, `child_env`), READ WITHOUT RUNNING GIT; the one run is the
failing one, a path that is no repository, which must give None and not a partial log.
"""

import io
import json
import shutil
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import NoReturn, cast

import pytest
from mikemol.expect import Having, That
from mikemol.procrun.proc import TimeoutExpired

from mikemol.transcriptstruct import cli, gitlog, intents

_US = "\x1f"
_RS = "\x1e"
_SECONDS = 60
_ONE_CALL = 1
Doc = dict[str, object]


def test_the_question_names_the_repo_utc_iso_stamps_and_the_trailer_records(
    tmp_path: Path,
) -> None:
    """The argv holds the repository and the format; the environment is UTC."""
    argv = gitlog.command("/usr/bin/git", tmp_path)
    That(argv[:3]).equals(["/usr/bin/git", "-C", str(tmp_path)])
    Having(argv).contains("--format=%H%x1f%cd%x1f%B%x1e")
    Having(argv).contains("--date=format-local:%Y-%m-%dT%H:%M:%SZ")
    That(gitlog.child_env()["TZ"]).equals("UTC")


def test_a_path_that_is_no_repository_reads_as_no_log(tmp_path: Path) -> None:
    """Asking git about a path that is no repository gives None, never a partial log."""
    That(gitlog.read(tmp_path / "absent")).is_same(None)


@pytest.mark.parametrize(
    "failure",
    [OSError("no exec"), TimeoutExpired(["git"], _SECONDS)],
    ids=["os-error", "timeout"],
)
def test_a_git_that_cannot_run_or_outlasts_its_limit_reads_as_no_log(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure: Exception
) -> None:
    """A git that cannot be started or outlasts its limit gives None, never a partial log."""
    calls: list[Sequence[str]] = []

    def found(_name: str) -> str:
        return "/usr/bin/git"

    def broken(argv: Sequence[str], **_kwargs: Mapping[str, str] | float) -> NoReturn:
        calls.append(argv)
        raise failure

    monkeypatch.setattr(shutil, "which", found)
    monkeypatch.setattr(gitlog, "capture", broken)
    That(gitlog.read(tmp_path)).is_same(None)
    That(len(calls)).equals(_ONE_CALL)


def _state_of(text: str) -> object:
    return cast("Doc", json.loads(text.splitlines()[0]))["state"]


def test_git_repo_feeds_the_intents_mode_and_a_log_file_wins_over_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The trailers come from the repository's log; `--git-log`, when given, is read instead."""
    asked: list[Path] = []

    def fake(repo: Path) -> str | None:
        asked.append(repo)
        return f"aaa{_US}2026-10-30T09:00:00Z{_US}x\n\nWaypoint: W7\n{_RS}"

    monkeypatch.setattr(cli, "read_git_log", fake)
    project = tmp_path / "-home-someone-github-mtools"
    project.mkdir()
    transcript = project / "abc.jsonl"
    message: Doc = {
        "role": "assistant",
        "content": [{"type": "text", "text": "I still need to land W7."}],
    }
    record: Doc = {
        "type": "assistant",
        "uuid": "u1",
        "timestamp": "2026-10-30T08:00:00.000Z",
        "message": message,
    }
    transcript.write_text(json.dumps(record) + "\n", encoding="utf-8")
    queue = tmp_path / "queue.json"
    card: Doc = {"symbol": "W7", "status": "ready"}
    doc: Doc = {"waypoints": [card]}
    queue.write_text(json.dumps(doc), encoding="utf-8")
    args = [str(transcript), "--intents", "--queue", str(queue), "--bound", "2026-10-30T12:00:00Z"]
    out = io.StringIO()
    That(cli.main([*args, "--git-repo", str(tmp_path)], out)).equals(0)
    That(asked).equals([tmp_path])
    That(_state_of(out.getvalue())).equals(intents.LANDED)
    empty = tmp_path / "empty.log"
    empty.write_text("", encoding="utf-8")
    out = io.StringIO()
    That(cli.main([*args, "--git-repo", str(tmp_path), "--git-log", str(empty)], out)).equals(0)
    That(asked).equals([tmp_path])
    That(_state_of(out.getvalue())).equals(intents.MISSED)
