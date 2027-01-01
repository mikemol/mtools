# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""W836: bazel admits or waits on the host's resources itself, before every heavy command.

A note told each session to read the zram fact before heavy bazel work, and a session that skipped
it filled zram1, which remounted /var/tmp read-only and killed every shell command (the 2026-10-05
outage). A rule that depends on being remembered is the manual step again (operator, 2026-10-06):
the check belongs in bazel's own path. Bazel runs a workspace's `tools/bazel` wrapper before every
client command, naming the real client in BAZEL_REAL; `mikemol-bazel-admit --install` writes that
wrapper, and the wrapper runs this.

⚑ THE WAIT IS MEMBUDGET'S (W837, operator 2026-10-06: "the point of using membudget for the zram
case is that we can have membudget wait until zram is within a safe range again, not because we
want it to take out a specific lease"). A light verb (`info`, `query`, `version`, `shutdown`, ...)
runs at once. A heavy verb (`build`, `test`, `run`, `coverage`, `fetch`) runs under
`mikemol-membudget hold`, with `MEMBUDGET_ZRAM_MAX` set to the host's refusal fraction and
`MEMBUDGET_TIMEOUT` to the wait bound: membudget's own admission loop then holds the start while
zram is at or above the ceiling (no separate poll loop here), refuses it with its own exit 3 once
the bound is spent, and takes its place in the same ledger as every other holder. The lease's MB is
incidental: a nominal weight, not a claim about what bazel will use.

⚑ `hold`, NOT `run`: `run` caps the command's cgroup at its lease, and the bazel client that starts
the server daemon would put the daemon, which outlives the command and does the real work, inside
that cap for good (measured: `run 4096` printed MemoryMax=4096M). `hold` is accounting only.

⚑ A GATE THAT IS NOT THERE IS SAID, NEVER ASSUMED: an older membudget ignores an environment
variable it does not know, so the ceiling set against one would run the start ungated in silence.
The found membudget is asked for its `capabilities` first, and one that does not list `zram-gate`
is treated as absent.

⚑ WHAT CANNOT BE FOUND BLOCKS NOTHING, AND SAYS SO: a missing or too-old `mikemol-membudget` runs
bazel with a note and no zram gate (the gate lives in membudget). THERE IS NO OPT-OUT (W4602, host
2026-12-25): `BAZEL_ADMIT=0` was one and is gone, because an environment switch off a guard is the
bypass class `bypass_census` counts and no tracked caller ever set it; a refusal is answered by its
named cause, not by a variable, and the variable no longer changes the verdict. A value the caller
already set for either membudget variable is theirs and is kept.

⚑ A PROBE THAT FAILED IS NOT A MEMBUDGET THAT IS TOO OLD (W3037): "too old" is what a membudget
that does not know `capabilities` says, by its usage exit (2). A found membudget that cannot be
run, does not answer within the probe's bound, or exits any other non-zero status has told us
nothing about the gate, and opening the gate under the wrong cause is the failure the gate exists
for (a full zram remounts /var/tmp read-only). So that case REFUSES the heavy command, exit 75
(EX_TEMPFAIL: not started, state unknown, try again), naming the true cause; it is never read as
an absent gate. ⚑ THE WRAPPER'S EXIT CODES PASS THROUGH TO CALLERS THAT BRANCH ON
BAZEL'S OWN (exit 4 is bazel's "built, no tests found"), so a refusal uses a code bazel never
returns; tests/test_bazel_admit.py pins bazel's documented set and holds this one outside it.

⚑ THE WRAPPER FAILS OPEN WHEN THIS TOOL IS NOT BUILT: building this tool needs bazel, which would
need the wrapper, which needs the tool.

