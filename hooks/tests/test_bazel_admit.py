# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `bazel_admit`: heavy bazel commands go through membudget, light ones never do."""

from __future__ import annotations

import io
import os
import signal
import stat
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
from mikemol.expect import Having, That, holds, instance, needed, present

from mikemol.hooks import bazel_admit, bypass_census, host_facts, runproc

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

pytestmark = pytest.mark.stages("//:.bazelversion")

REAL = "/real/bazel"
BUILD_MB = bazel_admit.HEAVY_MB["build"]
SIGNAL_MASK = (1 << (signal.SIGPIPE - 1)) | (1 << (signal.SIGXFSZ - 1))
REPORTING_CLIENT = (
    '#!/bin/sh\ngrep "^SigIgn" /proc/self/status\necho "LC_CTYPE=${LC_CTYPE-unset}"\n'
)
ADMIT_ENTRY = (
    "import sys\nfrom mikemol.hooks import bazel_admit\n"
    "sys.exit(bazel_admit.main(['--', *sys.argv[1:]]))\n"
)


def _through_admit(tmp_path: Path, extra: Mapping[str, str]) -> tuple[int, str]:
    """Run `main` in a fresh python with no locale set, in front of a client that reports itself.

    Returns:
        the mask of signals the client found ignored, and the LC_CTYPE line it printed.

    """
    client = tmp_path / "client"
    client.write_text(REPORTING_CLIENT, encoding="utf-8")
    client.chmod(stat.S_IRWXU)
    paths = os.pathsep.join(entry for entry in sys.path if entry)
    env = {"PATH": "/usr/bin:/bin", "PYTHONPATH": paths, **extra}
    done = runproc.run([sys.executable, "-c", ADMIT_ENTRY, str(client), "info"], tmp_path, env)
    That(done.returncode).equals(0)
    ignored, locale = done.stdout.splitlines()
    return int(ignored.split()[1], 16), locale


def _at_8(args: list[str]) -> bazel_admit.Found:
    """Find the verb in `args` as the 8.7.0 client's flags read it.

    Returns:
        what `verb_at` answers.

    """
    return bazel_admit.verb_at(args, bazel_admit.READ_8)


def _of_8(args: list[str]) -> str | None:
    """Name the verb in `args` as the 8.7.0 client's flags read it.

    Returns:
        what `verb_of` answers.

    """
    return bazel_admit.verb_of(args, bazel_admit.READ_8)


BAZEL_FAILED = 7
EX_TEMPFAIL = 75


class _Exec:
    """Record what would have been executed, and answer a fixed exit code."""

    def __init__(self, code: int = 0) -> None:
        self.code = code
        self.runs: list[tuple[list[str], dict[str, str]]] = []

    def __call__(self, argv: Sequence[str], env: Mapping[str, str]) -> int:
        """Record the command and its environment, and return the fixed code.

        Returns:
            the exit code.

        """
        self.runs.append((list(argv), dict(env)))
        return self.code


def _supports(argv: Sequence[str]) -> bazel_admit.Probed:
    """Answer the capabilities query as a membudget with the zram gate does.

    Returns:
        the capability list.

    """
    That(argv[1]).equals("capabilities")
    return bazel_admit.Capable("zram-gate\n")


def _too_old(argv: Sequence[str]) -> bazel_admit.Probed:
    """Answer the capabilities query as an older membudget does: with its usage and exit 2.

    Returns:
        the probe's word for a program that does not know the query.

    """
    del argv
    return bazel_admit.NotUnderstood(bazel_admit.EXIT_USAGE)


def _other(argv: Sequence[str]) -> bazel_admit.Probed:
    """Answer the query with capabilities that do not include the gate.

    Returns:
        an unrelated capability.

    """
    del argv
    return bazel_admit.Capable("something-else\n")


def _empty(argv: Sequence[str]) -> bazel_admit.Probed:
    """Answer the query successfully with nothing.

    Returns:
        the empty answer.

    """
    del argv
    return bazel_admit.Capable("")


def _crashed(argv: Sequence[str]) -> bazel_admit.Probed:
    """Answer the query as a membudget that crashed does: no answer, with a cause.

    Returns:
        the probe's word for a program that gave no answer.

    """
    del argv
    return bazel_admit.Failed("exited 1")


def _budget(tmp_path: Path) -> Path:
    """Make a stand-in `mikemol-membudget` file named by MEMBUDGET_BIN.

    Returns:
        its path.

    """
    tool = tmp_path / "mikemol-membudget"
    tool.write_text("#!/bin/sh\n", encoding="utf-8")
    return tool


def _script(path: Path, body: str) -> Path:
    """Write an executable shell script.

    Returns:
        its path.

    """
    path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    path.chmod(0o755)
    return path


def test_the_verb_is_the_first_word_that_is_not_a_startup_option() -> None:
    """Startup options come first and are skipped; no verb at all is None."""
    That(_of_8(["--output_base=/x", "test", "//..."])).equals("test")
    That(_of_8(["build", "--config=x"])).equals("build")
    That(_of_8([])).is_same(None)
    That(_of_8(["--version"])).is_same(None)


def test_a_startup_option_with_a_separate_value_does_not_name_its_value_as_the_verb() -> None:
    """W3039: `--output_base /x test` is the verb `test`, not `/x`, so it is gated as heavy."""
    That(_of_8(["--output_base", "/x", "test", "//..."])).equals("test")
    That(bazel_admit.estimate_mb(_of_8(["--output_base", "/x", "build"]))).equals(
        bazel_admit.HEAVY_MB["build"]
    )
    That(_of_8(["--output_base=/x", "--max_idle_secs", "5", "run", "//t"])).equals("run")
    That(_of_8(["--batch", "--output_user_root", "/r", "test"])).equals("test")


def test_a_value_that_reads_as_a_flag_or_as_a_verb_is_still_the_options_value() -> None:
    """The client takes the next word whatever it looks like, so neither can be the verb."""
    That(_of_8(["--output_base", "--batch", "test"])).equals("test")
    That(_of_8(["--output_base", "build", "info"])).equals("info")
    That(_of_8(["--output_base", "/x"])).is_same(None)


def test_every_unary_startup_flag_the_client_registers_takes_its_value() -> None:
    """The set is the 8.7.0 client's unary flags; a nullary one takes no value."""
    for flag in sorted(bazel_admit.UNARY_STARTUP_OPTIONS):
        That(_of_8([flag, "/v", "test"])).equals("test", flag)
    for flag in ("--batch", "--quiet", "--watchfs", "--nowatchfs", "--ignore_all_rc_files"):
        That(_of_8([flag, "test"])).equals("test", flag)


