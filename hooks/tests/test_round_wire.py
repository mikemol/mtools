# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The round is read, aged and judged against the queue; an absent round refuses nothing (W1942)."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from mikemol.expect import Having, That, holds, needed, present

from mikemol.hooks import round_wire
from mikemol.hooks.commit_counts import proc_start

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

_NOW = datetime(2026, 10, 25, 9, 0, tzinfo=UTC)
_NO_PID = 4_000_000
_ROUND = (
    '{"as_of": "2026-10-25T08:00:00Z", "rows": [\n'
    '{"repo": "mtools", "symbol": "W1", "rank": "1", "salience": "5"},\n'
    '{"repo": "mtools", "symbol": "W2", "rank": "2", "salience": "4"},\n'
    '{"repo": "life", "symbol": "W9", "rank": "1", "salience": "3"}\n'
    "]}"
)


def _queue(**status: str) -> dict[str, object]:
    return {"waypoints": [{"symbol": s, "status": v} for s, v in status.items()]}


_STAMP = datetime(2026, 11, 3, 15, 20, 24, tzinfo=UTC)
_LATER = datetime(2026, 11, 3, 16, 20, 24, tzinfo=UTC)


def test_a_stamp_is_kept_once_and_a_new_one_is_appended(tmp_path: Path) -> None:
    """W1949: the same `as_of` read again adds nothing; a later one adds one line."""
    (tmp_path / ".git" / "mtools").mkdir(parents=True)
    needed(round_wire.note_stamp(tmp_path, _STAMP))
    holds(not round_wire.note_stamp(tmp_path, _STAMP))
    needed(round_wire.note_stamp(tmp_path, _LATER))
    kept = (tmp_path / ".git" / "mtools" / "round-stamps").read_text(encoding="utf-8")
    That(kept.splitlines()).equals([_STAMP.isoformat(), _LATER.isoformat()])


def test_a_log_that_cannot_be_written_is_false_not_an_exception(tmp_path: Path) -> None:
    """The controls: no tools directory means no log and none created; a file there is False."""
    holds(not round_wire.note_stamp(tmp_path, _STAMP))
    holds(not (tmp_path / ".git").exists())
    (tmp_path / ".git").write_text("not a directory", encoding="utf-8")
    holds(not round_wire.note_stamp(tmp_path, _STAMP))


def test_the_reason_records_the_round_stamp_it_read(tmp_path: Path) -> None:
    """Reading the round for a judgement leaves its stamp in the log, once per distinct stamp."""
    (tmp_path / ".claude").mkdir()
    (tmp_path / ".git" / "mtools").mkdir(parents=True)
    (tmp_path / ".claude" / "paths-forward.json").write_text(json.dumps(_queue()), encoding="utf-8")
    round_file = tmp_path / "round.json"
    round_file.write_text(_ROUND, encoding="utf-8")
    round_wire.round_reason(tmp_path, _NOW, round_file)
    round_wire.round_reason(tmp_path, _NOW, round_file)
    kept = (tmp_path / ".git" / "mtools" / "round-stamps").read_text(encoding="utf-8")
    That(kept.splitlines()).equals(["2026-10-25T08:00:00+00:00"])


def test_a_ready_round_card_skipped_for_an_outside_card_is_refused() -> None:
    """The composition refusal, through the file reader."""
    found = round_wire.refusals(_queue(W1="ready", W7="working"), _ROUND, "mtools", _NOW)
    That(len(found)).equals(1)
    needed(found[0].startswith("W1 is in this repository's round"))


def test_a_stale_or_unstamped_round_refuses_nothing() -> None:
    """Older than STALE, or no stamp: no round."""
    late = _NOW + round_wire.STALE + timedelta(minutes=1)
    queue = _queue(W1="ready", W7="working")
    That(round_wire.refusals(queue, _ROUND, "mtools", late)).equals([])
    That(round_wire.refusals(queue, '{"rows": [', "mtools", _NOW)).equals([])


def test_another_repository_and_a_round_wholly_inside_refuse_nothing() -> None:
    """Rows of another repository are not this one's; working only round cards is admitted."""
    That(round_wire.refusals(_queue(W1="ready", W7="working"), _ROUND, "elsewhere", _NOW)).equals(
        []
    )
    That(round_wire.refusals(_queue(W1="ready", W2="working"), _ROUND, "mtools", _NOW)).equals([])


