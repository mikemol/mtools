# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Removal takes a gone or clean worktree by exact path, and git may refuse (W1811).

⚑ EVERY OTHER CLASS IS THE NEGATIVE CONTROL: a dirty, unmerged, new or held worktree must still be
listed with its directory intact after a `--remove` run, or the removal would be a sweep.
"""

import contextlib
import ctypes
import errno
import functools
import itertools
import os
import platform
import select
import shutil
import signal
import sys
import threading
import time
import traceback
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import NoReturn, Protocol, cast

import pytest
from mikemol.expect import Having, That, holds, needed, present

from mikemol.hooks import worktreereap as reap
from mikemol.hooks.commit_kata import run_git_in
from mikemol.hooks.runproc import Result

# ⚑ THE DEVICE RUNS IN ITS OWN PROCESS, NEVER IN THE TEST RUNNER'S (W5117): the device sets
# PR_SET_CHILD_SUBREAPER to find what its git leaves behind, and that flag adopts the orphans of
# EVERY descendant of the process holding it. The runner has other descendants (a detached
# `mikemol-otlp` a hooks module started, whatever an earlier test's thread spawned), and while
# the flag was on the runner their orphans were adopted, swept and reported as the device's: two
# zombie children named by W5096's report. A forked child holds the flag instead, so only what
# that child starts can be adopted there, and the runner never sets it. The body of a test runs
# unchanged in the child (observers, seams, capsys, raises); its outcome comes back on a pipe.
_OWN_PROCESS = True
_OK = "ok"
_SKIPPED = "skipped"
_FAILED = "failed"
# ⚑ THE THREADS A FORK MAY FIND ALIVE, EACH WITH ITS PROOF (W5117, host review): fork() copies only
# the forking thread, so a lock another thread held at that instant stays locked for ever in the
# child, which then sleeps in futex_wait: no CPU is spent, so no CPU bound ends it, and the runner
# would block reading its pipe. `_strangers` names every thread but the forking one that is not
# listed here, and `run` fails naming it instead of forking.
#   w5117-starter (this module's witness): blocked in `os.read` on a fifo and holding no lock of
#   its own. CPython's threading module re-creates its locks and forgets the other threads in the
#   child (`threading._after_fork`, registered with `os.register_at_fork(after_in_child=...)`,
#   threading.py line 1601 of the pinned 3.13.13), and logging re-initialises its handler locks the
#   same way (`logging._register_at_fork_reinit_lock`). The child body takes none of the starter's.
# MEASURED, the whole hooks suite: at each of the 22 forks the only Python thread was the runner's
# MainThread (and the starter, in the witness), and the only native thread beside it was the
# faulthandler watchdog that `faulthandler_timeout` starts for each test, which the child never
# calls. An OpenTelemetry batch processor thread was not seen in this suite; if one appears the
# guard names it, and it needs its entry and its proof before it is allowed.
_SAFE_THREADS = frozenset({"w5117-starter"})


def _strangers() -> list[str]:
    """Name every thread but this one that no proof above covers.

    Returns:
        the sorted names, empty when a fork finds no thread whose lock it could inherit held.

    """
    here = threading.current_thread()
    return sorted(
        thread.name
        for thread in threading.enumerate()
        if thread is not here and thread.name not in _SAFE_THREADS
    )


def _leave(writer: int, body: Callable[[], None]) -> NoReturn:
    """Run a test's body in the forked child, send its outcome to the runner and end the child."""
    kind, text = _FAILED, ""
    try:
        body()
        kind = _OK
    except pytest.skip.Exception as caught:
        kind, text = _SKIPPED, str(caught)
    finally:
        # ⚑ THE CHILD NEVER RETURNS INTO PYTEST: whatever the body raised is read here and the
        # child ends in this block, so no failure, and no interrupt, runs the runner's loop twice.
        if kind == _FAILED:
            text = traceback.format_exc()
        with os.fdopen(writer, "w", encoding="utf-8") as stream:
            stream.write(f"{kind}\n{text}")
        sys.stderr.flush()
        os._exit(0)


def _own_process[**Params](test: Callable[Params, None]) -> Callable[Params, None]:
    """Make a test run its body in a forked child that alone can be the subreaper.

    Returns:
        the test, run in the child when `_OWN_PROCESS` holds and in the runner when it does not.

    """

    @functools.wraps(test)
    def run(*args: Params.args, **kwargs: Params.kwargs) -> None:
        if not _OWN_PROCESS:
            test(*args, **kwargs)
            return
        strangers = _strangers()
        if strangers:
            pytest.fail(
                f"the runner has live threads no proof in _SAFE_THREADS covers: {strangers}; "
                "a fork now could leave a lock of theirs held for ever in the child"
            )
        reader, writer = os.pipe()
        child = os.fork()
        if child == 0:
            os.close(reader)
            _leave(writer, functools.partial(test, *args, **kwargs))
        os.close(writer)
        with os.fdopen(reader, encoding="utf-8") as stream:
            kind, _, text = stream.read().partition("\n")
        status = os.waitpid(child, 0)[1]
        if kind == _SKIPPED:
            pytest.skip(text)
        if kind != _OK:
            pytest.fail(text or f"the device's process left no report, wait status {status}")

    return run


# maintenance.auto and gc.auto are off so no detached git process holds objects/maintenance.lock
# while _copied() copies the template's .git (W2724: the daemon unlinks the lock mid-copytree).
_IDENTITY = ["-c", "user.name=t", "-c", "user.email=t@example.invalid"]
_IDENT = [*_IDENTITY, "-c", "maintenance.auto=false", "-c", "gc.auto=0"]
_REMOVED = 2  # the gone and the clean worktree
_ARGV_CALLS = 2  # the argv test's own count: one init and one commit (R408, not _REMOVED's value)
_PATH = "/usr/bin:/bin"
_HERMETIC_NAMES = frozenset(
    {
        "GIT_ATTR_NOSYSTEM",
        "GIT_CONFIG_GLOBAL",
        "GIT_CONFIG_SYSTEM",
        "GIT_CONFIG_NOSYSTEM",
        "GIT_TEMPLATE_DIR",
        "GIT_CEILING_DIRECTORIES",
        "HOME",
        "XDG_CONFIG_HOME",
    }
)


