# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The detached refresh: it runs the reader under its bounds and stores what it printed (W4342).

⚑ THE READER AND THE FENCE ARE FAKE, SHELL SCRIPTS UNDER `tmp_path`. The fence stand-in skips its
own flags up to `--` and runs the rest, recording its argv, so a witness can read which bounds the
reader was given. Each witness points the state directory, PATH, HOME and the two env names under
`tmp_path`, so none reads the developer's real queues, reader, fence or store. No witness waits on
a clock: a reader that must be held is held on a FIFO the test releases.
"""

from __future__ import annotations

import fcntl
import os
import resource
import signal
from typing import TYPE_CHECKING

from mikemol.expect import Having, That, holds, instance, needed

from mikemol.hooks import nemik_refresh, nemik_store

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

REPO = "myrepo"
REPORT = f"provenance: x\nOK        alpha\nVIOLATES  {REPO}\n  VIOLATES  W9     a row\n"
RC_TWO = 2
RC_THREE = 3
CPU_LIMIT = 1800
COST = 2.0
FENCE_BODY = (
    'printf "%s|" "$@" > "$FENCE_ARGV"\n'
    'while [ "$#" -gt 0 ] && [ "$1" != "--" ]; do shift; done\n'
    "shift\n"
    'exec "$@"\n'
)


def _script(path: Path, body: str) -> Path:
    """Write an executable shell script at `path`.

    Returns:
        the path.

    """
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    path.chmod(0o755)
    return path


def _setup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reader_body: str | None) -> Path:
    """Build the fleet root, a fake reader and fence, and an environment pointing at them.

    Returns:
        the fleet root, holding one repo with a queue file.

    """
    root = tmp_path / "fleet"
    queue = root / REPO / ".claude" / "paths-forward.json"
    queue.parent.mkdir(parents=True)
    queue.write_text("{}", encoding="utf-8")
    empty = tmp_path / "emptybin"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setenv("FENCE_ARGV", str(tmp_path / "fence-argv.txt"))
    monkeypatch.delenv("MIKEMOL_OTLP_BIN", raising=False)
    monkeypatch.delenv("MIKEMOL_ENDPOINTS", raising=False)
    monkeypatch.setenv("MIKEMOL_FENCE", str(_script(tmp_path / "fence", FENCE_BODY)))
    if reader_body is None:
        monkeypatch.delenv("NEMIK_CHECK", raising=False)
    else:
        monkeypatch.setenv("NEMIK_CHECK", str(_script(tmp_path / "reader", reader_body)))
    return root


def _print(report: str, code: int = 0) -> str:
    """Spell a reader body that prints `report` and exits `code`.

    Returns:
        the script body.

    """
    return f"/bin/cat <<'EOF'\n{report}EOF\nexit {code}\n"


def _nothing(_argv: object) -> None:
    """Start nothing."""


def _signature(root: Path) -> nemik_store.Signature:
    """Read a signature that must be readable.

    Returns:
        the signature.

    """
    return instance(nemik_store.queue_signature(root), dict)


def test_find_reader_prefers_env_then_path_then_names_what_it_looked_for(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W1774: the two places in their order; a runnable reader in a sibling checkout is ignored."""
    sibling = _script(tmp_path / "fleet" / "nemik" / ".venv" / "bin" / "nemik-check", "exit 0\n")
    on_path = _script(tmp_path / "pathbin" / "nemik-check", "exit 0\n")
    named = _script(tmp_path / "named", "exit 0\n")
    monkeypatch.setenv("PATH", str(on_path.parent))
    monkeypatch.setenv("NEMIK_CHECK", str(named))
    That(nemik_refresh.find_reader()).equals(nemik_refresh.Found(str(named)))
    monkeypatch.delenv("NEMIK_CHECK")
    That(nemik_refresh.find_reader()).equals(nemik_refresh.Found(str(on_path)))
    monkeypatch.setenv("PATH", str(tmp_path / "nothing"))
    needed(sibling.exists())
    missing = nemik_refresh.find_reader()
    missing = instance(missing, nemik_refresh.NotFound)
    Having(missing.why).contains("not named by NEMIK_CHECK and not on PATH")
    Having(missing.why).contains("install a pinned copy")


