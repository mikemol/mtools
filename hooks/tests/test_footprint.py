# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The footprint audit compares what a test opens with the inputs its target declares."""

from collections.abc import Sequence
from pathlib import Path

from mikemol.expect import That, holds

from mikemol.hooks import footprint

_COMMAND = ("python3", "-m", "pytest")


def _openat(path: str, result: str) -> str:
    return f'123 openat(AT_FDCWD, "{path}", O_RDONLY|O_CLOEXEC) = {result}'


def _runner(trace: str, ran: list[Sequence[str]], *, blind: bool = False) -> footprint.Runner:
    # A fake strace: the probe's `cat` is traced truly unless `blind`; the command gets `trace`.
    def run(argv: Sequence[str], _cwd: Path) -> tuple[int, str]:
        ran.append(argv)
        probing = argv[-2] == footprint.CAT
        text = (_openat(argv[-1], "3") if not blind else "") if probing else trace
        Path(argv[argv.index("-o") + 1]).write_text(text, encoding="utf-8")
        return 0, ""

    return run


def test_only_a_successful_open_is_a_read() -> None:
    """A probe that fails with ENOENT opens nothing, and only a descriptor result counts."""
    trace = "\n".join([_openat("/r/a.py", "3"), _openat("/r/b.py", "-1 ENOENT (No such file)")])
    That(footprint.opened(trace)).equals({"/r/a.py"})


def test_a_path_outside_the_root_or_not_a_file_is_not_a_repo_input(tmp_path: Path) -> None:
    """Only a regular file inside the repo root is named, relative to it."""
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "a.py").write_text("x", encoding="utf-8")
    seen = {str(tmp_path / "src" / "a.py"), str(tmp_path / "src"), "/etc/hostname"}
    That(footprint.within(seen, tmp_path)).equals({"src/a.py"})


def test_an_undeclared_read_is_missing_and_an_unread_declaration_is_unused() -> None:
    """Both directions are findings, the omitted file first."""
    got = footprint.findings(["a.py", "c.py"], ["a.py", "b.py"])
    That(got).equals(["MISSING b.py", "UNUSED c.py"])


def test_a_declaration_matching_the_trace_has_no_finding() -> None:
    """The audit is clean only when the two sets are equal."""
    That(footprint.findings(["a.py"], ["a.py"])).equals([])


def test_the_command_runs_under_strace_following_children_and_tracing_opens() -> None:
    """The argv names strace, `-f`, the openat trace and the output file before the command."""
    argv = footprint.trace_argv(Path("/t/out"), _COMMAND)
    That(argv).equals(["strace", "-f", "-e", "trace=openat", "-o", "/t/out", *_COMMAND])


def test_a_host_without_strace_is_degraded_and_runs_nothing(tmp_path: Path) -> None:
    """No trace is not a clean trace: the finding is DEGRADED and no process starts."""
    ran: list[Sequence[str]] = []
    got = footprint.audit(
        _COMMAND, tmp_path, ["a.py"], run=_runner("", ran), which=lambda _name: None
    )
    That(got).equals([footprint.DEGRADED])
    That(ran).equals([])


def test_an_audit_traces_the_command_and_compares_the_repo_files_it_opened(
    tmp_path: Path,
) -> None:
    """A planted trace of one declared and one undeclared file gives the one MISSING line."""
    for name in ("a.py", "b.py"):
        (tmp_path / name).write_text("x", encoding="utf-8")
    trace = "\n".join(_openat(str(tmp_path / n), "3") for n in ("a.py", "b.py"))
    ran: list[Sequence[str]] = []
    got = footprint.audit(
        _COMMAND, tmp_path, ["a.py"], run=_runner(trace, ran), which=lambda _name: "/usr/bin/strace"
    )
    That(got).equals(["MISSING b.py"])
    That([argv[-2] == footprint.CAT for argv in ran]).equals([True, False])


def test_a_blind_tracer_is_degraded_and_the_command_never_runs(tmp_path: Path) -> None:
    """W2022: a tracer that cannot see a file `cat` opened writes an empty, believable trace.

    The control is the same audit with a sighted tracer, which runs the command and reports.
    """
    (tmp_path / "a.py").write_text("x", encoding="utf-8")
    trace = _openat(str(tmp_path / "a.py"), "3")
    ran: list[Sequence[str]] = []
    blind = footprint.audit(
        _COMMAND,
        tmp_path,
        ["a.py"],
        run=_runner(trace, ran, blind=True),
        which=lambda _name: "/usr/bin/strace",
    )
    That(blind).equals([footprint.DEGRADED])
    That([argv[-2] for argv in ran]).equals([footprint.CAT])
    sighted = footprint.audit(
        _COMMAND,
        tmp_path,
        ["a.py"],
        run=_runner(trace, []),
        which=lambda _name: "/usr/bin/strace",
    )
    That(sighted).equals([])


def test_a_trace_that_names_other_files_but_not_the_known_one_is_still_blind(
    tmp_path: Path,
) -> None:
    """Seeing SOME opens is not seeing the probe's: the known file's own path must be named."""
    other = _openat("/etc/ld.so.cache", "3")

    def run(argv: Sequence[str], _cwd: Path) -> tuple[int, str]:
        Path(argv[argv.index("-o") + 1]).write_text(other, encoding="utf-8")
        return 0, ""

    holds(footprint.sees_opens(run, tmp_path) is False)