def _hermetic(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # ⚑ THE ENVIRONMENT IS CONSTRUCTED, NOT FILTERED (github-82's R433 and R481, after R399, R408,
    # R418): every recipe that stripped a deny-list of names (GIT_CONFIG_COUNT, then
    # GIT_CONFIG_PARAMETERS, then a GIT_ prefix) was beaten by the next name it had not listed:
    # SHELLOPTS=noexec makes /bin/sh run the barrier hook as a no-op, GIT_TEMPLATE_DIR copies a
    # config that turns the daemon off, GIT_CONFIG redirects the barrier's writes outside tmp_path,
    # GIT_DIR redirects init and commit into another repository, GIT_TEST_MAINT_AUTO_DETACH makes
    # the device deadlock. No list closes the class, so what git and the hook shell inherit is
    # exactly the names above, each pointed under tmp_path or at /dev/null, and a PATH of the
    # system directories only: git is the one in /usr/bin, never a wrapper earlier on the caller's
    # PATH (a logging wrapper wrote 33 lines outside tmp_path under R481 and every test stayed
    # green). The runner's quiet_git config and a `--test_env` in .bazelrc ride names not kept.
    # ⚑ THE CEILING BOUNDS EVERY CASE FROM ABOVE (R493): git does not look in a ceiling directory
    # or above it, so it sits at the PARENT of the directory the case lives under, which is pytest's
    # base temporary directory for every caller here. At `tmp_path/env`, a sibling of each
    # repository, it bounded nothing, and a basetemp inside a repository let discovery find it.
    # ⚑ ONE NAME IS PYTEST'S, NOT OURS: PYTEST_CURRENT_TEST is set by pytest before each phase and
    # reaches git and its hooks. Git reads no PYTEST_ name (git's own binary names none), and the
    # fixtures cannot remove it for the call phase, which pytest re-sets after they run.
    # ⚑ MEASURED ONLY FOR bash AS /bin/sh AND git 2.55.0: whether dash, the other /bin/sh, runs the
    # barrier hook the same way is unmeasured and stays residue; the hook is `#!/bin/sh`.
    for name in list(os.environ):
        monkeypatch.delenv(name)
    home = tmp_path / "home"
    template_dir = tmp_path / "git-template"
    home.mkdir(parents=True, exist_ok=True)
    template_dir.mkdir(parents=True, exist_ok=True)
    pinned = {
        "GIT_ATTR_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_SYSTEM": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_TEMPLATE_DIR": str(template_dir),
        "GIT_CEILING_DIRECTORIES": str(tmp_path.parent),
        "HOME": str(home),
        "XDG_CONFIG_HOME": str(home / ".config"),
    }
    That(frozenset(pinned)).equals(_HERMETIC_NAMES)
    for name, value in {"PATH": _PATH, **pinned}.items():
        monkeypatch.setenv(name, value)


@pytest.fixture()
def _environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Run a test under the constructed environment (R481).

    ⚑ EVERY GIT-RUNNING TEST, NOT ONLY THE FORCED ONES: the module's `pytestmark` applies it to all
    of them. The argv test never called `_hermetic`, and a `GIT_DIR` in the caller's environment
    alone turned it red and made `git init` write outside tmp_path.
    """
    _hermetic(tmp_path, monkeypatch)


pytestmark = pytest.mark.usefixtures("_environment")


def _git(root: Path, *argv: str) -> str:
    done = run_git_in([*_IDENT, "-C", str(root), *argv], {}, None)
    That(done.returncode).equals(0, done.stderr)
    return done.stdout.strip()


_ALL = ("clean", "dirty", "ahead", "gone")


@pytest.fixture(scope="module")
def template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Build one repository with one commit, once per module, for every case to copy (W2355).

    Init, add and commit are three git processes a case no longer starts. It holds no worktree,
    so its .git carries no absolute path that a copy would leave pointing at the template. It is
    built under the same constructed environment as the cases (R481).

    Args:
        tmp_path_factory: pytest's factory for a directory that outlives one case.

    Returns:
        The repository's root.

    """
    root = tmp_path_factory.mktemp("template")
    with pytest.MonkeyPatch.context() as patch:
        _hermetic(tmp_path_factory.mktemp("templateenv"), patch)
        _git(root, "init", "-b", "main")
        (root / "f.txt").write_text("one\n", encoding="utf-8")
        _git(root, "add", "f.txt")
        _git(root, "commit", "-m", "one")
    return root


class _Ignore(Protocol):
    def __call__(self, directory: str, names: list[str], /) -> set[str]:
        """Name the entries of a listed directory that a copy leaves out."""


def _copied(source: Path, tmp_path: Path, ignore: _Ignore | None = None) -> Path:
    # `ignore` is `shutil.copytree`'s own callback, which runs after a directory is listed and
    # before its entries are copied: the forced interleaving below uses that gap (W2724, R399).
    root = tmp_path / "repo"
    shutil.copytree(source, root, ignore=ignore)
    return root


def _prepared(source: Path, tmp_path: Path, names: tuple[str, ...] = _ALL) -> tuple[Path, Path]:
    # the named worktrees (default: clean, dirty, ahead and gone), seen once so the next run
    # classifies them. A case that needs only one class asks for only that one: every worktree is
    # a handful of git processes, and the suite's cost is those processes (W2355).
    root = _copied(source, tmp_path)
    wts = tmp_path / "wts"
    for name in names:
        _git(root, "worktree", "add", "-b", f"scratch/{name}", str(wts / name))
    if "dirty" in names:
        (wts / "dirty" / "f.txt").write_text("changed\n", encoding="utf-8")
    if "ahead" in names:
        (wts / "ahead" / "g.txt").write_text("two\n", encoding="utf-8")
        _git(wts / "ahead", "add", "g.txt")
        _git(wts / "ahead", "commit", "-m", "ahead")
    if "gone" in names:
        for child in sorted((wts / "gone").rglob("*"), reverse=True):
            if child.is_file():
                child.unlink()
            elif child.is_dir():
                child.rmdir()
        (wts / "gone").rmdir()
    reap.report(root)
    return root, wts


def _listed(root: Path) -> list[str]:
    text = _git(root, "worktree", "list", "--porcelain")
    return [line.split(" ", 1)[1] for line in text.splitlines() if line.startswith("worktree ")]


def test_a_gone_and_a_clean_worktree_are_removed_and_every_other_class_stays(
    template: Path, tmp_path: Path
) -> None:
    """Two removed by exact path; the dirty and the ahead worktree keep their record and files."""
    root, wts = _prepared(template, tmp_path)
    lines = reap.report(root, removing=True)
    removed = [line.split("\t")[2] for line in lines if line.endswith("\tremoved")]
    That(sorted(removed)).equals(["scratch/clean", "scratch/gone"])
    listed = _listed(root)
    Having(listed).lacks(str(wts / "clean"))
    Having(listed).lacks(str(wts / "gone"))
    Having(listed).contains(str(wts / "dirty"))
    Having(listed).contains(str(wts / "ahead"))
    That((wts / "dirty" / "f.txt").read_text(encoding="utf-8")).equals("changed\n")
    holds(not (wts / "clean").exists())


def test_the_branches_are_left_alone(template: Path, tmp_path: Path) -> None:
    """The card is the worktree: the removed ones' branches are still there."""
    root, _ = _prepared(template, tmp_path)
    reap.report(root, removing=True)
    branches = _git(root, "branch", "--format=%(refname:short)").splitlines()
    Having(branches).contains("scratch/clean")
    Having(branches).contains("scratch/gone")


def test_a_first_run_removes_nothing_because_every_worktree_is_new(
    template: Path, tmp_path: Path
) -> None:
    """Removal needs the second read: nothing is removed the first time a worktree is seen."""
    root = _copied(template, tmp_path)
    _git(root, "worktree", "add", "-b", "scratch/a", str(tmp_path / "wts" / "a"))
    lines = reap.report(root, removing=True)
    needed(lines[0].startswith(reap.NEW))
    holds(not lines[0].endswith("removed"))
    needed((tmp_path / "wts" / "a").is_dir())


def test_a_held_clean_worktree_is_kept(
    template: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A process inside the directory holds it: the class is held and nothing is removed."""
    root, wts = _prepared(template, tmp_path, ("clean",))
    monkeypatch.chdir(wts / "clean")
    lines = reap.report(root, removing=True)
    held = next(line for line in lines if "scratch/clean" in line)
    needed(held.startswith(reap.HELD))
    needed((wts / "clean").is_dir())


def test_git_refuses_a_worktree_that_turned_dirty_after_the_classification(
    template: Path, tmp_path: Path
) -> None:
    """Without --force git is the last gate: a file written since keeps the worktree."""
    root, wts = _prepared(template, tmp_path, ("clean",))
    (wts / "clean" / "late.txt").write_text("written after the read\n", encoding="utf-8")
    wt = reap.Worktree(str(wts / "clean"), "scratch/clean", prunable=False)
    holds(not reap.remove(root, wt, reap.CLEAN))
    needed((wts / "clean" / "late.txt").is_file())
    Having(_listed(root)).contains(str(wts / "clean"))


def test_only_gone_and_clean_are_ever_removable_and_a_held_one_is_not(
    template: Path, tmp_path: Path
) -> None:
    """The classes the function refuses are refused before git is asked."""
    root, wts = _prepared(template, tmp_path, ("clean",))
    wt = reap.Worktree(str(wts / "clean"), "scratch/clean", prunable=False)
    for kind in (reap.DIRTY, reap.UNMERGED, reap.NEW, reap.HELD):
        holds(not reap.remove(root, wt, kind))
    needed((wts / "clean").is_dir())


def test_a_process_that_entered_the_directory_since_the_classification_keeps_it(
    template: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Held is read again just before removal, so a late entrant is a reason to leave it."""
    root, wts = _prepared(template, tmp_path, ("clean",))
    wt = reap.Worktree(str(wts / "clean"), "scratch/clean", prunable=False)
    monkeypatch.chdir(wts / "clean")
    holds(not reap.remove(root, wt, reap.CLEAN))
    needed((wts / "clean").is_dir())


def test_the_command_takes_remove_in_any_position(
    template: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`--remove REPO` removes the same two and says so on their lines."""
    root, _ = _prepared(template, tmp_path)
    That(reap.main(["--remove", str(root)])).equals(reap.EXIT_OK)
    out = capsys.readouterr().out.splitlines()
    That(len([line for line in out if line.endswith("\tremoved")])).equals(_REMOVED)


class _Git(Protocol):
    def __call__(self, root: Path, *argv: str) -> str:
        """Run one git command in a repository and answer its stdout."""


def _plain(root: Path, *argv: str) -> str:
    # git with identity alone: the flags the fixture carried before W2724, which the controls use.
    done = run_git_in([*_IDENTITY, "-C", str(root), *argv], {}, None)
    That(done.returncode).equals(0, done.stderr)
    return done.stdout.strip()


def test_every_test_of_this_module_starts_in_the_constructed_environment(tmp_path: Path) -> None:
    """W2724 (R481): with no call of its own, a test sees the pinned PATH and the pinned names.

    ⚑ THE MARK IS WHAT MAKES THE ARGV TEST HERMETIC TOO: a test that never called `_hermetic` ran
    git under the caller's whole environment. Removing the module's `pytestmark` fails this at once.
    """
    # pytest itself sets PYTEST_CURRENT_TEST for the test that is running: the one name it adds.
    That(set(os.environ) - {"PYTEST_CURRENT_TEST"}).equals({"PATH", *_HERMETIC_NAMES})
    That(os.environ["PATH"]).equals(_PATH)
    That(os.environ["GIT_CEILING_DIRECTORIES"]).equals(str(tmp_path.parent))


def test_every_test_of_this_module_names_the_environment_fixture_and_the_template_was_built_in_it(
    request: pytest.FixtureRequest, template: Path
) -> None:
    """W2724 (R493 whole-module and fixture witness): no test and no fixture escapes the pins.

    ⚑ THE RUN'S OWN COLLECTION IS READ, NOT THIS TEST'S ENVIRONMENT: each collected test of this
    file carries the `usefixtures` mark naming `_environment`, so one that lost the module's mark
    is named here. The module-scoped `template` cannot see the per-test mark, so its own proof is
    what an empty `GIT_TEMPLATE_DIR` leaves: git init copies no `hooks/` directory (a default
    template carries sample hooks), which the pinned environment alone explains.
    """
    here = Path(__file__)
    items = [item for item in request.session.items if item.path == here]
    items = needed(items)
    unmarked = [
        item.name
        for item in items
        if not any(
            "_environment" in cast("tuple[str, ...]", mark.args)
            for mark in item.iter_markers("usefixtures")
        )
    ]
    That(unmarked).equals([])
    holds(not (template / ".git" / "hooks").exists())


_NOT_A_REPOSITORY = 128
_GIT_MAJOR = 2  # the major version every claim of this module was measured on (2.55.0)


def test_the_git_these_tests_ran_on_is_the_major_version_they_were_measured_on(
    record_property: Callable[[str, object], None],
) -> None:
    """W2724 (R493 V5, R515 finding 2(2)): a VERSION WITNESS that records WHICH git, in full.

    ⚑ EVERY CLAIM HERE WAS MEASURED ON git 2.55.0: that a commit spawns `maintenance`, that either
    switch alone stops it, which hooks run for auto maintenance and in what order. The fleet leaves
    the version unpinned (operator, W1450), so a different major version is not a silent pass: the
    version is read at the run and the test fails when the major changes, naming what it found.
    The report records the FULL `git --version` line and the REAL PATH of the git the pinned PATH
    resolves (a link or a wrapper shows up there), as properties of the run, and the test asserts
    the real path is a file git's own `--version` answered from, never a wrapper script.
    """
    done = run_git_in(["--version"], {}, None)
    words = done.stdout.split()
    That(words[:2]).equals(["git", "version"], done.stdout)
    That(int(words[2].split(".")[0])).equals(_GIT_MAJOR, done.stdout)
    found = shutil.which("git", path=_PATH)
    found = present(found, f"no git on the pinned PATH {_PATH}")
    real = Path(found).resolve()
    record_property("git_version", done.stdout.strip())
    record_property("git_realpath", str(real))
    That(real.read_bytes()[:4]).equals(b"\x7fELF", f"{real} is not a compiled git (a wrapper?)")


def test_the_ceiling_hides_every_repository_at_or_above_it_and_none_below(tmp_path: Path) -> None:
    """W2724 (R493): the ceiling is not looked into, so it sits ABOVE the cases, not beside them.

    ⚑ THE SEMANTICS THE MODULE PINS, MEASURED ON THE REAL GIT: a repository at `outer` and a plain
    directory `outer/mid/deep`. With the ceiling at `mid`, discovery from `deep` never reaches
    `outer`, so git finds no repository (128); with it at `beside`, a sibling, it still finds
    `outer`, which is what a ceiling next to the repositories did. The module's pinned ceiling is
    the parent of the case's directory, so a repository above pytest's base directory is out of
    reach as well.
    """
    outer = tmp_path / "outer"
    deep = outer / "mid" / "deep"
    deep.mkdir(parents=True)
    _git(outer, "init", "-q", "-b", "main")
    (tmp_path / "beside").mkdir()
    argv = ["-C", str(deep), "rev-parse", "--git-dir"]
    bounded = run_git_in(argv, {"GIT_CEILING_DIRECTORIES": str(outer / "mid")}, None)
    beside = run_git_in(argv, {"GIT_CEILING_DIRECTORIES": str(tmp_path / "beside")}, None)
    That(int(bounded.returncode)).equals(_NOT_A_REPOSITORY)
    That(int(beside.returncode)).equals(0)


def test_the_environment_the_controls_run_under_is_built_from_an_allowlist(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W2724 (R433): after `_hermetic` the environment is the pinned PATH plus the names it sets.

    ⚑ A DENY-LIST WAS BEATEN THREE TIMES: the plants are names each earlier recipe let through,
    SHELLOPTS (which turns the barrier hook into a no-op), a sentinel no list could have named, and
    the git variables that redirect a repository, a template, a config, an exec path or a detach,
    and a PATH with a wrapper first. Each is planted before the call and none may be there after
    it; PATH is the pinned system one.
    """
    plants = {
        "SHELLOPTS": "noexec",
        "MIKEMOL_W2724_SENTINEL": "planted",
        "GIT_DIR": str(tmp_path / "elsewhere"),
        "GIT_CONFIG": str(tmp_path / "elsewhere.cfg"),
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_PARAMETERS": "'gc.auto=1'",
        "GIT_EXEC_PATH": str(tmp_path / "exec"),
        "GIT_TEST_MAINT_AUTO_DETACH": "0",
        "BASH_ENV": str(tmp_path / "elsewhere.sh"),
        "PATH": f"{tmp_path}/wrapper:{_PATH}",
    }
    for name, value in plants.items():
        monkeypatch.setenv(name, value)
    _hermetic(tmp_path / "again", monkeypatch)
    That(set(os.environ)).equals({"PATH", *_HERMETIC_NAMES})
    That(os.environ["PATH"]).equals(_PATH)
    holds(not (set(plants) - {"PATH"}) & set(os.environ))


class _Hermetic(Protocol):
    def __call__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, /) -> None:
        """Construct the environment a case runs under."""


def _config_built_under(caller: Mapping[str, str], tmp_path: Path, hermetic: _Hermetic) -> bytes:
    """Build a repository under a caller's environment and read its `.git/config`.

    Returns:
        the file's bytes; b"" when `git init` left no repository where it was asked to.

    """
    with pytest.MonkeyPatch.context() as patch:
        for name, value in caller.items():
            patch.setenv(name, value)
        hermetic(tmp_path / "env", patch)
        root = tmp_path / "repo"
        root.mkdir()
        # the exit status is not asserted: a leaked GIT_DIR makes `init` refuse, which is a
        # repository that is not where it was asked for, and the empty answer below says that.
        run_git_in([*_IDENT, "-C", str(root), "init", "-b", "main"], {}, None)
        config = root / ".git" / "config"
        return config.read_bytes() if config.is_file() else b""


def _leaking(*names: str) -> _Hermetic:
    """Plant a hermetic that lets the named caller variables through (the deny-list's mistake).

    Returns:
        a constructor that keeps the named variables the caller had set.

    """

    def hermetic(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, /) -> None:
        kept = {name: os.environ[name] for name in names if name in os.environ}
        _hermetic(tmp_path, monkeypatch)
        for name, value in kept.items():
            monkeypatch.setenv(name, value)

    return hermetic


def _hostile(tmp_path: Path) -> dict[str, str]:
    return {
        "GIT_DIR": str(tmp_path / "elsewhere" / ".git"),
        "GIT_CONFIG_PARAMETERS": "'core.filemode=false' 'core.bare=true'",
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": "core.logallrefupdates",
        "GIT_CONFIG_VALUE_0": "false",
    }


def test_a_repository_built_under_a_hostile_caller_has_the_config_of_one_built_under_none(
    tmp_path: Path,
) -> None:
    """W3251 (R7 finding 2, P2c, P2d): the template's config bytes do not depend on the caller.

    ⚑ THE RESULT, NOT ONLY THE NAMES: `test_the_environment...allowlist` says which names remain;
    this says what the repository git writes contains. A caller with a GIT_DIR, a
    GIT_CONFIG_PARAMETERS and a GIT_CONFIG_COUNT triple builds a `.git/config` byte for byte equal
    to the one built under an empty caller, and that config is not empty.
    """
    clean = _config_built_under({}, tmp_path / "clean", _hermetic)
    hostile = _config_built_under(_hostile(tmp_path), tmp_path / "hostile", _hermetic)
    holds(b"logallrefupdates = true" in clean)
    That(hostile).equals(clean)


@pytest.mark.parametrize(
    "leaked",
    [
        pytest.param(
            ("GIT_CONFIG_COUNT", "GIT_CONFIG_KEY_0", "GIT_CONFIG_VALUE_0"), id="P2c-count"
        ),
        pytest.param(("GIT_DIR",), id="P2d-git-dir"),
    ],
)
def test_a_hermetic_that_lets_a_caller_variable_through_changes_the_config_it_builds(
    tmp_path: Path, leaked: tuple[str, ...]
) -> None:
    """W3251 (R7 finding 2, P2c and P2d): a leak of either kind is KILLED by the byte comparison.

    ⚑ MEASURED ON git 2.55.0: `GIT_CONFIG_PARAMETERS` carrying `core.filemode` and `core.bare` left
    `git init`'s config unchanged, so it cannot be the plant that differs; the GIT_CONFIG_COUNT
    triple (`core.logallrefupdates=false`) drops a line, and a GIT_DIR sends the repository
    elsewhere, so the config is not where it was asked for. Each differs from the clean build.
    """
    clean = _config_built_under({}, tmp_path / "clean", _hermetic)
    leaky = _config_built_under(_hostile(tmp_path), tmp_path / "leaky", _leaking(*leaked))
    That(leaky).not_equals(clean)


def _maintenance_traced(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, git: _Git) -> bool:
    """Init and commit once with `git` and read git's own trace for a `maintenance` child.

    Returns:
        whether the trace of init and commit names a maintenance process.

    """
    trace = tmp_path / "trace.json"
    monkeypatch.setenv("GIT_TRACE2_EVENT", str(trace))
    root = tmp_path / "r"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    git(root, "commit", "-q", "--allow-empty", "-m", "x")
    return '"maintenance"' in trace.read_text(encoding="utf-8")


def test_a_default_commit_spawns_the_background_maintenance_that_holds_the_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W2724, the control: with identity alone git starts `maintenance` after the commit.

    ⚑ THE ACTOR, NAMED. A commit's auto maintenance detaches and holds `objects/maintenance.lock`
    for as long as it runs, so a `copytree` of the template made after the fixture's commit can meet
    that lock vanishing (the card's flake). Read from git's own trace, not from a run that happened
    to fail: this control is what makes the treatment below mean something. It is hermetic (no
    inherited name reaches git but the pinned ones), so it is red only if a future git stops
    spawning maintenance on commit.
    """
    needed(_maintenance_traced(tmp_path, monkeypatch, _plain))


def test_the_fixtures_own_git_calls_spawn_no_background_maintenance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W2724, the treatment: the fixture's own `_git`, run as the fixture runs it, starts none.

    There is then no process that holds or removes the lock while `_copied` copies the template, so
    the race has no second actor. It reads the same trace as the control but runs `_git` itself, so
    what it checks is the argv `_git` builds and not the constant `_IDENT` (R399 C4).
    """
    holds(not _maintenance_traced(tmp_path, monkeypatch, _git))


def test_every_git_call_the_fixture_makes_carries_both_switches(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W2724 (R399 C4): the argv `_git` hands git names `maintenance.auto=false` and `gc.auto=0`.

    ⚑ EITHER SWITCH ALONE STOPS THE DAEMON ON GIT 2.55, SO NO TRACE CAN SHOW THAT BOTH ARE THERE:
    dropping one leaves the trace clean. The argv is read at the call, so a `_git` that passed
    `_IDENTITY`, or only one switch, fails here while `_IDENT` itself stays intact. It runs under
    the module's constructed environment like every other test (R481).
    """
    seen: list[list[str]] = []
    real = run_git_in

    def recording(argv: Sequence[str], extra: Mapping[str, str], cwd: Path | None) -> Result:
        seen.append(list(argv))
        return real(argv, extra, cwd)

    monkeypatch.setattr(sys.modules[__name__], "run_git_in", recording)
    root = tmp_path / "r"
    root.mkdir()
    _git(root, "init", "-q", "-b", "main")
    _git(root, "commit", "-q", "--allow-empty", "-m", "x")
    That(len(seen)).equals(_ARGV_CALLS)
    for argv in seen:
        pairs = list(itertools.pairwise(argv))
        Having(pairs).contains(("-c", "maintenance.auto=false"))
        Having(pairs).contains(("-c", "gc.auto=0"))


_SETUP = [*_IDENTITY, "-c", "maintenance.auto=false"]
_EXECUTABLE = 0o755
# git runs need_to_gc() twice on a commit: once in the foreground, before it daemonizes, and once in
# the detached daemon while it owns objects/maintenance.lock. The hook lets the first call return
# and holds the second at a fifo, so the daemon waits inside its own hook with the lock held. The
# straggler line, present only for the planted double-forker, leaves a process that outlives both.
# ⚑ THE HOOK OPENS THE GATE FOR READING BEFORE IT SIGNALS READY (R515 finding 1(1)): the release is
# then the test closing its write end, and the hook's read returns EOF the moment no process holds
# the gate open for writing, so the release depends on no byte the test wrote.
_HOOK = (
    "#!/bin/sh\n"
    'if [ ! -e "{mark}" ]; then : > "{mark}"; exit 1; fi\n'
    "{extra}"
    'exec 3< "{gate}"\n'
    'echo "$PPID" > "{ready}"\n'
    "read x <&3\n"
    "{after}"
    "exit 1\n"
)
# ⚑ EACH HOOK LINE WAITS FOR THE PROCESS IT PLANTS TO EXIST (W4914): the line is started in the
# background and the hook signals ready at once, so on a busy host the sweep's last scan could come
# before the shell had forked the sleeper (or its child), and the sweep found fewer processes than
# the test counts. The planted shell writes `up` to a fifo AFTER its fork returned, and the hook
# reads it before it signals ready, so ready means the family exists: an event, no clock. The
# fifo is the barrier's own (`{up}`, filled by `_barrier`), opened read-write so no open blocks.
_UP = "{up}"
_STRAGGLER = (
    "(sh -c 'echo up > \"{up}\"; exec sleep 3001 < /dev/null > /dev/null 2>&1' &)"
    " > /dev/null 2>&1\n"
    'read up <> "{up}"\n'
)
_PR_SET_CHILD_SUBREAPER = 36
_SYS_PIDFD_OPEN = 434
_AFTER_COMM = 2
_PARENT = 1
_Prctl = Callable[[int, int, int, int, int], int]
_Syscall = Callable[[int, int, int], int]
_LIBC = ctypes.CDLL(None, use_errno=True)
_PRCTL = cast("_Prctl", _LIBC.prctl)
_SYSCALL = cast("_Syscall", _LIBC.syscall)


def _setup_git(root: Path, *argv: str) -> None:
    done = run_git_in([*_SETUP, "-C", str(root), *argv], {}, None)
    That(done.returncode).equals(0, done.stderr)


def _barrier(root: Path, tmp_path: Path, extra: str, after: str = "") -> tuple[int, int]:
    """Make the next commit's detached maintenance wait inside its own pre-auto-gc hook.

    Two packs and `gc.autoPackLimit=1` make the gc task due, so the daemon runs the hook while it
    holds the lock; the hook exits 1, so gc itself does nothing and the daemon's only remaining act
    is to unlink the lock and exit. No clock: every wait is a fifo or an event. The hooks directory
    is made here because the pinned empty template creates none (R433).

    ⚑ THE GATE FIFO IS HELD OPEN BOTH WAYS BY THE TEST FROM THE START: the hook's open of it never
    blocks, and the release is one write that stays in the fifo until the hook reads it, whenever
    that is, so no release can find the hook not yet there (the ENXIO of a non-blocking open).

    Returns:
        the gate fifo's descriptor (read and write) and the ready fifo's non-blocking read end.

    """
    for name in ("p1", "p2"):
        _setup_git(root, "commit", "-q", "--allow-empty", "-m", name)
        _setup_git(root, "repack", "-q", "-d")
    _setup_git(root, "config", "gc.autoPackLimit", "1")
    _setup_git(root, "config", "maintenance.strategy", "gc")
    ready, gate, mark = tmp_path / "ready.fifo", tmp_path / "gate.fifo", tmp_path / "first.mark"
    up = tmp_path / "up.fifo"
    os.mkfifo(ready)
    os.mkfifo(gate)
    os.mkfifo(up)
    hook = root / ".git" / "hooks" / "pre-auto-gc"
    hook.parent.mkdir(exist_ok=True)
    text = _HOOK.format(
        mark=mark, ready=ready, gate=gate, extra=extra.replace(_UP, str(up)), after=after
    )
    hook.write_text(text, encoding="utf-8")
    hook.chmod(_EXECUTABLE)
    return os.open(gate, os.O_RDWR), os.open(ready, os.O_RDONLY | os.O_NONBLOCK)


def _set_subreaper(flag: int) -> None:
    """Make this process the adopter of the orphans its tree leaves, or stop being one.

    ⚑ DESCENT, NOT A WORKING DIRECTORY (R481 V12): a hook that double-forks leaves a process whose
    parent is gone and whose cwd is its own choice. With the subreaper flag such a process is
    adopted by the test, whatever it did to hide, so it is among the test's children. That is a
    superset of what the device started: a child the test already had is there too (the sweep
    tells the two apart, W3503). `PR_SET_CHILD_SUBREAPER` is Linux's own for this and needs no
    interpreter support.

    ⚑ A REFUSAL FAILS THE TEST, NAMING THE FLAG AND THE ERRNO: a refused call leaves the test no
    subreaper, so a run that went on would look for the device's orphans among children that never
    arrive and read their absence as a clean sweep.
    """
    refused = _PRCTL(_PR_SET_CHILD_SUBREAPER, flag, 0, 0, 0) != 0
    code = ctypes.get_errno()
    holds(
        not refused,
        (
            f"prctl(PR_SET_CHILD_SUBREAPER, {flag}) was refused: errno {code} "
            f"{errno.errorcode.get(code, '?')} ({os.strerror(code)}), so this test is no subreaper"
        ),
    )


def test_a_refused_subreaper_call_fails_the_test_naming_the_errno(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """W4677 (W2724 slice 5): a refusal is a failure that names the errno, not a silent no-op.

    ⚑ THE REFUSAL IS FORCED, NOT WAITED FOR: the kernel does not refuse this call for a valid flag,
    so the prctl is replaced by one that sets EPERM and answers -1, and the failure is read.
    """

    def refusing(*_: int) -> int:
        ctypes.set_errno(errno.EPERM)
        return -1

    monkeypatch.setattr(sys.modules[__name__], "_PRCTL", refusing)
    with pytest.raises(AssertionError) as seen:
        _set_subreaper(1)
    text = str(seen.value)
    Having(text).contains("PR_SET_CHILD_SUBREAPER")
    Having(text).contains(f"errno {errno.EPERM} EPERM")
    Having(text).contains(os.strerror(errno.EPERM))


def _children() -> list[int]:
    # every process whose parent is this one, a zombie included, and NEVER reaping one: a zombie
    # child of the test may be a bystander's, whose owner still has to wait for it (R510).
    # With the subreaper flag set, every descendant of the device that outlived its parent is here.
    return _family().get(os.getpid(), [])


def _family() -> dict[int, list[int]]:
    # the children of every process, from one scan of the stat files (`_children`, `_below`).
    found: dict[int, list[int]] = {}
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            text = (entry / "stat").read_text(encoding="utf-8")
        except OSError:
            continue
        fields = text[text.rindex(")") + _AFTER_COMM :].split()
        found.setdefault(int(fields[_PARENT]), []).append(int(entry.name))
    return found


def _below(pid: int) -> list[int]:
    # every process below one process, by descent from one scan of the stat files (W5096, O3).
    family = _family()
    found: list[int] = []
    pending = [pid]
    while pending:
        for child in family.get(pending.pop(), []):
            found.append(child)
            pending.append(child)
    return found


def _described(pid: int) -> str:
    # what /proc says of one process, read BEFORE it is killed (W5096): its command, state, parent
    # and command line, so a sweep that finds a child names it. A file that cannot be read is named,
    # not skipped, because a process that is gone by now is itself a reading.
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
        raw = Path(f"/proc/{pid}/cmdline").read_bytes()
    except OSError as caught:
        return f"{pid}: unreadable ({caught.strerror})"
    comm = stat[stat.index("(") + 1 : stat.rindex(")")]
    fields = stat[stat.rindex(")") + _AFTER_COMM :].split()
    argv = raw.replace(b"\0", b" ").decode("utf-8", "replace").strip()
    return f"{pid} comm={comm} state={fields[0]} ppid={fields[_PARENT]} argv={argv!r}"


def _report(named: list[str]) -> None:
    # ⚑ THE SWEEP NAMES WHAT IT ENDED (W5096): `left` is pids, and a failure that prints a pid says
    # nothing; pytest shows this stderr for a failing test, so the next one is attributed.
    if named:
        sys.stderr.write("W5096 the sweep ended these children of the test:\n")
        sys.stderr.write("".join(f"  {line}\n" for line in named))


def _parent_of(pid: int) -> int:
    # the parent of a live process, read from its stat file.
    text = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
    return int(text[text.rindex(")") + _AFTER_COMM :].split()[_PARENT])


_WRITE_MODES = {os.O_WRONLY, os.O_RDWR}


def _flags_of(info: str) -> int:
    # the open flags of a /proc/<pid>/fdinfo/<fd> text, which prints them in octal.
    line = next(ln for ln in info.splitlines() if ln.startswith("flags:"))
    return int(line.split()[1], 8)


def _writers(gate: Path) -> list[tuple[int, int]]:
    """List every descriptor on the host that has the gate fifo's inode open for writing.

    ⚑ THE STATE THE HOOK'S EOF DEPENDS ON, READ FROM THE KERNEL (R515 finding 1(1), the witness of
    its gate_probe.py, a candidate there run on probe shapes and here run inside the module): a read
    end sees EOF exactly when no descriptor of any process is open on the fifo for writing. Not
    `os.fstat` on the test's own number, which raises EBADF after a close even while a duplicate
    keeps a write end open (case C), and not FIONREAD, which reads 0 after a correct release.
    A process of another user is unreadable and skipped: the device's processes are the test's own.

    Returns:
        (pid, fd) of each writer; empty when the hook will read EOF.

    """
    wanted = gate.stat()
    found: list[tuple[int, int]] = []
    for proc in Path("/proc").iterdir():
        if not proc.name.isdigit():
            continue
        try:
            descriptors = list((proc / "fd").iterdir())
        except OSError:
            continue
        for fd in descriptors:
            try:
                seen = fd.stat()
                info = (proc / "fdinfo" / fd.name).read_text(encoding="utf-8")
            except OSError:
                continue
            if (seen.st_dev, seen.st_ino) != (wanted.st_dev, wanted.st_ino):
                continue
            if _flags_of(info) & os.O_ACCMODE in _WRITE_MODES:
                found.append((int(proc.name), int(fd.name)))
    return found


def _daemons(root: Path) -> list[int]:
    # the pids of git's detached maintenance daemon for this repository: a process whose command
    # line names `maintenance` and whose working directory is the repository.
    found: list[int] = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            argv = (entry / "cmdline").read_bytes().split(b"\0")
            cwd = (entry / "cwd").readlink()
        except OSError:
            continue
        if b"maintenance" in argv and cwd == root:
            found.append(int(entry.name))
    return found


def _alive_in(root: Path) -> list[int]:
    # every process whose working directory is the repository: what a failed forced copy must not
    # leave, read by a second route than the device's own so the device cannot vouch for itself.
    found: list[int] = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            cwd = (entry / "cwd").readlink()
        except OSError:
            continue
        if cwd == root:
            found.append(int(entry.name))
    return found


def _running(pid: int) -> bool:
    # a process is running while its working directory is readable: a zombie's is not.
    try:
        Path(f"/proc/{pid}/cwd").readlink()
    except OSError:
        return False
    return True


def _no_seam(_arm: str) -> None:
    """Do nothing: the seam as it is outside the WAIT arm's tests."""


# ⚑ THE SEAM (W3251 R1): the device calls it with "hold" immediately before its `poll` and with
# "release" immediately before its `waitpid`, so an observer started there starts at the wait's own
# edge and not before the scans that precede it.
_SEAM: Callable[[str], None] = _no_seam


def _held(root: Path, ready_fd: int) -> bool:
    # wait until the daemon is inside the hook with the lock held; False when no daemon started or
    # it ended without reaching the hook. ⚑ AN EVENT WAIT, NO SPIN AND NO TIMER (R481 V20): the
    # daemon is a child of the test (the subreaper flag), so a pidfd of it is readable when it
    # exits, and the wait is one blocking `poll` on that and on the hook's signal.
    # `os.pidfd_open` does not exist in bazel's interpreter at any version, so the syscall is
    # called directly.
    daemons = _daemons(root)
    if not daemons:
        return False
    fd = _SYSCALL(_SYS_PIDFD_OPEN, daemons[0], 0)
    if fd < 0:
        return False
    try:
        poller = select.poll()
        poller.register(ready_fd, select.POLLIN)
        poller.register(fd, select.POLLIN)
        _SEAM("hold")
        signalled = {fileno for fileno, _event in poller.poll()}
    finally:
        os.close(fd)
    return ready_fd in signalled


def _signalled(ready_fd: int, pid: int) -> bool:
    # wait until the daemon has opened the gate and signalled, or has exited (its pidfd, when the
    # kernel gives one): ONE BLOCKING `poll`, as `_held`'s, with no seam.
    fd = _SYSCALL(_SYS_PIDFD_OPEN, pid, 0)
    poller = select.poll()
    poller.register(ready_fd, select.POLLIN)
    if fd >= 0:
        poller.register(fd, select.POLLIN)
    try:
        signalled = {fileno for fileno, _event in poller.poll()}
    finally:
        if fd >= 0:
            os.close(fd)
    return ready_fd in signalled


class _Device:
    """The held daemon of one forced copy, and the one way every process it started is ended.

    ⚑ NO PROCESS THE DEVICE STARTED OUTLIVES IT (R433, R481): `close` runs in a `finally`, releases
    the hook whether or not the test got far enough to need it, waits for the daemon by its exit
    (an event, `waitpid` on a child), and then ends every child born AFTER the bystander snapshot:
    killed and reaped, to a fixpoint. A hook that double-forks is found by descent, not by where
    it stands.

    ⚑ THE RELEASE IS THE GATE'S STATE, NOT THE DEVICE'S RECORD OF A WRITE (R515 finding 1(1), after
    R493 2(d) and R510): the hook holds the gate open for reading and the release is CLOSING the
    test's write end, so its read returns EOF when no descriptor on the host is open on the gate
    for writing. Before any wait the device asserts exactly that, from /proc (`_writers`). A device
    that never releases (A-M6), one that records a release it did not make (A-M6b), and one that
    leaks a duplicate of the write end (the neighbour of the fstat witness) each fail that
    assertion and are KILLED, never left to block in `waitpid`.
    """

    def __init__(self, root: Path, tmp_path: Path, extra: str, after: str = "") -> None:
        _set_subreaper(1)
        self.root = root
        self.gate_path = tmp_path / "gate.fifo"
        self.gate, self.ready = _barrier(root, tmp_path, extra, after)
        # ⚑ THE DEVICE'S OWN CHILDREN ARE THE ONES BORN AFTER THIS LINE (R493 V10, P5): a child the
        # test already had is a bystander and is never ended by `close`. THE LINE FOLLOWS THE SETUP
        # (W5096, O1): the setup git calls of `_barrier` run with the subreaper flag on, and what
        # they leave running is adopted by the test before they return, so taking the snapshot
        # before them made the sweep end, and `left` report, a process the device never started.
        # The first process the device starts is the commit's daemon, which is born after this.
        self.bystanders = frozenset(_children())
        self.pending = False
        self.opened = False  # the hook has been seen to open the gate (the hold returned True)

    def hold(self) -> bool:
        """Wait until the daemon holds the lock inside its hook.

        Returns:
            whether a daemon was started and reached the hook.

        """
        self.pending = _held(self.root, self.ready)
        self.opened = self.pending
        return self.pending

    def _let_go(self) -> None:
        # ⚑ THE RELEASE IS ASSERTED FROM THE GATE'S STATE BEFORE ANY WAIT (R515 finding 1(1)): the
        # test's write end is closed, and then no descriptor on the host may be open on the gate
        # for writing, or the hook would not read EOF and `waitpid` would block for ever. A release
        # that was never made, one only recorded, and one leaked through a duplicate all fail here.
        # The daemon must also be ours: a daemon that is not a child would make `waitpid` raise.
        daemons = _daemons(self.root)
        _SEAM("let-go")
        # ⚑ THE GATE STAYS OPEN UNTIL THE HOOK HAS OPENED IT (W3251 R5): a daemon that was never
        # held (the hold left early, or the test failed before it) may not yet have run `exec 3<
        # gate`, and that open blocks for ever once the test's end is closed and no writer is left.
        # The daemon signals after the open, so this waits for that one event (or its exit).
        if daemons and not self.opened and self.gate >= 0:
            _signalled(self.ready, daemons[0])
        if self.gate >= 0:
            os.close(self.gate)
            self.gate = -1
        holders = _writers(self.gate_path)
        holds(not holders, f"the gate still has writers {holders}: the hook would not see EOF")
        _SEAM("closed")
        for pid in daemons:
            # ⚑ A DAEMON THAT HAS ALREADY EXITED AND BEEN REAPED IS RELEASED, NOT FAILED (bazel
            # gate, W3251): the gate's close is what lets it exit, and its stat file was gone
            # before this read it. Who reaped it there (a host that ignores SIGCHLD is a reading,
            # not shown) is not established. A daemon still there must be the test's own child.
            try:
                parent = _parent_of(pid)
            except FileNotFoundError:
                continue
            That(parent).equals(os.getpid(), f"daemon {pid} is not a child of the test")
            _SEAM("release")
            with contextlib.suppress(ChildProcessError):
                os.waitpid(pid, 0)

    def release(self) -> None:
        """Let the hook go and wait for the daemon to unlink the lock and exit."""
        if self.pending:
            self.pending = False
            self._let_go()

    def close(self) -> list[int]:
        """Free the hook, wait out the daemon, end every straggler and close both fifos.

        Returns:
            the pids that were still children of the test after the daemon had exited, which this
            has killed and reaped (none, when the device is clean).

        """
        self._let_go()
        left: list[int] = []
        named: list[str] = []
        # ⚑ A FIXPOINT, SCOPED TO THE DEVICE (R493 V10, V11, P4c, P5): ending a straggler hands its
        # own children to the test (the subreaper flag), so one pass misses them; the sweep scans
        # again until a pass finds no child the test did not already have before the device began.
        while True:
            fresh = [pid for pid in _children() if pid not in self.bystanders and pid not in left]
            if not fresh:
                break
            for pid in fresh:
                named.append(_described(pid))
                with contextlib.suppress(ProcessLookupError):
                    os.kill(pid, signal.SIGKILL)
                with contextlib.suppress(ChildProcessError):
                    os.waitpid(pid, 0)
                left.append(pid)
        os.close(self.ready)
        _set_subreaper(0)
        _report(named)
        return left


_FAMILY = (
    "(sh -c 'sleep 3002 < /dev/null > /dev/null 2>&1 & echo up > \"{up}\"; exec sleep 3001' &)"
    " > /dev/null 2>&1\n"
    'read up <> "{up}"\n'
)


def _forced_copy(
    tmp_path: Path,
    git: _Git,
    *,
    release_first: bool,
    hook_line: str = "",
    after_line: str = "",
) -> tuple[bool, str, list[int]]:
    """Copy the template with git's daemon holding its lock, the lock listed and then removed.

    ⚑ THE FAILING INTERLEAVING, FORCED THROUGH THE FIXTURE'S OWN CALLS (github-82's R399, A2 and
    A5): `git` runs the fixture's init, add and commit, the module's own `_copied` copies, and its
    `ignore` callback, which runs after a directory is listed and before its entries are copied,
    releases the daemon when it sees `maintenance.lock` listed, so the daemon unlinks the lock
    between the listing and the copy. `release_first` releases it before the copy instead, which is
    the control that the device alone breaks nothing. `hook_line` is a line of the hook's own
    shell (`_STRAGGLER`: a double-forked sleeper that outlives the daemon, the plant for the
    descent check; `_FAMILY`: a sleeper that has a child of its own). `after_line` is a line the
    hook runs after its gate read (W3251: the WAIT arm holds the daemon there).

    Returns:
        whether a daemon was started and held, the copy's error text ("" when it succeeded), and
        the pids of any process the device left alive (none unless the device is broken).

    """
    root = tmp_path / "template"
    root.mkdir()
    git(root, "init", "-b", "main")
    device = _Device(root, tmp_path, hook_line, after_line)
    held = False
    error = ""
    try:
        (root / "f.txt").write_text("one\n", encoding="utf-8")
        git(root, "add", "f.txt")
        git(root, "commit", "-m", "one")
        held = device.hold()

        def ignore(_directory: str, names: list[str], /) -> set[str]:
            if "maintenance.lock" in names:
                device.release()
            return set()

        if release_first:
            device.release()
        (tmp_path / "case").mkdir()
        try:
            _copied(root, tmp_path / "case", ignore)
        except shutil.Error as caught:
            error = str(caught)
    finally:
        left = device.close()
    return held, error, left


@_own_process
def test_a_template_copied_while_its_lock_is_listed_then_removed_fails_with_identity_alone(
    tmp_path: Path,
) -> None:
    """W2724, the cause WITNESSED: with identity alone the copy raises on the vanished lock.

    The daemon is held while it owns `objects/maintenance.lock`, `copytree` lists the lock, the
    daemon is released and unlinks it, and the copy then raises ENOENT on `maintenance.lock`: the
    symptom of b91 and b95, reproduced with no clock. Red here means the premise moved (a git that
    no longer starts the daemon), and the next two tests are meaningless then. No process the
    device started is alive when it returns.
    """
    started, error, left = _forced_copy(tmp_path, _plain, release_first=False)
    holds(not left)
    needed(started, "git started no maintenance daemon: the premise of this witness moved")
    Having(error).contains("maintenance.lock")
    Having(error).contains("No such file")


@_own_process
def test_the_same_device_breaks_nothing_when_the_daemon_is_released_before_the_copy(
    tmp_path: Path,
) -> None:
    """W2724, the device's own control: release the daemon first and the copy succeeds."""
    started, error, left = _forced_copy(tmp_path, _plain, release_first=True)
    holds(not left)
    needed(started)
    holds(not error)


@_own_process
def test_the_fixtures_flags_leave_no_lock_to_vanish_in_the_same_device(tmp_path: Path) -> None:
    """W2724, the treatment: with the fixture's own `_git` no daemon starts and the copy succeeds.

    The same barrier is installed and the same order is forced, but there is no daemon to hold and
    no lock to list, so the copy has no second actor. This is the witness the trace tests only
    point at: it is red with the old flags and green with these.
    """
    started, error, left = _forced_copy(tmp_path, _git, release_first=False)
    holds(not left)
    holds(not started)
    holds(not error)


@_own_process
def test_the_sweep_names_the_straggler_it_ends_on_stderr(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """W5096: a child the sweep ends is named with its command, state and parent before it dies.

    ⚑ THE PLANT IS THE STRAGGLER OF `_STRAGGLER`, A DOUBLE-FORKED `sleep 3001`: the sweep must end
    it (`left` has its pid, as in the test below) and must also say what it was, because a
    failure that prints a pid cannot be attributed (W5096, four failures of `holds(not left)`).
    """
    started, _error, left = _forced_copy(tmp_path, _plain, release_first=True, hook_line=_STRAGGLER)
    needed(started)
    That(len(left)).equals(1)
    seen = capsys.readouterr().err
    Having(seen).contains(f"{left[0]} comm=sleep")
    Having(seen).contains("'sleep 3001'")


@_own_process
def test_what_git_starts_below_the_daemon_is_gone_when_the_daemon_is_reaped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W5096 (O3): the chain under the daemon exits before the daemon does, so no wait is owed.

    ⚑ THE ASSUMPTION, OBSERVED (NO CLOCK): at the release seam the daemon is held inside its hook,
    so the processes below it are the chain git started (the gc and the hook's shell). They are
    listed there, and only then is the hook freed, through a fifo this test writes. After the
    daemon is reaped none of them may be running: each parent waits for its child, so nothing of
    the chain is adopted by the test. The control is that the chain was seen at all. A process that
    is planted to outlive the daemon is a straggler, which the sweep ends and reports by design,
    and no event says it will exit by itself, so the sweep does not wait for it.

    ⚑ GREEN ON THE OLD CODE, BY DESIGN: this is a PIN, not a red-on-old witness. The order it
    observes is enforced by git's own parent waits, not by this module, so no edit here could have
    made it red before. It goes red only if a git version lets a child of the chain outlive its
    parent, and then the sweep's stderr names that process.
    """
    fifo = tmp_path / "chain.fifo"
    os.mkfifo(fifo)
    freed = os.open(fifo, os.O_RDWR)
    below: list[int] = []

    def seam(arm: str) -> None:
        if arm == "release":
            below.extend(_below(_daemons(tmp_path / "template")[0]))
            os.write(freed, b"\n")

    monkeypatch.setattr(sys.modules[__name__], "_SEAM", seam)
    try:
        started, _error, left = _forced_copy(
            tmp_path, _plain, release_first=True, after_line=f'read z < "{fifo}"\n'
        )
    finally:
        os.close(freed)
    needed(started)
    needed(below, "the chain under the daemon was not seen while the hook held it")
    holds(not [pid for pid in below if _running(pid)])
    That(left).equals([])


@_own_process
def test_a_process_a_setup_git_call_orphans_is_a_bystander_and_is_not_swept(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W5096 (O1): what the device's own setup git leaves running is not the device's to sweep.

    ⚑ THE FORCED INTERLEAVING, NO CLOCK: the first setup git call runs an alias whose subshell
    double-forks a `sleep 3001` and exits before git returns, so the sleeper is the test's child
    (the subreaper flag is on) by the time `_barrier` goes on. The snapshot was taken BEFORE that
    call, so the sweep ended the sleeper and `left` was not empty: the failure of `holds(not left)`
    that no pid explained. With the snapshot after the setup the sleeper is a bystander. The test
    ends it itself, because a bystander is never ended by `close`.
    """
    pidfile = tmp_path / "setup.pid"
    real = _setup_git
    leak = f"alias.leak=!(sleep 3001 </dev/null >/dev/null 2>&1 & echo $! > {pidfile})"

    def leaking(root: Path, *argv: str) -> None:
        real(root, *argv)
        if not pidfile.exists():
            real(root, "-c", leak, "leak")

    monkeypatch.setattr(sys.modules[__name__], "_setup_git", leaking)
    started, _error, left = _forced_copy(tmp_path, _plain, release_first=True)
    planted = int(pidfile.read_text(encoding="utf-8"))
    try:
        needed(started)
        That(left).equals([])
    finally:
        with contextlib.suppress(ProcessLookupError):
            os.kill(planted, signal.SIGKILL)
        with contextlib.suppress(ChildProcessError):
            os.waitpid(planted, 0)


@_own_process
def test_a_process_the_hook_double_forks_is_found_by_descent_and_ended(tmp_path: Path) -> None:
    """W2724 (R481 V12): a straggler that outlives the hook and the daemon is reported and killed.

    The hook starts `sleep 3001` in a subshell that exits, so the sleeper's parent is gone and its
    working directory is the repository's; the scan by working directory of r4 passed 7 of 7 with
    two of them left running. Here the sleeper is a child of the test by the subreaper flag, so it
    is in `left` and is dead and reaped by the time the device returns.
    """
    started, error, left = _forced_copy(tmp_path, _plain, release_first=True, hook_line=_STRAGGLER)
    needed(started)
    holds(not error)
    That(len(left)).equals(1)
    holds(not _running(left[0]))


_FAMILY_SIZE = 2  # the sleeper and the child it started


@_own_process
def test_a_straggler_with_a_child_of_its_own_is_ended_with_it_by_a_second_sweep(
    tmp_path: Path,
) -> None:
    """W2724 (R493 P4c, V10): ending the straggler hands its child to the test, ended too.

    The hook leaves a sleeper that has a child of its own. While the sleeper lives, its child is a
    grandchild of the test; killing the sleeper reparents it (the subreaper flag), so a single
    pass over the test's children misses it and `sleep 3002` outlived pytest. The sweep scans
    again until a pass finds nothing new, so both are in `left` and neither is running.
    """
    started, error, left = _forced_copy(tmp_path, _plain, release_first=True, hook_line=_FAMILY)
    needed(started)
    holds(not error)
    That(len(left)).equals(_FAMILY_SIZE)
    holds(not [pid for pid in left if _running(pid)])


@_own_process
def test_a_child_the_test_already_had_is_not_the_devices_and_is_left_alone(tmp_path: Path) -> None:
    """W2724 (R493 P5, V10): the sweep ends what the device started and nothing else.

    A process the test spawned BEFORE the device is a bystander: the sweep took every child of the
    test and killed it, so a fixture's own helper would have died with the straggler. Here the
    bystander is alive, and not in `left`, after a forced copy that ends a real straggler.
    """
    bystander = os.posix_spawn("/usr/bin/sleep", ["sleep", "3003"], dict(os.environ))
    try:
        started, error, left = _forced_copy(
            tmp_path, _plain, release_first=True, hook_line=_STRAGGLER
        )
        needed(started)
        holds(not error)
        That(len(left)).equals(1)
        Having(left).lacks(bystander)
        needed(_running(bystander))
    finally:
        os.kill(bystander, signal.SIGKILL)
        os.waitpid(bystander, 0)


@_own_process
def test_an_exited_child_the_test_already_had_is_still_its_owners_to_reap(tmp_path: Path) -> None:
    """W3503 (R510 C-bystanders, probe Z): the sweep neither kills nor reaps a zombie bystander.

    The bystander is a child of the test that has EXITED and has not been waited for, so it is a
    zombie and `_children()` lists it. The sweep must leave it: a wait on it is its owner's, and a
    sweep that reaps every zombie it sees makes that wait raise `ChildProcessError`. The exit is
    awaited with `WNOWAIT`, which leaves the zombie unreaped, and the wait is an event, no timer.
    """
    bystander = os.posix_spawn("/usr/bin/true", ["true"], dict(os.environ))
    os.waitid(os.P_PID, bystander, os.WEXITED | os.WNOWAIT)
    reaped: tuple[int, int] | None = None
    try:
        started, error, left = _forced_copy(
            tmp_path, _plain, release_first=True, hook_line=_STRAGGLER
        )
    finally:
        with contextlib.suppress(ChildProcessError):
            reaped = os.waitpid(bystander, 0)
    holds(started)
    That(error).equals("")
    That(len(left)).equals(1)
    holds(bystander not in left)
    That(reaped).equals((bystander, 0))


_REAL_POLL = select.poll


class _SpyPoll:
    """The real `select.poll`, recording the arguments of every `poll` call."""

    def __init__(self, seen: list[tuple[float, ...]]) -> None:
        self._poller = _REAL_POLL()
        self._seen = seen

    def register(self, fd: int, eventmask: int) -> None:
        """Register a descriptor with the real poller."""
        self._poller.register(fd, eventmask)

    def poll(self, *timeout: float) -> list[tuple[int, int]]:
        """Record the timeout arguments and wait on the real poller.

        Returns:
            the real poller's ready list.

        """
        self._seen.append(timeout)
        return self._poller.poll(*timeout)


@_own_process
def test_the_pidfd_wait_is_one_blocking_poll_and_no_sched_yield_spin_is_made(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W2724 (R493 P3, P3b): the waits are blocking calls, so no CPU is spent waiting for an event.

    ⚑ AN EVENT WAIT IS ONE BLOCKING CALL, READ AT THE CALL: a `poll(0)` loop or a `sched_yield`
    spin in place of the pidfd wait, or of `waitpid`, passed 23 of 23 because the daemon is ready
    almost at once, so no result differs. The spy records every `poll` call's arguments (the
    device's one wait is `poll()` with no timeout) and `sched_yield` is made to fail the test that
    calls it. A `poll(0)` spin in the pidfd wait, or a `sched_yield` spin, is then killed by an
    assertion, with no clock and no CPU cap. A `waitpid(WNOHANG)` spin is not seen by this spy; the
    WAIT arm's observer kills it (`test_an_exit_wait_that_polls_wait_in_a_loop...`).
    """
    seen: list[tuple[float, ...]] = []

    def spy() -> _SpyPoll:
        return _SpyPoll(seen)

    def no_spin(*_pid: int) -> None:
        pytest.fail("the device spun (sched_yield or a /proc re-read) instead of waiting")

    monkeypatch.setattr(select, "poll", spy)
    monkeypatch.setattr(os, "sched_yield", no_spin)
    monkeypatch.setattr(sys.modules[__name__], "_running", no_spin)
    started, error, left = _forced_copy(tmp_path, _plain, release_first=False)
    needed(started)
    Having(error).contains("maintenance.lock")
    holds(not left)
    That(seen).equals([()])


_SYS_POLL = 7
_SYS_PPOLL = 271
_SYS_WAIT4 = 61
_NO_TIMEOUT = 0xFFFFFFFF
_THIRD_ARGUMENT = 3  # index in /proc's syscall line: the number, then the arguments from 1
_SYS_READ = 0
# ⚑ THE SAMPLE BOUND IS A BACKSTOP, NOT A HOST-SPEED BOUND (W3251 R1): the observer starts at the
# seam, at the wait's own edge, and stops at the first blocking call, so a device that waits ends
# it at once. The bound only ends a device that never blocks and never says it is done spinning, and
# it is reported as exhausted, apart from a record of nothing.
_SAMPLES = 10_000_000
_PROBE_SAMPLES = 10_000_000  # the precondition's own backstop, apart from `_SAMPLES` the tests move
_SPINS = 5000  # the calls a plant counts for itself before it tells the observer it has spun enough
_X86_64_ONLY = "the syscall numbers here (poll 7, ppoll 271, wait4 61) are x86_64's"


def _syscall_of(tid: int) -> list[int]:
    """Read one thread of this test's `/proc/PID/task/TID/syscall` line.

    Returns:
        the syscall number and its six arguments while the thread is inside a syscall, else [].

    """
    try:
        words = Path(f"/proc/{os.getpid()}/task/{tid}/syscall").read_text(encoding="utf-8").split()
    except OSError:
        return []
    if words[:1] == ["running"]:
        return []
    return [int(word, 0) for word in words]


def _blocked_in_poll(sample: list[int]) -> bool:
    """Judge a syscall sample.

    Returns:
        whether it is `poll` with no timeout, or `ppoll` with no timespec: a wait.

    """
    if len(sample) <= _THIRD_ARGUMENT:
        return False
    if sample[0] == _SYS_POLL:
        return sample[_THIRD_ARGUMENT] & _NO_TIMEOUT == _NO_TIMEOUT
    return sample[0] == _SYS_PPOLL and sample[_THIRD_ARGUMENT] == 0


def _blocked_in_wait(sample: list[int]) -> bool:
    """Judge a syscall sample.

    Returns:
        whether it is `wait4` with no WNOHANG: a wait for the child's exit.

    """
    if len(sample) <= _THIRD_ARGUMENT:
        return False
    return sample[0] == _SYS_WAIT4 and sample[_THIRD_ARGUMENT] == 0


@dataclass
class _Seen:
    """What one observer recorded: the blocking call it saw, or why it saw none."""

    sample: list[int]
    exhausted: bool


class _Observer:
    """Reads one test thread's own wait from the kernel, then frees the hook that holds the daemon.

    ⚑ THE WAIT IS OBSERVED, NOT ASSUMED (W3251, the WAIT arm): the hook is made to wait for this
    observer before it signals, so the test thread's wait cannot end until the observer has looked.
    The observer exists from the start, so the line it owes the hook can always be written, but it
    samples only after the seam sets `go`, at the wait's own edge. It reads
    `/proc/PID/task/TID/syscall` until it names a blocking call, or until the plant says it has
    spun enough (`enough`, set by the plant after it counted its own calls), or until the backstop
    of `_SAMPLES` reads, which is reported as `exhausted`. The line to the hook is written in a
    `finally`, so a failure here frees the hook, and `finish` re-raises the failure. A path that
    leaves the device before its seam (R5) is ended by the let-go seam, which sets this arm's
    `go` and `enough`: one sample, then the line.

    ⚑ WHAT COUNTS AS A WAIT: `poll` with no timeout, `ppoll` with a NULL timespec, and `wait4`
    with no WNOHANG. A raw `read`, `epoll_wait` or `futex` is not matched, so a device that waits
    in one of those is reported as not blocked, not as waiting.

    The observer's descriptor on the hook's fifo stays open until `finish`, so the one line it
    writes cannot be lost before the hook reads it.
    """

    def __init__(
        self,
        tid: int,
        matches: Callable[[list[int]], bool],
        fifo: Path,
        go: threading.Event,
        enough: threading.Event,
    ) -> None:
        self.done = threading.Event()
        self._tid = tid
        self._matches = matches
        self._go = go
        self._enough = enough
        self._fd = os.open(fifo, os.O_RDWR)
        self._pool = ThreadPoolExecutor(max_workers=1)
        self._future = self._pool.submit(self._run)

    def _run(self) -> _Seen:
        seen = _Seen([], exhausted=False)
        try:
            self._go.wait()
            for _ in range(_SAMPLES):
                sample = _syscall_of(self._tid)
                if self._matches(sample):
                    seen.sample = sample
                    return seen
                if self._enough.is_set():
                    return seen
            seen.exhausted = True
            return seen
        finally:
            try:
                os.write(self._fd, b"\n")  # a shell's `read` returns at the newline
            finally:
                self.done.set()

    def finish(self) -> _Seen:
        """Join the thread and close the fifo.

        Returns:
            what the observer recorded; raises what it failed with.

        """
        try:
            return self._future.result()
        finally:
            self._pool.shutdown()
            os.close(self._fd)


def _readable(tid: int) -> bool:
    """Judge the kernel's syscall file of one thread of this test.

    Returns:
        whether it can be opened and read at all (an unreadable one fails the precondition now).

    """
    try:
        Path(f"/proc/{os.getpid()}/task/{tid}/syscall").read_text(encoding="utf-8")
    except OSError:
        return False
    return True


def _require_syscall_file() -> None:
    """Skip off x86_64, and fail naming the condition when /proc will not show a blocked thread.

    ⚑ THE PRECONDITION OF EVERY EMPTY RECORD (W3251 R3): `_syscall_of` answers [] for an unreadable
    file, for a running thread and for a thread not in a syscall, so a plant's empty record proves
    nothing where the file cannot be read. A thread blocked in `read(2)` on a pipe must show
    syscall 0 here before any plant's record is taken as a kill.
    """
    if platform.machine() != "x86_64":
        pytest.skip(_X86_64_ONLY)
    reader, writer = os.pipe()
    ident: list[int] = []
    started = threading.Event()

    def block() -> None:
        ident.append(threading.get_native_id())
        started.set()
        os.read(reader, 1)

    sample: list[int] = []
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(block)
        try:
            started.wait()
            readable = _readable(ident[0])
            for _ in range(_PROBE_SAMPLES if readable else 0):
                sample = _syscall_of(ident[0])
                if sample[:1] == [_SYS_READ]:
                    break
        finally:
            os.write(writer, b"\n")
        future.result()
    os.close(reader)
    os.close(writer)
    That(sample[:1]).equals(
        [_SYS_READ],
        (
            "/proc/PID/task/TID/syscall does not show a thread blocked in read(2) here, "
            "so an empty record of the device's waits would prove nothing"
        ),
    )


_MATCHES = {"hold": _blocked_in_poll, "release": _blocked_in_wait}


class _Watching:
    """Both waits of the test thread, observed from the seam, around one forced copy."""

    def __init__(self, tmp_path: Path) -> None:
        self.tmp_path = tmp_path
        self.main = threading.get_native_id()
        self.fifos = {arm: tmp_path / f"{arm}.seen" for arm in _MATCHES}
        for fifo in self.fifos.values():
            os.mkfifo(fifo)
        self.go = {arm: threading.Event() for arm in _MATCHES}
        self.enough = {arm: threading.Event() for arm in _MATCHES}
        # ⚑ NO THREAD EXISTS UNTIL `run` HAS PASSED THE PRECONDITION (R1 of r3): each observer is a
        # thread that blocks on `go`, so one built before a skip or a failed precondition would
        # keep the process from exiting. `run` builds them inside the `try` that frees them.
        self.observers: dict[str, _Observer] = {}

    def seam(self, arm: str) -> None:
        """Let the arm's observer sample, at the wait's edge.

        "let-go" is the device's first act of releasing, and it frees the hold arm: a path that
        left `_held` before its own seam (no daemon, a failed `pidfd_open`) would otherwise leave
        the daemon on the hold fifo with no writer, and the release would never end (R5).
        """
        if arm == "let-go":
            self.enough["hold"].set()
            self.go["hold"].set()
        elif arm in self.go:
            self.go[arm].set()

    def _collect(self, arm: str, seen: dict[str, _Seen]) -> None:
        seen[arm] = self.observers[arm].finish()

    def run(self) -> tuple[_Seen, _Seen]:
        """Run the forced copy with the daemon held at both waits until the observers have looked.

        Returns:
            what each observer recorded, for the hold wait and for the exit wait.

        """
        _require_syscall_file()
        try:
            for arm, matches in _MATCHES.items():
                self.observers[arm] = _Observer(
                    self.main, matches, self.fifos[arm], self.go[arm], self.enough[arm]
                )
            started, _error, left = _forced_copy(
                self.tmp_path,
                _plain,
                release_first=True,
                hook_line=f'read z < "{self.fifos["hold"]}"\n',
                after_line=f'read z < "{self.fifos["release"]}"\n',
            )
        finally:
            # ⚑ EVERY OBSERVER IS FREED AND JOINED, WHATEVER FAILED (N1, N3): each is told it has
            # looked enough and let go, so none waits out its samples, and one `finish` that raises
            # does not leave the next observer's descriptor open (the stack runs every callback).
            for arm in _MATCHES:
                self.enough[arm].set()
                self.go[arm].set()
            seen: dict[str, _Seen] = {}
            with contextlib.ExitStack() as stack:
                for arm in self.observers:
                    stack.callback(self._collect, arm, seen)
        needed(started, "no daemon was held")
        holds(not left)
        return seen["hold"], seen["release"]


def _watching(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> _Watching:
    watching = _Watching(tmp_path)
    monkeypatch.setattr(sys.modules[__name__], "_SEAM", watching.seam)
    return watching


def _blocked(seen: _Seen, matches: Callable[[list[int]], bool]) -> None:
    holds(not seen.exhausted, "the observer used its samples before the test thread blocked")
    needed(matches(seen.sample), f"the observer saw no blocking call: {seen.sample}")


def _never_blocked(seen: _Seen, calls: list[int]) -> None:
    holds(calls[0] >= _SPINS, f"the plant made only {calls[0]} calls")
    holds(not seen.exhausted)
    That(seen.sample).equals([])


@_own_process
def test_each_wait_of_the_device_is_seen_blocked_in_the_kernel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W3251 (R493 P3, P3b, P3c, P3d): the hold wait is a blocking poll and the exit wait a wait4.

    ⚑ THE CONTROL OF THE OBSERVER: the device as it is gives a record for both waits, so the
    plants below, which give none, differ from it by the wait alone.
    """
    hold, release = _watching(tmp_path, monkeypatch).run()
    _blocked(hold, _blocked_in_poll)
    _blocked(release, _blocked_in_wait)


@pytest.mark.parametrize("sleeping", [False, True])
@_own_process
def test_a_hold_wait_that_polls_with_no_timeout_in_a_loop_is_never_seen_blocked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, *, sleeping: bool
) -> None:
    """W3251 (R493 P3, P3d): a `poll(0)` loop, with or without a `sleep(0)`, leaves no record.

    ⚑ KILLED BY ASSERTION, NO CLOCK: the plant's results are those of the device (the daemon is
    held and released), so only the observer tells it from a wait. The plant counts its own calls
    and tells the observer when it has made `_SPINS` of them.
    """
    watching = _watching(tmp_path, monkeypatch)
    calls = [0]

    def spinning(root: Path, ready_fd: int) -> bool:
        if not _daemons(root):
            return False
        poller = select.poll()
        poller.register(ready_fd, select.POLLIN)
        _SEAM("hold")
        while not poller.poll(0):
            calls[0] += 1
            if calls[0] == _SPINS:
                watching.enough["hold"].set()
            if sleeping:
                time.sleep(0)
        return True

    monkeypatch.setattr(sys.modules[__name__], "_held", spinning)
    hold, release = watching.run()
    _never_blocked(hold, calls)
    _blocked(release, _blocked_in_wait)


@_own_process
def test_an_exit_wait_that_polls_wait_in_a_loop_is_never_seen_blocked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W3251 (R493 P3c): `waitpid` with WNOHANG in a loop leaves no record of a blocking wait."""
    watching = _watching(tmp_path, monkeypatch)
    real = os.waitpid
    calls = [0]

    def spinning(pid: int, _options: int, /) -> tuple[int, int]:
        while True:
            done = real(pid, os.WNOHANG)
            calls[0] += 1
            if calls[0] == _SPINS:
                watching.enough["release"].set()
            if done[0]:
                return done

    monkeypatch.setattr(os, "waitpid", spinning)
    hold, release = watching.run()
    _blocked(hold, _blocked_in_poll)
    _never_blocked(release, calls)


@_own_process
def test_a_hold_that_leaves_before_its_seam_ends_in_the_no_daemon_held_assertion(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W3251 (R5): a failed `pidfd_open` leaves `_held` before the seam, and the run still ends.

    ⚑ THE PATH THAT LEAVES BEFORE THE SEAM: the hold observer is the only writer of the hook's
    first fifo, so a device that returns before its seam would leave the daemon stuck there and
    the release would never end. The let-go seam frees the hold arm, so the daemon goes on and the
    run fails on the assertion that no daemon was held. Without `_signalled` (the wait for the
    hook to open the gate) this plant is a hang in `waitpid` whenever the daemon has not yet run
    `exec 3< gate`, so that wait is what makes the failure bounded. `_signalled` with no pidfd
    waits on the daemon's signal alone, so a daemon that dies before signalling would still hang.
    """
    watching = _watching(tmp_path, monkeypatch)

    def refused(_number: int, _pid: int, _flags: int) -> int:
        return -1

    monkeypatch.setattr(sys.modules[__name__], "_SYSCALL", refused)
    with pytest.raises(AssertionError, match="no daemon was held"):
        watching.run()
    needed(watching.observers["hold"].done.is_set())


@_own_process
def test_a_failed_precondition_builds_no_observer_and_leaves_no_thread(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W3251 (R1 of r3): a precondition that fails ends the run before any observer thread exists.

    ⚑ AN OBSERVER IS A THREAD THAT BLOCKS UNTIL ITS SEAM: built before the precondition, one
    would keep the test process from exiting after a skip or a failure. The precondition's own
    failure is forced by an unreadable syscall file, and no observer was built.
    """
    watching = _watching(tmp_path, monkeypatch)
    before = threading.active_count()

    def unreadable(_tid: int) -> bool:
        return False

    monkeypatch.setattr(sys.modules[__name__], "_readable", unreadable)
    with pytest.raises(AssertionError, match="does not show a thread blocked"):
        watching.run()
    That(watching.observers).equals({})
    That(threading.active_count()).equals(before)


@_own_process
def test_an_observer_that_runs_out_of_samples_is_reported_and_the_control_is_red(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W3251 (R1): a test thread held past the observer's samples is `exhausted`, never a kill.

    ⚑ THE CAP-EXHAUSTION OUTCOME, FORCED: the seam holds the test thread, which is not yet in
    `poll`, until the observer has used its (here 50) samples. The record is then empty AND marked
    exhausted, and the control's check refuses it by name, so a slow host cannot pass as a device
    that does not wait, nor fail as one that does.
    """
    watching = _watching(tmp_path, monkeypatch)
    monkeypatch.setattr(sys.modules[__name__], "_SAMPLES", 50)

    def holding(arm: str) -> None:
        watching.seam(arm)
        if arm == "hold":
            watching.observers["hold"].done.wait()

    monkeypatch.setattr(sys.modules[__name__], "_SEAM", holding)
    hold, _release = watching.run()
    needed(hold.exhausted)
    That(hold.sample).equals([])
    with pytest.raises(AssertionError, match="used its samples"):
        _blocked(hold, _blocked_in_poll)


@_own_process
def test_a_daemon_reaped_before_the_release_loop_is_released_and_not_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W3251 (bazel gate): a daemon that left and was reaped between the close and the loop passes.

    ⚑ THE REAPED DAEMON, FORCED BY ITS OWN EXIT: the seam at "closed" (the gate is shut, the hook
    reads EOF and the daemon exits) waits for that exit and reaps the daemon itself, so the loop
    reads a process whose stat file is gone, whoever reaped it. The `waitpid` there blocks until the
    daemon exits, so a hook that never exits would hang this test and not fail it.
    Without the `FileNotFoundError` arm in `_let_go` this copy fails on `/proc/<pid>/stat`.
    """
    seen: list[int] = []

    def reaping(arm: str) -> None:
        if arm == "let-go":
            seen.extend(_daemons(tmp_path / "template"))
        if arm == "closed":
            for pid in seen:
                with contextlib.suppress(ChildProcessError):
                    os.waitpid(pid, 0)

    monkeypatch.setattr(sys.modules[__name__], "_SEAM", reaping)
    held, error, left = _forced_copy(tmp_path, _plain, release_first=True)
    needed(seen)
    needed(held)
    holds(not error)
    holds(not left)


def test_the_writer_set_is_what_separates_a_closed_gate_from_one_with_a_leaked_end(
    tmp_path: Path,
) -> None:
    """W2724 (R515 finding 1(1), gate_probe.py cases B and C as arms): EOF is the writer set.

    ⚑ THE FSTAT NEIGHBOUR, PLANTED: the original write end is closed, so `os.fstat` on its number
    raises EBADF in BOTH cases, yet only when no duplicate is left does the reader see EOF. The
    writer set (`_writers`) is 0 in the control and 1 with the duplicate, and the reader's read
    says the same (EOF, or nothing to read yet), so it is the state the hook's EOF depends on and
    `fstat` on the test's own number is not.
    """
    gate = tmp_path / "gate"
    os.mkfifo(gate)
    reader = os.open(gate, os.O_RDONLY | os.O_NONBLOCK)
    writer = os.open(gate, os.O_WRONLY)
    That([fd for _pid, fd in _writers(gate)]).equals([writer])
    os.close(writer)
    with pytest.raises(OSError, match="Bad file descriptor"):
        os.fstat(writer)
    That(_writers(gate)).equals([])
    That(os.read(reader, 1)).equals(b"")
    writer = os.open(gate, os.O_WRONLY)
    leak = os.dup(writer)
    os.close(writer)
    with pytest.raises(OSError, match="Bad file descriptor"):
        os.fstat(writer)
    That([fd for _pid, fd in _writers(gate)]).equals([leak])
    with pytest.raises(BlockingIOError):
        os.read(reader, 1)
    os.close(leak)
    os.close(reader)


@_own_process
def test_a_leaked_copy_of_the_gate_fails_the_release_by_assertion_and_never_hangs(
    tmp_path: Path,
) -> None:
    """W2724 (R515 finding 1(1), the leaked-write-end plant): the device's release is asserted.

    A duplicate of the device's write end is kept, then the device releases: it closes its own end
    and finds the duplicate in the writer set, so the assertion fails BEFORE any wait. Without
    the assertion the release would leave the hook blocked on a read that never gets EOF.
    """
    root = tmp_path / "template"
    root.mkdir()
    _git(root, "init", "-b", "main")
    device = _Device(root, tmp_path, "")
    leak = os.dup(device.gate)
    device.pending = True
    try:
        with pytest.raises(AssertionError, match="still has writers"):
            device.release()
    finally:
        os.close(leak)
        device.close()


class _BoomError(Exception):
    """The failure the forced copy is made to suffer halfway."""


@_own_process
def test_a_failure_inside_the_forced_copy_still_ends_every_process(tmp_path: Path) -> None:
    """W2724 (R481 V14): an exception after the daemon is held leaves no process in the repository.

    ⚑ THE DEVICE'S OWN CLEANUP IS WHAT IS TESTED, FROM OUTSIDE: `git` runs the real commit that
    starts the daemon and then raises. Without the `finally` in `_forced_copy` (mutant M3) the
    daemon stays blocked in its hook with the lock held, which a second route (every process whose
    working directory is the repository) sees and the device cannot hide.
    """

    def exploding(root: Path, *argv: str) -> str:
        out = _plain(root, *argv)
        if argv[:1] == ("commit",) and argv[-1] == "one":
            if not _daemons(root):
                msg = "the commit started no daemon: the premise of this witness moved"
                raise AssertionError(msg)
            raise _BoomError
        return out

    # ⚑ SCOPED TO WHAT THE TEST HAD BEFORE THE DEVICE (R515 finding 1(3)): a bystander child is not
    # a leak, so the witness is "no child outside the snapshot", and P5 (a bystander) SURVIVES.
    before = set(_children())
    with pytest.raises(_BoomError):
        _forced_copy(tmp_path, exploding, release_first=False)
    holds(not _alive_in(tmp_path / "template"))
    holds(set(_children()) <= before)


def test_a_child_the_runner_starts_while_the_device_is_live_is_not_the_devices(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W5117: a process another thread of the runner starts mid-device is not swept as the device's.

    ⚑ THE FORCED INTERLEAVING, NO CLOCK: at the device's release seam the daemon is held and the
    snapshot was taken long before. The seam tells a thread of the RUNNER to start a child, the
    shape of a detached emitter (a direct child that nobody waits for, here `sleep 3001`), and
    waits for its ack, both through fifos. With the device in the runner's own process that child
    is one of the runner's children, born after the snapshot, so the sweep ended it and `left` was
    not empty: the second class W5096's report named (two zombie `mikemol-otlp` children). With the
    device in a process of its own the child is the runner's and the device never sees it. RED
    when `_OWN_PROCESS` is false, which is the old structure.
    """
    go, ack, pidfile = tmp_path / "go.fifo", tmp_path / "ack.fifo", tmp_path / "other.pid"
    os.mkfifo(go)
    os.mkfifo(ack)
    go_fd, ack_fd = os.open(go, os.O_RDWR), os.open(ack, os.O_RDWR)

    def starter() -> None:
        os.read(go_fd, 1)
        pid = os.posix_spawn("/usr/bin/sleep", ["sleep", "3001"], dict(os.environ))
        pidfile.write_text(str(pid), encoding="utf-8")
        os.write(ack_fd, b"\n")

    def seam(arm: str) -> None:
        if arm == "release":
            os.write(go_fd, b"\n")
            os.read(ack_fd, 1)

    def device() -> None:
        monkeypatch.setattr(sys.modules[__name__], "_SEAM", seam)
        started, _error, left = _forced_copy(tmp_path, _plain, release_first=True)
        needed(started)
        That(left).equals([])

    worker = threading.Thread(target=starter, name="w5117-starter")
    worker.start()
    try:
        _own_process(device)()
    finally:
        # ⚑ THE STARTER IS ALWAYS FREED: a device that failed before its seam would leave it
        # blocked on `go`, so the last write lets it run, and the child it starts is ended below.
        os.write(go_fd, b"\n")
        worker.join()
        other = int(pidfile.read_text(encoding="utf-8"))
        with contextlib.suppress(ProcessLookupError):
            os.kill(other, signal.SIGKILL)
        with contextlib.suppress(ChildProcessError):
            os.waitpid(other, 0)
        os.close(go_fd)
        os.close(ack_fd)


def test_a_fork_refuses_a_runner_thread_no_proof_covers_and_the_body_never_runs(
    tmp_path: Path,
) -> None:
    """W5117 (host review): a live thread outside `_SAFE_THREADS` fails the call by name, unforked.

    ⚑ THE REFUSAL IS THE TEST: a thread that is not listed could hold a lock at the fork, and the
    child would sleep on it with no CPU spent. The call fails on the thread's name before any
    fork, so the body, which would leave a file, never ran.
    """
    ran = tmp_path / "ran"
    release = threading.Event()
    stranger = threading.Thread(target=release.wait, name="stranger-w5117")
    stranger.start()

    @_own_process
    def body() -> None:
        ran.write_text("ran", encoding="utf-8")

    try:
        with pytest.raises(pytest.fail.Exception, match="stranger-w5117"):
            body()
    finally:
        release.set()
        stranger.join()
    holds(not ran.exists())
