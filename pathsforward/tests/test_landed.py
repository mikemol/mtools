# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""A card is advanced only when a landed commit carries it; an edit alone is shown apart (W1377)."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from mikemol.expect import Having, That, holds, needed, present

from mikemol.pathsforward import closegate, landed
from mikemol.pathsforward.model import Json, State

_ROOT = Path("/repo")

_DAY = 86_400.0
_NOW = datetime(2026, 10, 29, 14, 0, tzinfo=UTC)
_SINCE = "2026-10-18T08:00:00Z"
_STAMP = "2026-10-18T09:00:00Z"
_LOG = "W1: a subject\n\nWaypoint: W1\n\nCo-Authored-By: x\n\nW2: b\n\nWaypoint: W2  \n"
_START = f'{_SINCE}  tick  W8  advanced  unblock  "start"\n'
_THREE = 3


def _state(*symbols: str) -> State:
    cards: list[Json] = [{"symbol": s, "status": "ready", "last_worked": _STAMP} for s in symbols]
    return State({}, cards, [], len(symbols), _ROOT)


def _log(root: Path, since: str) -> str:
    del root, since
    return _LOG


def _no_log(root: Path, since: str) -> None:
    del root, since


def _only_w1(root: Path, since: str) -> set[str]:
    del root, since
    return {"W1"}


def test_the_waypoint_trailers_of_a_log_name_the_cards_it_landed() -> None:
    """Only a line that is exactly a trailer counts: prose naming a card does not."""
    That(landed.trailer_cards(_LOG)).equals({"W1", "W2"})
    That(landed.trailer_cards("W3: subject that says Waypoint: W3 inline\n")).equals(set())


def test_a_cards_landing_stamp_is_its_newest_commit_and_a_torn_record_is_skipped() -> None:
    """W2170: records are newest first, so the first commit naming a card is its latest landing."""
    new = "bbb\x1f2026-10-30T12:00:00Z\x1fsubject two\n\nWaypoint: W1\nWaypoint: W2\n\x1e"
    old = "aaa\x1f2026-10-29T08:00:00Z\x1fsubject one\n\nWaypoint: W1\n\x1e"
    torn = "ccc\x1f2026-10-28T08:00:00Z\x1e"
    found = landed.stamps_of(new + old + torn)
    That(found).equals({"W1": "2026-10-30T12:00:00Z", "W2": "2026-10-30T12:00:00Z"})
    That(landed.stamps_of("")).equals({})


def test_no_answer_is_none_and_never_an_empty_set(tmp_path: Path) -> None:
    """A tick that could not look must not report that nothing landed."""
    That(landed.landed_since(tmp_path, "", _log)).is_same(None)
    That(landed.landed_since(tmp_path, _SINCE, _no_log)).is_same(None)
    That(landed.landed_since(tmp_path, _SINCE, _log)).equals({"W1", "W2"})


def test_only_a_touched_card_a_commit_carries_is_advanced() -> None:
    """Three cards were edited, one landed: one advanced, and the old count is kept without git."""
    state = _state("W1", "W2", "W3")
    That(closegate.advanced(state, _SINCE, {"W1", "W9"})).equals(1)
    That(closegate.advanced(state, _SINCE, None)).equals(_THREE)
    That(closegate.advanced(state, _SINCE, set())).equals(0)


def test_the_close_says_how_many_edits_landed_nothing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The count line names the advanced cards and, apart, those touched with no landed commit."""
    monkeypatch.setattr(closegate, "landed_since", _only_w1)
    ledger = tmp_path / ".claude" / "paths-forward.ledger"
    ledger.parent.mkdir()
    ledger.write_text(_START, encoding="utf-8")
    verdict = closegate.judge(_state("W1", "W2", "W3"), ledger=ledger)
    Having(verdict.lines[0]).contains(
        "this tick advanced 1; 2 more touched, named by no landed commit"
    )


def test_a_roll_note_carries_the_count_of_cards_a_landed_commit_carried(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The roll's ledger note is `rolled; advanced N`, N from the same landed-commit count."""
    monkeypatch.setattr(closegate, "landed_since", _only_w1)
    ledger = tmp_path / ".claude" / "paths-forward.ledger"
    ledger.parent.mkdir()
    ledger.write_text(_START, encoding="utf-8")
    That(closegate.roll_note(_state("W1", "W2", "W3"), ledger)).equals("rolled; advanced 1")
    That(closegate.roll_note(_state("W2", "W3"), ledger)).equals("rolled; advanced 0")


