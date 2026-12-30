# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The inbound-asks context hook: rows surfaced once, a reader that could not run said, no refusal.

⚑ THE READER IS FAKE, A SHELL SCRIPT UNDER `tmp_path`, and the module's own subprocess runs it, so
no test here spawns anything itself. Each witness sets the project, the temp directory and PATH
under `tmp_path`, so none reads the developer's real queues, real digests or real reader.
"""

from __future__ import annotations

import io
import json
import sys
import tempfile
from typing import TYPE_CHECKING

from mikemol.expect import Having, That, holds, needed, present

from mikemol.hooks import entry, hook_argv, inbound_asks

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

ROW = (
    "UNCLAIMED peer:W3 :: fix the thing :: mikemol-paths-forward --state /x --add "
    "Answer-peer:W3 --enables peer:W3 --caused-by peer:W3"
)
OTHER = "UNCLAIMED peer:W9 :: another :: mikemol-paths-forward --add y"
SHA256_HEX_LENGTH = 64
TIMEOUT = 20.0
SHORT = 0.3


def _project(tmp_path: Path, reader_body: str | None, *, queue: bool = True) -> Path:
    """Build a project with an optional queue file and an optional fake reader in its venv.

    Returns:
        the project directory.

    """
    project = tmp_path / "proj"
    (project / ".claude").mkdir(parents=True)
    if queue:
        (project / ".claude" / "paths-forward.json").write_text("{}", encoding="utf-8")
    if reader_body is not None:
        reader = project / ".venv" / "bin" / inbound_asks.READER
        reader.parent.mkdir(parents=True)
        reader.write_text("#!/bin/sh\n" + reader_body, encoding="utf-8")
        reader.chmod(0o755)
    return project


def _reader_of(project: Path) -> Path:
    """Locate the fake reader a project holds.

    Returns:
        the reader path.

    """
    return project / ".venv" / "bin" / inbound_asks.READER


def _env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, project: Path) -> None:
    """Point the hook at the project, an empty PATH directory and a private temp directory."""
    empty = tmp_path / "emptybin"
    empty.mkdir(exist_ok=True)
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project))
    monkeypatch.setenv("PATH", str(empty))
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "tmp"))


def _run(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    event: str | None,
    session: str = "sess-1",
    timeout: float = TIMEOUT,
) -> tuple[int, str, str]:
    """Drive main with one payload on stdin.

    Returns:
        (rc, stdout, stderr).

    """
    record: dict[str, str] = {"session_id": session}
    if event is not None:
        record["hook_event_name"] = event
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(record)))
    rc = inbound_asks.main(timeout)
    got = capsys.readouterr()
    return rc, got.out, got.err


def _envelope(out: str) -> dict[str, dict[str, str]]:
    """Parse an emitted envelope.

    Returns:
        the hookSpecificOutput record, keyed by its one outer name.

    """
    parsed: dict[str, dict[str, str]] = json.loads(out)
    return parsed


def _context(out: str) -> str:
    """Return the additionalContext of an emitted envelope.

    Returns:
        the context text.

    """
    return _envelope(out)["hookSpecificOutput"]["additionalContext"]


def test_rows_present_emit_context_with_the_rows_and_the_event_name(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The reader's rows reach the model as additionalContext under the firing event's name."""
    project = _project(tmp_path, f"printf '%s\\n' '{ROW}'\n")
    _env(tmp_path, monkeypatch, project)
    rc, out, err = _run(monkeypatch, capsys, "SessionStart")
    That((rc, err)).equals((0, ""))
    That(_envelope(out)["hookSpecificOutput"]["hookEventName"]).equals("SessionStart")
    context = _context(out)
    That(context).equals(inbound_asks.context_for(ROW))
    Having(context).contains(ROW)
    needed(context.splitlines()[-1].startswith("to claim a row"))