def test_find_reader_and_fence_skip_a_non_executable_env_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An env-named file without the execute bit is not a tool; the search goes on."""
    named = _script(tmp_path / "named", "exit 0\n")
    named.chmod(0o644)
    monkeypatch.setenv("NEMIK_CHECK", str(named))
    monkeypatch.setenv("MIKEMOL_FENCE", str(named))
    monkeypatch.setenv("PATH", str(tmp_path / "nothing"))
    instance(nemik_refresh.find_reader(), nemik_refresh.NotFound)
    instance(nemik_refresh.find_fence(), nemik_refresh.NotFound)
    needed(nemik_refresh.is_runnable(_script(tmp_path / "x", "exit 0\n")))
    holds(not nemik_refresh.is_runnable(tmp_path))


def test_find_fence_prefers_env_then_path_then_says_the_reader_is_never_run_unfenced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The fence is named by MIKEMOL_FENCE, else found on PATH; its absence is a refusal."""
    on_path = _script(tmp_path / "pathbin" / "mikemol-fence", "exit 0\n")
    named = _script(tmp_path / "named", "exit 0\n")
    monkeypatch.setenv("PATH", str(on_path.parent))
    monkeypatch.setenv("MIKEMOL_FENCE", str(named))
    That(nemik_refresh.find_fence()).equals(nemik_refresh.Found(str(named)))
    monkeypatch.delenv("MIKEMOL_FENCE")
    That(nemik_refresh.find_fence()).equals(nemik_refresh.Found(str(on_path)))
    monkeypatch.setenv("PATH", str(tmp_path / "nothing"))
    missing = nemik_refresh.find_fence()
    missing = instance(missing, nemik_refresh.NotFound)
    Having(missing.why).contains("never run unfenced")


def test_the_reader_and_the_fence_are_found_beside_the_interpreter_with_a_bare_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W4947: a pinned hook finds both in its own bin when PATH and the env name neither."""
    pinned = tmp_path / "pinned" / "bin"
    reader = _script(pinned / "nemik-check", "exit 0\n")
    fence = _script(pinned / "mikemol-fence", "exit 0\n")
    monkeypatch.setattr("sys.executable", str(pinned / "python"))
    monkeypatch.setenv("PATH", str(tmp_path / "nothing"))
    monkeypatch.delenv("NEMIK_CHECK", raising=False)
    monkeypatch.delenv("MIKEMOL_FENCE", raising=False)
    That(nemik_refresh.find_reader()).equals(nemik_refresh.Found(str(reader)))
    That(nemik_refresh.find_fence()).equals(nemik_refresh.Found(str(fence)))


def test_the_tool_beside_the_interpreter_wins_over_the_env_name_and_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W4947: the order is beside the interpreter, the env var, PATH; each falls to the next."""
    pinned = tmp_path / "pinned" / "bin"
    beside = _script(pinned / "mikemol-fence", "exit 0\n")
    named = _script(tmp_path / "named", "exit 0\n")
    on_path = _script(tmp_path / "pathbin" / "mikemol-fence", "exit 0\n")
    monkeypatch.setattr("sys.executable", str(pinned / "python"))
    monkeypatch.setenv("PATH", str(on_path.parent))
    monkeypatch.setenv("MIKEMOL_FENCE", str(named))
    That(nemik_refresh.find_fence()).equals(nemik_refresh.Found(str(beside)))
    beside.unlink()
    That(nemik_refresh.find_fence()).equals(nemik_refresh.Found(str(named)))
    monkeypatch.delenv("MIKEMOL_FENCE")
    That(nemik_refresh.find_fence()).equals(nemik_refresh.Found(str(on_path)))
    monkeypatch.setenv("PATH", str(tmp_path / "nothing"))
    missing = instance(nemik_refresh.find_fence(), nemik_refresh.NotFound)
    Having(missing.why).contains("not beside the interpreter")
    Having(missing.why).contains("never run unfenced")


