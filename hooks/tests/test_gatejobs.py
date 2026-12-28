# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `mikemol-gate-jobs`: the commit gate's job count follows the host's idle cores.

W1100, W1776. ⚑ THE IDLE HOST IS THE POSITIVE CONTROL: with nothing busy the gate gets every core,
exactly today's behaviour, so the lower counts are the work the host is really doing and the tool
does not throttle a quiet host. The ticks come from files the test writes; no real /proc is read.
"""

from __future__ import annotations

import io
from typing import TYPE_CHECKING

import pytest
from mikemol.expect import Having, That, holds

from mikemol.hooks import gatejobs

if TYPE_CHECKING:
    from pathlib import Path

_CORES = 24
_HALF = 12.0
_BUSY = 97.0
_IDLE = 0.0
_BELOW_ZERO = -3.0
_UNDER_HALF_CORE = 0.4
_OVER_HALF_CORE = 0.6
_TIE_LOW = 0.5
_TIE_HIGH = 1.5
_USAGE = 2
_THIRD = _CORES / 3
_FAKE_LOAD = "97.33 118.78 114.89 66/7877 172797\n"
# user nice system idle iowait irq softirq steal
_BEFORE = (100, 0, 100, 800, 0, 0, 0, 0)
_THIRD_BUSY = (200, 0, 200, 1200, 0, 0, 0, 0)
_ALL_BUSY = (500, 0, 500, 800, 0, 0, 0, 0)
_ALL_IDLE = (100, 0, 100, 1800, 0, 0, 0, 0)
_IOWAIT_ONLY = (100, 0, 100, 800, 1000, 0, 0, 0)
_BEFORE_TICKS = (1000, 800)
_IOWAIT_TICKS = (2000, 1800)


def _stat(tmp_path: Path, columns: tuple[int, ...], name: str = "stat") -> Path:
    path = tmp_path / name
    words = " ".join(str(c) for c in columns)
    path.write_text(f"cpu  {words}\ncpu0 1 2 3\n", encoding="utf-8")
    return path


def _load(tmp_path: Path) -> Path:
    path = tmp_path / "loadavg"
    path.write_text(_FAKE_LOAD, encoding="utf-8")
    return path


def _printed(tmp_path: Path, args: list[str], busy: float) -> str:
    out = io.StringIO()
    That(gatejobs.main(args, out, _CORES, _load(tmp_path), lambda: busy)).equals(0)
    return out.getvalue()


def _busy_between(tmp_path: Path, after: tuple[int, ...]) -> float:
    first = gatejobs.ticks_of(_stat(tmp_path, _BEFORE))
    second = gatejobs.ticks_of(_stat(tmp_path, after, "after"))
    return gatejobs.busy_cores(first, second, _CORES)


def test_an_idle_host_gets_every_core() -> None:
    """The positive control: nothing busy, the count is the core count."""
    That(gatejobs.jobs(_CORES, _IDLE)).equals(_CORES)


def test_the_count_is_the_idle_cores_and_never_below_the_floor() -> None:
    """Half busy gets about half; a host with every core busy is held to the floor, not zero."""
    That(gatejobs.jobs(_CORES, _HALF)).equals(_CORES - int(_HALF))
    That(gatejobs.jobs(_CORES, _BUSY)).equals(gatejobs.MIN_JOBS)


def test_jobs_caps_the_count_at_the_cores_itself() -> None:
    """A busy figure below zero from a sampler that does not clamp gets every core, no more."""
    That(gatejobs.jobs(_CORES, _BELOW_ZERO)).equals(_CORES)


def test_a_fractional_busy_reading_is_rounded_to_the_nearest_core() -> None:
    """Under half a core busy rounds the count up to every core; over half rounds it down."""
    That(gatejobs.jobs(_CORES, _UNDER_HALF_CORE)).equals(_CORES)
    That(gatejobs.jobs(_CORES, _OVER_HALF_CORE)).equals(_CORES - 1)
    That(gatejobs.jobs(_CORES, _TIE_LOW)).equals(_CORES)
    That(gatejobs.jobs(_CORES, _TIE_HIGH)).equals(_CORES - 2)


def test_ticks_count_idle_and_iowait_as_no_work(tmp_path: Path) -> None:
    """Total is every column; idle is the idle and iowait columns only."""
    That(gatejobs.ticks_of(_stat(tmp_path, _BEFORE))).equals(_BEFORE_TICKS)
    That(gatejobs.ticks_of(_stat(tmp_path, _IOWAIT_ONLY))).equals(_IOWAIT_TICKS)


def test_an_unreadable_or_short_stat_is_none(tmp_path: Path) -> None:
    """A missing file, a garbled line and a line with too few columns all read as unmeasured."""
    That(gatejobs.ticks_of(tmp_path / "absent")).is_same(None)
    garbled = tmp_path / "garbled"
    garbled.write_text("cpu x y z\n", encoding="utf-8")
    That(gatejobs.ticks_of(garbled)).is_same(None)
    short = tmp_path / "short"
    short.write_text("cpu 1 2 3\n", encoding="utf-8")
    That(gatejobs.ticks_of(short)).is_same(None)


def test_busy_cores_is_the_busy_fraction_of_the_ticks_times_the_cores(tmp_path: Path) -> None:
    """A third of the ticks busy is a third of the cores, all idle none, all busy every one."""
    holds(_busy_between(tmp_path, _THIRD_BUSY) == pytest.approx(_THIRD))
    holds(not _busy_between(tmp_path, _ALL_IDLE))
    holds(_busy_between(tmp_path, _ALL_BUSY) == pytest.approx(_CORES))


def test_a_failed_read_or_a_still_clock_reads_as_an_idle_host() -> None:
    """The fallback is today's behaviour: every core, not a throttle."""
    holds(not gatejobs.busy_cores(None, (1, 1), _CORES))
    holds(not gatejobs.busy_cores((1, 1), None, _CORES))
    holds(not gatejobs.busy_cores((5, 2), (5, 2), _CORES))