def test_no_rows_is_silent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A reader that prints nothing produces no output and exit 0."""
    project = _project(tmp_path, "exit 0\n")
    _env(tmp_path, monkeypatch, project)
    That(_run(monkeypatch, capsys, "SessionStart")).equals((0, "", ""))


def test_no_queue_file_is_silent_even_with_a_reader(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A repo without a loop has no census to run, and the reader is never consulted."""
    project = _project(tmp_path, f"printf '%s\\n' '{ROW}'\n", queue=False)
    _env(tmp_path, monkeypatch, project)
    That(_run(monkeypatch, capsys, "SessionStart")).equals((0, "", ""))


def test_absent_reader_says_so_and_does_not_claim_no_asks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """With neither a venv reader nor one on PATH the notice names the absence on both channels."""
    project = _project(tmp_path, None)
    _env(tmp_path, monkeypatch, project)
    rc, out, err = _run(monkeypatch, capsys, "SessionStart")
    context = _context(out)
    That(rc).equals(0)
    Having(context).contains("COULD NOT RUN")
    Having(context).contains("neither in .venv/bin nor on PATH")
    Having(context).contains("not a statement that no peer ask waits")
    That(err).equals(context + "\n")


def test_nonzero_reader_says_so_with_its_first_stderr_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A reader that exits non-zero is reported with its code and reason, not read as empty."""
    project = _project(tmp_path, "echo 'bad state' >&2\nexit 3\n")
    _env(tmp_path, monkeypatch, project)
    rc, out, err = _run(monkeypatch, capsys, "SessionStart")
    context = _context(out)
    That(rc).equals(0)
    Having(context).contains("COULD NOT RUN (exited 3: bad state)")
    Having(context).lacks("UNCLAIMED")
    needed(err.startswith("inbound: the census of peer asks COULD NOT RUN"))


def test_timeout_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A reader that outlives the bound is killed and reported, never read as empty."""
    project = _project(tmp_path, "exec /bin/sleep 30\n")
    _env(tmp_path, monkeypatch, project)
    rc, out, _ = _run(monkeypatch, capsys, "SessionStart", timeout=SHORT)
    That(rc).equals(0)
    Having(_context(out)).contains("COULD NOT RUN (timed out after 0.3 s)")


def test_the_event_filter_accepts_two_events_and_ignores_the_rest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """SessionStart and UserPromptSubmit emit; Stop, a tool event and no event are ignored."""
    project = _project(tmp_path, f"printf '%s\\n' '{ROW}'\n")
    _env(tmp_path, monkeypatch, project)
    That(inbound_asks.EVENTS).equals(("SessionStart", "UserPromptSubmit"))
    for event in ("Stop", "PreToolUse", None):
        That(_run(monkeypatch, capsys, event)).equals((0, "", ""))
    prompt = _run(monkeypatch, capsys, "UserPromptSubmit", session="fresh")
    That(_envelope(prompt[1])["hookSpecificOutput"]["hookEventName"]).equals("UserPromptSubmit")


def test_a_prompt_repeating_the_last_emission_is_silent_until_the_rows_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The flood guard: SessionStart emits, the next identical prompt does not, a change does."""
    project = _project(tmp_path, f"printf '%s\\n' '{ROW}'\n")
    _env(tmp_path, monkeypatch, project)
    needed(_run(monkeypatch, capsys, "SessionStart")[1])
    That(_run(monkeypatch, capsys, "UserPromptSubmit")).equals((0, "", ""))
    needed(_run(monkeypatch, capsys, "SessionStart")[1])
    _reader_of(project).write_text(
        f"#!/bin/sh\nprintf '%s\\n' '{ROW}' '{OTHER}'\n", encoding="utf-8"
    )
    changed = _run(monkeypatch, capsys, "UserPromptSubmit")
    Having(_context(changed[1])).contains(OTHER)


def test_a_failure_notice_is_said_once_per_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The same failure on the next prompt adds nothing; the stderr line is not repeated."""
    project = _project(tmp_path, None)
    _env(tmp_path, monkeypatch, project)
    first = _run(monkeypatch, capsys, "UserPromptSubmit")
    second = _run(monkeypatch, capsys, "UserPromptSubmit")
    needed(first[1])
    needed(first[2])
    That(second).equals((0, "", ""))


