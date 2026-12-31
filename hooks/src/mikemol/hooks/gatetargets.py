# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""`mikemol-gate-targets REPO BEP TESTLOGS`: a gate's per-target measurements, to the metrics store.

W1783, W1735. The operator's ruling (2026-10-20, line 88070 of the host transcript): luthen collects
metrics into victoria and trains the model on the history; the budgets and the SMT knee come back as
series. This is mtools' side, the emit, to the contract luthen fixed on luthen-observability:W1463:

    mikemol.gate.target.cpu.seconds | .wall.seconds | .children | .peak.rss.mb
        {target, kind, repo}, kind in mutants|pytest|other, at the time the test finished
        (`.peak.rss.mb` only when the shard line ends `peak_rss_mb=M`, W3385)
    mikemol.gate.cell.cpu.seconds {target, kind=mutants, cell, repo}   one per mutants cell (W2804)
    mikemol.gate.run.emitted{repo}   the number of targets emitted in this run, 0 when all cached
    mikemol.gate.run.measured{repo}  how many of those had a CPU row, from a log this run wrote
    mikemol.gate.run.refused{repo}   how many of their logs were never read, for either reason below
    mikemol.gate.run.undated{repo}   of those, how many because the run's start was unknown
    mikemol.gate.target.failed {target, kind, repo}   1 when the final attempt did not pass, else 0

⚑ THE FAILED SAMPLE IS THE TARGET HALF OF A FAILURE HISTORY (W1800, W1719): a target's record over
prior runs is then a metrics query, and needs no key to the build event service (a BuildBuddy search
answers 403 without one, W1715). Every fresh result whose events carry a status is a sample, passing
ones as 0, because a history with only the failures in it cannot say whether the target ran.

⚑ A CACHED RESULT IS NOT EMITTED. Bazel replays an old test's result with its old log, so sending it
would put a measurement from an earlier run at today's time. Only a result that ran in this
invocation is a sample. The count of those, including zero, is `mikemol.gate.run.emitted`, so a
fully cached gate, a day with no gate and a dead emitter are three different readings.

⚑ A LOG OLDER THAN THE RUN IS REFUSED BY NAME (W5044): a leftover `test.log` from before a target
was sharded was read as today's for 14 days (nemik's test_codon_census, 1468.6), and every sample
passed a freshness check because freshness was judged by when a sample was SENT, not by which run
made it. A log whose mtime precedes the invocation's start sends no value and is counted and
named. A build-event file with NO started event gives no start to date a log against, so every
log of that run is refused too, and counted apart as `undated`: a truncated file or a killed
client must not read a leftover as fresh. The run record is the class check, with no run id in
any label (a run id would make new series each run): `emitted` less `measured` less `refused`
is what was not read at all.

⚑ A SHARDED TARGET IS ONE RESULT (W4328): bazel sends one testResult event per shard, so the
target's wall time is its longest shard's, its status is the first shard that did not pass (a
failed shard before a later passing one is still a failure), and it ran fresh when any shard did.

⚑ THE BUILD EVENTS GIVE THE LABEL, STATUS, WALL TIME AND WHEN; THE LOG GIVES THE CPU. The BEP's log
URIs are remote `bytestream://` blobs, not local files, so the shard line (`shard cpu=S children=K
idle_wall=W`, W1769) is read from the local testlogs directory, which `bazel info bazel-testlogs`
prints as a real path. Retired instructions and cycles are not emitted yet: nothing records them
per target (W1779).

