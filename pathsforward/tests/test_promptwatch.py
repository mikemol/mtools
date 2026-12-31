# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""--tick-open says when the canonical loop prompt changed since the last tick (W1524)."""

import json
import os
from pathlib import Path

import pytest
from mikemol.expect import Having, That, holds, needed, present

from mikemol.pathsforward import cli, promptwatch


def _files(tmp_path: Path) -> tuple[Path, Path]:
    return tmp_path / "loop-prompt.md", tmp_path / "git" / "mtools" / "loop-prompt.seen"


def test_an_absent_prompt_says_nothing_and_records_nothing(tmp_path: Path) -> None:
    """A repo with no canonical prompt has nothing to watch."""
    prompt, seen = _files(tmp_path)
    That(promptwatch.notice(prompt, seen)).equals([])
    holds(not seen.exists())


def test_the_first_reading_is_recorded_and_said_once(tmp_path: Path) -> None:
    """With no earlier text there is nothing to diff."""
    prompt, seen = _files(tmp_path)
    prompt.write_text("rule one\n", encoding="utf-8")
    first = promptwatch.notice(prompt, seen)
    That(len(first)).equals(1)
    needed(first[0].startswith("canonical loop prompt: first reading recorded"))
    That(promptwatch.notice(prompt, seen)).equals([])


def test_a_changed_prompt_names_the_lines_added_and_removed(tmp_path: Path) -> None:
    """The notice is the difference, so the reader need not find it."""
    prompt, seen = _files(tmp_path)
    prompt.write_text("rule one\nrule two\n", encoding="utf-8")
    promptwatch.notice(prompt, seen)
    prompt.write_text("rule one\nrule three\n", encoding="utf-8")
    got = promptwatch.notice(prompt, seen)
    needed(got[0].startswith("canonical loop prompt changed since your last tick (2 lines)"))
    That(got[1:]).equals(["  -rule two", "  +rule three"])


def test_a_change_repeats_until_it_is_acknowledged(tmp_path: Path) -> None:
    """Printing the lines is not a reading: every tick says them until --prompt-ack (W1563)."""
    prompt, seen = _files(tmp_path)
    prompt.write_text("a\n", encoding="utf-8")
    promptwatch.notice(prompt, seen)
    prompt.write_text("b\n", encoding="utf-8")
    first = promptwatch.notice(prompt, seen)
    first = needed(first)
    needed(first[0].endswith("then run --prompt-ack"))
    That(promptwatch.notice(prompt, seen)).equals(first)
    present(promptwatch.acknowledge(prompt, seen))
    That(promptwatch.notice(prompt, seen)).equals([])


def test_a_long_change_lists_a_few_lines_and_counts_the_rest(tmp_path: Path) -> None:
    """A rewrite does not flood the opening output."""
    prompt, seen = _files(tmp_path)
    prompt.write_text("old\n", encoding="utf-8")
    promptwatch.notice(prompt, seen)
    prompt.write_text("".join(f"line {n}\n" for n in range(promptwatch.SHOWN + 5)), "utf-8")
    got = promptwatch.notice(prompt, seen)
    That(len(got)).equals(promptwatch.SHOWN + 2)
    needed(got[-1].startswith("  ... and "))


def test_tick_open_prints_the_notice_from_the_prompt_above_the_repo(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The canonical file lives in the directory above the repo, as it does under ~/github."""
    canonical = tmp_path / ".claude" / promptwatch.PROMPT_NAME
    canonical.parent.mkdir()
    canonical.write_text("rule one\n", encoding="utf-8")
    state = tmp_path / "myrepo" / ".claude" / "paths-forward.json"
    state.parent.mkdir(parents=True)
    root = str(tmp_path / "myrepo")
    doc: dict[str, object] = {"counter": 0, "waypoints": [], "project_root": root}
    state.write_text(json.dumps(doc), encoding="utf-8")
    That(cli.main(["--state", str(state), "--tick-open", "tester"])).equals(0)
    Having(capsys.readouterr().out).contains("canonical loop prompt: first reading recorded")
    canonical.write_text("rule two\n", encoding="utf-8")
    cli.main(["--state", str(state), "--unlock", "tester"])
    capsys.readouterr()
    That(cli.main(["--state", str(state), "--tick-open", "tester"])).equals(0)
    Having(capsys.readouterr().out).contains("canonical loop prompt changed since your last tick")


def test_an_acknowledgement_records_the_prompt_as_read_and_counts_its_lines(tmp_path: Path) -> None:
    """After it, the prompt as it stands is the reading the next notice compares against."""
    prompt, seen = _files(tmp_path)
    prompt.write_text("a\nb\n", encoding="utf-8")
    That(promptwatch.acknowledge(prompt, seen)).equals(len(("a", "b")))
    That(seen.read_text(encoding="utf-8")).equals("a\nb\n")
    That(promptwatch.notice(prompt, seen)).equals([])


def test_an_acknowledgement_of_no_prompt_or_of_a_record_that_did_not_take_is_none(
    tmp_path: Path,
) -> None:
    """It claims nothing it cannot read back."""
    prompt, seen = _files(tmp_path)
    That(promptwatch.acknowledge(prompt, seen)).is_same(None)
    prompt.write_text("a\n", encoding="utf-8")
    blocker = tmp_path / "blocker"
    blocker.write_text("a file where the directory should be", encoding="utf-8")
    That(promptwatch.acknowledge(prompt, blocker / "loop-prompt.seen")).is_same(None)


def test_a_readable_record_that_still_holds_the_old_reading_is_not_an_acknowledgement(
    tmp_path: Path,
) -> None:
    """A write that failed leaves a record that reads back, but not as this prompt."""
    prompt, seen = _files(tmp_path)
    prompt.write_text("a\nb\n", encoding="utf-8")
    seen.parent.mkdir(parents=True)
    seen.write_text("an older reading\n", encoding="utf-8")
    seen.with_name(f"{seen.name}.{os.getpid()}.tmp").mkdir()
    That(promptwatch.acknowledge(prompt, seen)).is_same(None)
    That(seen.read_text(encoding="utf-8")).equals("an older reading\n")


def test_the_prompt_ack_flag_records_the_reading_beside_the_git_directory(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The session says it read the prompt, by name, and the record is where the notice looks."""
    canonical = tmp_path / ".claude" / promptwatch.PROMPT_NAME
    canonical.parent.mkdir()
    canonical.write_text("rule one\n", encoding="utf-8")
    state = tmp_path / "myrepo" / ".claude" / "paths-forward.json"
    state.parent.mkdir(parents=True)
    root = str(tmp_path / "myrepo")
    doc: dict[str, object] = {"counter": 0, "waypoints": [], "project_root": root}
    state.write_text(json.dumps(doc), encoding="utf-8")
    That(cli.main(["--state", str(state), "--prompt-ack"])).equals(0)
    Having(capsys.readouterr().out).contains("loop prompt acknowledged")
    seen = tmp_path / "myrepo" / ".git" / "mtools" / promptwatch.SEEN_NAME
    That(seen.read_text(encoding="utf-8")).equals("rule one\n")
    canonical.unlink()
    That(cli.main(["--state", str(state), "--prompt-ack"])).not_equals(0)