def test_the_commit_tool_is_found_beside_the_writer_before_path(tmp_path: Path) -> None:
    """W1898: the writer's own bin wins, then its interpreter's, then the repo's, and PATH is last.

    The control is the absent case: none of them has it, so no tool, never an empty string; and a
    PATH entry naming another checkout's copy never beats the tool the writer came with.
    """
    writer_bin = tmp_path / "pinned" / "bin"
    writer_bin.mkdir(parents=True)
    interpreter_bin = tmp_path / "venv" / "bin"
    interpreter_bin.mkdir(parents=True)
    beside = (writer_bin, interpreter_bin)
    own = tmp_path / "hooks" / ".venv" / "bin"
    own.mkdir(parents=True)
    decoy = "/sibling/.venv/bin/mikemol-commit"
    That(landed.gate_tool(tmp_path, beside, None)).is_same(None)
    That(landed.gate_tool(tmp_path, beside, decoy)).equals(decoy)
    (own / "mikemol-commit").write_text("", encoding="utf-8")
    That(landed.gate_tool(tmp_path, beside, decoy)).equals(str(own / "mikemol-commit"))
    (interpreter_bin / "mikemol-commit").write_text("", encoding="utf-8")
    That(landed.gate_tool(tmp_path, beside, decoy)).equals(str(interpreter_bin / "mikemol-commit"))
    (writer_bin / "mikemol-commit").write_text("", encoding="utf-8")
    That(landed.gate_tool(tmp_path, beside, decoy)).equals(str(writer_bin / "mikemol-commit"))


def test_the_handoff_line_carries_the_last_tick_lines_own_time_and_session() -> None:
    """W2154: the header names the repo, the symbol, the ledger timestamp and the session."""
    ledger = (
        '2026-10-29T12:31:14Z  tick  W1979 advanced  collapse  "a"  session=old\n'
        '2026-10-29T12:39:55Z  status W1995 ready>blocked writer    "x"  session=other\n'
        '2026-10-29T12:50:00Z  tick  W2154 advanced  unblock  "b"  session=abc-1\n'
        '2026-10-29T12:50:01Z  status W9 ready>blocked writer    "y"  session=zzz\n'
    )
    got = closegate.handoff_line(ledger, "mtools")
    That(got).equals("G1-HANDOFF mtools W2154 closed=2026-10-29T12:50:00Z session=abc-1")


def test_the_handoff_line_is_absent_without_a_tick_line_and_dashes_a_missing_session() -> None:
    """A ledger with no tick line prints nothing; a tick line with no session names `-`."""
    status = "2026-10-29T12:39:55Z  status W1 a>b writer  x\n"
    holds(not closegate.handoff_line("", "mtools"))
    holds(not closegate.handoff_line(status, "m"))
    bare = '2026-10-29T12:50:00Z  tick  W7 advanced  unblock  "b"\n'
    want = "G1-HANDOFF m W7 closed=2026-10-29T12:50:00Z session=-"
    That(closegate.handoff_line(bare, "m")).equals(want)


def _worked(symbol: str, status: str, stamp: str) -> Json:
    return {"symbol": symbol, "status": status, "last_worked": stamp}


def test_the_landing_bound_is_the_largest_gap_between_consecutive_landings() -> None:
    """W2047: no typed threshold; two landings are the least that name a gap."""
    holds(closegate.landing_bound([100.0, 40.0, 70.0, 400.0]) == pytest.approx(300.0))
    That(closegate.landing_bound([5.0])).is_same(None)
    That(closegate.landing_bound([])).is_same(None)


def test_a_working_card_idle_past_the_bound_is_named_and_a_fresh_one_is_not() -> None:
    """W2047: a three-week-old working card is flagged; one worked inside the bound is not."""
    old = _worked("W1", "working", "2026-10-08T14:00:00Z")
    fresh = _worked("W2", "working", "2026-10-29T13:00:00Z")
    ready = _worked("W3", "ready", "2026-10-01T14:00:00Z")
    blank = _worked("W4", "working", "")
    state = State({}, [old, fresh, ready, blank], [], _THREE, _ROOT)
    That(closegate.idle_cards(state, _NOW, _DAY)).equals(["W1"])


