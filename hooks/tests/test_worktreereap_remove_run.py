# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""W3500: the runner of the W2724 plant table plants one row at a time and reads each verdict.

No suite is run here: `launch` is a fake that reads what it was given, so what is tested is what
the runner does around a suite. The pin is checked before anything runs, the planted bytes are the
row's change and nothing else, the verdict is the table's word for what the summary line says (a
hang, a collection error and a kill each its own), and a row that did not do as the table says is
a MISMATCH line.
"""

import dataclasses
import importlib.util
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from types import ModuleType
from typing import Protocol, cast

import pytest
from mikemol.expect import Having, That, holds, needed

_HERE = Path(__file__).parent
_PINNED = "3abe9d973f10df6fe2de4071ba677d1cd6781500"


class _Row(Protocol):
    name: str
    expected: str
    edits: tuple[tuple[str, str], ...]
    transform: str


class _Table(Protocol):
    PINNED_BLOB: str
    KILLED: str
    SURVIVED: str
    HUNG: str
    PER_TEST_MARK: str
    ROWS: tuple[_Row, ...]
    SHARDS: tuple[tuple[str, ...], ...]
    pin_holds: Callable[[bytes], bool]


class _Done(Protocol):
    returncode: int
    stdout: str
    stderr: str


class _Result(Protocol):
    name: str
    expected: str
    got: str
    detail: str


class _Suite(Protocol):
    conftest: bytes


_Launch = Callable[[list[str], Path, dict[str, str]], _Done | None]


class _Run(Protocol):
    """The surface of the runner this test reads; its two classes are callable attributes."""

    Suite: Callable[
        [bytes, Callable[[Path], list[str]], _Launch, Callable[[int, str], str], dict[str, str]],
        _Suite,
    ]
    Result: Callable[[str, str, str, str], _Result]
    PlantError: type[Exception]
    PinError: type[Exception]
    ControlError: type[Exception]

    def planted(self, table: _Table, row: _Row, text: str) -> str: ...
    def classify(self, table: _Table, done: _Done | None, suite: _Suite) -> str: ...
    def run_row(
        self, table: _Table, row: _Row, device: str, case: Path, suite: _Suite
    ) -> _Result: ...
    def shard_rows(self, table: _Table, index: int) -> list[_Row]: ...
    def run_shard(
        self, table: _Table, index: int, device: bytes, workdir: Path, suite: _Suite
    ) -> list[_Result]: ...
    def disagreements(self, results: list[_Result]) -> list[str]: ...
    def report(self, results: list[_Result], identity: str) -> str: ...


def _load(name: str) -> ModuleType:
    # ⚑ LOADED BY PATH, as the plant table's own test does: no test of this distribution can import
    # a sibling module by name under bazel or mypy.
    path = _HERE / "instruments" / f"{name}.py"
    spec = needed(importlib.util.spec_from_file_location(name, path))
    loader = needed(spec.loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    loader.exec_module(module)
    return module


table = cast("_Table", _load("worktreereap_remove_plants"))
run = cast("_Run", _load("worktreereap_remove_run"))
_DEVICE = (_HERE / "test_worktreereap_remove.py").read_bytes()
_CONFTEST = (_HERE / "conftest.py").read_bytes()


@dataclasses.dataclass
class _Finished:
    returncode: int
    stdout: str
    stderr: str = ""


def _row(prefix: str) -> _Row:
    return next(row for row in table.ROWS if row.name.startswith(prefix))


def _verdict(returncode: int, stdout: str) -> str:
    # the reading `mutate_runner.verdict` gives, for the summary shapes used here
    if returncode == 0:
        return "survived"
    return "errored" if " error" in stdout and " failed" not in stdout else "killed"


class _Launches:
    """A fake `launch`: it records the module it was given and answers from a script."""

    def __init__(self, answers: Sequence[_Finished | None]) -> None:
        self.answers = list(answers)
        self.modules: list[str] = []
        self.cases: list[Path] = []

    def __call__(self, argv: list[str], cwd: Path, env: dict[str, str]) -> _Done | None:
        That(env).equals({"K": "v"})
        self.modules.append(Path(argv[-1]).read_text(encoding="utf-8"))
        self.cases.append(cwd)
        return self.answers.pop(0)


def _suite(launch: _Launches) -> _Suite:
    return run.Suite(
        _CONFTEST, lambda module: ["pytest", str(module)], launch, _verdict, {"K": "v"}
    )


def test_a_replacement_changes_the_text_in_the_one_place_the_row_names() -> None:
    """W3500: a row's defect is its edit applied once, and nothing else in the bytes moves."""
    text = _DEVICE.decode("utf-8")
    changed = run.planted(table, _row("R6d"), text)
    That(changed).not_equals(text)
    That(changed.replace("_GIT_MAJOR = 3 ", "_GIT_MAJOR = 2 ", 1)).equals(text)


