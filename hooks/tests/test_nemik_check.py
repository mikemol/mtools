# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The nemik-check context hook: a stored result's rows for this repo, its age, no computation.

⚑ THE PROMPT NEVER COMPUTES (W4342). No witness here lets the hook run a reader: the result is
written straight into the store the way a refresh would leave it, and the detached start is a
recorder handed to `main`. Each witness sets the project and the temp directory under `tmp_path`,
so none reads the developer's real queues or real store. The project's basename is the repo the
hook reports on. The one witness that runs a reader runs it in `nemik_refresh`, in a thread, to
show the hook returning while a reader is still held.
"""

from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import threading
from dataclasses import dataclass
from typing import TYPE_CHECKING

from mikemol.expect import Having, That, holds, instance, needed

from mikemol.hooks import entry, hook_argv, nemik_check, nemik_refresh, nemik_store

if TYPE_CHECKING:
    from collections.abc import Sequence
    from pathlib import Path

    import pytest

REPO = "myrepo"
HEADER = f"OK        {REPO}"
WARN = "  Warning   W7     blocked_on names a waypoint that has already landed: trim it"
WARN2 = "  Warning   --     more than one working card: keep one, return the others to ready"
NEWROW = "  Warning   W99    a row that appeared between two prompts"
VIOL = "  VIOLATES  W9     a blocked waypoint must carry blockedOn and blockedKind"
OTHER_ROW = "  Warning   W1     another repo's row that must never reach this session"
REPORT = (
    f"provenance: nemik abc123\nprovenance: queue myrepo uncommitted\n"
    f"OK        alpha\n{OTHER_ROW}\n"
    f"{HEADER}\n{WARN}\n{WARN2}\nOK        omega\n{OTHER_ROW}\n"
)
SHA256_HEX_LENGTH = 64
T0 = 1_700_000_000.0
FENCE_BODY = 'while [ "$#" -gt 0 ] && [ "$1" != "--" ]; do shift; done\nshift\nexec "$@"\n'


class _Starts:
    """A recorder for the detached refresh the hook starts."""

    def __init__(self, *, refuse: bool = False) -> None:
        """Record starts; with `refuse`, fail them as a host that cannot spawn would."""
        self.argvs: list[list[str]] = []
        self.refuse = refuse

    def __call__(self, argv: Sequence[str]) -> None:
        """Record one start, or refuse it.

        Raises:
            OSError: when constructed to refuse, as a host that cannot spawn does.

        """
        if self.refuse:
            raise OSError
        self.argvs.append(list(argv))


def _script(path: Path, body: str) -> Path:
    """Write an executable shell script at `path`.

    Returns:
        the path.

    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    path.chmod(0o755)
    return path


