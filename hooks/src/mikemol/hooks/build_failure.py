# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""PostToolUseFailure(Bash): put a failed build's reason into context, from BuildBuddy (W829).

Every gate is a bazel build and bazel prints `Streaming build results to: <url>/invocation/<id>`,
so a failed command that ran one carries the id of the log that holds WHY it failed. Reading that
log is `mikemol-buildlog <id> --failures` (W827): the failing tests' output and the ERROR and FAILED
lines, a handful of lines out of thousands. This runs it for the model, so a build failure arrives
with its cause instead of with a request to go and find it (operator, 2026-10-06).

⚑ EXIT 2 CARRIES THE REPORT: for this event the harness feeds stderr back to the model, which is
the channel the operator named. The report is bounded (`MAX_CHARS`) and ends naming the full
command, so a long failure is never silently clipped.

⚑ FOREGROUND FAILURES ONLY, AND SAID SO: a command the harness moved to the background reports its
failure later as a task notification, which is not a failed tool call and never reaches this hook.
Those are read by id with the same command by hand, and the precommits ask for the cause themselves
through `report_main` (`mikemol-build-failure`), on the bazel line that failed.

⚑ NOTHING TO SAY IS SILENCE, A GAP IS STATED: a failed command that ran no bazel build exits 0
untouched. A failed `bazel build`, `test`, `run` or `coverage` whose output names no invocation id
(a flag error before the build started, a build run with no streaming line, a differently shaped
BuildBuddy url) exits 2 saying so (W3351), because silence there reads as 'no failure to explain'.
A failure WITH an id whose log could not be read still exits 2, naming the id and the command to
run, so an unreadable log is never mistaken for a failure with no cause. THE LIMIT: the id is found
by the `invocation/<uuid>` shape alone, so a build that prints another shape is the 'no id' report,
never a read of the wrong log.

