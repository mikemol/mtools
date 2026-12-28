# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""W3501: the main of a shard target refuses a wrong count or pin, and fails on a MISMATCH.

No real suite runs here: the runner file the tests hand to `main` is a fake whose `launch` answers
at once. The bazel targets are where the real `mutate_runner.launch` and `verdict` meet the rows.
What is tested is what the target does around them: an absence witness read as no result, the
suite's environment and argv, the refusal on a shard count the table does not have, the refusal on
bytes that are not the pinned file, and the exit status that follows the report.
"""

import importlib.util
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Protocol, cast

import pytest
from mikemol.expect import Having, That, needed

from mikemol.hooks import runproc

_HERE = Path(__file__).parent
_INSTRUMENTS = _HERE / "instruments"
_FAKE = (
    "import pathlib\n"
    "import types\n"
    "\n"
    "def launch(argv, cwd, env):\n"
    "    if argv[-1] == '--version':\n"
    "        # W3502: the git identity is asked once, and is neither a row nor a call to count\n"
    "        return types.SimpleNamespace(returncode=0, stdout='git version 0.0.0', stderr='')\n"
    "    here = pathlib.Path(__file__)\n"
    "    calls = here.with_name('calls.txt')\n"
    "    count = int(calls.read_text()) if calls.exists() else 0\n"
    "    calls.write_text(str(count + 1))\n"
    "    here.with_name('last_argv.txt').write_text('\\n'.join(argv))\n"
    "    code = {first} if count == 0 else {status}\n"
    "    return types.SimpleNamespace(returncode=code, stdout='{summary}', stderr='')\n"
    "\n"
    "def verdict(returncode, stdout):\n"
    "    return 'killed' if returncode else 'survived'\n"
)
_REFUSED = 2  # the exit status of a target that ran nothing
_SHARD_TWO_ROWS = 4  # shard 2 is four rows, and every one is expected KILLED


class _Done(Protocol):
    returncode: int
    stdout: str
    stderr: str


class _Entry(Protocol):
    def witnessed(
        self, launch: Callable[[list[str], Path, dict[str, str]], _Done]
    ) -> Callable[[list[str], Path, dict[str, str]], _Done | None]: ...
    def suite_env(self, paths: Sequence[str]) -> dict[str, str]: ...
    def pytest_argv(self, config: Path) -> Callable[[Path], list[str]]: ...
    def main(self, argv: Sequence[str]) -> int: ...


def _entry() -> _Entry:
    name = "worktreereap_remove_shard"
    spec = needed(importlib.util.spec_from_file_location(name, _INSTRUMENTS / f"{name}.py"))
    loader = needed(spec.loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    loader.exec_module(module)
    return cast("_Entry", module)


entry = _entry()


class _Finished:
    returncode = 0
    stdout = "1 passed"
    stderr = ""


def _fake_runner(tmp_path: Path, *, status: int, summary: str, first: int = 0) -> Path:
    # a `mutate_runner` whose first launch (the control) exits `first`, and the rest `status`
    path = tmp_path / "fake_mutate_runner.py"
    path.write_text(_FAKE.format(status=status, summary=summary, first=first), encoding="utf-8")
    return path


def _args(
    tmp_path: Path, runner: Path, *, shard: int, of: int, device: Path | None = None
) -> list[str]:
    config = tmp_path / "pyproject.toml"
    config.write_text("", encoding="utf-8")
    return [
        f"--shard={shard}",
        f"--of={of}",
        f"--table={_INSTRUMENTS / 'worktreereap_remove_plants.py'}",
        f"--run={_INSTRUMENTS / 'worktreereap_remove_run.py'}",
        f"--runner={runner}",
        f"--device={device or _HERE / 'test_worktreereap_remove.py'}",
        f"--conftest={_HERE / 'conftest.py'}",
        f"--config={config}",
    ]


def test_a_suite_the_absence_witness_ended_is_no_result_and_anything_else_is_passed_on() -> None:
    """W3501: TimeoutExpired is the witness's word; a result and any other error pass through."""
    finished = _Finished()
    argv: list[str] = []
    env: dict[str, str] = {}

    def returns(_argv: list[str], _cwd: Path, _env: dict[str, str]) -> _Done:
        return finished

    def hangs(_argv: list[str], _cwd: Path, _env: dict[str, str]) -> _Done:
        raise runproc.TimeoutExpired(["suite"], 0)

    def breaks(_argv: list[str], _cwd: Path, _env: dict[str, str]) -> _Done:
        msg = "the suite could not start"
        raise OSError(msg)

    That(entry.witnessed(returns)(argv, Path(), env)).is_same(finished)
    That(entry.witnessed(hangs)(argv, Path(), env)).is_same(None)
    with pytest.raises(OSError, match="could not start"):
        entry.witnessed(breaks)(argv, Path(), env)


