# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses that the waiter ends a child only when it is hung, never for being slow (W1130).

The operator's rule is to avoid wall-clock timeouts. ⚑ THE SLOW CHILD IS THE CONTROL: a child that
runs far longer than the patience, but whose CPU advances (or whose log grows), is not ended and
exits on its own with 0. A child that sleeps in silence is the one that is ended, with rc 125.
The CPU reader is injected where a test must control it; the hung case uses the real `proctree`
on a real parked child, which gets no CPU.

⚑ NO VERDICT HERE IS DECIDED BY A CLOCK (R457, R411 cold-20, cold-21, cold-22): the tests of W2632
run with the backstop OFF (`timeout=math.inf`), and a child that must stay alive while a verdict
is reached is PARKED on a FIFO, so it never ends by itself and its lifetime is no part of the
result. The waiter ends it when it is judged hung. Only the one test of the backstop itself arms
a short wall bound, because the backstop is a wall bound by design.
"""

from __future__ import annotations

import contextlib
import itertools
import math
import os
import select
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from mikemol.expect import Having, That, holds
from mikemol.procrun.proc import spawn

from mikemol.katas import commits, proctree, waiter

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    import pytest

_DECLARED_PATIENCE = 120  # literals (R511 warm-33): ten silent minutes at the declared poll
_DECLARED_POLL_S = 5.0
_POLL_S = 0.05
_PATIENCE = 4
_SHORT_BACKSTOP = 0.3
_SIGNALS = 12
# ⚑ A COUNT, NOT A CLOCK, ENDS A WAITER THAT NEVER JUDGES (W2632, found by the mutation grid): with
# the backstop off and the child parked for ever, a mutant that disables the hang verdict makes the
# test wait for ever, and the runner reads the waiter's own polling as progress (a poll costs a few
# CPU ticks), so `//katas:mutants_5` ran 30 minutes at 4 % of a core before its 120 CPU-second cap
# would have ended it. The readers of the tests that expect HUNG count their polls and raise past
# their limit (`_counted`), so such a mutant is KILLED by a count and by no timer. The members that
# expect the child to LIVE (`_paced`, `_one_counter_moves`) release it by an event and never raise:
# a waiter that called neither reader would leave them waiting, and no declared mutant does that.
# ⚑ THE BUDGET STARTS AT AN EVENT AND ITS LIMIT IS COMPUTED (R495, after R490 -06 and -09): a count
# of polls is a wall bound unless it starts when the child acknowledges that it is PARKED and its
# limit follows from the test's own constants. After the park the counters are frozen, so the
# verdict arrives within the patience; the allowance is three times it (a few polls of slack for the
# reading in flight). A test whose reader answers by poll index (the starved test) adds the polls
# its own reader moves for, and one that pokes the child adds its pokes.
_AFTER_PARK = 3 * _PATIENCE


def _always() -> bool:
    return True


def _counted[T](
    reader: Callable[[int], T], armed: Callable[[], bool], limit: int
) -> Callable[[int], T]:
    """Wrap a reader so the waiter is ended, by a count, `limit` polls after `armed` says so.

    Returns:
        the reader, which gives `reader`'s own answer until `limit` armed polls have been spent.

    """
    polls = [0]

    def read(pid: int) -> T:
        if armed():
            polls[0] += 1
            if polls[0] > limit:
                msg = f"the waiter polled {limit} times after the event and never judged hung"
                raise AssertionError(msg)
        return reader(pid)

    return read


def _real_watch_parked(parked: _Parked) -> waiter.Watch:
    """Build the waiter's own readers, counting only from the child's park acknowledgement.

    Returns:
        a `Watch` whose readers are the defaults, bounded by `_AFTER_PARK` polls after the park.

    """
    cpu = _counted(proctree.cpu_seconds, parked.started, _AFTER_PARK)
    progress = _counted(proctree.progress, parked.started, _AFTER_PARK)
    return waiter.Watch(_POLL_S, _PATIENCE, cpu, progress)


_SILENT = [sys.executable, "-c", "import time; time.sleep(20)"]
_SLOW = [sys.executable, "-c", "import time; time.sleep(1.0)"]
_CHATTY = [
    sys.executable,
    "-c",
    "import time\nfor i in range(20):\n    print(i, flush=True)\n    time.sleep(0.05)\n",
]
# A child that, for each byte the test sends it, writes once to /dev/null and once to acknowledge,
# and otherwise blocks on its FIFO for ever: it ends only when the waiter ends it.
_PARKED_SOURCE = (
    "import os, signal, sys\n"
    "sig = os.open(sys.argv[1], os.O_RDONLY)\n"
    "ack = os.open(sys.argv[2], os.O_WRONLY)\n"
    "null = os.open(os.devnull, os.O_WRONLY)\n"
    "mode = sys.argv[3] if len(sys.argv) > 3 else ''\n"
    "if mode.startswith('zombie'):\n"
    "    grandchild = os.fork()\n"
    "    if grandchild == 0:\n"
    # The gated mode holds the grandchild short of its exit until the test writes the gate FIFO.
    "        if mode == 'zombie-gated':\n"
    "            os.read(os.open(sys.argv[4], os.O_RDONLY), 1)\n"
    "        os._exit(0)\n"
    # The exit is ordered before the acknowledgement, and the zombie stays unreaped.
    "    os.waitid(os.P_PID, grandchild, os.WEXITED | os.WNOWAIT)\n"
    "os.write(ack, b'P')\n"
    "if mode == 'stop':\n"
    "    os.kill(os.getpid(), signal.SIGSTOP)\n"
    "if mode == 'spin':\n"
    "    import threading\n"
    "    done = []\n"
    "    def spin():\n"
    "        while not done:\n"
    "            pass\n"
    "    def release():\n"
    "        os.read(sig, 1)\n"
    "        done.append(1)\n"
    "    threading.Thread(target=release).start()\n"
    "    worker = threading.Thread(target=spin)\n"
    "    worker.start()\n"
    "    worker.join()\n"
    "    sys.exit(0)\n"
    "while os.read(sig, 1):\n"
    "    os.write(null, b'x')\n"
    "    os.write(ack, b'1')\n"
)
_TICKS = itertools.count(1)


# A CPU reader that always reports more than before, and one that never moves.
def _advancing(_pid: int) -> float:
    return float(next(_TICKS))


def _frozen(_pid: int) -> float:
    return 1.0


def _alive(pid: int) -> bool:
    """Say whether a process still runs.

    Returns:
        False once it is gone, or a zombie (its parent has not read its status yet).

    """
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
    except OSError:
        return False
    return stat.rpartition(")")[2].split()[0] != "Z"


class _Parked:
    """A child that waits on a FIFO, and the test's two ends of its pair of FIFOs.

    `poke` sends it one byte and waits for its acknowledgement, so the child's one write happens
    BEFORE the poll that follows: an ordering by events, with no clock and no scheduler luck.
    """

    def __init__(self, folder: Path) -> None:
        self.sig = folder / "sig"
        self.ack = folder / "ack"
        os.mkfifo(self.sig)
        os.mkfifo(self.ack)
        self.argv = [sys.executable, "-c", _PARKED_SOURCE, str(self.sig), str(self.ack)]
        self._sig_fd = os.open(self.sig, os.O_RDWR)
        self._ack_fd = os.open(self.ack, os.O_RDWR)
        self._parked = False

    def started(self) -> bool:
        """Wait, by an event, until the child has acknowledged that it is parked.

        The child writes one byte after it has opened its FIFOs and before it blocks on its read;
        this reads it once. Every later call answers at once.

        Returns:
            True: the child is parked (it never answers otherwise, it blocks until it is).

        """
        if not self._parked:
            os.read(self._ack_fd, 1)
            self._parked = True
        return True

    def acknowledged(self) -> bool:
        """Say, without waiting, whether an acknowledgement byte is there to be read.

        Returns:
            True when a read of the acknowledgement FIFO would answer at once.

        """
        return bool(select.select([self._ack_fd], [], [], 0)[0])

    def release(self) -> None:
        """Send the child one byte and do not wait: the `spin` mode ends on it."""
        os.write(self._sig_fd, b"x")

    def poke(self) -> None:
        """Send the child one byte and wait until it has written its acknowledgement."""
        self.started()
        os.write(self._sig_fd, b"x")
        os.read(self._ack_fd, 1)

    def close(self) -> None:
        """Close the test's ends of both FIFOs."""
        os.close(self._sig_fd)
        os.close(self._ack_fd)