def test_a_working_card_a_live_submission_names_is_in_progress_not_outside() -> None:
    """Cited by a queued or gating stack: exempt; a mark on no stack stays outside."""
    queue = _queue(W1="ready", W7="working", W8="working")
    found = round_wire.refusals(queue, _ROUND, "mtools", _NOW, frozenset({"W7"}))
    That(len(found)).equals(1)
    Having(found[0]).contains("W8")
    Having(found[0]).lacks("W7")
    cited = frozenset({"W7", "W8"})
    That(round_wire.refusals(queue, _ROUND, "mtools", _NOW, cited)).equals([])


def test_a_ready_round_card_a_live_submission_names_is_not_demanded() -> None:
    """Its status is stale (the stack is queued or gating), so taking it is not owed (W2005)."""
    queue = _queue(W1="ready", W7="working")
    That(len(round_wire.refusals(queue, _ROUND, "mtools", _NOW))).equals(1)
    named = frozenset({"W1", "W7"})
    That(round_wire.refusals(queue, _ROUND, "mtools", _NOW, named)).equals([])


def test_only_live_entries_of_the_queue_map_exempt_a_card(tmp_path: Path) -> None:
    """The running test is live; a pid with no process, and a recycled one, are not."""
    mapdir = tmp_path / ".git" / "mtools"
    mapdir.mkdir(parents=True)
    alive = {
        "state": "queued",
        "pid": os.getpid(),
        "start": proc_start(os.getpid()),
        "waypoints": ["W7"],
    }
    dead = {"state": "queued", "pid": _NO_PID, "start": "1", "waypoints": ["W8"]}
    recycled = {"state": "queued", "pid": os.getpid(), "start": "0", "waypoints": ["W9"]}
    body = {"1": alive, "2": dead, "3": recycled}
    (mapdir / "commit.counts").write_text(json.dumps(body), encoding="utf-8")
    That(round_wire.in_gate(tmp_path)).equals(frozenset({"W7"}))
    That(round_wire.in_gate(tmp_path / "elsewhere")).equals(frozenset())


def test_the_reason_exempts_a_working_card_a_live_submission_names(tmp_path: Path) -> None:
    """Through round_reason: the same queue refuses without a live entry and admits with one."""
    checkout = tmp_path / "mtools"
    (checkout / ".claude").mkdir(parents=True)
    (checkout / ".claude" / "paths-forward.json").write_text(
        json.dumps(_queue(W1="ready", W7="working")), encoding="utf-8"
    )
    round_file = tmp_path / "round.json"
    round_file.write_text(_ROUND, encoding="utf-8")
    present(round_wire.round_reason(checkout, _NOW, round_file))
    mapdir = checkout / ".git" / "mtools"
    mapdir.mkdir(parents=True)
    live: dict[str, object] = {
        "state": "queued",
        "pid": os.getpid(),
        "start": proc_start(os.getpid()),
        "waypoints": ["W7"],
    }
    body: dict[str, object] = {"1": live}
    (mapdir / "commit.counts").write_text(json.dumps(body), encoding="utf-8")
    That(round_wire.round_reason(checkout, _NOW, round_file)).is_same(None)


def _checkout(tmp_path: Path, **status: str) -> tuple[Path, Path]:
    """Build the checkout `mtools` with a queue of the given statuses and a round file beside it.

    Returns:
        the checkout and the round file.

    """
    checkout = tmp_path / "mtools"
    (checkout / ".claude").mkdir(parents=True)
    (checkout / ".claude" / "paths-forward.json").write_text(
        json.dumps(_queue(**status)), encoding="utf-8"
    )
    round_file = tmp_path / "round.json"
    round_file.write_text(_ROUND, encoding="utf-8")
    return checkout, round_file


def _worktree(
    checkout: Path,
    name: str,
    branch: str,
    *,
    state: str = "git",
    relative: bool = False,
) -> None:
    """Record a linked worktree the way git does: HEAD in the record, the tree's path in gitdir."""
    record = checkout / ".git" / "worktrees" / name
    record.mkdir(parents=True)
    (record / "HEAD").write_text(f"ref: refs/heads/{branch}\n", encoding="utf-8")
    tree = checkout.parent / "trees" / name
    if state == "file":
        tree.parent.mkdir(parents=True, exist_ok=True)
        tree.write_text("not a directory\n", encoding="utf-8")
    elif state != "gone":
        tree.mkdir(parents=True)
        if state == "git":
            (tree / ".git").write_text(f"gitdir: {record}\n", encoding="utf-8")
    pointer = os.path.relpath(tree / ".git", record) if relative else f"{tree}/.git"
    (record / "gitdir").write_text(f"{pointer}\n", encoding="utf-8")