def test_measured_busy_reads_twice_around_one_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The window is SAMPLE_S; the second read sees what the wait let the host do."""
    monkeypatch.setattr(gatejobs, "STAT", _stat(tmp_path, _BEFORE))
    waited: list[float] = []

    def wait(seconds: float) -> None:
        waited.append(seconds)
        _stat(tmp_path, _THIRD_BUSY)

    holds(gatejobs.measured_busy(_CORES, wait) == pytest.approx(_THIRD))
    That(waited).equals([gatejobs.SAMPLE_S])


def test_it_prints_one_flag_per_line_for_the_hook_to_read(tmp_path: Path) -> None:
    """Two flags, one per line: the build on every core, the tests on the idle ones (W4594)."""
    floor = gatejobs.MIN_JOBS
    That(_printed(tmp_path, [], _BUSY)).equals(f"--jobs={_CORES}\n--local_test_jobs={floor}\n")


def test_half_busy_prints_half_the_cores_as_test_jobs(tmp_path: Path) -> None:
    """The test width follows the busy cores, not the (fake, huge) load1; the build's does not."""
    free = _CORES - int(_HALF)
    That(_printed(tmp_path, [], _HALF)).equals(f"--jobs={_CORES}\n--local_test_jobs={free}\n")


def test_an_idle_host_prints_every_core_for_both_flags(tmp_path: Path) -> None:
    """The positive control: with nothing busy the two widths agree, as they did before."""
    That(_printed(tmp_path, [], _IDLE)).equals(f"--jobs={_CORES}\n--local_test_jobs={_CORES}\n")


def test_report_is_the_flags_then_the_explanation_of_one_reading(tmp_path: Path) -> None:
    """W4594: the width the explanation states is the width the flags carry, from one sample."""
    floor = gatejobs.MIN_JOBS
    printed = _printed(tmp_path, ["--report"], _BUSY)
    That(printed).equals(_printed(tmp_path, [], _BUSY) + _printed(tmp_path, ["--explain"], _BUSY))
    flag_lines = [line for line in printed.splitlines() if line.startswith("--")]
    That(flag_lines).equals([f"--jobs={_CORES}", f"--local_test_jobs={floor}"])
    Having(printed).contains(f"gate jobs={floor} ")


def test_the_core_count_is_the_cores_this_process_may_use(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W4594: an affinity mask narrower than the machine sets the build width, not the CPU count."""
    allowed = 7
    monkeypatch.setattr("os.process_cpu_count", lambda: allowed)
    monkeypatch.setattr("os.cpu_count", lambda: _CORES)
    out = io.StringIO()
    That(gatejobs.main([], out, None, _load(tmp_path), lambda: _IDLE)).equals(0)
    That(out.getvalue()).equals(f"--jobs={allowed}\n--local_test_jobs={allowed}\n")


def test_report_samples_the_host_once(tmp_path: Path) -> None:
    """W4594: one call measures once, so the logged width cannot differ from the applied one."""
    samples: list[float] = []

    def sampler() -> float:
        samples.append(_BUSY)
        return _BUSY

    out = io.StringIO()
    That(gatejobs.main(["--report"], out, _CORES, _load(tmp_path), sampler)).equals(0)
    That(samples).equals([_BUSY])


def test_explain_states_the_cap_the_load_and_the_busy_cores(tmp_path: Path) -> None:
    """The first line keeps the shape its readers match; the second says what was measured."""
    first, second, third = _printed(tmp_path, ["--explain"], _BUSY).splitlines()
    That(first).equals("gate jobs=2 cores=24 load1=97.33 floor=2 (held at the floor)")
    That(second).equals("gate busy=97.0 of 24 cores over 2s (/proc/stat)")
    That(third).equals("gate build jobs=24 (the core count; only the tests are held)")


def test_explain_does_not_claim_the_floor_on_an_idle_host(tmp_path: Path) -> None:
    """The control: with nothing busy the cap is every core and the line carries no floor note."""
    first = _printed(tmp_path, ["--explain"], _IDLE).splitlines()[0]
    That(first).equals("gate jobs=24 cores=24 load1=97.33 floor=2")


def test_an_argument_is_a_usage_error(tmp_path: Path) -> None:
    """The tool takes only --explain and --report."""
    out = io.StringIO()
    That(gatejobs.main(["--jobs=3"], out, _CORES, _load(tmp_path), lambda: _IDLE)).equals(_USAGE)
    holds(not out.getvalue())
