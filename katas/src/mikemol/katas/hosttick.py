# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Begin and end a tick on the HOST queue: the lock, and the bookkeeping that closes it.

Ported from the host katas.py `tick` (mtools:W796, W877). The host queue is one file a session
writes only through `mikemol-paths-forward`, so every step here is a call to that tool through
`procrun.capture`.

⚑ NO ZRAM CHECK HERE. The host copy refused `tick begin` when the compressed-RAM device was past
85%. That refusal now lives in hooks' `tick_gate`, which covers the prompt (including the host
session's own cron prompt, github d717a73) and reads the lock itself; copying it here would be a
second threshold to keep in step.

⚑ THE HOST'S NAMES ARE THE CALLER'S: the queue file, the lock holder, the standing waypoint that
carries the tick's note, and the file holding the live cron job id. This module knows the order of
the steps (arm, ledger, evidence, unlock) and nothing about whose queue it is.

⚑ NO STEP HERE COMMITS ANYTHING (github:R132, W2164 (a)). Releasing the tick lock used to flush
the fleet's queue files first, which started commits in repos with a live session, two of them
mid-gate (2026-10-29). The lock release and the flush are two verbs: `close` and `end` release
and never flush, and a flush is `fleet.flush`, asked for by name.
"""

from dataclasses import dataclass
from pathlib import Path

from mikemol.procrun.proc import capture


@dataclass(frozen=True)
class HostQueue:
    """The host queue and who writes it: the pathsforward tool, the state file, the lock holder."""

    tool: Path
    state: Path
    holder: str
    standing: str = "W2"


@dataclass(frozen=True)
class Closing:
    """What a tick records when it ends: the date, the note, the next step, the cron job file."""

    today: str
    note: str = ""
    next_step: str = ""
    job_file: Path | None = None


def _call(queue: HostQueue, *args: str) -> str:
    """Run the pathsforward tool on the host queue.

    Returns:
        what it printed (output then errors), stripped.

    """
    done = capture((str(queue.tool), "--state", str(queue.state), *args))
    return (done.stdout + done.stderr).strip()


def begin(queue: HostQueue) -> str:
    """Take the host queue's tick lock.

    Returns:
        what `--lock` printed (who holds it, or that it was acquired).

    """
    return _call(queue, "--lock", queue.holder)


def gate(queue: HostQueue, blocked_by: str = "", reason: str = "") -> tuple[int, str]:
    """Ask the queue whether the tick may close (W1202), writing nothing.

    ⚑ A TICK IS A LOOP CYCLE, NOT A CARD. The queue's own `--close-gate` reads it: with a ready,
    unblocked card and no named block it REFUSES (status 2). The caller must then NOT run `end`,
    which would release the lock and flush the commits of a session that has not stopped being able
    to work. The ready count and the top three come back in the text.

    Returns:
        the tool's exit status and what it printed.

    """
    args = ["--close-gate"]
    if blocked_by:
        args += ["--blocked-by", blocked_by]
    if reason:
        args += ["--reason", reason]
    done = capture((str(queue.tool), "--state", str(queue.state), *args))
    return done.returncode, (done.stdout + done.stderr).strip()


def close(queue: HostQueue) -> str:
    """Release the host queue's tick lock and do nothing else.

    ⚑ ONE VERB, NO FLUSH (github:R132 delta 3, W2164 (a)): the release writes no ledger line, no
    evidence and arms nothing, and commits nothing in any repository.

    Returns:
        what `--unlock` printed.

    """
    return _call(queue, "--unlock", queue.holder)


def end(queue: HostQueue, closing: Closing) -> list[str]:
    """End a tick: record the cron job, ledger and evidence the note, release the lock.

    ⚑ THE LOCK IS RELEASED LAST, AND NOTHING IS COMMITTED: a flush is the caller's own explicit
    verb (`fleet.flush`), never a side effect of ending a tick.

    Returns:
        what each step printed, in order.

    """
    lines: list[str] = []
    job = closing.job_file
    if job is not None and job.exists():
        lines.append(_call(queue, "--armed", job.read_text(encoding="utf-8").strip()))
    if closing.note:
        lines.append(_call(queue, "--ledger", queue.standing, "advanced", "sweep", closing.note))
        update = ["--update", queue.standing, "--evidence-append"]
        update.append(f"{closing.today} {closing.note}")
        if closing.next_step:
            update += ["--next", closing.next_step]
        lines.append(_call(queue, *update))
    lines.append(close(queue))
    return lines