def test_a_flag_the_sets_do_not_know_makes_the_verb_ambiguous_not_a_value_less_flag() -> None:
    """W3039, host ruling: `--newflag /x test` cannot be told, so it is named and never ungated."""
    That(_at_8(["--newflag", "/x", "test"])).equals(bazel_admit.Ambiguous("--newflag"))
    That(_at_8(["--batch", "--newflag", "build"])).equals(bazel_admit.Ambiguous("--newflag"))
    That(_at_8(["-x", "--output_base", "/o", "--y", "test"])).equals(bazel_admit.Ambiguous("-x"))
    That(_of_8(["--newflag", "/x", "test"])).is_same(None)


def test_a_known_flag_or_a_flag_with_its_value_attached_is_not_ambiguous() -> None:
    """Boolean flags and their `--no` forms, unary flags and `--flag=value` leave the verb plain."""
    That(_at_8(["--newflag=1", "test"])).equals(bazel_admit.At(1))
    That(_at_8(["--batch", "--nowatchfs", "--quiet", "run"])).equals(bazel_admit.At(3))
    That(_at_8(["--output_base", "/x", "build"])).equals(bazel_admit.At(2))
    That(_at_8(["build"])).equals(bazel_admit.At(0))
    That(_at_8([])).equals(bazel_admit.NoVerb())
    That(_at_8(["--version"])).equals(bazel_admit.NoVerb())
    That(_at_8(["--noquiet_nothing", "build"])).equals(bazel_admit.Ambiguous("--noquiet_nothing"))


def test_an_ambiguous_command_is_admitted_as_the_heaviest_verb_and_names_the_flag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It runs under the hold with the largest estimate, never ungated, and says which flag."""
    monkeypatch.chdir(tmp_path)
    tool = _budget(tmp_path)
    env = {bazel_admit.MEMBUDGET_ENV: str(tool)}
    run, err = _Exec(), io.StringIO()
    _pinned_workspace(tmp_path)
    (tmp_path / ".bazelversion").write_text("8.7.0\n", encoding="utf-8")
    args = [REAL, "--newflag", "/x", "info"]
    That(bazel_admit.admit(args, env, run, err, _supports)).equals(0)
    heaviest = str(max(bazel_admit.HEAVY_MB.values()))
    That(run.runs[0][0]).equals([str(tool), "hold", heaviest, "bazel", "--", *args])
    Having(err.getvalue()).contains("--newflag is not a startup flag of bazel 8.7.0")


def test_an_ambiguous_command_is_refused_like_a_heavy_one_when_the_gate_cannot_be_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The probe's failure refuses it with the code, and no environment variable runs it."""
    monkeypatch.chdir(tmp_path)
    tool = _budget(tmp_path)
    env = {bazel_admit.MEMBUDGET_ENV: str(tool)}
    run, err = _Exec(), io.StringIO()
    args = [REAL, "--newflag", "/x", "info"]
    That(bazel_admit.admit(args, env, run, err, _crashed)).equals(bazel_admit.EXIT_UNADMITTED)
    That(run.runs).equals([])
    again = _Exec()
    skip = {**env, bypass_census.OPT_OUT_ENV: "0"}
    code = bazel_admit.admit(args, skip, again, io.StringIO(), _crashed)
    That(code).equals(bazel_admit.EXIT_UNADMITTED)
    That(again.runs).equals([])


def test_the_flag_sets_are_read_from_the_pinned_client_and_a_repin_must_reread_them() -> None:
    """The repository's `.bazelversion` is a version whose startup flags were read."""
    pinned = (Path(__file__).absolute().parents[2] / ".bazelversion").read_text(encoding="utf-8")
    Having(bazel_admit.STARTUP_BY_VERSION).contains(
        pinned.strip(),
        (
            f".bazelversion pins {pinned.strip()} but STARTUP_BY_VERSION holds only "
            f"{sorted(bazel_admit.STARTUP_BY_VERSION)}: run that client's "
            "`bazel --batch help startup_options` and add its sets"
        ),
    )


def test_each_listed_version_has_its_own_set_and_an_unlisted_one_has_none() -> None:
    """8.7.0 and the 9.3 clients are read apart; an unlisted version is never a neighbour's."""
    pick = bazel_admit.startup_sets
    That(pick(bazel_admit.Pinned("8.7.0"))).is_same(bazel_admit.READ_8)
    That(pick(bazel_admit.Pinned("9.3.0"))).is_same(bazel_admit.READ_9)
    That(pick(bazel_admit.Pinned("9.3.3"))).is_same(bazel_admit.READ_9)
    That(pick(bazel_admit.Pinned("9.9.9"))).is_same(bazel_admit.UNREAD)
    That(pick(bazel_admit.Pinned("8.7"))).is_same(bazel_admit.UNREAD)
    That(pick(bazel_admit.Unpinned("nothing"))).is_same(bazel_admit.UNREAD)


def test_a_flag_one_client_registers_and_the_other_does_not_reads_per_version() -> None:
    """9.x added `--extra_classpath` (unary) and dropped `--watchfs`; each reads by its own set."""
    extra = ["--extra_classpath", "/x", "test"]
    That(bazel_admit.verb_at(extra, bazel_admit.READ_9)).equals(bazel_admit.At(2))
    That(bazel_admit.verb_at(extra, bazel_admit.READ_8)).equals(
        bazel_admit.Ambiguous("--extra_classpath")
    )
    watch = ["--watchfs", "test"]
    That(bazel_admit.verb_at(watch, bazel_admit.READ_8)).equals(bazel_admit.At(1))
    That(bazel_admit.verb_at(watch, bazel_admit.READ_9)).equals(bazel_admit.Ambiguous("--watchfs"))
    flag = "--experimental_remote_repo_contents_cache"
    cache = [flag, f"--no{flag.removeprefix('--')}", "test"]
    That(bazel_admit.verb_at(cache, bazel_admit.READ_9)).equals(bazel_admit.At(2))


def test_every_flag_of_the_9_3_sets_reads_as_its_kind() -> None:
    """A unary flag takes the next word as its value; a boolean and its `--no` form take none."""
    for flag in sorted(bazel_admit.UNARY_STARTUP_OPTIONS_9):
        That(bazel_admit.verb_of([flag, "/v", "test"], bazel_admit.READ_9)).equals("test", flag)
    for flag in sorted(bazel_admit.BOOLEAN_STARTUP_OPTIONS_9):
        That(bazel_admit.verb_of([flag, "test"], bazel_admit.READ_9)).equals("test", flag)
        negated = f"--no{flag.removeprefix('--')}"
        That(bazel_admit.verb_of([negated, "test"], bazel_admit.READ_9)).equals("test", negated)


