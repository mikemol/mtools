# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for the watchdog's exit: every way out sends armed=0 and frees its pid (W1581)."""

from __future__ import annotations

import json
import shutil
import stat
from typing import TYPE_CHECKING, cast

import pytest
from mikemol.expect import Having, That, holds

from mikemol.hooks import watchdog

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path


def _argv(tmp_path: Path) -> list[str]:
    # A state file under tmp_path and a writer that answers the ready count.
    writer = tmp_path / "writer"
    writer.write_text("#!/bin/sh\necho 0\n", encoding="utf-8")
    writer.chmod(writer.stat().st_mode | stat.S_IXUSR)
    return ["--state", str(tmp_path / ".claude" / "q.json"), "--writer", str(writer)]


def _store(monkeypatch: pytest.MonkeyPatch) -> None:
    # Name a store so the publisher builds a real command, which the recorder then catches.
    monkeypatch.setenv("MIKEMOL_OTLP_BIN", "/bin/otlp")
    monkeypatch.setenv("MIKEMOL_ENDPOINTS", "/e")


def _value(command: Sequence[str]) -> str:
    return command[command.index("--value") + 1]


def _idle(*_args: object) -> int:
    return watchdog.EXIT_IDLE


def _parent_gone(*_args: object) -> int:
    return 0


def _crash(*_args: object) -> int:
    msg = "boom"
    raise RuntimeError(msg)


def test_exit_eight_sends_armed_zero_where_the_rule_would_read_one_for_five_minutes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The series ends at 0 the moment the watchdog goes, naming the repo."""
    _store(monkeypatch)
    monkeypatch.setattr(watchdog, "watch", _idle)
    sent: list[Sequence[str]] = []
    That(watchdog.main(_argv(tmp_path), sent.append)).equals(watchdog.EXIT_IDLE)
    That([_value(c) for c in sent]).equals([watchdog.ARMED_DOWN])
    Having(sent[0]).contains(f"repo={tmp_path.name}")


def test_an_exception_in_the_watch_still_sends_the_zero_and_removes_the_pid_file(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The finally covers a crash: the zero is sent and the pid file is gone as the error leaves."""
    _store(monkeypatch)
    monkeypatch.setattr(watchdog, "watch", _crash)
    sent: list[Sequence[str]] = []
    with pytest.raises(RuntimeError, match="boom"):
        watchdog.main(_argv(tmp_path), sent.append)
    That([_value(c) for c in sent]).equals([watchdog.ARMED_DOWN])
    holds(not watchdog.pidfile_of(tmp_path / ".git").exists())


def test_a_watch_that_ends_because_the_parent_went_still_sends_the_zero(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Exit 0 is an exit too: the session is gone, so the watchdog is no longer armed."""
    _store(monkeypatch)
    monkeypatch.setattr(watchdog, "watch", _parent_gone)
    sent: list[Sequence[str]] = []
    That(watchdog.main(_argv(tmp_path), sent.append)).equals(0)
    That([_value(c) for c in sent]).equals([watchdog.ARMED_DOWN])


def test_with_no_store_named_the_exit_sends_nothing_and_raises_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The publisher is best effort: with nowhere to send, a zero is not spawned."""
    monkeypatch.setenv("HOME", str(tmp_path))
    sent: list[Sequence[str]] = []
    watchdog.armed_publisher({}, tmp_path.name, sent.append, watchdog.ARMED_DOWN)()
    holds(not sent)


def _no_writer_on_path(_name: str) -> None:
    return None


def _last(tmp_path: Path) -> dict[str, object]:
    kept = tmp_path / ".git" / "mtools" / watchdog.LAST_NAME
    return cast("dict[str, object]", json.loads(kept.read_text(encoding="utf-8")))


def test_exit_eight_leaves_the_wake_explained_with_the_exact_restart_command(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """watchdog.last says exit 8 is the wake and not a failure, and spells the restart."""
    _store(monkeypatch)
    monkeypatch.setattr(watchdog, "watch", _idle)
    argv = _argv(tmp_path)
    That(watchdog.main(argv, lambda _c: None)).equals(watchdog.EXIT_IDLE)
    kept = _last(tmp_path)
    text = str(kept["text"])
    That(kept["code"]).equals(watchdog.EXIT_IDLE)
    Having(text).contains("WAKE, not a failure")
    Having(text).contains(f"--state {argv[1]} --writer {argv[3]}")


def test_exit_seven_says_it_cannot_run_and_what_to_fix(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """No writer found, and a window that is not one, each leave the CANNOT RUN wording."""
    monkeypatch.setattr(shutil, "which", _no_writer_on_path)
    state = ["--state", str(tmp_path / ".claude" / "q.json")]
    That(watchdog.main(state, lambda _c: None)).equals(watchdog.EXIT_CANNOT_RUN)
    kept = _last(tmp_path)
    That(kept["code"]).equals(watchdog.EXIT_CANNOT_RUN)
    Having(str(kept["text"])).contains("CANNOT RUN")
    Having(str(kept["text"])).contains("--min-fire-s")
    (tmp_path / ".git" / "mtools" / watchdog.LAST_NAME).unlink()
    bad = [*_argv(tmp_path), "--min-fire-s", "9", "--max-fire-s", "5"]
    That(watchdog.main(bad, lambda _c: None)).equals(watchdog.EXIT_CANNOT_RUN)
    Having(str(_last(tmp_path)["text"])).contains("CANNOT RUN")


def test_a_parent_that_went_away_leaves_nothing_to_explain(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Exit 0 is not a wake and not a failure, so no file is written."""
    _store(monkeypatch)
    monkeypatch.setattr(watchdog, "watch", _parent_gone)
    That(watchdog.main(_argv(tmp_path), lambda _c: None)).equals(0)
    holds(not (tmp_path / ".git" / "mtools" / watchdog.LAST_NAME).exists())