@contextlib.contextmanager
def _parked(folder: Path) -> Iterator[_Parked]:
    child = _Parked(folder)
    try:
        yield child
    finally:
        child.close()


def _grows_each_poll(log: Path) -> Callable[[int], float | None]:
    """Build a CPU reader that never moves and makes every poll see the log grown (W2632).

    ⚑ THE CADENCE IS AN EVENT, NOT A CLOCK. The chatty child used to print a line every 0.05 s
    while the waiter's patience was four polls of 0.05 s, so on a loaded host a gap of 0.2 s between
    two lines read as a hang (rc 125 at load 233). The reader is called once per poll and waits
    until the log has grown since its last call, or the child is gone.

    ⚑ WHAT THAT DOES AND DOES NOT PROMISE (R411 cold-21): a `Reading`'s fields evaluate left to
    right, so the poll reads the log's size BEFORE it calls this reader, and a poll can therefore
    see a size the previous poll already saw: the stall count can reach 1. It cannot reach the
    patience, because the next call waits for new growth, so the verdict is still forced; the
    mechanism is a reader that waits, not a poll that cannot see an unchanged log.

    Returns:
        the reader, always reporting the same CPU (frozen), so only the log can show progress.

    """
    seen = [0]

    def read(pid: int) -> float | None:
        while log.stat().st_size <= seen[0] and _alive(pid):
            time.sleep(0.001)
        seen[0] = log.stat().st_size
        return 1.0

    return read