CONSUMED BY: the `mikemol-bazel-admit` console script.
"""

import os
import re
import shutil
import socket
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

from mikemol.hooks import host_facts, runproc, tool_path

# W2124: the remote services a build uses when the workspace's .bazelrc names them. The endpoint is
# READ from the .bazelrc, never written here, so a moved service needs no change in this module.
_BES_FLAG = re.compile(
    r"^build\s+--bes_backend=grpc://(?P<host>[^:\s/]+):(?P<port>\d+)\s*$", re.MULTILINE
)
SERVICE_VERBS = frozenset({"build", "test", "coverage", "run"})
CONNECT_TIMEOUT_S = 3
OFF_FLAGS = ("--remote_cache=", "--bes_backend=", "--bes_results_url=")
Reach = Callable[[str, int], bool]


def service_address(directory: Path) -> tuple[str, int] | None:
    """Read the remote-service endpoint the nearest workspace `.bazelrc` names.

    Returns:
        `(host, port)` of its `build --bes_backend=grpc://...` line, or None when no `.bazelrc`
        above `directory` names one.

    """
    for candidate in (directory, *directory.parents):
        rc = candidate / ".bazelrc"
        if rc.is_file():
            try:
                found = _BES_FLAG.search(rc.read_text(encoding="utf-8"))
            except OSError:
                return None
            return (found["host"], int(found["port"])) if found else None
    return None


def can_connect(host: str, port: int) -> bool:
    """Say whether a TCP connection to the endpoint is accepted now.

    Returns:
        True when it connects within CONNECT_TIMEOUT_S, False on any socket error.

    """
    try:
        with socket.create_connection((host, port), timeout=CONNECT_TIMEOUT_S):
            return True
    except OSError:
        return False


UNARY_STARTUP_OPTIONS = frozenset(
    {
        "--bazelrc",
        "--command_port",
        "--connect_timeout_secs",
        "--digest_function",
        "--experimental_cgroup_parent",
        "--failure_detail_out",
        "--host_jvm_args",
        "--host_jvm_profile",
        "--install_base",
        "--invocation_policy",
        "--io_nice_level",
        "--local_startup_timeout_secs",
        "--macos_qos_class",
        "--max_idle_secs",
        "--output_base",
        "--output_user_root",
        "--server_javabase",
        "--server_jvm_out",
        "--unix_digest_hash_attribute_name",
    }
)
BOOLEAN_STARTUP_OPTIONS = frozenset(
    {
        "--autodetect_server_javabase",
        "--batch",
        "--batch_cpu_scheduling",
        "--block_for_lock",
        "--client_debug",
        "--experimental_run_in_user_cgroup",
        "--fatal_event_bus_exceptions",
        "--home_rc",
        "--host_jvm_debug",
        "--idle_server_tasks",
        "--ignore_all_rc_files",
        "--preemptible",
        "--quiet",
        "--shutdown_on_low_sys_mem",
        "--system_rc",
        "--unlimit_coredumps",
        "--watchfs",
        "--windows_enable_symlinks",
        "--workspace_rc",
        "--write_command_log",
    }
)
UNARY_STARTUP_OPTIONS_9 = frozenset(
    {
        "--bazelrc",
        "--connect_timeout_secs",
        "--digest_function",
        "--experimental_cgroup_parent",
        "--extra_classpath",
        "--failure_detail_out",
        "--host_jvm_args",
        "--io_nice_level",
        "--local_startup_timeout_secs",
        "--macos_qos_class",
        "--max_idle_secs",
        "--output_base",
        "--output_user_root",
        "--server_javabase",
        "--server_jvm_out",
    }
)
BOOLEAN_STARTUP_OPTIONS_9 = frozenset(
    {
        "--autodetect_server_javabase",
        "--batch",
        "--batch_cpu_scheduling",
        "--block_for_lock",
        "--client_debug",
        "--experimental_remote_repo_contents_cache",
        "--experimental_run_in_user_cgroup",
        "--home_rc",
        "--host_jvm_debug",
        "--idle_server_tasks",
        "--ignore_all_rc_files",
        "--preemptible",
        "--quiet",
        "--shutdown_on_low_sys_mem",
        "--system_rc",
        "--unlimit_coredumps",
        "--windows_enable_symlinks",
        "--workspace_rc",
    }
)
VERSION_ENV = "USE_BAZEL_VERSION"
VERSION_FILE = ".bazelversion"
RC_FILE = ".bazeliskrc"
WORKSPACE_MARKERS = ("MODULE.bazel", "REPO.bazel", "WORKSPACE.bazel", "WORKSPACE")


@dataclass(frozen=True)
class StartupSets:
    """The startup flags one client version registers: those that take a value, and the booleans."""

    unary: frozenset[str]
    boolean: frozenset[str]


@dataclass(frozen=True)
class Pinned:
    """The bazel version the workspace asks for, from USE_BAZEL_VERSION or `.bazelversion`."""

    version: str


@dataclass(frozen=True)
class Unpinned:
    """The workspace names no bazel version: `why` says where it was looked for."""

    why: str


# ⚑ THE SETS ARE READ FROM EACH CLIENT, NEVER CARRIED ACROSS VERSIONS (W5059, host ruling
# 2026-12-31):
# 8.7.0 is the source-read set above (it includes hidden flags); 9.3.0 and 9.3.3 are what each
# client's own `bazel --batch help startup_options` printed (the two outputs are identical), so
# they hold the VISIBLE flags only. 9.x dropped `--watchfs` and added `--extra_classpath` and
# `--experimental_remote_repo_contents_cache`. A version not listed here has NO set, and every
# flag then reads as unknown: an unlisted client is never mapped to its nearest neighbour.
READ_8 = StartupSets(UNARY_STARTUP_OPTIONS, BOOLEAN_STARTUP_OPTIONS)
READ_9 = StartupSets(UNARY_STARTUP_OPTIONS_9, BOOLEAN_STARTUP_OPTIONS_9)
UNREAD = StartupSets(frozenset(), frozenset())
STARTUP_BY_VERSION = {"8.7.0": READ_8, "9.3.0": READ_9, "9.3.3": READ_9}


def _workspace_root(directory: Path) -> list[Path]:
    """Find the bazel workspace root above `directory`, as bazelisk 1.29.0 does.

    Returns:
        the nearest directory, `directory` itself first, that holds a `MODULE.bazel`, `REPO.bazel`,
        `WORKSPACE.bazel` or `WORKSPACE` file, or nothing when none does.

    """
    for each in (directory, *directory.parents):
        if any((each / marker).is_file() for marker in WORKSPACE_MARKERS):
            return [each]
    return []


def _rc_version(rc: Path) -> list[str]:
    """Read `USE_BAZEL_VERSION` from a `.bazeliskrc` the way bazelisk parses one.

    Returns:
        its value when the file sets a non-empty one (the last assignment wins, a line starting
        `#` is a comment, a key and a value are trimmed), else nothing.

    """
    try:
        lines = rc.read_text(encoding="utf-8").split("\n")
    except OSError:
        return []
    values: dict[str, str] = {}
    for line in lines:
        key, equals, value = line.partition("=")
        if equals and not line.startswith("#"):
            values[key.strip()] = value.strip()
    return [values[VERSION_ENV]] if values.get(VERSION_ENV) else []


def _file_version(path: Path) -> list[str]:
    """Read the first line of a `.bazelversion`.

    Returns:
        that line (bazelisk's scanner drops a trailing carriage return), or nothing when the
        file cannot be read or its first line is empty.

    """
    try:
        first = path.read_text(encoding="utf-8").split("\n")[0].removesuffix("\r")
    except OSError:
        return []
    return [first] if first else []


def pinned_version(directory: Path, env: Mapping[str, str]) -> Pinned | Unpinned:
    """Read the bazel version bazelisk would run from `directory`, in bazelisk's own order.

    ⚑ THE ORDER AND THE PLACE ARE THE INSTALLED BAZELISK'S, v1.29.0 (`bazelisk` on PATH embeds
    BazeliskVersion=1.29.0; core/core.go `GetBazelVersion`, config/config.go and ws/ws.go read at
    that tag, 2026-12-31): `USE_BAZEL_VERSION` in the environment, then in the `.bazeliskrc` AT THE
    WORKSPACE ROOT, then in `~/.bazeliskrc`, then the FIRST LINE of the `.bazelversion` AT THE
    WORKSPACE ROOT, where the root is the nearest directory at or above the working directory that
    holds a `MODULE.bazel`, `REPO.bazel`, `WORKSPACE.bazel` or `WORKSPACE`. A command run from a
    subdirectory reads the root's pin; outside any workspace there is no root, so the files are
    not read. The fallback version names no fixed client, so it is `Unpinned`.
    ⚑ bazelisk's MASTER differs (it walks up from the working directory for the nearest
    `.bazeliskrc` and `.bazelversion`, wherever the workspace root is): this follows the binary
    the fleet runs, so a bazelisk upgrade must reread those three files.

    Returns:
        the version, or `Unpinned` naming where it was looked for.

    """
    named = [env[VERSION_ENV]] if env.get(VERSION_ENV) else []
    root = _workspace_root(directory)
    user = [Path(env["HOME"])] if env.get("HOME") else []
    for rc in (*(each / RC_FILE for each in root), *(each / RC_FILE for each in user)):
        named.extend(_rc_version(rc))
    for each in root:
        named.extend(_file_version(each / VERSION_FILE))
    if named:
        return Pinned(named[0])
    return Unpinned(
        f"${VERSION_ENV} is not set in the environment or a {RC_FILE}, and {directory} is not in a "
        f"workspace with a {VERSION_FILE} (a directory with {', '.join(WORKSPACE_MARKERS)})"
    )


def startup_sets(pin: Pinned | Unpinned) -> StartupSets:
    """Pick the startup flags of the pinned client.

    Returns:
        the sets read from that version, or the empty sets for a version not read (or no pin).

    """
    if isinstance(pin, Pinned):
        return STARTUP_BY_VERSION.get(pin.version, UNREAD)
    return UNREAD


def unknown_flag_note(flag: str, pin: Pinned | Unpinned, mb: int) -> str:
    """Say why a command is admitted as the heaviest verb.

    Returns:
        the note: the flag is not one the pinned client's list holds, or the client is not read.

    """
    if isinstance(pin, Pinned) and pin.version in STARTUP_BY_VERSION:
        why = f"{flag} is not a startup flag of bazel {pin.version}"
    elif isinstance(pin, Pinned):
        why = f"{flag} cannot be checked: bazel {pin.version}'s startup flags have not been read"
    else:
        why = f"{flag} cannot be checked: {pin.why}"
    return (
        f"bazel-admit: {why}, so which word is the command cannot be told; "
        f"admitting it as a heavy one ({mb} MB nominal)\n"
    )


HEAVY_MB = {"build": 4096, "test": 4096, "coverage": 4096, "run": 2048, "fetch": 1024}
MEMBUDGET = "mikemol-membudget"
MEMBUDGET_ENV = "MEMBUDGET_BIN"
CAPABILITY = "zram-gate"
PROBE_TIMEOUT_S = 10
LABEL = "bazel"
ZRAM_MAX_ENV = "MEMBUDGET_ZRAM_MAX"
TIMEOUT_ENV = "MEMBUDGET_TIMEOUT"
MAX_WAIT_ENV = "BAZEL_ADMIT_MAX_WAIT_S"
TRACE_ENV = "BAZEL_ADMIT_TRACE"
EXIT_DEFERRED = 3
EXIT_UNADMITTED = 75
EXIT_USAGE = 2
SEPARATOR = "--"
INSTALL_FLAG = "--install"
ARGC_WITH_VALUE = 2
WRAPPER_PATH = Path("tools") / "bazel"
WRAPPER = """#!/bin/sh
# Generated by `mikemol-bazel-admit --install` (mtools:W836). Bazel runs this before every client
# command, with the real client in BAZEL_REAL. Heavy commands (build, test, run, coverage, fetch)
# wait for host resources first; the rest run untouched. The tool is looked for in this repo's venv,
# then in mtools' built venv, then in the REAL checkout's venv (MIKEMOL_REAL_ROOT, which a gate
# exports into its frozen snapshot, W2145), then on PATH, and when it is not built (the bootstrap
# build needs
# this wrapper) bazel runs untouched.
here="$(cd "$(dirname "$0")/.." && pwd -P)"
for admit in \\
    "$here/.venv/bin/mikemol-bazel-admit" \\
    "$here/bazel-bin/hooks/.venv/bin/mikemol-bazel-admit" \\
    "${MIKEMOL_REAL_ROOT:-/nonexistent}/.venv/bin/mikemol-bazel-admit"; do
    if [ -x "$admit" ]; then
        exec "$admit" -- "$BAZEL_REAL" "$@"
    fi
