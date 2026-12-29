# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Attribute the bytes a gate run writes to the class of process that wrote them (W4928).

    python -m mikemol.buildtel.writesampler --until-pid PID --stack NAME [--device MAJ:MIN]
        [--interval SECONDS] [--cpu-seconds N]

⚑ WHY IT EXISTS: a full-grid gate writes about 205 GB to md127 (W4926), and the cgroup's `io.stat`
says how much, never which process wrote it. This reads `/proc/<pid>/io` of this user's processes
once per interval until the gate's lander (`--until-pid`) is gone, keeps the LAST reading it saw of
each process, and pushes one total per class of command through `mikemol-otlp metrics`.

⚑ A TOTAL IS LAST MINUS FIRST, NOT THE LIFETIME COUNTER: a process that was already running at the
first read (the bazel server, started hours before the gate) carries every byte it wrote before the
gate in `write_bytes`, so the first reading of it is kept and subtracted. A process first seen
after the first read starts from 0, as it did start after it.

⚑ WHAT IT CANNOT SEE, SAID IN THE SERIES: a process that starts and ends between two readings is
never read, and a reading of a process is the counter at the last look, not at its exit. The
cgroup's bytes to the same device over the same span are pushed beside the classes, so a reader
takes `attributed / device` as the coverage and does not read the classes as a partition.
`/proc/<pid>/io` counts writes to EVERY block device and the device line is one device, so the ratio
is a coverage figure only when the classes wrote nowhere else (the series' description says so).
When the cgroup's `io.stat` cannot be read or has no line for the device, NO device line is sent
and the run says why on stderr and exits 4: a missing figure is never pushed as a zero.

⚑ THE CLASSES ARE BY ARGV, SO ONE PROCESS IS ONE CLASS: the mutation runner's own process does
the tree copies, the sibling link farm and the interpreter copy, and they are one class here
(`mutation-runner`); its pytest children are `suite`. Splitting the runner's own work is the
runner's phase report, not this tool.

⚑ IT READS ONLY `/proc` ENTRIES OWNED BY THE CALLING UID, runs under its own `RLIMIT_CPU`, and ends
when the named pid does. It is not a bazel client.
"""

import enum
import json
import os
import resource
import sys
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path

from mikemol.buildtel import proc, targetsend

SERVICE = "mikemol-gate-writes"
NANOS = 1_000_000_000
EXIT_USAGE = 2
EXIT_NOT_SENT = 3
EXIT_NO_DEVICE = 4
CLASSES = ("mutation-runner", "suite", "sandbox", "bazel-server", "gate", "other")
SANDBOX_TOOLS = frozenset({"linux-sandbox", "process-wrapper"})
STAT_AFTER_COMM = 19
DEFAULT_INTERVAL = 1.0
DEFAULT_CPU_SECONDS = 900
DEFAULT_DEVICE = "9:127"
FLAGS = frozenset({"--until-pid", "--stack", "--device", "--interval", "--cpu-seconds"})


@dataclass(frozen=True)
class Proc:
    """One reading of one process: who it is and what its io counters said."""

    pid: int
    started: int
    argv: tuple[str, ...]
    write_bytes: int
    write_calls: int


@dataclass(frozen=True)
class Total:
    """What one class of command wrote: bytes, write calls and how many processes."""

    write_bytes: int
    write_calls: int
    processes: int


@dataclass(frozen=True)
class Span:
    """One process over the sampled span: the counters at the first read, and the last reading."""

    first_bytes: int
    first_calls: int
    last: Proc


Seen = dict[tuple[int, int], Span]
Scan = Callable[[], list[Proc]]


def classify(argv: Sequence[str]) -> str:
    """Name the class of command an argv is, from the closed `CLASSES`.

    Returns:
        the class: the bazel server by its process title, a sandbox tool by its program name, the
        mutation runner by its script's exact name, a test suite by `pytest`, the gate by its
        command, else `other`.

    """
    first = Path(argv[0]).name if argv else ""
    names = {Path(arg).name for arg in argv}
    rules = (
        ("bazel-server", first.startswith("bazel(")),
        ("sandbox", first in SANDBOX_TOOLS),
        ("mutation-runner", "mutate_runner.py" in names),
        ("suite", "pytest" in argv or "pytest_main.py" in names),
        ("gate", "mikemol-commit" in names),
    )
    return next((name for name, hit in rules if hit), "other")


def merge(seen: Seen, procs: Iterable[Proc], *, initial: bool) -> None:
    """Fold one scan into `seen`: a new process keeps its first counters, a known one its latest.

    ⚑ A PID IS REUSED, ITS START TIME IS NOT: two processes that held one pid are two keys, so one
    never overwrites the other. A reading with fewer bytes than the kept one is a stale read.
    ⚑ ONLY THE FIRST SCAN'S COUNTERS ARE A BASELINE (`initial`): a process already running then
    wrote some of its lifetime bytes before the span began, while one first seen later started after
    the span did and counts from 0.
    """
    for each in procs:
        key = (each.pid, each.started)
        kept = seen.get(key)
        if kept is None:
            base = (each.write_bytes, each.write_calls) if initial else (0, 0)
            seen[key] = Span(base[0], base[1], each)
        elif each.write_bytes >= kept.last.write_bytes:
            seen[key] = Span(kept.first_bytes, kept.first_calls, each)


def totals(seen: Seen) -> dict[str, Total]:
    """Add each process's last-minus-first counters up per class, every class present.

    Returns:
        the `Total` of each name in `CLASSES`.

    """
    sums = {name: [0, 0, 0] for name in CLASSES}
    for each in seen.values():
        row = sums[classify(each.last.argv)]
        row[0] += each.last.write_bytes - each.first_bytes
        row[1] += each.last.write_calls - each.first_calls
        row[2] += 1
    return {name: Total(row[0], row[1], row[2]) for name, row in sums.items()}


class Field(enum.Enum):
    """The `/proc` fields a reading cannot do without."""

    WRITE_BYTES = "no write_bytes in the io body"
    SYSCW = "no syscw in the io body"
    STARTED = "no start time in the stat line"


class ProcFormatError(Exception):
    """A `/proc` body that lacks a field: the process is skipped, never counted as 0."""

    def __init__(self, field: Field) -> None:
        """Carry the missing field, whose text is the exception's message."""
        super().__init__(field.value)
        self.field = field


def parse_io(text: str) -> tuple[int, int]:
    """Read `write_bytes` and `syscw` out of a `/proc/<pid>/io` body.

    Returns:
        (bytes the process caused to be written to a device, write system calls it made).

    Raises:
        ProcFormatError: the body has no `write_bytes`, or no `syscw`.

    """
    fields: dict[str, int] = {}
    for line in text.splitlines():
        name, _, value = line.partition(":")
        if value.strip().isdecimal():
            fields[name.strip()] = int(value)
    if "write_bytes" not in fields:
        raise ProcFormatError(Field.WRITE_BYTES)
    if "syscw" not in fields:
        raise ProcFormatError(Field.SYSCW)
    return fields["write_bytes"], fields["syscw"]


def parse_started(stat: str) -> int:
    """Read the start time, in clock ticks since boot, out of a `/proc/<pid>/stat` line.

    ⚑ THE NAME FIELD CAN HOLD SPACES AND PARENTHESES, so the fields are counted from the LAST
    closing parenthesis.

    Returns:
        the start time.

    Raises:
        ProcFormatError: the line is too short to hold the field, or the field is not a number.

    """
    after = stat[stat.rfind(")") + 1 :].split()
    if len(after) <= STAT_AFTER_COMM:
        raise ProcFormatError(Field.STARTED)
    try:
        return int(after[STAT_AFTER_COMM])
    except ValueError as err:
        raise ProcFormatError(Field.STARTED) from err


def scan_proc(root: Path, uid: int) -> list[Proc]:
    """Read every process under `root` that `uid` owns and whose files are readable.

    ⚑ A PROCESS THAT ENDS MID-READ IS SKIPPED, not an error: this walks a table that changes under
    it. So is one whose `io` body has no `write_bytes` or `syscw`, or whose `stat` line is too
    short: it is no reading, not a reading of 0. A process of another uid is never opened.

    Returns:
        one reading per readable process of that uid.

    """
    found: list[Proc] = []
    for entry in root.iterdir():
        if not entry.name.isdecimal():
            continue
        try:
            if entry.stat().st_uid != uid:
                continue
            raw = (entry / "cmdline").read_bytes().decode("utf-8", "replace")
            written, calls = parse_io((entry / "io").read_text(encoding="utf-8"))
            started = parse_started((entry / "stat").read_text(encoding="utf-8"))
        except (OSError, ProcFormatError):
            continue
        argv = tuple(part for part in raw.split("\0") if part)
        found.append(Proc(int(entry.name), started, argv, written, calls))
    return found


def sample_until(
    until: int,
    interval: float,
    scan: Scan,
    alive: Callable[[int], bool],
    sleep: Callable[[float], None],
) -> Seen:
    """Read the processes once per interval until `until` is gone, then once more.

    ⚑ ENDS ON THE PROCESS, NOT ON A TIMER: the interval only paces the reads; the stop is the
    lander's own exit, so a gate of any length is covered and a stuck one is not cut short here.

    Returns:
        every process seen, with its first counters and its latest reading.

    """
    seen: Seen = {}
    initial = True
    while True:
        merge(seen, scan(), initial=initial)
        initial = False
        if not alive(until):
            return seen
        sleep(interval)


def device_writes(io_stat: str) -> dict[str, int]:
    """Read the bytes written per device out of a cgroup's `io.stat`.

    Returns:
        `{major:minor: wbytes}`; a line that names no `wbytes` is skipped.

    """
    out: dict[str, int] = {}
    for line in io_stat.splitlines():
        parts = line.split()
        pairs = dict(item.split("=", 1) for item in parts[1:] if "=" in item)
        if parts and "wbytes" in pairs:
            out[parts[0]] = int(pairs["wbytes"])
    return out


@dataclass(frozen=True)
class DeviceBytes:
    """A reading of a cgroup's `io.stat`: the bytes written per device."""

    by_device: dict[str, int]


class Missing(enum.Enum):
    """Why there is no device figure."""

    UNREADABLE = "the cgroup's io.stat could not be read"
    ABSENT = "io.stat has no line for the device"


@dataclass(frozen=True)
class NoDeviceBytes:
    """No reading of the cgroup's `io.stat`, and why."""

    why: Missing


IoStat = DeviceBytes | NoDeviceBytes


@dataclass(frozen=True)
class Delta:
    """The bytes the cgroup wrote to the device between two readings."""

    write_bytes: int


@dataclass(frozen=True)
class NoDelta:
    """No device figure, and why."""

    why: Missing


def device_delta(before: IoStat, after: IoStat, device: str) -> Delta | NoDelta:
    """Take the device's written bytes between two readings, or say why there is no figure.

    Returns:
        the `Delta`; a `NoDelta` naming the reading that is missing, or the absent device.

    """
    if isinstance(before, NoDeviceBytes):
        return NoDelta(before.why)
    if isinstance(after, NoDeviceBytes):
        return NoDelta(after.why)
    if device not in before.by_device or device not in after.by_device:
        return NoDelta(Missing.ABSENT)
    return Delta(after.by_device[device] - before.by_device[device])


DEVICE_NOTE = (
    "Bytes the cgroup wrote to this one device over the sampled span; attributed over this is a "
    "coverage figure only when the classes wrote to no other device (proc write_bytes counts every "
    "block device)"
)


def metric_lines(
    sums: dict[str, Total],
    stack: str,
    device: str,
    delta: Delta | NoDelta,
    end_ns: int,
) -> str:
    """Spell the totals as the sample lines `mikemol-otlp metrics` reads.

    Returns:
        three lines for each class (bytes, write calls, processes), and one for the device's bytes
        over the same span when there is a figure for it; none when there is not.

    """
    lines: list[str] = []
    base = {"stack": stack, "owner": "mtools"}
    measures = (
        ("mikemol.gate.proc.write_bytes", "By", "Bytes a class of process wrote, last minus first"),
        ("mikemol.gate.proc.write_calls", "1", "Write calls a class of process made"),
        ("mikemol.gate.proc.processes", "1", "Processes of a class that were read"),
    )
    for name, total in sums.items():
        values = (total.write_bytes, total.write_calls, total.processes)
        for (metric, unit, text), value in zip(measures, values, strict=True):
            sample = {"name": metric, "value": value, "fields": {**base, "class": name}}
            sample.update({"time_ns": end_ns, "unit": unit, "description": text, "owner": "mtools"})
            lines.append(json.dumps(sample) + "\n")
    if isinstance(delta, Delta):
        whole = {
            "name": "mikemol.gate.device.write_bytes",
            "value": delta.write_bytes,
            "fields": {**base, "device": device},
            "time_ns": end_ns,
            "unit": "By",
            "description": DEVICE_NOTE,
            "owner": "mtools",
        }
        lines.append(json.dumps(whole) + "\n")
    return "".join(lines)


def own_io_stat(
    cgroup_file: Path = Path("/proc/self/cgroup"), mount: Path = Path("/sys/fs/cgroup")
) -> IoStat:
    """Read the `io.stat` of the cgroup this process runs in.

    Returns:
        the bytes written per device, or the reason there is no reading: the cgroup file or its
        `io.stat` could not be read, or the cgroup file names no cgroup.

    """
    try:
        line = cgroup_file.read_text(encoding="utf-8").strip().splitlines()[-1]
        path = mount / line.split("::", 1)[1].lstrip("/") / "io.stat"
        return DeviceBytes(device_writes(path.read_text(encoding="utf-8")))
    except (OSError, IndexError):
        return NoDeviceBytes(Missing.UNREADABLE)


def process_alive(pid: int) -> bool:
    """Say whether `pid` still has a `/proc` entry.

    Returns:
        True while the entry exists.

    """
    return Path("/proc", str(pid)).is_dir()


def limit_cpu(seconds: int) -> None:
    """Cap this process's own CPU time, so a stuck sampler ends itself."""
    resource.setrlimit(resource.RLIMIT_CPU, (seconds, seconds))


class Why(enum.Enum):
    """The ways a command line can be unusable."""

    ODD = "a flag without a value"
    UNKNOWN = "a flag this tool does not take"
    MISSING = "--until-pid and --stack are required"
    NUMBER = "a value that should be a number is not one"


class UsageError(Exception):
    """The command line is not `--flag value` pairs of the flags this tool takes."""

    def __init__(self, why: Why) -> None:
        """Carry the reason, whose text is the exception's message."""
        super().__init__(why.value)
        self.why = why


@dataclass(frozen=True)
class Options:
    """What the command line asked for."""

    until_pid: int
    stack: str
    device: str
    interval: float
    cpu_seconds: int


def parse_options(argv: Sequence[str]) -> Options:
    """Read `--flag value` pairs into the options, each flag once.

    Returns:
        the options, the optional ones at their defaults.

    Raises:
        UsageError: an odd count, an unknown flag, a missing `--until-pid` or `--stack`, or a
            number that is not one.

    """
    if len(argv) % 2:
        raise UsageError(Why.ODD)
    given: dict[str, str] = {}
    for flag, value in zip(argv[0::2], argv[1::2], strict=True):
        if flag not in FLAGS:
            raise UsageError(Why.UNKNOWN)
        given[flag] = value
    if "--until-pid" not in given or "--stack" not in given:
        raise UsageError(Why.MISSING)
    try:
        return Options(
            int(given["--until-pid"]),
            given["--stack"],
            given.get("--device", DEFAULT_DEVICE),
            float(given.get("--interval", str(DEFAULT_INTERVAL))),
            int(given.get("--cpu-seconds", str(DEFAULT_CPU_SECONDS))),
        )
    except ValueError as err:
        raise UsageError(Why.NUMBER) from err


def scan_own() -> list[Proc]:
    """Read every readable process of the calling user from the real `/proc`.

    Returns:
        one reading per process.

    """
    return scan_proc(Path("/proc"), os.getuid())


@dataclass(frozen=True)
class Seams:
    """The things `main` reaches outside the process through, each replaceable by a test."""

    scan: Scan = scan_own
    alive: Callable[[int], bool] = process_alive
    sleep: Callable[[float], None] = time.sleep
    read_stat: Callable[[], IoStat] = own_io_stat
    feed: Callable[[Sequence[str], str], int] = proc.feed
    limit: Callable[[int], None] = limit_cpu


LIVE = Seams()
"""The real process table, devices and emitter."""


def main(argv: Sequence[str] = (), seams: Seams = LIVE) -> int:
    """Sample until the gate's lander ends, then push each class's total and the device's.

    Returns:
        0 when everything was sent; 2 for a usage error; 3 with no emitter or a refused send; 4
        when the classes were sent but there was no device figure to send beside them.

    """
    try:
        args = parse_options(argv)
    except UsageError as err:
        sys.stderr.write(f"writesampler: {err}\n")
        return EXIT_USAGE
    seams.limit(args.cpu_seconds)
    before = seams.read_stat()
    seen = sample_until(args.until_pid, args.interval, seams.scan, seams.alive, seams.sleep)
    delta = device_delta(before, seams.read_stat(), args.device)
    body = metric_lines(totals(seen), args.stack, args.device, delta, time.time_ns())
    program = targetsend.emitter(os.environ)
    if program is None:
        sys.stderr.write("writesampler: no mikemol-otlp, the totals were not sent\n")
        return EXIT_NOT_SENT
    code = seams.feed([program, "metrics", "--service", SERVICE, "--namespace", "mtools"], body)
    if code != 0:
        sys.stderr.write(f"writesampler: mikemol-otlp exited {code}, the totals were not sent\n")
        return EXIT_NOT_SENT
    if isinstance(delta, NoDelta):
        sys.stderr.write(f"writesampler: no device line was sent: {delta.why.value}\n")
        return EXIT_NO_DEVICE
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