def test_landing_times_are_read_newest_first_and_none_when_git_refuses(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """W2047: the times come from the last N commits' committer dates; a refusal is None."""
    asked: list[list[str]] = []

    def answers(argv: list[str], env: dict[str, str] | None = None) -> str | None:
        del env
        asked.append(argv)
        return "300\n200\n100\n"

    def refuses(argv: list[str], env: dict[str, str] | None = None) -> str | None:
        del argv, env
        return None

    monkeypatch.setattr("mikemol.pathsforward.landed._run", answers)
    got = landed.landing_times(tmp_path, _THREE)
    got = present(got)
    That([int(t) for t in got]).equals([300, 200, 100])
    Having(asked[0]).contains("-n3")
    monkeypatch.setattr("mikemol.pathsforward.landed._run", refuses)
    That(landed.landing_times(tmp_path, _THREE)).is_same(None)


def test_with_no_learned_bound_no_card_is_called_idle() -> None:
    """W2047: fewer than two known landings leave nothing to judge against."""
    old = _worked("W1", "working", "2026-09-01T14:00:00Z")
    That(closegate.idle_cards(State({}, [old], [], 1, _ROOT), _NOW, None)).equals([])


_OLD_TIP = "a" * 40
_NEW_TIP = "b" * 40


def _git_says(tip: str | None, base: str | None = None, log: str | None = None) -> landed.Run:
    # A typed stand-in for the git runner: it answers by the subcommand after `-C <root>`.
    def run(argv: list[str]) -> str | None:
        answers = {"rev-parse": tip, "merge-base": base, "log": log}
        return answers[argv[3]]

    return run


def _seen(tmp_path: Path, held: str | None = None) -> Path:
    where = tmp_path / ".git" / "mtools"
    where.mkdir(parents=True)
    seen = where / "branch.tip"
    if held is not None:
        seen.write_text(f"{held}\n", encoding="utf-8")
    return seen


def test_the_first_look_stores_the_tip_and_says_there_is_no_range_yet(tmp_path: Path) -> None:
    """With no stored tip there is nothing to compare: the tip is stored and said."""
    seen = _seen(tmp_path)
    got = landed.landing_tips(tmp_path, seen, _git_says(_NEW_TIP))
    That(got).equals([f"landings: first look, tip {_NEW_TIP[:8]}"])
    That(seen.read_text(encoding="utf-8").strip()).equals(_NEW_TIP)


def test_an_unmoved_tip_says_nothing_landed(tmp_path: Path) -> None:
    """The control: the same tip as last time is no landings, not a range."""
    seen = _seen(tmp_path, _NEW_TIP)
    got = landed.landing_tips(tmp_path, seen, _git_says(_NEW_TIP))
    That(got).equals(["landings: none since the last tick open"])


def test_a_tip_that_descends_from_the_stored_one_lists_the_commits_between(
    tmp_path: Path,
) -> None:
    """The previous tip is an ancestor: its range is listed and the new tip is stored."""
    seen = _seen(tmp_path, _OLD_TIP)
    run = _git_says(_NEW_TIP, base=_OLD_TIP, log="2222222 second\n1111111 first\n")
    got = landed.landing_tips(tmp_path, seen, run)
    That(got).equals(
        [
            f"landings since the last tick open ({_OLD_TIP[:8]}..{_NEW_TIP[:8]}):",
            "  2222222 second",
            "  1111111 first",
        ]
    )
    That(seen.read_text(encoding="utf-8").strip()).equals(_NEW_TIP)


def test_a_stored_tip_that_is_not_an_ancestor_is_a_history_rewrite(tmp_path: Path) -> None:
    """Another merge base, or none, is a rewrite and never an empty range."""
    seen = _seen(tmp_path, _OLD_TIP)
    other = "c" * 40
    for base in (other, None):
        got = landed.landing_tips(tmp_path, seen, _git_says(_NEW_TIP, base=base))
        That(len(got)).equals(1)
        needed(got[0].startswith("landings: HISTORY REWRITE"))
        seen.write_text(f"{_OLD_TIP}\n", encoding="utf-8")


def test_an_unreadable_log_still_names_the_range(tmp_path: Path) -> None:
    """The range is real even when its listing cannot be read: say so, do not invent landings."""
    seen = _seen(tmp_path, _OLD_TIP)
    got = landed.landing_tips(tmp_path, seen, _git_says(_NEW_TIP, base=_OLD_TIP, log=None))
    That(got).equals([f"landings: {_OLD_TIP[:8]}..{_NEW_TIP[:8]} (the log could not be read)"])


def test_a_tip_git_cannot_name_prints_nothing_and_stores_nothing(tmp_path: Path) -> None:
    """No answer is not an empty range: nothing is said and the stored tip stays."""
    seen = _seen(tmp_path, _OLD_TIP)
    That(landed.landing_tips(tmp_path, seen, _git_says(None))).equals([])
    That(seen.read_text(encoding="utf-8").strip()).equals(_OLD_TIP)


def test_the_tip_is_not_stored_where_its_directory_does_not_exist(tmp_path: Path) -> None:
    """With no `.git/mtools` the lines print and nothing is written."""
    seen = tmp_path / ".git" / "mtools" / "branch.tip"
    got = landed.landing_tips(tmp_path, seen, _git_says(_NEW_TIP))
    That(got).equals([f"landings: first look, tip {_NEW_TIP[:8]}"])
    holds(not seen.exists())