done
# W2124: a frozen snapshot tree has neither venv, but it carries this tool's own source (stdlib
# only), which is exactly what was frozen: run that, so a gate reads nothing outside its snapshot.
if [ -f "$here/hooks/src/mikemol/hooks/bazel_admit.py" ] && command -v python3 >/dev/null 2>&1; then
    PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$here/hooks/src" \\
        exec python3 -m mikemol.hooks.bazel_admit -- "$BAZEL_REAL" "$@"
fi
exec "$BAZEL_REAL" "$@"
"""

Execute = Callable[[Sequence[str], Mapping[str, str]], int]


@dataclass(frozen=True)
class Capable:
    """The probe ran and exited 0: `text` is what it printed."""

    text: str


@dataclass(frozen=True)
class NotUnderstood:
    """The probe ran and exited with the usage status: the program does not know the query."""

    code: int


@dataclass(frozen=True)
class Failed:
    """The probe gave no answer: it could not run, outlasted its bound, or exited otherwise."""

    cause: str


Probed = Capable | NotUnderstood | Failed
Probe = Callable[[Sequence[str]], Probed]


class UnadmittedError(Exception):
    """A heavy command that must not start, because the gate's state could not be read."""


@dataclass(frozen=True)
class At:
    """The bazel command is the word at `index`."""

    index: int