⚑ THE SEND IS A BATCH, NOT A PROCESS PER SAMPLE (`mikemol-otlp metrics`, W1784), in chunks of
`CHUNK` rows so each fits an OS pipe without blocking. BEST EFFORT, NEVER CHANGING A VERDICT: no
binary or store, or a failed spawn, means nothing is sent and the exit is still 0.
"""

import json
import os
import re
import sys
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from operator import itemgetter
from pathlib import Path

from mikemol.hooks.commit_span import binary, store_named
from mikemol.hooks.vlogdetach import spawn_with_stdin

SERVICE = "mikemol-gate"
CPU = "mikemol.gate.target.cpu.seconds"
WALL = "mikemol.gate.target.wall.seconds"
CHILDREN = "mikemol.gate.target.children"
PEAK_RSS = "mikemol.gate.target.peak.rss.mb"
FAILED = "mikemol.gate.target.failed"
CELL_CPU = "mikemol.gate.cell.cpu.seconds"
RUN_SECONDS = "mikemol.gate.run.seconds"
PASSED = "PASSED"
EMITTED = "mikemol.gate.run.emitted"
MEASURED = "mikemol.gate.run.measured"
REFUSED = "mikemol.gate.run.refused"
UNDATED = "mikemol.gate.run.undated"
MUTANTS = "mutants"
PYTEST = "pytest"
OTHER = "other"
CHUNK = 100
MILLIS = 1_000_000
EXIT_USAGE = 2
ARGUMENTS = 3
_LABEL = re.compile(r"//[A-Za-z0-9_./-]*:[A-Za-z0-9_.+/-]+")
_SHARD = re.compile(r"shard cpu=([0-9.]+)s children=(\d+) idle_wall=[0-9.]+s")
_PEAK = re.compile(r"shard cpu=[0-9.]+s children=\d+ idle_wall=[0-9.]+s peak_rss_mb=(\d+)")
_CELL = re.compile(r"^cell cpu=([0-9.]+)s (\S+)", re.MULTILINE)
_SHARD_DIR = re.compile(r"^shard_([0-9]+)_of_([0-9]+)$")

type Row = dict[str, object]
type Spawn = Callable[[Sequence[str], str], None]
type Reader = Callable[[str], str | None]


@dataclass(frozen=True, slots=True)
class Result:
    """One test target's result in this invocation, as the build events state it."""

    label: str
    wall_s: float
    cached: bool
    finished_ns: int
    status: str = ""
    shard: int = 0


def _result_of(event: object) -> Result | None:
    """Read one event as a test result.

    Returns:
        the Result, or None when it is not a well-formed test-result event.

    """
    if not isinstance(event, dict):
        return None
    ident, body = event.get("id"), event.get("testResult")
    if not isinstance(ident, dict) or not isinstance(body, dict):
        return None
    key = ident.get("testResult")
    label = key.get("label") if isinstance(key, dict) else None
    if not isinstance(label, str) or not _LABEL.fullmatch(label):
        return None
    try:
        wall_ms = int(body["testAttemptDurationMillis"])
        start_ms = int(body["testAttemptStartMillisEpoch"])
    except (KeyError, ValueError, TypeError):
        return None
    info = body.get("executionInfo")
    remote = isinstance(info, dict) and bool(info.get("cachedRemotely"))
    cached = bool(body.get("cachedLocally")) or remote
    status = body.get("status")
    shard = key.get("shard") if isinstance(key, dict) else None
    finished_ns = (start_ms + wall_ms) * MILLIS
    return Result(
        label,
        wall_ms / 1000.0,
        cached,
        finished_ns,
        status if isinstance(status, str) else "",
        shard if isinstance(shard, int) else 0,
    )


def merged(shards: Sequence[Result]) -> Result:
    """Merge one target's shard results into the target's result (W4328).

    ⚑ THE SHARDS RUN TOGETHER, SO THE TARGET'S WALL TIME IS THE LONGEST SHARD'S, NOT THE LAST
    EVENT'S, and a shard that failed before a later one passed is a failure: the status is the
    first shard's that did not pass, and PASSED only when every shard did. The target is cached
    only when every shard was, and finished when the last shard did.

    Returns:
        the one Result of the target (the shard itself when there is one).

    """
    unpassed = [each.status for each in shards if each.status != PASSED]
    return Result(
        shards[0].label,
        max(each.wall_s for each in shards),
        all(each.cached for each in shards),
        max(each.finished_ns for each in shards),
        unpassed[0] if unpassed else PASSED,
        0,
    )