def _unmoving(_pid: int) -> tuple[int, ...]:
    """Read four counters that never move, so only the log and the CPU reader can show progress.

    ⚑ WITHOUT THIS THE REAL READER IS ALSO PROGRESS (R411): a chatty child's own io counters move
    each time it prints, so a test of the log's growth alone would be carried by `wchar` and the
    declared defect `log-size-never-read` would survive.

    Returns:
        the same four counters on every call.

    """
    return (0, 0, 0, 0)


def _watch(cpu: Callable[[int], float | None]) -> waiter.Watch:
    return waiter.Watch(_POLL_S, _PATIENCE, cpu, _unmoving)


def test_a_silent_child_is_ended_as_hung_and_the_log_says_why(tmp_path: Path) -> None:
    """No log growth and no tree counter moving for the patience: rc 125, the reason logged.

    ⚑ THE CHILD IS PARKED, NOT SLEEPING (R457 cold-22): a 20 s sleep bounded this verdict by a
    clock. The child blocks on a FIFO for ever and the real `proctree` reads it, so only its own
    counters, frozen once it has started, decide, and the backstop is off.
    """
    log = tmp_path / "fx.log"
    with _parked(tmp_path) as parked:
        status = waiter.run(log, parked.argv, timeout=math.inf, watch=_real_watch_parked(parked))
    That(status).equals(waiter.HUNG)
    Having(log.read_text(encoding="utf-8")).contains("no progress")
    That(commits.commit_state(log)).equals(f"FAILED rc={waiter.HUNG}")


def test_a_child_that_blocks_stops_or_holds_a_zombie_is_ended_as_hung(tmp_path: Path) -> None:
    """W2632 (R495 H1, H2, H3): three ways to be still, each ended by the verdict and by no clock.

    H1 a process blocked for ever on a pipe read (the silent test's shape), H2 a STOPPED process
    (it stops itself after it has said it is parked), H3 a sleeping parent holding a ZOMBIE child
    (the child exits before the park acknowledgement, nobody reaps it). Each acknowledges that it is
    parked, its counters are frozen from then on, and the default readers end it within the patience
    plus the allowance counted FROM that acknowledgement; a waiter that never judges is ended by
    that count, not by a timer. The backstop is off.
    """
    for mode in ("pipe", "stop", "zombie"):
        folder = tmp_path / mode
        folder.mkdir()
        log = folder / "fx.log"
        with _parked(folder) as parked:
            argv = [*parked.argv, mode]
            status = waiter.run(log, argv, timeout=math.inf, watch=_real_watch_parked(parked))
        That(status).equals(waiter.HUNG, mode)
        Having(log.read_text(encoding="utf-8")).contains("no progress", mode)


def test_a_worker_thread_that_only_computes_keeps_a_sleeping_main_thread_alive(
    tmp_path: Path,
) -> None:
    """W2632 (R495 L-cpu): only the CPU ticks move for three patiences, then the child is let go.

    ⚑ THE WITNESS IS ORDERED TO MOVE (R495 finding 1: LOAD is "never ended over at least 3 x
    patience polls in which its witness moved"): each CPU reading waits until the child's ticks,
    read by this test itself, have passed what the last poll saw, so a starved spinner delays a
    poll and cannot make one still. A child that moves no witness at all is the B-RUN_DELAY
    member, which reads HUNG and is not claimed here (github-82, on R511 warm-02).

    The main thread sleeps in `join`, a second thread waits on the FIFO and a worker spins: the log
    is silent and no byte moves, and the progress counters are FROZEN by the test (the spinner's
    run delay moves too, and the ticks are one counter read twice), so the waiter's own CPU
    reading (thread-group totals) is the only witness that moves. Both readers count their calls
    from the park acknowledgement and, at three patiences of polls, RELEASE the child by an event
    (a byte on its FIFO): it then exits 0 on its own. A tree read as hung over those polls would
    be ended with HUNG, so a frozen CPU reading fails here by the assertion. THE END IS AN EVENT
    TOO (R511 warm-03): after the release the run ends when the waiter sees the child exit, with
    no allowance of polls, so a starved host cannot turn the exit into a failure. MEASURED ALONE:
    a `cpu_seconds` that returns 0.0 is killed; a CPU reading never taken (None) reads as a gone
    tree and is killed by the H members, which expect HUNG.
    """
    log = tmp_path / "fx.log"
    polls = [0]
    with _parked(tmp_path) as parked:
        # ⚑ THE PROGRESS COUNTERS ARE FROZEN AND THE POLL COUNT RIDES BOTH READERS: the spinner's
        # run delay moves too and the ticks are one counter read twice (`hangwatch`), so the
        # waiter's own `cpu` reading (the real one) is the only witness left to move. Each reader
        # counts every call it gets, so a waiter that stops calling EITHER one (a mutant that never
        # reads the progress counters, or never the CPU) still reaches the release through the
        # other (measured: the counting rode `progress` alone and `the-tree-progress-is-not-read`
        # ran past 60 s).
        cpu = _paced(_after_a_tick(proctree.cpu_seconds), parked, polls)
        progress = _paced(_frozen_counters, parked, polls)
        watch = waiter.Watch(_POLL_S, _PATIENCE, cpu, progress)
        status = waiter.run(log, [*parked.argv, "spin"], timeout=math.inf, watch=watch)
    That(status).equals(0)
    holds(polls[0] >= _RELEASE_CALLS)