@dataclass(frozen=True)
class NoVerb:
    """No word of the arguments is a command: a bare `bazel`, or only startup options."""


@dataclass(frozen=True)
class Ambiguous:
    """The command cannot be told from a value: `flag` is the first flag this module does not know.

    A word follows it, and whether that word is the flag's value or the command is unknowable here.
    """

    flag: str


Found = At | NoVerb | Ambiguous


def degrade(
    args: Sequence[str],
    directory: Path,
    sets: StartupSets,
    reachable: Reach | None = None,
) -> tuple[list[str], str | None]:
    """Switch the remote cache and the BEP upload off for one command when their endpoint is down.

    ⚑ AN OUTAGE OF TELEMETRY AND A CACHE MUST NOT FAIL A BUILD THAT PASSES (host retro, 2026-10-29:
    BuildBuddy's endpoint refused connections after a reboot, bazel failed every test action on its
    remote-cache capability query and exited 34 on a passing build for the failed BEP upload).
    ⚑ WHEN THE ENDPOINT IS UP NOTHING CHANGES: the cache and the BES stream stay on, so cache hits
    and the results link are as before. The flags go right after the verb, so a flag the caller put
    later on the command line still wins, and `.bazelrc` is read as it always was.

    Returns:
        the arguments (the off-flags inserted after the verb when the endpoint refuses), and a
        note saying so; unchanged arguments and None for a light verb, a workspace that names no
        endpoint, or an endpoint that accepts.

    """
    found = verb_at(args, sets)
    verb = args[found.index] if isinstance(found, At) else None
    address = service_address(directory) if verb in SERVICE_VERBS else None
    if not isinstance(found, At) or address is None or (reachable or can_connect)(*address):
        return list(args), None
    at = found.index + 1
    note = (
        f"bazel-admit: {address[0]}:{address[1]} refuses connections; this `{verb}` runs with the "
        "remote cache and the BEP upload off"
    )
    return [*args[:at], *OFF_FLAGS, *args[at:]], note


