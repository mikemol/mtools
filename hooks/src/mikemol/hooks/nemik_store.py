# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The stored `nemik-check` result: one for the whole fleet, written by a refresh, read by a prompt.

⚑ THE PROMPT NEVER COMPUTES (operator 2026-12-23, W4342). `nemik-check` costs the fleet's whole
queue set whichever repo asks (parse 34.8 CPU-s, the shapes phase above 465), so a hook that ran
it on the prompt path timed out at its bound on nearly every prompt. A detached refresh
(`nemik_refresh`) runs it and stores the answer HERE; the prompt hook (`nemik_check`) only reads
what is stored and says how old it is.

⚑ ONE RESULT PER ROOT, NEVER ONE PER REPO (W4874): a result is stored under the root it was
taken over, so a refresh over some other root (a repo taken for the fleet) writes its own file and
cannot replace the fleet's. The record names its root. ⚑ ONE FLEET RESULT, NOT ONE PER REPO, AND
ONE PLACE EVERY SESSION RESOLVES THE SAME WAY. The reader
prints one block per repo, so one run holds every repo's slice; five sessions share one file and
one lock where per-repo results would start five runs after one card write. The place is under
`XDG_STATE_HOME` (else `~/.local/state`), never the temp directory: each Claude session runs with
its own `TMPDIR`, so a store under it is five stores, five locks and five fleet runs (host review
of W4342 r2).

⚑ THE KEY IS THE QUEUES' STAT SIGNATURE, TAKEN BEFORE THE RUN. For every
`<root>/<repo>/.claude/paths-forward.json`: (size, mtime_ns, inode). The writer replaces the file
atomically, so a new inode is the surest sign of a write and (size, mtime_ns) alone can collide on
a coarse-mtime filesystem; the set of repos that have a queue is part of the key, so a queue that
appears or vanishes changes it too. A write DURING a run leaves the stored signature behind the
files, so the result reads as stale and never as fresh.

⚑ THE ROOT'S OWN QUEUE IS IN THE KEY WHEN IT HAS ONE (W4609, host review): the fleet root is itself
a workstream (`github`), and the host session's project IS the root, so a change to
`<root>/.claude/paths-forward.json` must make the stored result stale. It is keyed `OWN` (".", a
name no repo has), and it is a function of the root alone, so a repo's session and the host's read
one key over one root.

⚑ A LATER FAILURE NEVER REPLACES A FINISHED RESULT, AND NEVER HIDES BEHIND IT (W4874): a run that
failed over a stored `Fresh` leaves it in place and is recorded BESIDE it (`Failure`: when, the
session id that started the run, and why), and the prompt says both. A `Fresh` older than a
failure is not read as clean on its own. Every result records the session id that started its run.

⚑ A KEY THAT CANNOT BE READ IS NOT A KEY. Only a path that cannot hold a queue (no such file, or a
parent that is not a directory) means "no queue here". Any other error on a stat, and a root that
cannot be listed, is `Unreadable`: it matches no stored result, so the result reads as stale and a
refresh runs, where dropping the repo from the key would leave its changes unseen.

⚑ EVERY OUTCOME IS A VARIANT, NOT A FLAG: `Fresh` is a reader's output, `Failed` is the reason the
reader gave none, `NoResult` is nothing readable stored. None carries a field that means something
only when another says so.

CONSUMED BY: `nemik_check` (the prompt hook) and `nemik_refresh` (the detached run).
"""

import contextlib
import errno
import hashlib
import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import cast

STATE_ENV = "XDG_STATE_HOME"
STATE_PARENT = "mikemol"
STORE = "nemik-check"
RESULT_PREFIX = "fleet-"
DIGEST_CHARS = 16
LOCK = "fleet.lock"
QUEUE_RELATIVE = Path(".claude") / "paths-forward.json"
OWN = "."
"""The signature's key for the root's own queue: no repo directory is named by a dot."""
FRESH = "fresh"
FAILED = "failed"
FAILURE = "failure"
_CANNOT_HOLD_A_QUEUE = {errno.ENOENT, errno.ENOTDIR}
SECONDS_PER_MINUTE = 60
MINUTES_PER_HOUR = 60
Signature = dict[str, list[int]]


@dataclass(frozen=True)
class Failure:
    """A later run that failed, kept beside the finished result it did not replace.

    Attributes:
        as_of: seconds since the epoch when the failed run finished.
        caller: the session id that started it.
        why: what stopped it, in words a prompt can show.

    """

    as_of: float
    caller: str
    why: str


@dataclass(frozen=True)
class NoFailure:
    """No later run has failed over this result: the sum's other arm, never a None."""