def _own_ticks(pid: int) -> int | None:
    """Read a process's CPU ticks from /proc itself, apart from the module under test.

    Returns:
        utime plus stime, thread-group totals; None once it is gone or a zombie.

    """
    try:
        stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
    except OSError:
        return None
    fields = stat.rpartition(")")[2].split()
    return None if fields[0] == "Z" else int(fields[11]) + int(fields[12])


def _after_a_tick(
    reader: Callable[[int], float | None], ticks: Callable[[int], int | None] = _own_ticks
) -> Callable[[int], float | None]:
    """Make each call of a CPU reader see more ticks than the call before it (W2632).

    ⚑ THE CADENCE IS AN EVENT, NOT A CLOCK: the call waits until `ticks` (by default `_own_ticks`)
    has passed what it was after the last reading, or the child is gone. The wait is on this test's
    own read, so a frozen `cpu_seconds` still answers the same value and is ended as HUNG.

    Returns:
        the reader, giving `reader`'s own answer.

    """
    seen = [-1]

    def read(pid: int) -> float | None:
        now = ticks(pid)
        while now is not None and now <= seen[0]:
            os.sched_yield()
            now = ticks(pid)
        value = reader(pid)
        after = ticks(pid)
        seen[0] = -1 if after is None else after
        return value

    return read


def test_the_tick_wait_asks_its_reader_only_once_the_ticks_have_moved() -> None:
    """W2632 forced interleaving: a starved child is a scripted tick count that stays put.

    The tick source answers 5,5,5,5,6,6 with no process, thread or clock. The first call reads at
    once; the second finds the ticks unmoved twice and asks its reader only after the 6, so the
    reader runs when 1 and then 5 ticks have been taken. A wait that is removed, or that lets an
    equal count pass, asks at 3. This does not show that the computing-thread test still wraps its
    CPU reader, nor that a real child's ticks advance.
    """
    script = iter([5, 5, 5, 5, 6, 6])
    taken: list[int] = []
    asked_at: list[int] = []

    def ticks(_pid: int) -> int:
        taken.append(next(script))
        return taken[-1]

    def reader(_pid: int) -> float:
        asked_at.append(len(taken))
        return 1.0

    read = _after_a_tick(reader, ticks)
    read(0)
    read(0)
    That(asked_at).equals([1, 5])


def _sleep_mark(pid: int, proc: Path = Path("/proc")) -> list[str]:
    status = (proc / str(pid) / "status").read_text(encoding="utf-8")
    wanted = ("State:", "voluntary_ctxt_switches:", "nonvoluntary_ctxt_switches:")
    return [line for line in status.splitlines() if line.startswith(wanted)]


@dataclass(frozen=True)
class _Look:
    """What one look at a child saw: its `syscall` file, its marks on both sides, its `wchan`."""

    syscall: str
    before: list[str]
    after: list[str]
    where: str


def _wchan_unreadable(look: _Look) -> bool:
    """Say whether a look proves that `wchan` cannot be read on this host.

    ⚑ A TASK THAT SAYS `S` IS NOT YET OFF THE CPU (W4513): the state is set to sleeping, and the
    switch counter is bumped, at the top of the scheduler, while the task still runs and `wchan`
    cannot unwind it, so State S with equal counts on both sides is also what a task about to sleep
    shows. The kernel's own answer to "is it off the CPU" is the `syscall` file, which waits until
    the task is descheduled and says `running` for one that is not asleep. A 0 counts only for a
    task asleep with the same counts on both sides of a bracket that holds the `syscall` read: a
    wake and a fresh sleep inside it bump the counter, so equal marks mean it stayed off the CPU.

    Returns:
        True when the task was off the CPU and asleep throughout and `wchan` still read 0.

    """
    asleep = any(line.startswith("State:\tS") for line in look.before) and look.before == look.after
    return asleep and look.syscall != "running" and look.where == "0"