def _setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Build the project with a queue file and point the temp directory under `tmp_path`.

    Returns:
        the project directory, whose basename is REPO.

    """
    project = tmp_path / "fleet" / REPO
    (project / ".claude").mkdir(parents=True)
    (project / ".claude" / "paths-forward.json").write_text("{}", encoding="utf-8")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(project))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "tmp"))
    return project


def _store(project: Path, output: str = REPORT, *, why: str = "", stale: bool = False) -> None:
    """Store a result the way a refresh leaves it, current or behind the queues.

    A non-empty `why` stores a failure; otherwise the output is stored. The result is made at T0;
    the hook's clock in these witnesses is whatever the test passes.
    """
    queues: nemik_store.Signature = instance(nemik_store.queue_signature(project.parent), dict)
    if stale:
        queues[REPO] = [0, 0, 0]
    stored: nemik_store.Result
    if why:
        stored = nemik_store.Failed(T0, queues, why, cpu_s=2.0)
    else:
        stored = nemik_store.Fresh(T0, queues, output, cpu_s=2.0)
    needed(nemik_store.write_stored(stored, project.parent))


def _run(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    event: str | None,
    starts: _Starts,
    session: str = "sess-1",
) -> tuple[int, str, str]:
    """Drive main with one payload on stdin.

    Returns:
        (rc, stdout, stderr).

    """
    record: dict[str, str] = {"session_id": session}
    if event is not None:
        record["hook_event_name"] = event
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(record)))
    rc = nemik_check.main(starts)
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


def test_this_repos_rows_are_quoted_with_the_result_age_and_neighbours_rows_are_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The stored rows under this repo's header reach the model, with when they were made."""
    _store(_setup(tmp_path, monkeypatch))
    starts = _Starts()
    rc, out, err = _run(monkeypatch, capsys, "SessionStart", starts)
    That((rc, err)).equals((0, ""))
    That(_envelope(out)["hookSpecificOutput"]["hookEventName"]).equals("SessionStart")
    context = _context(out)
    Having(context).contains(WARN)
    Having(context).contains(WARN2)
    Having(context).lacks(OTHER_ROW)
    Having(context).lacks("alpha")
    Having(context).lacks("omega")
    Having(context).lacks("provenance")
    Having(context).contains("A Warning is not cosmetic")
    Having(context).contains("the stored result is as of 2023-11-14T22:13:20Z")
    Having(context).contains("old.")
    Having(context).lacks("STALE")
    That(starts.argvs).equals([])


def test_a_current_clean_result_is_silent_and_starts_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A header with no indented row beneath it, current, produces no output and no refresh."""
    _store(_setup(tmp_path, monkeypatch), f"provenance: x\n{HEADER}\nOK        zeta\n{OTHER_ROW}\n")
    starts = _Starts()
    That(_run(monkeypatch, capsys, "SessionStart", starts)).equals((0, "", ""))
    That(starts.argvs).equals([])


def test_a_repo_absent_from_the_stored_output_is_silent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A stored result that does not mention this repo says nothing about it."""
    _store(_setup(tmp_path, monkeypatch), f"OK        alpha\n{OTHER_ROW}\n")
    That(_run(monkeypatch, capsys, "SessionStart", _Starts())).equals((0, "", ""))


def test_violates_rows_and_header_are_quoted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A VIOLATES header and VIOLATES rows are handed over like warnings."""
    header = f"VIOLATES  {REPO}"
    _store(_setup(tmp_path, monkeypatch), f"{header}\n{VIOL}\n")
    context = _context(_run(monkeypatch, capsys, "UserPromptSubmit", _Starts())[1])
    Having(context).contains(header)
    Having(context).contains(VIOL)


def test_no_stored_result_is_said_as_unknown_and_starts_one_detached_refresh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """With nothing stored the notice says UNKNOWN, not clean, on both channels; a run starts."""
    project = _setup(tmp_path, monkeypatch)
    starts = _Starts()
    rc, out, err = _run(monkeypatch, capsys, "SessionStart", starts)
    context = _context(out)
    That(rc).equals(0)
    Having(context).contains("no stored `nemik-check` result exists yet")
    Having(context).contains("UNKNOWN, not clean")
    Having(context).contains("a background run was started")
    Having(context).contains("(no result has been stored)")
    That(err).equals(context + "\n")
    That(starts.argvs).equals([nemik_refresh.refresh_argv(project.parent, "sess-1")])


def test_a_project_inside_the_fleet_reads_its_parent_as_the_root(tmp_path: Path) -> None:
    """A repo's children hold no queues, so the fleet root is its parent, as it always was."""
    project = tmp_path / "fleet" / REPO
    (project / "sub" / ".claude").mkdir(parents=True)
    own = project / ".claude" / "paths-forward.json"
    own.parent.mkdir()
    own.write_text("{}", encoding="utf-8")
    That(nemik_check.fleet_root(project)).equals(nemik_check.Root(project.parent))


