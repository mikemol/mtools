# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""What backs a working card, and how long a mark may go unbacked (W4935).

⚑ THE CONTROLS: a ref level with main, a snapshot ref, a ref outside the two work roots and a token
that merely contains `w3` back nothing; one mark that waited a month for its ref does not move the
bound; fewer than five samples read the declared default and say so.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

from mikemol.expect import Having, That, holds, instance

from mikemol.pathsforward import keptworking, ledger
from mikemol.pathsforward.keptworking import Tip
from mikemol.pathsforward.ledger import Entry, Parsed

_NOW = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)
_HOUR = 3600.0
_DAY = 86400.0
_LISTING = (
    "refs/wip/pr-w1 2 0 10\n"
    "refs/wip/pr-w2 0 4 10\n"
    "refs/wip/unmapped-w3 5 0 10\n"
    "not a row\n"
    "refs/review/w4 1 9 10\n"
)


def _line(at: datetime, kind: str, symbol: str, outcome: str) -> Parsed:
    """Write one ledger line at `at` and read it back, as the file would hold it.

    Returns:
        the parsed line.

    """
    stamp = at.strftime("%Y-%m-%dT%H:%M:%SZ")
    parsed = ledger.parse(ledger.line(Entry(kind, symbol, outcome, "writer", "note"), stamp))
    return instance(parsed, Parsed)


def _mark(symbol: str, at: datetime) -> Parsed:
    return _line(at, "status", symbol, "ready>working")


def _first(symbol: str, at: datetime) -> Parsed:
    return _line(at, "kept", symbol, "first-ref")


def _proc(root: Path, pid: int, *argv: str) -> None:
    folder = root / str(pid)
    folder.mkdir()
    (folder / "cmdline").write_bytes("\0".join(argv).encode() + b"\0")


def test_a_ref_names_the_cards_in_its_last_component() -> None:
    """`pr-w3332` and `w4427-r1` name one card each; a ref that names two names both."""
    That(keptworking.ref_cards("refs/wip/pr-w3332")).equals(["W3332"])
    That(keptworking.ref_cards("refs/wip/w4427-r1")).equals(["W4427"])
    That(keptworking.ref_cards("refs/review/W2610-W2611-both")).equals(["W2610", "W2611"])


def test_a_snapshot_a_foreign_ref_and_a_longer_token_name_nothing() -> None:
    """The controls: unmapped snapshots, a ref outside the work roots, `arrow3` and a bare `w`."""
    That(keptworking.ref_cards("refs/wip/unmapped-w5")).equals([])
    That(keptworking.ref_cards("refs/wip/unmapped/w5")).equals([])
    That(keptworking.ref_cards("refs/heads/w5")).equals([])
    That(keptworking.ref_cards("refs/wip/arrow3")).equals([])
    That(keptworking.ref_cards("refs/wip/w")).equals([])


def test_candidates_are_the_refs_with_commits_off_main_newest_first() -> None:
    """W2's ref is level with main, W3's is a snapshot, a row that does not read is skipped."""
    That(keptworking.candidates(_LISTING)).equals(
        {"W1": [Tip("refs/wip/pr-w1", 10)], "W4": [Tip("refs/review/w4", 10)]}
    )
    two = "refs/wip/pr-w1-r2 1 0 100\nrefs/wip/pr-w1 1 0 200\nrefs/wip/pr-w1-a 1 0 100\n"
    That(keptworking.candidates(two)).equals(
        {
            "W1": [
                Tip("refs/wip/pr-w1", 200),
                Tip("refs/wip/pr-w1-a", 100),
                Tip("refs/wip/pr-w1-r2", 100),
            ]
        }
    )


def test_a_patch_line_with_a_plus_is_work_and_all_minus_is_landed_by_content() -> None:
    """`git cherry` marks a commit main lacks with `+` and one it holds, rebuilt, with `-`."""
    holds(keptworking.is_live("- aaa\n+ bbb\n"))
    holds(not keptworking.is_live("- aaa\n- bbb\n"))
    holds(not keptworking.is_live(""))


class _Git:
    """A stand-in git: one listing, one `cherry` answer per ref, and the refs it was asked."""

    def __init__(self, listing: str, cherries: dict[str, str | None]) -> None:
        self.listing = listing
        self.cherries = cherries
        self.asked: list[str] = []
        self.argv: list[list[str]] = []

    def __call__(self, argv: list[str]) -> str | None:
        self.argv.append(argv)
        if "for-each-ref" in argv:
            return self.listing
        self.asked.append(argv[-1])
        return self.cherries.get(argv[-1])