def results_of(lines: Iterable[str]) -> list[Result]:
    """Read the test results out of a build-event JSON file, one per target.

    ⚑ THE LAST ATTEMPT OF A SHARD WINS (a retried flaky test is one measurement, its final one),
    and a line that is not JSON, or an event that is not a test result, is skipped: the file is
    bazel's, and a gate must not fail because it is read. A target's shards are then ONE result
    (`merged`), because bazel sends one event a shard (W4328).

    Returns:
        one Result per target, in first-seen order.

    """
    found: dict[tuple[str, int], Result] = {}
    for line in lines:
        try:
            event: object = json.loads(line)
        except ValueError:
            continue
        made = _result_of(event)
        if made is not None:
            found[made.label, made.shard] = made
    grouped: dict[str, list[Result]] = {}
    for each in found.values():
        grouped.setdefault(each.label, []).append(each)
    return [merged(group) for group in grouped.values()]


def _millis(event: object, section: str, field: str) -> int | None:
    # One int64 millisecond field of a build event's body, which JSON spells as a string.
    if not isinstance(event, dict):
        return None
    body = event.get(section)
    raw = body.get(field) if isinstance(body, dict) else None
    try:
        return int(raw) if isinstance(raw, str | int) else None
    except ValueError:
        return None


@dataclass(frozen=True, slots=True)
class Undated:
    """A run whose build-event file has no started event, so no log can be dated against it."""


def started_ns(lines: Iterable[str]) -> int | Undated:
    """Read when the build began, the line before which no test log is this run's (W5044).

    Returns:
        the started event's time in nanoseconds, or `Undated` when the file has no started event:
        a log cannot be dated against a start nobody knows, so the reader refuses every log then.

    """
    start = None
    for line in lines:
        try:
            event: object = json.loads(line)
        except ValueError:
            continue
        start = _millis(event, "started", "startTimeMillis") or start
    return Undated() if start is None else start * MILLIS


def run_seconds(lines: Iterable[str]) -> float | None:
    """Read the build's own wall time out of its started and finished events (W1801).

    ⚑ THE WHOLE-GATE SERIES THE MEDIAN AND THE FRESHNESS ALERT NEED (W1748, W1781): per-target
    samples cannot say how long the gate took. The two events carry the build's start and finish in
    milliseconds, so the difference is the bazel run, not the hook around it.

    Returns:
        the seconds between the started and the finished event, or None when either is absent or
        the finish precedes the start.

    """
    start = finish = None
    for line in lines:
        try:
            event: object = json.loads(line)
        except ValueError:
            continue
        start = _millis(event, "started", "startTimeMillis") or start
        finish = _millis(event, "finished", "finishTimeMillis") or finish
    if start is None or finish is None or finish < start:
        return None
    return (finish - start) / 1000.0


def kind_of(label: str) -> str:
    """Name what sort of target this is.

    Returns:
        `mutants` for a `:mutants` target or shard, `pytest` for a `:test_*` one, else `other`.

    """
    name = label.rsplit(":", 1)[-1]
    if name == "mutants" or name.startswith("mutants_"):
        return MUTANTS
    return PYTEST if name.startswith("test_") else OTHER


def shard_line(text: str) -> tuple[float, int] | None:
    """Read the runner's CPU line out of a test log (W1769), summed over every such line (W3284).

    ⚑ A SHARDED TARGET'S TEXT CARRIES ONE LINE PER SHARD (`log_reader` joins the shard logs), and
    the target's CPU is their sum: reading the first alone made a three-shard target report one
    shard's CPU, or a constant.

    Returns:
        (CPU seconds, children) summed over the log's lines, or None when it carries no such line.

    """
    found = list(_SHARD.finditer(text))
    if not found:
        return None
    return (
        sum(float(line.group(1)) for line in found),
        sum(int(line.group(2)) for line in found),
    )