def _waiting_in(pid: int, proc: Path = Path("/proc")) -> str:
    """Read where in the kernel a process waits, and fail at once if that cannot be read.

    ⚑ UNREADABLE IS AN OBSERVATION, NOT A TIMEOUT: `wchan` also answers 0 for a task that is still
    on the CPU, so the `syscall` file, which the kernel answers once the task is off the CPU, is
    read INSIDE the two marks, between them and before the `wchan` (W4513). Read before the first
    mark, it proves the task off the CPU only at that moment: a wake and a fresh sleep after it
    would leave both marks equal and `wchan` 0 on a task that is on the CPU again. No time bound.

    Returns:
        the wait channel's name, or 0 for a task not seen off the CPU and asleep throughout.

    """
    before = _sleep_mark(pid, proc)
    syscall = (proc / str(pid) / "syscall").read_text(encoding="utf-8").strip()
    where = (proc / str(pid) / "wchan").read_text(encoding="utf-8")
    seen = _Look(syscall, before, _sleep_mark(pid, proc), where)
    holds(not _wchan_unreadable(seen), "wchan cannot be read: a sleeping child off the CPU reads 0")
    return where


_ASLEEP = ["State:\tS (sleeping)", "voluntary_ctxt_switches:\t1", "nonvoluntary_ctxt_switches:\t24"]
_COUNT = "nonvoluntary_ctxt_switches:\t"
_BLOCKED = "247 0x1 0x20288f 0x7fff56d993f0 0x1000004 0x0 0x0 0x7fff56d99390 0x74a05cf479ea"


def test_a_task_that_says_asleep_but_is_running_reads_wchan_0_and_proves_nothing() -> None:
    """W4513 red arm: State S, equal switch counts and wchan 0 on a task that is not off the CPU.

    A task the scheduler is switching out has already set its state to sleeping and bumped its
    counter, and is still on the CPU, where `wchan` cannot unwind it; the `syscall` file says
    `running` for a task just woken. The reading the gate saw (four times in 400 runs, found by
    `/proc/<pid>/syscall` naming `waitid` a read later) is this one with the call named. The old
    inference took it for a host whose `wchan` cannot be read and failed the whole cheap phase.
    """
    look = _Look("running", _ASLEEP, _ASLEEP, "0")
    holds(
        not _wchan_unreadable(look), "a task still on the CPU is no proof that wchan is unreadable"
    )


def test_a_task_off_the_cpu_and_asleep_throughout_that_reads_wchan_0_is_an_unreadable_host() -> (
    None
):
    """W4513: a host that cannot read `wchan` still fails at once, on the reading that proves it."""
    holds(_wchan_unreadable(_Look(_BLOCKED, _ASLEEP, _ASLEEP, "0")))


def test_a_wchan_that_names_the_wait_or_a_task_that_ran_between_is_no_unreadable_host() -> None:
    """W4513: a name is a reading, and moved counters mean the task ran between the two marks."""
    moved = [*_ASLEEP[:2], "nonvoluntary_ctxt_switches:\t25"]
    running = ["State:\tR (running)", *_ASLEEP[1:]]
    holds(not _wchan_unreadable(_Look(_BLOCKED, _ASLEEP, _ASLEEP, "do_wait")))
    holds(not _wchan_unreadable(_Look(_BLOCKED, _ASLEEP, moved, "0")))
    holds(not _wchan_unreadable(_Look(_BLOCKED, running, running, "0")))


def test_the_syscall_file_is_read_between_the_two_marks_and_before_the_wchan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W4513 red arm: the `syscall` read, which waits for the task to leave the CPU, is inside.

    A planted `/proc` entry holds the three files; every read of one is recorded by name. The
    marks of `status` bracket the `syscall` and `wchan` reads, so equal marks mean no switch.
    """
    entry = tmp_path / "7"
    entry.mkdir()
    (entry / "syscall").write_text(_BLOCKED + "\n", encoding="utf-8")
    (entry / "status").write_text("\n".join(_ASLEEP) + "\n", encoding="utf-8")
    (entry / "wchan").write_text("do_wait", encoding="utf-8")
    real = Path.read_text
    reads: list[str] = []

    def recording(self: Path, encoding: str | None = None, errors: str | None = None) -> str:
        if self.parent == entry:
            reads.append(self.name)
        return real(self, encoding=encoding, errors=errors)

    monkeypatch.setattr(Path, "read_text", recording)
    That(_waiting_in(7, tmp_path)).equals("do_wait")
    That(reads).equals(["status", "syscall", "wchan", "status"])


def test_a_task_woken_and_asleep_again_after_the_syscall_read_is_no_unreadable_host(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W4513 red arm: the interleaving a `syscall` read before the first mark leaves open.

    The `syscall` read returns with the task off the CPU; then the task is woken, runs, and starts
    to sleep again, which sets State S and bumps the counter while it is on the CPU, where `wchan`
    reads 0. A planted entry bumps its counter when `syscall` is read. Read before the first mark,
    both marks carry the bumped count and the host looks unreadable; with the `syscall` read
    between them the marks differ, and the 0 is no proof.
    """
    entry = tmp_path / "7"
    entry.mkdir()
    for name in ("syscall", "status", "wchan"):
        (entry / name).write_text("", encoding="utf-8")
    real = Path.read_text
    switches = [24]

    def planted(self: Path, encoding: str | None = None, errors: str | None = None) -> str:
        if self.parent != entry:
            return real(self, encoding=encoding, errors=errors)
        if self.name == "syscall":
            switches[0] += 1
            return _BLOCKED
        if self.name == "wchan":
            return "0"
        return f"State:\tS (sleeping)\nvoluntary_ctxt_switches:\t1\n{_COUNT}{switches[0]}\n"

    monkeypatch.setattr(Path, "read_text", planted)
    That(_waiting_in(7, tmp_path)).equals("0")


