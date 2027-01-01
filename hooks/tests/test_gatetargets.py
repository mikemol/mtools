# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `mikemol-gate-targets`: a gate's fresh targets become rows, cached ones do not.

W1783, W1735. ⚑ THE CACHED RESULT IS THE NEGATIVE CONTROL: a result bazel replayed is not a
measurement of this run, so no row may carry it, and the per-run count says how many were fresh,
zero included. The build events are written by the test in bazel's own shape (read from a real
`--build_event_json_file`), the logs are files under `tmp_path`, and the send is a recording seam,
so nothing here starts a process or reaches a store.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import TYPE_CHECKING

from mikemol.expect import Having, That, holds, instance, needed

from mikemol.hooks import commit_span, gatetargets

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator, Sequence

    import pytest

_MUTANT = "//hooks:mutants_17"
_PYTEST = "//hooks:test_gatejobs"
_OTHER = "//hooks:ruff"
_START_MS = 1_792_000_000_000
_WALL_MS = 12_500
_FINISHED_NS = (_START_MS + _WALL_MS) * gatetargets.MILLIS
_NOW_NS = 7
_LOG = "x\nshard cpu=63.5s workers=4 idle_wall=15.9s\ny\n"
_PEAK_LOG = "x\nshard cpu=63.5s workers=1 idle_wall=15.9s peak_rss_mb=812\ny\n"
_PEAK_MB = 812.0
_CPU_S = 63.5
_CHILDREN = 4
_WALL_S = 12.5
_RETRY_WALL_MS = 2000
_RETRY_WALL_S = 2.0
_STARTED_EVENT = '{"id": {"started": {}}}'
_ONE = 1
_TWO = 2
_SUMMED_CPU_S = 40.3
_SUMMED_CHILDREN = 6


def _event(
    label: str,
    *,
    cached: bool = False,
    remote: bool = False,
    wall_ms: int = _WALL_MS,
    status: str | None = gatetargets.PASSED,
) -> str:
    info: dict[str, object] = {"cachedRemotely": remote}
    result: dict[str, object] = {
        "testAttemptDurationMillis": str(wall_ms),
        "testAttemptStartMillisEpoch": str(_START_MS),
        "cachedLocally": cached,
        "executionInfo": info,
    }
    if status is not None:
        result["status"] = status
    key: dict[str, object] = {"label": label, "run": 1, "shard": 1, "attempt": 1}
    event: dict[str, object] = {"id": {"testResult": key}, "testResult": result}
    return json.dumps(event)


def _reader(logs: dict[str, str]) -> gatetargets.Reader:
    def read(label: str) -> str | None:
        return logs.get(label)

    return read


def _names(rows: Sequence[gatetargets.Row]) -> list[object]:
    return [row["name"] for row in rows]


def test_a_test_result_gives_its_label_wall_time_and_finish_time() -> None:
    """The build event's fields, converted: milliseconds to seconds, start plus wall to ns."""
    [result] = gatetargets.results_of([_event(_MUTANT)])
    expected = gatetargets.Result(
        _MUTANT, _WALL_S, cached=False, finished_ns=_FINISHED_NS, status=gatetargets.PASSED
    )
    That(result).equals(expected)


def test_a_replayed_result_is_cached_whether_locally_or_remotely() -> None:
    """Both cache flags mean the measurement is an old one."""
    needed(gatetargets.results_of([_event(_MUTANT, cached=True)])[0].cached)
    needed(gatetargets.results_of([_event(_PYTEST, remote=True)])[0].cached)
    holds(not gatetargets.results_of([_event(_OTHER)])[0].cached)


def test_noise_in_the_file_is_skipped_and_the_last_attempt_of_a_target_wins() -> None:
    """Not JSON, not a test result, a label that is no label: skipped; a retry replaces."""
    lines = [
        "not json",
        _STARTED_EVENT,
        _event("not a label"),
        _event(_MUTANT, wall_ms=1000),
        _event(_PYTEST),
        _event(_MUTANT, wall_ms=_RETRY_WALL_MS),
    ]
    results = gatetargets.results_of(lines)
    That([r.label for r in results]).equals([_MUTANT, _PYTEST])
    That(results[0].wall_s).equals(_RETRY_WALL_S)


