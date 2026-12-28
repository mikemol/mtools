# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The watchdog exits when a session is quiet past its learned limit with ready work waiting."""

import math
import os
import stat
from collections.abc import Callable
from pathlib import Path

import pytest
from mikemol.expect import Having, That, holds, needed

from mikemol.hooks import watchdog
from mikemol.hooks.heartbeat import MIN_GAPS, Beat

_S = 1_000_000_000
_POLL = 20.0
_LATE = int(watchdog.MAX_FIRE_S) + 100
_BOUND = f"bound {int(watchdog.MAX_FIRE_S)}s"
_MID_MEAN_S = int((watchdog.MIN_FIRE_S + watchdog.MAX_FIRE_S) / 2 / math.log(10))
_THREE = 3
_FOUR = 4
_PID = 4242


def _beat(at_s: int, mean_s: int | None = None) -> Beat:
    gaps = tuple(mean_s * _S for _ in range(MIN_GAPS)) if mean_s is not None else ()
    return Beat("mikemol-commit", at_s * _S, gaps)


def _seams(
    beats: list[Beat | None],
    ready: Callable[[], int | None],
    clock_s: list[int],
    lives: int = 100,
    start_s: int = 0,
) -> watchdog.Seams:
    # Each poll reads the next beat (the last repeats), and the clock steps with it. The first
    # reading of the clock is the watchdog's own start, `start_s`.
    state = {"poll": 0, "alive": lives, "started": 0}

    def read() -> Beat | None:
        return beats[min(state["poll"], len(beats) - 1)]

    def now() -> int:
        if not state["started"]:
            state["started"] = 1
            return start_s * _S
        return clock_s[min(state["poll"], len(clock_s) - 1)] * _S

    def sleep(_s: float) -> None:
        state["poll"] += 1

    def alive() -> bool:
        state["alive"] -= 1
        return state["alive"] >= 0

    return read, ready, now, sleep, alive


def test_the_band_is_fifteen_to_twenty_minutes() -> None:
    """The operator's 2026-10-25 ruling (host line 98969): the window is 900 to 1200 seconds."""
    That((watchdog.MIN_FIRE_S, watchdog.MAX_FIRE_S)).equals((900.0, 1200.0))


def test_a_chosen_window_reaches_the_clamp() -> None:
    """The band given to silence_limit_s replaces the default at both edges and with no history."""
    band = (60.0, 120.0)
    That(watchdog.silence_limit_s(_beat(0), 1.0, band)).equals(band[1])
    That(watchdog.silence_limit_s(_beat(0, mean_s=1), 1.0, band)).equals(band[0])
    That(watchdog.silence_limit_s(_beat(0, mean_s=2400), 1.0, band)).equals(band[1])


def test_the_window_is_a_flag_else_the_environment_else_the_default() -> None:
    """Flags win over the environment, which wins over the built-in 15 to 20 minutes."""
    env = {watchdog.MIN_ENV: "100", watchdog.MAX_ENV: "200"}
    That(watchdog.read_band(None, None, {})).equals((watchdog.MIN_FIRE_S, watchdog.MAX_FIRE_S))
    That(watchdog.read_band(None, None, env)).equals((100.0, 200.0))
    That(watchdog.read_band(150.0, None, env)).equals((150.0, 200.0))
    That(watchdog.read_band(10.0, 20.0, env)).equals((10.0, 20.0))


def test_a_window_that_is_not_a_window_is_refused() -> None:
    """Zero, negative, reversed, not a number, and not-a-number all raise instead of clamping."""
    for low, high in ((0.0, 5.0), (-1.0, 5.0), (9.0, 5.0), ("soon", 5.0), (float("nan"), 5.0)):
        with pytest.raises(ValueError, match=r"."):
            watchdog.read_band(low, high, {})