def test_the_control_row_is_planted_as_the_bytes_it_was_given() -> None:
    """W3500: the control is the unmutated module, so a suite that fails on it is not measuring."""
    text = _DEVICE.decode("utf-8")
    That(run.planted(table, _row("R6 unmutated"), text)).equals(text)


def test_every_row_plants_into_python_that_still_compiles() -> None:
    """W3500: a plant that is not valid Python would read as a kill and measure nothing."""
    text = _DEVICE.decode("utf-8")
    for row in table.ROWS:
        compile(run.planted(table, row, text), row.name, "exec")


def test_the_mark_transform_leaves_one_decorator_per_test_and_none_on_the_argv_test() -> None:
    """W3500: P2 is the module mark moved onto every test but the one that reads the argv."""
    text = _DEVICE.decode("utf-8")
    changed = run.planted(table, _row("P2 "), text)
    mark = '@pytest.mark.usefixtures("_environment")\n'
    tests = [line for line in changed.splitlines() if line.startswith("def test_")]
    That(changed.count(mark)).equals(len(tests) - 1)
    Having(changed).contains("pytestmark: list[object] = []")
    argv_at = changed.index("def test_every_git_call_the_fixture_makes_carries_both_switches(")
    holds(not changed[:argv_at].endswith(mark))


def test_a_pattern_that_is_not_there_is_refused_and_not_planted() -> None:
    """W3500: a plant that matches nothing would run the control and call it a verdict."""
    with pytest.raises(run.PlantError, match="occurs 0 times"):
        run.planted(table, _row("R6d"), "nothing of the device here")


def test_a_pattern_in_two_places_is_refused_and_not_planted() -> None:
    """W3500: a plant that could go either way is refused rather than put in the first."""
    text = _DEVICE.decode("utf-8") + "\n_GIT_MAJOR = 2 \n"
    with pytest.raises(run.PlantError, match="occurs 2 times"):
        run.planted(table, _row("R6d"), text)


class _Lacking:
    """A table whose one shard names a row it lacks: a refusal the real table cannot reach."""

    ROWS = table.ROWS
    SHARDS = (("no such row",),)


@dataclasses.dataclass
class _UnknownTransform:
    name: str = "P2 with a transform nobody implements"
    expected: str = "KILLED"
    edits: tuple[tuple[str, str], ...] = ()
    transform: str = "not-a-transform"


def test_a_transform_the_runner_does_not_know_is_refused() -> None:
    """W3500: a row naming a transform that has no implementation is a refusal."""
    with pytest.raises(run.PlantError, match="no transform"):
        run.planted(table, _UnknownTransform(), "")


@pytest.mark.parametrize(
    ("done", "expected"),
    [
        (None, "HUNG"),
        (_Finished(0, "151 passed"), "SURVIVED"),
        (_Finished(1, "1 failed, 150 passed"), "KILLED"),
        (_Finished(1, "1 error in 0.1s"), "ERRORED"),
    ],
)
def test_the_verdict_is_the_tables_word_for_what_the_summary_says(
    done: _Finished | None, expected: str
) -> None:
    """W3500: a hang is HUNG, a pass SURVIVED, a failure KILLED, and a collection error ERRORED."""
    That(run.classify(table, done, _suite(_Launches([])))).equals(expected)


def test_a_row_is_run_on_the_planted_copy_beside_the_committed_conftest(tmp_path: Path) -> None:
    """W3500: the suite is given the planted module and the conftest bytes it was handed."""
    launch = _Launches([_Finished(1, "1 failed")])
    row = _row("R6d")
    text = _DEVICE.decode("utf-8")
    result = run.run_row(table, row, text, tmp_path / "case", _suite(launch))
    That(launch.modules).equals([run.planted(table, row, text)])
    That((tmp_path / "case" / "tests" / "conftest.py").read_bytes()).equals(_CONFTEST)
    That(launch.cases).equals([tmp_path / "case"])
    That((result.name, result.expected, result.got)).equals((row.name, "KILLED", "KILLED"))


def test_the_detail_of_a_result_carries_the_last_line_of_each_stream(tmp_path: Path) -> None:
    """W3500: a suite that fails before it prints says why on stderr, and the report shows it."""
    launch = _Launches([_Finished(1, "", "ModuleNotFoundError: no module named x")])
    result = run.run_row(
        table, _row("R6d"), _DEVICE.decode("utf-8"), tmp_path / "c", _suite(launch)
    )
    That(result.detail).equals(" | stderr: ModuleNotFoundError: no module named x")
    launch = _Launches([_Finished(1, "1 failed\n\n", "")])
    result = run.run_row(
        table, _row("R6d"), _DEVICE.decode("utf-8"), tmp_path / "d", _suite(launch)
    )
    That(result.detail).equals("1 failed")


