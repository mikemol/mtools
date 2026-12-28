# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The console-scripts command line: 0 listed, 1 missing, 2 could not judge (W2713)."""

from __future__ import annotations

import io
from typing import TYPE_CHECKING

import pytest
from mikemol.expect import Having, That, holds

from mikemol.hooks import consolescripts_cli

if TYPE_CHECKING:
    from pathlib import Path

_PYPROJECT = (
    '[project]\nname = "d"\n[project.scripts]\nmikemol-one = "m:one"\nmikemol-two = "m:two"\n'
)
_GATE = "#!/bin/sh\nmikemol-one --check\nmikemol-two\nmikemol-prose is not a script\n"
_BUILD_BOTH = (
    'venv_from_hub(name = "v", console_scripts = {"mikemol-one": "m:one", '
    '"mikemol-two": "m:two"})\n'
)
_BUILD_ONE = 'venv_from_hub(name = "v", console_scripts = {"mikemol-one": "m:one"})\n'
_UNJUDGED = consolescripts_cli.EXIT_UNJUDGED
_MISSING = consolescripts_cli.EXIT_MISSING


def _args(tmp_path: Path, build: str) -> list[str]:
    """Write the three inputs and name them.

    Returns:
        the arguments for one complete check.

    """
    files = {"BUILD.bazel": build, "pre-commit": _GATE, "pyproject.toml": _PYPROJECT}
    for name, text in files.items():
        (tmp_path / name).write_text(text, encoding="utf-8")
    return [
        "--build",
        str(tmp_path / "BUILD.bazel"),
        "--gate",
        str(tmp_path / "pre-commit"),
        "--pyproject",
        str(tmp_path / "pyproject.toml"),
    ]


def test_a_venv_that_lists_every_gate_script_exits_zero(tmp_path: Path) -> None:
    """Both declared scripts the gate names are listed; the prose word is not demanded."""
    out = io.StringIO()
    holds(not consolescripts_cli.main(_args(tmp_path, _BUILD_BOTH), out))
    That(out.getvalue()).equals("2 required, 0 missing\n")


def test_a_script_the_venv_does_not_list_is_named_and_exits_one(tmp_path: Path) -> None:
    """The gate calls mikemol-two and the venv rule lists only mikemol-one."""
    out = io.StringIO()
    That(consolescripts_cli.main(_args(tmp_path, _BUILD_ONE), out)).equals(_MISSING)
    That(out.getvalue()).equals("MISSING mikemol-two\n2 required, 1 missing\n")


def test_an_extra_name_is_required_though_no_gate_script_names_it(tmp_path: Path) -> None:
    """A script reached indirectly is demanded when the caller adds it."""
    out = io.StringIO()
    args = [*_args(tmp_path, _BUILD_BOTH), "--extra", "mikemol-indirect"]
    That(consolescripts_cli.main(args, out)).equals(_MISSING)
    Having(out.getvalue()).contains("MISSING mikemol-indirect\n")


def test_a_build_file_with_no_venv_rule_cannot_be_judged(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """No venv_from_hub call is exit 2, never a pass with nothing missing."""
    out = io.StringIO()
    That(consolescripts_cli.main(_args(tmp_path, "filegroup(name = 'x')\n"), out)).equals(_UNJUDGED)
    holds(not out.getvalue())
    Having(capsys.readouterr().err).contains("could not judge")


def test_a_file_that_is_not_there_cannot_be_judged(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """An unreadable input is exit 2 with the reason on stderr."""
    args = _args(tmp_path, _BUILD_BOTH)
    (tmp_path / "pre-commit").unlink()
    That(consolescripts_cli.main(args, io.StringIO())).equals(_UNJUDGED)
    Having(capsys.readouterr().err).contains("could not judge")


@pytest.mark.parametrize(
    "args",
    [
        [],
        ["stray"],
        ["--nope", "x"],
        ["--build", "a", "--build", "b", "--gate", "g", "--pyproject", "p"],
        ["--build", "a", "--gate", "g"],
    ],
)
def test_arguments_that_name_no_complete_check_are_a_usage_error(
    args: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    """Nothing is read when the arguments are wrong; the usage line is printed, exit 2."""
    That(consolescripts_cli.main(args, io.StringIO())).equals(_UNJUDGED)
    Having(capsys.readouterr().err).contains("usage: mikemol-console-scripts")