def test_a_kind_is_mutants_pytest_or_other() -> None:
    """The three kinds the contract names, and the bare target of an unsharded grid."""
    That(gatetargets.kind_of(_MUTANT)).equals(gatetargets.MUTANTS)
    That(gatetargets.kind_of("//ratchet:mutants")).equals(gatetargets.MUTANTS)
    That(gatetargets.kind_of(_PYTEST)).equals(gatetargets.PYTEST)
    That(gatetargets.kind_of(_OTHER)).equals(gatetargets.OTHER)


def test_the_shard_line_gives_cpu_seconds_and_children_or_nothing() -> None:
    """W1769's line is read from anywhere in a log; no line, no values."""
    That(gatetargets.shard_line(_LOG)).equals((_CPU_S, _CHILDREN))
    That(gatetargets.shard_line("no such line\n")).is_same(None)


def test_the_retired_children_token_is_no_shard_line() -> None:
    """W2807: the line says `workers=`, so a log that still says `children=` reads as no line."""
    old = _LOG.replace("workers=", "children=")
    That(gatetargets.shard_line(old)).is_same(None)
    That(gatetargets.peak_rss_lines(_PEAK_LOG.replace("workers=", "children="))).equals([])


def test_the_peak_rss_line_gives_megabytes_and_a_line_without_it_gives_nothing() -> None:
    """W3385: a py_test's peak is read; a mutants shard line, which has none, reads as empty."""
    That(gatetargets.peak_rss_lines(_PEAK_LOG)).equals([_PEAK_MB])
    That(gatetargets.peak_rss_lines(_LOG)).equals([])
    That(gatetargets.peak_rss_lines("peak_rss_mb=9\n")).equals([])


def test_a_pytest_target_whose_line_states_a_peak_gets_a_peak_row_after_children() -> None:
    """W3385: the series a memory capacity is sized from, labelled like the CPU row."""
    results = gatetargets.results_of([_event(_PYTEST)])
    rows = gatetargets.rows_of(results, _reader({_PYTEST: _PEAK_LOG}), _NOW_NS)
    That(_names(rows)[-3:]).equals([gatetargets.CPU, gatetargets.CHILDREN, gatetargets.PEAK_RSS])
    That(rows[-1]["value"]).equals(_PEAK_MB)
    That(rows[-1]["time_ns"]).equals(_FINISHED_NS)
    That(rows[-1]["fields"]).equals({"target": _PYTEST, "kind": gatetargets.PYTEST})


def test_a_log_without_a_peak_gets_no_peak_row_and_the_old_rows_are_unchanged() -> None:
    """The negative control: the plain shard line gives no memory sample, never a zero."""
    results = gatetargets.results_of([_event(_PYTEST)])
    rows = gatetargets.rows_of(results, _reader({_PYTEST: _LOG}), _NOW_NS)
    Having(_names(rows)).lacks(gatetargets.PEAK_RSS)


def test_a_log_is_read_from_the_package_and_target_directory(tmp_path: Path) -> None:
    """`testlogs/<package>/<name>/test.log`; an absent file reads as None."""
    folder = tmp_path / "hooks" / "mutants_17"
    folder.mkdir(parents=True)
    (folder / "test.log").write_text(_LOG, encoding="utf-8")
    read = gatetargets.log_reader(tmp_path)
    That(read(_MUTANT)).equals(_LOG)
    That(read("//hooks:absent")).is_same(None)


def _shard_log(tmp_path: Path, name: str, text: str) -> None:
    folder = tmp_path / "hooks" / "test_gatejobs" / name
    folder.mkdir(parents=True)
    (folder / "test.log").write_text(text, encoding="utf-8")


def _line(cpu: str, workers: int) -> str:
    return f"shard cpu={cpu}s workers={workers} idle_wall=1.0s\n"


