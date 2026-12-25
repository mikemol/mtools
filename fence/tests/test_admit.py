# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The admission semaphore: ledger, gc, verdict and keyway — then the file, the wait, the race.

⚑ THE FIRST ARMS ARE A SNAPSHOT AND A VERDICT — no lock, no clock, no second process. The later ones
use a real ledger file and real forked processes, because two of the letter's properties exist only
between processes: the claim race has one winner, and a killed holder is reaped before it is
believed. ⚑ `fork` IN A THREADED PROCESS DRAWS A DeprecationWarning; the children only lock, read
and write, and the warning is left visible rather than filtered.
"""

from __future__ import annotations

import os
import signal
from typing import TYPE_CHECKING

import pytest
from mikemol.expect import Having, That, holds, needed

from mikemol.fence import admit

if TYPE_CHECKING:
    from pathlib import Path

_TOTAL = 512

# The default total's ceiling, as the letter states it: 8 GiB.
_CEILING_MB = 8192

# Spelled out rather than read from `admit`, so this module still imports where the name is absent.
_PARENT_VAR = "MEMBUDGET_PARENT"


@pytest.fixture()
def top_level(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run every arm as a top-level lease, whatever `membudget` the suite itself runs under.

    ⚑ A REQUEST NOW INHERITS `MEMBUDGET_PARENT`; under a real `membudget run` that names a lease in
    the HOST ledger, which no arm's temporary ledger holds — every request would be PARENT_GONE.
    ⚑ DECLARED FOR THE MODULE BY `pytestmark`, NOT `autouse`: the scope is written where it applies.
    """
    monkeypatch.delenv(_PARENT_VAR, raising=False)


pytestmark = pytest.mark.usefixtures("top_level")


def _lease(
    lease_id: str, mb: int, *, owner: str = "1:1", parent: str = admit.NO_PARENT, label: str = "run"
) -> admit.Lease:
    """Return a lease with defaults for the fields an arm does not care about.

    Returns:
        the lease.

    """
    return admit.Lease(lease_id, mb, owner, 0, parent, label)


def _ledger(*leases: admit.Lease, total: int | None = _TOTAL) -> admit.Ledger:
    """Return a snapshot holding `leases` under `total`.

    Returns:
        the snapshot.

    """
    return admit.Ledger(total, leases, total_lines=0 if total is None else 1)


# --- the ledger text ---


def test_a_ledger_round_trips_through_its_text() -> None:
    """Rendering then parsing yields the same snapshot, a spaced label included."""
    snap = _ledger(_lease("a", 100, label="claim:path:/x y"), _lease("b", 20, parent="a"))
    That(admit.parse(snap.render())).equals(snap)


def test_a_waiter_round_trips_after_the_leases() -> None:
    """A WAIT line parses as a waiter, not an extra, and renders back after the leases.

    ⚑ THE CONTROL IS `extra == ()`: a WAIT line kept verbatim as an unknown kind would also
    round-trip, and would leave head-of-line admission nothing to read.
    """
    text = "TOTAL_MB 512\nWAIT t1 64 2:2 5 - claim:x y\nLEASE a 10 1:1 0 - run\n"
    snap = admit.parse(text)
    That(snap.waiters).equals((admit.Waiter("t1", 64, "2:2", 5, admit.NO_PARENT, "claim:x y"),))
    That(snap.extra).equals(())
    That(snap.render()).equals(
        "TOTAL_MB 512\nLEASE a 10 1:1 0 - run\nWAIT t1 64 2:2 5 - claim:x y\n"
    )


def test_a_waiter_reserves_no_budget() -> None:
    """A waiter is in line, not holding: `used` counts leases only."""
    snap = admit.parse("TOTAL_MB 512\nWAIT t1 400 2:2 5 - run\nLEASE a 10 1:1 0 - run\n")
    That(snap.used).equals(snap.leases[0].mb)


def test_a_torn_line_is_skipped_not_fatal() -> None:
    """A malformed lease reads as absent; its well-formed neighbour is kept.

    ⚑ THE CONTROL IS THE KEPT NEIGHBOUR — an empty parse cannot pass this arm.
    """
    snap = admit.parse("TOTAL_MB 512\nLEASE a notanumber 1:1 0 - run\nLEASE b 10 1:1 0 - run\n")
    That([lease.lease_id for lease in snap.leases]).equals(["b"])


def test_a_ledger_with_no_total_parses_as_none() -> None:
    """No TOTAL_MB line is None — distinct from a total of zero."""
    That(admit.parse("LEASE b 10 1:1 0 - run\n").total_mb).is_same(None)


# --- the verdict table ---


def test_a_request_over_the_total_is_impossible_not_blocked() -> None:
    """`mb > TOTAL_MB` refuses at once — waiting cannot make it fit."""
    verdict = admit.decide(admit.Request(_TOTAL + 1), _ledger())
    That(verdict).is_same(admit.Verdict.IMPOSSIBLE)
    That(admit.exit_code(verdict)).equals(admit.EXIT_REFUSED)