def test_main_exits_zero_and_stays_silent_on_a_garbage_payload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Unparseable and non-object payloads carry no event, so nothing is emitted."""
    project = _project(tmp_path, f"printf '%s\\n' '{ROW}'\n")
    _env(tmp_path, monkeypatch, project)
    for raw in ("not json", "[1, 2]", ""):
        monkeypatch.setattr(sys, "stdin", io.StringIO(raw))
        That(inbound_asks.main()).equals(0)
        holds(not capsys.readouterr().out)


def test_read_payload_returns_the_record_or_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    """A JSON object is returned as a record; anything else is an empty record."""
    monkeypatch.setattr(sys, "stdin", io.StringIO('{"a": 1}'))
    That(inbound_asks.read_payload()).equals({"a": 1})
    monkeypatch.setattr(sys, "stdin", io.StringIO("{"))
    That(inbound_asks.read_payload()).equals({})


def test_project_dir_prefers_the_env_and_falls_back_to_cwd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """CLAUDE_PROJECT_DIR wins; without it the working directory is the project."""
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path / "a"))
    That(inbound_asks.project_dir()).equals(tmp_path / "a")
    monkeypatch.delenv("CLAUDE_PROJECT_DIR")
    monkeypatch.chdir(tmp_path)
    That(inbound_asks.project_dir()).equals(tmp_path)


def test_find_reader_prefers_the_venv_then_path_then_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The project's venv reader is chosen over PATH; PATH is the fallback; else None."""
    project = _project(tmp_path, "exit 0\n")
    on_path = tmp_path / "pathbin"
    on_path.mkdir()
    path_reader = on_path / inbound_asks.READER
    path_reader.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    path_reader.chmod(0o755)
    monkeypatch.setenv("PATH", str(on_path))
    That(inbound_asks.find_reader(project)).equals(str(_reader_of(project)))
    bare = _project(tmp_path / "bare", None)
    That(inbound_asks.find_reader(bare)).equals(str(path_reader))
    monkeypatch.setenv("PATH", str(tmp_path / "nothing"))
    That(inbound_asks.find_reader(bare)).is_same(None)


def _pinned_interpreter(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, reader: bool) -> Path:
    """Make `sys.executable` live in a pinned `bin` that holds the reader, or does not.

    Returns:
        the pinned bin directory.

    """
    pinned = tmp_path / "pinned" / "bin"
    pinned.mkdir(parents=True)
    monkeypatch.setattr(sys, "executable", str(pinned / "python"))
    if reader:
        found = pinned / inbound_asks.READER
        found.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        found.chmod(0o755)
    return pinned


def test_find_reader_looks_beside_the_interpreter_before_the_venv_and_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W4947: a pinned hook finds its reader in its own bin, whatever PATH and the venv hold."""
    pinned = _pinned_interpreter(tmp_path, monkeypatch, reader=True)
    project = _project(tmp_path, "exit 0\n")
    monkeypatch.setenv("PATH", "/usr/bin")
    That(inbound_asks.find_reader(project)).equals(str(pinned / inbound_asks.READER))
    That(inbound_asks.find_reader(_project(tmp_path / "bare", None))).equals(
        str(pinned / inbound_asks.READER)
    )


def test_find_reader_beside_a_bin_without_one_falls_back_to_the_venv_then_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W4947: a bin with no reader changes nothing: the venv still answers, else None."""
    _pinned_interpreter(tmp_path, monkeypatch, reader=False)
    project = _project(tmp_path, "exit 0\n")
    monkeypatch.setenv("PATH", str(tmp_path / "nothing"))
    That(inbound_asks.find_reader(project)).equals(str(_reader_of(project)))
    That(inbound_asks.find_reader(_project(tmp_path / "bare", None))).is_same(None)


