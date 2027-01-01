# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Run a command under the declared run-time guards: `python -m mikemol.fence.guard_cli -- CMD...`.

    guard_cli [--policy FILE] -- CMD [ARG...]

The launcher half of W916 (luthen-observability:W710). It reads the policy (`policy.py`), starts the
command as a child, runs one `watcher.Guard` per declared row beside it, and returns the child's own
exit status. `mikemol-commit` puts it between the repository's fence claim and the commit, so the
bazel client beneath the commit is what a trip interrupts.

⚑⚑ A BROKEN POLICY IS LOUD AND DOES NOT BLOCK THE COMMAND. A guard protects the machine, not the
commit's correctness: refusing every commit over a typo would turn a protective file into an
outage. Every problem is printed to stderr and the command runs UNGUARDED, saying so, so a green run
is never read as a guarded one. An ABSENT policy is silent: most hosts declare none. A policy file
named by `MIKEMOL_GUARDS` that does not exist is said once, because that is a misconfiguration.

⚑ THE POLICY'S DEFAULT HOME IS THE HOST'S, not the repository's: `~/.config/mikemol/guards.toml`, as
the katas policy lives under `~/.config/mikemol`. The limits are a host's judgement about its own
machine; a repository that carried them would carry one host's numbers to every other.

CONSUMED BY: `mikemol-commit` (`commit_kata.claim_of`).
"""

import os
import signal
import sys
from collections.abc import Callable, Mapping, Sequence
from contextlib import ExitStack
from datetime import UTC, datetime
from pathlib import Path

from mikemol.fence import freeze, triprecord
from mikemol.fence.policy import PolicyError, Spec, load
from mikemol.fence.reading import reader
from mikemol.fence.watcher import Guard

Sink = Callable[[freeze.Stamp], None]
ENV = "MIKEMOL_GUARDS"
DEFAULT_POLICY = Path("~/.config/mikemol/guards.toml")
EXIT_USAGE = 2
_USAGE = "usage: guard_cli [--policy FILE] -- CMD [ARG...]\n"
_SIGNAL_BASE = 128
_POLICY_ARGS = 2
_FIRST_CLOSED_FD = 3
_FD_DIR = "/proc/self/fd"
_RESTORED = (signal.SIGPIPE, signal.SIGXFSZ)


def policy_path(flag: str | None, environ: Mapping[str, str]) -> tuple[Path, bool]:
    """Choose the policy file: the flag, else the environment, else the host default.

    Returns:
        the path and whether it was named explicitly (so a missing one is worth saying).

    """
    named = flag or environ.get(ENV)
    if named:
        return Path(named).expanduser(), True
    return DEFAULT_POLICY.expanduser(), False


def exit_status(code: int) -> int:
    """Turn a child's wait status into a shell-style exit code.

    Returns:
        the code, or 128 plus the signal number when the child was killed by a signal.

    """
    return _SIGNAL_BASE - code if code < 0 else code


def _spawn(command: Sequence[str]) -> int:
    """Start `command` beside this process, without a shell and without its descriptors.

    ⚑ NO `subprocess` HERE (W5069, the fence/pyproject.toml paydown): the launcher needs the child's
    pid before it waits, which `posix_spawnp` gives, as `membudget_cli.spawn` does. Popen's
    `close_fds` default is kept by closing, in the child, every descriptor from 3 up that is open
    here, so a lock descriptor the commit holds does not leak into the guarded command.
    ⚑ WHY A LISTING AND NOT `os.POSIX_SPAWN_CLOSEFROM`: CPython 3.13.13 defines that constant only
    when configure finds `posix_spawn_file_actions_addclosefrom_np` (Modules/posixmodule.c, under
    `HAVE_POSIX_SPAWN_FILE_ACTIONS_ADDCLOSEFROM_NP`), and the interpreters fence's venv and
    hooks' venv run (uv's cpython-3.13.13-linux-x86_64-gnu) print `hasattr(os, ...)` False, so
    the constant is not there to use; the listing works on any build. The names are read first
    and each is checked once more, so the descriptor the listing itself held is not asked to
    close. SIGPIPE and SIGXFSZ go back to their defaults in the child, as Popen's
    `restore_signals` had it, because this interpreter ignores SIGPIPE and the command must not
    inherit that.

    Returns:
        the child's pid.

    """
    fd_dir = Path(_FD_DIR)
    held = sorted(int(entry.name) for entry in fd_dir.iterdir() if entry.name.isdigit())
    closing = [
        (os.POSIX_SPAWN_CLOSE, fd)
        for fd in held
        if fd >= _FIRST_CLOSED_FD and (fd_dir / str(fd)).exists()
    ]
    return os.posix_spawnp(
        command[0], list(command), os.environ, file_actions=closing, setsigdef=_RESTORED
    )


def _entries(spec: Spec, guard: Guard, command: Sequence[str], at: str) -> list[triprecord.Entry]:
    """Turn one guard's outcome into the record's entries (W2359).

    A freeze guard's events are its own (`freeze`, `resume:cleared`, `cap:resume`, `cap:kill`); a
    signalling guard that tripped with no event is one `trip` naming what it signalled.

    Returns:
        one entry per event, each with the run's peak reading; empty when nothing happened.

    """
    outcome = guard.outcome
    named: list[tuple[str, tuple[int, ...]]] = []
    if outcome.tripped and not outcome.events:
        named = [("trip", tuple(outcome.signalled))]
    if guard.failed:
        named.append(("error", ()))
    return [_entry(spec, guard, command, (at, kind, pids, 0.0)) for kind, pids in named]


def _entry(
    spec: Spec, guard: Guard, command: Sequence[str], when: tuple[str, str, tuple[int, ...], float]
) -> triprecord.Entry:
    """Build one record entry from the guard's readings so far and one event's time, kind and pids.

    Returns:
        the entry, its peak the highest reading the guard has taken yet.

    """
    at, kind, pids, frozen_s = when
    seen = [value for value in guard.outcome.samples if value is not None]
    return triprecord.Entry(
        at=at,
        guard=spec.row.name,
        event=kind,
        pids=tuple(pids),
        repo=Path.cwd().name,
        command=" ".join(command),
        owner=os.getpid(),
        limit=spec.row.above,
        peak=max(seen) if seen else None,
        frozen_s=frozen_s,
    )


def _live(spec: Spec, guard: Guard, command: Sequence[str], environ: Mapping[str, str]) -> Sink:
    """Make the sink that writes each event of a guard the moment the watcher stamps it.

    ⚑ THE RECORD IS WRITTEN WHILE THE COMMAND RUNS (W3436): a freeze that lasts an hour is in the
    file at its own time with how long it had been frozen, not as one line at the command's exit.
    A `frozen` tick is a reading, not an event, and stays out of the record.

    Returns:
        the function the guard calls with each stamp.

    """

    def sink(stamp: freeze.Stamp) -> None:
        if stamp.event.kind == freeze.SAMPLE:
            return
        at = datetime.fromtimestamp(stamp.at, UTC).isoformat(timespec="seconds")
        kind, pids = stamp.event.kind, stamp.event.pids
        _keep([_entry(spec, guard, command, (at, kind, pids, stamp.frozen_s))], environ)

    return sink


def _keep(entries: Sequence[triprecord.Entry], environ: Mapping[str, str]) -> None:
    """Append the entries to the trip record and refresh the counter; say so when it fails.

    ⚑ A RECORD THAT CANNOT BE WRITTEN NEVER CHANGES THE COMMAND'S STATUS: the guard protects the
    machine, and a full disk must not turn a finished gate into a failed one.
    """
    if not entries:
        return
    record = triprecord.record_path(environ)
    try:
        triprecord.append(record, entries)
        triprecord.write_counter(record)
    except OSError as fault:
        sys.stderr.write(f"guard: the trip record {record} was not written: {fault}\n")


def run(command: Sequence[str], specs: Sequence[Spec], environ: Mapping[str, str]) -> int:
    """Run `command` with one guard per spec beside it.

    Returns:
        the command's exit status.

    """
    child = _spawn(command)
    guards: list[Guard] = []
    with ExitStack() as stack:
        for spec in specs:
            read = reader(spec.endpoint, spec.query, environ)
            guard = Guard(spec.row, child, read)
            guard.emit = _live(spec, guard, command, environ)
            guards.append(stack.enter_context(guard))
        code = os.waitstatus_to_exitcode(os.waitpid(child, 0)[1])
    at = datetime.now(UTC).isoformat(timespec="seconds")
    for spec, guard in zip(specs, guards, strict=True):
        _keep(_entries(spec, guard, command, at), environ)
        if guard.failed:
            sys.stderr.write(f"guard {spec.row.name}: FAILED {guard.failed}\n")
        for event in guard.outcome.events:
            sys.stderr.write(f"guard {spec.row.name}: {event.kind} {list(event.pids)}\n")
        if guard.outcome.tripped and not guard.outcome.events:
            sent = guard.outcome.signalled or f"nothing (no process named {spec.row.target})"
            sys.stderr.write(
                f"guard {spec.row.name}: TRIPPED over {spec.row.above:g} for "
                f"{spec.row.hold} samples; signalled {sent}\n"
            )
    return exit_status(code)


def parse(argv: Sequence[str]) -> tuple[str | None, list[str]] | None:
    """Split `[--policy FILE] -- CMD...`.

    Returns:
        the policy flag and the command, or None for a usage error.

    """
    args = list(argv)
    if "--" not in args:
        return None
    cut = args.index("--")
    head, command = args[:cut], args[cut + 1 :]
    flag: str | None = None
    if head[:1] == ["--policy"] and len(head) == _POLICY_ARGS:
        flag = head[1]
    elif head:
        return None
    return (flag, command) if command else None


def main(argv: Sequence[str] | None = None) -> int:
    """Run the command under the guards the policy declares.

    Returns:
        the command's exit status; 2 for a usage error.

    """
    parsed = parse(sys.argv[1:] if argv is None else argv)
    if parsed is None:
        sys.stderr.write(_USAGE)
        return EXIT_USAGE
    flag, command = parsed
    path, explicit = policy_path(flag, os.environ)
    if explicit and not path.is_file():
        sys.stderr.write(f"guard_cli: policy {path} does not exist; running unguarded\n")
    try:
        specs = load(path)
    except PolicyError as problem:
        sys.stderr.write(f"guard_cli: policy {path} is wrong; running UNGUARDED:\n")
        sys.stderr.writelines(f"  {line}\n" for line in problem.problems)
        specs = []
    return run(command, specs, os.environ)


if __name__ == "__main__":
    sys.exit(main())