def peak_rss_lines(text: str) -> list[float]:
    """Read the peak resident set a py_test's shard line states (W3385).

    ⚑ A LIST, ZERO OR ONE LONG, NOT A NONE: a mutants shard's line has no `peak_rss_mb=` field,
    so the absence is a reading, and a series that never reads an absence as a zero is the one a
    memory capacity can be sized from.

    Returns:
        the first line's peak in megabytes, or an empty list when no line carries one.

    """
    return [float(found.group(1)) for found in _PEAK.finditer(text)][:1]


def cell_lines(text: str) -> list[tuple[str, float]]:
    """Read each cell's CPU line out of a mutants shard log (W2805, W2804).

    ⚑ THE CELL ID IS THE STABLE ONE the runner prints (`<file>::<site or declared name>`), never a
    run id, so the series' label set is the same from gate to gate and does not grow per run.

    Returns:
        (cell id, CPU seconds) in log order; a line that does not parse is skipped.

    """
    return [(found.group(2), float(found.group(1))) for found in _CELL.finditer(text)]


@dataclass(frozen=True, slots=True)
class Unsharded:
    """A target's folder that holds no shard directory: its own `test.log` is the log."""


@dataclass(frozen=True, slots=True)
class Shards:
    """A whole set of shard directories, shard_1_of_N to shard_N_of_N for one N."""

    logs: tuple[Path, ...]


@dataclass(frozen=True, slots=True)
class Partial:
    """Shard directories that are not one whole set: missing, repeated or of two shard counts."""


type ShardSet = Unsharded | Shards | Partial


def _shard_logs(folder: Path) -> ShardSet:
    """Sort a target's folder into no shards, one whole set of shards, or a set that is not whole.

    ⚑ A PARTIAL SET IS REFUSED: the directories must be shard_1_of_N to shard_N_of_N for one N, or
    the target gets no CPU row rather than a sum that misses a shard.

    ⚑ EVERY DIRECTORY IS KEPT AS A (NUMBER, COUNT) PAIR, NEVER KEYED BY NUMBER ALONE: after a
    target's shard count goes from 3 to 2 a stale `shard_1_of_3` to `shard_3_of_3` can sit beside
    the new `shard_1_of_2` and `shard_2_of_2`. Keyed by number, the second set overwrote the first
    by listing order, and which set read as current depended on the filesystem. Two counts, or one
    number twice, is a Partial set whatever order the directory lists in.

    Returns:
        Unsharded when the folder holds no shard directory, Partial when what it holds is not one
        whole set, else Shards with each shard's `test.log` in shard order.

    """
    found: list[tuple[int, int, Path]] = []
    for entry in folder.iterdir():
        named = _SHARD_DIR.match(entry.name)
        if named:
            found.append((int(named.group(1)), int(named.group(2)), entry))
    if not found:
        return Unsharded()
    counts = {count for _, count, _ in found}
    numbers = sorted(number for number, _, _ in found)
    if len(counts) != 1 or numbers != list(range(1, next(iter(counts)) + 1)):
        return Partial()
    ordered = sorted(found, key=itemgetter(0))
    return Shards(tuple(entry / "test.log" for _, _, entry in ordered))