@dataclass(frozen=True)
class Fresh:
    """A reader's output for the whole fleet.

    Attributes:
        as_of: seconds since the epoch when the run finished.
        queues: each queue's [size, mtime_ns, inode] read before the run began.
        output: the reader's whole stdout, every repo's block.
        cpu_s: CPU seconds the reader and its wrappers used.
        caller: the session id that started the run; empty when none was named.
        failure: a later run that failed over this result, kept beside it.

    """

    as_of: float
    queues: Signature
    output: str
    cpu_s: float
    caller: str = ""
    failure: Failure | NoFailure = NoFailure()


@dataclass(frozen=True)
class Failed:
    """The reason a run produced no output.

    Attributes:
        as_of: seconds since the epoch when the run finished.
        queues: each queue's [size, mtime_ns, inode] read before the run began; empty when the key
            itself could not be read.
        why: what stopped it, in words a prompt can show.
        cpu_s: CPU seconds the reader and its wrappers used.
        caller: the session id that started the run; empty when none was named.

    """

    as_of: float
    queues: Signature
    why: str
    cpu_s: float
    caller: str = ""


@dataclass(frozen=True)
class NoResult:
    """Nothing readable is stored.

    Attributes:
        why: absent, unreadable or malformed, said in words.

    """

    why: str


@dataclass(frozen=True)
class Unreadable:
    """A signature that could not be taken or decoded.

    Attributes:
        why: the path or value and the error.

    """

    why: str


Result = Fresh | Failed


def store_dir() -> Path:
    """Locate the directory holding the result and the lock.

    ⚑ THE SAME PATH FOR EVERY SESSION: it reads `XDG_STATE_HOME` (when absolute) and the home
    directory, which a session does not change, and never `TMPDIR`, which each session does.

    Returns:
        `<state>/mikemol/nemik-check`, where `<state>` is `XDG_STATE_HOME` or `~/.local/state`.

    """
    named = os.environ.get(STATE_ENV, "")
    state = Path(named) if named and Path(named).is_absolute() else Path.home() / ".local" / "state"
    return state / STATE_PARENT / STORE


def result_path(root: Path) -> Path:
    """Locate the stored result for one root.

    Returns:
        the path of the JSON file, named by a digest of the RESOLVED root, so the fleet root
        spelled through a link and spelled directly are one key.

    """
    digest = hashlib.sha256(str(root.resolve()).encode("utf-8")).hexdigest()[:DIGEST_CHARS]
    return store_dir() / f"{RESULT_PREFIX}{digest}.json"


def lock_path() -> Path:
    """Locate the file a running refresh holds an exclusive lock on.

    Returns:
        the path of the lock file.

    """
    return store_dir() / LOCK


def _is_no_workstream(entry: os.DirEntry[str]) -> bool:
    """Say whether a child of the fleet root is no workstream of its own.

    ⚑ A BAZEL LINK OR A DOT FOLDER HOLDS A QUEUE BY REACH, NOT BY OWNERSHIP (W4979): `bazel-nemik`
    is a link whose target holds the repo's own `.claude`, and a dot folder such as a stacks or
    worktree folder holds a copy. Counted, either made a repo read as a fleet root. The test is the
    entry's own mode (`is_symlink` follows nothing) and its name.

    Returns:
        True for a link or a dot-named child.

    """
    return entry.name.startswith(".") or entry.is_symlink()


def queue_signature(root: Path) -> Signature | Unreadable:
    """Stat every repo's queue under the fleet root; read nothing.

    A link or a dot-named child is left out (`_is_no_workstream`).

    Returns:
        repo name to [size, mtime_ns, inode] for each repo that has a queue file; `Unreadable` when
        the root cannot be listed or a queue's stat fails for any reason but its absence.

    """
    found: Signature = {}
    try:
        names = sorted(entry.name for entry in os.scandir(root) if not _is_no_workstream(entry))
    except OSError as err:
        return Unreadable(f"{root}: {err.strerror or err}")
    for name in [OWN, *names]:
        path = root / QUEUE_RELATIVE if name == OWN else root / name / QUEUE_RELATIVE
        try:
            info = path.stat()
        except OSError as err:
            if err.errno in _CANNOT_HOLD_A_QUEUE:
                continue
            return Unreadable(f"{path}: {err.strerror or err}")
        found[name] = [info.st_size, info.st_mtime_ns, info.st_ino]
    return found


def is_current(result: Result, signature: Signature | Unreadable) -> bool:
    """Say whether a stored result still matches the queues.

    Returns:
        True when the key was read and equals the one the result was taken under; an unreadable
        key is not a mapping, so it equals nothing.

    """
    return result.queues == signature