def _state(pid: int) -> str:
    stat = Path(f"/proc/{pid}/stat").read_text(encoding="utf-8")
    return stat.rpartition(")")[2].split()[0]


def test_the_zombie_mode_acknowledges_only_after_its_child_has_exited(tmp_path: Path) -> None:
    """W2632 forced interleaving: the grandchild is held short of its exit by a gate FIFO.

    The parked child is started directly, without the waiter. While the gate is shut the parent
    must be waiting in the kernel (`wchan` reads do_wait) with nothing acknowledged; once the gate
    is written the acknowledgement arrives and the grandchild is already a zombie. A parent that
    does not wait for the exit acknowledges with the gate still shut and fails the first assertion.
    The loop ends on a state it observes, never on a time; on a host whose `wchan` cannot be read
    the test fails at once and says so.
    """
    gate = tmp_path / "gate"
    os.mkfifo(gate)
    gate_fd = os.open(gate, os.O_RDWR)
    with _parked(tmp_path) as parked, spawn([*parked.argv, "zombie-gated", str(gate)]) as child:
        try:
            while not (
                child.poll() is not None
                or parked.acknowledged()
                or _waiting_in(child.pid) == "do_wait"
            ):
                os.sched_yield()
            holds(not parked.acknowledged())
            That(_waiting_in(child.pid)).equals("do_wait")
            os.write(gate_fd, b"x")
            parked.started()
            children = Path(f"/proc/{child.pid}/task/{child.pid}/children")
            (grandchild,) = children.read_text(encoding="utf-8").split()
            That(_state(int(grandchild))).equals("Z")
        finally:
            # A grandchild still at the gate reads this byte and exits; leaving the block then
            # kills and reaps the parent.
            os.write(gate_fd, b"x")
    os.close(gate_fd)


def _frozen_counters(_pid: int) -> tuple[int, ...]:
    return (0, 0, 0, 0)


_RELEASE_CALLS = 6 * _PATIENCE  # three patiences of polls, two readers each


def _paced[T](reader: Callable[[int], T], parked: _Parked, polls: list[int]) -> Callable[[int], T]:
    """Wrap a reader so every call counts toward one shared release of the parked child.

    ⚑ THE START IS AN EVENT AND SO IS THE END (R511 warm-03): the count starts at the child's park
    acknowledgement; at `_RELEASE_CALLS` calls the child is RELEASED by an event (a byte on its
    FIFO) and exits 0 on its own, and the run ENDS WHEN THE WAITER SEES THAT EXIT, however many
    polls a starved host takes to let it happen. No allowance of polls follows the release, so no
    clock comes back as a count. A waiter that calls both readers once per poll reaches the
    release after three patiences of polls, one that calls only one after six, and a waiter that
    judges the tree HUNG instead ends the run with that status, which the test asserts against.

    Returns:
        the reader, giving `reader`'s own answer.

    """

    def read(pid: int) -> T:
        parked.started()
        polls[0] += 1
        if polls[0] == _RELEASE_CALLS:
            parked.release()
        return reader(pid)

    return read


def _one_counter_moves(
    parked: _Parked, index: int, polls: list[int]
) -> Callable[[int], tuple[int, ...]]:
    """Build a progress reader in which only counter `index` moves, one step per poll.

    It counts from the child's park acknowledgement and RELEASES the child by an event at three
    patiences. It never raises: the run ends when the waiter sees the child exit, however many
    polls a starved host takes (R511 warm-03), or with the HUNG status the test asserts against.

    Returns:
        the reader, answering four counters of which one equals the poll number and three are 0.

    """

    def moving(_pid: int) -> tuple[int, ...]:
        parked.started()
        polls[0] += 1
        if polls[0] == 3 * _PATIENCE:
            parked.release()
        return tuple(polls[0] if slot == index else 0 for slot in range(4))

    return moving


