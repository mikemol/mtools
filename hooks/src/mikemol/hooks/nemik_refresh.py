# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The detached run behind the `nemik-check` prompt hook: run the reader, store what it printed.

⚑ STARTED AND NEVER WAITED FOR. The prompt hook (`nemik_check`) starts `python -m
mikemol.hooks.nemik_refresh --root <fleet>` in its own session and returns; this module is the
only place the reader runs. The result goes to `nemik_store` with the queues' stat signature taken
BEFORE the reader started.

⚑ ONE RUN AT A TIME, NOT ONE PER SESSION. The run takes a non-blocking exclusive lock first and
exits at once when another holds it, so a burst of prompts after one card write starts one run.

⚑ NO CLOCK ENDS THE RUN; ITS RESOURCES DO (operator 2026-12-23, W4342). The reader is run at nice 19
and in the idle I/O class, under `mikemol-fence --mem 4G --swap 0` (a kill boundary: the parse alone
reached 1.1 GB), with RLIMIT_CPU at 1800 CPU-s and RLIMIT_CORE at 0 set on this process before it
starts the reader, so the children inherit them. RLIMIT_CPU is PER PROCESS: each child of the
chain gets its own 1800 and they are not one shared budget; the fence's cgroup is the shared bound.
A reader that binds one is a stored failure the next prompt says, never a silent skip. A host with
no `mikemol-fence` gets a stored failure too: the reader is never run without its fence.