def test_reader_argv_is_constants_plus_the_root_as_one_word(tmp_path: Path) -> None:
    """The argv is a list, the root is one element, and nothing is shell-joined."""
    root = tmp_path / "a b"
    That(nemik_refresh.reader_argv("/r", root)).equals(["/r", "--root", str(root), "--digest"])


def test_the_reader_is_wrapped_in_nice_ionice_and_the_fence_with_no_swap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nice 19, then the idle I/O class, then the fence at 4G with swap 0, then the reader."""
    _script(tmp_path / "bin" / "nice", "exit 0\n")
    _script(tmp_path / "bin" / "ionice", "exit 0\n")
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    got = nemik_refresh.bounded_argv(["reader", "--x"], "/fence")
    bin_dir = str(tmp_path / "bin")
    That(got).equals(
        [
            f"{bin_dir}/nice",
            "-n",
            "19",
            f"{bin_dir}/ionice",
            "-c",
            "3",
            "/fence",
            "--mem",
            "4G",
            "--swap",
            "0",
            "--",
            "reader",
            "--x",
        ]
    )


def test_a_host_without_nice_or_ionice_still_gets_the_fence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Priority is a courtesy and left out when absent; the fence is the bound and never is."""
    monkeypatch.setenv("PATH", str(tmp_path / "nothing"))
    got = nemik_refresh.bounded_argv(["reader"], "/fence")
    That(got).equals(["/fence", "--mem", "4G", "--swap", "0", "--", "reader"])


def test_run_reader_reports_what_ran_with_its_status_and_what_could_not_start(
    tmp_path: Path,
) -> None:
    """A finished run carries stdout and its status whatever the status; a missing one is NotRun."""
    ok = _script(tmp_path / "ok", "/bin/echo hi\n")
    That(nemik_refresh.run_reader([str(ok)])).equals(nemik_refresh.Ran("hi\n", 0, ""))
    bad = _script(tmp_path / "bad", f"/bin/echo out\nexit {RC_TWO}\n")
    That(nemik_refresh.run_reader([str(bad)])).equals(nemik_refresh.Ran("out\n", RC_TWO, ""))
    missing = nemik_refresh.run_reader([str(tmp_path / "no-such")])
    missing = instance(missing, nemik_refresh.NotRun)
    needed(missing.why.startswith("could not start:"))


def test_a_failing_reader_carries_its_last_stderr_lines_so_the_exception_shows(
    tmp_path: Path,
) -> None:
    """W1497: a traceback's first line is only the word Traceback; its last lines name the error."""
    body = (
        "echo 'Traceback (most recent call last):' >&2\n"
        "echo '  File \"x.py\", line 1, in main' >&2\n"
        "echo '    raise ValueError(1)' >&2\n"
        "echo 'ValueError: boom' >&2\n"
        "exit 1\n"
    )
    bad = _script(tmp_path / "trace", body)
    ran = nemik_refresh.run_reader([str(bad)])
    ran = instance(ran, nemik_refresh.Ran)
    That(ran.detail).equals('File "x.py", line 1, in main / raise ValueError(1) / ValueError: boom')
    quiet = _script(tmp_path / "quiet", f"exit {RC_THREE}\n")
    That(nemik_refresh.run_reader([str(quiet)])).equals(nemik_refresh.Ran("", RC_THREE, ""))


def test_only_the_readers_clean_and_findings_statuses_are_a_finished_run() -> None:
    """Statuses 0 and 1 keep the output; every other status, signals included, is a failure."""
    That((nemik_refresh.READER_CLEAN, nemik_refresh.READER_FINDINGS)).equals((0, 1))
    for status in (0, 1):
        got = nemik_refresh.judge(nemik_refresh.Ran(REPORT, status, ""), {"r": [1, 2, 3]}, COST)
        got = instance(got, nemik_store.Fresh, str(status))
        That(got.output).equals(REPORT)
        That(got.cpu_s).equals(COST)
    for status in (RC_TWO, RC_THREE, 127, -int(signal.SIGXCPU), -int(signal.SIGKILL)):
        got = nemik_refresh.judge(nemik_refresh.Ran(REPORT, status, ""), {}, COST)
        instance(got, nemik_store.Failed, str(status))