def test_requests_that_fit_are_admitted() -> None:
    """Two leases summing to the total leave room for neither more nor less."""
    snap = _ledger(_lease("a", 256))
    That(admit.decide(admit.Request(256), snap)).is_same(admit.Verdict.ADMIT)


def test_a_request_over_the_free_budget_blocks() -> None:
    """Over free but under total is BLOCK — a wait, not a refusal."""
    verdict = admit.decide(admit.Request(20), _ledger(_lease("a", _TOTAL - 10)))
    That(verdict).is_same(admit.Verdict.BLOCK)
    That(admit.exit_code(verdict)).is_same(None)


def test_nesting_is_disjoint_so_an_inner_lease_counts_in_full() -> None:
    """Outer 256 plus inner 256 holds 512, not 256 — a child draws from the global pool."""
    snap = _ledger(_lease("outer", 256), _lease("inner", 256, parent="outer"))
    That(snap.used).equals(2 * 256)


def test_an_oversubscribed_tree_blocks_rather_than_deadlocking_or_refusing() -> None:
    """TOTAL 512 with outer 384: an inner 256 under it BLOCKS."""
    verdict = admit.decide(admit.Request(256, parent="outer"), _ledger(_lease("outer", 384)))
    That(verdict).is_same(admit.Verdict.BLOCK)


def test_a_vanished_parent_is_refused() -> None:
    """A parent no longer in the ledger refuses with the ledger code.

    ⚑ THE CONTROL: the same request under a present parent is not refused for that.
    """
    snap = _ledger(_lease("outer", 10))
    That(admit.decide(admit.Request(10, parent="gone"), snap)).is_same(admit.Verdict.PARENT_GONE)
    That(admit.decide(admit.Request(10, parent="outer"), snap)).is_same(admit.Verdict.ADMIT)


def test_a_ledger_with_no_total_is_refused_before_anything_else() -> None:
    """No TOTAL_MB refuses with the ledger code, even for an impossible request."""
    verdict = admit.decide(admit.Request(10**9), _ledger(total=None))
    That(verdict).is_same(admit.Verdict.NO_TOTAL)
    That(admit.exit_code(verdict)).equals(admit.EXIT_LEDGER)


def test_a_claim_needs_no_capacity() -> None:
    """`mb=0` with a claim is a first-class request, admitted with the budget exhausted."""
    snap = _ledger(_lease("a", _TOTAL))
    That(admit.decide(admit.Request(0, label="claim:x"), snap)).is_same(admit.Verdict.ADMIT)


def test_a_held_claim_excludes_only_its_own_tag() -> None:
    """`claim:x` held: another `claim:x` is CLAIMED, `claim:y` is admitted."""
    snap = _ledger(_lease("a", 0, label="claim:x"))
    held = admit.decide(admit.Request(0, label="claim:x"), snap)
    That(held).is_same(admit.Verdict.CLAIMED)
    # ⚑ A HELD CLAIM IS A DEFERRAL, NOT A REFUSAL: `a-held-claim-is-a-refusal` swaps the codes and
    # the verdict above does not notice (W2340).
    That(admit.exit_code(held)).equals(admit.EXIT_DEFERRED)
    That(admit.decide(admit.Request(0, label="claim:y"), snap)).is_same(admit.Verdict.ADMIT)


# --- gc ---


def test_gc_drops_a_dead_owner_and_keeps_a_live_one() -> None:
    """A dead owner's lease goes; a live owner's stays."""
    snap = _ledger(_lease("dead", 10, owner="d:1"), _lease("live", 10, owner="l:1"))
    kept = admit.gc(snap, lambda owner: owner == "l:1")
    That([lease.lease_id for lease in kept.leases]).equals(["live"])


def test_gc_cascades_to_the_orphans_of_a_dead_parent() -> None:
    """Parent P dead, child L alive under P, grandchild alive under L: all three go."""
    snap = _ledger(
        _lease("P", 10, owner="d:1"),
        _lease("L", 10, owner="l:1", parent="P"),
        _lease("G", 10, owner="l:1", parent="L"),
    )
    That(admit.gc(snap, lambda owner: owner == "l:1").leases).equals(())


def test_gc_with_nothing_dead_returns_the_same_snapshot() -> None:
    """Nothing dead is the SAME object — the caller's signal to skip the rewrite.

    ⚑ THE CONTROL: with one owner dead, a different snapshot comes back.
    """
    snap = _ledger(_lease("a", 10, owner="l:1"))
    That(admit.gc(snap, lambda _owner: True)).is_same(snap)
    That(admit.gc(snap, lambda _owner: False)).not_same(snap)