⚑ THE EXIT IS THE VERDICT, NOT THE TEXT (host review of W4342 r2). `nemik-check` exits 0 when every
queue is clean and 1 when some queue VIOLATES (its source: `sys.exit(1 if failed else 0)`); a crash
exits 3. Only 0 and 1 are a finished run. Anything else, a death by signal included (SIGXCPU from
the CPU cap, the fence's kill), is a failure whatever was printed first, because a reader killed
after some repos' blocks would otherwise store a partial fleet as the whole one.

⚑ ITS COST IS A SERIES. Each run sends the CPU seconds the reader and its wrappers used as a gauge
(`mikemol-otlp metric`), with the outcome as a field, so nemik's own work to bring the cost down
shows as a trend.

CONSUMED BY: `nemik_check`, which starts it.
"""

import argparse
import fcntl
import os
import resource
import shutil
import signal
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import cast

from mikemol.hooks import nemik_store, runproc
from mikemol.hooks.commit_span import binary, store_named
from mikemol.hooks.vlogdetach import spawn_detached

READER = "nemik-check"
READER_ENV = "NEMIK_CHECK"
READER_CLEAN = 0
"""nemik-check's status when every queue passes."""
READER_FINDINGS = 1
"""nemik-check's status when a queue VIOLATES; its output is whole and is a result."""
FENCE = "mikemol-fence"
FENCE_ENV = "MIKEMOL_FENCE"
CPU_LIMIT_S = 1800
"""CPU seconds EACH process of the chain may use; above it the kernel ends it."""
MEM_CAP = "4G"
"""memory.max for the reader's cgroup, with no swap so it is a kill boundary and not a throttle."""
NICE = 19
STDERR_LINES = 3
"""How many of a failing reader's last stderr lines the reason carries (W1497)."""
_NOT_FOUND = 127
"""The status `runproc.run` answers for a program that is not there."""
SERVICE = "mikemol-hooks"
NAMESPACE = "mtools"
"""The owning repo, as the telemetry skill names a namespace."""
METRIC = "mikemol.nemik_check.refresh_cpu_seconds"
Spawn = Callable[[Sequence[str]], None]
Limiter = Callable[[int, tuple[int, int]], None]


@dataclass(frozen=True)
class Found:
    """A tool that was found.

    Attributes:
        path: where to run it.

    """

    path: str


@dataclass(frozen=True)
class NotFound:
    """A tool that was not found.

    Attributes:
        why: what names it and where it was looked for.

    """

    why: str


@dataclass(frozen=True)
class Ran:
    """A reader that started and finished.

    Attributes:
        stdout: everything it printed.
        status: its exit status; negative for a death by signal.
        detail: the last lines of its stderr, empty when it said nothing.

    """

    stdout: str
    status: int
    detail: str


@dataclass(frozen=True)
class NotRun:
    """A reader that could not be started.

    Attributes:
        why: the reason, in words a prompt can show.

    """

    why: str


Located = Found | NotFound
Outcome = Ran | NotRun


def is_runnable(path: Path) -> bool:
    """Say whether a path is an executable file.

    Returns:
        True when it is a file with the execute bit.

    """
    return path.is_file() and os.access(path, os.X_OK)


def _locate(env_name: str, program: str, install: str) -> Located:
    """Find a tool: beside the running interpreter, the env var naming it, then PATH.

    ⚑ BESIDE THE INTERPRETER COMES FIRST (W4947, github:W539): a hook run from the pinned install
    has its reader and its fence in the same `bin`, and a PATH lookup finds neither when the
    harness hands the hook a bare PATH. Every session on pinned hooks ran without its queue check,
    and the hook said so at every prompt (`mikemol-fence is not named by MIKEMOL_FENCE and not on
    PATH`). It is the order `tick_release.find_writer` has used since W4868. No sibling checkout
    is looked at: the directory is the one the running interpreter itself lives in.

    Returns:
        where it is, or what names it and where it was not found.

    """
    beside = Path(sys.executable).parent / program
    if is_runnable(beside):
        return Found(str(beside))
    named = os.environ.get(env_name, "")
    if named and is_runnable(Path(named)):
        return Found(named)
    on_path = shutil.which(program)
    if on_path is not None:
        return Found(on_path)
    return NotFound(
        f"{program} is not beside the interpreter, not named by {env_name} and not on PATH{install}"
    )


def find_reader() -> Located:
    """Find the reader: the NEMIK_CHECK env, then PATH, and nothing else.

    ⚑ NO SIBLING CHECKOUT IS LOOKED AT (operator ruling 2026-10-19, line 84035 of the host
    transcript, via github-8f: repos must not know that sibling paths exist). The reader is a pinned
    install the host provides, named by `NEMIK_CHECK` or found on PATH, and a host without one is
    told so by the stored failure and never answered from a neighbour's venv.

    Returns:
        the reader, or a `NotFound` saying where it was looked for.

    """
    return _locate(READER_ENV, READER, " (install a pinned copy)")


def find_fence() -> Located:
    """Find the fence: the MIKEMOL_FENCE env, then PATH.

    Returns:
        the fence, or a `NotFound` saying the reader is never run unfenced.

    """
    return _locate(FENCE_ENV, FENCE, ": the reader is never run unfenced")


def reader_argv(reader: str, root: Path) -> list[str]:
    """Spell the reader's argv: module constants plus the fleet root as one word.

    Returns:
        the argv, never passed through a shell.

    """
    return [reader, "--root", str(root), "--digest"]


def bounded_argv(inner: Sequence[str], fence: str) -> list[str]:
    """Wrap a command in the fence, the idle I/O class and nice 19.

    ⚑ `nice` AND `ionice` ARE USED WHEN THE HOST HAS THEM and left out when it has not: they lower
    the run's priority, which is a courtesy, where the fence is the bound and is never optional.

    Returns:
        the wrapped argv.

    """
    wrapped = [fence, "--mem", MEM_CAP, "--swap", "0", "--", *inner]
    ionice = shutil.which("ionice")
    if ionice is not None:
        wrapped = [ionice, "-c", "3", *wrapped]
    nice = shutil.which("nice")
    if nice is not None:
        wrapped = [nice, "-n", str(NICE), *wrapped]
    return wrapped


def _not_found(done: runproc.Result, program: str) -> bool:
    # runproc answers a program that is not there as 127 and this exact note, not as OSError.
    return done.returncode == _NOT_FOUND and done.stderr == f"{program}: not found"


def run_reader(argv: Sequence[str]) -> Outcome:
    """Run the wrapped reader once, with no timeout.

    Returns:
        `Ran` with its stdout, exit status and last stderr lines; `NotRun` when it could not start.

    """
    try:
        done = runproc.run(argv, stdin_text="")
    except OSError as err:
        return NotRun(f"could not start: {err}")
    if _not_found(done, argv[0]):
        return NotRun(f"could not start: {argv[0]} not found")
    # ⚑ THE LAST LINES, NOT THE FIRST (nemik via W1497, luthen-observability's intermittent
    # "exited 1: Traceback"): a Python traceback begins with the word Traceback and ends with
    # the exception type and message, so the first line said nothing and the last says it.
    lines = [line.strip() for line in done.stderr.splitlines() if line.strip()]
    return Ran(done.stdout, done.returncode, " / ".join(lines[-STDERR_LINES:]))


def _ended(status: int) -> str:
    """Say how a reader that did not finish ended.

    Returns:
        `killed by <SIGNAME>` for a negative status, `exited <n>` otherwise.

    """
    if status >= 0:
        return f"exited {status}"
    try:
        return f"killed by {signal.Signals(-status).name}"
    except ValueError:
        return f"killed by signal {-status}"


NO_QUEUE_WHY = "the root holds no queue, so there is no fleet to judge"


def judge(
    outcome: Outcome, queues: nemik_store.Signature, cpu_s: float, caller: str = ""
) -> nemik_store.Result:
    """Turn what the reader did into the result to store.

    ⚑ BY THE EXIT, NEVER BY THE TEXT: statuses 0 and 1 are a finished run and keep the output;
    every other status, a signal death included, is a failure with no output.

    ⚑ A RUN OVER A ROOT WITH NO QUEUE IS NEVER FRESH (W4874): the reader passes such a root as
    clean, and a stored clean reading of nothing would be quoted to every session as the fleet's.

    Returns:
        a `Fresh` result for a finished run, otherwise a `Failed` one saying why.

    """
    now = time.time()
    if isinstance(outcome, NotRun):
        return nemik_store.Failed(now, queues, outcome.why, cpu_s, caller)
    if outcome.status in {READER_CLEAN, READER_FINDINGS} and not queues:
        return nemik_store.Failed(now, queues, NO_QUEUE_WHY, cpu_s, caller)
    if outcome.status in {READER_CLEAN, READER_FINDINGS}:
        return nemik_store.Fresh(now, queues, outcome.stdout, cpu_s, caller)
    why = _ended(outcome.status) + (f": {outcome.detail}" if outcome.detail else "")
    why += f" (caps: {CPU_LIMIT_S} CPU-s per process, {MEM_CAP} memory with no swap)"
    return nemik_store.Failed(now, queues, why, cpu_s, caller)


def children_cpu() -> float:
    """Read the CPU seconds every finished child of this process has used so far.

    Returns:
        user plus system seconds.

    """
    used = resource.getrusage(resource.RUSAGE_CHILDREN)
    return used.ru_utime + used.ru_stime


def apply_limits(limiter: Limiter = resource.setrlimit) -> None:
    """Cap each process's CPU time and forbid core files; this process's children inherit both."""
    limiter(resource.RLIMIT_CPU, (CPU_LIMIT_S, CPU_LIMIT_S))
    limiter(resource.RLIMIT_CORE, (0, 0))


def metric_argv(program: str, cpu_s: float, outcome: str) -> list[str]:
    """Build the `mikemol-otlp metric` argv for one refresh's CPU seconds.

    Returns:
        the gauge's argv.

    """
    shared = ["--service", SERVICE, "--namespace", NAMESPACE, "--field", f"outcome={outcome}"]
    return [program, "metric", *shared, "--name", METRIC, "--value", f"{cpu_s:.3f}"]


def emit_metric(env: Mapping[str, str], cpu_s: float, outcome: str, spawn: Spawn) -> bool:
    """Send the run's CPU seconds, when a binary and a store exist.

    Returns:
        True when the send was started; False when there was nothing to send it with.

    """
    program = binary(env)
    if program is None or not store_named(env):
        return False
    try:
        spawn(metric_argv(program, cpu_s, outcome))
    except OSError:
        return False
    return True


def kept(
    result: nemik_store.Result, previous: nemik_store.Result | nemik_store.NoResult
) -> nemik_store.Result:
    """Choose what to store: a failure over a finished result is kept beside it.

    ⚑ A FAILED RUN NEVER REPLACES A FINISHED RESULT (W4874): the stored `Fresh` stays, and the
    failure is recorded on it under the session that started the failed run.

    Returns:
        the previous `Fresh` carrying the failure when this run failed over one, otherwise the
        run's own result.

    """
    if isinstance(result, nemik_store.Failed) and isinstance(previous, nemik_store.Fresh):
        failure = nemik_store.Failure(result.as_of, result.caller, result.why)
        return replace(previous, failure=failure)
    return result


def refresh(root: Path, spawn: Spawn = spawn_detached, caller: str = "") -> int:
    """Run the reader over the fleet and store what it printed.

    ⚑ AN UNREADABLE KEY RUNS NO READER: with nothing to key a result by, the run stores a failure
    that says so (cheap) and the next prompt, finding the key still unmatched, starts another.

    Returns:
        0 when this call stored a result or found another run holding the lock; 1 when the result
        could not be written.

    """
    nemik_store.store_dir().mkdir(parents=True, exist_ok=True)
    with nemik_store.lock_path().open("a", encoding="utf-8") as lock:
        if not _take(lock.fileno()):
            return 0
        queues = nemik_store.queue_signature(root)
        before = children_cpu()
        if isinstance(queues, nemik_store.Unreadable):
            result = judge(NotRun(f"the queues could not be read: {queues.why}"), {}, 0.0, caller)
        else:
            outcome = _run(root, find_reader(), find_fence())
            result = judge(outcome, queues, children_cpu() - before, caller)
        written = nemik_store.write_stored(kept(result, nemik_store.read_stored(root)), root)
        emit_metric(os.environ, result.cpu_s, _outcome_of(result), spawn)
    return 0 if written else 1


def _outcome_of(result: nemik_store.Result) -> str:
    """Name a result's outcome for the metric's field.

    Returns:
        `ok` for output, `failed` for a failure.

    """
    return "ok" if isinstance(result, nemik_store.Fresh) else "failed"


def _run(root: Path, reader: Located, fence: Located) -> Outcome:
    """Run the reader under its bounds, or say why it cannot be.

    Returns:
        what `run_reader` answers, or a `NotRun` when the reader or the fence is missing.

    """
    if isinstance(reader, NotFound):
        return NotRun(reader.why)
    if isinstance(fence, NotFound):
        return NotRun(fence.why)
    return run_reader(bounded_argv(reader_argv(reader.path, root), fence.path))


def _take(fd: int) -> bool:
    """Take the exclusive lock without waiting.

    Returns:
        True when this process now holds it.

    """
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    return True


def refresh_argv(root: Path, caller: str = "") -> list[str]:
    """Spell the command the prompt hook starts detached.

    Returns:
        the interpreter, `-m`, this module, the fleet root, and the session id that asked
        when there is one.

    """
    argv = [sys.executable, "-m", "mikemol.hooks.nemik_refresh", "--root", str(root)]
    return [*argv, "--caller", caller] if caller else argv


def main(argv: Sequence[str] | None = None) -> int:
    """Run one refresh for `--root`, capped in CPU and with no core file.

    Returns:
        `refresh`'s status.

    """
    parser = argparse.ArgumentParser(prog="nemik_refresh")
    parser.add_argument("--root", required=True)
    parser.add_argument("--caller", default="")
    parsed = parser.parse_args(argv)
    apply_limits()
    return refresh(Path(cast("str", parsed.root)), caller=cast("str", parsed.caller))


if __name__ == "__main__":
    sys.exit(main())