def test_a_failure_says_how_it_ended_and_names_the_caps() -> None:
    """An exit says its number, a signal death says its name, both name both caps and the stderr."""
    exited = nemik_refresh.judge(nemik_refresh.Ran("", RC_THREE, "bad root"), {}, 0.0)
    exited = instance(exited, nemik_store.Failed)
    needed(exited.why.startswith("exited 3: bad root"))
    killed = nemik_refresh.judge(nemik_refresh.Ran("", -int(signal.SIGXCPU), ""), {}, 0.0)
    killed = instance(killed, nemik_store.Failed)
    needed(killed.why.startswith("killed by SIGXCPU (caps:"))
    for got in (exited, killed):
        Having(got.why).contains(f"{CPU_LIMIT} CPU-s per process")
        Having(got.why).contains("4G memory with no swap")
    unknown = nemik_refresh.judge(nemik_refresh.Ran("", -200, ""), {}, 0.0)
    unknown = instance(unknown, nemik_store.Failed)
    needed(unknown.why.startswith("killed by signal 200"))


def test_a_reader_that_could_not_start_is_a_failure_with_its_reason() -> None:
    """NotRun becomes a Failed carrying its reason and the key it was taken under."""
    got = nemik_refresh.judge(nemik_refresh.NotRun("no reader"), {"r": [1, 2, 3]}, 0.0)
    got = instance(got, nemik_store.Failed)
    That(got.why).equals("no reader")
    That(got.queues).equals({"r": [1, 2, 3]})


def test_a_refresh_stores_the_reader_output_and_the_queue_signature_it_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The result carries the whole output, the signature of the root, and a non-negative cost."""
    root = _setup(tmp_path, monkeypatch, _print(REPORT))
    That(nemik_refresh.refresh(root, spawn=_nothing)).equals(0)
    stored = nemik_store.read_stored(root)
    stored = instance(stored, nemik_store.Fresh)
    That(stored.output).equals(REPORT)
    That(stored.queues).equals(_signature(root))
    holds(stored.cpu_s >= 0.0)
    holds(stored.as_of > 0.0)


def test_the_signature_is_taken_before_the_reader_so_a_write_during_the_run_reads_stale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A queue written while the reader runs is newer than the stored key, so it is not current."""
    queue = tmp_path / "fleet" / REPO / ".claude" / "paths-forward.json"
    body = f"printf 'changed during the run' > '{queue}'\n" + _print(REPORT)
    root = _setup(tmp_path, monkeypatch, body)
    before = _signature(root)
    nemik_refresh.refresh(root, spawn=_nothing)
    stored = nemik_store.read_stored(root)
    stored = instance(stored, nemik_store.Fresh)
    That(stored.queues).equals(before)
    holds(not nemik_store.is_current(stored, _signature(root)))


def test_the_reader_runs_through_the_fence_with_its_memory_bound_and_no_swap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The fence stand-in records the flags it was given before it ran the reader."""
    root = _setup(tmp_path, monkeypatch, _print(REPORT))
    nemik_refresh.refresh(root, spawn=_nothing)
    argv = (tmp_path / "fence-argv.txt").read_text(encoding="utf-8")
    That(argv).equals(f"--mem|4G|--swap|0|--|{tmp_path / 'reader'}|--root|{root}|--digest|")


def test_a_held_lock_means_the_refresh_runs_nothing_and_stores_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One run at a time: a second refresh finds the lock taken and exits at once."""
    ran = tmp_path / "ran.txt"
    root = _setup(tmp_path, monkeypatch, f"echo x >> '{ran}'\n" + _print(REPORT))
    nemik_store.store_dir().mkdir(parents=True)
    with nemik_store.lock_path().open("a", encoding="utf-8") as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        That(nemik_refresh.refresh(root, spawn=_nothing)).equals(0)
    holds(not ran.exists())
    instance(nemik_store.read_stored(root), nemik_store.NoResult)