@dataclass(frozen=True)
class _Listed:
    """A listed child of a project, as `os.scandir` would hand it over."""

    name: str
    link: bool

    def is_symlink(self) -> bool:
        """Say whether the listing reports a link.

        Returns:
            the flag the test set.

        """
        return self.link


def test_a_repo_with_a_bazel_link_holding_a_queue_still_reads_its_parent_as_the_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W4979, nemik's fault: a `bazel-<repo>` link reached a queue and made a repo a fleet."""
    project = tmp_path / "fleet" / REPO
    for held in (project, project / f"bazel-{REPO}"):
        (held / ".claude").mkdir(parents=True)
        (held / ".claude" / "paths-forward.json").write_text("{}", encoding="utf-8")
    children = [_Listed(".claude", link=False), _Listed(f"bazel-{REPO}", link=True)]

    def listing(_root: object) -> list[_Listed]:
        return children

    monkeypatch.setattr("os.scandir", listing)
    That(nemik_check.fleet_root(project)).equals(nemik_check.Root(project.parent))


def test_a_repo_with_a_dot_folder_holding_a_queue_still_reads_its_parent_as_the_root(
    tmp_path: Path,
) -> None:
    """W4979: a dot folder under a repo holds a queue by reach, so it makes no fleet of the repo."""
    project = tmp_path / "fleet" / REPO
    for held in (project, project / ".worktrees"):
        (held / ".claude").mkdir(parents=True)
        (held / ".claude" / "paths-forward.json").write_text("{}", encoding="utf-8")
    That(nemik_check.fleet_root(project)).equals(nemik_check.Root(project.parent))


def test_a_finished_result_with_a_later_failure_is_quoted_with_the_failure_beside_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """W4874: an older finished result is not read as clean while a later run failed over it."""
    project = _setup(tmp_path, monkeypatch)
    queues: nemik_store.Signature = instance(nemik_store.queue_signature(project.parent), dict)
    failure = nemik_store.Failure(T0 + 60, "sess-9", "exited 3")
    kept = nemik_store.Fresh(T0, queues, REPORT, cpu_s=2.0, failure=failure)
    needed(nemik_store.write_stored(kept, project.parent))
    context = _context(_run(monkeypatch, capsys, "UserPromptSubmit", _Starts())[1])
    Having(context).contains(WARN)
    Having(context).contains("a later run by session sess-9 FAILED at ")
    Having(context).contains("exited 3")


def test_a_finished_result_with_a_later_failure_and_no_rows_for_this_repo_is_not_silent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """W4874: the failure is said even when the kept result has nothing to say about this repo."""
    project = _setup(tmp_path, monkeypatch)
    queues: nemik_store.Signature = instance(nemik_store.queue_signature(project.parent), dict)
    failure = nemik_store.Failure(T0 + 60, "", "killed by SIGXCPU")
    kept = nemik_store.Fresh(T0, queues, f"OK        {REPO}\n", cpu_s=2.0, failure=failure)
    needed(nemik_store.write_stored(kept, project.parent))
    context = _context(_run(monkeypatch, capsys, "UserPromptSubmit", _Starts())[1])
    Having(context).contains("a later run FAILED at ")
    Having(context).contains("killed by SIGXCPU")