def test_the_shard_line_of_a_sharded_text_is_the_sum_over_its_lines() -> None:
    """W3284: three shards' lines are one target's CPU and children, not the first line's."""
    text = _line("12.0", 1) + _line("16.5", 2) + _line("11.8", 3)
    summed = needed(gatetargets.shard_line(text))
    That((round(summed[0], 1), summed[1])).equals((_SUMMED_CPU_S, _SUMMED_CHILDREN))


def test_a_sharded_target_reads_its_shard_logs_in_shard_order(tmp_path: Path) -> None:
    """W3284: no top-level `test.log`; the shard logs are joined, whatever the listing order."""
    for number in (3, 1, 2):
        _shard_log(tmp_path, f"shard_{number}_of_3", f"log {number}\n")
    read = gatetargets.log_reader(tmp_path)(_PYTEST)
    That(read).equals("log 1\n\nlog 2\n\nlog 3\n")


def test_a_partial_or_mixed_set_of_shard_logs_reads_as_none(tmp_path: Path) -> None:
    """W3284: a sum that misses a shard is worse than no row, so two of three reads as None."""
    _shard_log(tmp_path, "shard_1_of_3", "a\n")
    _shard_log(tmp_path, "shard_3_of_3", "c\n")
    That(gatetargets.log_reader(tmp_path)(_PYTEST)).is_same(None)
    _shard_log(tmp_path, "shard_2_of_2", "b\n")
    That(gatetargets.log_reader(tmp_path)(_PYTEST)).is_same(None)


