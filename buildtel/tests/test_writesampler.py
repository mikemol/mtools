# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The write sampler reads this user's processes, keeps each one's last reading, and classes it."""

import json
import os
import resource
from collections.abc import Sequence
from pathlib import Path
from typing import cast

import pytest
from mikemol.expect import Having, That, holds

from mikemol.buildtel import targetsend, writesampler
from mikemol.buildtel.writesampler import (
    Delta,
    DeviceBytes,
    Field,
    Missing,
    NoDelta,
    NoDeviceBytes,
    Proc,
    Total,
)

_BYTES = 4096
_CALLS = 7
_STARTED = 500
_STAT_TAIL = "S 1 1 1 0 -1 4194560 100 0 0 0 1 1 0 0 20 0 1 0"
_CLASSES = 6
_MEASURES = 3
_NINE = 9
_NO_SUCH_PID = 2**31 - 5


def _proc(pid: int, argv: Sequence[str], written: int = _BYTES, started: int = _STARTED) -> Proc:
    return Proc(pid, started, tuple(argv), written, _CALLS)


def test_each_command_is_one_class_by_its_argv() -> None:
    """The bazel server by its title, a sandbox by its tool, the runner by its script, a suite."""
    table = {
        "bazel-server": ["bazel(mtools-staged)", "--add-opens=java.base/java.lang=ALL-UNNAMED"],
        "sandbox": ["/x/linux-sandbox", "--", "/bin/true"],
        "mutation-runner": ["/v/bin/python3", "/r/check_mutants/mutate_runner.py", "/d"],
        "suite": ["/v/bin/python3", "-m", "pytest", "-q", "tests"],
        "gate": ["/p/bin/python", "/b/mikemol-commit", "/r", "--stack", "s.json"],
        "other": ["/bin/cp", "a", "b"],
    }
    That({name: writesampler.classify(argv) for name, argv in table.items()}).equals(
        {name: name for name in table}
    )


def test_a_suite_of_the_runners_own_tests_is_a_suite_and_a_bazel_main_is_too() -> None:
    """The runner is named by its script's exact name, so a test module that shares it is not it."""
    own = ["/v/bin/python3", "-m", "pytest", "check_mutants/test_mutate_runner.py"]
    That(writesampler.classify(own)).equals("suite")
    bazel_main = ["/v/bin/python3", "/s/pytest_main.py", "tests/test_x.py"]
    That(writesampler.classify(bazel_main)).equals("suite")


def test_an_empty_argv_is_other_not_an_error() -> None:
    """A process whose command line is unreadable still has a class."""
    That(writesampler.classify([])).equals("other")


def test_the_latest_reading_of_a_process_is_kept_and_a_lower_one_is_not() -> None:
    """Counters only grow, so a smaller number is a stale read of the same process."""
    seen: writesampler.Seen = {}
    writesampler.merge(seen, [_proc(10, ["a"], 100)], initial=True)
    writesampler.merge(seen, [_proc(10, ["a"], 300)], initial=False)
    writesampler.merge(seen, [_proc(10, ["a"], 200)], initial=False)
    That([each.last.write_bytes for each in seen.values()]).equals([300])


def test_a_reused_pid_with_another_start_time_is_another_process() -> None:
    """A pid is reused; its start time is not, so the first holder's bytes are not overwritten."""
    seen: writesampler.Seen = {}
    writesampler.merge(seen, [_proc(10, ["a"], 900, started=1)], initial=True)
    writesampler.merge(seen, [_proc(10, ["b"], 100, started=2)], initial=False)
    That(sorted(each.last.write_bytes for each in seen.values())).equals([100, 900])


def test_totals_add_up_per_class_and_every_class_is_present() -> None:
    """A class that saw nothing reads zero, so a series never lacks a class."""
    seen: writesampler.Seen = {}
    runner = ["/v/bin/python3", "/r/mutate_runner.py"]
    writesampler.merge(seen, [_proc(1, runner, 100), _proc(2, runner, 50)], initial=False)
    got = writesampler.totals(seen)
    That(list(got)).equals(list(writesampler.CLASSES))
    That(got["mutation-runner"]).equals(Total(150, 2 * _CALLS, 2))
    That(got["sandbox"]).equals(Total(0, 0, 0))


