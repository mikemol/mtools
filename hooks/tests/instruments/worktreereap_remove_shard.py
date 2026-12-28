# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Run one shard of the W2724 plant table under `mutate_runner.launch`: the bazel target's main.

W3501, under W3496. A target is `worktreereap_remove_plants_shard_<i>` and names its inputs: the
device's test module and the tests' conftest (the committed bytes), the pyproject the suite reads,
and `mutate_runner.py`. This reads no other file of the working tree and walks no directory.

⚑ A SHARD THAT HANGS IS ENDED BY THE ABSENCE WITNESS, NOT BY THIS MODULE: `mutate_runner.launch`
ends a suite that makes no output and no CPU progress for `MUTATE_PATIENCE` polls and raises
`subprocess.TimeoutExpired` (it carries no wall-clock claim); that is a row's verdict HUNG.

⚑ THE TARGET COUNT CANNOT SILENTLY DROP A ROW: each target passes `--of`, the number of shards its
BUILD file declares, and a count that is not the table's is refused before anything runs, so a
table that grew a shard fails every target until its BUILD file declares it.

⚑ THIS IS THE FIRST RUN OF THE REAL `mutate_runner.verdict` AND `launch` ON THESE ROWS. The runner's
tests (W3500) use a fake of each, so what this measures is new: what `verdict` makes of a real
summary line, and whether A-M6b is KILLED and P5 SURVIVED as the table claims. A row that
disagrees fails the target with a MISMATCH line, and the table is corrected by a reviewed change,
never here.
"""

import argparse
import importlib.util
import os
import sys
import tempfile
from collections.abc import Callable, Sequence
from pathlib import Path
from types import ModuleType
from typing import Protocol, cast

from mikemol.expect import needed

from mikemol.hooks import runproc


class _Done(Protocol):
    returncode: int
    stdout: str
    stderr: str


_Launch = Callable[[list[str], Path, dict[str, str]], _Done | None]


class _Args(argparse.Namespace):
    """The target's arguments, typed."""

    shard: int
    of: int
    table: Path
    run: Path
    runner: Path
    device: Path
    conftest: Path
    config: Path


class _Result(Protocol):
    name: str
    expected: str
    got: str
    detail: str


class _Suite(Protocol):
    conftest: bytes


class _Table(Protocol):
    SHARDS: tuple[tuple[str, ...], ...]


class _Runner(Protocol):
    """The two things of `mutate_runner` this reads."""

    launch: Callable[[list[str], Path, dict[str, str]], _Done]
    verdict: Callable[[int, str], str]


class _Run(Protocol):
    """The surface of the plant runner (W3500) this reads."""

    Suite: Callable[
        [
            bytes,
            Callable[[Path], list[str]],
            _Launch,
            Callable[[int, str], str],
            dict[str, str],
        ],
        _Suite,
    ]
    PinError: type[Exception]
    ControlError: type[Exception]

    def run_shard(
        self, table: _Table, index: int, device: bytes, workdir: Path, suite: _Suite
    ) -> list[_Result]: ...
    def disagreements(self, results: list[_Result]) -> list[str]: ...
    def git_identity(self, suite: _Suite, workdir: Path) -> str: ...
    def report(self, results: list[_Result], identity: str) -> str: ...


def load(path: Path, name: str) -> ModuleType:
    """Load a module by its path.

    Args:
        path: the file.
        name: the name to register it under.

    Returns:
        the module, executed.

    """
    spec = needed(importlib.util.spec_from_file_location(name, path))
    loader = needed(spec.loader)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    loader.exec_module(module)
    return module


def witnessed(
    launch: Callable[[list[str], Path, dict[str, str]], _Done],
) -> _Launch:
    """Return `launch` with the absence witness's ending read as no result.

    Args:
        launch: `mutate_runner.launch`, which raises TimeoutExpired for a suite it ended.

    Returns:
        a launch that returns None for that case and what `launch` returned otherwise.

    """

    def ended(argv: list[str], cwd: Path, env: dict[str, str]) -> _Done | None:
        try:
            return launch(argv, cwd, env)
        except runproc.TimeoutExpired:
            return None

    return ended


def suite_env(paths: Sequence[str]) -> dict[str, str]:
    """Return the environment a planted suite runs in.

    Args:
        paths: the interpreter's import path, which carries the runfiles the suite needs.

    Returns:
        a small environment: the tools by their system path, the import path, and no bytecode.

    """
    return {
        "PATH": "/usr/bin:/bin",
        "PYTHONPATH": os.pathsep.join(paths),
        "PYTHONDONTWRITEBYTECODE": "1",
    }


def pytest_argv(config: Path) -> Callable[[Path], list[str]]:
    """Return the function that gives a planted module's pytest argv.

    Args:
        config: the pyproject the suite reads its options from.

    Returns:
        a function from the planted module's path to the argv.

    """

    def argv_for(module: Path) -> list[str]:
        case = module.parent.parent
        return [
            sys.executable,
            "-m",
            "pytest",
            "-p",
            "no:cacheprovider",
            "-x",
            "-q",
            "-rfE",
            "-c",
            str(config),
            f"--rootdir={case}",
            f"--basetemp={case / 'bt'}",
            str(module),
        ]

    return argv_for


def parse(argv: Sequence[str]) -> _Args:
    """Read the target's arguments.

    Args:
        argv: the arguments after the program name.

    Returns:
        the namespace: shard, of, table, run, runner, device, conftest and config.

    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shard", type=int, required=True)
    parser.add_argument("--of", type=int, required=True)
    for name in ("table", "run", "runner", "device", "conftest", "config"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    return parser.parse_args(argv, namespace=_Args())


def main(argv: Sequence[str]) -> int:
    """Run one shard and say what each row did.

    Args:
        argv: the arguments after the program name.

    Returns:
        0 when every row did as the table says, 1 when one did not, 2 when the shard count or the
        pinned bytes are wrong and nothing ran.

    """
    args = parse(argv)
    table = cast("_Table", load(args.table, "worktreereap_remove_plants"))
    run = cast("_Run", load(args.run, "worktreereap_remove_run"))
    if args.of != len(table.SHARDS):
        sys.stdout.write(
            f"REFUSED: the BUILD file has {args.of} shards, the table {len(table.SHARDS)}\n"
        )
        return 2
    runner = cast("_Runner", load(args.runner, "mutate_runner"))
    suite = run.Suite(
        args.conftest.read_bytes(),
        # ⚑ ABSOLUTE, NOT RESOLVED: bazel gives `$(location ...)` from the runfiles root and the
        # suite runs in the case directory, so a relative path named a file that was not there
        # (measured: every row KILLED in half a second, the control included).
        pytest_argv(args.config.absolute()),
        witnessed(runner.launch),
        runner.verdict,
        suite_env(sys.path),
    )
    with tempfile.TemporaryDirectory(dir=os.environ.get("TEST_TMPDIR")) as work:
        # ⚑ ASKED BEFORE THE ROWS, so the last launch a reader sees is still the last row's.
        identity = run.git_identity(suite, Path(work))
        try:
            results = run.run_shard(table, args.shard, args.device.read_bytes(), Path(work), suite)
        except (run.PinError, run.ControlError) as refused:
            sys.stdout.write(f"REFUSED: {refused}\n")
            return 2
    sys.stdout.write(run.report(results, identity))
    return 1 if run.disagreements(results) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