def test_each_progress_counter_alone_keeps_a_tree_the_waiter_watches(tmp_path: Path) -> None:
    """W2632 (R495 L-io-fault, L-run_delay, L-blkio, at the layer a real child cannot isolate).

    ⚑ WHICH LAYER, STATED: a real child cannot move the read-bytes, run-delay or blocked-io counter
    ALONE on a host whose filesystem, scheduler and delay accounting this test does not own (an
    io sum carries its own acknowledgement writes, a run delay moves with every spin, blkio reads 0
    unless task_delayacct=1), so the member reads the REAL waiter on a parked child with the CPU
    frozen and ONE of the four progress counters moving by a poll count, the other three frozen.
    The child is released by an event after three patiences and exits 0. A waiter whose step
    compares fewer than the four counters, or reads a counter into the wrong slot, ends the child
    as HUNG over those polls (a status the test asserts against); after the release the run ends
    when the waiter sees the child exit, with no allowance of polls (R511 warm-03). The
    crediting rule of each kernel counter is pinned in `proctree`'s fixture tests. No real-process
    test isolates the io call counters: the default-reader test moves run delay and ticks too.
    """
    for index in range(4):
        folder = tmp_path / str(index)
        folder.mkdir()
        polls = [0]
        with _parked(folder) as parked:
            reader = _one_counter_moves(parked, index, polls)
            watch = waiter.Watch(_POLL_S, _PATIENCE, _frozen, reader)
            argv = [*parked.argv, "spin"]
            status = waiter.run(folder / "fx.log", argv, timeout=math.inf, watch=watch)
        That(status).equals(0, str(index))
        holds(polls[0] >= 3 * _PATIENCE, str(index))


def test_a_slow_child_whose_cpu_advances_is_never_ended(tmp_path: Path) -> None:
    """The control: it outlasts the patience many times over, its CPU moves, it exits 0 itself."""
    log = tmp_path / "fx.log"
    status = waiter.run(log, _SLOW, timeout=math.inf, watch=_watch(_advancing))
    That(status).equals(0)
    That(commits.commit_state(log)).equals(commits.DONE)


def test_a_child_whose_log_keeps_growing_is_never_ended_though_its_cpu_is_frozen(
    tmp_path: Path,
) -> None:
    """Output alone is progress: every poll sees the log grown, however slowly the child runs."""
    log = tmp_path / "fx.log"
    status = waiter.run(log, _CHATTY, timeout=math.inf, watch=_watch(_grows_each_poll(log)))
    That(status).equals(0)
    Having(log.read_text(encoding="utf-8")).contains("19")


def test_a_child_far_slower_than_the_patience_is_still_not_ended_by_a_log_that_grows(
    tmp_path: Path,
) -> None:
    """W2632 forced interleaving: lines half a second apart, 2.5 times the patience window.

    The patience is four polls of 0.05 s (0.2 s). A host so loaded that every line arrives later
    than that would have read as a hang under the old cadence; here the gap is 2.5 times the whole
    window on purpose, and the verdict must not move: the poll waits for the growth event. The
    backstop is off, so no wall-clock bound can decide this either way.
    """
    log = tmp_path / "fx.log"
    slow = [
        sys.executable,
        "-c",
        "import time\nfor i in range(3):\n    print(i, flush=True)\n    time.sleep(0.5)\n",
    ]
    status = waiter.run(log, slow, timeout=math.inf, watch=_watch(_grows_each_poll(log)))
    That(status).equals(0)
    Having(log.read_text(encoding="utf-8")).contains("2")


def test_a_child_the_host_starves_is_not_ended_while_its_run_delay_advances(
    tmp_path: Path,
) -> None:
    """W2632 (R411, R457 cold-21): a frozen CPU, no output and a run delay that keeps rising.

    ⚑ LOAD IS ANY COUNTER MOVING, WHATEVER THE STATE (github-82, 2026-11-25, widened 2026-11-27):
    the injected progress reader raises the run delay on each of ten times the patience in polls
    and then freezes. The child is PARKED, so it never ends by itself and its lifetime is no part
    of the result (a 20 s sleeping child decided the first draft: a reader held at poll 11 until
    the child exited gave status 0, not 125). It is ended only after the counter stops, at the
    patience, and the reader counts its own polls, so no clock decides it. The backstop is off.
    """
    log = tmp_path / "fx.log"
    polls: list[int] = []

    def counted(_pid: int) -> tuple[int, ...]:
        polls.append(1)
        return (0, 0, min(len(polls), _PATIENCE * 10), 0)

    progress = _counted(counted, _always, _PATIENCE * 10 + _AFTER_PARK)

    with _parked(tmp_path) as parked:
        watch = waiter.Watch(_POLL_S, _PATIENCE, _frozen, progress)
        status = waiter.run(log, parked.argv, timeout=math.inf, watch=watch)
    That(status).equals(waiter.HUNG)
    holds(len(polls) >= _PATIENCE * 10 + _PATIENCE)


