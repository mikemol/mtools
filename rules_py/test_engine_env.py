# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for the pinned engine's environment and the gate runner that uses it (mtools:W895).

⚑ `paperkit_gate_main` had no test at all while peers' gates ran through it, so extracting the
environment into one function had nothing to hold the behaviour still. These arms pin it first:
the runner against a STAND-IN engine tree (a `paperkit/gate.py` that records what it was given),
then the function on its own.
"""

from __future__ import annotations

import os
from pathlib import Path

import paperkit_gate_main
from engine_env import ENGINE, SCRATCH, TEMP, engine_env, take_all
from mikemol.expect import Having, That

_RECORD = "ENGINE_PROBE_RECORD"
_GATE = (
    "import os, sys\n"
    "lines = [os.getcwd(), os.environ.get('PAPERKIT_ENGINE', ''),\n"
    "         os.environ.get('PYTHONPATH', ''), *sys.argv[1:]]\n"
    "with open(os.environ['ENGINE_PROBE_RECORD'], 'w', encoding='utf-8') as out:\n"
    "    out.write('\\n'.join(lines))\n"
    "raise SystemExit(int(os.environ.get('ENGINE_PROBE_EXIT', '0')))\n"
)
_REFUSED = 2
_RED = 3


def _tree(tmp_path: Path) -> tuple[Path, Path]:
    """Build a stand-in engine checkout and a project; return the engine's gate.py and the toml.

    Returns:
        the paths of `<checkout>/paperkit/gate.py` and `<project>/paper.toml`.

    """
    package = tmp_path / "checkout" / "paperkit"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "gate.py").write_text(_GATE, encoding="utf-8")
    project = tmp_path / "proj"
    project.mkdir()
    toml = project / "paper.toml"
    toml.write_text("[paper]\n", encoding="utf-8")
    return package / "gate.py", toml


def test_pythonpath_is_the_checkout_above_the_package_never_the_package() -> None:
    """The package directory on the path would shadow a check's own config, layout and bib."""
    env = engine_env(Path("/e/checkout/paperkit/gate.py"), {})
    That(env["PYTHONPATH"]).equals("/e/checkout")
    That(env[ENGINE]).equals("/e/checkout/paperkit")


def test_the_scratch_is_the_tests_temporary_directory_unless_one_is_given() -> None:
    """TEST_TMPDIR becomes PAPERKIT_SCRATCH; an explicit scratch is kept; none without a source."""
    gate = Path("/e/paperkit/gate.py")
    That(engine_env(gate, {TEMP: "/t"})[SCRATCH]).equals("/t")
    That(engine_env(gate, {TEMP: "/t", SCRATCH: "/mine"})[SCRATCH]).equals("/mine")
    Having(engine_env(gate, {})).lacks(SCRATCH)


def test_the_caller_environment_is_copied_not_changed() -> None:
    """Other variables pass through, and the mapping handed in is left as it was."""
    given = {"KEEP": "1"}
    env = engine_env(Path("/e/paperkit/gate.py"), given)
    That(env["KEEP"]).equals("1")
    That(given).equals({"KEEP": "1"})


def test_the_runner_runs_the_gate_from_the_package_with_the_engine_environment(
    tmp_path: Path,
) -> None:
    """The stand-in gate sees the flags, the project directory, the package as cwd and the env."""
    gate, toml = _tree(tmp_path)
    record = tmp_path / "record.txt"
    os.environ[_RECORD] = str(record)
    try:
        code = paperkit_gate_main.main([f"--engine={gate}", f"--project={toml}", "--safe"])
    finally:
        del os.environ[_RECORD]
    cwd, engine, pythonpath, *argv = record.read_text(encoding="utf-8").split("\n")
    That(code).equals(0)
    That(argv).equals(["--safe", str(toml.parent)])
    That(cwd).equals(str(gate.parent))
    That(engine).equals(str(gate.parent))
    That(pythonpath).equals(str(gate.parent.parent))


def test_the_runners_exit_code_is_the_gates(tmp_path: Path) -> None:
    """A red gate is a red test: the code passes through."""
    gate, toml = _tree(tmp_path)
    os.environ[_RECORD] = str(tmp_path / "record.txt")
    os.environ["ENGINE_PROBE_EXIT"] = str(_RED)
    try:
        code = paperkit_gate_main.main([f"--engine={gate}", f"--project={toml}"])
    finally:
        del os.environ[_RECORD]
        del os.environ["ENGINE_PROBE_EXIT"]
    That(code).equals(_RED)


def test_a_missing_flag_or_an_undeclared_input_is_a_refusal(tmp_path: Path) -> None:
    """Exit 2 and nothing run, when an input is absent."""
    gate, toml = _tree(tmp_path)
    That(paperkit_gate_main.main([f"--engine={gate}"])).equals(_REFUSED)
    That(paperkit_gate_main.main([f"--project={toml}"])).equals(_REFUSED)
    missing = tmp_path / "nowhere" / "gate.py"
    That(paperkit_gate_main.main([f"--engine={missing}", f"--project={toml}"])).equals(_REFUSED)


def test_imports_come_after_the_checkout_in_the_order_given() -> None:
    """A consumer's directory can add modules and never shadow the engine's own package."""
    env = engine_env(Path("/e/checkout/paperkit/gate.py"), {}, [Path("/a"), Path("/b")])
    That(env["PYTHONPATH"]).equals(os.pathsep.join(["/e/checkout", "/a", "/b"]))


def test_take_all_returns_every_value_in_order_and_the_rest() -> None:
    """A repeatable flag is read whole, and nothing of it is left among the other arguments."""
    values, rest = take_all(["--import=x", "--safe", "--import=y", "--other=z"], "--import=")
    That(values).equals(["x", "y"])
    That(rest).equals(["--safe", "--other=z"])


def test_the_runner_puts_each_import_after_the_checkout_and_keeps_it_off_the_flags(
    tmp_path: Path,
) -> None:
    """The stand-in gate sees the checkout then the imports, and no `--import=` among its flags."""
    gate, toml = _tree(tmp_path)
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    record = tmp_path / "record.txt"
    os.environ[_RECORD] = str(record)
    try:
        code = paperkit_gate_main.main(
            [
                f"--engine={gate}",
                f"--project={toml}",
                f"--import={first}",
                "--safe",
                f"--import={second}",
            ]
        )
    finally:
        del os.environ[_RECORD]
    _cwd, _engine, pythonpath, *argv = record.read_text(encoding="utf-8").split("\n")
    That(code).equals(0)
    That(argv).equals(["--safe", str(toml.parent)])
    That(pythonpath).equals(os.pathsep.join([str(gate.parent.parent), str(first), str(second)]))


def test_an_import_that_is_not_a_directory_is_a_refusal_and_nothing_runs(
    tmp_path: Path,
) -> None:
    """Exit 2 and the gate unrun, when a named import is not among the declared inputs."""
    gate, toml = _tree(tmp_path)
    record = tmp_path / "record.txt"
    os.environ[_RECORD] = str(record)
    try:
        code = paperkit_gate_main.main(
            [
                f"--engine={gate}",
                f"--project={toml}",
                f"--import={tmp_path / 'nowhere'}",
            ]
        )
    finally:
        del os.environ[_RECORD]
    That(code).equals(_REFUSED)
    Having(set(tmp_path.iterdir())).lacks(record)