def test_a_process_already_running_at_the_first_read_counts_only_what_it_wrote_after() -> None:
    """Last minus first: a long-lived process's lifetime bytes are not the gate's."""
    seen: writesampler.Seen = {}
    server = ["bazel(mtools-staged)", "--add-opens=x"]
    lifetime = 1_000_000
    writesampler.merge(seen, [_proc(1, server, lifetime)], initial=True)
    later = [_proc(1, server, lifetime + 600), _proc(2, server, 500)]
    writesampler.merge(seen, later, initial=False)
    got = writesampler.totals(seen)
    That(got["bazel-server"]).equals(Total(600 + 500, _CALLS, 2))


def test_the_io_body_gives_bytes_and_calls() -> None:
    """`write_bytes` and `syscw` are read by name."""
    body = "rchar: 1\nwchar: 2\nsyscw: 9\nread_bytes: 4\nwrite_bytes: 8192\n"
    That(writesampler.parse_io(body)).equals((8192, 9))


def test_an_io_body_missing_a_field_is_refused_not_read_as_zero() -> None:
    """A body without `write_bytes` or without `syscw` is no reading: the process is skipped."""
    with pytest.raises(writesampler.ProcFormatError) as no_bytes:
        writesampler.parse_io("rchar: 1\nsyscw: 9\n")
    That(no_bytes.value.field).equals(Field.WRITE_BYTES)
    with pytest.raises(writesampler.ProcFormatError) as no_calls:
        writesampler.parse_io("write_bytes: 5\n")
    That(no_calls.value.field).equals(Field.SYSCW)


def test_the_start_time_is_counted_from_the_last_parenthesis() -> None:
    """A command name may hold spaces and parentheses, so fields count from the last `)`."""
    stat = f"42 (a b) c) {_STAT_TAIL} {_STARTED} 0"
    That(writesampler.parse_started(stat)).equals(_STARTED)


def test_a_stat_line_too_short_or_with_a_bad_start_is_refused_not_read_as_zero() -> None:
    """No start time is no identity: the line is refused, naming the start time."""
    bad = "42 (x) S 1 1 1 0 -1 4194560 100 0 0 0 1 1 0 0 20 0 1 0 abc 0"
    for line in ("42 (x) S 1", bad):
        with pytest.raises(writesampler.ProcFormatError) as raised:
            writesampler.parse_started(line)
        That(raised.value.field).equals(Field.STARTED)


def _fake_proc(root: Path, pid: str, argv: Sequence[str], written: int) -> None:
    (root / pid).mkdir()
    (root / pid / "cmdline").write_bytes("\0".join(argv).encode() + b"\0")
    (root / pid / "io").write_text(f"syscw: {_CALLS}\nwrite_bytes: {written}\n", encoding="utf-8")
    (root / pid / "stat").write_text(f"{pid} (x) {_STAT_TAIL} {_STARTED} 0\n", encoding="utf-8")


def test_a_scan_reads_this_uids_processes_and_skips_what_is_unreadable(tmp_path: Path) -> None:
    """A non-numeric entry and a process that ended mid-read are skipped without an error."""
    _fake_proc(tmp_path, "10", ["/bin/cp", "a"], 700)
    (tmp_path / "11").mkdir()
    (tmp_path / "self").mkdir()
    _fake_proc(tmp_path, "12", ["/bin/cp"], 1)
    (tmp_path / "12" / "io").write_text("syscw: 3\n", encoding="utf-8")
    _fake_proc(tmp_path, "13", ["/bin/cp"], 1)
    (tmp_path / "13" / "stat").write_text("13 (x) S 1\n", encoding="utf-8")
    got = writesampler.scan_proc(tmp_path, os.getuid())
    That(got).equals([Proc(10, _STARTED, ("/bin/cp", "a"), 700, _CALLS)])


def test_a_scan_never_opens_another_users_process(tmp_path: Path) -> None:
    """Only entries owned by the asked uid are read: an entry of another uid yields nothing."""
    _fake_proc(tmp_path, "10", ["/bin/cp"], 700)
    That(writesampler.scan_proc(tmp_path, os.getuid() + 1)).equals([])


