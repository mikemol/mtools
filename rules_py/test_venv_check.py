# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""venv_check against hand-built venvs: a good one passes, and each defect is named.

The venvs are built in tmp_path from the interpreter running this test: `bin/python3` is an
absolute symlink into a fake toolchain repo, and the distribution's package is put on the import
path through PYTHONPATH, which the checked subprocesses inherit.
"""

from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING

import pytest
import venv_check
from mikemol.expect import Having, That, needed

if TYPE_CHECKING:
    from collections.abc import Callable

_DIST = "fakedist"
_USAGE_EXIT = 2
_REPO = "fake_toolchain"
# Every form of keyword venv_check hands to subprocess.run.
_Passed = bool | Path | str | dict[str, str] | None


@pytest.fixture()
def venv(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Build a venv that satisfies every check: absolute link, note, own package importable.

    Returns:
        the venv directory.

    """
    toolchain = tmp_path / _REPO / "bin"
    toolchain.mkdir(parents=True)
    (toolchain / "python3").symlink_to(sys.executable)
    root = tmp_path / "venv"
    (root / "bin").mkdir(parents=True)
    (root / "bin" / "python3").symlink_to(toolchain / "python3")
    (root / "pythonhome.runfiles").write_text(_REPO + "\n", encoding="utf-8")
    package = tmp_path / "site" / "mikemol" / _DIST
    package.mkdir(parents=True)
    (package / "__init__.py").write_text("", encoding="utf-8")
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "site"))
    return root


def test_good_venv_has_no_findings(venv: Path) -> None:
    """The positive control: a venv with every property reports nothing."""
    That(venv_check.check(venv, _DIST)).equals([])


def test_missing_interpreter_is_named(tmp_path: Path) -> None:
    """A venv with no bin/python3 is one finding, before anything tries to run it."""
    (tmp_path / "bin").mkdir()
    [finding] = venv_check.check(tmp_path, _DIST)
    Having(finding).contains("no interpreter")


def test_relative_link_is_named(venv: Path) -> None:
    """A relative link is valid at one depth only, so it is a finding even where it resolves."""
    link = venv / "bin" / "python3"
    target = link.readlink()
    link.unlink()
    link.symlink_to(Path("..") / ".." / target.relative_to(target.parents[2]))
    needed(any("relative link" in f for f in venv_check.check_link(venv)))


def test_missing_pythonhome_note_is_named(venv: Path) -> None:
    """Without pythonhome.runfiles a sandboxed run has no PYTHONHOME, so the note is required."""
    (venv / "pythonhome.runfiles").unlink()
    [finding] = venv_check.check(venv, _DIST)
    Having(finding).contains("pythonhome.runfiles")


def test_note_naming_another_repo_is_named(venv: Path) -> None:
    """The link and the note are two answers to one question, and they must agree."""
    (venv / "pythonhome.runfiles").write_text("other_toolchain\n", encoding="utf-8")
    [finding] = venv_check.check(venv, _DIST)
    Having(finding).contains("other_toolchain")


def test_hardlinked_interpreter_is_accepted(venv: Path) -> None:
    """Under a sandbox bazel stages a regular file, not a link; the note still decides."""
    link = venv / "bin" / "python3"
    link.unlink()
    link.write_bytes(b"\x7fELF")
    That(venv_check.check_link(venv)).equals([])


def test_missing_own_package_is_named(venv: Path) -> None:
    """A venv that runs but cannot import mikemol.<dist> is missing its srcs."""
    [finding] = venv_check.check(venv, "notthere")
    Having(finding).contains("mikemol.notthere")


def test_shell_run_entry_is_named(venv: Path) -> None:
    """A console script with no shebang is run by the shell, and that is a finding."""
    entry = venv / "bin" / "mikemol-fake"
    entry.write_text("import sys\nsys.exit(0)\n", encoding="utf-8")
    entry.chmod(0o755)
    [finding] = venv_check.check_entries(venv, _DIST)
    Having(finding).contains("mikemol-fake")


def _entry(venv: Path, body: str) -> None:
    """Write an executable console script run by this interpreter."""
    entry = venv / "bin" / "mikemol-fake"
    entry.write_text(f"#!{sys.executable}\n{body}", encoding="utf-8")
    entry.chmod(0o755)