def test_a_ref_replayed_and_landed_under_other_shas_backs_nothing() -> None:
    """Ahead of main by ancestry, but every patch is already on main: not kept."""
    git = _Git("refs/wip/pr-w1 3 0 100\n", {"refs/wip/pr-w1": "- a\n- b\n- c\n"})
    That(keptworking.read_refs(Path("/repo"), git, {"W1"})).equals({})


def test_a_ref_with_one_landed_commit_and_one_new_one_is_kept() -> None:
    """One `+` among the `-`: the new commit is still work."""
    git = _Git("refs/wip/pr-w1 2 0 100\n", {"refs/wip/pr-w1": "- a\n+ b\n"})
    That(keptworking.read_refs(Path("/repo"), git, {"W1"})).equals(
        {"W1": Tip("refs/wip/pr-w1", 100)}
    )


def test_an_older_ref_with_unlanded_work_keeps_a_card_whose_newest_ref_landed() -> None:
    """Newest first, each tried until one has a `+`: here the second, so both were asked."""
    listing = "refs/wip/pr-w1-r2 1 0 200\nrefs/wip/pr-w1 1 0 100\n"
    git = _Git(listing, {"refs/wip/pr-w1-r2": "- a\n", "refs/wip/pr-w1": "+ b\n"})
    That(keptworking.read_refs(Path("/repo"), git, {"W1"})).equals(
        {"W1": Tip("refs/wip/pr-w1", 100)}
    )
    That(git.asked).equals(["refs/wip/pr-w1-r2", "refs/wip/pr-w1"])


def test_a_live_newest_ref_costs_one_cherry_and_stops() -> None:
    """The common case: the newest ref has a `+`, so the older one is never asked."""
    listing = "refs/wip/pr-w1-r2 1 0 200\nrefs/wip/pr-w1 1 0 100\n"
    git = _Git(listing, {"refs/wip/pr-w1-r2": "+ a\n", "refs/wip/pr-w1": "+ b\n"})
    That(keptworking.read_refs(Path("/repo"), git, {"W1"})).equals(
        {"W1": Tip("refs/wip/pr-w1-r2", 200)}
    )
    That(git.asked).equals(["refs/wip/pr-w1-r2"])


def test_only_wanted_cards_and_refs_ahead_of_main_are_ever_tried() -> None:
    """W2 is level with main (ahead 0) and W9 is not working: neither costs a `git cherry`."""
    listing = "refs/wip/pr-w1 1 0 5\nrefs/wip/pr-w2 0 3 5\nrefs/wip/pr-w9 4 0 5\n"
    git = _Git(listing, {"refs/wip/pr-w1": "+ a\n", "refs/wip/pr-w9": "+ z\n"})
    That(keptworking.read_refs(Path("/repo"), git, {"W1", "W2"})).equals(
        {"W1": Tip("refs/wip/pr-w1", 5)}
    )
    That(git.asked).equals(["refs/wip/pr-w1"])


def test_a_ref_naming_two_cards_is_tried_once_and_backs_both() -> None:
    """One `git cherry` serves every card the ref names."""
    git = _Git("refs/wip/w1-w2 1 0 5\n", {"refs/wip/w1-w2": "+ a\n"})
    got = keptworking.read_refs(Path("/repo"), git, {"W1", "W2"})
    That(got).equals({"W1": Tip("refs/wip/w1-w2", 5), "W2": Tip("refs/wip/w1-w2", 5)})
    That(git.asked).equals(["refs/wip/w1-w2"])


def test_a_cherry_that_cannot_answer_is_none_and_not_no_refs() -> None:
    """A failed `git cherry` says nothing was read; an empty map would lapse the card."""
    git = _Git("refs/wip/pr-w1 1 0 5\n", {"refs/wip/pr-w1": None})
    That(keptworking.read_refs(Path("/repo"), git, {"W1"})).is_same(None)
    That(keptworking.read_refs(Path("/repo"), lambda _argv: None, {"W1"})).is_same(None)


