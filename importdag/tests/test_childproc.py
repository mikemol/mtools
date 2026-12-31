# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for importdag's one child starter: it adds no power, and no other module has it."""

from __future__ import annotations

import importlib
import inspect
import pkgutil
import sys
from types import ModuleType
from typing import TYPE_CHECKING, cast

from mikemol.expect import That, holds, needed

import mikemol.importdag
from mikemol.importdag import childproc

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

_EXIT_FOUR = 4
_SCRIPT = (
    "import os, sys\n"
    "sys.stdout.write('out:' + os.path.basename(os.getcwd()) + ':' + os.environ.get('W3493', ''))\n"
    "sys.stderr.write('err')\n"
    "sys.exit(4)\n"
)


class _Finished:
    """What the spy hands back where the real call would return a finished process."""

    returncode = 0
    stdout = ""
    stderr = ""


def test_capture_returns_the_childs_status_and_both_streams_and_never_raises_on_failure(
    tmp_path: Path,
) -> None:
    """A child that exits 4 gives its status, its stdout and its stderr, and no exception."""
    done = childproc.capture([sys.executable, "-c", _SCRIPT], cwd=tmp_path, env={"W3493": "yes"})
    That(done.returncode).equals(_EXIT_FOUR)
    That(done.stdout).equals(f"out:{tmp_path.name}:yes")
    That(done.stderr).equals("err")


def test_capture_hands_the_argv_cwd_env_and_timeout_to_the_child_as_given(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The adapter passes a list argv, the cwd, the env and the timeout through, and no shell.

    ⚑ NO MORE POWER THAN THE FOUR CALLERS HAD: the spy sees every keyword the adapter hands to the
    standard library, so a `shell=True`, a changed `check` or a dropped `timeout` would fail here.
    """
    seen: dict[str, object] = {}

    def spy(argv: list[str], **kwargs: object) -> _Finished:
        seen["argv"] = argv
        seen.update(kwargs)
        return _Finished()

    monkeypatch.setattr("subprocess.run", spy)
    childproc.capture(("git", "status"), cwd=tmp_path, env={"A": "b"}, timeout=7.0)
    That(seen).equals(
        {
            "argv": ["git", "status"],
            "cwd": tmp_path,
            "env": {"A": "b"},
            "capture_output": True,
            "text": True,
            "timeout": 7.0,
            "check": False,
        }
    )


def test_capture_with_no_cwd_env_or_timeout_leaves_each_to_the_standard_library(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With none given, the adapter passes None for each, which is the library's own default."""
    seen: dict[str, object] = {}

    def spy(_argv: list[str], **kwargs: object) -> _Finished:
        seen.update(kwargs)
        return _Finished()

    monkeypatch.setattr("subprocess.run", spy)
    childproc.capture(["x"])
    That((seen["cwd"], seen["env"], seen["timeout"])).equals((None, None, None))


def test_the_timeout_error_callers_catch_is_the_standard_librarys() -> None:
    """`childproc.TimedOut` is the library's timeout error, so a caller needs no import of it."""
    needed(issubclass(childproc.TimedOut, Exception))
    That(childproc.TimedOut.__module__).equals("subprocess")
    That(childproc.TimedOut.__name__).equals("TimeoutExpired")


def test_no_module_of_the_package_but_the_adapter_holds_subprocess() -> None:
    """Only `childproc` imports `subprocess`: a caller that starts a child itself fails here.

    ⚑ THE CHECK THAT KEEPS THE EXEMPTIONS HONEST (W3493): the two lint exemptions live on the
    adapter alone, so a module that imported `subprocess` again would either need a new one or
    break the ratchet. Each module is imported and its namespace read, for the module itself and
    for any name that came from it (`from subprocess import run`).
    """
    holders: list[str] = []
    for info in pkgutil.iter_modules(mikemol.importdag.__path__):
        if info.name == "childproc":
            continue
        module = importlib.import_module(f"mikemol.importdag.{info.name}")
        for name, value in cast("dict[str, object]", vars(module)).items():
            origin = value if isinstance(value, ModuleType) else inspect.getmodule(value)
            if origin is not None and origin.__name__ == "subprocess":
                holders.append(f"{info.name}.{name}")
    holds(not holders)