def test_a_refresh_releases_the_lock_when_it_ends(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """After a run the lock is free, so the next refresh is not refused."""
    root = _setup(tmp_path, monkeypatch, _print(REPORT))
    nemik_refresh.refresh(root, spawn=_nothing)
    with nemik_store.lock_path().open("a", encoding="utf-8") as later:
        fcntl.flock(later, fcntl.LOCK_EX | fcntl.LOCK_NB)


def test_a_finished_run_over_a_root_with_no_queue_is_a_failure_and_never_fresh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W4874: the reader passes a queue-less root as clean; that is not stored as Fresh."""
    root = _setup(tmp_path, monkeypatch, _print(REPORT))
    (root / REPO / ".claude" / "paths-forward.json").unlink()
    That(nemik_refresh.refresh(root, spawn=_nothing)).equals(0)
    stored = instance(nemik_store.read_stored(root), nemik_store.Failed)
    That(stored.why).equals(nemik_refresh.NO_QUEUE_WHY)


def test_a_failed_run_over_a_stored_finished_result_keeps_it_and_records_the_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W4874: the later failure rides on the earlier Fresh under the failing session's id."""
    root = _setup(tmp_path, monkeypatch, _print(REPORT))
    nemik_refresh.refresh(root, spawn=_nothing, caller="sess-a")
    monkeypatch.delenv("MIKEMOL_FENCE")
    nemik_refresh.refresh(root, spawn=_nothing, caller="sess-b")
    stored = instance(nemik_store.read_stored(root), nemik_store.Fresh)
    That(stored.output).equals(REPORT)
    That(stored.caller).equals("sess-a")
    failure = instance(stored.failure, nemik_store.Failure)
    That(failure.caller).equals("sess-b")
    Having(failure.why).contains("unfenced")


def test_a_later_finished_run_replaces_the_result_and_clears_the_kept_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W4874: a success is the new truth; the failure it followed is not carried forward."""
    root = _setup(tmp_path, monkeypatch, _print(REPORT))
    nemik_refresh.refresh(root, spawn=_nothing, caller="sess-a")
    monkeypatch.delenv("MIKEMOL_FENCE")
    nemik_refresh.refresh(root, spawn=_nothing, caller="sess-b")
    monkeypatch.setenv("MIKEMOL_FENCE", str(_script(tmp_path / "fence", FENCE_BODY)))
    nemik_refresh.refresh(root, spawn=_nothing, caller="sess-c")
    stored = instance(nemik_store.read_stored(root), nemik_store.Fresh)
    That(stored.caller).equals("sess-c")
    That(stored.failure).equals(nemik_store.NoFailure())


def test_the_session_id_is_on_the_argv_only_when_there_is_one(tmp_path: Path) -> None:
    """The refresh the prompt starts carries the asking session's id; none given adds no flag."""
    argv = nemik_refresh.refresh_argv(tmp_path, "sess-1")
    That(argv[-2:]).equals(["--caller", "sess-1"])
    holds("--caller" not in nemik_refresh.refresh_argv(tmp_path))


def test_no_reader_is_a_stored_failure_that_does_not_claim_clean(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With no reader named and none on PATH the stored result is a failure saying so."""
    root = _setup(tmp_path, monkeypatch, None)
    nemik_refresh.refresh(root, spawn=_nothing)
    stored = nemik_store.read_stored(root)
    stored = instance(stored, nemik_store.Failed)
    Having(stored.why).contains("not on PATH")


def test_no_fence_is_a_stored_failure_and_the_reader_is_never_run_unfenced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without a fence the reader is not run at all; the failure says it was never run unfenced."""
    ran = tmp_path / "ran.txt"
    root = _setup(tmp_path, monkeypatch, f"echo x >> '{ran}'\n" + _print(REPORT))
    monkeypatch.delenv("MIKEMOL_FENCE")
    nemik_refresh.refresh(root, spawn=_nothing)
    stored = nemik_store.read_stored(root)
    stored = instance(stored, nemik_store.Failed)
    Having(stored.why).contains("never run unfenced")
    holds(not ran.exists())


def test_exit_one_with_blocks_is_output_because_the_reader_says_findings_that_way(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The reader exits 1 when some repo violates; that is a result, not a failure."""
    root = _setup(tmp_path, monkeypatch, _print(REPORT, code=1))
    nemik_refresh.refresh(root, spawn=_nothing)
    stored = nemik_store.read_stored(root)
    stored = instance(stored, nemik_store.Fresh)
    That(stored.output).equals(REPORT)


def test_a_reader_killed_by_the_cpu_cap_after_printing_a_block_is_a_failure_not_a_partial_fleet(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Host review of W4342 r2: one block printed, then SIGXCPU, stores as a failure."""
    body = f"/bin/echo 'OK        alpha'\nkill -{int(signal.SIGXCPU)} $$\nsleep 5\n"
    root = _setup(tmp_path, monkeypatch, body)
    nemik_refresh.refresh(root, spawn=_nothing)
    stored = nemik_store.read_stored(root)
    stored = instance(stored, nemik_store.Failed)
    needed(stored.why.startswith("killed by SIGXCPU"))
    Having(stored.why).contains(f"{CPU_LIMIT} CPU-s per process")


def test_a_nonzero_exit_that_printed_blocks_is_still_a_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exit 3 is a crash whatever came out before it; the text does not decide."""
    root = _setup(tmp_path, monkeypatch, _print(REPORT, code=RC_THREE))
    nemik_refresh.refresh(root, spawn=_nothing)
    stored = nemik_store.read_stored(root)
    stored = instance(stored, nemik_store.Failed)
    needed(stored.why.startswith("exited 3"))


def test_an_unreadable_key_runs_no_reader_and_stores_a_failure_that_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With nothing to key a result by the reader is not run; the failure names the cause."""
    ran = tmp_path / "ran.txt"
    root = _setup(tmp_path, monkeypatch, f"echo x >> '{ran}'\n" + _print(REPORT))
    sealed = root / REPO / ".claude"
    sealed.chmod(0)
    try:
        That(nemik_refresh.refresh(root, spawn=_nothing)).equals(0)
    finally:
        sealed.chmod(0o755)
    stored = nemik_store.read_stored(root)
    stored = instance(stored, nemik_store.Failed)
    needed(stored.why.startswith("the queues could not be read:"))
    holds(not ran.exists())


def test_a_refresh_with_an_unwritable_store_says_so_in_its_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A store that cannot be written is a non-zero status, not a silent success."""
    root = _setup(tmp_path, monkeypatch, _print(REPORT))
    store = tmp_path / "state" / "mikemol" / "nemik-check"
    store.mkdir(parents=True)
    nemik_store.result_path(root).mkdir()
    That(nemik_refresh.refresh(root, spawn=_nothing)).equals(1)


def test_the_cost_is_sent_as_a_gauge_with_the_outcome_when_a_store_is_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The refresh sends its CPU seconds through mikemol-otlp, ok on success, failed on failure."""
    root = _setup(tmp_path, monkeypatch, _print(REPORT))
    monkeypatch.setenv("MIKEMOL_OTLP_BIN", "/otlp")
    monkeypatch.setenv("MIKEMOL_ENDPOINTS", "x")
    sent: list[list[str]] = []
    nemik_refresh.refresh(root, spawn=lambda argv: sent.append(list(argv)))
    That(len(sent)).equals(1)
    That(sent[0][:2]).equals(["/otlp", "metric"])
    That(sent[0][sent[0].index("--field") + 1]).equals("outcome=ok")
    That(sent[0][sent[0].index("--name") + 1]).equals("mikemol.nemik_check.refresh_cpu_seconds")
    holds(float(sent[0][sent[0].index("--value") + 1]) >= 0.0)
    monkeypatch.delenv("NEMIK_CHECK")
    nemik_refresh.refresh(root, spawn=lambda argv: sent.append(list(argv)))
    That(sent[1][sent[1].index("--field") + 1]).equals("outcome=failed")


def test_nothing_is_sent_without_a_binary_or_a_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No mikemol-otlp or no named store means the number is not shipped, and the run goes on."""
    _setup(tmp_path, monkeypatch, None)
    sent: list[list[str]] = []
    holds(
        not nemik_refresh.emit_metric(os.environ, 1.0, "ok", lambda argv: sent.append(list(argv)))
    )
    monkeypatch.setenv("MIKEMOL_OTLP_BIN", "/otlp")
    holds(
        not nemik_refresh.emit_metric(os.environ, 1.0, "ok", lambda argv: sent.append(list(argv)))
    )
    monkeypatch.setenv("MIKEMOL_ENDPOINTS", "x")

    def refuse(_argv: object) -> None:
        raise OSError

    holds(not nemik_refresh.emit_metric(os.environ, 1.0, "ok", refuse))
    needed(nemik_refresh.emit_metric(os.environ, 1.0, "ok", lambda argv: sent.append(list(argv))))
    That(len(sent)).equals(1)


def test_metric_argv_names_the_service_the_owning_repo_the_field_and_the_value() -> None:
    """One gauge: service, mtools as namespace (the owning repo), the outcome, the value to ms."""
    That(nemik_refresh.metric_argv("/o", 12.3456, "ok")).equals(
        [
            "/o",
            "metric",
            "--service",
            "mikemol-hooks",
            "--namespace",
            "mtools",
            "--field",
            "outcome=ok",
            "--name",
            "mikemol.nemik_check.refresh_cpu_seconds",
            "--value",
            "12.346",
        ]
    )


def test_the_limits_cap_cpu_and_forbid_core_files() -> None:
    """The refresh caps CPU at 1800 s, soft and hard, and core files at zero."""
    seen: list[tuple[int, tuple[int, int]]] = []
    nemik_refresh.apply_limits(lambda which, pair: seen.append((which, pair)))
    That(seen).equals(
        [(resource.RLIMIT_CPU, (CPU_LIMIT, CPU_LIMIT)), (resource.RLIMIT_CORE, (0, 0))]
    )


def test_the_command_the_prompt_starts_is_this_module_with_the_root_as_one_word(
    tmp_path: Path,
) -> None:
    """The interpreter, -m, the module and `--root <root>`."""
    root = tmp_path / "a b"
    argv = nemik_refresh.refresh_argv(root)
    That(argv[1:]).equals(["-m", "mikemol.hooks.nemik_refresh", "--root", str(root)])


def test_main_applies_the_limits_then_refreshes_the_named_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The entry sets the caps on itself before the reader can inherit them, then stores."""
    root = _setup(tmp_path, monkeypatch, _print(REPORT))
    order: list[str] = []
    monkeypatch.setattr(nemik_refresh, "apply_limits", lambda: order.append("limits"))
    That(nemik_refresh.main(["--root", str(root)])).equals(0)
    That(order).equals(["limits"])
    stored = nemik_store.read_stored(root)
    stored = instance(stored, nemik_store.Fresh)
    That(stored.output).equals(REPORT)


def test_the_cpu_a_child_used_is_counted_from_before_the_run(tmp_path: Path) -> None:
    """The reading is user plus system of finished children, and only grows."""
    before = nemik_refresh.children_cpu()
    burn = _script(tmp_path / "burn", "i=0\nwhile [ $i -lt 20000 ]; do i=$((i+1)); done\n")
    That(nemik_refresh.run_reader([str(burn)])).equals(nemik_refresh.Ran("", 0, ""))
    holds(nemik_refresh.children_cpu() > before)