def test_gc_drops_a_dead_waiter_and_keeps_a_live_one() -> None:
    """A dead owner's WAIT line goes, so it cannot hold the head of the line forever."""
    snap = admit.parse("WAIT dead 10 d:1 0 - run\nWAIT live 10 l:1 1 - run\n")
    kept = admit.gc(snap, lambda owner: owner == "l:1")
    That([waiter.ticket for waiter in kept.waiters]).equals(["live"])


def test_gc_with_only_a_dead_waiter_is_a_new_snapshot() -> None:
    """A dropped waiter alone is a change — the caller must rewrite, or the dead line stays."""
    snap = admit.parse("WAIT dead 10 d:1 0 - run\n")
    That(admit.gc(snap, lambda _owner: False)).not_same(snap)
    That(admit.gc(snap, lambda _owner: True)).is_same(snap)


# --- owner liveness ---


def test_this_process_is_alive_by_its_own_identity() -> None:
    """`owner_of(own pid)` reads as alive — the T-arm for the pid:starttime identity."""
    needed(admit.alive(admit.owner_of(os.getpid())))


def test_a_live_pid_with_the_wrong_starttime_is_dead() -> None:
    """PID reuse: this pid with a start time it never had counts as dead."""
    holds(not admit.alive(f"{os.getpid()}:0"))


def test_a_comm_with_spaces_and_parens_does_not_shift_the_fields(tmp_path: Path) -> None:
    """Fields are counted from the LAST `)`, so a comm like `a) b (c` reads field 22 correctly."""
    stat = tmp_path / "7" / "stat"
    stat.parent.mkdir()
    fields = " ".join(str(n) for n in range(3, 30))
    stat.write_text(f"7 (a) b (c) {fields}\n", encoding="utf-8")
    That(admit.starttime(7, str(tmp_path))).equals("22")


# --- the keyway (held OPEN in the letter; these pin the design it proposes) ---


def test_path_claims_compare_by_realpath() -> None:
    """`claim:path:/a/b` and `claim:path:/a/b/` are one claim."""
    That(admit.claim_key("claim:path:/a/b")).equals(admit.claim_key("claim:path:/a/b/"))


def test_label_claims_are_never_realpathed() -> None:
    """`claim:label://x:y` stays a label; `//x` and `//x:x` are one target.

    ⚑ THE CONTROL: a different target in the same package is a different claim.
    """
    key = admit.claim_key("claim:label://x:y")
    That(key).equals(admit.ClaimKey(admit.Kind.LABEL, "//x:y"))
    That(admit.claim_key("claim:label://x")).equals(admit.claim_key("claim:label://x:x"))
    That(admit.claim_key("claim:label://x:z")).not_equals(key)


def test_bare_claims_stay_byte_compared() -> None:
    """Bare `claim:a/b` and `claim:a/b/` BOTH acquire — the documented uncomparable fallback."""
    snap = _ledger(_lease("a", 0, label="claim:a/b"))
    That(admit.decide(admit.Request(0, label="claim:a/b/"), snap)).is_same(admit.Verdict.ADMIT)


def test_a_label_without_the_claim_prefix_claims_nothing() -> None:
    """An ordinary label is not a claim."""
    That(admit.claim_key("run")).is_same(None)


# --- the load gate ---


@pytest.mark.parametrize(
    ("load", "ok"),
    [
        ((1.0, 1.0, 1.0), True),
        ((9.0, 1.0, 1.0), False),
        ((1.0, 9.0, 9.0), False),
        ((1.0, 9.0, 1.0), True),
    ],
)
def test_the_load_gate_needs_both_conjuncts(load: tuple[float, float, float], *, ok: bool) -> None:
    """Proceed only if load1 AND min(load5, load15) are under nproc x maxload."""
    That(admit.load_ok(load, nproc=4, maxload=1.0)).is_same(ok)


def test_a_zero_maxload_disables_the_load_gate() -> None:
    """`maxload=0` admits under any load."""
    needed(admit.load_ok((1e6, 1e6, 1e6), nproc=1, maxload=0))


# --- the effectful half: a real ledger file, real processes ---


def _store(tmp_path: Path, total: int = _TOTAL) -> admit.Store:
    """Return a ledger under `tmp_path` declaring `total`.

    Returns:
        the store.

    """
    store = admit.Store(tmp_path / "ledger")
    admit.init(store, total)
    return store


_NOBLOCK = admit.Waiting(noblock=True)

# ⚑⚑ A HOST WITH NO LOAD, FOR EVERY ARM THAT IS NOT ABOUT LOAD. The default `Host` reads the real
# `os.getloadavg`, so on a busy box (measured 2026-09-23: load5/15 ~512-555 over a 24*10 ceiling)
# an arm about release, nesting or the parent export BLOCKED on the machine, not on its subject —
# a hang, not a failure. The load-gate arms inject their own busy host and keep testing the gate.
_QUIET = admit.Host(loadavg=lambda: (0.0, 0.0, 0.0))