def test_a_stale_shard_set_beside_a_new_one_reads_as_none_whatever_the_listing_order(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W3284: three shards gone to two leave `_of_3` beside `_of_2`; neither is the current set."""
    for number in (1, 2, 3):
        _shard_log(tmp_path, f"shard_{number}_of_3", f"old {number}\n")
    for number in (1, 2):
        _shard_log(tmp_path, f"shard_{number}_of_2", f"new {number}\n")
    listing = Path.iterdir
    for backwards in (False, True):

        def ordered(
            self: Path,
            *,
            backwards: bool = backwards,
            listing: Callable[[Path], Iterator[Path]] = listing,
        ) -> Iterator[Path]:
            return iter(sorted(listing(self), reverse=backwards))

        monkeypatch.setattr(Path, "iterdir", ordered)
        That(gatetargets.log_reader(tmp_path)(_PYTEST)).is_same(None)


def test_a_shard_directory_wins_over_a_leftover_top_level_log(tmp_path: Path) -> None:
    """W3284: a `test.log` from before the target was sharded is not read again."""
    _shard_log(tmp_path, "shard_1_of_1", "fresh\n")
    (tmp_path / "hooks" / "test_gatejobs" / "test.log").write_text("stale\n", encoding="utf-8")
    That(gatetargets.log_reader(tmp_path)(_PYTEST)).equals("fresh\n")


def test_a_fresh_mutants_target_gives_wall_cpu_and_children_rows_at_its_finish_time() -> None:
    """The per-run count leads; the target's rows carry the target and kind and its own time."""
    results = gatetargets.results_of([_event(_MUTANT)])
    rows = gatetargets.rows_of(results, _reader({_MUTANT: _LOG}), _NOW_NS)
    That(_names(rows)).equals(
        [
            gatetargets.EMITTED,
            gatetargets.WALL,
            gatetargets.FAILED,
            gatetargets.CPU,
            gatetargets.CHILDREN,
        ]
    )
    That(rows[0]["value"]).equals(_ONE)
    That(rows[0]["time_ns"]).equals(_NOW_NS)
    cpu = rows[3]
    That(cpu["value"]).equals(_CPU_S)
    That(cpu["time_ns"]).equals(_FINISHED_NS)
    That(cpu["fields"]).equals({"target": _MUTANT, "kind": gatetargets.MUTANTS})


def test_a_cached_target_gives_no_rows_and_a_fully_cached_run_says_zero() -> None:
    """The negative control: nothing from a replayed result, and the count is 0, not absent."""
    results = gatetargets.results_of([_event(_MUTANT, cached=True), _event(_PYTEST, cached=True)])
    rows = gatetargets.rows_of(results, _reader({_MUTANT: _LOG}), _NOW_NS)
    That(_names(rows)).equals([gatetargets.EMITTED])
    holds(not rows[0]["value"])


def test_a_pytest_target_with_the_shard_line_gets_cpu_rows_and_a_log_without_it_gets_none() -> None:
    """W1876: a sharded plain test is sampled like a mutants shard; no line, no CPU row."""
    results = gatetargets.results_of([_event(_PYTEST), _event(_MUTANT)])
    rows = gatetargets.rows_of(results, _reader({_PYTEST: _LOG, _MUTANT: "no line"}), _NOW_NS)
    wall, failed = gatetargets.WALL, gatetargets.FAILED
    cpu, children = gatetargets.CPU, gatetargets.CHILDREN
    That(_names(rows)).equals([gatetargets.EMITTED, wall, failed, cpu, children, wall, failed])
    That(rows[0]["value"]).equals(_TWO)
    That(rows[3]["fields"]).equals({"target": _PYTEST, "kind": gatetargets.PYTEST})


def test_an_other_target_with_the_shard_line_gets_cpu_rows_and_one_without_gets_none() -> None:
    """W3527: the line's presence decides, not the target's kind (luthen's checks are `other`)."""
    results = gatetargets.results_of([_event(_OTHER)])
    with_line = gatetargets.rows_of(results, _reader({_OTHER: _LOG}), _NOW_NS)
    without = gatetargets.rows_of(results, _reader({_OTHER: "no line"}), _NOW_NS)
    That(_names(with_line)[-2:]).equals([gatetargets.CPU, gatetargets.CHILDREN])
    That(with_line[-2]["fields"]).equals({"target": _OTHER, "kind": gatetargets.OTHER})
    Having(_names(without)).lacks(gatetargets.CPU)


_CELL_LOG = (
    "cell cpu=34.0s src/a.py::f killed by tests/t.py::t (control: passed on the unmutated module)\n"
    "cell cpu=14.0s src/b.py::g survived\n"
    "cell cpu=x src/c.py::h garbled\n"
    "cells cpu=48.0s shard cpu=63.5s unattributed=15.5s\n"
) + _LOG
_CELL_A = 34.0
_CELL_B = 14.0


def test_the_cell_lines_give_each_cells_stable_id_and_cpu_and_skip_a_garbled_line() -> None:
    """W2804: `cell cpu=Ns <id>` per cell; the summary line and a non-number are not cells."""
    That(gatetargets.cell_lines(_CELL_LOG)).equals(
        [("src/a.py::f", _CELL_A), ("src/b.py::g", _CELL_B)]
    )
    That(gatetargets.cell_lines("no cells here\n")).equals([])


def test_a_fresh_mutants_target_gives_one_cell_row_per_cell_keyed_by_its_stable_id() -> None:
    """The labels are target, kind and cell: the cell is the runner's id, never a run id."""
    results = gatetargets.results_of([_event(_MUTANT)])
    rows = gatetargets.rows_of(results, _reader({_MUTANT: _CELL_LOG}), _NOW_NS)
    cells = [row for row in rows if row["name"] == gatetargets.CELL_CPU]
    That([row["value"] for row in cells]).equals([_CELL_A, _CELL_B])
    That(cells[0]["time_ns"]).equals(_FINISHED_NS)
    That(cells[0]["fields"]).equals(
        {"target": _MUTANT, "kind": gatetargets.MUTANTS, "cell": "src/a.py::f"}
    )
    again = gatetargets.rows_of(results, _reader({_MUTANT: _CELL_LOG}), _NOW_NS + _ONE)
    same = [row["fields"] for row in again if row["name"] == gatetargets.CELL_CPU]
    That(same).equals([row["fields"] for row in cells])


def test_a_pytest_target_and_a_cached_mutants_target_give_no_cell_rows() -> None:
    """Only a fresh mutants shard has cells; a pytest log with cell-shaped lines does not."""
    pytest_rows = gatetargets.rows_of(
        gatetargets.results_of([_event(_PYTEST)]), _reader({_PYTEST: _CELL_LOG}), _NOW_NS
    )
    cached_rows = gatetargets.rows_of(
        gatetargets.results_of([_event(_MUTANT, cached=True)]),
        _reader({_MUTANT: _CELL_LOG}),
        _NOW_NS,
    )
    Having(_names(pytest_rows)).lacks(gatetargets.CELL_CPU)
    Having(_names(cached_rows)).lacks(gatetargets.CELL_CPU)


def test_a_target_that_did_not_pass_is_one_and_a_passing_one_is_zero() -> None:
    """The target half of a failure history: 1.0 for any final status but PASSED, else 0.0."""
    lines = [
        _event(_MUTANT, status="FAILED"),
        _event(_PYTEST, status="TIMEOUT"),
        _event(_OTHER, status=gatetargets.PASSED),
    ]
    rows = gatetargets.rows_of(gatetargets.results_of(lines), _reader({}), _NOW_NS)
    failed = [(row["fields"], row["value"]) for row in rows if row["name"] == gatetargets.FAILED]
    That(failed).equals(
        [
            ({"target": _MUTANT, "kind": gatetargets.MUTANTS}, 1.0),
            ({"target": _PYTEST, "kind": gatetargets.PYTEST}, 1.0),
            ({"target": _OTHER, "kind": gatetargets.OTHER}, 0.0),
        ]
    )


def test_a_result_with_no_status_gives_no_failed_row_and_a_replay_gives_none() -> None:
    """No status is no claim either way, and a cached result is not this run's."""
    lines = [_event(_MUTANT, status=None), _event(_PYTEST, cached=True, status="FAILED")]
    rows = gatetargets.rows_of(gatetargets.results_of(lines), _reader({}), _NOW_NS)
    Having(_names(rows)).lacks(gatetargets.FAILED)


def test_rows_are_chunked_and_every_one_carries_the_repo_label() -> None:
    """One `metrics` child per CHUNK rows, JSON lines on its stdin, `repo` on every row."""
    row = gatetargets.rows_of([], _reader({}), _NOW_NS)[0]
    sends = gatetargets.plan("/bin/otlp", "mtools", [row] * (gatetargets.CHUNK + _ONE))
    That(len(sends)).equals(_TWO)
    argv, text = sends[0]
    That(argv[:_TWO]).equals(["/bin/otlp", "metrics"])
    That(argv[argv.index("--namespace") + _ONE]).equals("mtools")
    lines = text.splitlines()
    That(len(lines)).equals(gatetargets.CHUNK)
    Having(lines[0]).contains('"repo": "mtools"')


def test_nothing_is_sent_without_a_binary_or_a_store_and_a_failed_spawn_is_false(
    tmp_path: Path,
) -> None:
    """Best effort: no program, no store, an OS error all return False and raise nothing."""
    sent: list[str] = []
    rows = gatetargets.rows_of([], _reader({}), _NOW_NS)

    def record(argv: Sequence[str], text: str) -> None:
        del argv
        sent.append(text)

    def broken(argv: Sequence[str], text: str) -> None:
        del argv, text
        raise OSError

    named = {commit_span.BIN_ENV: "/bin/otlp", commit_span.ENDPOINTS_ENV: "x"}
    holds(not gatetargets.emit("mtools", rows, {"HOME": str(tmp_path)}, record))
    holds(not gatetargets.emit("mtools", rows, {commit_span.BIN_ENV: "/bin/otlp"}, record))
    holds(not sent)
    needed(gatetargets.emit("mtools", rows, named, record))
    That(len(sent)).equals(_ONE)
    holds(not gatetargets.emit("mtools", rows, named, broken))


def test_main_reads_the_files_and_reports_and_a_wrong_call_is_usage(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The entry: three arguments or usage; an unreadable BEP is usage; success prints counts."""
    bep = tmp_path / "bep.json"
    bep.write_text(_event(_MUTANT) + "\n" + _event(_PYTEST, cached=True) + "\n", encoding="utf-8")
    monkeypatch.delenv(commit_span.BIN_ENV, raising=False)
    monkeypatch.delenv(commit_span.ENDPOINTS_ENV, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    holds(not gatetargets.main(["mtools", str(bep), str(tmp_path)]))
    Having(capsys.readouterr().out).contains("1 fresh of 2, sent=False")
    That(gatetargets.main(["mtools"])).equals(gatetargets.EXIT_USAGE)
    missing = gatetargets.main(["mtools", str(tmp_path / "absent"), str(tmp_path)])
    That(missing).equals(gatetargets.EXIT_USAGE)


_RUN_S = 90.0


def _build_events(start_ms: int | str, finish_ms: int | str) -> list[str]:
    started: dict[str, object] = {"id": {"started": {}}, "started": {"startTimeMillis": start_ms}}
    finished: dict[str, object] = {
        "id": {"buildFinished": {}},
        "finished": {"overallSuccess": True, "finishTimeMillis": finish_ms},
    }
    return [json.dumps(started), json.dumps(finished)]


def test_the_gate_wall_time_is_the_finished_event_minus_the_started_one() -> None:
    """int64 milliseconds arrive as JSON strings; the difference is seconds."""
    That(gatetargets.run_seconds(_build_events("1000", "91000"))).equals(_RUN_S)
    That(gatetargets.run_seconds(_build_events(1000, 91000))).equals(_RUN_S)


def test_a_gate_wall_time_needs_both_events_in_order_or_it_is_none() -> None:
    """One event, no event, a finish before the start and a non-number each say nothing."""
    started, finished = _build_events("1000", "91000")
    That(gatetargets.run_seconds([started, "not json"])).is_same(None)
    That(gatetargets.run_seconds([finished])).is_same(None)
    That(gatetargets.run_seconds([])).is_same(None)
    That(gatetargets.run_seconds(_build_events("91000", "1000"))).is_same(None)
    That(gatetargets.run_seconds(_build_events("soon", "later"))).is_same(None)


def test_main_sends_the_gate_wall_time_beside_the_target_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The run row has no target or kind and rides in the same batch as the others."""
    bep = tmp_path / "bep.json"
    lines = [*_build_events("1000", "91000"), _event(_PYTEST)]
    bep.write_text("\n".join(lines) + "\n", encoding="utf-8")
    monkeypatch.setenv(commit_span.BIN_ENV, "/bin/otlp")
    monkeypatch.setenv(commit_span.ENDPOINTS_ENV, "x")
    sent: list[str] = []

    def record(argv: Sequence[str], text: str) -> None:
        del argv
        sent.append(text)

    holds(not gatetargets.main(["mtools", str(bep), str(tmp_path)], record))
    last = sent[-1].splitlines()[-1]
    Having(last).contains(f'"name": "{gatetargets.RUN_SECONDS}"')
    Having(last).contains(f'"value": {_RUN_S}')
    Having(last).contains('"fields": {"repo": "mtools"}')


_SHORT_MS = 3000
_LONG_MS = 9000
_LONG_S = 9.0
_OLD_NS = 1_000_000_000
_RUN_NS = 5_000_000_000
_FAILED = "FAILED"
_REFUSALS = 1


def _shard_event(
    label: str,
    shard: int,
    *,
    wall_ms: int = _WALL_MS,
    status: str | None = gatetargets.PASSED,
    cached: bool = False,
) -> str:
    # The same event as `_event`, from shard number `shard` (bazel sends one event a shard).
    made = _event(label, cached=cached, wall_ms=wall_ms, status=status)
    return made.replace('"shard": 1', f'"shard": {shard}')


def _aged(log: Path, ns: int) -> None:
    os.utime(log, ns=(ns, ns))


def test_the_shards_of_one_target_are_one_result_with_the_longest_wall_and_any_failure() -> None:
    """W4328: a failed shard before a passing one is still a failure, and the wall is the max."""
    lines = [
        _shard_event(_PYTEST, 1, wall_ms=_SHORT_MS, status=_FAILED),
        _shard_event(_PYTEST, 2, wall_ms=_LONG_MS),
        _shard_event(_PYTEST, 3, wall_ms=_RETRY_WALL_MS),
    ]
    [result] = gatetargets.results_of(lines)
    That(result.wall_s).equals(_LONG_S)
    That(result.status).equals(_FAILED)
    That(result.finished_ns).equals((_START_MS + _LONG_MS) * gatetargets.MILLIS)
    holds(not result.cached)


def test_a_target_passes_and_is_cached_only_when_every_one_of_its_shards_does() -> None:
    """W4328: the merge reads all shards, so a passing last shard cannot stand for the target."""
    [passed] = gatetargets.results_of([_shard_event(_PYTEST, 1), _shard_event(_PYTEST, 2)])
    That(passed.status).equals(gatetargets.PASSED)
    mixed = [_shard_event(_PYTEST, 1, cached=True), _shard_event(_PYTEST, 2)]
    holds(not gatetargets.results_of(mixed)[0].cached)
    both = [_shard_event(_PYTEST, 1, cached=True), _shard_event(_PYTEST, 2, cached=True)]
    needed(gatetargets.results_of(both)[0].cached)


def test_a_retried_shard_is_one_attempt_and_its_siblings_still_count() -> None:
    """W4328: the last attempt of a SHARD wins; another shard is neither replaced nor dropped."""
    lines = [
        _shard_event(_PYTEST, 1, wall_ms=1000),
        _shard_event(_PYTEST, 2, wall_ms=_SHORT_MS),
        _shard_event(_PYTEST, 1, wall_ms=_RETRY_WALL_MS),
    ]
    [result] = gatetargets.results_of(lines)
    That(result.wall_s).equals(_SHORT_MS / 1000.0)


def test_a_log_older_than_the_run_is_refused_by_name_and_never_read(tmp_path: Path) -> None:
    """W5044: the mtime before the run's start sends no value and names the label."""
    folder = tmp_path / "hooks" / "test_gatejobs"
    folder.mkdir(parents=True)
    (folder / "test.log").write_text(_LOG, encoding="utf-8")
    _aged(folder / "test.log", _OLD_NS)
    read = gatetargets.log_reader(tmp_path, _RUN_NS)
    That(read(_PYTEST)).is_same(None)
    That(read.refused).equals([_PYTEST])
    unbounded = gatetargets.log_reader(tmp_path)
    That(unbounded(_PYTEST)).equals(_LOG)
    That(unbounded.refused).equals([])
    _aged(folder / "test.log", _RUN_NS)
    fresh = gatetargets.log_reader(tmp_path, _RUN_NS)
    That(fresh(_PYTEST)).equals(_LOG)
    That(fresh.refused).equals([])


def test_an_old_top_log_beside_fresh_shard_logs_gives_the_shards_and_an_old_shard_refuses(
    tmp_path: Path,
) -> None:
    """W5044: the leftover is never read; one stale shard log refuses the whole target."""
    for number in (1, 2):
        _shard_log(tmp_path, f"shard_{number}_of_2", f"fresh {number}\n")
    top = tmp_path / "hooks" / "test_gatejobs" / "test.log"
    top.write_text("stale\n", encoding="utf-8")
    _aged(top, _OLD_NS)
    read = gatetargets.log_reader(tmp_path, _RUN_NS)
    That(read(_PYTEST)).equals("fresh 1\n\nfresh 2\n")
    That(read.refused).equals([])
    _aged(tmp_path / "hooks" / "test_gatejobs" / "shard_2_of_2" / "test.log", _OLD_NS)
    That(read(_PYTEST)).is_same(None)
    That(read.refused).equals([_PYTEST])


def test_the_run_starts_when_the_started_event_says_and_is_unknown_without_one() -> None:
    """W5044: no started event is `Undated`, not a start of 0 that every log is newer than."""
    That(gatetargets.started_ns(_build_events("1000", "91000"))).equals(1000 * gatetargets.MILLIS)
    instance(gatetargets.started_ns([_event(_PYTEST)]), gatetargets.Undated)
    instance(gatetargets.started_ns(["not json"]), gatetargets.Undated)


def test_the_run_record_counts_the_targets_with_a_cpu_row_and_the_logs_refused() -> None:
    """W5044: `measured` is the CPU rows, `refused` the named logs; no run id in either's labels."""
    rows = gatetargets.rows_of(
        gatetargets.results_of([_event(_PYTEST), _event(_MUTANT)]),
        _reader({_PYTEST: _LOG}),
        _NOW_NS,
    )
    record = gatetargets.run_record(rows, [_MUTANT], [], _NOW_NS)
    That([row["name"] for row in record]).equals(
        [gatetargets.MEASURED, gatetargets.REFUSED, gatetargets.UNDATED]
    )
    That([row["value"] for row in record]).equals([_ONE, _ONE, 0])
    That([row["fields"] for row in record]).equals([{}, {}, {}])


def test_main_refuses_an_old_log_by_name_and_sends_the_run_record(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """W5044: one fresh target with a stale log sends measured 0 and refused 1, and says so."""
    bep = tmp_path / "bep.json"
    bep.write_text("\n".join([*_build_events("1000", "91000"), _event(_PYTEST)]), encoding="utf-8")
    folder = tmp_path / "hooks" / "test_gatejobs"
    folder.mkdir(parents=True)
    (folder / "test.log").write_text(_LOG, encoding="utf-8")
    _aged(folder / "test.log", 0)
    monkeypatch.setenv(commit_span.BIN_ENV, "/bin/otlp")
    monkeypatch.setenv(commit_span.ENDPOINTS_ENV, "x")
    sent: list[str] = []

    def record(argv: Sequence[str], text: str) -> None:
        del argv
        sent.append(text)

    holds(not gatetargets.main(["mtools", str(bep), str(tmp_path)], record))
    body = "".join(sent)
    Having(body).lacks(f'"name": "{gatetargets.CPU}"')
    Having(body).contains(f'"name": "{gatetargets.REFUSED}", "value": {_REFUSALS}')
    Having(body).contains(f'"name": "{gatetargets.MEASURED}", "value": 0')
    Having(capsys.readouterr().out).contains(f"refused {_PYTEST}: its log is older than this run")


def test_an_undated_run_refuses_every_log_and_counts_it_apart(tmp_path: Path) -> None:
    """W5044: no started event, so even a fresh-looking log is refused by name as undatable."""
    folder = tmp_path / "hooks" / "test_gatejobs"
    folder.mkdir(parents=True)
    (folder / "test.log").write_text(_LOG, encoding="utf-8")
    _aged(folder / "test.log", _RUN_NS)
    read = gatetargets.log_reader(tmp_path, gatetargets.Undated())
    That(read(_PYTEST)).is_same(None)
    That(read.refused).equals([_PYTEST])
    That(read.undated).equals([_PYTEST])
    That(read("//hooks:absent")).is_same(None)
    That(read.refused).equals([_PYTEST])


def test_main_with_no_started_event_refuses_an_old_log_and_says_the_start_is_unknown(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """W5044: a truncated event file plus a leftover log sends no CPU, `undated` 1, and names it."""
    bep = tmp_path / "bep.json"
    bep.write_text(_event(_PYTEST), encoding="utf-8")
    folder = tmp_path / "hooks" / "test_gatejobs"
    folder.mkdir(parents=True)
    (folder / "test.log").write_text(_LOG, encoding="utf-8")
    _aged(folder / "test.log", _OLD_NS)
    monkeypatch.setenv(commit_span.BIN_ENV, "/bin/otlp")
    monkeypatch.setenv(commit_span.ENDPOINTS_ENV, "x")
    sent: list[str] = []

    def record(argv: Sequence[str], text: str) -> None:
        del argv
        sent.append(text)

    holds(not gatetargets.main(["mtools", str(bep), str(tmp_path)], record))
    body = "".join(sent)
    Having(body).lacks(f'"name": "{gatetargets.CPU}"')
    Having(body).contains(f'"name": "{gatetargets.UNDATED}", "value": {_REFUSALS}')
    Having(body).contains(f'"name": "{gatetargets.REFUSED}", "value": {_REFUSALS}')
    Having(capsys.readouterr().out).contains(
        f"refused {_PYTEST}: its log is undatable: the run's start is unknown"
    )