def test_a_project_that_cannot_be_listed_is_undecided_and_not_a_guessed_parent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A wrong-fleet guess is worse than none: the session is told the fleet is undecided."""
    absent = tmp_path / "absent"
    decided = nemik_check.fleet_root(absent)
    decided = instance(decided, nemik_check.Undecided)
    Having(decided.why).contains("absent")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(absent))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "tmp"))
    starts = _Starts()
    _, out, err = _run(monkeypatch, capsys, "UserPromptSubmit", starts)
    context = _context(out)
    Having(context).contains("COULD NOT RUN")
    Having(context).contains("cannot tell which fleet")
    That(err).equals(context + "\n")
    That(starts.argvs).equals([])


def test_a_project_that_is_the_fleet_root_reads_itself_and_its_own_block(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The host session's project holds the other workstreams' queues, so it is its own root."""
    fleet = tmp_path / "github"
    for child in ("alpha", REPO):
        (fleet / child / ".claude").mkdir(parents=True)
        (fleet / child / ".claude" / "paths-forward.json").write_text("{}", encoding="utf-8")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(fleet))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "tmp"))
    That(nemik_check.fleet_root(fleet)).equals(nemik_check.Root(fleet))
    starts = _Starts()
    _run(monkeypatch, capsys, "SessionStart", starts)
    That(starts.argvs).equals([nemik_refresh.refresh_argv(fleet, "sess-1")])
    queues: nemik_store.Signature = instance(nemik_store.queue_signature(fleet), dict)
    output = f"OK        {REPO}\n{OTHER_ROW}\nVIOLATES  github\n{VIOL}\n"
    needed(nemik_store.write_stored(nemik_store.Fresh(T0, queues, output, cpu_s=2.0), fleet))
    context = _context(_run(monkeypatch, capsys, "UserPromptSubmit", _Starts(), "sess-2")[1])
    Having(context).contains(VIOL)
    Having(context).lacks(OTHER_ROW)


def test_a_change_to_the_fleet_roots_own_queue_makes_the_stored_result_stale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The host session's own queue is in the key, so editing it starts a refresh."""
    fleet = tmp_path / "github"
    (fleet / "alpha" / ".claude").mkdir(parents=True)
    (fleet / "alpha" / ".claude" / "paths-forward.json").write_text("{}", encoding="utf-8")
    own = fleet / ".claude" / "paths-forward.json"
    own.parent.mkdir(parents=True)
    own.write_text("{}", encoding="utf-8")
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(fleet))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "tmp"))
    queues: nemik_store.Signature = instance(nemik_store.queue_signature(fleet), dict)
    Having(queues).contains(nemik_store.OWN)
    needed(
        nemik_store.write_stored(
            nemik_store.Fresh(T0, queues, "OK        github\n", cpu_s=2.0), fleet
        )
    )
    quiet = _Starts()
    _run(monkeypatch, capsys, "UserPromptSubmit", quiet)
    That(quiet.argvs).equals([])
    own.write_text('{"waypoints": []}', encoding="utf-8")
    moved = _Starts()
    context = _context(_run(monkeypatch, capsys, "UserPromptSubmit", moved, "sess-2")[1])
    That(moved.argvs).equals([nemik_refresh.refresh_argv(fleet, "sess-2")])
    Having(context).contains("STALE")


def test_a_refresh_that_cannot_be_started_is_said_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A host that cannot spawn the child is told to run the reader by hand."""
    _setup(tmp_path, monkeypatch)
    context = _context(_run(monkeypatch, capsys, "SessionStart", _Starts(refuse=True))[1])
    Having(context).contains("a background run could not be started; run it by hand")
    Having(context).lacks("was started")


def test_a_malformed_stored_result_reads_as_none_and_starts_a_refresh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A store that cannot be read is no result, never a clean one."""
    root = _setup(tmp_path, monkeypatch).parent
    nemik_store.result_path(root).parent.mkdir(parents=True)
    nemik_store.result_path(root).write_text("{", encoding="utf-8")
    starts = _Starts()
    context = _context(_run(monkeypatch, capsys, "SessionStart", starts)[1])
    Having(context).contains("UNKNOWN, not clean")
    Having(context).contains("(the stored result is not JSON)")
    That(len(starts.argvs)).equals(1)