def _live(checkout: Path, *cards: str) -> None:
    """Write a live commit-queue entry of this process naming `cards`, as a submit does."""
    mapdir = checkout / ".git" / "mtools"
    mapdir.mkdir(parents=True, exist_ok=True)
    live: dict[str, object] = {
        "state": "queued",
        "pid": os.getpid(),
        "start": proc_start(os.getpid()),
        "waypoints": list(cards),
    }
    body: dict[str, object] = {"1": live}
    (mapdir / "commit.counts").write_text(json.dumps(body), encoding="utf-8")


def test_a_working_card_with_a_held_scratch_tree_is_being_built_not_outside(tmp_path: Path) -> None:
    """W2316: an honest outside mark is admitted; an empty one, and another card's tree, are not."""
    checkout, round_file = _checkout(tmp_path, W1="ready", W7="working")
    present(round_wire.round_reason(checkout, _NOW, round_file))
    _worktree(checkout, "mtools-W8", "scratch/W8")
    present(round_wire.round_reason(checkout, _NOW, round_file))
    _worktree(checkout, "mtools-W7", "scratch/W7")
    That(round_wire.round_reason(checkout, _NOW, round_file)).is_same(None)


def test_only_a_scratch_branch_whose_tree_still_exists_is_a_held_tree(tmp_path: Path) -> None:
    """A worktree on another branch, and a record whose tree is gone, hold nothing (W2321)."""
    checkout, round_file = _checkout(tmp_path, W1="ready", W7="working")
    _worktree(checkout, "by-hand", "feature/W7")
    _worktree(checkout, "reaped", "scratch/W7", state="gone")
    That(round_wire.held_trees(checkout)).equals(frozenset())
    present(round_wire.round_reason(checkout, _NOW, round_file))
    _worktree(checkout, "mtools-W7", "scratch/W7")
    That(round_wire.held_trees(checkout)).equals(frozenset({"W7"}))


def test_a_tree_path_that_is_a_file_is_not_a_held_tree(tmp_path: Path) -> None:
    """The path must be a directory, not merely exist."""
    checkout, _round_file = _checkout(tmp_path, W1="ready", W7="working")
    _worktree(checkout, "mtools-W7", "scratch/W7", state="file")
    That(round_wire.held_trees(checkout)).equals(frozenset())


def test_a_tree_excuses_a_working_mark_never_a_ready_card_the_round_demands(
    tmp_path: Path,
) -> None:
    """W2321: a leftover tree for the READY round card W1 does not stop the round demanding it."""
    checkout, round_file = _checkout(tmp_path, W1="ready", W7="working")
    _worktree(checkout, "mtools-W1", "scratch/W1")
    reason = round_wire.round_reason(checkout, _NOW, round_file)
    reason = present(reason)
    Having(reason).contains("W1 is in this repository's round")


def test_a_commit_queue_that_is_not_a_json_object_or_is_a_directory_is_said_to_be_unreadable(
    tmp_path: Path,
) -> None:
    """Valid JSON that is not an object, and a directory where the map should be, are blind too."""
    checkout, round_file = _checkout(tmp_path, W1="ready", W7="working")
    counts = checkout / ".git" / "mtools" / "commit.counts"
    counts.parent.mkdir(parents=True)
    counts.write_text("[1, 2]", encoding="utf-8")
    listed = round_wire.round_reason(checkout, _NOW, round_file)
    listed = present(listed)
    Having(listed).contains("the commit queue could not be read")
    counts.unlink()
    counts.mkdir()
    folder = round_wire.round_reason(checkout, _NOW, round_file)
    folder = present(folder)
    Having(folder).contains("the commit queue could not be read")


def test_a_repository_with_no_worktree_records_holds_nothing_and_does_not_raise(
    tmp_path: Path,
) -> None:
    """No `.git/worktrees` (or no `.git`) is no held tree, so the refusal stands."""
    checkout, round_file = _checkout(tmp_path, W1="ready", W7="working")
    That(round_wire.held_trees(checkout)).equals(frozenset())
    That(round_wire.held_trees(tmp_path / "elsewhere")).equals(frozenset())
    present(round_wire.round_reason(checkout, _NOW, round_file))