class LogReader:
    """The reader of a target's log under a testlogs directory, which names the logs it refuses.

    ⚑ A SHARDED TARGET HAS NO `test.log` OF ITS OWN (nemik:W2753, W3284): its logs sit in
    `shard_K_of_N` directories, and a top-level file there is a leftover from before it was sharded,
    so a shard directory wins over it.

    ⚑ A LOG OLDER THAN THE RUN IS NOT THIS RUN'S (W5044): one whose mtime precedes `not_before_ns`
    is never read. Its label goes to `refused`, in the order asked, and the target gets no CPU row.
    With no start at all (`Undated`) no log can be dated, so every log is refused, and its label
    also goes to `undated`.
    """

    def __init__(self, testlogs: Path, not_before_ns: int | Undated = 0) -> None:
        """Read logs under `testlogs`, none of which may predate `not_before_ns` (0: no bound)."""
        self._testlogs = testlogs
        self._not_before_ns = not_before_ns
        self.refused: list[str] = []
        self.undated: list[str] = []

    def __call__(self, label: str) -> str | None:
        """Read one target's log.

        Returns:
            the log's text (a sharded target's shard logs joined), or None when the log is
            unreadable, the shard set is partial, a log predates the run or the run is undated
            (then named in `refused`, and in `undated` for the second).

        """
        package, _, name = label.removeprefix("//").partition(":")
        folder = self._testlogs / package / name
        try:
            shards = _shard_logs(folder)
            if isinstance(shards, Partial):
                return None
            logs = shards.logs if isinstance(shards, Shards) else (folder / "test.log",)
            return self._read(label, logs)
        except OSError:
            return None

    def _read(self, label: str, logs: Sequence[Path]) -> str | None:
        # The logs' text, or None (naming `label`) when the run's start cannot date them as fresh.
        stamps = [log.stat().st_mtime_ns for log in logs]
        bound = self._not_before_ns
        if isinstance(bound, Undated):
            self.undated.append(label)
        elif not any(stamp < bound for stamp in stamps):
            return "\n".join(log.read_text(encoding="utf-8", errors="replace") for log in logs)
        self.refused.append(label)
        return None


def log_reader(testlogs: Path, not_before_ns: int | Undated = 0) -> LogReader:
    """Build the reader of a target's log under a testlogs directory (see `LogReader`).

    Returns:
        the reader, a function from a label to the log's text or None.

    """
    return LogReader(testlogs, not_before_ns)


def _row(name: str, value: float, time_ns: int, fields: Mapping[str, str]) -> Row:
    return {"name": name, "value": value, "time_ns": time_ns, "fields": dict(fields)}


def _rows_of_result(result: Result, read: Reader) -> list[Row]:
    """Turn one fresh result into its gauge rows.

    Returns:
        the wall row, and the CPU and children rows when the target's log has the shard line,
        and the peak-memory row when that line says `peak_rss_mb=` (W3385),
        whatever the target's kind (W3527: a peer's runner prints it for its own `other` targets).

    """
    kind = kind_of(result.label)
    fields = {"target": result.label, "kind": kind}
    rows = [_row(WALL, result.wall_s, result.finished_ns, fields)]
    if result.status:
        failed = 0.0 if result.status == PASSED else 1.0
        rows.append(_row(FAILED, failed, result.finished_ns, fields))
    text = read(result.label)
    shard = shard_line(text) if text else None
    if shard is not None:
        rows.extend(
            [
                _row(CPU, shard[0], result.finished_ns, fields),
                _row(CHILDREN, shard[1], result.finished_ns, fields),
            ]
        )
    if text:
        rows.extend(
            _row(PEAK_RSS, peak, result.finished_ns, fields) for peak in peak_rss_lines(text)
        )
    if kind == MUTANTS and text:
        rows.extend(
            _row(CELL_CPU, cpu, result.finished_ns, {**fields, "cell": cell})
            for cell, cpu in cell_lines(text)
        )
    return rows


def rows_of(results: Iterable[Result], read: Reader, now_ns: int) -> list[Row]:
    """Turn the fresh results into gauge rows, led by the per-run count.

    Returns:
        the `run.emitted` row (a value of 0 when every result was cached), then each uncached
        target's rows, every one `{name, value, time_ns, fields}`.

    """
    fresh = [result for result in results if not result.cached]
    rows = [_row(EMITTED, len(fresh), now_ns, {})]
    for result in fresh:
        rows.extend(_rows_of_result(result, read))
    return rows