def test_a_missing_result_is_said_once_per_session_but_a_refresh_is_started_every_prompt(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The notice is not repeated; the refresh start is, and the refresh's own lock dedupes it."""
    _setup(tmp_path, monkeypatch)
    starts = _Starts()
    first = _run(monkeypatch, capsys, "UserPromptSubmit", starts)
    second = _run(monkeypatch, capsys, "UserPromptSubmit", starts)
    needed(first[1])
    needed(first[2])
    That(second).equals((0, "", ""))
    That(len(starts.argvs)).equals(len("ab"))


def test_a_result_behind_the_queues_is_quoted_marked_stale_and_starts_a_refresh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The old rows are still shown, with STALE and the age, and one refresh is started."""
    project = _setup(tmp_path, monkeypatch)
    _store(project, stale=True)
    starts = _Starts()
    context = _context(_run(monkeypatch, capsys, "UserPromptSubmit", starts)[1])
    Having(context).contains(WARN)
    Having(context).contains("a queue has changed or cannot be read since: STALE, a refresh runs")
    That(starts.argvs).equals([nemik_refresh.refresh_argv(project.parent, "sess-1")])


def test_a_queue_that_cannot_be_read_makes_the_result_stale_and_starts_a_refresh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Host review of W4342 r2: an unreadable key is never current, so a refresh runs."""
    project = _setup(tmp_path, monkeypatch)
    _store(project)
    sealed = project.parent / "other" / ".claude"
    (sealed / "paths-forward.json").parent.mkdir(parents=True)
    (sealed / "paths-forward.json").write_text("{}", encoding="utf-8")
    _store(project)
    sealed.chmod(0)
    starts = _Starts()
    try:
        context = _context(_run(monkeypatch, capsys, "UserPromptSubmit", starts)[1])
    finally:
        sealed.chmod(0o755)
    Having(context).contains("STALE")
    Having(context).contains(WARN)
    That(len(starts.argvs)).equals(1)


def test_a_queue_written_after_the_result_makes_it_stale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A write to ANY repo's queue, not only this one's, moves the key, so the result is stale."""
    project = _setup(tmp_path, monkeypatch)
    _store(project)
    other = project.parent / "other" / ".claude" / "paths-forward.json"
    other.parent.mkdir(parents=True)
    other.write_text("{}", encoding="utf-8")
    starts = _Starts()
    Having(_context(_run(monkeypatch, capsys, "UserPromptSubmit", starts)[1])).contains("STALE")
    That(len(starts.argvs)).equals(1)


def test_a_stale_result_with_no_rows_for_this_repo_says_so_once_and_then_quiet_again_says_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Stale and clean is not silent; once current and clean it is, and it can be said again."""
    project = _setup(tmp_path, monkeypatch)
    clean = f"{HEADER}\nOK        zeta\n"
    _store(project, clean, stale=True)
    starts = _Starts()
    first = _run(monkeypatch, capsys, "UserPromptSubmit", starts)
    Having(_context(first[1])).contains("no finding for this repo was stored")
    holds(not _run(monkeypatch, capsys, "UserPromptSubmit", starts)[1])
    _store(project, clean)
    That(_run(monkeypatch, capsys, "UserPromptSubmit", starts)).equals((0, "", ""))
    _store(project, clean, stale=True)
    Having(_context(_run(monkeypatch, capsys, "UserPromptSubmit", starts)[1])).contains(
        "no finding for this repo was stored"
    )


def test_a_current_stored_failure_is_said_not_retried_and_not_read_as_clean(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A failure matching the queues is printed with its age and starts nothing until they move."""
    project = _setup(tmp_path, monkeypatch)
    _store(project, why="exited 3: bad root")
    starts = _Starts()
    rc, out, err = _run(monkeypatch, capsys, "SessionStart", starts)
    context = _context(out)
    That(rc).equals(0)
    Having(context).contains("COULD NOT RUN (exited 3: bad root)")
    Having(context).contains("not a statement that the queue is clean")
    Having(context).contains("as of")
    That(err).equals(context + "\n")
    That(starts.argvs).equals([])


def test_a_stored_failure_behind_the_queues_starts_a_refresh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Once a queue changes the failure is not final: the next prompt starts a run."""
    project = _setup(tmp_path, monkeypatch)
    _store(project, why="no reader", stale=True)
    starts = _Starts()
    Having(_context(_run(monkeypatch, capsys, "UserPromptSubmit", starts)[1])).contains(
        "COULD NOT RUN (no reader)"
    )
    That(len(starts.argvs)).equals(1)


def test_the_event_filter_accepts_two_events_and_ignores_the_rest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """SessionStart and UserPromptSubmit emit; Stop, a tool event and no event are ignored."""
    _store(_setup(tmp_path, monkeypatch))
    That(nemik_check.EVENTS).equals(("SessionStart", "UserPromptSubmit"))
    starts = _Starts()
    for event in ("Stop", "PreToolUse", None):
        That(_run(monkeypatch, capsys, event, starts)).equals((0, "", ""))
    prompt = _run(monkeypatch, capsys, "UserPromptSubmit", starts, session="fresh")
    That(_envelope(prompt[1])["hookSpecificOutput"]["hookEventName"]).equals("UserPromptSubmit")


def test_a_prompt_repeating_the_last_emission_is_silent_until_the_rows_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The flood guard: SessionStart emits, the next identical prompt does not, a change does."""
    project = _setup(tmp_path, monkeypatch)
    _store(project)
    starts = _Starts()
    needed(_run(monkeypatch, capsys, "SessionStart", starts)[1])
    That(_run(monkeypatch, capsys, "UserPromptSubmit", starts)).equals((0, "", ""))
    needed(_run(monkeypatch, capsys, "SessionStart", starts)[1])
    _store(project, REPORT.replace(WARN2, WARN2 + "\n" + NEWROW))
    changed = _run(monkeypatch, capsys, "UserPromptSubmit", starts)
    Having(_context(changed[1])).contains(NEWROW)


def test_an_older_result_with_the_same_rows_is_not_repeated_because_the_age_is_not_in_the_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The age changes every prompt; a prompt whose rows did not change stays silent."""
    project = _setup(tmp_path, monkeypatch)
    _store(project)
    starts = _Starts()
    needed(_run(monkeypatch, capsys, "UserPromptSubmit", starts)[1])
    _store(project, stale=True)
    That(_run(monkeypatch, capsys, "UserPromptSubmit", starts)).equals((0, "", ""))


def test_a_row_that_goes_away_and_comes_back_is_said_again(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The quiet between is recorded, so the same rows after it are a new emission."""
    project = _setup(tmp_path, monkeypatch)
    _store(project)
    starts = _Starts()
    needed(_run(monkeypatch, capsys, "UserPromptSubmit", starts)[1])
    _store(project, f"{HEADER}\n")
    That(_run(monkeypatch, capsys, "UserPromptSubmit", starts)).equals((0, "", ""))
    _store(project)
    needed(_run(monkeypatch, capsys, "UserPromptSubmit", starts)[1])


def test_the_prompt_returns_while_a_reader_is_still_held_and_the_refresh_stores_after(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A refresh holds its reader on a FIFO; the hook returns meanwhile, saying none is stored."""
    project = _setup(tmp_path, monkeypatch)
    up, go = tmp_path / "up", tmp_path / "go"
    os.mkfifo(up)
    os.mkfifo(go)
    up_fd, go_fd = os.open(up, os.O_RDWR), os.open(go, os.O_RDWR)
    report = tmp_path / "report.txt"
    report.write_text(REPORT, encoding="utf-8")
    reader = f"echo up > '{up}'\nread held < '{go}'\n/bin/cat '{report}'\n"
    monkeypatch.setenv("NEMIK_CHECK", str(_script(tmp_path / "reader", reader)))
    monkeypatch.setenv("MIKEMOL_FENCE", str(_script(tmp_path / "fence", FENCE_BODY)))
    monkeypatch.setenv("PATH", str(tmp_path / "nothing"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))

    def refresh() -> None:
        nemik_refresh.refresh(project.parent, _Starts())

    refresher = threading.Thread(target=refresh)
    refresher.start()
    try:
        os.read(up_fd, len("up\n"))
        rc, out, _ = _run(monkeypatch, capsys, "UserPromptSubmit", _Starts())
        That(rc).equals(0)
        Having(_context(out)).contains("UNKNOWN, not clean")
    finally:
        os.write(go_fd, b"go\n")
        refresher.join()
        os.close(up_fd)
        os.close(go_fd)
    stored = nemik_store.read_stored(project.parent)
    stored = instance(stored, nemik_store.Fresh)
    That(stored.output).equals(REPORT)


def test_main_exits_zero_and_stays_silent_on_a_garbage_payload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Unparseable and non-object payloads carry no event, so nothing is emitted."""
    _store(_setup(tmp_path, monkeypatch))
    for raw in ("not json", "[1, 2]", ""):
        monkeypatch.setattr(sys, "stdin", io.StringIO(raw))
        That(nemik_check.main(_Starts())).equals(0)
        holds(not capsys.readouterr().out)


def test_read_payload_returns_the_record_or_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    """A JSON object is returned as a record; anything else is an empty record."""
    monkeypatch.setattr(sys, "stdin", io.StringIO('{"a": 1}'))
    That(nemik_check.read_payload()).equals({"a": 1})
    monkeypatch.setattr(sys, "stdin", io.StringIO("{"))
    That(nemik_check.read_payload()).equals({})


def test_project_dir_prefers_the_env_and_falls_back_to_cwd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """CLAUDE_PROJECT_DIR wins; without it the working directory is the project."""
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(tmp_path / "a"))
    That(nemik_check.project_dir()).equals(tmp_path / "a")
    monkeypatch.delenv("CLAUDE_PROJECT_DIR")
    monkeypatch.chdir(tmp_path)
    That(nemik_check.project_dir()).equals(tmp_path)


def test_is_header_of_wants_a_status_word_and_exactly_the_repo() -> None:
    """OK and VIOLATES headers of the named repo match; other repos, words and blanks do not."""
    needed(nemik_check.is_header_of("OK        r", "r"))
    needed(nemik_check.is_header_of("VIOLATES  r", "r"))
    holds(not nemik_check.is_header_of("OK        rr", "r"))
    holds(not nemik_check.is_header_of("provenance: queue r committed", "r"))
    holds(not nemik_check.is_header_of("OK        r extra", "r"))
    holds(not nemik_check.is_header_of("", "r"))


def test_repo_block_takes_the_header_and_only_its_indented_rows() -> None:
    """The block ends at the next unindented line; an absent repo is None; headers are kept."""
    That(nemik_check.repo_block(REPORT, REPO)).equals((HEADER, [WARN, WARN2]))
    That(nemik_check.repo_block(REPORT, "nobody")).is_same(None)
    That(nemik_check.repo_block(f"{HEADER}\n\n{WARN}\n", REPO)).equals((HEADER, [WARN]))
    That(nemik_check.repo_block(f"{WARN}\n{HEADER}\n", REPO)).equals((HEADER, []))


def test_context_for_names_the_repo_quotes_the_rows_and_says_to_fix_them() -> None:
    """The heading, the header, the rows in order, then the one fix-them line; no rows is empty."""
    lines = nemik_check.context_for(REPO, HEADER, [WARN, VIOL]).splitlines()
    That(lines[0]).equals(f"nemik: the fleet reader reports on {REPO}:")
    That(lines[1:4]).equals([HEADER, WARN, VIOL])
    needed(lines[-1].startswith("these are nemik's shapes: fix them"))
    That(len(lines)).equals(len((WARN, VIOL)) + 3)
    holds(not nemik_check.context_for(REPO, HEADER, []))


def test_failure_notice_names_the_reason_and_refuses_the_clean_reading() -> None:
    """The notice carries the reason, refuses the clean-queue reading and names the hand command."""
    got = nemik_check.failure_notice("why")
    Having(got).contains("(why)")
    Having(got).contains("not a statement that the queue is clean")
    Having(got).contains("run `nemik-check` by hand")


def test_the_age_line_says_when_and_how_old_and_whether_the_queues_moved() -> None:
    """A current result says its time and age; a stale one adds STALE and that a refresh runs."""
    stored = nemik_store.Fresh(T0, {}, "", cpu_s=0.0)
    current = nemik_check.age_line(stored, T0 + 125, current=True)
    That(current).equals("nemik: the stored result is as of 2023-11-14T22:13:20Z, 2 min old.")
    stale = nemik_check.age_line(stored, T0 + 125, current=False)
    needed(
        stale.endswith(
            "2 min old, and a queue has changed or cannot be read since: STALE, a refresh runs."
        )
    )
    failed = nemik_store.Failed(T0, {}, "why", cpu_s=0.0)
    That(nemik_check.age_line(failed, T0 + 125, current=True)).equals(current)


def test_digest_path_is_per_session_and_refuses_an_unusable_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A safe id maps under the temp directory; empty or path-like ids map to nothing."""
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    That(nemik_check.digest_path("abc-1")).equals(tmp_path / "mikemol-nemik-check" / "abc-1")
    That(nemik_check.digest_path("")).is_same(None)
    That(nemik_check.digest_path("../x")).is_same(None)


def test_digest_of_is_stable_and_distinguishes_text() -> None:
    """Equal text hashes equal; different text hashes differently."""
    That(nemik_check.digest_of("a")).equals(nemik_check.digest_of("a"))
    That(nemik_check.digest_of("a")).not_equals(nemik_check.digest_of("b"))
    That(len(nemik_check.digest_of("a"))).equals(SHA256_HEX_LENGTH)


def test_unchanged_since_last_records_and_compares(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The first sight is new, a repeat prompt is unchanged, a repeat SessionStart is not."""
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    holds(not nemik_check.unchanged_since_last("UserPromptSubmit", "s", "t1"))
    needed(nemik_check.unchanged_since_last("UserPromptSubmit", "s", "t1"))
    holds(not nemik_check.unchanged_since_last("SessionStart", "s", "t1"))
    holds(not nemik_check.unchanged_since_last("UserPromptSubmit", "s", "t2"))
    holds(not nemik_check.unchanged_since_last("UserPromptSubmit", "", "t2"))
    holds(not nemik_check.unchanged_since_last("UserPromptSubmit", "", "t2"))


def test_unchanged_since_last_survives_an_unwritable_temp_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A temp directory that cannot be written means emit, never crash."""
    blocker = tmp_path / "file"
    blocker.write_text("x", encoding="utf-8")
    monkeypatch.setattr(tempfile, "tempdir", str(blocker))
    holds(not nemik_check.unchanged_since_last("UserPromptSubmit", "s", "t"))
    holds(not nemik_check.unchanged_since_last("UserPromptSubmit", "s", "t"))


def test_the_console_entry_refuses_an_argument_and_runs_without_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """The entry point goes through the argv contract, then runs the hook."""
    _store(_setup(tmp_path, monkeypatch))
    monkeypatch.setattr(sys, "argv", ["mikemol-hook-nemik-check", "--help"])
    That(entry.nemik_check_main()).equals(hook_argv.EXIT_REFUSED)
    Having(capsys.readouterr().err).contains("refusing argument(s)")
    monkeypatch.setattr(sys, "argv", ["mikemol-hook-nemik-check"])
    monkeypatch.setattr(sys, "stdin", io.StringIO('{"hook_event_name": "SessionStart"}'))
    That(entry.nemik_check_main()).equals(0)
    Having(_context(capsys.readouterr().out)).contains(WARN)
