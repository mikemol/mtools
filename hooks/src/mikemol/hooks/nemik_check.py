# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""SessionStart and UserPromptSubmit: surface nemik's findings about THIS repo's queue as context.

⚑ THE SIBLING OF `inbound_asks`. `nemik-check` validates every workstream's queue against nemik's
SHACL shapes and prints one block per repo: a header line `OK        <repo>` or
`VIOLATES  <repo>`, then indented rows (`  Warning   <W-or-->    <message>`, `  VIOLATES ...`)
until the next unindented line, after `provenance:` lines. A session learned of its own rows only
when it ran the reader. This hook hands the model ONLY this project's rows as ADDITIONAL CONTEXT;
the repo is the basename of the project directory.

⚑ THE PROMPT NEVER COMPUTES (operator 2026-12-23, W4342). The reader costs the fleet's whole queue
set (parse 34.8 CPU-s and the shapes phase above 465 on 2026-12-23), so a hook that ran it timed
out at its bound on nearly every prompt. This hook reads the result a DETACHED REFRESH stored
(`nemik_store`, `nemik_refresh`), slices this repo's block out of it, and says how old it is. When
the stored result is missing or no longer matches the queues' stat signature it starts a refresh
and returns at once; it never waits for it and never learns how it ended.

⚑ IT NEVER REFUSES AND HAS NO STOP BEHAVIOUR, ON PURPOSE, exactly like `inbound_asks`: the exit
status is always 0 and the only output is context. The contract is the same one: exit 0 with
`{"hookSpecificOutput": {"hookEventName": <event>, "additionalContext": <text>}}` on stdout; a
stderr line reaches the user's transcript and not the model, so a failure is stated in both.

⚑ A RESULT THAT IS NOT THERE, OR WAS A FAILURE, IS SAID, NEVER READ AS 'THE QUEUE IS CLEAN'. No
stored result, a stored failure (no reader, no fence, a bound hit, any exit but the reader's 0
and 1) and a result older than a queue write or taken under a key that cannot now be read each
produce one notice that does not claim the queue is clean. A stored exit 1 is output: the reader
exits 1 when some repo violates, and that is not a failure to read this one.

⚑ SILENT when the stored result is current and this repo's block has no indented rows, or the repo
is absent from it.