def _spawn(store: admit.Store, request: admit.Request, release: tuple[int, int]) -> tuple[int, int]:
    """Fork a process that tries to lease `request` without waiting, then holds until released.

    The child writes `h` once it holds the lease, or `r` when refused; it holds until the release
    pipe's read end is readable (EOF included), then releases and exits with 0, or with the
    refusal's code.

    ⚑ THE CHILD CLOSES ITS COPY OF THE RELEASE WRITE END. A forked child inherits every descriptor,
    so without this the parent closing its own copy never delivers EOF: each child holds the pipe
    open for itself and waits forever. Measured — the first run of the claim race hung.

    Returns:
        the child's pid and the read end of its ready pipe.

    """
    release_r, release_w = release
    ready_r, ready_w = os.pipe()
    pid = os.fork()
    if pid == 0:
        os.close(release_w)
        code = 0
        try:
            lease = admit.acquire(store, request, _NOBLOCK, host=_QUIET)
            os.write(ready_w, b"h")
            os.read(release_r, 1)
            admit.release(store, lease)
        except admit.RefusedError as err:
            code = err.code
            os.write(ready_w, b"r")
        os._exit(code)
    os.close(ready_w)
    return pid, ready_r


def _exit_status(pid: int) -> int:
    """Wait for a forked child and return its exit code.

    Returns:
        the exit code.

    """
    _pid, status = os.waitpid(pid, 0)
    return os.waitstatus_to_exitcode(status)


def test_init_declares_the_total_once(tmp_path: Path) -> None:
    """The first init writes TOTAL_MB; a second does not resize the shared pool."""
    store = admit.Store(tmp_path / "ledger")
    needed(admit.init(store, _TOTAL))
    holds(not admit.init(store, 1))
    That(store.read().total_mb).equals(_TOTAL)


def test_the_default_total_is_seventy_percent_capped_at_eight_gib(tmp_path: Path) -> None:
    """`min(70% MemTotal, 8192)`: a small host gets 70%, a large one the cap."""
    small, large = tmp_path / "small", tmp_path / "large"
    small.write_text("MemTotal:        1048576 kB\n", encoding="utf-8")
    large.write_text("MemTotal:      134217728 kB\n", encoding="utf-8")
    That(admit.default_total_mb(small)).equals(int(1024 * 0.7))
    That(admit.default_total_mb(large)).equals(_CEILING_MB)


def test_a_lease_is_released_when_its_block_exits(tmp_path: Path) -> None:
    """Inside `admit` the lease is in the ledger; after it, it is gone."""
    store = _store(tmp_path)
    with admit.admit(store, admit.Request(100), host=_QUIET) as lease:
        That([item.lease_id for item in store.read().leases]).equals([lease.lease_id])
    That(store.read().leases).equals(())


def test_an_impossible_request_is_refused_without_waiting(tmp_path: Path) -> None:
    """`mb > TOTAL_MB` raises at once, with no NOBLOCK and no sleep."""
    slept: list[float] = []
    host = admit.Host(sleep=slept.append)
    with pytest.raises(admit.RefusedError) as err:
        admit.acquire(_store(tmp_path), admit.Request(_TOTAL + 1), host=host)
    That(err.value.verdict).is_same(admit.Verdict.IMPOSSIBLE)
    holds(not slept)


def test_noblock_refuses_a_request_that_would_wait(tmp_path: Path) -> None:
    """Held TOTAL-10: a second request for 20 with NOBLOCK exits 3 at once.

    ⚑ THE CONTROL: the same request for 10 is admitted beside the holder.
    """
    store = _store(tmp_path)
    with admit.admit(store, admit.Request(_TOTAL - 20), host=_QUIET):
        with pytest.raises(admit.RefusedError) as err:
            admit.acquire(store, admit.Request(30), _NOBLOCK, host=_QUIET)
        That(err.value.code).equals(admit.EXIT_DEFERRED)
        with admit.admit(store, admit.Request(10), _NOBLOCK, host=_QUIET):
            pass


def test_a_timeout_gives_up_with_the_refused_code(tmp_path: Path) -> None:
    """TIMEOUT: a blocked request gives up with 3 soon after its bound, not later.

    ⚑ ON VIRTUAL TIME. The clock moves only when the loop sleeps, so the assertion is about the
    loop's own arithmetic (it gave up at the bound, and within one poll of it) and not about how
    busy the box was. The wallclock form of this arm read 3.45 s against its 3 s bound while other
    builds ran (the mtools gate refused a commit on it, 2026-10-06).
    """
    store = _store(tmp_path)
    timeout_s = 0.3
    poll_max_s = 0.1
    waiting = admit.Waiting(timeout_s=timeout_s, poll_start_s=0.05, poll_max_s=poll_max_s)
    now = [0.0]

    def advance(seconds: float) -> None:
        now[0] += seconds

    host = admit.Host(loadavg=lambda: (0.0, 0.0, 0.0), clock=lambda: now[0], sleep=advance)
    with (
        admit.admit(store, admit.Request(_TOTAL), host=_QUIET),
        pytest.raises(admit.RefusedError) as err,
    ):
        admit.acquire(store, admit.Request(1), waiting, host=host)
    That(err.value.code).equals(admit.EXIT_DEFERRED)
    holds(timeout_s <= now[0] <= timeout_s + poll_max_s)