def _signature_of(raw: object) -> Signature | Unreadable:
    """Narrow a decoded JSON value to a signature.

    Returns:
        the signature, or `Unreadable` when the value is not repo -> integers.

    """
    bad = Unreadable("the stored key is not a repo to integers mapping")
    if not isinstance(raw, dict):
        return bad
    found: Signature = {}
    for name, value in cast("dict[object, object]", raw).items():
        if not isinstance(name, str) or not isinstance(value, list):
            return bad
        numbers = cast("list[object]", value)
        if not all(isinstance(number, int) for number in numbers):
            return bad
        found[name] = [int(cast("int", number)) for number in numbers]
    return found


def _failure_of(raw: object) -> Failure | NoFailure:
    """Narrow a decoded JSON value to a kept failure.

    Returns:
        the failure, or `NoFailure` when the value is not one.

    """
    if not isinstance(raw, dict):
        return NoFailure()
    record = cast("dict[str, object]", raw)
    as_of, caller, why = record.get("as_of"), record.get("caller"), record.get("why")
    if not isinstance(as_of, (int, float)) or not isinstance(caller, str):
        return NoFailure()
    return Failure(float(as_of), caller, why) if isinstance(why, str) else NoFailure()


def _decode(raw: object) -> Result | NoResult:
    """Narrow a decoded JSON value to a stored result.

    Returns:
        the result, or `NoResult` naming what was wrong.

    """
    bad = NoResult("the stored result is malformed")
    if not isinstance(raw, dict):
        return bad
    record = cast("dict[str, object]", raw)
    queues = _signature_of(record.get("queues"))
    as_of, cpu = record.get("as_of"), record.get("cpu_s")
    if isinstance(queues, Unreadable):
        return bad
    if not isinstance(as_of, (int, float)) or not isinstance(cpu, (int, float)):
        return bad
    kind, output, why = record.get("kind"), record.get("output"), record.get("why")
    caller = record.get("caller")
    who = caller if isinstance(caller, str) else ""
    if kind == FRESH and isinstance(output, str):
        kept = _failure_of(record.get(FAILURE))
        return Fresh(float(as_of), queues, output, float(cpu), who, kept)
    if kind == FAILED and isinstance(why, str):
        return Failed(float(as_of), queues, why, float(cpu), who)
    return bad


def read_stored(root: Path) -> Result | NoResult:
    """Read the stored result for one root.

    Returns:
        the result, or `NoResult` when there is none or the file is unreadable or malformed (a
        result that cannot be read is no result, never a clean one).

    """
    path = result_path(root)
    try:
        raw: object = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return NoResult("no result has been stored")
    except OSError as err:
        return NoResult(f"the stored result cannot be read: {err.strerror or err}")
    except ValueError:
        return NoResult("the stored result is not JSON")
    return _decode(raw)


def write_stored(result: Result, root: Path) -> bool:
    """Store a result under its root, replacing that root's previous one atomically.

    Returns:
        True when it was written; False when the directory could not be written (the next prompt
        then finds no result and says so).

    """
    path = result_path(root)
    record: dict[str, object] = {"as_of": result.as_of, "queues": result.queues}
    record["root"] = str(root.resolve())
    record["cpu_s"] = result.cpu_s
    record["caller"] = result.caller
    if isinstance(result, Fresh):
        record.update({"kind": FRESH, "output": result.output})
        if isinstance(result.failure, Failure):
            record[FAILURE] = {
                "as_of": result.failure.as_of,
                "caller": result.failure.caller,
                "why": result.failure.why,
            }
    else:
        record.update({"kind": FAILED, "why": result.why})
    body = json.dumps(record)
    scratch = path.with_name(f"{path.name}.{os.getpid()}")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        scratch.write_text(body, encoding="utf-8")
        scratch.replace(path)
    except OSError:
        with contextlib.suppress(OSError):
            scratch.unlink(missing_ok=True)
        return False
    return True


def age_text(as_of: float, now: float) -> str:
    """Say how old a result is, in the unit that fits.

    Returns:
        `<n> s`, `<n> min` or `<n> h`, never negative.

    """
    seconds = max(0, int(now - as_of))
    if seconds < SECONDS_PER_MINUTE:
        return f"{seconds} s"
    minutes = seconds // SECONDS_PER_MINUTE
    if minutes < MINUTES_PER_HOUR:
        return f"{minutes} min"
    return f"{minutes // MINUTES_PER_HOUR} h"


def stamp(as_of: float) -> str:
    """Spell a result's time as UTC.

    Returns:
        an ISO-8601 second-resolution stamp ending in Z.

    """
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(as_of))
