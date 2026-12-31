# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Read the five guards a slot word takes itself, one typed answer each (W4385, github:W454).

⚑⚑ A GUARD READING IS TAKEN, NEVER HANDED IN. A word whose guard lines were typed by the session
that asks for it is a claim about the host written by the party it favours; the same reading taken
by a program from the host is a fact. `take` runs one reader per guard of `GUARDS`, in that order,
and answers `Taken` with the readings or `Held` naming the first guard that is not clear and why.
`grant` is the one path that builds a `Word` from them, and it takes no guard text.

⚑ EACH READER ANSWERS `Clear` OR `Held`, AND NOTHING IS ASSUMED. A reading that cannot be made (no
queue repository under the root, a tool that exits oddly, output that is not the expected shape,
no p99 sample) is `Held`, never clear: a missing reading is not a quiet host.

⚑ THE FIVE, from the host's protocol: no bazel test, build or run process; `--in-gate` empty for
every queue repository under the root; the kine p99 strictly under the limit; origin main equal to
the base the word is granted over; the stack's ref equal to its tip sha. The limit and the p99
reader are the caller's, read from the fence policy, so this dist stays a leaf with no fence
dependency.

⚑ THE LANDER RUNS `take` AGAIN AT SUBMIT AND NEVER TRUSTS THE MARK: readings change, so the word's
readings say what was true when it was granted and the submit's say what is true now (W4564).

CONSUMED BY: the grant and the submit (W4564).
"""

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from mikemol.marks.records import GUARDS, Guard, Json
from mikemol.marks.writer import Run, default_run

BAZEL = "^[^ ]*bazel (test|build|run)"
"""The host's own pattern: a process whose PROGRAM is bazel, not any whose arguments say so."""
QUEUE = Path(".claude") / "paths-forward.json"
NOT_MATCHED = 1
"""pgrep's exit code for no process matched."""

type P99 = Callable[[], float | None]


@dataclass(frozen=True)
class Clear:
    """One guard is clear.

    Attributes:
        name: the guard, one of `GUARDS`.
        reading: what was read, on one line.

    """

    name: str
    reading: str


@dataclass(frozen=True)
class Held:
    """One guard is not clear, or could not be read.

    Attributes:
        name: the guard, one of `GUARDS`.
        why: what was read or why nothing could be.

    """

    name: str
    why: str


@dataclass(frozen=True)
class Taken:
    """Every guard is clear.

    Attributes:
        guards: the readings, in the order of `GUARDS`.

    """

    guards: tuple[Guard, ...]


@dataclass(frozen=True)
class Want:
    """What the word is about, which two guards compare the host with.

    Attributes:
        repo: the repository the stack lands in, by directory name.
        base: the origin main the word is granted over, in full.
        ref: the ref the stack's tip is read from.
        sha: the stack's tip commit, in full.

    """

    repo: str
    base: str
    ref: str
    sha: str


@dataclass(frozen=True)
class Tools:
    """The host's own readers the caller supplies.

    Attributes:
        commit: the commit tool to ask `--in-gate --json` of each queue repository.
        p99: reads the kine p99 in seconds, or None when there is no sample.
        limit: the p99 at or above which the guard holds, in seconds. It is read from the fence
            guard policy (the kine-latency row's limit), never typed by a caller as a literal.

    """

    commit: str
    p99: P99
    limit: float


def _bazel(run: Run) -> Clear | Held:
    done = run(["pgrep", "-af", BAZEL], "")
    if done.returncode == NOT_MATCHED:
        return Clear("bazel_processes", "no bazel test, build or run process")
    if done.returncode == 0:
        found = len([line for line in done.stdout.splitlines() if line.strip()])
        return Held("bazel_processes", f"{found} bazel test, build or run process(es) running")
    return Held("bazel_processes", f"pgrep exited {done.returncode}, so nothing was read")


def _queues(root: Path) -> list[Path]:
    return sorted(path for path in root.iterdir() if (path / QUEUE).is_file())


def _flying(tools: Tools, where: Path, run: Run) -> int | str:
    # How many are in flight in one repository, or why that could not be read.
    done = run([tools.commit, str(where), "--in-gate", "--json"], "")
    if done.returncode != 0:
        return f"{where.name}: --in-gate exited {done.returncode}"
    try:
        doc: Json = json.loads(done.stdout)
    except ValueError:
        return f"{where.name}: --in-gate did not print JSON"
    if not isinstance(doc, list):
        return f"{where.name}: --in-gate did not print a list"
    return len(doc)


def _in_gate(root: Path, tools: Tools, run: Run) -> Clear | Held:
    where = _queues(root) if root.is_dir() else []
    if not where:
        return Held("in_gate", "no queue repository under the root, so nothing was read")
    for repo in where:
        flying = _flying(tools, repo, run)
        if isinstance(flying, str):
            return Held("in_gate", flying)
        if flying:
            return Held("in_gate", f"{repo.name} has {flying} in flight or queued")
    return Clear("in_gate", f"empty for {len(where)} queue repositories")


def _kine(tools: Tools) -> Clear | Held:
    value = tools.p99()
    if value is None:
        return Held("kine_p99", "no p99 sample, so nothing was read")
    if value >= tools.limit:
        return Held("kine_p99", f"p99 {value:.2f}s is not under the limit {tools.limit:.2f}s")
    return Clear("kine_p99", f"p99 {value:.2f}s, limit {tools.limit:.2f}s")


def _origin(root: Path, want: Want, run: Run) -> Clear | Held:
    done = run(["git", "-C", str(root / want.repo), "ls-remote", "origin", "refs/heads/main"], "")
    words = done.stdout.split()
    if done.returncode != 0 or not words:
        return Held("origin_main", f"ls-remote exited {done.returncode}, so nothing was read")
    if words[0] != want.base:
        return Held("origin_main", f"origin main is {words[0]}, not the base {want.base}")
    return Clear("origin_main", words[0])


def _ref(root: Path, want: Want, run: Run) -> Clear | Held:
    argv = ["git", "-C", str(root / want.repo), "rev-parse", "--verify", "--quiet"]
    done = run([*argv, f"{want.ref}^{{commit}}"], "")
    found = done.stdout.strip()
    if done.returncode != 0 or not found:
        return Held("ref_equals_sha", f"{want.ref} does not exist")
    if found != want.sha:
        return Held("ref_equals_sha", f"{want.ref} is {found}, not the tip {want.sha}")
    return Clear("ref_equals_sha", found)


def take(root: Path, want: Want, tools: Tools, run: Run = default_run) -> Taken | Held:
    """Read every guard, in the order of `GUARDS`, and stop at the first that is not clear.

    Returns:
        `Taken` with one reading per guard, or `Held` naming the first guard not clear.

    """
    readers: dict[str, Callable[[], Clear | Held]] = {
        "bazel_processes": lambda: _bazel(run),
        "in_gate": lambda: _in_gate(root, tools, run),
        "kine_p99": lambda: _kine(tools),
        "origin_main": lambda: _origin(root, want, run),
        "ref_equals_sha": lambda: _ref(root, want, run),
    }
    taken: list[Guard] = []
    for name in GUARDS:
        answer = readers[name]()
        if isinstance(answer, Held):
            return answer
        taken.append(Guard(answer.name, answer.reading))
    return Taken(tuple(taken))