def test_a_shard_runs_its_rows_in_order_and_only_them(tmp_path: Path) -> None:
    """W3500: shard 2 is four plants; its results are those rows, in the shard's order."""
    names = list(table.SHARDS[2])
    launch = _Launches([_Finished(0, "9 passed")] + [_Finished(1, "1 failed") for _ in names])
    results = run.run_shard(table, 2, _DEVICE, tmp_path, _suite(launch))
    That([result.name for result in results]).equals(names)
    That(len(launch.modules)).equals(len(names) + 1)
    That([case.name for case in launch.cases]).equals(
        ["control", *[f"row{n:02d}" for n in range(len(names))]]
    )


def test_every_shard_runs_the_unplanted_control_first_and_before_any_row(tmp_path: Path) -> None:
    """W3500: the control launch is the first and its module is the device's bytes, unchanged."""
    rows = len(table.SHARDS[4])
    launch = _Launches([_Finished(0, "9 passed")] + [_Finished(1, "1 failed")] * rows)
    run.run_shard(table, 4, _DEVICE, tmp_path, _suite(launch))
    That(launch.modules[0]).equals(_DEVICE.decode("utf-8"))
    That(launch.modules[1:]).not_equals([_DEVICE.decode("utf-8")] * rows)
    needed((tmp_path / "control").is_dir())


@pytest.mark.parametrize(
    "answer", [_Finished(1, "1 failed"), _Finished(1, "1 error in 0.1s"), None]
)
def test_a_control_that_does_not_survive_refuses_the_shard_and_no_row_runs(
    tmp_path: Path, answer: _Finished | None
) -> None:
    """W3500: a suite that fails on the unplanted device would kill every plant, so none counts."""
    launch = _Launches([answer])
    with pytest.raises(run.ControlError, match="unplanted control"):
        run.run_shard(table, 4, _DEVICE, tmp_path, _suite(launch))
    That(len(launch.modules)).equals(1)
    That([path.name for path in tmp_path.iterdir()]).equals(["control"])


def test_a_control_the_shard_lists_is_run_once_and_is_the_first_result(tmp_path: Path) -> None:
    """W3500: shard 0 holds the control; it is not run a second time under its own row."""
    names = list(table.SHARDS[0])
    launch = _Launches([_Finished(0, "9 passed")] + [_Finished(1, "1 failed")] * (len(names) - 1))
    results = run.run_shard(table, 0, _DEVICE, tmp_path, _suite(launch))
    That([result.name for result in results]).equals(names)
    That(len(launch.modules)).equals(len(names))
    That((results[0].expected, results[0].got)).equals(("SURVIVED", "SURVIVED"))
    That(launch.modules.count(_DEVICE.decode("utf-8"))).equals(1)


def test_the_pin_is_checked_before_any_suite_runs(tmp_path: Path) -> None:
    """W3500: other bytes are refused with nothing launched and nothing written."""
    launch = _Launches([])
    with pytest.raises(run.PinError, match=_PINNED):
        run.run_shard(table, 0, _DEVICE + b"\n", tmp_path, _suite(launch))
    That(launch.modules).equals([])
    That(list(tmp_path.iterdir())).equals([])


def test_a_shard_naming_a_row_the_table_lacks_is_refused() -> None:
    """W3500: a renamed row leaves a name no row answers to."""
    with pytest.raises(run.PlantError, match="no such row"):
        run.shard_rows(cast("_Table", _Lacking), 0)


def test_a_row_that_did_not_do_as_the_table_says_is_a_mismatch_and_the_rest_are_not() -> None:
    """W3500: the report names the disagreeing rows with what each was and what it did."""
    good = run.Result("A", "KILLED", "KILLED", "")
    bad = run.Result("B", "SURVIVED", "KILLED", "1 failed")
    hung = run.Result("C", "KILLED", "HUNG", "ended by the absence witness")
    That(run.disagreements([good])).equals([])
    That(run.disagreements([good, bad, hung])).equals(
        [
            "MISMATCH B: expected SURVIVED, got KILLED (1 failed)",
            "MISMATCH C: expected KILLED, got HUNG (ended by the absence witness)",
        ]
    )
    lines = run.report([good, bad], "git: a stand-in identity").splitlines()
    That(lines[1:3]).equals(["A: KILLED (expected KILLED)", "B: KILLED (expected SURVIVED)"])
    needed(lines[-1].startswith("MISMATCH B"))