def test_the_waiters_default_progress_reader_keeps_a_poked_child_while_it_is_poked(
    tmp_path: Path,
) -> None:
    """W2632 (R457 cold-17): the DEFAULT reader of `Watch`, on a real child, at the waiter.

    ⚑ PINNED AT THE LAYER THAT CONSUMES IT: `Watch.progress` defaults to `proctree.progress`, and a
    test that injects every reader, or that pins `proctree`'s own default, leaves the waiter's
    wiring free to be disconnected (`lambda _pid: (0, 0, 0, 0)` survived every waiter test). Here
    `Watch` is built with its default reader, the CPU reader is frozen and the log never grows, and
    the child is poked by the CPU reader, once per poll, for a counted number of polls: each poke
    makes it write to /dev/null and acknowledge BEFORE the poll's progress reading, so the poll
    sees a counter move whatever the scheduler does. A poke moves the child's io counters, its run
    delay and its ticks together: this test does not isolate any one of them. The child is ended
    only after the pokes stop. A disconnected reader ends it at the patience, with most pokes
    unsent.
    """
    log = tmp_path / "fx.log"
    sent = [0]
    with _parked(tmp_path) as parked:

        def cpu(_pid: int) -> float:
            if sent[0] < _SIGNALS:
                sent[0] += 1
                parked.poke()
            return 1.0

        # ⚑ THE DEFAULT IS WRAPPED, NOT REPLACED: `Watch.progress` read off the class IS the default
        # reader, so a mutant that disconnects it is still the function under test, and the wrapper
        # counts every poll even for a mutant that stops calling `cpu` (the count rides `progress`).
        limit = _SIGNALS + _AFTER_PARK
        bounded_cpu = _counted(cpu, parked.started, limit)
        bounded_progress = _counted(waiter.Watch.progress, parked.started, limit)
        watch = waiter.Watch(_POLL_S, _PATIENCE, bounded_cpu, bounded_progress)
        status = waiter.run(log, parked.argv, timeout=math.inf, watch=watch)
    That(status).equals(waiter.HUNG)
    That(sent[0]).equals(_SIGNALS)


def test_the_watch_defaults_are_the_real_readers_and_the_declared_poll() -> None:
    """W2632 (R495, R490 -16): each witness is pinned at the layer that consumes it, by identity.

    ⚑ A FROZEN DEFAULT SURVIVED EVERY WAITER TEST: `Watch.cpu` returning a constant changed no
    verdict, because every test injected its own reader. `Watch` read off the class IS its default,
    so the readers are the real `proctree` ones (the CPU ticks and the progress counters), the
    poll is the module's declared constant and the patience is `hangwatch`'s declared one. A
    default replaced by a frozen function, or a patience of one, fails here and not by a runner's
    stillness verdict.
    """
    That(waiter.Watch.cpu).is_same(proctree.cpu_seconds)
    That(waiter.Watch.progress).is_same(proctree.progress)
    That(waiter.Watch.patience).equals(_DECLARED_PATIENCE)
    That(waiter.Watch.poll_s).equals(_DECLARED_POLL_S)


_SIGKILL = 9


def _marked(marker: str) -> list[int]:
    """List the live processes whose command line carries `marker`, ending each one it finds.

    Returns:
        their pids; empty when the waiter ended the tree it was watching.

    """
    found = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            line = (entry / "cmdline").read_bytes()
        except OSError:
            continue
        if marker.encode() in line and int(entry.name) != os.getpid():
            found.append(int(entry.name))
            with contextlib.suppress(ProcessLookupError):
                os.kill(int(entry.name), _SIGKILL)
    return found


def test_the_backstop_still_ends_a_child_that_always_looks_busy(tmp_path: Path) -> None:
    """A runaway that always looks busy is bounded by the one wall-clock backstop, rc 124.

    ⚑ AND THE BACKSTOP ENDS THE TREE (R490, `timeout-leaves-the-tree`): the child carries a marker
    in its command line and, once the waiter has returned, no live process may carry it. A waiter
    that records TIMED_OUT and walks away leaves the sleeper running; the probe ends it so the
    suite leaves nothing behind, and the assertion names it. The marker names this process, because
    the probe kills what it finds and `tmp_path.name` is the same in every concurrent run.
    """
    log = tmp_path / "fx.log"
    marker = f"w2632-backstop-{os.getpid()}-{tmp_path.name}"
    argv = [*_SILENT, marker]
    status = waiter.run(log, argv, timeout=_SHORT_BACKSTOP, watch=_watch(_advancing))
    That(status).equals(waiter.TIMED_OUT)
    Having(log.read_text(encoding="utf-8")).contains("timed out")
    That(_marked(marker)).equals([])