def test_a_blocked_request_proceeds_after_the_holder_releases(tmp_path: Path) -> None:
    """A holds TOTAL-10, B asks 20 and BLOCKS; A releases during B's wait; B is admitted.

    ⚑ THE WAIT IS ASSERTED, not assumed: B's injected sleep is where A releases, so B can only be
    admitted after sleeping at least once.
    """
    store = _store(tmp_path)
    holder = admit.acquire(store, admit.Request(_TOTAL - 10), host=_QUIET)
    slept: list[float] = []

    def release_then_sleep(seconds: float) -> None:
        slept.append(seconds)
        admit.release(store, holder)

    host = admit.Host(loadavg=_QUIET.loadavg, sleep=release_then_sleep, announce=lambda _msg: None)
    lease = admit.acquire(store, admit.Request(20), host=host)
    needed(slept)
    That([item.lease_id for item in store.read().leases]).equals([lease.lease_id])


_HEAD_MB = 100


def _plant_live_waiter(store: admit.Store, mb: int = _HEAD_MB) -> None:
    """Append a WAIT line owned by THIS process, so gc believes it — a live earlier arrival."""
    owner = admit.owner_of(os.getpid())
    with store.locked():
        store.append(admit.Waiter("head", mb, owner, 0, admit.NO_PARENT, "earlier"))


def test_a_later_smaller_request_waits_behind_an_earlier_larger_one(tmp_path: Path) -> None:
    """With a live waiter queued, a request that fits right now is still refused under NOBLOCK.

    ⚑ THE CONTROL: the same request, once the waiter's line is gone, is admitted — so the refusal
    is the queue's, not the budget's.
    """
    store = _store(tmp_path)
    _plant_live_waiter(store)
    with pytest.raises(admit.RefusedError) as err:
        admit.acquire(store, admit.Request(5), _NOBLOCK, host=_QUIET)
    Having(str(err.value)).contains("QUEUED")
    admit.reap(store, lambda _owner: False)
    admit.release(store, admit.acquire(store, admit.Request(5), _NOBLOCK, host=_QUIET))


def test_a_nested_request_is_not_held_behind_the_head(tmp_path: Path) -> None:
    """A request under a live parent lease passes a queued head: holding it back would deadlock.

    ⚑ THE CONTROL is the top-level arm above: the same queue refuses a request with no parent.
    """
    store = _store(tmp_path)
    parent = admit.acquire(store, admit.Request(10, parent=admit.NO_PARENT), host=_QUIET)
    _plant_live_waiter(store)
    child = admit.acquire(store, admit.Request(5, parent=parent.lease_id), _NOBLOCK, host=_QUIET)
    That(child.parent).equals(parent.lease_id)


def test_a_waiter_s_line_leaves_in_the_same_write_as_its_lease(tmp_path: Path) -> None:
    """A blocked request queues a WAIT line while it waits, and holds a lease with no line after.

    ⚑ THE LINE IS ASSERTED DURING THE WAIT, in the injected sleep, so an implementation that
    never queued cannot pass by leaving nothing behind.
    """
    store = _store(tmp_path)
    holder = admit.acquire(store, admit.Request(_TOTAL - 10), host=_QUIET)
    seen: list[int] = []

    def look_then_release(_seconds: float) -> None:
        seen.append(len(store.read().waiters))
        admit.release(store, holder)

    host = admit.Host(loadavg=_QUIET.loadavg, sleep=look_then_release, announce=lambda _msg: None)
    lease = admit.acquire(store, admit.Request(20), host=host)
    That(seen).equals([1])
    snap = store.read()
    That(snap.waiters).equals(())
    That([item.lease_id for item in snap.leases]).equals([lease.lease_id])


def test_a_timeout_removes_its_own_wait_line(tmp_path: Path) -> None:
    """A request that gives up leaves no WAIT line — a stale one would hold the head forever.

    ⚑ THE CONTROL: the line existed while it waited.
    ⚑ ON VIRTUAL TIME (W805): the clock moves only when the loop sleeps, so how long the box took
    to run the loop cannot change what is asserted; the arm used to sleep for real.
    """
    store = _store(tmp_path)
    seen: list[int] = []
    now = [0.0]

    def look(seconds: float) -> None:
        seen.append(len(store.read().waiters))
        now[0] += seconds

    host = admit.Host(
        loadavg=_QUIET.loadavg, clock=lambda: now[0], sleep=look, announce=lambda _msg: None
    )
    waiting = admit.Waiting(timeout_s=0.2, poll_start_s=0.05, poll_max_s=0.05)
    # ⚑ `acquire`, NOT `admit`: `admit` exports its lease as MEMBUDGET_PARENT, which would make the
    # waiter NESTED — and a nested request never queues. Measured: the first draft saw no WAIT line.
    admit.acquire(store, admit.Request(_TOTAL), host=_QUIET)
    with pytest.raises(admit.RefusedError):
        admit.acquire(store, admit.Request(1, parent=admit.NO_PARENT), waiting, host=host)
    seen = needed(seen)
    That(set(seen)).equals({1})
    That(store.read().waiters).equals(())