def test_a_commit_queue_that_cannot_be_read_keeps_the_refusal_and_says_so(tmp_path: Path) -> None:
    """W2316: an unreadable reading fails toward the refusal, visibly, never silently admitting."""
    checkout, round_file = _checkout(tmp_path, W1="ready", W7="working")
    mapdir = checkout / ".git" / "mtools"
    mapdir.mkdir(parents=True)
    plain = round_wire.round_reason(checkout, _NOW, round_file)
    plain = present(plain)
    Having(plain).lacks("could not be read")
    (mapdir / "commit.counts").write_text("{ torn", encoding="utf-8")
    torn = round_wire.round_reason(checkout, _NOW, round_file)
    torn = present(torn)
    Having(torn).contains("the commit queue could not be read")
    Having(torn).contains("W7")


def test_the_reason_reads_both_files_and_a_missing_one_gives_none(tmp_path: Path) -> None:
    """The reason joins the refusals; an unreadable round or queue gives None."""
    checkout = tmp_path / "mtools"
    (checkout / ".claude").mkdir(parents=True)
    queue_file = checkout / ".claude" / "paths-forward.json"
    queue_file.write_text(json.dumps(_queue(W1="ready", W7="working")), encoding="utf-8")
    round_file = tmp_path / "round.json"
    That(round_wire.round_reason(checkout, _NOW, round_file)).is_same(None)
    round_file.write_text(_ROUND, encoding="utf-8")
    reason = round_wire.round_reason(checkout, _NOW, round_file)
    reason = present(reason)
    Having(reason).contains("take W1 first")