def is_boolean_startup(word: str, booleans: frozenset[str]) -> bool:
    """Say whether `word` is a boolean startup flag in `booleans`, or its `--no` negation.

    Returns:
        True for `--batch` and `--nobatch`, and for the rest of the set.

    """
    return word in booleans or (
        word.startswith("--no") and f"--{word.removeprefix('--no')}" in booleans
    )


def verb_at(args: Sequence[str], sets: StartupSets) -> Found:
    """Find the bazel command in `args`: the first word that is not a startup option or its value.

    ⚑ A STARTUP OPTION WITH A SEPARATE VALUE TAKES THE NEXT WORD (W3039): the client accepts
    `--output_base /x test` as well as `--output_base=/x test`, and reads the word after a unary
    option as its value whatever it looks like. This once named the value (`/x`) as the verb, so
    `estimate_mb` answered None and a heavy command ran ungated with no note.
    ⚑ A FLAG THIS MODULE DOES NOT KNOW MAKES THE VERB AMBIGUOUS, AND AMBIGUOUS IS HEAVY (host
    ruling): the sets are read from the pinned client (`STARTUP_BY_VERSION`, keyed by the version
    bazelisk's lookup finds, `pinned_version`), from the flags it registers as unary and as
    boolean; a flag a later client adds, one the sources register some other way, or any flag of a
    version not read, is neither, and whether the word after it is its value is unknowable here.
    Reading it as a value-less flag is how a heavy command ran ungated, so the
    answer is `Ambiguous` and the caller gates it as the heaviest verb, naming the flag. Gating a
    light command costs a wait; an ungated heavy one costs the zram.

    Returns:
        `At` the verb's index, `NoVerb` when there is none (a bare `bazel`), or `Ambiguous` with
        the first unknown flag when a command word follows one.

    """
    skip = False
    for index, word in enumerate(args):
        if skip:
            skip = False
        elif word in sets.unary:
            skip = True
        elif not word.startswith("-"):
            return At(index)
        elif "=" not in word and not is_boolean_startup(word, sets.boolean):
            later = args[index + 1 :]
            return Ambiguous(word) if any(not rest.startswith("-") for rest in later) else NoVerb()
    return NoVerb()