def test_a_high_load_holds_a_start_back_and_zero_maxload_lets_it_through(tmp_path: Path) -> None:
    """Load over the ceiling with NOBLOCK is 3; the same load with `maxload=0` is admitted."""
    store = _store(tmp_path)
    busy = admit.Host(loadavg=lambda: (1e6, 1e6, 1e6), nproc=1)
    with pytest.raises(admit.RefusedError):
        admit.acquire(store, admit.Request(1), _NOBLOCK, busy)
    with admit.admit(store, admit.Request(1), admit.Waiting(noblock=True, maxload=0), busy):
        pass


def test_two_racing_claims_admit_exactly_one(tmp_path: Path) -> None:
    """Two processes claim `claim:x` at once: one holds (0), the other is refused (3).

    ⚑ THE RE-CHECK UNDER THE LOCK IS WHAT THIS PINS — both may pass the lock-free read.
    """
    store = _store(tmp_path)
    release = os.pipe()
    request = admit.Request(0, label="claim:x")
    children = [_spawn(store, request, release) for _ in range(2)]
    marks = sorted(os.read(ready_r, 1) for _pid, ready_r in children)
    os.close(release[1])
    codes = sorted(_exit_status(pid) for pid, _ready_r in children)
    That(marks).equals([b"h", b"r"])
    That(codes).equals([0, admit.EXIT_DEFERRED])


def test_a_killed_holder_is_reaped_before_it_is_believed(tmp_path: Path) -> None:
    """A SIGKILLed holder's lease is reaped by the next contender, not waited on.

    Holder H leases 400 of 512 and is SIGKILLed; its lease is STILL in the ledger; contender C asks
    400 without waiting, reaps H, and is admitted.

    ⚑⚑ THE LEDGER IS READ RAW BETWEEN THE KILL AND THE CONTENDER — a reading that gc'd would
    remove the lease itself and C would never reach the reap branch this arm exists to test.
    """
    store = _store(tmp_path)
    release = os.pipe()
    pid, ready_r = _spawn(store, admit.Request(400), release)
    That(os.read(ready_r, 1)).equals(b"h")
    os.kill(pid, signal.SIGKILL)
    os.waitpid(pid, 0)
    That([lease.mb for lease in admit.parse(store.path.read_text(encoding="utf-8")).leases]).equals(
        [400]
    )
    with admit.admit(store, admit.Request(400), _NOBLOCK, host=_QUIET):
        pass


def test_a_reap_with_nothing_dead_leaves_the_file_untouched(tmp_path: Path) -> None:
    """Nothing dead: no rewrite, so the inode is unchanged. ⚑ THE CONTROL: a dead lease DOES."""
    store = _store(tmp_path)
    with admit.admit(store, admit.Request(10), host=_QUIET):
        before = store.path.stat().st_ino
        admit.reap(store)
        That(store.path.stat().st_ino).equals(before)
        admit.reap(store, lambda _owner: False)
        That(store.path.stat().st_ino).not_equals(before)


def test_the_lock_is_acquired_within_its_bound_or_refused(tmp_path: Path) -> None:
    """A held lock makes a second acquire raise after its bound, not wait forever."""
    store = _store(tmp_path)
    impatient = admit.Store(store.path, lock_timeout_s=0.2)
    with store.locked(), pytest.raises(admit.LockTimeoutError), impatient.locked():
        pass


# --- a ledger that declares its total twice ---

_TWO_TOTALS = "TOTAL_MB 512\nTOTAL_MB 1024\n"


def test_a_ledger_with_two_totals_is_refused_not_resolved() -> None:
    """Two TOTAL_MB lines refuse with the ledger code — neither line is picked.

    ⚑ THE CONTROL: the same request against one total is admitted.
    """
    verdict = admit.decide(admit.Request(10), admit.parse(_TWO_TOTALS))
    That(verdict).is_same(admit.Verdict.AMBIGUOUS_TOTAL)
    That(admit.exit_code(verdict)).equals(admit.EXIT_LEDGER)
    That(admit.decide(admit.Request(10), admit.parse("TOTAL_MB 512\n"))).is_same(
        admit.Verdict.ADMIT
    )


