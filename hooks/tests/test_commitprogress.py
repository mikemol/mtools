# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""A commit's progress is the CPU of its process tree or growth of its output (W1803)."""

import os
from pathlib import Path

import pytest
from mikemol.expect import Having, That, holds, needed

from mikemol.hooks import commitprogress as progress

# pid (comm) state ppid pgrp session tty tpgid flags minflt cminflt majflt cmajflt utime stime ...
_STAT = "4242 (git (weird) name) S 17 4242 4242 0 -1 0 0 0 0 0 30 12 0 0 20 0 1 0 5 0 0\n"
_SECOND_TREE_TICKS = 200
_FLAT_LOOKS = 3


def test_a_stat_line_gives_parent_and_user_plus_system_ticks() -> None:
    """The command name may hold spaces and parentheses; fields count from the last one."""
    That(progress.parse_stat(_STAT)).equals((17, 42))


def test_a_line_that_is_not_a_stat_line_gives_nothing() -> None:
    """Too few fields, a non-number and text with no parenthesis are all None."""
    That(progress.parse_stat("")).is_same(None)
    That(progress.parse_stat("1 (x) S 2 3")).is_same(None)
    That(progress.parse_stat(_STAT.replace(" 30 12 ", " a b "))).is_same(None)


def test_the_tree_adds_the_root_and_every_descendant_and_nobody_else() -> None:
    """A grandchild counts, a sibling tree does not, and a root not in the table is 0."""
    table = {1: (0, 10), 2: (1, 5), 3: (2, 1), 4: (0, 100), 5: (4, 100)}
    That(progress.tree_ticks(table, 1)).equals(10 + 5 + 1)
    That(progress.tree_ticks(table, 4)).equals(_SECOND_TREE_TICKS)
    That(progress.tree_ticks(table, 99)).equals(0)


def test_cpu_or_output_growth_resets_the_witness_and_a_flat_look_adds() -> None:
    """Either kind of progress is progress; a look with neither is flat."""
    seen = progress.Witness()
    seen = progress.step(seen, 10, 100)
    That(seen).equals(progress.Witness(10, 100, 0))
    seen = progress.step(seen, 10, 100)
    That(seen.flat).equals(1)
    That(progress.step(seen, 11, 100).flat).equals(0)
    That(progress.step(seen, 10, 101).flat).equals(0)


def test_a_look_that_went_backwards_never_lowers_the_record() -> None:
    """A tree that lost a process reads fewer ticks; that is not progress and not a reset."""
    seen = progress.step(progress.Witness(), 10, 100)
    after = progress.step(seen, 4, 100)
    That((after.ticks, after.flat)).equals((10, 1))


def test_a_stall_is_a_run_of_flat_looks_and_never_for_a_limit_below_one() -> None:
    """Three flat looks stall at three; a limit of zero never fires."""
    seen = progress.Witness(1, 1, 0)
    for _ in range(_FLAT_LOOKS):
        seen = progress.step(seen, 1, 1)
    needed(progress.stalled(seen, _FLAT_LOOKS))
    holds(not progress.stalled(seen, _FLAT_LOOKS + 1))
    holds(not progress.stalled(seen, 0))


_BUSY_LOOKS = 10
_PACE = (_FLAT_LOOKS, 0.0)
_EXIT_THREE = 3


# ⚑ THE BOUND IS A COUNT THE TEST CONTROLS, NOT A CLOCK (W2806, github-00): a mutant that makes the
# watch unbounded ("if stalled(seen, looks)" to "if False") would loop against a child that never
# ends until the runner's 120 s CPU cap killed it; this fake fails the test after `most` waits, so
# that mutant fails in a few calls. WHY 20: the stalling path needs _FLAT_LOOKS + 1 = 4 waits (the
# first look records progress, then _FLAT_LOOKS flat looks); 20 is the ceiling, five times what the
# correct code uses, and the at-the-bound test below plants the passing case at exactly 4.
_MOST_WAITS = 20


class _NeverEnds:
    """A wait that always says the process still runs, and fails the test past `most` waits."""

    def __init__(self, most: int = _MOST_WAITS) -> None:
        self.most = most
        self.calls = 0

    def __call__(self, _seconds: float) -> int | None:
        self.calls += 1
        if self.calls > self.most:
            pytest.fail(f"the watch kept waiting past {self.most} waits and never gave up")
        return None


def _zero() -> int:
    return 0


def _ends_with_three(_seconds: float) -> int | None:
    return _EXIT_THREE


def test_a_watch_ends_on_a_stall_and_never_on_elapsed_time() -> None:
    """A child that spends nothing and writes nothing is given up on after the looks."""
    table = {5: (1, 7)}
    got = progress.watch(_NeverEnds(), 5, progress.Probes(_zero, lambda: table), _PACE)
    That(got).is_same(None)


def test_a_watch_gives_up_in_exactly_the_waits_the_correct_code_needs() -> None:
    """The passing case AT the bound: a ceiling of the waits it takes still gives up.

    The bound cannot sit below what the real code uses and fail the good path under load.
    """
    table = {5: (1, 7)}
    waits = _NeverEnds(most=_FLAT_LOOKS + 1)
    That(progress.watch(waits, 5, progress.Probes(_zero, lambda: table), _PACE)).is_same(None)
    That(waits.calls).equals(_FLAT_LOOKS + 1)