def verb_of(args: Sequence[str], sets: StartupSets) -> str | None:
    """Name the bazel command in `args`.

    Returns:
        the verb, or None when there is none or it cannot be told (an `Ambiguous` reading).

    """
    found = verb_at(args, sets)
    return args[found.index] if isinstance(found, At) else None


def estimate_mb(verb: str | None) -> int | None:
    """Estimate the memory a bazel command needs.

    Returns:
        the MB for a heavy verb, or None for a light one that needs no admission.

    """
    return HEAVY_MB.get(verb) if verb is not None else None


def run_probe(argv: Sequence[str]) -> Probed:
    """Run a short query command and say what came of it, by cause.

    ⚑ THE THREE OUTCOMES ARE KEPT APART (W3037): this once returned None for all of "could not
    run", "timed out" and "exited non-zero", and `plan` read None as "too old", so a membudget that
    was slow or crashed opened the zram gate under a note that blamed its age. The wall bound is a
    backstop that REPORTS (the cause names it); it does not decide that the gate is absent.

    Returns:
        `Capable` with stdout when it exited 0, `NotUnderstood` when it exited with the usage
        status, `Failed` naming the cause for a program that could not run, did not answer within
        PROBE_TIMEOUT_S, or exited any other non-zero status.

    """
    try:
        done = runproc.run(argv, timeout=PROBE_TIMEOUT_S)
    except OSError as problem:
        return Failed(f"could not be run: {problem}")
    except runproc.TimeoutExpired:
        return Failed(f"gave no answer within {PROBE_TIMEOUT_S} s")
    if done.returncode == 0:
        return Capable(done.stdout)
    if done.returncode == EXIT_USAGE:
        return NotUnderstood(done.returncode)
    return Failed(f"exited {done.returncode}")