def test_a_malformed_second_total_still_counts() -> None:
    """A second TOTAL_MB that does not parse is still a second claim about the pool's size."""
    needed(admit.parse("TOTAL_MB 512\nTOTAL_MB lots\n").ambiguous)
    holds(not admit.parse("TOTAL_MB 512\n").ambiguous)


def test_an_ambiguous_ledger_is_never_rewritten(tmp_path: Path) -> None:
    """Gc over two totals and a dead lease leaves the file byte-for-byte — no silent repair.

    ⚑ THE CONTROL: the same dead lease under ONE total is reaped.
    """
    dead = "LEASE x 10 1:0 0 - run\n"
    store = admit.Store(tmp_path / "ledger")
    store.path.write_text(_TWO_TOTALS + dead, encoding="utf-8")
    admit.reap(store, lambda _owner: False)
    That(store.path.read_text(encoding="utf-8")).equals(_TWO_TOTALS + dead)
    store.path.write_text("TOTAL_MB 512\n" + dead, encoding="utf-8")
    That(admit.reap(store, lambda _owner: False).leases).equals(())


def test_init_refuses_an_ambiguous_ledger(tmp_path: Path) -> None:
    """Init over two totals raises with the ledger code rather than writing one — as bash does."""
    store = admit.Store(tmp_path / "ledger")
    store.path.write_text(_TWO_TOTALS, encoding="utf-8")
    with pytest.raises(admit.RefusedError) as err:
        admit.init(store, _TOTAL)
    That(err.value.code).equals(admit.EXIT_LEDGER)


def test_acquire_refuses_an_ambiguous_ledger(tmp_path: Path) -> None:
    """A lease request against two totals raises at once with the ledger code — it never waits."""
    store = admit.Store(tmp_path / "ledger")
    store.path.write_text(_TWO_TOTALS, encoding="utf-8")
    with pytest.raises(admit.RefusedError) as err:
        admit.acquire(store, admit.Request(10), host=_QUIET)
    That(err.value.verdict).is_same(admit.Verdict.AMBIGUOUS_TOTAL)


# --- one ledger, two clients: substrate's bash `membudget` shares the file (cross-client.md) ---

# bash `ensure`'s header shape, and a line kind no client here knows.
_HEADER = "# membudget cotype — a comment bash writes above TOTAL_MB"
_UNKNOWN = "FUTURE kind-from-another-client"
_DEAD = "LEASE dead 10 1:0 0 - run"
_SMALL_MB = 1


def test_a_reap_keeps_comment_and_unknown_lines(tmp_path: Path) -> None:
    """A gc rewrite keeps bash's `#` header and an unknown line kind verbatim (W1).

    ⚑ THE CONTROL: the dead lease in the same file IS dropped, so a rewrite really happened.
    """
    store = admit.Store(tmp_path / "ledger")
    store.path.write_text(f"{_HEADER}\n{_UNKNOWN}\nTOTAL_MB {_TOTAL}\n{_DEAD}\n", encoding="utf-8")
    admit.reap(store, lambda _owner: False)
    lines = store.path.read_text(encoding="utf-8").splitlines()
    Having(lines).contains(_HEADER)
    Having(lines).contains(_UNKNOWN)
    Having(lines).lacks(_DEAD)


def test_a_release_keeps_comment_and_unknown_lines(tmp_path: Path) -> None:
    """Releasing a lease rewrites the file without losing a line of another kind (W1).

    ⚑ THE CONTROL: the released lease is gone from the same file.
    """
    store = admit.Store(tmp_path / "ledger")
    store.path.write_text(f"{_HEADER}\n{_UNKNOWN}\nTOTAL_MB {_TOTAL}\n", encoding="utf-8")
    with admit.admit(store, admit.Request(_SMALL_MB), _NOBLOCK, host=_QUIET):
        pass
    snap = store.read()
    That(snap.leases).equals(())
    lines = store.path.read_text(encoding="utf-8").splitlines()
    Having(lines).contains(_HEADER)
    Having(lines).contains(_UNKNOWN)


@pytest.mark.parametrize("label", ["two words", "forged\nLEASE x 1 1:1 0 - run", "tab\there"])
def test_a_label_with_whitespace_is_refused(label: str) -> None:
    """A label bash cannot hold as one word, a newline above all, is refused at construction (W2).

    ⚑ THE CONTROL: a one-word claim label constructs.
    """
    That(admit.Request(_SMALL_MB, label="claim:path:/x").label).equals("claim:path:/x")
    with pytest.raises(ValueError, match="whitespace"):
        admit.Request(_SMALL_MB, label=label)