def test_a_watch_keeps_waiting_while_the_tree_spends_cpu_or_writes() -> None:
    """Each look that shows growth resets the count, so a busy gate is never ended."""
    ticks = iter(range(1, 50))
    waits: list[int] = []

    def wait(_seconds: float) -> int | None:
        waits.append(1)
        return 0 if len(waits) > _BUSY_LOOKS else None

    def procs() -> progress.Procs:
        return {5: (1, next(ticks))}

    That(progress.watch(wait, 5, progress.Probes(_zero, procs), _PACE)).equals(0)
    That(len(waits)).equals(_BUSY_LOOKS + 1)


def test_a_watch_returns_the_exit_code_of_a_child_that_ends() -> None:
    """The code comes back as it is, including a failing one."""
    That(progress.watch(_ends_with_three, 5, progress.Probes(_zero), _PACE)).equals(_EXIT_THREE)


def test_the_phase_is_the_last_mark_and_the_stall_text_names_it() -> None:
    """Marks are `pre-commit: phase NAME NS`; none marked is said as such."""
    text = "x\npre-commit: phase lint 100\nnoise\npre-commit: phase bazel 200\n"
    That(progress.phase_of(text)).equals("bazel")
    That(progress.phase_of("nothing\n")).equals(progress.NO_PHASE)
    said = progress.stall_text(text, _FLAT_LOOKS, 30.0)
    Having(said).contains("3 looks 30 s apart")
    Having(said).contains("last gate phase: bazel")


def test_the_real_process_table_holds_this_process_with_its_parent() -> None:
    """The positive control: the reader sees the process running the test."""
    table = progress.snapshot()
    That(table[os.getpid()][0]).equals(os.getppid())
    holds(progress.tree_ticks(table, os.getpid()) >= 0)


def test_an_unreadable_table_or_entry_is_skipped_not_raised(tmp_path: Path) -> None:
    """A missing /proc is an empty table; one unreadable stat leaves that pid out."""
    That(progress.snapshot(tmp_path / "absent")).equals({})
    (tmp_path / "7").mkdir()
    (tmp_path / "8").mkdir()
    (tmp_path / "x").mkdir()

    def read(path: Path) -> str | None:
        return _STAT if path.parent.name == "7" else None

    That(progress.snapshot(tmp_path, read)).equals({7: (17, 42)})


def test_a_gate_whose_child_is_idle_while_its_bazel_server_burns_cpu_is_not_stalled() -> None:
    """github-8f's case: the client in git's tree sits idle, the server (a daemon) does the work."""
    ticks = iter(range(1, 400))
    waits: list[int] = []

    def wait(_seconds: float) -> int | None:
        waits.append(1)
        return 0 if len(waits) > _BUSY_LOOKS else None

    def procs() -> progress.Procs:
        return {5: (1, 3), 9: (1, next(ticks)), 10: (9, 0)}

    def with_server() -> list[int]:
        return [9]

    watched = progress.Probes(_zero, procs, with_server)
    That(progress.watch(wait, 5, watched, _PACE)).equals(0)


def test_the_same_gate_without_the_server_counted_is_the_control_and_stalls() -> None:
    """The control: counting only git's tree, that gate reads as stalled, which is the defect."""
    ticks = iter(range(1, 400))

    def procs() -> progress.Procs:
        return {5: (1, 3), 9: (1, next(ticks))}

    That(progress.watch(_NeverEnds(), 5, progress.Probes(_zero, procs), _PACE)).is_same(None)


def _entry(proc: Path, pid: int, comm: str, args: list[str]) -> None:
    folder = proc / str(pid)
    folder.mkdir()
    (folder / "comm").write_text(comm + "\n", encoding="utf-8")
    (folder / "cmdline").write_text("\0".join(args) + "\0", encoding="utf-8")


def test_a_bazel_server_is_found_by_its_comm_and_its_workspace_directory(tmp_path: Path) -> None:
    """Only `bazel(...)` processes are read, and the workspace flag gives the directory."""
    _entry(tmp_path, 11, "bazel(tree)", ["java", "--workspace_directory=/srv/g/mtools/tree"])
    _entry(tmp_path, 12, "bash", ["bash", "--workspace_directory=/not/a/server"])
    _entry(tmp_path, 13, "bazel(x)", ["java", "--other=1"])
    That(progress.servers_of(tmp_path)).equals({11: "/srv/g/mtools/tree"})
    That(progress.servers_of(tmp_path / "absent")).equals({})


def test_only_the_servers_under_the_gates_directories_count() -> None:
    """Another repository's gate running at once is not this gate's progress."""
    servers = {
        1: "/srv/g/mtools/tree",
        2: "/srv/g/paperkit/tree",
        3: "/srv/mtools-staged",
    }
    roots = [Path("/srv/g/mtools"), Path("/srv/mtools-staged")]
    That(progress.gate_servers(servers, roots)).equals([1, 3])
    That(progress.gate_servers(servers, [])).equals([])


def test_the_gate_directories_are_the_repos_snapshot_and_the_staged_copy() -> None:
    """The namespace is narrowed to the repository when it is named, whole when it is not."""
    env = {"MIKEMOL_SNAPSHOT_ROOT": "/ns", "TMPDIR": "/t"}
    That(progress.gate_roots("mtools", env)).equals([Path("/ns/mtools"), Path("/t/mtools-staged")])
    That(progress.gate_roots("", env)[0]).equals(Path("/ns"))