def plan(
    real: str, args: Sequence[str], mb: int, env: Mapping[str, str], probe: Probe = run_probe
) -> tuple[list[str], dict[str, str], str | None]:
    """Build the command, its environment and a note, for an admitted heavy verb.

    Returns:
        the argv (under a membudget hold when a membudget with the zram gate is found), the
        environment to run it in (the zram ceiling added unless the caller set it, and a wait
        bound only when the caller names one), and a note to say when no usable membudget was
        found.

    Raises:
        UnadmittedError: when a membudget was found but its capability probe gave no answer, so
            the gate's state is unknown and the command must not start ungated.

    """
    budget = tool_path.find(MEMBUDGET, MEMBUDGET_ENV, Path.cwd(), env)
    if budget is None:
        note = f"bazel-admit: {MEMBUDGET} not found; running without admission or a zram gate"
        return [real, *args], dict(env), note
    answer = probe([str(budget), "capabilities"])
    if isinstance(answer, Failed):
        shown = " ".join(args)
        msg = (
            f"bazel-admit: {budget} capabilities {answer.cause}, so whether the zram gate is "
            f"there is unknown; not starting `{shown}` ungated. "
            f"To fix it, run `{budget} capabilities` by hand until it exits 0 and "
            f"lists {CAPABILITY} (the binary comes from ${MEMBUDGET_ENV} when set, else the "
            f"pinned install), then run the command again; nothing was started "
            f"(exit {EXIT_UNADMITTED})"
        )
        raise UnadmittedError(msg)
    listed = answer.text.split() if isinstance(answer, Capable) else []
    if CAPABILITY not in listed:
        note = f"bazel-admit: {budget} has no {CAPABILITY} (too old); running without a zram gate"
        return [real, *args], dict(env), note
    gated = {ZRAM_MAX_ENV: str(host_facts.REFUSE_FRACTION), **env}
    if env.get(MAX_WAIT_ENV):
        gated.setdefault(TIMEOUT_ENV, f"{float(env[MAX_WAIT_ENV]):.0f}")
    return [str(budget), "hold", str(mb), LABEL, SEPARATOR, real, *args], gated, None


def admit(
    argv: Sequence[str],
    env: Mapping[str, str],
    execute: Execute,
    err: TextIO,
    probe: Probe = run_probe,
) -> int:
    """Run `argv` (the real bazel and its arguments) after admitting it.

    Returns:
        what `execute` returns for the command that ran.

    """
    real, args = argv[0], list(argv[1:])
    pin = pinned_version(Path.cwd(), env)
    sets = startup_sets(pin)
    found = verb_at(args, sets)
    verb = args[found.index] if isinstance(found, At) else None
    mb = max(HEAVY_MB.values()) if isinstance(found, Ambiguous) else estimate_mb(verb)
    if isinstance(found, Ambiguous):
        err.write(unknown_flag_note(found.flag, pin, max(HEAVY_MB.values())))
    if mb is None:
        if env.get(TRACE_ENV):
            err.write(f"bazel-admit: `{verb}` is light; running untouched\n")
        return execute([real, *args], env)
    args, down = degrade(args, Path.cwd(), sets)
    if down:
        err.write(f"{down}\n")
    try:
        command, gated, note = plan(real, args, mb, env, probe)
    except UnadmittedError as refusal:
        err.write(f"{refusal}\n")
        return EXIT_UNADMITTED
    if note:
        err.write(f"{note}\n")
    if env.get(TRACE_ENV):
        err.write(f"bazel-admit: admitting `{verb}` ({mb} MB nominal): {' '.join(command)}\n")
    return execute(command, gated)


def install(repo: Path) -> Path:
    """Write the repository's `tools/bazel` wrapper.

    Returns:
        the wrapper's path, executable.

    """
    target = repo / WRAPPER_PATH
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(WRAPPER, encoding="utf-8")
    target.chmod(0o755)
    return target


def _exec(argv: Sequence[str], env: Mapping[str, str]) -> int:
    """Replace this process with `argv`; it does not return unless the program is missing.

    Returns:
        127 when the program could not be started.

    """
    program = shutil.which(argv[0]) or argv[0]
    try:
        runproc.exec_replace(program, argv, env)
    except OSError as problem:
        sys.stderr.write(f"bazel-admit: cannot run {argv[0]}: {problem}\n")
        return 127


def main(argv: Sequence[str] | None = None) -> int:
    """Run `mikemol-bazel-admit -- <real bazel> <args>`, or `--install DIR`.

    Returns:
        the command's exit code (membudget's 3 when its wait is spent), or EXIT_USAGE.

    """
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) == ARGC_WITH_VALUE and args[0] == INSTALL_FLAG:
        sys.stdout.write(f"{install(Path(args[1]))}\n")
        return 0
    if len(args) >= ARGC_WITH_VALUE and args[0] == SEPARATOR:
        return admit(args[1:], dict(os.environ), _exec, sys.stderr)
    sys.stderr.write("usage: mikemol-bazel-admit -- <bazel> [args...] | --install DIR\n")
    return EXIT_USAGE


if __name__ == "__main__":
    sys.exit(main())