def test_an_unlisted_version_reads_every_flag_as_unknown() -> None:
    """With no set, a flag followed by a word is ambiguous, even one every client has."""
    That(bazel_admit.verb_at(["--batch", "test"], bazel_admit.UNREAD)).equals(
        bazel_admit.Ambiguous("--batch")
    )
    That(bazel_admit.verb_at(["--batch=1", "test"], bazel_admit.UNREAD)).equals(bazel_admit.At(1))
    That(bazel_admit.verb_at(["test"], bazel_admit.UNREAD)).equals(bazel_admit.At(0))


def _pinned_workspace(root: Path) -> Path:
    """Make `root` a bazel workspace: it holds a `MODULE.bazel`.

    Returns:
        `root`.

    """
    root.mkdir(parents=True, exist_ok=True)
    (root / "MODULE.bazel").write_text("", encoding="utf-8")
    return root


def test_the_pin_is_the_env_then_the_rc_files_then_the_first_line_of_the_version_file(
    tmp_path: Path,
) -> None:
    """Bazelisk 1.29.0's order: the environment, the root's .bazeliskrc, ~/.bazeliskrc, the file."""
    pin = bazel_admit.pinned_version
    root = _pinned_workspace(tmp_path / "ws")
    instance(pin(root, {}), bazel_admit.Unpinned)
    version_file = root / ".bazelversion"
    version_file.write_text("9.3.3\nsecond line\n", encoding="utf-8")
    That(pin(root, {})).equals(bazel_admit.Pinned("9.3.3"))
    version_file.write_text("9.3.3 # the client\n", encoding="utf-8")
    That(pin(root, {})).equals(bazel_admit.Pinned("9.3.3 # the client"))
    version_file.write_text("9.3.0\r\n", encoding="utf-8")
    That(pin(root, {})).equals(bazel_admit.Pinned("9.3.0"))
    rc = root / ".bazeliskrc"
    rc.write_text(
        "# USE_BAZEL_VERSION=1.0.0\nOTHER=x\nUSE_BAZEL_VERSION = 8.7.0\n", encoding="utf-8"
    )
    That(pin(root, {})).equals(bazel_admit.Pinned("8.7.0"))
    env = {bazel_admit.VERSION_ENV: "9.3.3"}
    That(pin(root, env)).equals(bazel_admit.Pinned("9.3.3"))
    version_file.write_text("\n", encoding="utf-8")
    rc.unlink()
    instance(pin(root, {}), bazel_admit.Unpinned)


def test_the_pin_comes_from_a_home_bazeliskrc_after_the_workspace_one(tmp_path: Path) -> None:
    """The root's .bazeliskrc beats the home one, and the home one beats .bazelversion."""
    home = tmp_path / "home"
    home.mkdir()
    work = _pinned_workspace(tmp_path / "work")
    (home / ".bazeliskrc").write_text("USE_BAZEL_VERSION=9.3.0\n", encoding="utf-8")
    (work / ".bazelversion").write_text("8.7.0\n", encoding="utf-8")
    env = {"HOME": str(home)}
    That(bazel_admit.pinned_version(work, env)).equals(bazel_admit.Pinned("9.3.0"))
    (work / ".bazeliskrc").write_text("USE_BAZEL_VERSION=9.3.3\n", encoding="utf-8")
    That(bazel_admit.pinned_version(work, env)).equals(bazel_admit.Pinned("9.3.3"))


def test_the_pin_is_read_at_the_workspace_root_from_a_subdirectory(tmp_path: Path) -> None:
    """A command run from `root/a/b` reads the root's `.bazelversion`, not a nearer one."""
    root = _pinned_workspace(tmp_path / "ws")
    deep = root / "a" / "b"
    deep.mkdir(parents=True)
    (root / ".bazelversion").write_text("8.7.0\n", encoding="utf-8")
    That(bazel_admit.pinned_version(deep, {})).equals(bazel_admit.Pinned("8.7.0"))
    (root / "a" / ".bazelversion").write_text("9.3.3\n", encoding="utf-8")
    That(bazel_admit.pinned_version(deep, {})).equals(bazel_admit.Pinned("8.7.0"))


def test_each_workspace_marker_makes_a_root_and_a_file_below_the_root_is_not_read(
    tmp_path: Path,
) -> None:
    """MODULE.bazel, REPO.bazel, WORKSPACE.bazel and WORKSPACE each mark the root's pin."""
    for marker in bazel_admit.WORKSPACE_MARKERS:
        root = tmp_path / marker
        root.mkdir()
        (root / marker).write_text("", encoding="utf-8")
        (root / ".bazelversion").write_text("9.3.0\n", encoding="utf-8")
        That(bazel_admit.pinned_version(root, {})).equals(bazel_admit.Pinned("9.3.0"))
    bare = _pinned_workspace(tmp_path / "bare")
    (bare / "sub").mkdir()
    (bare / "sub" / ".bazelversion").write_text("9.3.0\n", encoding="utf-8")
    instance(bazel_admit.pinned_version(bare / "sub", {}), bazel_admit.Unpinned)