def test_the_suite_gets_a_small_environment_carrying_the_import_path() -> None:
    """W3501: the tools by system path, the runfiles by the import path, and no bytecode written."""
    That(entry.suite_env(["/a", "/b"])).equals(
        {"PATH": "/usr/bin:/bin", "PYTHONPATH": "/a:/b", "PYTHONDONTWRITEBYTECODE": "1"}
    )


def test_the_pytest_argv_names_the_module_the_config_and_a_root_of_the_case() -> None:
    """W3501: the root and the base temporary directory are the case's, and the module ends it."""
    module = Path("/work/row00/tests/test_worktreereap_remove.py")
    argv = entry.pytest_argv(Path("/in/pyproject.toml"))(module)
    That(argv[0]).equals(sys.executable)
    That(argv[-1]).equals(str(module))
    That(argv[argv.index("-c") + 1]).equals("/in/pyproject.toml")
    Having(argv).contains("--rootdir=/work/row00")
    Having(argv).contains("--basetemp=/work/row00/bt")
    Having(argv).contains("-x")


def test_a_shard_count_the_table_does_not_have_is_refused_before_anything_runs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """W3501: the BUILD file declaring four shards of a table of five fails, whatever else holds."""
    runner = tmp_path / "never_loaded.py"  # absent: loading it would raise
    That(entry.main(_args(tmp_path, runner, shard=0, of=4))).equals(_REFUSED)
    Having(capsys.readouterr().out).contains("REFUSED: the BUILD file has 4 shards, the table 5")


def test_bytes_that_are_not_the_pinned_file_are_refused_and_no_suite_runs(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """W3501: one byte over the pinned file is a refusal with a report of the pin, not a run."""
    device = tmp_path / "test_worktreereap_remove.py"
    device.write_bytes((_HERE / "test_worktreereap_remove.py").read_bytes() + b"\n")
    runner = _fake_runner(tmp_path, status=1, summary="1 failed")
    That(entry.main(_args(tmp_path, runner, shard=0, of=5, device=device))).equals(_REFUSED)
    Having(capsys.readouterr().out).contains("REFUSED: the device's test module is not the blob")


def test_a_shard_whose_rows_all_did_as_the_table_says_exits_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """W3501: shard 2 is four rows expected KILLED, and a suite that fails on each is a pass."""
    runner = _fake_runner(tmp_path, status=1, summary="1 failed")
    That(entry.main(_args(tmp_path, runner, shard=2, of=5))).equals(0)
    out = capsys.readouterr().out
    That(out.count(": KILLED (expected KILLED)")).equals(_SHARD_TWO_ROWS)
    Having(out).lacks("MISMATCH")


def test_a_control_that_does_not_survive_refuses_the_target_and_launches_nothing_else(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """W3501: a suite that fails on the unplanted device is a void run, not a pass of kills."""
    runner = _fake_runner(tmp_path, status=1, summary="1 failed", first=1)
    That(entry.main(_args(tmp_path, runner, shard=2, of=5))).equals(_REFUSED)
    Having(capsys.readouterr().out).contains("REFUSED: the unplanted control gave KILLED")
    That((tmp_path / "calls.txt").read_text(encoding="utf-8")).equals("1")


def test_a_relative_config_reaches_the_suite_as_an_absolute_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W3501: bazel gives paths from the runfiles root and the suite runs elsewhere (measured)."""
    runner = _fake_runner(tmp_path, status=1, summary="1 failed")
    args = [
        arg for arg in _args(tmp_path, runner, shard=2, of=5) if not arg.startswith("--config=")
    ]
    monkeypatch.chdir(tmp_path)
    That(entry.main([*args, "--config=pyproject.toml"])).equals(0)
    argv = (tmp_path / "last_argv.txt").read_text(encoding="utf-8").splitlines()
    That(argv[argv.index("-c") + 1]).equals(str(tmp_path / "pyproject.toml"))


def test_a_shard_with_a_row_that_did_not_do_as_the_table_says_exits_one_and_names_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """W3501: a suite that passes on every plant disagrees with the rows that expect a kill."""
    runner = _fake_runner(tmp_path, status=0, summary="9 passed")
    That(entry.main(_args(tmp_path, runner, shard=2, of=5))).equals(1)
    Having(capsys.readouterr().out).contains(
        "MISMATCH P3 _held's poll replaced by a sched_yield spin: expected KILLED, got SURVIVED"
    )