def test_sampling_reads_until_the_pid_is_gone_and_once_more_and_paces_between() -> None:
    """The stop is the process's exit, not a timer: three live looks, then the last one."""
    alive = iter([True, True, False])
    reads: list[int] = []
    sleeps: list[float] = []

    def scan() -> list[Proc]:
        reads.append(len(reads))
        return [_proc(10, ["a"], 100 * len(reads))]

    seen = writesampler.sample_until(77, 0.5, scan, lambda _pid: next(alive), sleeps.append)
    That(len(reads)).equals(3)
    That(sleeps).equals([0.5, 0.5])
    That([(each.first_bytes, each.last.write_bytes) for each in seen.values()]).equals([(100, 300)])


def test_device_writes_are_read_per_device_and_a_line_without_them_is_skipped() -> None:
    """`wbytes` is read from each device line of a cgroup's `io.stat`."""
    text = "9:127 rbytes=1 wbytes=900 rios=2 wios=3\n8:0 rbytes=5\n\n251:1 wbytes=7\n"
    That(writesampler.device_writes(text)).equals({"9:127": 900, "251:1": 7})


def test_the_lines_carry_each_class_three_ways_and_the_device_bytes() -> None:
    """Three samples per class and one for the device, each with the stack and a class field."""
    sums = writesampler.totals({})
    sums["suite"] = Total(11, 3, 2)
    body = writesampler.metric_lines(sums, "H5", "9:127", Delta(999), 1_000_000_000)
    rows = [cast("dict[str, object]", json.loads(line)) for line in body.splitlines()]
    That(len(rows)).equals(_CLASSES * _MEASURES + 1)
    suite = {
        str(r["name"]): r["value"]
        for r in rows
        if cast("dict[str, object]", r["fields"]).get("class") == "suite"
    }
    That(suite).equals(
        {
            "mikemol.gate.proc.write_bytes": 11,
            "mikemol.gate.proc.write_calls": 3,
            "mikemol.gate.proc.processes": 2,
        }
    )
    device = rows[-1]
    That(device["name"]).equals("mikemol.gate.device.write_bytes")
    That(device["value"]).equals(999)
    Having(cast("dict[str, object]", device["fields"])).contains("device")
    That(device["time_ns"]).equals(1_000_000_000)
    Having(str(device["description"])).contains("only when the classes wrote to no other device")


def test_with_no_device_figure_no_device_line_is_written() -> None:
    """A missing figure is not a zero: the class lines stand alone, with no device line."""
    sums = writesampler.totals({})
    body = writesampler.metric_lines(sums, "H5", "9:127", NoDelta(Missing.ABSENT), 1)
    rows = [cast("dict[str, object]", json.loads(line)) for line in body.splitlines()]
    That(len(rows)).equals(_CLASSES * _MEASURES)
    holds(all(r["name"] != "mikemol.gate.device.write_bytes" for r in rows))


_STATS = (DeviceBytes({"9:127": 1000}), DeviceBytes({"9:127": 5000}))


def _run(
    argv: Sequence[str],
    sent: list[tuple[Sequence[str], str]],
    code: int = 0,
    readings: Sequence[writesampler.IoStat] = _STATS,
) -> tuple[int, list[str]]:
    order: list[str] = []
    stats = iter(readings)

    def feed(call: Sequence[str], body: str) -> int:
        sent.append((call, body))
        return code

    alive = iter([True, False])

    def scan() -> list[Proc]:
        order.append("scan")
        return [_proc(10, ["/r/mutate_runner.py"], 100 if order.count("scan") == 1 else 223)]

    def limit(seconds: int) -> None:
        order.append(f"limit {seconds}")

    seams = writesampler.Seams(
        scan=scan,
        alive=lambda _pid: next(alive),
        sleep=lambda _s: None,
        read_stat=lambda: next(stats),
        feed=feed,
        limit=limit,
    )
    status = writesampler.main(argv, seams)
    return status, order