def test_the_default_ledger_is_bashs(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """`Store()` is `$MEMBUDGET_FILE`, else `$HOME/.cache/membudget/budget.cotype` (E1)."""
    explicit = tmp_path / "elsewhere"
    monkeypatch.setenv("MEMBUDGET_FILE", str(explicit))
    That(admit.Store().path).equals(explicit)
    monkeypatch.setenv("MEMBUDGET_FILE", "")
    monkeypatch.setenv("HOME", str(tmp_path))
    That(admit.Store().path).equals(tmp_path / ".cache" / "membudget" / "budget.cotype")


def test_a_run_creates_an_absent_ledger_but_not_a_totalless_one(tmp_path: Path) -> None:
    """An absent ledger is created with the default total (E2); a total-less FILE still refuses.

    ⚑ THE CONTROL IS THE SECOND HALF: a file that exists without a total is bash's exit 4 too —
    creation is for absence only, never a silent `init`.
    """
    fresh = admit.Store(tmp_path / "new" / "ledger")
    loose = admit.Waiting(noblock=True, maxload=0)
    with admit.admit(fresh, admit.Request(_SMALL_MB), loose, host=_QUIET):
        pass
    That(fresh.read().total_mb).equals(admit.default_total_mb())
    bare = admit.Store(tmp_path / "bare")
    bare.path.write_text(f"{_HEADER}\n", encoding="utf-8")
    with pytest.raises(admit.RefusedError) as err:
        admit.acquire(bare, admit.Request(_SMALL_MB), loose, host=_QUIET)
    That(err.value.verdict).is_same(admit.Verdict.NO_TOTAL)


def test_a_request_inherits_membudget_parent(monkeypatch: pytest.MonkeyPatch) -> None:
    """A request's default parent is `$MEMBUDGET_PARENT` (E3); unset or empty is top-level."""
    monkeypatch.setenv(_PARENT_VAR, "outer")
    That(admit.Request(_SMALL_MB).parent).equals("outer")
    monkeypatch.setenv(_PARENT_VAR, "")
    That(admit.Request(_SMALL_MB).parent).equals(admit.NO_PARENT)


def test_admit_exports_its_lease_as_membudget_parent(tmp_path: Path) -> None:
    """Inside the block `MEMBUDGET_PARENT` is the lease's id, so a child nests; after, it is unset.

    ⚑ THE CONTROL: before the block the variable is absent (the `top_level` fixture's promise).
    ⚑ NOBLOCK WITH THE LOAD GATE OFF: the default `Waiting` blocked on the HOST's load (measured:
    load ~180 over an nproc*10 ceiling hung this arm), so a busy box read as a failing export.
    """
    store = _store(tmp_path)
    Having(os.environ).lacks(_PARENT_VAR)
    loose = admit.Waiting(noblock=True, maxload=0)
    with admit.admit(store, admit.Request(_SMALL_MB), loose, host=_QUIET) as lease:
        That(os.environ.get(_PARENT_VAR)).equals(lease.lease_id)
    Having(os.environ).lacks(_PARENT_VAR)


_POOL_MB = 64
_JSON_TOTAL = '{"kind": "total", "total_mb": 8192}'
_JSON_LEASE = (
    '{"kind": "lease", "id": "L1", "mb": 512, "owner": "4242:987654", '
    '"epoch": 1793900000, "parent": "-", "label": "build //hooks:all"}'
)
_JSON_WAIT = (
    '{"kind": "wait", "ticket": "T1", "mb": 1024, "owner": "4300:987700", '
    '"epoch": 1793900001, "parent": "L1", "label": "claim:gate"}'
)


def test_json_ledger_lines_read_as_the_records_they_stand_for() -> None:
    """W1267: total, lease and wait in JSON parse to the same snapshot as the old lines."""
    old = (
        "TOTAL_MB 8192\n"
        "LEASE L1 512 4242:987654 1793900000 - build //hooks:all\n"
        "WAIT T1 1024 4300:987700 1793900001 L1 claim:gate\n"
    )
    new = f"{_JSON_TOTAL}\n{_JSON_LEASE}\n{_JSON_WAIT}\n"
    That(admit.parse(new)).equals(admit.parse(old))


def test_a_mixed_file_parses_and_a_torn_or_unknown_json_line_is_not_fatal() -> None:
    """Old and JSON lines side by side; a JSON lease missing a field is skipped; others ride on."""
    torn = '{"kind": "lease", "id": "L2", "mb": 5}'
    unknown = '{"kind": "future", "x": 1}'
    text = f"TOTAL_MB {_POOL_MB}\n{_JSON_LEASE}\n{torn}\n{unknown}\n# header\n"
    got = admit.parse(text)
    That(got.total_mb).equals(_POOL_MB)
    That([lease.lease_id for lease in got.leases]).equals(["L1"])
    That(got.extra).equals((unknown, "# header"))
    That(got.total_lines).equals(1)


def test_a_json_total_that_is_not_a_number_still_counts_as_a_claim_on_the_pool() -> None:
    """As a malformed old total does: counted, so two claims stay ambiguous, never resolved."""
    text = '{"kind": "total", "total_mb": "x"}\nTOTAL_MB 64\n'
    got = admit.parse(text)
    That(got.total_lines).equals(2 + 0)
    needed(got.ambiguous)