⚑ A CRASH IS NOT A REPORT (W3351): exit 2 is the report channel and nothing else here exits 2 but
a report (or the shell mode's usage refusal, which is a different program). An exception this
module does not catch ends the interpreter with exit 1, which the harness shows as a hook error and
does not feed back as a build's cause. The two are pinned apart by `EXIT_FEEDBACK` and
`EXIT_CRASH`.

CONSUMED BY: the `mikemol-hook-build-failure` and `mikemol-build-failure` console scripts.
"""

import json
import os
import re
import sys
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import TextIO

from mikemol.hooks import runproc, tool_path
from mikemol.hooks.payload import as_record, text_of

BUILDLOG_ENV = "BUILDLOG_BIN"
BUILDLOG = "mikemol-buildlog"
PATHSFORWARD_ENV = "PATHSFORWARD_BIN"
PATHSFORWARD = "mikemol-paths-forward"
STATE_RELATIVE = Path(".claude") / "paths-forward.json"
NOTE_CHARS = 1_200
FAILURE_EVENT_TOOL = "Bash"
EXIT_FEEDBACK = 2
EXIT_CRASH = 1
EXIT_USAGE = 2
MAX_CHARS = 6_000
READ_TIMEOUT_S = 45
FALLBACK_TAIL = "40"
STDIN_FD = 0
_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
INVOCATION = re.compile(rf"invocation/({_UUID})")
# A bazel command word that builds: `bazel [startup flags] build|test|run|coverage ...`, at the
# start of a command or after a shell separator, path prefix allowed (`./bazel`, `/usr/bin/bazel`).
BAZEL_BUILD = re.compile(
    r"(?:^|[\s;&|(])(?:\S*/)?bazel(?:\s+\S+)*?\s+(?:build|test|run|coverage)(?:\s|$)"
)
NO_ID = (
    "build-failure: no BuildBuddy invocation id in the output of this failed bazel command "
    "(no `invocation/<uuid>` line), so there is no log to read; its cause is in the output above.\n"
)


def invocation_ids(text: str) -> list[str]:
    """Return the BuildBuddy invocation ids named in `text`, each once, in order of appearance.

    Returns:
        the ids; empty when the text names none.

    """
    seen: list[str] = []
    for found in INVOCATION.finditer(text):
        found_id = found.string[found.start(1) : found.end(1)]
        if found_id not in seen:
            seen.append(found_id)
    return seen


def run_reader(argv: Sequence[str]) -> str | None:
    """Run the log reader and return its stdout.

    Returns:
        stdout when it exited 0, None when it could not run, timed out or exited non-zero.

    """
    try:
        done = runproc.run(list(argv), timeout=READ_TIMEOUT_S)
    except (OSError, runproc.TimeoutExpired):
        return None
    return done.stdout if done.returncode == 0 else None


def bounded(text: str, command: str) -> str:
    """Cap the report at MAX_CHARS, saying how to read the rest.

    Returns:
        `text` when it fits, else its head and a line naming `command`.

    """
    if len(text) <= MAX_CHARS:
        return text
    return f"{text[:MAX_CHARS]}\n... (truncated; the whole log: {command} --all)\n"


def report_for(
    text: str,
    root: Path,
    env: Mapping[str, str],
    run: Callable[[Sequence[str]], str | None],
) -> str | None:
    """Build the failure report for a failed command's output, or None when it ran no build.

    ⚑ THE LAST ID IS THE FAILED BUILD: a gate prints one per bazel run, in order, and the run that
    failed is the one it stopped at. The failures view is tried first; a log with none in that
    shape falls back to its last lines, so a failure is never reported as an empty section.

    Returns:
        the report text, or None when `text` names no invocation.

    """
    ids = invocation_ids(text)
    if not ids:
        return None
    invoked = ids[-1]
    command = f"{BUILDLOG} {invoked}"
    reader = tool_path.find(BUILDLOG, BUILDLOG_ENV, root, env)
    if reader is None:
        return f"build-failure: invocation {invoked} failed; {BUILDLOG} not found. Run: {command}\n"
    picked = run([str(reader), invoked, "--failures"])
    if picked is None:
        return f"build-failure: invocation {invoked}'s log could not be read. Run: {command}\n"
    if not picked.strip():
        picked = run([str(reader), invoked, "--tail", FALLBACK_TAIL]) or ""
    head = f"build-failure: invocation {invoked} (from BuildBuddy, {command} --failures)\n"
    return head + bounded(picked, command)


def note_gate_card(
    report: str,
    root: Path,
    env: Mapping[str, str],
    run_cli: Callable[[Sequence[str]], str | None],
) -> None:
    """Append the pulled report to the repo's OPEN gate card, if it has one (W830).

    ⚑ THE HOOK NEVER WRITES THE QUEUE. The queue's one writer is `mikemol-paths-forward`, which
    owns the lock and the card-finding by title; this only calls its `--gate-note`, which appends
    to a card that is already open and does nothing otherwise. A repo with no queue file, or no
    reader installed, is skipped silently: the report already reached the model, and this is only
    where the cause is kept for the next session.

    ⚑ BOUNDED, because the evidence rides in every payload that names the card.
    """
    state = root / STATE_RELATIVE
    cli = tool_path.find(PATHSFORWARD, PATHSFORWARD_ENV, root, env) if state.is_file() else None
    if cli is not None:
        run_cli([str(cli), "--state", str(state), "--gate-note", report[:NOTE_CHARS]])


def ran_a_bazel_build(record: Mapping[str, object]) -> bool:
    """Say whether the failed Bash command was a bazel build, test, run or coverage.

    Returns:
        True when its command text has a `bazel ... build|test|run|coverage` word run.

    """
    command = text_of(as_record(record.get("tool_input")).get("command"))
    return BAZEL_BUILD.search(command) is not None


def run(
    record: Mapping[str, object],
    env: Mapping[str, str],
    reader: Callable[[Sequence[str]], str | None],
    err: TextIO,
) -> int:
    """Feed a failed Bash command's build log back to the model, if it ran a build.

    Returns:
        EXIT_FEEDBACK with the report on `err`, or 0 when there is nothing to add. A failed bazel
        build that named no invocation id is a report too: NO_ID, so its silence is not read as a
        failure with nothing to explain.

    """
    if text_of(record.get("tool_name")) != FAILURE_EVENT_TOOL:
        return 0
    text = text_of(record.get("error")) or text_of(record.get("tool_response"))
    root = Path(env.get("CLAUDE_PROJECT_DIR") or Path.cwd())
    report = report_for(text, root, env, reader)
    if report is None:
        if not ran_a_bazel_build(record):
            return 0
        err.write(NO_ID)
        return EXIT_FEEDBACK
    err.write(report)
    note_gate_card(report, root, env, reader)
    return EXIT_FEEDBACK


def _stdin_text() -> str:
    """Read all of stdin as text, once, from its file descriptor.

    Returns:
        what was sent, undecodable bytes replaced.

    """
    with open(STDIN_FD, encoding="utf-8", errors="replace", closefd=False) as stream:
        return stream.read()


def report_main(
    argv: Sequence[str] | None = None,
    read_stdin: Callable[[], str] = _stdin_text,
) -> int:
    """Read a failed build's raw output on stdin and print its cause: the precommit's one call.

    ⚑ THE GATE'S OWN FAILURES NEVER REACH THE FAILURE HOOK (operator, 2026-10-06): a commit runs
    as a background task and fails later as a notification, not as a failed tool call. So the
    precommit asks for the cause itself, on each bazel line that can fail:
    `bazel ... || { mikemol-build-failure <log; false; }`. (Not `cmd || report && false`, which
    shell reads as `(cmd || report) && false` and so fails a passing command.)

    Returns:
        0 with the report on stdout, 1 when the output named no build (nothing printed), 2 for any
        argument (this takes none).

    """
    args = list(sys.argv[1:] if argv is None else argv)
    if args:
        sys.stderr.write("usage: mikemol-build-failure < build-output   (no arguments)\n")
        return EXIT_USAGE
    root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path.cwd())
    report = report_for(read_stdin(), root, dict(os.environ), run_reader)
    if report is None:
        return 1
    sys.stdout.write(report)
    return 0


def main() -> int:
    """Read the PostToolUseFailure payload on stdin and report the failed build's cause.

    An unreadable payload says nothing: a context hook has nothing to refuse.

    Returns:
        the exit code from `run`, or 0.

    """
    try:
        raw: object = json.load(sys.stdin)
    except ValueError:
        return 0
    return run(as_record(raw), dict(os.environ), run_reader, sys.stderr)