def test_main_pushes_each_class_and_the_devices_delta_after_limiting_its_own_cpu(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The CPU limit is set before the first read; the device figure is the end minus the start."""
    monkeypatch.setenv(targetsend.BIN_ENV, "/x/mikemol-otlp")
    sent: list[tuple[Sequence[str], str]] = []
    status, order = _run(["--until-pid", "5", "--stack", "H5", "--cpu-seconds", "60"], sent)
    That(status).equals(0)
    That(order).equals(["limit 60", "scan", "scan"])
    ((call, body),) = sent
    That(list(call)).equals(
        ["/x/mikemol-otlp", "metrics", "--service", "mikemol-gate-writes", "--namespace", "mtools"]
    )
    rows = [cast("dict[str, object]", json.loads(line)) for line in body.splitlines()]
    That(rows[-1]["value"]).equals(4000)
    first = next(r for r in rows if r["name"] == "mikemol.gate.proc.write_bytes")
    That(first["value"]).equals(123)


def test_main_sends_the_classes_but_no_device_line_and_says_why_when_io_stat_is_unreadable(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """No reading of io.stat is no zero: the classes go, the device line does not, exit 4."""
    monkeypatch.setenv(targetsend.BIN_ENV, "/x/mikemol-otlp")
    sent: list[tuple[Sequence[str], str]] = []
    unreadable = NoDeviceBytes(Missing.UNREADABLE)
    status, _ = _run(["--until-pid", "5", "--stack", "H5"], sent, readings=(unreadable, _STATS[1]))
    That(status).equals(writesampler.EXIT_NO_DEVICE)
    ((_, body),) = sent
    names = [cast("dict[str, object]", json.loads(line))["name"] for line in body.splitlines()]
    holds("mikemol.gate.proc.write_bytes" in names)
    holds("mikemol.gate.device.write_bytes" not in names)
    Having(capsys.readouterr().err).contains(Missing.UNREADABLE.value)


def test_main_says_the_device_has_no_line_when_io_stat_lacks_it(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A device that io.stat does not list is named as absent, not pushed as 0 bytes."""
    monkeypatch.setenv(targetsend.BIN_ENV, "/x/mikemol-otlp")
    sent: list[tuple[Sequence[str], str]] = []
    other = DeviceBytes({"8:0": 5})
    status, _ = _run(["--until-pid", "5", "--stack", "H5"], sent, readings=(other, other))
    That(status).equals(writesampler.EXIT_NO_DEVICE)
    Having(capsys.readouterr().err).contains(Missing.ABSENT.value)


def test_a_device_delta_is_the_end_minus_the_start_or_the_reason_there_is_none() -> None:
    """Either reading unreadable, or the device missing from either, is a reason, never a 0."""
    start, end = DeviceBytes({"9:127": 10}), DeviceBytes({"9:127": 25})
    That(writesampler.device_delta(start, end, "9:127")).equals(Delta(15))
    gone = NoDeviceBytes(Missing.UNREADABLE)
    That(writesampler.device_delta(gone, end, "9:127")).equals(NoDelta(Missing.UNREADABLE))
    That(writesampler.device_delta(start, gone, "9:127")).equals(NoDelta(Missing.UNREADABLE))
    That(writesampler.device_delta(start, end, "8:0")).equals(NoDelta(Missing.ABSENT))
    That(writesampler.device_delta(start, DeviceBytes({}), "9:127")).equals(NoDelta(Missing.ABSENT))


def test_main_says_so_and_returns_three_when_the_send_is_refused(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A refused push is named on stderr and is not a silent success."""
    monkeypatch.setenv(targetsend.BIN_ENV, "/x/mikemol-otlp")
    status, _ = _run(["--until-pid", "5", "--stack", "H5"], [], code=1)
    That(status).equals(writesampler.EXIT_NOT_SENT)
    Having(capsys.readouterr().err).contains("exited 1")


def test_main_says_so_and_returns_three_with_no_emitter(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """With no mikemol-otlp anywhere the totals are not sent, and the run says it."""
    monkeypatch.delenv(targetsend.BIN_ENV, raising=False)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    sent: list[tuple[Sequence[str], str]] = []
    status, _ = _run(["--until-pid", "5", "--stack", "H5"], sent)
    That(status).equals(writesampler.EXIT_NOT_SENT)
    That(sent).equals([])
    Having(capsys.readouterr().err).contains("no mikemol-otlp")


_BAD_LINES = (
    ["--stack", "H5"],
    ["--until-pid", "5"],
    ["--until-pid", "5", "--stack"],
    ["--until-pid", "x", "--stack", "H5"],
    ["--until-pid", "5", "--stack", "H5", "--bogus", "1"],
)


def test_a_bad_command_line_is_a_usage_error_and_nothing_is_read() -> None:
    """The pid and the stack are required, flags come in known pairs, and numbers are numbers."""
    for line in _BAD_LINES:
        sent: list[tuple[Sequence[str], str]] = []
        status, order = _run(line, sent)
        That((status, order, sent)).equals((writesampler.EXIT_USAGE, [], []))


def test_the_options_default_the_device_the_interval_and_the_cpu_limit() -> None:
    """Only the pid and the stack are required; the rest have the defaults the docstring names."""
    got = writesampler.parse_options(["--until-pid", "5", "--stack", "H5"])
    That(got).equals(
        writesampler.Options(
            5,
            "H5",
            writesampler.DEFAULT_DEVICE,
            writesampler.DEFAULT_INTERVAL,
            writesampler.DEFAULT_CPU_SECONDS,
        )
    )
    given = writesampler.parse_options(
        [
            "--until-pid",
            "5",
            "--stack",
            "H5",
            "--device",
            "8:0",
            "--interval",
            "2",
            "--cpu-seconds",
            "9",
        ]
    )
    That((given.device, given.interval, given.cpu_seconds)).equals(("8:0", 2.0, 9))


def test_a_live_pid_is_alive_and_one_with_no_entry_is_not() -> None:
    """The stop condition is the entry under /proc: this process has one, a huge pid has none."""
    holds(writesampler.process_alive(os.getpid()))
    holds(not writesampler.process_alive(_NO_SUCH_PID))


def test_the_real_scan_reads_this_process_among_the_users() -> None:
    """Against the real table, the sampler's own process is there, with its argv and a start."""
    mine = [each for each in writesampler.scan_own() if each.pid == os.getpid()]
    holds(len(mine) == 1)
    holds(bool(mine[0].argv))
    holds(mine[0].started > 0)


def test_the_own_cgroup_stat_is_found_through_the_cgroup_file_and_unreadable_when_it_is_not(
    tmp_path: Path,
) -> None:
    """The cgroup file names a path under the mount; no file, or an empty one, is no reading."""
    cgroup = tmp_path / "cgroup"
    mount = tmp_path / "mount"
    (mount / "user.slice" / "me.scope").mkdir(parents=True)
    (mount / "user.slice" / "me.scope" / "io.stat").write_text("9:127 wbytes=5\n", encoding="utf-8")
    cgroup.write_text("0::/user.slice/me.scope\n", encoding="utf-8")
    That(writesampler.own_io_stat(cgroup, mount)).equals(DeviceBytes({"9:127": 5}))
    none = NoDeviceBytes(Missing.UNREADABLE)
    cgroup.write_text("", encoding="utf-8")
    That(writesampler.own_io_stat(cgroup, mount)).equals(none)
    That(writesampler.own_io_stat(tmp_path / "absent", mount)).equals(none)
    cgroup.write_text("0::/user.slice/gone.scope\n", encoding="utf-8")
    That(writesampler.own_io_stat(cgroup, mount)).equals(none)


def test_the_cpu_limit_sets_both_the_soft_and_the_hard_cap(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A stuck sampler ends itself: the CPU limit is set soft and hard to the same seconds."""
    calls: list[tuple[int, tuple[int, int]]] = []

    def record(which: int, limits: tuple[int, int]) -> None:
        calls.append((which, limits))

    monkeypatch.setattr(resource, "setrlimit", record)
    writesampler.limit_cpu(_NINE)
    That(calls).equals([(resource.RLIMIT_CPU, (_NINE, _NINE))])