⚑ THE FLOOD GUARD IS ONE DIGEST FILE PER SESSION under the temp directory, as in `inbound_asks`:
SessionStart always emits what it finds, UserPromptSubmit only when the text changed, and a payload
without a usable session id emits every time. The digest covers what is said and not the age, which
changes with every prompt.
"""

import hashlib
import json
import os
import re
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from mikemol.hooks import nemik_refresh, nemik_store
from mikemol.hooks.payload import as_record, text_of
from mikemol.hooks.vlogdetach import spawn_detached

READER = nemik_refresh.READER
DIGEST_DIR = "mikemol-nemik-check"
"""Under the temp directory: the flood guard is per session, so a per-session TMPDIR suits it."""
EVENTS = ("SessionStart", "UserPromptSubmit")
PROJECT_DIR_ENV = "CLAUDE_PROJECT_DIR"
_SESSION_ID = re.compile(r"[A-Za-z0-9_-]{1,128}")
_FOOTER = (
    "these are nemik's shapes: fix them (the remedy is in each row). A Warning is not cosmetic."
)
Spawn = Callable[[Sequence[str]], None]


def project_dir() -> Path:
    """Return the project the hook serves: CLAUDE_PROJECT_DIR, else the working directory.

    Returns:
        the project directory.

    """
    return Path(os.environ.get(PROJECT_DIR_ENV) or Path.cwd()).absolute()


@dataclass(frozen=True)
class Root:
    """The fleet root the reader is run over."""

    path: Path


@dataclass(frozen=True)
class Undecided:
    """The fleet could not be decided, so no root is guessed."""

    why: str


def fleet_root(project: Path) -> Root | Undecided:
    """Locate the fleet root the reader is run over for this project.

    ⚑ A PROJECT IS EITHER A REPO UNDER THE FLEET ROOT OR THE FLEET ROOT ITSELF (W4609, found by the
    host's cold review of luthen W4438-5). The first reads its parent; the host session's project IS
    the root (workstream `github`), and its parent held no queues at all, so it read a fleet of
    one or, under the old prefix, mtools' block. The root is the project when the project's
    CHILDREN hold other workstreams' queues, which a repo's subdirectories never do (its own queue,
    keyed `OWN`, does not count: every workstream has one).

    ⚑ A PROJECT THAT CANNOT BE LISTED IS NOT A REPO (host review): falling back to the parent would
    be a guess, and a wrong-fleet one. It is `Undecided`, and the session is told so.

    Returns:
        the project itself when its children hold queues, its parent when they hold none, and
        Undecided when the project cannot be listed.

    """
    held = nemik_store.queue_signature(project)
    if isinstance(held, nemik_store.Unreadable):
        return Undecided(f"cannot tell which fleet this project is in: {held.why}")
    if any(name != nemik_store.OWN for name in held):
        return Root(project)
    return Root(project.parent)


def is_header_of(line: str, repo: str) -> bool:
    """Say whether an unindented line is the status header of the named repo.

    Returns:
        True for `OK <repo>` or `VIOLATES <repo>`.

    """
    words = line.split()
    return words[:1] != [] and words[0] in {"OK", "VIOLATES"} and words[1:] == [repo]


def repo_block(output: str, repo: str) -> tuple[str, list[str]] | None:
    """Extract one repo's header line and indented rows from the reader's output.

    Returns:
        (header, rows), or None when the repo has no header line in the output.

    """
    header: str | None = None
    rows: list[str] = []
    for line in output.splitlines():
        if not line.strip():
            continue
        if line[0] not in " \t":
            if header is not None:
                break
            if is_header_of(line, repo):
                header = line.rstrip()
        elif header is not None:
            rows.append(line.rstrip())
    if header is None:
        return None
    return header, rows


def context_for(repo: str, header: str, rows: list[str]) -> str:
    """Wrap the repo's rows in a heading naming it and the one fix-them line.

    Returns:
        the context text, or the empty string when there is no row.

    """
    if not rows:
        return ""
    heading = f"nemik: the fleet reader reports on {repo}:"
    return "\n".join([heading, header, *rows, _FOOTER])


def failure_notice(why: str) -> str:
    """State that the check could not run, without claiming the queue is clean.

    Returns:
        the notice text.

    """
    return (
        f"nemik: the check of this repo's queue COULD NOT RUN ({why}). This is not a statement "
        f"that the queue is clean; run `{READER}` by hand."
    )


def missing_notice(why: str, *, started: bool) -> str:
    """State that no result is stored yet, without claiming the queue is clean.

    Returns:
        the notice text.

    """
    action = (
        "a background run was started and its result appears on a later prompt"
        if started
        else "a background run could not be started; run it by hand"
    )
    return (
        f"nemik: no stored `{READER}` result exists yet, so this repo's findings are UNKNOWN, "
        f"not clean: {action} ({why})."
    )


def age_line(result: nemik_store.Result, now: float, *, current: bool) -> str:
    """Say when the stored result was made and whether the queues have changed since.

    Returns:
        one line naming the time and age, ending in the staleness when the queues moved or cannot
        be read.

    """
    when = f"as of {nemik_store.stamp(result.as_of)}, {nemik_store.age_text(result.as_of, now)} old"
    if current:
        return f"nemik: the stored result is {when}."
    return (
        f"nemik: the stored result is {when}, and a queue has changed or cannot be read since: "
        "STALE, a refresh runs."
    )


def kept_failure_line(result: nemik_store.Result) -> str:
    """Say that a later run failed over a kept result, and which session started it.

    ⚑ A FINISHED RESULT OLDER THAN A FAILURE IS NOT READ AS CLEAN ON ITS OWN (W4874): if the reader
    is broken for this root, an ever-older `Fresh` would otherwise say nothing while it ages.

    Returns:
        the line, or the empty string when the result holds no failure.

    """
    if not isinstance(result, nemik_store.Fresh):
        return ""
    failure = result.failure
    if isinstance(failure, nemik_store.NoFailure):
        return ""
    by = f" by session {failure.caller}" if failure.caller else ""
    return (
        f"nemik: a later run{by} FAILED at {nemik_store.stamp(failure.as_of)}: {failure.why}. "
        "The result above is the last one that finished, so a clean reading in it may be "
        "older than that failure."
    )


def build_context(
    project: Path, now: float, spawn: Spawn, session: str = ""
) -> tuple[str, str, bool]:
    """Decide what the session should be told for this project, and start a refresh when due.

    ⚑ NOTHING HERE RUNS THE READER. The one side effect is `spawn`, which starts the detached
    refresh and returns; its outcome is read by a later prompt, from the store.

    Returns:
        (key, text, failed): the key is what the flood guard compares (no age in it), the text is
        what is emitted, empty when there is nothing to say; failed marks a notice that is said on
        stderr too.

    """
    decided = fleet_root(project)
    if isinstance(decided, Undecided):
        return f"undecided {decided.why}", failure_notice(decided.why), True
    root = decided.path
    stored = nemik_store.read_stored(root)
    signature = nemik_store.queue_signature(root)
    if isinstance(stored, nemik_store.NoResult):
        started = _start(root, spawn, session)
        return "missing", missing_notice(stored.why, started=started), True
    current = nemik_store.is_current(stored, signature)
    if not current:
        _start(root, spawn, session)
    age = age_line(stored, now, current=current)
    if isinstance(stored, nemik_store.Failed):
        return f"failed {stored.why}", f"{failure_notice(stored.why)}\n{age}", True
    block = repo_block(stored.output, project.name)
    later = kept_failure_line(stored)
    said = f"{age}\n{later}" if later else age
    if block is None or (not block[1] and current):
        return (f"kept {later}", said, True) if later else ("", "", False)
    if not block[1]:
        return f"stale-none {later}", f"nemik: no finding for this repo was stored. {said}", False
    return "\n".join([*block[1], later]), f"{context_for(project.name, *block)}\n{said}", False


def _start(root: Path, spawn: Spawn, session: str = "") -> bool:
    """Start the detached refresh.

    Returns:
        True when it was started; False when the child could not be spawned.

    """
    try:
        spawn(nemik_refresh.refresh_argv(root, session))
    except OSError:
        return False
    return True


def digest_path(session_id: str) -> Path | None:
    """Locate the per-session digest file, or None for an unusable session id.

    Returns:
        the path under the temp directory.

    """
    if not _SESSION_ID.fullmatch(session_id):
        return None
    return Path(tempfile.gettempdir()) / DIGEST_DIR / session_id


def digest_of(text: str) -> str:
    """Hash the context text.

    Returns:
        the hex digest.

    """
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def unchanged_since_last(event: str, session_id: str, text: str) -> bool:
    """Say whether UserPromptSubmit would repeat the last emission, and record this one.

    Returns:
        True when the event is UserPromptSubmit and the digest matches the stored one.

    """
    path = digest_path(session_id)
    if path is None:
        return False
    digest = digest_of(text)
    try:
        same = path.read_text(encoding="utf-8") == digest
    except OSError:
        same = False
    if same and event == "UserPromptSubmit":
        return True
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(digest, encoding="utf-8")
    except OSError:
        return False
    return False


def read_payload() -> dict[str, object]:
    """Read the harness payload from stdin; anything unreadable is an empty record.

    Returns:
        the payload record.

    """
    try:
        raw: object = json.load(sys.stdin)
    except Exception as caught:
        if not isinstance(caught, (ValueError, OSError)):
            raise
        return {}
    return as_record(raw)


def main(spawn: Spawn = spawn_detached) -> int:
    """Run the hook: context on stdout when there is something to say, always exit 0.

    Returns:
        0 always; a context hook decides through its payload, never through its status.

    """
    payload = read_payload()
    event = text_of(payload.get("hook_event_name"))
    if event not in EVENTS:
        return 0
    session = text_of(payload.get("session_id"))
    key, text, failed = build_context(project_dir(), time.time(), spawn, session)
    # ⚑ THE DIGEST IS RECORDED EVEN WHEN NOTHING IS SAID, so a notice that goes away and comes back
    # is a new emission and not a repeat of the one before the quiet.
    repeated = unchanged_since_last(event, session, key)
    if not text or repeated:
        return 0
    if failed:
        sys.stderr.write(text + "\n")
    out: dict[str, dict[str, str]] = {
        "hookSpecificOutput": {"hookEventName": event, "additionalContext": text}
    }
    sys.stdout.write(json.dumps(out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