def test_a_bad_window_on_the_command_line_stops_the_watchdog_before_it_starts(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """A reversed window exits EXIT_CANNOT_RUN naming the window, and claims no pid file."""
    state = tmp_path / ".claude" / "paths-forward.json"
    args = ["--state", str(state), "--writer", "/nonexistent", "--min-fire-s", "9"]
    code = watchdog.main([*args, "--max-fire-s", "5"], lambda _argv: None)
    That(code).equals(watchdog.EXIT_CANNOT_RUN)
    Having(capsys.readouterr().err).contains("the window must satisfy")
    holds(not watchdog.pidfile_of(tmp_path / ".git").exists())


def test_a_repo_with_no_history_is_woken_at_the_far_edge_of_the_band() -> None:
    """Too few gaps to learn a mean: the band's far edge, twenty minutes."""
    That(watchdog.silence_limit_s(_beat(0), 1.0)).equals(watchdog.MAX_FIRE_S)


def test_a_fast_repo_is_not_woken_sooner_than_the_floor_of_the_band() -> None:
    """Beats ten seconds apart suspect a silence at 23 s; the band holds it at fifteen minutes."""
    That(watchdog.silence_limit_s(_beat(0, mean_s=10), 1.0)).equals(watchdog.MIN_FIRE_S)


def test_a_slow_repo_is_woken_at_the_ceiling_of_the_band_not_its_own_pace() -> None:
    """A mean of 40 minutes would wait an hour and a half; the band caps it at twenty minutes."""
    That(watchdog.silence_limit_s(_beat(0, mean_s=2400), 1.0)).equals(watchdog.MAX_FIRE_S)


def test_a_learned_mean_inside_the_band_picks_the_moment_between_its_edges() -> None:
    """The mean whose one-in-ten silence is the band's midpoint lands between the edges."""
    limit = watchdog.silence_limit_s(_beat(0, mean_s=_MID_MEAN_S), 1.0)
    holds(watchdog.MIN_FIRE_S < limit < watchdog.MAX_FIRE_S)


def test_quiet_past_the_limit_with_ready_cards_prints_one_line_and_exits_idle(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The exit is the alarm, and its line says how many cards wait and how long it has been."""
    seams = _seams([_beat(0)], lambda: _THREE, [_LATE])
    That(watchdog.watch(seams, 1.0, _POLL)).equals(watchdog.EXIT_IDLE)
    said = capsys.readouterr().out
    That(said).equals(
        f"idle with 3 ready cards, last heartbeat {_LATE}s ago (mikemol-commit); {_BOUND}\n"
    )


def test_quiet_inside_the_limit_keeps_watching_and_asks_nothing() -> None:
    """A session that beat a minute ago is working."""
    asked: list[int] = []

    def ready() -> int | None:
        asked.append(1)
        return _FOUR

    seams = _seams([_beat(0)], ready, [60], lives=4)
    That(watchdog.watch(seams, 1.0, _POLL)).equals(0)
    That(asked).equals([])


def test_a_session_with_no_ready_cards_is_woken_past_the_band_all_the_same(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A fully blocked queue is woken before the cache goes cold, the count only worded (W1831).

    The operator's ruling (2026-10-22, host 695f3e0a line 90502): an 80-minute silence while the
    watchdog runs is one of the key reasons it exists. The wake says it has nothing ready.
    """
    seams = _seams([_beat(0)], lambda: 0, [_LATE, _LATE + 100, _LATE + 200], lives=4)
    That(watchdog.watch(seams, 1.0, _POLL)).equals(watchdog.EXIT_IDLE)
    expected = f"idle with 0 ready cards, last heartbeat {_LATE}s ago (mikemol-commit); {_BOUND}\n"
    That(capsys.readouterr().out).equals(expected)


def test_a_writer_that_cannot_answer_does_not_fire() -> None:
    """An unknown count is not evidence of work."""
    seams = _seams([_beat(0)], lambda: None, [_LATE], lives=3)
    That(watchdog.watch(seams, 1.0, _POLL)).equals(0)


def test_a_count_that_could_not_be_read_is_asked_again_and_fires_when_it_answers(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """One failed `--ready-count` must not silence the beat for good (W1829, 2026-10-22 gap)."""
    answers: list[int | None] = [None, None, _THREE]

    def ready() -> int | None:
        return answers.pop(0)

    seams = _seams([_beat(0)], ready, [_LATE], lives=_FOUR)
    That(watchdog.watch(seams, 1.0, _POLL)).equals(watchdog.EXIT_IDLE)
    Having(capsys.readouterr().out).contains("idle with 3 ready cards")
    holds(not answers)


def test_no_heartbeat_file_is_a_beat_at_the_watchdogs_own_start(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A repo with ready cards and no beat at all is fired on after the band, and says why."""
    seams = _seams([None], lambda: _FOUR, [0, _LATE])
    That(watchdog.watch(seams, 1.0, _POLL)).equals(watchdog.EXIT_IDLE)
    said = capsys.readouterr().out.splitlines()
    That(said[0]).equals("mikemol-watchdog: no heartbeat file: counting from my start")
    That(said[1]).equals(
        f"idle with 4 ready cards, last heartbeat {_LATE}s ago "
        f"(no heartbeat file (counting from watch start)); {_BOUND}"
    )


def test_no_heartbeat_file_and_no_ready_cards_is_woken_and_says_so_once(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The note is for the old pin, said once, and a blocked repo is woken like any other."""
    seams = _seams([None], lambda: 0, [0, _LATE, _LATE + 100], lives=4)
    That(watchdog.watch(seams, 1.0, _POLL)).equals(watchdog.EXIT_IDLE)
    said = capsys.readouterr().out
    That(said.count("no heartbeat file: counting from my start")).equals(1)
    Having(said).contains("idle with 0 ready cards")


def test_a_beat_older_than_the_start_does_not_fire_the_first_poll() -> None:
    """The start counts as a beat: a stale file would otherwise fire at once, on every restart."""
    asked: list[int] = []

    def ready() -> int | None:
        asked.append(1)
        return _FOUR

    seams = _seams([_beat(0)], ready, [1000, 1100], lives=3, start_s=1000)
    That(watchdog.watch(seams, 1.0, _POLL)).equals(0)
    That(asked).equals([])


def test_a_beat_older_than_the_start_fires_after_the_band_counted_from_the_start(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Silence since the start past the band, with work waiting, is the alarm all the same."""
    seams = _seams([_beat(0)], lambda: _FOUR, [1000, 1000 + _LATE], start_s=1000)
    That(watchdog.watch(seams, 1.0, _POLL)).equals(watchdog.EXIT_IDLE)
    said = capsys.readouterr().out
    Having(said).contains(f"last heartbeat {_LATE}s ago")
    Having(said).contains("(watch start; last beat mikemol-commit 1000s before it)")
    Having(said).lacks("no heartbeat")


def test_no_heartbeat_file_inside_the_band_does_not_fire() -> None:
    """Counting from the start is still a silence measured against the band."""
    seams = _seams([None], lambda: _FOUR, [0, 60], lives=3)
    That(watchdog.watch(seams, 1.0, _POLL)).equals(0)


def test_the_parent_going_away_ends_the_watch_quietly() -> None:
    """A watchdog that outlives its session is an orphan."""
    seams = _seams([_beat(0)], lambda: 9, [10_000], lives=0)
    That(watchdog.watch(seams, 1.0, _POLL)).equals(0)


def _writer(tmp_path: Path, body: str) -> str:
    script = tmp_path / "writer"
    script.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    return str(script)


def test_the_ready_count_is_the_writers_answer(tmp_path: Path) -> None:
    """The count has one definition, and the watchdog only asks."""
    got = watchdog.ready_from(_writer(tmp_path, "echo 4"), tmp_path / "q.json")
    That(got).equals(_FOUR)


def test_an_answer_that_is_not_a_number_or_a_failing_writer_is_unknown(tmp_path: Path) -> None:
    """Neither reads as zero work, because zero would be a claim."""
    queue = tmp_path / "q.json"
    That(watchdog.ready_from(_writer(tmp_path, "echo none"), queue)).is_same(None)
    That(watchdog.ready_from(_writer(tmp_path, "echo 4\nexit 1"), queue)).is_same(None)
    That(watchdog.ready_from(str(tmp_path / "absent"), queue)).is_same(None)


def test_without_a_writer_the_watchdog_cannot_run(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """No writer on PATH and none named: exit 7, the instrument fault."""
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    That(watchdog.main(["--state", str(tmp_path / "q.json")])).equals(watchdog.EXIT_CANNOT_RUN)


def test_the_watch_announces_it_is_armed_on_the_first_poll_and_every_few_after() -> None:
    """The armed gauge goes stale when the watchdog dies, so it is refreshed while it runs."""
    sent: list[int] = []
    seams = _seams([_beat(0)], lambda: 0, [0], lives=watchdog.ARMED_EVERY_POLLS * 2 + 1)
    watchdog.watch(seams, 1.0, _POLL, lambda: sent.append(1))
    That(len(sent)).equals(len((0, 1, 2)))


def _env(**extra: str) -> dict[str, str]:
    return {"MIKEMOL_OTLP_BIN": "/bin/otlp", "MIKEMOL_ENDPOINTS": "/e", **extra}


def test_the_publisher_sends_one_armed_sample_naming_the_repo() -> None:
    """A detached mikemol-otlp metric, as the commit gauges are sent."""
    spawned: list[list[str]] = []
    watchdog.armed_publisher(_env(), "myrepo", lambda argv: spawned.append(list(argv)))()
    argv = spawned[0]
    That(argv[:2]).equals(["/bin/otlp", "metric"])
    That(argv[argv.index("--name") + 1]).equals(watchdog.ARMED_NAME)
    Having(argv).contains("repo=myrepo")
    That(argv[argv.index("--value") + 1]).equals("1")


def test_without_a_store_the_publisher_sends_nothing() -> None:
    """No MIKEMOL_ENDPOINTS means nowhere to send, and the watch goes on."""
    spawned: list[list[str]] = []
    env = {"MIKEMOL_OTLP_BIN": "/bin/otlp"}
    watchdog.armed_publisher(env, "myrepo", lambda argv: spawned.append(list(argv)))()
    That(spawned).equals([])


def test_the_publisher_sends_the_value_it_is_given_and_one_by_default() -> None:
    """The watchdog sends armed=1; the beat hook sends armed=0 through the same builder (W1558)."""
    spawned: list[list[str]] = []
    up = watchdog.armed_publisher(_env(), "r", lambda argv: spawned.append(list(argv)))
    down = watchdog.armed_publisher(
        _env(), "r", lambda argv: spawned.append(list(argv)), watchdog.ARMED_DOWN
    )
    up()
    down()
    That([a[a.index("--value") + 1] for a in spawned]).equals(
        [watchdog.ARMED_UP, watchdog.ARMED_DOWN]
    )


def test_a_publisher_whose_child_cannot_start_never_raises() -> None:
    """A failed start is a missed sample."""

    def broken(_argv: object) -> None:
        raise OSError

    watchdog.armed_publisher(_env(), "myrepo", broken)()


def test_a_pid_file_naming_a_live_process_is_a_running_watchdog(tmp_path: Path) -> None:
    """The record is the repo's own, and the probe is the process, not a process list."""
    watchdog.claim(tmp_path, _PID)
    holds(watchdog.running(tmp_path, lambda pid: pid == _PID) is True)
    holds(watchdog.running(tmp_path, lambda _pid: False) is False)


def test_no_pid_file_or_an_unreadable_one_is_no_watchdog(tmp_path: Path) -> None:
    """Absent, empty and garbled all read as not running."""
    holds(watchdog.running(tmp_path, lambda _pid: True) is False)
    watchdog.pidfile_of(tmp_path).parent.mkdir(parents=True)
    watchdog.pidfile_of(tmp_path).write_text("not a pid\n", encoding="utf-8")
    holds(watchdog.running(tmp_path, lambda _pid: True) is False)


def test_release_removes_only_its_own_pid_file(tmp_path: Path) -> None:
    """A newer watchdog that took the file over keeps it when the older one exits."""
    watchdog.claim(tmp_path, 7)
    watchdog.release(tmp_path, 8)
    needed(watchdog.pidfile_of(tmp_path).is_file())
    watchdog.release(tmp_path, 7)
    holds(not watchdog.pidfile_of(tmp_path).exists())


def test_the_default_probe_finds_this_process_and_not_a_dead_one() -> None:
    """Signal zero: this process is alive, and a pid no process holds is not."""
    holds(watchdog.running(Path("/nonexistent")) is False)
    holds(watchdog.is_alive(os.getpid()) is True)


def test_main_holds_the_pid_file_while_it_watches_and_removes_it_on_exit(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The file exists during the watch and is gone after, whatever the watch returned."""
    seen: list[bool] = []

    def watching(*_args: object) -> int:
        seen.append(watchdog.pidfile_of(tmp_path / ".git").is_file())
        return watchdog.EXIT_IDLE

    monkeypatch.setattr(watchdog, "watch", watching)
    code = watchdog.main(
        ["--state", str(tmp_path / ".claude" / "q.json"), "--writer", _writer(tmp_path, "echo 0")],
        lambda _argv: None,
    )
    That(code).equals(watchdog.EXIT_IDLE)
    That(seen).equals([True])
    holds(not watchdog.pidfile_of(tmp_path / ".git").exists())


_TOOL = (
    '#!/bin/sh\nif [ "$2" = "--propose" ]; then echo \'{"symbol": "W3"}\'; '
    'else echo "STACK nemik:W9 x"; fi\nexit CODE\n'
)


def _stackable(tmp_path: Path, code: int) -> dict[str, str]:
    tool = tmp_path / "stackable"
    tool.write_text(_TOOL.replace("CODE", str(code)), encoding="utf-8")
    tool.chmod(tool.stat().st_mode | stat.S_IXUSR)
    return {watchdog.STACKABLE_ENV: str(tool)}


def test_the_hint_is_what_nemik_stackable_says_and_nothing_when_it_fails_or_is_absent(
    tmp_path: Path,
) -> None:
    """Two questions are asked of the tool; a failing or missing tool gives no hint, no raise."""
    That(watchdog.hint_from("nemik", _stackable(tmp_path, 0))).equals("next: stack W9; atomize W3")
    holds(not watchdog.hint_from("nemik", _stackable(tmp_path, 1)))
    holds(not watchdog.hint_from("nemik", {watchdog.STACKABLE_ENV: str(tmp_path / "absent")}))