def test_the_listing_asks_for_both_work_roots_the_distance_and_the_date() -> None:
    """One `for-each-ref` over the two roots, then `cherry` against main for each ref tried."""
    git = _Git("refs/wip/pr-w1 1 0 5\n", {"refs/wip/pr-w1": "+ a\n"})
    keptworking.read_refs(Path("/repo"), git, {"W1"})
    listing, cherry = git.argv
    That(listing[:4]).equals(["git", "-C", "/repo", "for-each-ref"])
    Having(listing[4]).contains("%(ahead-behind:refs/heads/main)")
    Having(listing[4]).contains("%(committerdate:unix)")
    That(listing[5:]).equals(["refs/wip", "refs/review"])
    That(cherry).equals(["git", "-C", "/repo", "cherry", "refs/heads/main", "refs/wip/pr-w1"])


_ROOT = Path("/repo")


def _owned(_entry: Path) -> Path | None:
    """Place every fake process in this repository's queue, except as a test says otherwise.

    Returns:
        the queue root that owns the process.

    """
    return _ROOT


def test_a_running_process_names_the_cards_in_its_argv(tmp_path: Path) -> None:
    """The writer, this process, a non-process entry and an unreadable one back nothing."""
    _proc(tmp_path, 10, "bash", "-c", "pytest -k w77")
    _proc(tmp_path, 11, "mikemol-paths-forward", "--update", "W78")
    _proc(tmp_path, 12, "sleep", "W79")
    _proc(tmp_path, 13, "python", "tool-w8-thing")
    (tmp_path / "14").mkdir()
    (tmp_path / "self").mkdir()
    got = keptworking.running(tmp_path, 12, _ROOT, _owned)
    That(got).equals({"W77": "process 10", "W8": "process 13"})


def test_a_process_in_another_directory_or_one_that_cannot_be_placed_keeps_nothing(
    tmp_path: Path,
) -> None:
    """A `claude --bg` named for W533 and a scratchpad path holding w197 keep no card here."""
    _proc(tmp_path, 20, "claude", "--bg", "--name", "GitHub onboarding (W533)")
    _proc(tmp_path, 21, "python", "/scratch/w197-rev3-demand/run.py")
    _proc(tmp_path, 22, "pytest", "-k", "w31")
    _proc(tmp_path, 23, "pytest", "-k", "w32")
    _proc(tmp_path, 24, "pytest", "-k", "w33")
    owners: dict[str, Path | None] = {
        "20": Path("/home/other-repo"),
        "21": Path("/elsewhere/scratch"),
        "22": None,
        "23": _ROOT,
        "24": Path("/repository-sibling"),
    }
    got = keptworking.running(tmp_path, 1, _ROOT, lambda entry: owners[entry.name])
    That(got).equals({"W32": "process 23"})


def _queue_dir(folder: Path) -> Path:
    """Make a directory that holds a queue file.

    Returns:
        the directory.

    """
    (folder / ".claude").mkdir(parents=True)
    (folder / ".claude" / "paths-forward.json").write_text("{}", encoding="utf-8")
    return folder


def test_a_directory_belongs_to_the_nearest_queue_above_it(tmp_path: Path) -> None:
    """The fleet root owns a folder with no queue of its own; a repo with a queue owns itself."""
    fleet = _queue_dir(tmp_path / "github")
    repo = _queue_dir(fleet / "nemik")
    plain = fleet / ".nemik-stacks" / "run-1"
    plain.mkdir(parents=True)
    That(keptworking.queue_root(fleet)).equals(fleet)
    That(keptworking.queue_root(repo / "src")).equals(repo)
    That(keptworking.queue_root(repo)).equals(repo)
    That(keptworking.queue_root(plain)).equals(fleet)


def test_a_directory_with_no_queue_above_it_and_a_fake_queue_entry_belong_to_none(
    tmp_path: Path,
) -> None:
    """A folder named like the queue file is not a queue; nothing above means None."""
    alone = tmp_path / "alone"
    (alone / ".claude" / "paths-forward.json").mkdir(parents=True)
    That(keptworking.queue_root(alone)).is_same(None)


def test_the_real_owner_reads_the_cwd_and_places_it_and_none_when_it_cannot() -> None:
    """`/proc/self` is placed by where this test runs; an unreadable entry owns nothing."""
    That(keptworking.process_owner(Path("/proc/self"))).equals(keptworking.queue_root(Path.cwd()))
    That(keptworking.process_owner(Path("/proc/self/fd"))).is_same(None)