def test_find_reader_skips_a_non_executable_venv_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A venv file without the execute bit is not a reader."""
    project = _project(tmp_path, "exit 0\n")
    _reader_of(project).chmod(0o644)
    monkeypatch.setenv("PATH", str(tmp_path / "nothing"))
    That(inbound_asks.find_reader(project)).is_same(None)


def test_reader_argv_is_constants_plus_the_state_as_one_word(tmp_path: Path) -> None:
    """The argv is a list, the state path is one element, and nothing is shell-joined."""
    state = tmp_path / "a b" / "paths-forward.json"
    That(inbound_asks.reader_argv("/r", state)).equals(["/r", "--state", str(state), "--inbound"])


def test_run_reader_reports_ok_nonzero_timeout_and_unstartable(tmp_path: Path) -> None:
    """The four outcomes of one bounded run."""
    state = tmp_path / "s.json"
    ok = _reader_of(_project(tmp_path / "ok", "echo hi\n"))
    That(inbound_asks.run_reader(str(ok), state, TIMEOUT)).equals(("hi\n", ""))
    bad = _reader_of(_project(tmp_path / "bad", "exit 2\n"))
    That(inbound_asks.run_reader(str(bad), state, TIMEOUT)).equals((None, "exited 2"))
    slow = _reader_of(_project(tmp_path / "slow", "exec /bin/sleep 30\n"))
    That(inbound_asks.run_reader(str(slow), state, SHORT)).equals((None, "timed out after 0.3 s"))
    missing = inbound_asks.run_reader(str(tmp_path / "no-such"), state, TIMEOUT)
    That(missing[0]).is_same(None)
    needed(missing[1].startswith("could not start:"))


def test_context_for_wraps_rows_and_drops_blank_lines() -> None:
    """The heading, the non-blank rows in order, then the one claim-or-decline line."""
    lines = inbound_asks.context_for(f"{ROW}\n\n{OTHER}\n").splitlines()
    That(lines[1:3]).equals([ROW, OTHER])
    needed(lines[0].startswith("inbound: peer ask(s)"))
    That(len(lines)).equals(len((ROW, OTHER)) + 2)
    holds(not inbound_asks.context_for("\n  \n"))


def test_failure_notice_names_the_reason_and_the_manual_command() -> None:
    """The notice carries the reason, refuses the no-asks reading and names the hand command."""
    got = inbound_asks.failure_notice("why")
    Having(got).contains("(why)")
    Having(got).contains("not a statement that no peer ask waits")
    Having(got).contains("mikemol-paths-forward --state .claude/paths-forward.json --inbound")


def test_build_context_distinguishes_silent_rows_and_failure(tmp_path: Path) -> None:
    """No queue is silent, rows are context, a failing reader is a flagged notice."""
    no_queue = _project(tmp_path / "a", "echo x\n", queue=False)
    That(inbound_asks.build_context(no_queue, TIMEOUT)).equals(("", False))
    rows = _project(tmp_path / "b", "echo x\n")
    That(inbound_asks.build_context(rows, TIMEOUT)).equals((inbound_asks.context_for("x"), False))
    broken = _project(tmp_path / "c", "exit 1\n")
    That(inbound_asks.build_context(broken, TIMEOUT)).equals(
        (inbound_asks.failure_notice("exited 1"), True)
    )


def test_digest_path_is_per_session_and_refuses_an_unusable_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A safe id maps under the temp directory; empty or path-like ids map to nothing."""
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    That(inbound_asks.digest_path("abc-1")).equals(tmp_path / "mikemol-inbound-asks" / "abc-1")
    That(inbound_asks.digest_path("")).is_same(None)
    That(inbound_asks.digest_path("../x")).is_same(None)


def test_digest_of_is_stable_and_distinguishes_text() -> None:
    """Equal text hashes equal; different text hashes differently."""
    That(inbound_asks.digest_of("a")).equals(inbound_asks.digest_of("a"))
    That(inbound_asks.digest_of("a")).not_equals(inbound_asks.digest_of("b"))
    That(len(inbound_asks.digest_of("a"))).equals(SHA256_HEX_LENGTH)