def test_a_slow_cheap_entry_passes(
    venv: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Slow on the clock and cheap in CPU passes: the forced form of a loaded host.

    The old wall bound is lowered under the sleep, so a check that still consults it fails here.
    """
    monkeypatch.setattr(venv_check, "_TIMEOUT_S", 0.2, raising=False)
    site = str(tmp_path / "site")
    _entry(
        venv,
        f"import sys, time\nsys.path.insert(0, {site!r})\nimport mikemol.{_DIST}\ntime.sleep(1)\n",
    )
    That(venv_check.check_entries(venv, _DIST)).equals([])


def test_no_child_is_given_a_wall_timeout(venv: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """No child gets a wall timeout, whatever name or literal would carry it."""
    seen: dict[str, _Passed] = {}

    def spy(argv: list[str], **kwargs: _Passed) -> SimpleNamespace:
        seen.update(kwargs)
        return SimpleNamespace(args=argv, returncode=0, stdout="", stderr="")

    monkeypatch.setattr("subprocess.run", spy)
    _entry(venv, "")
    venv_check.check_entries(venv, _DIST)
    Having(seen).contains("check")
    Having(seen).lacks("timeout")


def _limit_of(seconds: int) -> Callable[[int], tuple[int, int]]:
    """Build a stand-in for getrlimit that answers one limit for every resource.

    Returns:
        a function taking the resource number and giving (soft, hard) as that limit.

    """

    def getrlimit(_which: int) -> tuple[int, int]:
        return (seconds, seconds)

    return getrlimit


# A burner nothing bounds exits 0 after 5 CPU s, so a lost bound fails a test and never hangs it,
# and only an inherited limit can kill it.
_BUSY = "import time\nwhile time.process_time() < 5:\n    pass\n"


def test_an_entry_over_its_cpu_bound_is_killed(venv: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """An entry that burns past the CPU bound is killed, and the finding names CPU."""
    monkeypatch.setattr(venv_check, "_CPU_S", 1, raising=False)
    _entry(venv, _BUSY)
    [finding] = venv_check.check_entries(venv, _DIST)
    Having(finding).contains("mikemol-fake")
    Having(finding).contains("CPU bound 1 s")
    Having(finding).contains("(rc=-")


def test_an_inherited_hard_limit_below_the_bound_is_the_bound(
    venv: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A checker started under a lower hard CPU limit bounds its children by that limit."""
    monkeypatch.setattr("resource.getrlimit", _limit_of(2))
    _entry(venv, _BUSY)
    [finding] = venv_check.check_entries(venv, _DIST)
    Having(finding).contains("CPU bound 2 s")


def test_an_inherited_hard_limit_above_the_bound_leaves_the_bound(
    venv: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A hard limit above the declared bound does not raise the bound."""
    monkeypatch.setattr("resource.getrlimit", _limit_of(500))
    monkeypatch.setattr(venv_check, "_CPU_S", 1)
    _entry(venv, _BUSY)
    [finding] = venv_check.check_entries(venv, _DIST)
    Having(finding).contains("CPU bound 1 s")


def test_a_kill_short_of_the_bound_is_not_called_cpu(venv: Path) -> None:
    """A SIGKILL from elsewhere, as an OOM killer sends, is named as a kill, not as the bound."""
    _entry(venv, "import os, signal\nos.kill(os.getpid(), signal.SIGKILL)\n")
    [finding] = venv_check.check_entries(venv, _DIST)
    Having(finding).contains("killed by signal 9")
    Having(finding).lacks("CPU bound")


# Each burner stops by its own CPU clock at 2 s; `sys` burns almost all of it inside the kernel.
_BURNERS = {
    "user": "import time\nwhile time.process_time() < 2:\n    pass\n",
    "sys": (
        "import time\n"
        "with open('/dev/zero', 'rb', buffering=0) as zero:\n"
        "    while time.process_time() < 2:\n"
        "        zero.read(1 << 24)\n"
    ),
}


@pytest.mark.parametrize("kind", sorted(_BURNERS))
def test_cpu_burnt_by_grandchildren_is_summed(
    venv: Path, monkeypatch: pytest.MonkeyPatch, kind: str
) -> None:
    """Two waited children, each under the budget and together past it, fail an exit-0 entry."""
    monkeypatch.setattr(venv_check, "_CPU_S", 3, raising=False)
    child = f"subprocess.run([sys.executable, '-c', {_BURNERS[kind]!r}])"
    _entry(venv, f"import subprocess, sys\n{child}\n{child}\n")
    [finding] = venv_check.check_entries(venv, _DIST)
    Having(finding).contains("CPU bound 3 s")


def test_collection_failure_names_its_cause(
    venv: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A suite that fails to collect is named with pytest's own words, not only its exit code."""
    # The fake venv's interpreter is the base one; it reaches pytest through THIS interpreter's
    # whole path. Not pytest's directory alone: under bazel each package is its own runfiles
    # root, so pytest's parent lacks pluggy and the suite died on that, never reaching the
    # import this test plants.
    reach = [str(tmp_path / "site"), *(p for p in sys.path if p)]
    monkeypatch.setenv("PYTHONPATH", ":".join(reach))
    suite = tmp_path / "suite"
    (suite / "tests").mkdir(parents=True)
    (suite / "tests" / "test_broken.py").write_text(
        "import no_such_module_w350\n", encoding="utf-8"
    )
    [finding] = venv_check.check_suite(venv, suite)
    Having(finding).contains("no_such_module_w350")


def test_a_suite_of_one_test_collects(
    venv: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One test is reported as "1 test collected"; that is a collected suite, not a failure."""
    reach = [str(tmp_path / "site"), *(p for p in sys.path if p)]
    monkeypatch.setenv("PYTHONPATH", ":".join(reach))
    suite = tmp_path / "suite"
    (suite / "tests").mkdir(parents=True)
    body = "def test_it() -> None:\n    pass\n"
    (suite / "tests" / "test_one.py").write_text(body, encoding="utf-8")
    That(venv_check.check_suite(venv, suite)).equals([])


def test_usage_error_is_exit_2(capsys: pytest.CaptureFixture[str]) -> None:
    """Too few arguments is a usage error, never a pass."""
    That(venv_check.main([])).equals(_USAGE_EXIT)
    Having(capsys.readouterr().err).contains("usage")