def test_the_real_reader_places_a_process_by_its_cwd_entry_and_none_when_it_cannot() -> None:
    """`/proc/self` runs where this test does; a folder with no `cwd` entry cannot be placed."""
    That(keptworking.process_cwd(Path("/proc/self"))).equals(Path.cwd())
    That(keptworking.process_cwd(Path("/proc/self/fd"))).is_same(None)


def test_a_ref_whose_newest_commit_is_inside_the_bound_is_active_and_older_is_parked() -> None:
    """The bound itself is still active; one second past it is parked (host, 2026-12-30)."""
    tips = {
        "W1": Tip("refs/wip/pr-w1", 1000),
        "W2": Tip("refs/review/w2-r2", 999),
        "W3": Tip("refs/wip/pr-w3", 5000),
    }
    active, parked = keptworking.split_active(tips, 3000.0, 2000.0)
    That(active).equals({"W1": "refs/wip/pr-w1", "W3": "refs/wip/pr-w3"})
    That(parked).equals({"W2": Tip("refs/review/w2-r2", 999)})


def test_the_arms_join_with_a_ref_winning_over_a_stack_over_a_process() -> None:
    """One card named by all three reads as its ref; the stack beats the process."""
    got = keptworking.backed(
        {"W1": "refs/wip/w1"},
        frozenset({"W1", "W2"}),
        {"W1": "process 5", "W2": "process 6", "W3": "process 7"},
    )
    That(got).equals({"W1": "refs/wip/w1", "W2": "live stack", "W3": "process 7"})


def test_a_mark_is_the_newest_line_where_status_went_to_working() -> None:
    """A move away from working is not a mark; a second mark replaces the first."""
    old, new = _NOW - timedelta(days=9), _NOW - timedelta(days=2)
    entries = [
        _mark("W1", old),
        _line(old, "status", "W1", "working>ready"),
        _mark("W1", new),
        _mark("W2", old),
    ]
    That(keptworking.marks(entries)).equals({"W1": new, "W2": old})


def test_a_mark_with_no_kept_line_since_is_owed_one() -> None:
    """W1 re-marked after its kept line owes another; W2 never had one."""
    first, second, third = (_NOW - timedelta(days=n) for n in (5, 4, 1))
    entries = [_mark("W1", first), _first("W1", second), _mark("W2", first), _mark("W1", third)]
    That(keptworking.unnoted(entries, keptworking.marks(entries))).equals({"W1", "W2"})
    held = entries[:3]
    That(keptworking.unnoted(held, keptworking.marks(held))).equals({"W2"})


def test_a_lag_is_the_time_from_the_mark_to_the_first_ref_inside_the_window() -> None:
    """Two hours inside the window counts; a month-old pair and a kept line with no mark do not."""
    inside, old = _NOW - timedelta(days=3), _NOW - timedelta(days=45)
    entries = [
        _mark("W1", inside),
        _first("W1", inside + timedelta(hours=2)),
        _mark("W2", old),
        _first("W2", old + timedelta(hours=1)),
        _first("W3", inside),
    ]
    That(keptworking.lags(entries, _NOW)).equals([2 * _HOUR])


def test_too_few_samples_use_the_declared_default_and_say_so() -> None:
    """Four marks that gained a ref are too few to learn from."""
    got = keptworking.bound([1.0, 2.0, 3.0, 4.0])
    That(got).equals(keptworking.Bound(keptworking.DEFAULT_BOUND_S, 4, learned=False))
    That(got.words()).equals("bound 48.0h, default (4 marks)")


def test_the_bound_is_the_90th_percentile_by_nearest_rank() -> None:
    """Ten samples 1 to 10: the ninth, which is 9."""
    got = keptworking.bound([float(n) for n in range(1, 11)])
    That(got).equals(keptworking.Bound(9.0, 10, learned=True))
    That(got.words()).equals("bound 0.0h, learned from 10 marks")


def test_one_huge_outlier_does_not_move_the_bound() -> None:
    """Twenty marks that took an hour: adding one that took forty days leaves the bound an hour."""
    steady = [_HOUR] * 20
    That(keptworking.bound(steady).seconds).equals(_HOUR)
    That(keptworking.bound([*steady, 40 * _DAY]).seconds).equals(_HOUR)
