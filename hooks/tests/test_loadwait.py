# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for the commit's load wait, with an injected load reader and sleeper (no clock).

W982. ⚑ THE WAIT THAT ENDS WHEN THE LOAD FALLS IS THE POSITIVE CONTROL for the unset, the already
low and the gave-up cases: each is the same loop with a different reading.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest
from mikemol.expect import Having, That, holds, present

from mikemol.hooks import loadwait

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

LIMIT = "40"
_HIGH = 120.0
_LOW = 10.0
_ONE_MINUTE = 12.5


class _Host:
    """A host whose load follows a script, and a sleeper that records how long it was asked."""

    def __init__(self, readings: list[float]) -> None:
        self._readings: Iterator[float] = iter(readings)
        self._last = readings[-1]
        self.slept: list[float] = []

    def read(self) -> float:
        self._last = next(self._readings, self._last)
        return self._last

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)


def test_a_commit_waits_until_the_load_falls_and_says_how_long() -> None:
    """The control: two high readings then a low one is two polls and a line saying so."""
    host = _Host([_HIGH, _HIGH, _LOW])
    line = loadwait.wait_for_load({loadwait.LOAD_ENV: LIMIT}, host.read, host.sleep)
    That(host.slept).equals([loadwait.POLL_S, loadwait.POLL_S])
    line = present(line)
    Having(line).contains("waited 40s")
    Having(line).contains("load fell")


def test_nothing_is_asked_so_nothing_waits() -> None:
    """Unset or zero is off: no reading is even taken."""
    host = _Host([_HIGH])
    That(loadwait.wait_for_load({}, host.read, host.sleep)).is_same(None)
    That(loadwait.wait_for_load({loadwait.LOAD_ENV: "0"}, host.read, host.sleep)).is_same(None)
    That(loadwait.wait_for_load({loadwait.LOAD_ENV: "soon"}, host.read, host.sleep)).is_same(None)
    That(host.slept).equals([])


def test_a_load_already_under_the_limit_does_not_wait() -> None:
    """A quiet host is not delayed and prints nothing."""
    host = _Host([_LOW])
    That(loadwait.wait_for_load({loadwait.LOAD_ENV: LIMIT}, host.read, host.sleep)).is_same(None)
    That(host.slept).equals([])


def test_the_wait_is_bounded_and_the_commit_goes_ahead_saying_so() -> None:
    """A load that never falls costs the bound and no more; the line says it went ahead."""
    host = _Host([_HIGH])
    env = {loadwait.LOAD_ENV: LIMIT, loadwait.WAIT_ENV: "60"}
    line = loadwait.wait_for_load(env, host.read, host.sleep)
    That(len(host.slept)).equals(60 // loadwait.POLL_S)
    line = present(line)
    Having(line).contains("going ahead anyway")


def test_the_load_is_the_first_field_of_the_hosts_load_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The reader returns the one-minute figure, the first field the host's load file names."""
    loadavg = tmp_path / "loadavg"
    loadavg.write_text("12.50 3.00 1.00 2/300 4242\n", encoding="utf-8")
    monkeypatch.setattr(loadwait, "_LOADAVG", loadavg)
    That(loadwait.read_load()).equals(_ONE_MINUTE)


@pytest.mark.parametrize("text", ["", "\n", "busy 1 2\n"])
def test_a_load_file_that_says_nothing_readable_reads_as_idle(
    text: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An empty, blank or non-numeric load file reads as 0.0, so nothing waits on it."""
    loadavg = tmp_path / "loadavg"
    loadavg.write_text(text, encoding="utf-8")
    monkeypatch.setattr(loadwait, "_LOADAVG", loadavg)
    holds(not loadwait.read_load())


def test_a_missing_load_file_reads_as_idle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A host with no load file reads as 0.0."""
    monkeypatch.setattr(loadwait, "_LOADAVG", tmp_path / "absent")
    holds(not loadwait.read_load())


class _Broken:
    """A load file whose read fails in a way the reader does not own."""

    @staticmethod
    def read_text(encoding: str) -> str:
        raise RuntimeError(encoding)


def test_a_failure_that_is_not_a_read_problem_is_not_swallowed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only an unreadable or unparseable file reads as idle; any other failure surfaces."""
    monkeypatch.setattr(loadwait, "_LOADAVG", _Broken())
    with pytest.raises(RuntimeError):
        loadwait.read_load()