def test_the_path_is_the_environment_override_else_the_nemik_cache(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The environment names the file; without it luthen's export tree holds it.

    W4144: the home is a temporary one, so a staged round on the host this runs on cannot decide it.
    """
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv(round_wire.ENV, "/x/round.json")
    That(str(round_wire.round_path())).equals("/x/round.json")
    monkeypatch.delenv(round_wire.ENV)
    That(round_wire.round_path().parts[-3:]).equals(("luthen", "nemik-export", "round.json"))


def test_a_staged_round_is_read_before_the_served_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W4144: luthen writes the round into `nemik-export.staging` first, the newer copy."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv(round_wire.ENV, raising=False)
    staged = tmp_path / ".local/share/luthen/nemik-export.staging/round.json"
    staged.parent.mkdir(parents=True)
    staged.write_text("{}", encoding="utf-8")
    That(round_wire.round_path()).equals(staged)


def test_the_environment_override_still_wins_over_a_staged_round(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W4144: MIKEMOL_ROUND_FILE is first even when a staged round exists."""
    monkeypatch.setenv("HOME", str(tmp_path))
    staged = tmp_path / ".local/share/luthen/nemik-export.staging/round.json"
    staged.parent.mkdir(parents=True)
    staged.write_text("{}", encoding="utf-8")
    monkeypatch.setenv(round_wire.ENV, "/x/round.json")
    That(str(round_wire.round_path())).equals("/x/round.json")


def test_a_staging_directory_with_no_round_in_it_falls_back_to_the_served_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W4144: only a staged round FILE is preferred, an empty staging directory is not."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.delenv(round_wire.ENV, raising=False)
    (tmp_path / ".local/share/luthen/nemik-export.staging").mkdir(parents=True)
    That(round_wire.round_path().parts[-3:]).equals(("luthen", "nemik-export", "round.json"))


def test_the_wall_clock_judgement_reads_a_round_stamped_now(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The wall-clock judgement: a round stamped now refuses, a missing one does not."""
    checkout = tmp_path / "mtools"
    (checkout / ".claude").mkdir(parents=True)
    queue_file = checkout / ".claude" / "paths-forward.json"
    queue_file.write_text(json.dumps(_queue(W1="ready", W7="working")), encoding="utf-8")
    round_file = tmp_path / "round.json"
    monkeypatch.setenv(round_wire.ENV, str(round_file))
    outside = frozenset({"W7"})
    That(round_wire.now_reason(checkout, outside)).is_same(None)
    stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    row = '{"repo": "mtools", "symbol": "W1", "rank": "1", "salience": "1"}'
    round_file.write_text(f'{{"as_of": "{stamp}"}}\n{row}\n', encoding="utf-8")
    Having(str(round_wire.now_reason(checkout, outside))).contains("take W1 first")
    _worktree(checkout, "mtools-W7", "scratch/W7")
    Having(str(round_wire.now_reason(checkout, outside))).contains("take W1 first")


def test_the_submit_judges_the_stacks_cards_not_the_queues_marks(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W2322: a stack outside the round is refused with no mark; one inside passes a stray mark."""
    checkout = tmp_path / "mtools"
    (checkout / ".claude").mkdir(parents=True)
    queue_file = checkout / ".claude" / "paths-forward.json"
    round_file = tmp_path / "round.json"
    monkeypatch.setenv(round_wire.ENV, str(round_file))
    stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    row = '{"repo": "mtools", "symbol": "W1", "rank": "1", "salience": "1"}'
    round_file.write_text(f'{{"as_of": "{stamp}"}}\n{row}\n', encoding="utf-8")
    queue_file.write_text(json.dumps(_queue(W1="ready", W7="ready")), encoding="utf-8")
    Having(str(round_wire.now_reason(checkout, frozenset({"W7"})))).contains("take W1 first")
    queue_file.write_text(json.dumps(_queue(W1="ready", W7="working")), encoding="utf-8")
    That(round_wire.now_reason(checkout, frozenset({"W1"}))).is_same(None)
    That(round_wire.now_reason(checkout, frozenset())).is_same(None)


def test_a_submit_refusal_for_a_card_already_marked_working_names_the_stack_not_a_mark(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W3176: W1 is marked working, a submit reads it as ready, and marking it is a no-op."""
    checkout = tmp_path / "mtools"
    (checkout / ".claude").mkdir(parents=True)
    queue_file = checkout / ".claude" / "paths-forward.json"
    queue_file.write_text(json.dumps(_queue(W1="working", W7="ready")), encoding="utf-8")
    round_file = tmp_path / "round.json"
    monkeypatch.setenv(round_wire.ENV, str(round_file))
    stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    row = '{"repo": "mtools", "symbol": "W1", "rank": "1", "salience": "1"}'
    round_file.write_text(f'{{"as_of": "{stamp}"}}\n{row}\n', encoding="utf-8")
    submit = str(round_wire.now_reason(checkout, frozenset({"W7"})))
    Having(submit).contains("take W1 first by putting it in the stack")
    Having(submit).lacks("--status working")
    queue_file.write_text(json.dumps(_queue(W1="ready", W7="working")), encoding="utf-8")
    stop = str(round_wire.round_reason(checkout, datetime.now(UTC), round_file))
    Having(stop).contains("--update W1 --status working")
    Having(stop).lacks("putting it in the stack")


def test_the_stacks_own_live_entry_and_a_mark_on_a_round_card_excuse_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W2322 (github-14): the submit writes its entry first, and the round is still asked."""
    checkout, round_file = _checkout(tmp_path, W1="ready", W7="ready")
    monkeypatch.setenv(round_wire.ENV, str(round_file))
    stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    row = '{"repo": "mtools", "symbol": "W1", "rank": "1", "salience": "1"}'
    round_file.write_text(f'{{"as_of": "{stamp}"}}\n{row}\n', encoding="utf-8")
    stack = frozenset({"W7"})
    _live(checkout, "W7")
    Having(str(round_wire.now_reason(checkout, stack))).contains("take W1 first")
    queue_file = checkout / ".claude" / "paths-forward.json"
    queue_file.write_text(json.dumps(_queue(W1="working", W7="ready")), encoding="utf-8")
    Having(str(round_wire.now_reason(checkout, stack))).contains("take W1 first")
    queue_file.write_text(json.dumps(_queue(W1="ready")), encoding="utf-8")
    Having(str(round_wire.now_reason(checkout, stack))).contains("take W1 first")


def test_a_record_that_is_stale_relative_or_unreadable_is_read_as_git_reads_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A bare tree holds nothing; a relative pointer ignores the cwd; bytes do not raise."""
    checkout, _ = _checkout(tmp_path, W1="ready", W7="working")
    _worktree(checkout, "pruned", "scratch/W5", state="bare")
    That(round_wire.held_trees(checkout)).equals(frozenset())
    _worktree(checkout, "mtools-W7", "scratch/W7", relative=True)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    That(round_wire.held_trees(checkout)).equals(frozenset({"W7"}))
    torn = checkout / ".git" / "worktrees" / "torn"
    torn.mkdir()
    (torn / "HEAD").write_text("ref: refs/heads/scratch/W9\n", encoding="utf-8")
    (torn / "gitdir").write_bytes(b"\xff\xfe")
    That(round_wire.held_trees(checkout)).equals(frozenset({"W7"}))


def test_a_done_cards_leftover_tree_exempts_nothing(tmp_path: Path) -> None:
    """W2321 review: a tree for a DONE card is no build; the outside working mark still refuses."""
    checkout, round_file = _checkout(tmp_path, W1="ready", W7="done", W8="working")
    _worktree(checkout, "mtools-W7", "scratch/W7")
    Having(str(round_wire.round_reason(checkout, _NOW, round_file))).contains(
        "W1 is in this repository's round"
    )


def test_the_standing_paydown_card_rides_with_round_cards_and_never_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The co-lander: W2219 beside a round card passes; beside an outside card, or alone, not."""
    checkout = tmp_path / "mtools"
    (checkout / ".claude").mkdir(parents=True)
    queue_file = checkout / ".claude" / "paths-forward.json"
    round_file = tmp_path / "round.json"
    monkeypatch.setenv(round_wire.ENV, str(round_file))
    stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = [
        '{"repo": "mtools", "symbol": "W1", "rank": "1", "salience": "1"}',
        '{"repo": "mtools", "symbol": "W2", "rank": "2", "salience": "1"}',
    ]
    body = f'{{"as_of": "{stamp}"}}\n' + "\n".join(rows) + "\n"
    round_file.write_text(body, encoding="utf-8")
    queue_file.write_text(
        json.dumps(_queue(W1="ready", W2="ready", W2219="ready")), encoding="utf-8"
    )
    That(round_wire.now_reason(checkout, frozenset({"W1", "W2219"}))).is_same(None)
    outside = round_wire.now_reason(checkout, frozenset({"W7", "W2219"}))
    Having(str(outside)).contains("W1")
    alone = round_wire.now_reason(checkout, frozenset({"W2219"}))
    Having(str(alone)).contains("W1")


def _card(symbol: str, status: str, **edges: object) -> dict[str, object]:
    return {"symbol": symbol, "status": status, **edges}


def test_a_child_is_an_open_card_that_enables_the_umbrella_or_one_it_is_blocked_on() -> None:
    """W3131: both edges nemik's rank follows; closed cards, other repos and prose are no child."""
    queue = {
        "waypoints": [
            _card("W20", "working", blocked_on=["W23", "W22", "W24", "life:W5", {"x": 1}, 7]),
            _card("W21", "ready", enables=["W20", "life:W9"]),
            _card("W22", "ready"),
            _card("W23", "done"),
            _card("W24", "dropped"),
            _card("W30", "ready", blocked_on=["W3"]),
            _card("X1", "ready", enables=["W20"]),
            _card("W31", "ready", enables="W20", blocked_on="W22"),
        ]
    }
    That(round_wire.umbrella_children(queue)).equals({"W20": ["W21", "W22"]})
    That(round_wire.umbrella_children({"waypoints": "none"})).equals({})
    That(round_wire.umbrella_children(None)).equals({})


def test_the_children_come_in_card_number_order_not_text_order() -> None:
    """W9 comes before W10: the sort is by number, so the first five named are the lowest."""
    queue = {
        "waypoints": [
            _card("W20", "ready", blocked_on=["W10", "W9", "W100"]),
            _card("W9", "ready"),
            _card("W10", "ready"),
            _card("W100", "ready"),
        ]
    }
    That(round_wire.umbrella_children(queue)).equals({"W20": ["W9", "W10", "W100"]})


def test_a_card_that_enables_itself_or_is_blocked_on_itself_is_no_umbrella() -> None:
    """The child set drops the card's own symbol."""
    queue = {"waypoints": [_card("W20", "working", enables=["W20"], blocked_on=["W20"])]}
    That(round_wire.umbrella_children(queue)).equals({})


def test_the_refusal_says_an_outside_working_umbrella_is_one_and_names_its_leaves() -> None:
    """The refusal of the file reader carries the sentence for W20, built from the queue's edges."""
    queue = {
        "waypoints": [
            _card("W1", "ready"),
            _card("W20", "working", blocked_on=["W40"]),
            _card("W40", "ready"),
        ]
    }
    found = round_wire.refusals(queue, _ROUND, "mtools", _NOW)
    That(len(found)).equals(1)
    needed(
        found[0].endswith(
            "W20 is an umbrella (open work under it: W40): "
            "mark the leaf you are landing, not the umbrella."
        )
    )
