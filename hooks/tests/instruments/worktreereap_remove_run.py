# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Run the rows of the W2724 plant table, and report what each did against what it was expected to.

W3500, under W3496. The table is `worktreereap_remove_plants.py` (W3499), passed in as `table`
because no module here can import a sibling by name (neither bazel's test runner nor mypy has
`tests` on its path), so the loader is the caller's.

⚑ NO WORKING TREE IS READ. The device's test module arrives as BYTES (the committed bytes a bazel
target names as an input), the conftest as bytes, and the cases are written under a directory the
caller gives. The run of one suite is `Suite.launch`, the caller's: in the gate it is
`check_mutants/mutate_runner.launch`, which ends a suite that makes no progress by the absence
witness (no output and no CPU change for the patience), never by a timer of this module. This
module imports no subprocess, reads no clock, and opens no path it was not handed; `git_identity`
only looks up and resolves the git on the suite's PATH (W3502).

⚑ THE PIN IS CHECKED BEFORE ANY SUITE RUNS. Bytes that are not the file the patterns were written
against would plant the wrong thing and report it as a verdict, so `run_shard` refuses first.

⚑ THE EXPECTED VERDICTS ARE CLAIMS UNTIL THIS MEASURES THEM. The table's A-M6b (KILLED, r6 said
HUNG) and P5 (SURVIVED, r6 said KILLED) were set from main's text and the device test's own
docstring, not from a run. The first shard run on main is their measurement, and a row that
disagrees is reported as a MISMATCH, never corrected here.
"""

import dataclasses
import os
import shutil
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Protocol

ERRORED = "ERRORED"  # a plant that stops the suite collecting is a bad pattern, not a kill

_ARGV_TEST = "def test_every_git_call_the_fixture_makes_carries_both_switches("
_MODULE_MARK = 'pytestmark = pytest.mark.usefixtures("_environment")'
_PER_TEST_MARK = '@pytest.mark.usefixtures("_environment")\n'
_NO_MARK = "pytestmark: list[object] = []"
_MARK_COUNT = 1


class Row(Protocol):
    """The surface of a table row this module reads."""

    name: str
    expected: str
    edits: tuple[tuple[str, str], ...]
    transform: str


class Table(Protocol):
    """The surface of the plant table this module reads."""

    PINNED_BLOB: str
    KILLED: str
    SURVIVED: str
    HUNG: str
    PER_TEST_MARK: str
    ROWS: tuple[Row, ...]
    SHARDS: tuple[tuple[str, ...], ...]
    pin_holds: Callable[[bytes], bool]


class Done(Protocol):
    """What a suite that ended returns: its status and its output."""

    returncode: int
    stdout: str
    stderr: str


@dataclasses.dataclass(frozen=True)
class Suite:
    """How one planted copy is run, all of it the caller's.

    Attributes:
        conftest: the committed bytes of the tests' conftest, copied beside each planted module.
        argv_for: the suite's argv, given the planted module's path.
        launch: runs it (`mutate_runner.launch` in the gate) and returns None when the absence
            witness ended it.
        verdict_of: `mutate_runner.verdict`: "killed", "survived" or "errored" from the status
            and the output.
        env: the environment of the suite.

    """

    conftest: bytes
    argv_for: Callable[[Path], list[str]]
    launch: Callable[[list[str], Path, dict[str, str]], Done | None]
    verdict_of: Callable[[int, str], str]
    env: Mapping[str, str]


class PlantError(Exception):
    """A plant that does not apply to the bytes it was given."""


class PinError(Exception):
    """The bytes given are not the file the table was built against."""


class ControlError(Exception):
    """The unplanted control did not survive, so no verdict of the shard means anything."""


@dataclasses.dataclass(frozen=True)
class Result:
    """What one row did.

    Attributes:
        name: the row's name.
        expected: the verdict the table expects.
        got: the verdict measured.
        detail: the last line of the suite's output, for a reader of the report.

    """

    name: str
    expected: str
    got: str
    detail: str = ""


def _per_test_mark_except_argv(text: str) -> str:
    """P2: the module mark becomes one decorator per test, and the argv test gets none.

    ⚑ THE ARGV TEST IS FOUND BY PREFIX, AND OCCURS ONCE ONLY BECAUSE THE PIN SAYS WHICH FILE THIS
    IS: a test of this module's own plants the real file and counts one fewer decorator than tests.

    Returns:
        the text so changed.

    Raises:
        PlantError: when the module mark does not occur exactly once.

    """
    if text.count(_MODULE_MARK) != _MARK_COUNT:
        msg = f"the module mark occurs {text.count(_MODULE_MARK)} times, not once"
        raise PlantError(msg)
    out: list[str] = []
    for line in text.replace(_MODULE_MARK, _NO_MARK).splitlines(keepends=True):
        if line.startswith("def test_") and not line.startswith(_ARGV_TEST):
            out.append(_PER_TEST_MARK)
        out.append(line)
    return "".join(out)


def planted(table: Table, row: Row, text: str) -> str:
    """Return `text` with one row's defect put into it.

    Args:
        table: the plant table.
        row: the row to plant.
        text: the device's test module.

    Returns:
        the changed text; the control row's is `text` itself.

    Raises:
        PlantError: when an `old` text does not occur exactly once, or the transform is unknown.

    """
    if row.transform:
        if row.transform != table.PER_TEST_MARK:
            msg = f"{row.name}: no transform named {row.transform}"
            raise PlantError(msg)
        return _per_test_mark_except_argv(text)
    for old, new in row.edits:
        count = text.count(old)
        if count != 1:
            msg = f"{row.name}: pattern occurs {count} times, not once: {old[:60]!r}"
            raise PlantError(msg)
        text = text.replace(old, new, 1)
    return text


def classify(table: Table, done: Done | None, suite: Suite) -> str:
    """Return the table's verdict for one suite run.

    Args:
        table: the plant table.
        done: the finished suite, or None when the absence witness ended it.
        suite: how suites are run; its `verdict_of` reads the summary line, not the status.

    Returns:
        HUNG for no result, and otherwise KILLED, SURVIVED or ERRORED.

    """
    if done is None:
        return table.HUNG
    return {"killed": table.KILLED, "survived": table.SURVIVED}.get(
        suite.verdict_of(done.returncode, done.stdout), ERRORED
    )


def _last_line(done: Done | None) -> str:
    if done is None:
        return "ended by the absence witness"
    out = [line for line in done.stdout.splitlines() if line.strip()]
    err = [line for line in done.stderr.splitlines() if line.strip()]
    shown = out[-1][:200] if out else ""
    return f"{shown} | stderr: {err[-1][:200]}" if err else shown


def run_row(table: Table, row: Row, device: str, case: Path, suite: Suite) -> Result:
    """Plant one row in a copy of the device's test module, run the suite, and read the verdict.

    Args:
        table: the plant table.
        row: the row.
        device: the device's test module, as text.
        case: a directory for this row alone; it is created.
        suite: how the suite is run.

    Returns:
        the row's result.

    """
    tests = case / "tests"
    tests.mkdir(parents=True)
    (tests / "conftest.py").write_bytes(suite.conftest)
    module = tests / "test_worktreereap_remove.py"
    module.write_text(planted(table, row, device), encoding="utf-8")
    done = suite.launch(suite.argv_for(module), case, dict(suite.env))
    return Result(row.name, row.expected, classify(table, done, suite), _last_line(done))


def shard_rows(table: Table, index: int) -> list[Row]:
    """Return the rows of one shard, in the shard's order.

    Args:
        table: the plant table.
        index: the shard.

    Returns:
        its rows.

    Raises:
        PlantError: when a name the shard lists is no row.

    """
    by_name = {row.name: row for row in table.ROWS}
    missing = [name for name in table.SHARDS[index] if name not in by_name]
    if missing:
        msg = f"shard {index} names rows the table lacks: {missing}"
        raise PlantError(msg)
    return [by_name[name] for name in table.SHARDS[index]]


def run_shard(table: Table, index: int, device: bytes, workdir: Path, suite: Suite) -> list[Result]:
    """Run every row of one shard.

    Args:
        table: the plant table.
        index: the shard.
        device: the committed bytes of the device's test module.
        workdir: where the cases go, one directory per row.
        suite: how the suites are run.

    Returns:
        one result per row of the shard, in order.

    Raises:
        PinError: when `device` is not the file the table was built against; nothing has run.
        ControlError: when the unplanted control does not survive; no row has run.

    """
    if not table.pin_holds(device):
        msg = f"the device's test module is not the blob {table.PINNED_BLOB} the table is for"
        raise PinError(msg)
    text = device.decode("utf-8")
    rows = shard_rows(table, index)
    # ⚑ THE UNPLANTED CONTROL RUNS FIRST IN EVERY SHARD, and a shard whose control does not survive
    # counts no row: a suite that fails whatever it is given (measured: a relative config path)
    # kills every plant, and a shard of rows all expected KILLED would then pass with no
    # measurement. A control the shard already lists is run once, here, and its result is its own.
    control = control_row(table)
    measured = run_row(table, control, text, workdir / "control", suite)
    if measured.got != table.SURVIVED:
        msg = f"the unplanted control gave {measured.got}, not {table.SURVIVED}: {measured.detail}"
        raise ControlError(msg)
    return [
        measured
        if row is control
        else run_row(table, row, text, workdir / f"row{position:02d}", suite)
        for position, row in enumerate(rows)
    ]


def control_row(table: Table) -> Row:
    """Return the table's one row that plants nothing.

    Args:
        table: the plant table.

    Returns:
        the unplanted control.

    Raises:
        PlantError: when the table has no such row or more than one.

    """
    controls = [row for row in table.ROWS if not row.edits and not row.transform]
    if len(controls) != 1:
        msg = f"the table has {len(controls)} rows that plant nothing, not one control"
        raise PlantError(msg)
    return controls[0]


def disagreements(results: Sequence[Result]) -> list[str]:
    """Return one MISMATCH line for each row whose measured verdict is not its expected one.

    Args:
        results: what the rows did.

    Returns:
        the lines, empty when every row did as the table says.

    """
    return [
        f"MISMATCH {r.name}: expected {r.expected}, got {r.got} ({r.detail})"
        for r in results
        if r.got != r.expected
    ]


def git_identity(suite: Suite, workdir: Path) -> str:
    """Name the git the suites ran: its `--version` line and the realpath of the file that answered.

    ⚑ THE GIT IS THE ONE ON THE SUITE'S OWN PATH, run by the path found (W3502, R493 V5, R510 F1c):
    a bare `git` would be looked up again by whatever launches it, and a wrapper script earlier on
    the path would then answer for the real one. The realpath is what a wrapper betrays, so it is
    printed with the version, not the major alone. Nothing here starts a process itself: the
    version is asked through `suite.launch`, the same seam the rows run through.

    Args:
        suite: how suites are run; its `env` names the PATH searched.
        workdir: where the version is asked, a directory that exists.

    Returns:
        `git: <version line> at <realpath>`, or the reason either half could not be read.

    """
    found = shutil.which("git", path=suite.env.get("PATH", ""))
    if found is None:
        return "git: none on the suite's PATH"
    where = os.path.realpath(found)
    done = suite.launch([found, "--version"], workdir, dict(suite.env))
    if done is None:
        return f"git: no version answered (ended by the absence witness) at {where}"
    lines = done.stdout.strip().splitlines()
    return f"git: {lines[0] if lines else 'no version line'} at {where}"


def report(results: Sequence[Result], identity: str) -> str:
    """Return the shard's account: the git's identity, one line per row, then the MISMATCH lines.

    Args:
        results: what the rows did.
        identity: `git_identity`'s line, printed first; the caller always has one to give.

    Returns:
        the text.

    """
    lines = [f"{r.name}: {r.got} (expected {r.expected})" for r in results]
    return "\n".join([identity, *lines, *disagreements(results)]) + "\n"
