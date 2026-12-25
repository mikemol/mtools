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
    got = nemik_store.queue_signature(root)
    assert not isinstance(got, nemik_store.Unreadable)
    return got


def test_find_reader_prefers_env_then_path_then_names_what_it_looked_for(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W1774: the two places in their order; a runnable reader in a sibling checkout is ignored."""
    sibling = _script(tmp_path / "fleet" / "nemik" / ".venv" / "bin" / "nemik-check", "exit 0\n")
    on_path = _script(tmp_path / "pathbin" / "nemik-check", "exit 0\n")
    named = _script(tmp_path / "named", "exit 0\n")
    monkeypatch.setenv("PATH", str(on_path.parent))
    monkeypatch.setenv("NEMIK_CHECK", str(named))
    assert nemik_refresh.find_reader() == nemik_refresh.Found(str(named))
    monkeypatch.delenv("NEMIK_CHECK")
    assert nemik_refresh.find_reader() == nemik_refresh.Found(str(on_path))
    monkeypatch.setenv("PATH", str(tmp_path / "nothing"))
    assert sibling.exists()
    missing = nemik_refresh.find_reader()
    assert isinstance(missing, nemik_refresh.NotFound)
    assert "not named by NEMIK_CHECK and not on PATH" in missing.why
    assert "install a pinned copy" in missing.why


def test_find_reader_and_fence_skip_a_non_executable_env_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An env-named file without the execute bit is not a tool; the search goes on."""
    named = _script(tmp_path / "named", "exit 0\n")
    named.chmod(0o644)
    monkeypatch.setenv("NEMIK_CHECK", str(named))
    monkeypatch.setenv("MIKEMOL_FENCE", str(named))
    monkeypatch.setenv("PATH", str(tmp_path / "nothing"))
    assert isinstance(nemik_refresh.find_reader(), nemik_refresh.NotFound)
    assert isinstance(nemik_refresh.find_fence(), nemik_refresh.NotFound)
    assert nemik_refresh.is_runnable(_script(tmp_path / "x", "exit 0\n"))
    assert not nemik_refresh.is_runnable(tmp_path)


def test_find_fence_prefers_env_then_path_then_says_the_reader_is_never_run_unfenced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The fence is named by MIKEMOL_FENCE, else found on PATH; its absence is a refusal."""
    on_path = _script(tmp_path / "pathbin" / "mikemol-fence", "exit 0\n")
    named = _script(tmp_path / "named", "exit 0\n")
    monkeypatch.setenv("PATH", str(on_path.parent))
    monkeypatch.setenv("MIKEMOL_FENCE", str(named))
    assert nemik_refresh.find_fence() == nemik_refresh.Found(str(named))
    monkeypatch.delenv("MIKEMOL_FENCE")
    assert nemik_refresh.find_fence() == nemik_refresh.Found(str(on_path))
    monkeypatch.setenv("PATH", str(tmp_path / "nothing"))
    missing = nemik_refresh.find_fence()
    assert isinstance(missing, nemik_refresh.NotFound)
    assert "never run unfenced" in missing.why


def test_reader_argv_is_constants_plus_the_root_as_one_word(tmp_path: Path) -> None:
    """The argv is a list, the root is one element, and nothing is shell-joined."""
    root = tmp_path / "a b"
    assert nemik_refresh.reader_argv("/r", root) == ["/r", "--root", str(root), "--digest"]


def test_the_reader_is_wrapped_in_nice_ionice_and_the_fence_with_no_swap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Nice 19, then the idle I/O class, then the fence at 4G with swap 0, then the reader."""
    _script(tmp_path / "bin" / "nice", "exit 0\n")
    _script(tmp_path / "bin" / "ionice", "exit 0\n")
    monkeypatch.setenv("PATH", str(tmp_path / "bin"))
    got = nemik_refresh.bounded_argv(["reader", "--x"], "/fence")
    bin_dir = str(tmp_path / "bin")
    assert got == [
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


def test_a_host_without_nice_or_ionice_still_gets_the_fence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Priority is a courtesy and left out when absent; the fence is the bound and never is."""
    monkeypatch.setenv("PATH", str(tmp_path / "nothing"))
    got = nemik_refresh.bounded_argv(["reader"], "/fence")
    assert got == ["/fence", "--mem", "4G", "--swap", "0", "--", "reader"]


def test_run_reader_reports_what_ran_with_its_status_and_what_could_not_start(
    tmp_path: Path,
) -> None:
    """A finished run carries stdout and its status whatever the status; a missing one is NotRun."""
    ok = _script(tmp_path / "ok", "/bin/echo hi\n")
    assert nemik_refresh.run_reader([str(ok)]) == nemik_refresh.Ran("hi\n", 0, "")
    bad = _script(tmp_path / "bad", f"/bin/echo out\nexit {RC_TWO}\n")
    assert nemik_refresh.run_reader([str(bad)]) == nemik_refresh.Ran("out\n", RC_TWO, "")
    missing = nemik_refresh.run_reader([str(tmp_path / "no-such")])
    assert isinstance(missing, nemik_refresh.NotRun)
    assert missing.why.startswith("could not start:")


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
    assert isinstance(ran, nemik_refresh.Ran)
    assert ran.detail == 'File "x.py", line 1, in main / raise ValueError(1) / ValueError: boom'
    quiet = _script(tmp_path / "quiet", f"exit {RC_THREE}\n")
    assert nemik_refresh.run_reader([str(quiet)]) == nemik_refresh.Ran("", RC_THREE, "")


def test_only_the_readers_clean_and_findings_statuses_are_a_finished_run() -> None:
    """Statuses 0 and 1 keep the output; every other status, signals included, is a failure."""
    assert (nemik_refresh.READER_CLEAN, nemik_refresh.READER_FINDINGS) == (0, 1)
    for status in (0, 1):
        got = nemik_refresh.judge(nemik_refresh.Ran(REPORT, status, ""), {}, COST)
        assert isinstance(got, nemik_store.Fresh), status
        assert got.output == REPORT
        assert got.cpu_s == COST
    for status in (RC_TWO, RC_THREE, 127, -int(signal.SIGXCPU), -int(signal.SIGKILL)):
        got = nemik_refresh.judge(nemik_refresh.Ran(REPORT, status, ""), {}, COST)
        assert isinstance(got, nemik_store.Failed), status


def test_a_failure_says_how_it_ended_and_names_the_caps() -> None:
    """An exit says its number, a signal death says its name, both name both caps and the stderr."""
    exited = nemik_refresh.judge(nemik_refresh.Ran("", RC_THREE, "bad root"), {}, 0.0)
    assert isinstance(exited, nemik_store.Failed)
    assert exited.why.startswith("exited 3: bad root")
    killed = nemik_refresh.judge(nemik_refresh.Ran("", -int(signal.SIGXCPU), ""), {}, 0.0)
    assert isinstance(killed, nemik_store.Failed)
    assert killed.why.startswith("killed by SIGXCPU (caps:")
    for got in (exited, killed):
        assert f"{CPU_LIMIT} CPU-s per process" in got.why
        assert "4G memory with no swap" in got.why
    unknown = nemik_refresh.judge(nemik_refresh.Ran("", -200, ""), {}, 0.0)
    assert isinstance(unknown, nemik_store.Failed)
    assert unknown.why.startswith("killed by signal 200")


def test_a_reader_that_could_not_start_is_a_failure_with_its_reason() -> None:
    """NotRun becomes a Failed carrying its reason and the key it was taken under."""
    got = nemik_refresh.judge(nemik_refresh.NotRun("no reader"), {"r": [1, 2, 3]}, 0.0)
    assert isinstance(got, nemik_store.Failed)
    assert got.why == "no reader"
    assert got.queues == {"r": [1, 2, 3]}


def test_a_refresh_stores_the_reader_output_and_the_queue_signature_it_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The result carries the whole output, the signature of the root, and a non-negative cost."""
    root = _setup(tmp_path, monkeypatch, _print(REPORT))
    assert nemik_refresh.refresh(root, spawn=_nothing) == 0
    stored = nemik_store.read_stored()
    assert isinstance(stored, nemik_store.Fresh)
    assert stored.output == REPORT
    assert stored.queues == _signature(root)
    assert stored.cpu_s >= 0.0
    assert stored.as_of > 0.0


def test_the_signature_is_taken_before_the_reader_so_a_write_during_the_run_reads_stale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A queue written while the reader runs is newer than the stored key, so it is not current."""
    queue = tmp_path / "fleet" / REPO / ".claude" / "paths-forward.json"
    body = f"printf 'changed during the run' > '{queue}'\n" + _print(REPORT)
    root = _setup(tmp_path, monkeypatch, body)
    before = _signature(root)
    nemik_refresh.refresh(root, spawn=_nothing)
    stored = nemik_store.read_stored()
    assert isinstance(stored, nemik_store.Fresh)
    assert stored.queues == before
    assert not nemik_store.is_current(stored, _signature(root))


def test_the_reader_runs_through_the_fence_with_its_memory_bound_and_no_swap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The fence stand-in records the flags it was given before it ran the reader."""
    root = _setup(tmp_path, monkeypatch, _print(REPORT))
    nemik_refresh.refresh(root, spawn=_nothing)
    argv = (tmp_path / "fence-argv.txt").read_text(encoding="utf-8")
    assert argv == f"--mem|4G|--swap|0|--|{tmp_path / 'reader'}|--root|{root}|--digest|"


def test_a_held_lock_means_the_refresh_runs_nothing_and_stores_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """One run at a time: a second refresh finds the lock taken and exits at once."""
    ran = tmp_path / "ran.txt"
    root = _setup(tmp_path, monkeypatch, f"echo x >> '{ran}'\n" + _print(REPORT))
    nemik_store.store_dir().mkdir(parents=True)
    with nemik_store.lock_path().open("a", encoding="utf-8") as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        assert nemik_refresh.refresh(root, spawn=_nothing) == 0
    assert not ran.exists()
    assert isinstance(nemik_store.read_stored(), nemik_store.NoResult)


def test_a_refresh_releases_the_lock_when_it_ends(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """After a run the lock is free, so the next refresh is not refused."""
    root = _setup(tmp_path, monkeypatch, _print(REPORT))
    nemik_refresh.refresh(root, spawn=_nothing)
    with nemik_store.lock_path().open("a", encoding="utf-8") as later:
        fcntl.flock(later, fcntl.LOCK_EX | fcntl.LOCK_NB)


def test_no_reader_is_a_stored_failure_that_does_not_claim_clean(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With no reader named and none on PATH the stored result is a failure saying so."""
    root = _setup(tmp_path, monkeypatch, None)
    nemik_refresh.refresh(root, spawn=_nothing)
    stored = nemik_store.read_stored()
    assert isinstance(stored, nemik_store.Failed)
    assert "not on PATH" in stored.why


def test_no_fence_is_a_stored_failure_and_the_reader_is_never_run_unfenced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without a fence the reader is not run at all; the failure says it was never run unfenced."""
    ran = tmp_path / "ran.txt"
    root = _setup(tmp_path, monkeypatch, f"echo x >> '{ran}'\n" + _print(REPORT))
    monkeypatch.delenv("MIKEMOL_FENCE")
    nemik_refresh.refresh(root, spawn=_nothing)
    stored = nemik_store.read_stored()
    assert isinstance(stored, nemik_store.Failed)
    assert "never run unfenced" in stored.why
    assert not ran.exists()


def test_exit_one_with_blocks_is_output_because_the_reader_says_findings_that_way(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The reader exits 1 when some repo violates; that is a result, not a failure."""
    root = _setup(tmp_path, monkeypatch, _print(REPORT, code=1))
    nemik_refresh.refresh(root, spawn=_nothing)
    stored = nemik_store.read_stored()
    assert isinstance(stored, nemik_store.Fresh)
    assert stored.output == REPORT


def test_a_reader_killed_by_the_cpu_cap_after_printing_a_block_is_a_failure_not_a_partial_fleet(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Host review of W4342 r2: one block printed, then SIGXCPU, stores as a failure."""
    body = f"/bin/echo 'OK        alpha'\nkill -{int(signal.SIGXCPU)} $$\nsleep 5\n"
    root = _setup(tmp_path, monkeypatch, body)
    nemik_refresh.refresh(root, spawn=_nothing)
    stored = nemik_store.read_stored()
    assert isinstance(stored, nemik_store.Failed)
    assert stored.why.startswith("killed by SIGXCPU")
    assert f"{CPU_LIMIT} CPU-s per process" in stored.why


def test_a_nonzero_exit_that_printed_blocks_is_still_a_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exit 3 is a crash whatever came out before it; the text does not decide."""
    root = _setup(tmp_path, monkeypatch, _print(REPORT, code=RC_THREE))
    nemik_refresh.refresh(root, spawn=_nothing)
    stored = nemik_store.read_stored()
    assert isinstance(stored, nemik_store.Failed)
    assert stored.why.startswith("exited 3")


def test_an_unreadable_key_runs_no_reader_and_stores_a_failure_that_says_so(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With nothing to key a result by the reader is not run; the failure names the cause."""
    ran = tmp_path / "ran.txt"
    root = _setup(tmp_path, monkeypatch, f"echo x >> '{ran}'\n" + _print(REPORT))
    sealed = root / REPO / ".claude"
    sealed.chmod(0)
    try:
        assert nemik_refresh.refresh(root, spawn=_nothing) == 0
    finally:
        sealed.chmod(0o755)
    stored = nemik_store.read_stored()
    assert isinstance(stored, nemik_store.Failed)
    assert stored.why.startswith("the queues could not be read:")
    assert not ran.exists()


def test_a_refresh_with_an_unwritable_store_says_so_in_its_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A store that cannot be written is a non-zero status, not a silent success."""
    root = _setup(tmp_path, monkeypatch, _print(REPORT))
    store = tmp_path / "state" / "mikemol" / "nemik-check"
    store.mkdir(parents=True)
    (store / "fleet.json").mkdir()
    assert nemik_refresh.refresh(root, spawn=_nothing) == 1


def test_the_cost_is_sent_as_a_gauge_with_the_outcome_when_a_store_is_named(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The refresh sends its CPU seconds through mikemol-otlp, ok on success, failed on failure."""
    root = _setup(tmp_path, monkeypatch, _print(REPORT))
    monkeypatch.setenv("MIKEMOL_OTLP_BIN", "/otlp")
    monkeypatch.setenv("MIKEMOL_ENDPOINTS", "x")
    sent: list[list[str]] = []
    nemik_refresh.refresh(root, spawn=lambda argv: sent.append(list(argv)))
    assert len(sent) == 1
    assert sent[0][:2] == ["/otlp", "metric"]
    assert sent[0][sent[0].index("--field") + 1] == "outcome=ok"
    assert sent[0][sent[0].index("--name") + 1] == "mikemol.nemik_check.refresh_cpu_seconds"
    assert float(sent[0][sent[0].index("--value") + 1]) >= 0.0
    monkeypatch.delenv("NEMIK_CHECK")
    nemik_refresh.refresh(root, spawn=lambda argv: sent.append(list(argv)))
    assert sent[1][sent[1].index("--field") + 1] == "outcome=failed"


def test_nothing_is_sent_without_a_binary_or_a_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """No mikemol-otlp or no named store means the number is not shipped, and the run goes on."""
    _setup(tmp_path, monkeypatch, None)
    sent: list[list[str]] = []
    assert not nemik_refresh.emit_metric(
        os.environ, 1.0, "ok", lambda argv: sent.append(list(argv))
    )
    monkeypatch.setenv("MIKEMOL_OTLP_BIN", "/otlp")
    assert not nemik_refresh.emit_metric(
        os.environ, 1.0, "ok", lambda argv: sent.append(list(argv))
    )
    monkeypatch.setenv("MIKEMOL_ENDPOINTS", "x")

    def refuse(_argv: object) -> None:
        raise OSError

    assert not nemik_refresh.emit_metric(os.environ, 1.0, "ok", refuse)
    assert nemik_refresh.emit_metric(os.environ, 1.0, "ok", lambda argv: sent.append(list(argv)))
    assert len(sent) == 1


def test_metric_argv_names_the_service_the_owning_repo_the_field_and_the_value() -> None:
    """One gauge: service, mtools as namespace (the owning repo), the outcome, the value to ms."""
    assert nemik_refresh.metric_argv("/o", 12.3456, "ok") == [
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


def test_the_limits_cap_cpu_and_forbid_core_files() -> None:
    """The refresh caps CPU at 1800 s, soft and hard, and core files at zero."""
    seen: list[tuple[int, tuple[int, int]]] = []
    nemik_refresh.apply_limits(lambda which, pair: seen.append((which, pair)))
    assert seen == [
        (resource.RLIMIT_CPU, (CPU_LIMIT, CPU_LIMIT)),
        (resource.RLIMIT_CORE, (0, 0)),
    ]


def test_the_command_the_prompt_starts_is_this_module_with_the_root_as_one_word(
    tmp_path: Path,
) -> None:
    """The interpreter, -m, the module and `--root <root>`."""
    root = tmp_path / "a b"
    argv = nemik_refresh.refresh_argv(root)
    assert argv[1:] == ["-m", "mikemol.hooks.nemik_refresh", "--root", str(root)]


def test_main_applies_the_limits_then_refreshes_the_named_root(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The entry sets the caps on itself before the reader can inherit them, then stores."""
    root = _setup(tmp_path, monkeypatch, _print(REPORT))
    order: list[str] = []
    monkeypatch.setattr(nemik_refresh, "apply_limits", lambda: order.append("limits"))
    assert nemik_refresh.main(["--root", str(root)]) == 0
    assert order == ["limits"]
    stored = nemik_store.read_stored()
    assert isinstance(stored, nemik_store.Fresh)
    assert stored.output == REPORT


def test_the_cpu_a_child_used_is_counted_from_before_the_run(tmp_path: Path) -> None:
    """The reading is user plus system of finished children, and only grows."""
    before = nemik_refresh.children_cpu()
    burn = _script(tmp_path / "burn", "i=0\nwhile [ $i -lt 20000 ]; do i=$((i+1)); done\n")
    assert nemik_refresh.run_reader([str(burn)]) == nemik_refresh.Ran("", 0, "")
    assert nemik_refresh.children_cpu() > before