def test_unchanged_since_last_records_and_compares(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first sight is new, a repeat prompt is unchanged, a repeat SessionStart is not."""
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    holds(not inbound_asks.unchanged_since_last("UserPromptSubmit", "s", "t1"))
    needed(inbound_asks.unchanged_since_last("UserPromptSubmit", "s", "t1"))
    holds(not inbound_asks.unchanged_since_last("SessionStart", "s", "t1"))
    holds(not inbound_asks.unchanged_since_last("UserPromptSubmit", "s", "t2"))
    holds(not inbound_asks.unchanged_since_last("UserPromptSubmit", "", "t2"))
    holds(not inbound_asks.unchanged_since_last("UserPromptSubmit", "", "t2"))


def test_unchanged_since_last_survives_an_unwritable_temp_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A temp directory that cannot be written means emit, never crash."""
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setattr(tempfile, "tempdir", str(blocker))
    holds(not inbound_asks.unchanged_since_last("UserPromptSubmit", "s", "t"))
    holds(not inbound_asks.unchanged_since_last("UserPromptSubmit", "s", "t"))


def test_the_console_entry_refuses_an_argument_and_runs_without_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The entry point goes through the argv contract, then runs the hook."""
    project = _project(tmp_path, f"printf '%s\\n' '{ROW}'\n")
    _env(tmp_path, monkeypatch, project)
    monkeypatch.setattr(sys, "argv", ["mikemol-hook-inbound-asks", "--help"])
    That(entry.inbound_asks_main()).equals(hook_argv.EXIT_REFUSED)
    Having(capsys.readouterr().err).contains("refusing argument(s)")
    monkeypatch.setattr(sys, "argv", ["mikemol-hook-inbound-asks"])
    monkeypatch.setattr(sys, "stdin", io.StringIO('{"hook_event_name": "SessionStart"}'))
    That(entry.inbound_asks_main()).equals(0)
    Having(_context(capsys.readouterr().out)).contains(ROW)


HELP_NEW = 'echo "usage: mikemol-paths-forward [--inbound]"\n'
HELP_OLD = 'echo "usage: mikemol-paths-forward [--add]"\n'
WIRED: dict[str, dict[str, list[dict[str, list[dict[str, str]]]]]] = {
    "hooks": {
        "SessionStart": [
            {"hooks": [{"type": "command", "command": "hooks/bin/mikemol-hook-inbound-asks"}]}
        ],
        "UserPromptSubmit": [
            {"hooks": [{"type": "command", "command": "mikemol-hook-inbound-asks"}]}
        ],
    }
}


def _settings(project: Path, record: object) -> None:
    """Write the project's settings.json."""
    (project / ".claude" / "settings.json").write_text(json.dumps(record), encoding="utf-8")


def _ready(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, help_body: str = HELP_NEW) -> Path:
    """Build a project with all three pieces present and point the hook at it.

    Returns:
        the project directory.

    """
    project = _project(tmp_path, help_body)
    _settings(project, WIRED)
    _env(tmp_path, monkeypatch, project)
    return project


def test_reader_knows_inbound_reads_the_help_once(tmp_path: Path) -> None:
    """A help naming --inbound passes; an old one, a slow one and an unstartable one say why."""
    new = _reader_of(_project(tmp_path / "new", HELP_NEW))
    That(inbound_asks.reader_knows_inbound(str(new), TIMEOUT)).equals((True, ""))
    old = _reader_of(_project(tmp_path / "old", HELP_OLD))
    knows, why = inbound_asks.reader_knows_inbound(str(old), TIMEOUT)
    holds(not knows)
    Having(why).contains("too old")
    slow = _reader_of(_project(tmp_path / "slow", "exec /bin/sleep 30\n"))
    needed(inbound_asks.reader_knows_inbound(str(slow), SHORT)[1].endswith("timed out after 0.3 s"))
    missing = inbound_asks.reader_knows_inbound(str(tmp_path / "no-such"), TIMEOUT)
    holds(not missing[0])
    Having(missing[1]).contains("could not start")


def test_commands_of_collects_commands_and_ignores_other_shapes() -> None:
    """Only string commands inside list-shaped hook entries are collected."""
    entries = [{"hooks": [{"command": "a"}, {"command": 3}, "x"]}, "y", {"hooks": "z"}]
    That(inbound_asks.commands_of(entries)).equals(["a"])
    That(inbound_asks.commands_of({"hooks": []})).equals([])
    That(inbound_asks.commands_of(None)).equals([])


def test_settings_problem_accepts_a_wired_file_and_names_each_defect(tmp_path: Path) -> None:
    """Wired is None; one event short, no hooks key, bad JSON, absent and unreadable are said."""
    project = _project(tmp_path, None)
    Having(str(inbound_asks.settings_problem(project))).contains("could not be read")
    _settings(project, WIRED)
    That(inbound_asks.settings_problem(project)).is_same(None)
    _settings(project, {"hooks": {"SessionStart": WIRED["hooks"]["SessionStart"]}})
    Having(str(inbound_asks.settings_problem(project))).contains("for UserPromptSubmit")
    _settings(project, {"other": 1})
    Having(str(inbound_asks.settings_problem(project))).contains(
        "SessionStart and UserPromptSubmit"
    )
    _settings(project, [1])
    present(inbound_asks.settings_problem(project))
    settings = project / ".claude" / "settings.json"
    settings.write_text("{", encoding="utf-8")
    Having(str(inbound_asks.settings_problem(project))).contains("not valid JSON")
    settings.unlink()
    settings.mkdir()
    Having(str(inbound_asks.settings_problem(project))).contains("could not be read")


def test_check_report_all_present_is_ok_per_piece(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Three OK lines and True when reader, queue and settings are all there."""
    project = _ready(tmp_path, monkeypatch)
    lines, ok = inbound_asks.check_report(project, TIMEOUT)
    needed(ok)
    That([line.split(":")[0] for line in lines]).equals(["OK reader", "OK queue", "OK settings"])


def test_check_report_names_each_missing_piece_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Each piece absent on its own yields exactly one MISSING line for that piece."""
    no_reader = _ready(tmp_path / "a", monkeypatch)
    _reader_of(no_reader).unlink()
    lines, ok = inbound_asks.check_report(no_reader, TIMEOUT)
    holds(not ok)
    That([line.startswith("MISSING reader") for line in lines]).equals([True, False, False])
    old = _ready(tmp_path / "b", monkeypatch, HELP_OLD)
    lines, ok = inbound_asks.check_report(old, TIMEOUT)
    holds(not ok)
    That([line.startswith("MISSING reader") for line in lines]).equals([True, False, False])
    Having(lines[0]).contains("too old")
    no_queue = _ready(tmp_path / "c", monkeypatch)
    (no_queue / ".claude" / "paths-forward.json").unlink()
    lines, ok = inbound_asks.check_report(no_queue, TIMEOUT)
    holds(not ok)
    That([line.startswith("MISSING queue") for line in lines]).equals([False, True, False])
    no_settings = _ready(tmp_path / "d", monkeypatch)
    (no_settings / ".claude" / "settings.json").write_text("{", encoding="utf-8")
    lines, ok = inbound_asks.check_report(no_settings, TIMEOUT)
    holds(not ok)
    That([line.startswith("MISSING settings") for line in lines]).equals([False, False, True])


def test_check_main_exit_codes_and_no_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """0 and three OK lines when complete; 1 when a piece is missing; nothing is written."""
    project = _ready(tmp_path, monkeypatch)
    before = sorted(tmp_path.rglob("*"))
    That(inbound_asks.check_main()).equals(0)
    That(capsys.readouterr().out.count("OK ")).equals(len(inbound_asks.EVENTS) + 1)
    That(sorted(tmp_path.rglob("*"))).equals(before)
    (project / ".claude" / "paths-forward.json").unlink()
    That(inbound_asks.check_main()).equals(1)
    Having(capsys.readouterr().out).contains("MISSING queue")


def test_the_console_entry_declares_check_and_refuses_other_arguments(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """--check reports without a payload; any other argument is refused with exit 2."""
    _ready(tmp_path, monkeypatch)
    monkeypatch.setattr(sys, "argv", ["mikemol-hook-inbound-asks", "--check"])
    monkeypatch.setattr(sys, "stdin", io.StringIO(""))
    That(entry.inbound_asks_main()).equals(0)
    Having(capsys.readouterr().out).contains("OK reader")
    monkeypatch.setattr(sys, "argv", ["mikemol-hook-inbound-asks", "--help"])
    That(entry.inbound_asks_main()).equals(hook_argv.EXIT_REFUSED)
    Having(capsys.readouterr().err).contains("its modes are --check")