def test_a_command_run_from_a_subdirectory_is_read_with_the_pinned_clients_flags(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Admitting from `root/sub` reads root's `.bazelversion`: a 9.3 flag is light, not heavy."""
    root = _pinned_workspace(tmp_path / "ws")
    (root / ".bazelversion").write_text("9.3.3\n", encoding="utf-8")
    sub = root / "sub"
    sub.mkdir()
    monkeypatch.chdir(sub)
    tool = _budget(tmp_path)
    run, err = _Exec(), io.StringIO()
    args = [REAL, "--extra_classpath", "/x", "info"]
    env = {bazel_admit.MEMBUDGET_ENV: str(tool)}
    That(bazel_admit.admit(args, env, run, err, _supports)).equals(0)
    That(run.runs[0][0]).equals(args)
    That(err.getvalue()).equals("")


def _admit_under(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, version: str) -> tuple[bool, str]:
    """Admit `--extra_classpath /x info` in a workspace that pins `version`.

    Returns:
        what the command was run as (`hold` when gated) and what was said on stderr.

    """
    monkeypatch.chdir(tmp_path)
    _pinned_workspace(tmp_path)
    (tmp_path / ".bazelversion").write_text(f"{version}\n", encoding="utf-8")
    tool = _budget(tmp_path)
    env = {bazel_admit.MEMBUDGET_ENV: str(tool)}
    run, err = _Exec(), io.StringIO()
    args = [REAL, "--extra_classpath", "/x", "info"]
    That(bazel_admit.admit(args, env, run, err, _supports)).equals(0)
    return run.runs[0][0][1:2] == ["hold"], err.getvalue()


def test_a_9_3_flag_is_light_under_9_3_and_heavy_under_8_7_and_under_an_unlisted_version(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The same command line gates by the pinned client: `info` is light only where it is read."""
    gated, said = _admit_under(tmp_path, monkeypatch, "9.3.3")
    holds(not gated)
    That(said).equals("")
    gated, said = _admit_under(tmp_path, monkeypatch, "8.7.0")
    holds(gated)
    Having(said).contains("--extra_classpath is not a startup flag of bazel 8.7.0")
    gated, said = _admit_under(tmp_path, monkeypatch, "9.9.9")
    holds(gated)
    Having(said).contains("bazel 9.9.9's startup flags have not been read")


def test_only_heavy_verbs_have_a_memory_estimate() -> None:
    """build, test, run, coverage and fetch are admitted; info, query and a bare bazel are not."""
    That(bazel_admit.estimate_mb("build")).equals(BUILD_MB)
    That(bazel_admit.estimate_mb("test")).equals(BUILD_MB)
    for light in ("info", "query", "version", "shutdown", None):
        That(bazel_admit.estimate_mb(light)).is_same(None)


def test_a_hold_carries_the_zram_ceiling_and_the_wait_bound_to_membudget(tmp_path: Path) -> None:
    """The wait is membudget's: it is told the ceiling, and no clock bounds it unless named."""
    tool = _budget(tmp_path)
    env = {bazel_admit.MEMBUDGET_ENV: str(tool)}
    argv, gated, note = bazel_admit.plan(REAL, ["test", "//..."], BUILD_MB, env, _supports)
    That(argv).equals([str(tool), "hold", str(BUILD_MB), "bazel", "--", REAL, "test", "//..."])
    Having(argv[:3]).lacks("run")
    That(gated[bazel_admit.ZRAM_MAX_ENV]).equals(str(host_facts.REFUSE_FRACTION))
    Having(gated).lacks(bazel_admit.TIMEOUT_ENV)
    Having(present(note)).contains("not the pinned install's")


def test_a_named_membudget_is_pinned_only_when_it_lives_in_the_pinned_install(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W5074 host revision: MEMBUDGET_BIN naming a checkout's build is a fallback and says so."""
    _nowhere(tmp_path, monkeypatch)
    inside = _pinned(tmp_path)
    outside = _budget(tmp_path)
    That(bazel_admit.locate_budget({bazel_admit.MEMBUDGET_ENV: str(inside)})).equals(
        bazel_admit.PinnedTool(inside)
    )
    That(bazel_admit.locate_budget({bazel_admit.MEMBUDGET_ENV: str(outside)})).equals(
        bazel_admit.FallbackTool(outside)
    )
    _argv, _gated, note = bazel_admit.plan(
        REAL, ["test", "//t"], BUILD_MB, {bazel_admit.MEMBUDGET_ENV: str(outside)}, _supports
    )
    Having(present(note)).contains(f"using {outside}")


def test_the_bound_follows_the_callers_setting_and_what_the_caller_set_is_kept(
    tmp_path: Path,
) -> None:
    """BAZEL_ADMIT_MAX_WAIT_S names a bound; an explicit MEMBUDGET_* value wins."""
    tool = _budget(tmp_path)
    base = {bazel_admit.MEMBUDGET_ENV: str(tool), bazel_admit.MAX_WAIT_ENV: "60"}
    _argv, gated, _note = bazel_admit.plan(REAL, ["build"], BUILD_MB, base, _supports)
    That(gated[bazel_admit.TIMEOUT_ENV]).equals("60")
    own = {**base, bazel_admit.TIMEOUT_ENV: "5", bazel_admit.ZRAM_MAX_ENV: "0.5"}
    _argv, gated, _note = bazel_admit.plan(REAL, ["build"], BUILD_MB, own, _supports)
    That(gated[bazel_admit.TIMEOUT_ENV]).equals("5")
    That(gated[bazel_admit.ZRAM_MAX_ENV]).equals("0.5")


def _nowhere(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Run from a directory with no venv, an empty PATH and an interpreter with nothing beside it.

    Returns:
        the directory the command runs in.

    """
    here = tmp_path / "here"
    here.mkdir()
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    monkeypatch.setattr("sys.executable", str(tmp_path / "interp" / "bin" / "python"))
    monkeypatch.chdir(here)
    return here


def _pinned(tmp_path: Path) -> Path:
    """Make a stand-in membudget of the pinned install, beside nothing else.

    Returns:
        its path.

    """
    tool = tmp_path / "luthen-tools" / "live" / "nemik" / "bin" / bazel_admit.MEMBUDGET
    tool.parent.mkdir(parents=True)
    tool.write_text("#!/bin/sh\n", encoding="utf-8")
    return tool


def _built_in_a_checkout(root: Path) -> Path:
    """Make a stand-in membudget in a checkout's bazel-bin, where the fence's venv puts it.

    Returns:
        its path.

    """
    tool = root / "bazel-bin" / "fence" / ".venv" / "bin" / bazel_admit.MEMBUDGET
    tool.parent.mkdir(parents=True)
    tool.write_text("#!/bin/sh\n", encoding="utf-8")
    return tool


def test_the_build_that_makes_membudget_runs_named_and_no_other_command_does(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Host ruling: bootstrap is a fact read from the command, with no environment switch."""
    _nowhere(tmp_path, monkeypatch)
    argv, gated, note = bazel_admit.plan(REAL, ["build", "//fence:.venv"], BUILD_MB, {}, _supports)
    That(argv).equals([REAL, "build", "//fence:.venv"])
    Having(gated).lacks(bazel_admit.ZRAM_MAX_ENV)
    note = present(note)
    Having(note).contains(f"bootstrap (no {bazel_admit.MEMBUDGET} at the pinned install)")
    Having(note).contains("without admission or a zram gate")
    named = {bazel_admit.MEMBUDGET_ENV: "/named/pin/mikemol-membudget"}
    _argv, _gated, said = bazel_admit.plan(REAL, ["build", "//fence:.venv"], BUILD_MB, named)
    Having(present(said)).contains("no mikemol-membudget at /named/pin/mikemol-membudget")
    for other in (
        ["build", "//fence:.venv", "//hooks:suite"],
        ["test", "//fence:.venv"],
        ["build", "//fence:fence"],
        ["build"],
        ["--output_base", "/x", "build", "//fence:.venv"],
    ):
        with pytest.raises(bazel_admit.UnadmittedError):
            bazel_admit.plan(REAL, other, BUILD_MB, {}, _supports)


def test_no_environment_variable_turns_the_refusal_off(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A switch would be one more bypass line: none of the names that were ever one works."""
    _nowhere(tmp_path, monkeypatch)
    for name in ("BAZEL_ADMIT", "BAZEL_ADMIT_BOOTSTRAP", bypass_census.OPT_OUT_ENV):
        with pytest.raises(bazel_admit.UnadmittedError):
            bazel_admit.plan(REAL, ["test", "//t"], BUILD_MB, {name: "1"}, _supports)


def test_a_heavy_verb_with_no_membudget_anywhere_is_refused_and_says_where_it_looked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W5074: no admission tool is not a pass; the refusal names the lookup and the one way out."""
    _nowhere(tmp_path, monkeypatch)
    with pytest.raises(bazel_admit.UnadmittedError) as refused:
        bazel_admit.plan(REAL, ["test", "//t"], BUILD_MB, {}, _supports)
    text = str(refused.value)
    Having(text).contains(f"{bazel_admit.MEMBUDGET} not found")
    Having(text).contains(bazel_admit.MEMBUDGET_ENV)
    Having(text).contains(bazel_admit.REAL_ROOT_ENV)
    Having(text).contains("build //fence:.venv")
    Having(text).contains(f"(exit {bazel_admit.EXIT_UNADMITTED})")


def test_the_pinned_membudget_named_by_the_gate_beats_a_checkouts_build(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W5074, host ruling: the gate's cwd finds the PINNED tool, and says nothing about a copy."""
    _nowhere(tmp_path, monkeypatch)
    pinned = _pinned(tmp_path)
    _built_in_a_checkout(tmp_path / "real")
    real = str(tmp_path / "real")
    env = {bazel_admit.MEMBUDGET_ENV: str(pinned), bazel_admit.REAL_ROOT_ENV: real}
    argv, _gated, note = bazel_admit.plan(REAL, ["test", "//t"], BUILD_MB, env, _supports)
    That(argv[0]).equals(str(pinned))
    That(note).is_same(None)


def test_the_membudget_beside_the_interpreter_is_the_pinned_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A program run from the pinned install finds its sibling there and not in a checkout."""
    _nowhere(tmp_path, monkeypatch)
    pinned = _pinned(tmp_path)
    monkeypatch.setattr("sys.executable", str(pinned.parent / "python"))
    _built_in_a_checkout(tmp_path / "real")
    env = {bazel_admit.REAL_ROOT_ENV: str(tmp_path / "real")}
    argv, _gated, note = bazel_admit.plan(REAL, ["test", "//t"], BUILD_MB, env, _supports)
    That(argv[0]).equals(str(pinned))
    That(note).is_same(None)


def test_a_checkouts_build_is_a_named_fallback_and_never_silent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W5074: the real checkout's tool is used only after the pinned ones, and the note says so."""
    _nowhere(tmp_path, monkeypatch)
    tool = _built_in_a_checkout(tmp_path / "real")
    env = {bazel_admit.REAL_ROOT_ENV: str(tmp_path / "real")}
    argv, gated, note = bazel_admit.plan(REAL, ["test", "//t"], BUILD_MB, env, _supports)
    That(argv).equals([str(tool), "hold", str(BUILD_MB), "bazel", "--", REAL, "test", "//t"])
    That(gated[bazel_admit.ZRAM_MAX_ENV]).equals(str(host_facts.REFUSE_FRACTION))
    Having(present(note)).contains(f"using {tool}")
    Having(present(note)).contains("not the pinned install's")
    with pytest.raises(bazel_admit.UnadmittedError):
        bazel_admit.plan(REAL, ["test", "//t"], BUILD_MB, {}, _supports)


def test_the_directorys_own_membudget_is_tried_before_the_real_checkouts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Among fallbacks the directory the command runs in answers first."""
    here = _nowhere(tmp_path, monkeypatch)
    own = _built_in_a_checkout(here)
    _built_in_a_checkout(tmp_path / "real")
    env = {bazel_admit.REAL_ROOT_ENV: str(tmp_path / "real")}
    argv, _gated, _note = bazel_admit.plan(REAL, ["test", "//t"], BUILD_MB, env, _supports)
    That(argv[0]).equals(str(own))


def test_a_membudget_beside_an_interpreter_outside_the_pinned_install_is_a_named_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W5074 host condition: a checkout venv's own sibling is no pinned tool and is not exported."""
    _nowhere(tmp_path, monkeypatch)
    venv = tmp_path / "checkout" / ".venv" / "bin"
    tool = venv / bazel_admit.MEMBUDGET
    tool.parent.mkdir(parents=True)
    tool.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setattr("sys.executable", str(venv / "python"))
    argv, _gated, note = bazel_admit.plan(REAL, ["test", "//t"], BUILD_MB, {}, _supports)
    That(argv[0]).equals(str(tool))
    Having(present(note)).contains("not the pinned install's")
    That(bazel_admit.gate_env()).equals({})
    That(bazel_admit.locate_budget({})).equals(bazel_admit.FallbackTool(tool))


def test_the_by_sha_install_is_pinned_as_the_live_one_is(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The lander runs from `by-sha/<sha>/nemik/bin`, and that is the pinned install too."""
    _nowhere(tmp_path, monkeypatch)
    tool = tmp_path / "luthen-tools" / "by-sha" / "abc" / "nemik" / "bin" / bazel_admit.MEMBUDGET
    tool.parent.mkdir(parents=True)
    tool.write_text("#!/bin/sh\n", encoding="utf-8")
    monkeypatch.setattr("sys.executable", str(tool.parent / "python"))
    That(bazel_admit.locate_budget({})).equals(bazel_admit.PinnedTool(tool))
    That(bazel_admit.gate_env()).equals({bazel_admit.MEMBUDGET_ENV: str(tool)})


def test_the_gate_env_names_the_membudget_beside_the_interpreter_and_nothing_else(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W5074: the lander exports the pinned tool, and exports nothing when it has none."""
    _nowhere(tmp_path, monkeypatch)
    That(bazel_admit.gate_env()).equals({})
    pinned = _pinned(tmp_path)
    monkeypatch.setattr("sys.executable", str(pinned.parent / "python"))
    That(bazel_admit.gate_env()).equals({bazel_admit.MEMBUDGET_ENV: str(pinned)})


def test_a_membudget_without_the_zram_gate_is_treated_as_absent_and_said(tmp_path: Path) -> None:
    """An older one ignores the ceiling and runs ungated, silently, so it is not relied on."""
    tool = _budget(tmp_path)
    env = {bazel_admit.MEMBUDGET_ENV: str(tool)}
    for probe in (_too_old, _other, _empty):
        argv, gated, note = bazel_admit.plan(REAL, ["test"], BUILD_MB, env, probe)
        That(argv).equals([REAL, "test"])
        Having(gated).lacks(bazel_admit.ZRAM_MAX_ENV)
        note = present(note)
        Having(note).contains("too old")
        Having(note).contains(str(tool))


def test_the_capability_probe_names_what_came_of_it_by_cause(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exit 0 gives the text, the usage exit means not understood, and each failure names itself."""
    good = _script(tmp_path / "good", "echo zram-gate")
    usage = _script(tmp_path / "usage", "echo usage; exit 2")
    crash = _script(tmp_path / "crash", "exit 3")
    That(bazel_admit.run_probe([str(good)])).equals(bazel_admit.Capable("zram-gate\n"))
    That(bazel_admit.run_probe([str(usage)])).equals(
        bazel_admit.NotUnderstood(bazel_admit.EXIT_USAGE)
    )
    That(bazel_admit.run_probe([str(crash)])).equals(bazel_admit.Failed("exited 3"))
    That(bazel_admit.run_probe([str(tmp_path / "absent")])).equals(bazel_admit.Failed("exited 127"))

    def outlast(argv: Sequence[str], timeout: float) -> object:
        raise runproc.TimeoutExpired(list(argv), timeout)

    monkeypatch.setattr(runproc, "run", outlast)
    That(bazel_admit.run_probe([str(good)])).equals(
        bazel_admit.Failed(f"gave no answer within {bazel_admit.PROBE_TIMEOUT_S} s")
    )


def test_a_probe_that_failed_refuses_the_heavy_command_and_names_the_cause(tmp_path: Path) -> None:
    """W3037: a found membudget that cannot answer is not 'too old'; the gate stays shut."""
    tool = _budget(tmp_path)
    env = {bazel_admit.MEMBUDGET_ENV: str(tool)}
    with pytest.raises(bazel_admit.UnadmittedError) as caught:
        bazel_admit.plan(REAL, ["test"], BUILD_MB, env, _crashed)
    text = str(caught.value)
    Having(text).contains("exited 1")
    Having(text).lacks("too old")
    Having(text).lacks(bypass_census.OPT_OUT_ENV)


def test_the_refusal_names_the_binary_the_probe_that_failed_and_the_fix(tmp_path: Path) -> None:
    """With no way past, the text says which binary, which probe, why, and how to clear it."""
    tool = _budget(tmp_path)
    env = {bazel_admit.MEMBUDGET_ENV: str(tool)}
    with pytest.raises(bazel_admit.UnadmittedError) as caught:
        bazel_admit.plan(REAL, ["test"], BUILD_MB, env, _crashed)
    text = str(caught.value)
    Having(text).contains(f"{tool} capabilities exited 1")
    Having(text).contains(f"run `{tool} capabilities` by hand until it exits 0")
    Having(text).contains(f"lists {bazel_admit.CAPABILITY}")
    Having(text).contains(f"${bazel_admit.MEMBUDGET_ENV}")
    Having(text).contains(f"nothing was started (exit {bazel_admit.EXIT_UNADMITTED})")


BAZEL_EXIT_CODES = frozenset({0, 1, 2, 3, 4, 8, 9, 32, 33, 34, 35, 36, 37, 38})
"""Bazel's documented exit codes; a caller may branch on any of them, so a refusal avoids them."""


def test_the_refusal_code_is_one_bazel_never_returns() -> None:
    """Exit 4 is bazel's "built, no tests found": a refusal there would read as that to a gate."""
    Having(BAZEL_EXIT_CODES).lacks(bazel_admit.EXIT_UNADMITTED)
    That(bazel_admit.EXIT_UNADMITTED).equals(EX_TEMPFAIL)


def test_admit_refuses_without_starting_bazel_when_the_probe_failed_and_no_variable_runs_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The refusal exits 75 and executes nothing, and there is no opt-out that runs it anyway."""
    monkeypatch.chdir(tmp_path)
    tool = _budget(tmp_path)
    run, err = _Exec(), io.StringIO()
    env = {bazel_admit.MEMBUDGET_ENV: str(tool)}
    code = bazel_admit.admit([REAL, "build", "//..."], env, run, err, _crashed)
    That(code).equals(bazel_admit.EXIT_UNADMITTED)
    That(run.runs).equals([])
    Having(err.getvalue()).contains("exited 1")
    Having(err.getvalue()).lacks("too old")
    again, quiet = _Exec(), io.StringIO()
    skip = {**env, bypass_census.OPT_OUT_ENV: "0"}
    code = bazel_admit.admit([REAL, "build", "//..."], skip, again, quiet, _crashed)
    That(code).equals(bazel_admit.EXIT_UNADMITTED)
    That(again.runs).equals([])


def test_a_light_verb_is_executed_as_given() -> None:
    """`bazel info` goes straight through, with the environment it came with."""
    run, err = _Exec(), io.StringIO()
    code = bazel_admit.admit([REAL, "info", "workspace"], {"X": "1"}, run, err)
    That(code).equals(0)
    That(run.runs).equals([([REAL, "info", "workspace"], {"X": "1"})])
    holds(not err.getvalue())


def test_a_heavy_verb_runs_under_the_hold_and_its_exit_code_is_returned(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`test` is executed as membudget's hold with the gated environment; its status comes back."""
    monkeypatch.chdir(tmp_path)
    tool = _budget(tmp_path)
    run, err = _Exec(code=BAZEL_FAILED), io.StringIO()
    env = {bazel_admit.MEMBUDGET_ENV: str(tool), bazel_admit.TRACE_ENV: "1"}
    code = bazel_admit.admit([REAL, "test", "//..."], env, run, err, _supports)
    That(code).equals(BAZEL_FAILED)
    argv, gated = run.runs[0]
    That(argv).equals([str(tool), "hold", str(BUILD_MB), "bazel", "--", REAL, "test", "//..."])
    That(gated[bazel_admit.ZRAM_MAX_ENV]).equals(str(host_facts.REFUSE_FRACTION))
    Having(err.getvalue()).contains("admitting `test`")


def test_the_old_opt_out_no_longer_changes_the_verdict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """BAZEL_ADMIT=0 was an opt-out (W4602): a heavy verb is now admitted exactly as without it."""
    monkeypatch.chdir(tmp_path)
    tool = _budget(tmp_path)
    plain, plain_err = _Exec(), io.StringIO()
    env = {bazel_admit.MEMBUDGET_ENV: str(tool)}
    bazel_admit.admit([REAL, "build", "//..."], env, plain, plain_err, _supports)
    off, off_err = _Exec(), io.StringIO()
    skip = {**env, bypass_census.OPT_OUT_ENV: "0"}
    code = bazel_admit.admit([REAL, "build", "//..."], skip, off, off_err, _supports)
    That(code).equals(0)
    That(off.runs[0][0]).equals(plain.runs[0][0])
    That(off.runs[0][0][1]).equals("hold")
    Having(off_err.getvalue()).lacks("without admission")


def test_a_heavy_verb_without_a_membudget_is_refused_and_nothing_is_started(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W5074: the missing guard is said with the unadmitted code; the bootstrap build runs."""
    _nowhere(tmp_path, monkeypatch)
    run, err = _Exec(), io.StringIO()
    code = bazel_admit.admit([REAL, "build"], {}, run, err, _supports)
    That(code).equals(bazel_admit.EXIT_UNADMITTED)
    That(run.runs).equals([])
    Having(err.getvalue()).contains("not found")
    again, quiet = _Exec(), io.StringIO()
    boot = [REAL, "build", "//fence:.venv"]
    That(bazel_admit.admit(boot, {}, again, quiet, _supports)).equals(0)
    That(again.runs[0][0]).equals(boot)
    Having(quiet.getvalue()).contains("bootstrap (no mikemol-membudget")


def test_install_writes_an_executable_wrapper_that_fails_open(tmp_path: Path) -> None:
    """tools/bazel runs the admit tool from the repo venv or mtools' build, else bazel untouched."""
    wrapper = bazel_admit.install(tmp_path)
    That(wrapper).equals(tmp_path / "tools" / "bazel")
    needed(wrapper.stat().st_mode & stat.S_IXUSR)
    text = wrapper.read_text(encoding="utf-8")
    needed(text.startswith("#!/bin/sh"))
    Having(text).contains(".venv/bin/mikemol-bazel-admit")
    Having(text).contains("bazel-bin/hooks/.venv/bin/mikemol-bazel-admit")
    Having(text).contains('exec "$admit" -- "$BAZEL_REAL" "$@"')
    Having(text).contains('PYTHONPATH="$here/hooks/src"')
    Having(text).contains("-m mikemol.hooks.bazel_admit")
    needed(text.rstrip().endswith('exec "$BAZEL_REAL" "$@"'))


def test_main_installs_a_wrapper_and_refuses_a_bad_command_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`--install DIR` prints the wrapper's path; anything else is a usage error, exit 2."""
    That(bazel_admit.main(["--install", str(tmp_path)])).equals(0)
    That(capsys.readouterr().out.strip()).equals(str(tmp_path / "tools" / "bazel"))
    That(bazel_admit.main([])).equals(bazel_admit.EXIT_USAGE)
    Having(capsys.readouterr().err).contains("usage: mikemol-bazel-admit")


PORT = 1985
RC = "build --remote_cache=grpc://svc.example:1985\nbuild --bes_backend=grpc://svc.example:1985\n"


def _workspace(tmp_path: Path, text: str = RC) -> Path:
    """Make a workspace whose `.bazelrc` is `text`, with a subdirectory to run from.

    Returns:
        the subdirectory.

    """
    (tmp_path / ".bazelrc").write_text(text, encoding="utf-8")
    inner = tmp_path / "pkg"
    inner.mkdir()
    return inner


def _down(_host: str, _port: int) -> bool:
    return False


def _up(_host: str, _port: int) -> bool:
    return True


def _never_asked(_host: str, _port: int) -> bool:
    msg = "the endpoint must not be probed"
    raise AssertionError(msg)


def test_the_endpoint_is_read_from_the_nearest_bazelrc_and_absent_when_none_names_one(
    tmp_path: Path,
) -> None:
    """W2124: nothing is written into this module; a workspace with no BES line has no endpoint."""
    inner = _workspace(tmp_path)
    That(bazel_admit.service_address(inner)).equals(("svc.example", PORT))
    bare = tmp_path / "other"
    bare.mkdir()
    (bare / ".bazelrc").write_text("build --jobs=2\n", encoding="utf-8")
    That(bazel_admit.service_address(bare)).is_same(None)


def test_a_refused_endpoint_turns_the_cache_and_the_upload_off_right_after_the_verb(
    tmp_path: Path,
) -> None:
    """The flags go after the verb, so a later caller flag wins; the note names the endpoint."""
    inner = _workspace(tmp_path)
    args, note = bazel_admit.degrade(
        ["test", "//hooks:t", "--jobs=2"], inner, bazel_admit.READ_8, _down
    )
    That(args).equals(["test", *bazel_admit.OFF_FLAGS, "//hooks:t", "--jobs=2"])
    note = present(note)
    Having(note).contains(f"svc.example:{PORT} refuses connections")


def test_the_off_flags_go_after_the_verb_when_a_startup_value_repeats_its_name(
    tmp_path: Path,
) -> None:
    """W3039: an option's value equal to the verb's name must not move the insertion point."""
    inner = _workspace(tmp_path)
    args, note = bazel_admit.degrade(
        ["--output_base", "test", "test", "//t"], inner, bazel_admit.READ_8, _down
    )
    That(args).equals(["--output_base", "test", "test", *bazel_admit.OFF_FLAGS, "//t"])
    present(note)


def test_an_endpoint_that_accepts_changes_nothing(tmp_path: Path) -> None:
    """The control: with the service up the cache and the stream stay on, no flag is added."""
    inner = _workspace(tmp_path)
    That(bazel_admit.degrade(["test", "//hooks:t"], inner, bazel_admit.READ_8, _up)).equals(
        (["test", "//hooks:t"], None)
    )


def test_a_light_verb_or_a_workspace_without_an_endpoint_is_never_probed(tmp_path: Path) -> None:
    """`info` does not use the services, and no named endpoint means nothing to probe."""
    inner = _workspace(tmp_path)
    That(bazel_admit.degrade(["info"], inner, bazel_admit.READ_8, _never_asked)).equals(
        (["info"], None)
    )
    plain = tmp_path / "plain"
    plain.mkdir()
    (plain / ".bazelrc").write_text("build --jobs=2\n", encoding="utf-8")
    That(bazel_admit.degrade(["build"], plain, bazel_admit.READ_8, _never_asked)).equals(
        (["build"], None)
    )


def test_can_connect_is_true_for_an_accepted_connection_and_false_for_a_socket_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The probe answers from the connection attempt alone: accepted is True, any OSError False."""
    asked: list[tuple[tuple[str, int], float]] = []

    def accept(address: tuple[str, int], timeout: float) -> io.StringIO:
        asked.append((address, timeout))
        return io.StringIO()

    def refuse(_address: tuple[str, int], timeout: float) -> io.StringIO:
        raise ConnectionRefusedError(timeout)

    monkeypatch.setattr("socket.create_connection", accept)
    holds(bazel_admit.can_connect("svc.example", PORT) is True)
    That(asked).equals([(("svc.example", PORT), bazel_admit.CONNECT_TIMEOUT_S)])
    monkeypatch.setattr("socket.create_connection", refuse)
    holds(bazel_admit.can_connect("svc.example", PORT) is False)


NOT_RUNNABLE = 127


def test_main_execs_the_real_bazel_and_answers_127_when_it_cannot_be_started(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Through `main`, a light verb is handed to execve unchanged; a failed exec is said."""
    seen: list[tuple[str, list[str]]] = []
    dispositions: list[int] = []

    def record(program: str, argv: list[str], _env: dict[str, str]) -> None:
        seen.append((program, argv))

    def keep(number: int, _handler: int) -> None:
        dispositions.append(number)

    monkeypatch.setattr("signal.signal", keep)
    monkeypatch.setattr("os.execve", record)
    bazel_admit.main(["--", REAL, "info"])
    That(dispositions).equals([int(number) for number in bazel_admit.RESET_SIGNALS])
    That(seen).equals([(REAL, [REAL, "info"])])

    def refuse(_program: str, _argv: list[str], _env: dict[str, str]) -> None:
        raise OSError

    monkeypatch.setattr("os.execve", refuse)
    That(bazel_admit.main(["--", REAL, "info"])).equals(NOT_RUNNABLE)
    Having(capsys.readouterr().err).contains(f"cannot run {REAL}")


def test_the_wrapper_finds_the_tool_in_the_real_checkouts_venv_and_not_without_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W2145: a gate snapshot has no venv; the wrapper reaches the installed tool by REAL_ROOT."""
    repo, real = tmp_path / "repo", tmp_path / "real"
    wrapper = bazel_admit.install(repo)
    tool = real / ".venv" / "bin" / "mikemol-bazel-admit"
    tool.parent.mkdir(parents=True)
    tool.write_text('#!/bin/sh\necho "admit $*"\n', encoding="utf-8")
    tool.chmod(stat.S_IRWXU)
    monkeypatch.setenv("BAZEL_REAL", "/real/bazel")
    monkeypatch.setenv("MIKEMOL_REAL_ROOT", str(real))
    That(bazel_admit.run_probe(["/bin/sh", str(wrapper), "test", "//t"])).equals(
        bazel_admit.Capable("admit -- /real/bazel test //t\n")
    )
    monkeypatch.delenv("MIKEMOL_REAL_ROOT")
    instance(bazel_admit.run_probe(["/bin/sh", str(wrapper), "test", "//t"]), bazel_admit.Failed)


def test_the_client_is_handed_default_signals_and_the_callers_own_locale(tmp_path: Path) -> None:
    """W3420: python's ignored SIGPIPE and SIGXFSZ and its coerced LC_CTYPE do not reach bazel."""
    ignored, locale = _through_admit(tmp_path, {})
    That(ignored & SIGNAL_MASK).equals(0)
    That(locale).equals("LC_CTYPE=unset")
    _, kept = _through_admit(tmp_path, {"LC_CTYPE": "C"})
    That(kept).equals("LC_CTYPE=C")


def test_reset_signals_gives_each_of_the_two_signals_its_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """W3420: SIGPIPE and SIGXFSZ go back to SIG_DFL, and no other signal is touched."""
    seen: list[tuple[int, int]] = []

    def record(number: int, handler: int) -> None:
        seen.append((number, handler))

    monkeypatch.setattr("signal.signal", record)
    bazel_admit.reset_signals()
    default = int(signal.SIG_DFL)
    That(seen).equals([(int(signal.SIGPIPE), default), (int(signal.SIGXFSZ), default)])


def test_caller_environ_takes_the_locale_from_the_block_python_was_given() -> None:
    """W3420: the coerced LC_CTYPE goes, the caller's own stays, the first in a block wins."""
    coerced = {"LC_CTYPE": "C.UTF-8", "PATH": "/p"}
    That(bazel_admit.caller_environ(coerced, b"PATH=/p\0")).equals({"PATH": "/p"})
    named = b"LC_CTYPEX=1\0LC_CTYPE=C\0PATH=/p\0LC_CTYPE=x\0"
    That(bazel_admit.caller_environ(coerced, named)).equals({"PATH": "/p", "LC_CTYPE": "C"})
    That(bazel_admit.caller_environ({"PATH": "/p"}, b"PATH=/p\0")).equals({"PATH": "/p"})


def test_read_caller_environ_reads_the_block_and_keeps_pythons_when_it_is_unreadable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W3420: a readable block decides LC_CTYPE; an unreadable one changes nothing."""
    block = tmp_path / "environ"
    block.write_bytes(b"LC_CTYPE=en_US.UTF-8\0")
    monkeypatch.setenv("LC_CTYPE", "C.UTF-8")
    That(bazel_admit.read_caller_environ(block)).equals({**os.environ, "LC_CTYPE": "en_US.UTF-8"})
    That(bazel_admit.read_caller_environ(tmp_path / "absent")).equals(dict(os.environ))


def test_the_wrapper_names_the_missing_tool_and_still_runs_bazel_when_it_finds_none(
    tmp_path: Path,
) -> None:
    """W3418: a tree with no admit tool and no source runs bazel, and says it ran it ungated."""
    repo = tmp_path / "repo"
    wrapper = bazel_admit.install(repo)
    real = tmp_path / "real-bazel"
    real.write_text('#!/bin/sh\necho "real bazel $*"\n', encoding="utf-8")
    real.chmod(stat.S_IRWXU)
    env = {"BAZEL_REAL": str(real), "PATH": "/usr/bin:/bin"}
    done = runproc.run(["/bin/sh", str(wrapper), "build", "//t"], env=env)
    That(done.returncode).equals(0)
    That(done.stdout).equals("real bazel build //t\n")
    Having(done.stderr).contains("bazel-admit: no mikemol-bazel-admit found")
    Having(done.stderr).contains(str(repo / ".venv" / "bin" / "mikemol-bazel-admit"))
    Having(done.stderr).contains("without admission")


def test_admit_runs_a_heavy_verb_with_the_services_off_when_the_endpoint_refuses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """End to end: the executed command carries the off-flags and stderr says why."""
    inner = _workspace(tmp_path)
    monkeypatch.chdir(inner)
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    monkeypatch.setattr(bazel_admit, "can_connect", _down)
    run, err = _Exec(), io.StringIO()
    tool = _budget(tmp_path)
    env = {bazel_admit.MEMBUDGET_ENV: str(tool)}
    That(bazel_admit.admit([REAL, "test", "//t"], env, run, err, _supports)).equals(0)
    held = [str(tool), "hold", str(BUILD_MB), "bazel", "--", REAL, "test"]
    That(run.runs[0][0]).equals([*held, *bazel_admit.OFF_FLAGS, "//t"])
    Having(err.getvalue()).contains("refuses connections")
    monkeypatch.setattr(bazel_admit, "can_connect", _up)
    again, quiet = _Exec(), io.StringIO()
    That(bazel_admit.admit([REAL, "test", "//t"], env, again, quiet, _supports)).equals(0)
    That(again.runs[0][0]).equals(
        [str(tool), "hold", str(BUILD_MB), "bazel", "--", REAL, "test", "//t"]
    )
    Having(quiet.getvalue()).lacks("refuses connections")