def run_record(
    rows: Sequence[Row], refused: Sequence[str], undated: Sequence[str], now_ns: int
) -> list[Row]:
    """State what the run read: the targets with a CPU row and the logs refused (W5044).

    ⚑ THE CLASS CHECK, WITH NO RUN ID IN A LABEL: `emitted` less `measured` less `refused` is the
    number of fresh targets whose log was not read at all (unreadable, partial or absent), so a
    run that measures nothing of a third of its CPU shows on its first day.

    Returns:
        the `run.measured`, `run.refused` and `run.undated` rows.

    """
    measured = sum(1 for row in rows if row["name"] == CPU)
    return [
        _row(MEASURED, measured, now_ns, {}),
        _row(REFUSED, len(refused), now_ns, {}),
        _row(UNDATED, len(undated), now_ns, {}),
    ]


def plan(program: str, repo: str, rows: Sequence[Row]) -> list[tuple[list[str], str]]:
    """Build the children a run starts, each with the JSON lines for its stdin.

    ⚑ EVERY ROW CARRIES THE `repo` LABEL, as the contract's labels are `{target, kind, repo}` and
    `run.emitted` has `repo` alone.

    Returns:
        one `mikemol-otlp metrics` argv and its text per chunk of `CHUNK` rows.

    """
    argv = [program, "metrics", "--service", SERVICE, "--namespace", repo]
    labelled = [{**row, "fields": {**_fields_of(row), "repo": repo}} for row in rows]
    chunks = [labelled[i : i + CHUNK] for i in range(0, len(labelled), CHUNK)]
    return [(argv, "".join(json.dumps(row) + "\n" for row in chunk)) for chunk in chunks]


def _fields_of(row: Row) -> dict[str, str]:
    fields = row["fields"]
    return {str(k): str(v) for k, v in fields.items()} if isinstance(fields, dict) else {}


def emit(
    repo: str,
    rows: Sequence[Row],
    env: Mapping[str, str],
    spawn: Spawn = spawn_with_stdin,
) -> bool:
    """Start the children for a finished gate, when a binary and a store exist.

    Returns:
        whether every child was started; False with no binary or store, or a failed spawn.

    """
    program = binary(env)
    if program is None or not store_named(env):
        return False
    try:
        for argv, text in plan(program, repo, rows):
            spawn(argv, text)
    except OSError:
        return False
    return True


def main(argv: Sequence[str] | None = None, spawn: Spawn = spawn_with_stdin) -> int:
    """Read a gate's build events and test logs and ship the fresh targets' measurements.

    Returns:
        0 once the arguments are right (a send that cannot start changes nothing), or 2 with
        usage when REPO, BEP and TESTLOGS are not all given or the BEP file cannot be read.

    """
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != ARGUMENTS:
        sys.stderr.write("usage: mikemol-gate-targets REPO BEP-FILE TESTLOGS-DIR\n")
        return EXIT_USAGE
    repo, bep, testlogs = args
    try:
        lines = Path(bep).read_text(encoding="utf-8").splitlines()
    except OSError as err:
        sys.stderr.write(f"mikemol-gate-targets: cannot read {bep}: {err}\n")
        return EXIT_USAGE
    results = results_of(lines)
    now_ns = time.time_ns()
    reader = log_reader(Path(testlogs), started_ns(lines))
    rows = rows_of(results, reader, now_ns)
    rows.extend(run_record(rows, reader.refused, reader.undated, now_ns))
    elapsed = run_seconds(lines)
    if elapsed is not None:
        rows.append(_row(RUN_SECONDS, elapsed, now_ns, {}))
    sent = emit(repo, rows, os.environ, spawn)
    sys.stdout.write(f"gate targets: {rows[0]['value']} fresh of {len(results)}, sent={sent}\n")
    for label in reader.refused:
        why = (
            "undatable: the run's start is unknown"
            if label in reader.undated
            else "older than this run"
        )
        sys.stdout.write(f"gate targets: refused {label}: its log is {why}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
