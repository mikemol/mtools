# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The merge train gates the joined tip once, bisects a red, lands the green, refuses the bad.

⚑ REAL GIT AND A REAL GATE HOOK: the pre-commit counts its own runs into the real checkout and
refuses when any file in the tree it was handed contains the word `bad`, so "one gate for three
stacks" and "about log2(n) gates for a red" are read from a file the gate wrote, not from the
module. ⚑ THE LOG IS READ BACK: what landed shows as commits on HEAD, and a refused stack as a
commit that is not there.
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from mikemol.expect import Having, That, holds, needed

from mikemol.hooks import commit_kata as ck
from mikemol.hooks import commit_verdict, stackrun, traindrive, trainround
from mikemol.hooks.trainjoin import Follower
from mikemol.hooks.traintel import Stats

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence
    from pathlib import Path

    import pytest


_EXECUTABLE = 0o755
_GATE = (
    '#!/bin/sh\necho run >> "$MIKEMOL_REAL_ROOT/runs"\n'
    'if grep -rq bad --exclude-dir=.git .; then echo "found bad" >&2; exit 1; fi\n'
)
_PUSH = "#!/bin/sh\ngit push origin HEAD:main\n"
_WITHDRAWN = '#!/bin/sh\necho run >> "$MIKEMOL_REAL_ROOT/runs"\nexit 75\n'
_WITHDRAW_LATE = (
    '#!/bin/sh\necho run >> "$MIKEMOL_REAL_ROOT/runs"\n'
    'if grep -rq bad --exclude-dir=.git .; then echo "found bad" >&2; exit 1; fi\n'
    "if grep -rq withdraw --exclude-dir=.git .; then exit 75; fi\n"
)
# A gate that passes, then moves the git directory away and leaves a `.git` file naming nothing.
_BREAKS_GIT_DIR = (
    '#!/bin/sh\necho run >> "$MIKEMOL_REAL_ROOT/runs"\n'
    'mv "$MIKEMOL_REAL_ROOT/.git" "$MIKEMOL_REAL_ROOT/../kept.git"\n'
    'echo "not a pointer" > "$MIKEMOL_REAL_ROOT/.git"\n'
)
# A gate that passes and moves HEAD of the real repository while it runs, as a second session would.
_MOVES_HEAD = (
    '#!/bin/sh\necho run >> "$MIKEMOL_REAL_ROOT/runs"\n'
    'git -C "$MIKEMOL_REAL_ROOT" -c core.hooksPath=/dev/null '
    "commit --quiet --allow-empty -m moved\n"
)
_WITHDRAW_CODE = 75
_NAMES = ("a.txt", "b.txt", "c.txt")
_THREE = 3
_TWO = 2


def _git(root: Path, *args: str) -> str:
    return ck.run_git_in(list(args), {}, root).stdout


def _repo(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    bad: str = "",
    gate: str = _GATE,
    late: str = "",
) -> Path:
    for name in [name for name in os.environ if name.startswith("GIT_")]:
        monkeypatch.delenv(name)
    for key, value in {
        "GIT_CEILING_DIRECTORIES": str(tmp_path),
        "GIT_AUTHOR_NAME": "t",
        "GIT_AUTHOR_EMAIL": "t@example.invalid",
        "GIT_COMMITTER_NAME": "t",
        "GIT_COMMITTER_EMAIL": "t@example.invalid",
        "GIT_CONFIG_NOSYSTEM": "1",
        "HOME": str(tmp_path),
    }.items():
        monkeypatch.setenv(key, value)
    remote = tmp_path / "origin.git"
    remote.mkdir()
    _git(remote, "init", "--quiet", "--bare", "-b", "main")
    root = tmp_path / "repo"
    root.mkdir()
    _git(root, "init", "--quiet", "-b", "main")
    for name in _NAMES:
        (root / name).write_text("original\n", encoding="utf-8")
    _git(root, "add", ".")
    _git(root, "commit", "--quiet", "-m", "first")
    _git(root, "remote", "add", "origin", str(remote))
    _git(root, "push", "--quiet", "origin", "HEAD:main")
    for hook_name, text in (("pre-commit", gate), ("post-commit", _PUSH)):
        hook = root / ".git" / "hooks" / hook_name
        hook.write_text(text, encoding="utf-8")
        hook.chmod(_EXECUTABLE)
    for name in _NAMES:
        text = "bad\n" if name == bad else f"edited {name}\n"
        text = "withdraw\n" if name == late else text
        (root / name).write_text(text, encoding="utf-8")
    return root


def _drive(
    root: Path,
    tmp_path: Path,
    paths: tuple[str, ...] = _NAMES,
    rounds: list[trainround.RoundRecord] | None = None,
) -> dict[str, traindrive.Verdict]:
    groups = [
        Follower(key, (stackrun.Item(f"W{key}", f"card {key}", "", (path,)),))
        for key, path in zip(("1", "2", "3"), paths, strict=True)
    ]
    seams = stackrun.Seams(
        run=ck.run_git_in,
        namespace=tmp_path / "gate",
        message_of=lambda item: f"{item.subject}\n\nWaypoint: {item.waypoint}\n",
        published=lambda _sha: "PUSHED",
    )
    on_round = rounds.append if rounds is not None else None
    return {v.key: v for v in traindrive.drive(root, groups, seams, None, on_round)}


def _runs(root: Path) -> int:
    return len((root / "runs").read_text(encoding="utf-8").splitlines())


def _subjects(root: Path) -> list[str]:
    return _git(root, "log", "--format=%s").splitlines()


def test_a_green_queue_is_one_gate_and_every_stack_lands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Three stacks, one gate run, three COMMITTED verdicts, HEAD three commits ahead."""
    root = _repo(tmp_path, monkeypatch)
    got = _drive(root, tmp_path)
    That(_runs(root)).equals(1)
    That([got[k].code for k in ("1", "2", "3")]).equals([0, 0, 0])
    needed(all("COMMITTED repo" in v.text for v in got.values()))
    That(_subjects(root)[:_THREE]).equals(["card 3", "card 2", "card 1"])


def test_a_bad_middle_stack_is_refused_and_the_rest_land_in_four_gates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tip red, two probes find stack 2, then stacks 1 and 3 land: 1 + 2 + 1 gate runs."""
    root = _repo(tmp_path, monkeypatch, bad="b.txt")
    got = _drive(root, tmp_path)
    That(got["1"].code).equals(0)
    That(got["2"].code).not_equals(0)
    That(got["3"].code).equals(0)
    Having(got["2"].text).contains("found bad")
    Having(got["2"].text).contains("REFUSED repo")
    That(_runs(root)).equals(len(("tip", "probe", "probe", "rest")))
    That(_subjects(root)[:_THREE]).equals(["card 3", "card 1", "first"])


def test_a_first_stack_that_fails_alone_is_refused_and_the_others_land(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An empty prefix: nothing lands before it, the stacks behind it are judged anew."""
    root = _repo(tmp_path, monkeypatch, bad="a.txt")
    got = _drive(root, tmp_path)
    That(got["1"].code).not_equals(0)
    That(got["2"].code).equals(0)
    That(got["3"].code).equals(0)
    That(_subjects(root)[:_THREE]).equals(["card 3", "card 2", "first"])


def test_a_stack_that_cannot_be_built_is_not_committed_and_the_rest_go_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A path that is not there drops its stack with NOT COMMITTED; the queue is not refused."""
    root = _repo(tmp_path, monkeypatch)
    got = _drive(root, tmp_path, ("a.txt", "missing.txt", "c.txt"))
    That(got["2"].code).not_equals(0)
    Having(got["2"].text).contains("NOT COMMITTED repo")
    That(got["1"].code).equals(0)
    That(got["3"].code).equals(0)
    That(_runs(root)).equals(1)


_SUMMARY_GATE = (
    '#!/bin/sh\necho run >> "$MIKEMOL_REAL_ROOT/runs"\n'
    'echo "gate jobs=2 cores=24 load1=39.4 floor=2 (held at the floor)"\n'
    "if grep -rq bad --exclude-dir=.git .; then\n"
    '  echo "pre-commit: REFUSED \u2014 the following check(s) failed:" >&2\n'
    '  echo "  - check_x" >&2\n  exit 1\nfi\n'
)


def _summary_gate(root: Path) -> None:
    hook = root / ".git" / "hooks" / "pre-commit"
    hook.write_text(_SUMMARY_GATE, encoding="utf-8")
    hook.chmod(_EXECUTABLE)


def test_a_green_train_records_one_round_with_the_throttle_the_gate_was_held_to(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W1715: one round, three members, one gate, and the admission line read from its output."""
    root = _repo(tmp_path, monkeypatch)
    _summary_gate(root)
    rounds: list[trainround.RoundRecord] = []
    _drive(root, tmp_path, rounds=rounds)
    [only] = rounds
    That((only.number, only.members, only.verdict, only.gates)).equals((1, _THREE, "green", 1))
    That((only.facts.jobs, only.facts.cores, only.facts.load1)).equals(("2", "24", "39.4"))
    holds(not only.failed)
    holds(only.window[0] <= only.window[1])


def test_a_refusal_records_a_red_round_naming_the_failed_check_then_a_green_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Tip red and two probes in round one, with the gate's own summary; the rest land in two."""
    root = _repo(tmp_path, monkeypatch, bad="b.txt")
    _summary_gate(root)
    rounds: list[trainround.RoundRecord] = []
    _drive(root, tmp_path, rounds=rounds)
    shape = [(r.number, r.members, r.verdict, r.gates) for r in rounds]
    That(shape).equals([(1, _THREE, "red", _THREE), (2, 1, "green", 1)])
    That(rounds[0].failed).equals("check_x")
    holds(not rounds[1].failed)


def test_an_unbuildable_stack_is_an_unbuilt_round_and_the_next_round_is_green(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The build fails before any gate: no gates, no facts, then the rest go on."""
    root = _repo(tmp_path, monkeypatch)
    _summary_gate(root)
    rounds: list[trainround.RoundRecord] = []
    _drive(root, tmp_path, ("a.txt", "missing.txt", "c.txt"), rounds)
    That([(r.verdict, r.gates) for r in rounds]).equals([("unbuilt", 0), ("green", 1)])
    holds(not rounds[0].facts.jobs)


def test_a_green_prefix_under_a_red_tip_is_stamped_for_the_tree_it_was_gated_at(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stacks 1 and 2 land under a red tip: card 2 names its own tree, card 1 names W2, never W3."""
    root = _repo(tmp_path, monkeypatch, bad="c.txt")
    got = _drive(root, tmp_path)
    That([got[k].code == 0 for k in ("1", "2", "3")]).equals([True, True, False])
    top = _git(root, "log", "-1", "--format=%B", "HEAD")
    below = _git(root, "log", "-1", "--format=%B", "HEAD~1")
    tree = _git(root, "rev-parse", "HEAD^{tree}").strip()
    Having(top).contains(f"Gated-Tree: {tree}")
    Having(below).contains("Gated-by: W2")
    Having(top).lacks("W3")
    Having(below).lacks("W3")


def test_a_withdrawn_tip_is_one_gate_no_bisection_and_the_followers_get_no_verdict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W1944: a gate that exits 75 is a stop; the leader is told and the rest run alone."""
    root = _repo(tmp_path, monkeypatch, gate=_WITHDRAWN)
    rounds: list[trainround.RoundRecord] = []
    got = _drive(root, tmp_path, rounds=rounds)
    That(_runs(root)).equals(1)
    That(list(got)).equals(["1"])
    That(got["1"].code).equals(_WITHDRAW_CODE)
    Having(got["1"].text).contains("REFUSED repo (rc=75)")
    Having(got["1"].text).contains("run again on their own turn")
    That(_subjects(root)).equals(["first"])
    That([r.verdict for r in rounds]).equals([trainround.WITHDRAWN])


def test_a_landing_refused_for_want_of_a_git_directory_is_not_committed_for_every_group(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """github:R1356: the gate leaves an unparseable `.git`; no group is told RACED, none landed."""
    root = _repo(tmp_path, monkeypatch, gate=_BREAKS_GIT_DIR)
    rounds: list[trainround.RoundRecord] = []
    got = _drive(root, tmp_path, rounds=rounds)
    That(sorted(got)).equals(["1", "2", "3"])
    That({v.code for v in got.values()}).equals({ck.EXIT_NOT_COMMITTED})
    for verdict in got.values():
        needed(verdict.text.startswith("NOT COMMITTED repo:"))
        Having(verdict.text).contains("cannot be found")
        Having(verdict.text).lacks("RACED")
        That(commit_verdict.kind_of(verdict.text, verdict.code)).equals("NOT_COMMITTED")
    That(_subjects(tmp_path / "kept.git")).equals(["first"])
    That([r.verdict for r in rounds]).equals([trainround.UNLANDABLE])


def test_a_head_that_moved_while_the_train_was_gated_is_raced_for_every_group(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A second session's commit during the gate: each group is told RACED and none lands."""
    root = _repo(tmp_path, monkeypatch, gate=_MOVES_HEAD)
    got = _drive(root, tmp_path)
    That(sorted(got)).equals(["1", "2", "3"])
    for verdict in got.values():
        That(verdict.code).equals(stackrun.EXIT_RACED)
        That(verdict.text).equals(
            "RACED repo: HEAD moved while the train was gated; none of it landed\n"
        )
    That(_subjects(root)).equals(["moved", "first"])


def test_a_red_tip_that_is_not_a_withdraw_is_still_bisected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The control: only the withdraw code is a stop; an ordinary red is still bisected."""
    root = _repo(tmp_path, monkeypatch, bad="b.txt")
    got = _drive(root, tmp_path)
    That(sorted(got)).equals(["1", "2", "3"])
    holds(_runs(root) > 1)


def test_a_withdraw_after_the_leader_has_its_verdict_tells_nobody_more(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Stack a lands and b is refused, then c's gate is withdrawn: c gets no verdict."""
    root = _repo(tmp_path, monkeypatch, bad="b.txt", gate=_WITHDRAW_LATE, late="c.txt")
    got = _drive(root, tmp_path)
    That(sorted(got)).equals(["1", "2"])
    That(got["1"].code).equals(0)
    Having(got["1"].text).contains("COMMITTED repo")
    That(got["2"].code).not_equals(0)
    Having(got["2"].text).contains("found bad")


def _drive_with(
    root: Path,
    tmp_path: Path,
    refusal: Callable[[Sequence[stackrun.Item]], str | None],
    admission: Callable[[Sequence[stackrun.Item]], str | None],
) -> dict[str, traindrive.Verdict]:
    groups = [
        Follower(key, (stackrun.Item(f"W{key}", f"card {key}", "", (path,)),))
        for key, path in zip(("1", "2", "3"), _NAMES, strict=True)
    ]
    seams = stackrun.Seams(
        run=ck.run_git_in,
        namespace=tmp_path / "gate",
        message_of=lambda item: f"{item.subject}\n\nWaypoint: {item.waypoint}\n",
        published=lambda _sha: "PUSHED",
        admission=admission,
        landing_refusal=refusal,
    )
    return {v.key: v for v in traindrive.drive(root, groups, seams)}


def _no(_items: Sequence[stackrun.Item]) -> str | None:
    return None


def _refuse_second(items: Sequence[stackrun.Item]) -> str | None:
    return "behind its ratchet paydown" if items[0].waypoint == "W2" else None


def test_a_group_the_pace_refuses_at_the_landing_is_a_verdict_and_the_others_land(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F2: no exception; the refused group is told, HEAD gains only the others, the leader lives."""
    root = _repo(tmp_path, monkeypatch)
    got = _drive_with(root, tmp_path, _refuse_second, _no)
    That(got["2"].code).equals(1)
    Having(got["2"].text).contains("refused at the landing: behind its ratchet paydown")
    That(got["1"].code).equals(0)
    That(got["3"].code).equals(0)
    That(_subjects(root)[:_THREE]).equals(["card 3", "card 1", "first"])


def test_a_groups_admission_trailer_is_its_own_not_a_neighbours(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """F1: a row that admits only group 2 writes its trailer on group 2's commit alone."""

    def only_second(items: Sequence[stackrun.Item]) -> str | None:
        return "r/W2" if items[0].waypoint == "W2" else None

    root = _repo(tmp_path, monkeypatch)
    got = _drive_with(root, tmp_path, _no, only_second)
    That([got[k].code for k in ("1", "2", "3")]).equals([0, 0, 0])
    bodies = _git(root, "log", "--format=%B%x00").split("\0")
    carriers = [body for body in bodies if "Admission: r/W2" in body]
    That(len(carriers)).equals(1)
    Having(carriers[0]).contains("card 2")


def _second_needs_an_admission(items: Sequence[stackrun.Item]) -> bool:
    return items[0].waypoint == "W2"


def _train(
    root: Path, tmp_path: Path, needs: Callable[[Sequence[stackrun.Item]], bool]
) -> tuple[dict[str, traindrive.Verdict], Stats, list[tuple[str, str]]]:
    seen: list[tuple[str, str]] = []

    def judge(items: Sequence[stackrun.Item]) -> str | None:
        head = ck.run_git_in(["rev-parse", "HEAD"], {}, root).stdout.strip()
        seen.append((items[0].waypoint, head))
        return None

    groups = [
        Follower(key, (stackrun.Item(f"W{key}", f"card {key}", "", (path,)),))
        for key, path in zip(("1", "2", "3"), _NAMES, strict=True)
    ]
    seams = stackrun.Seams(
        run=ck.run_git_in,
        namespace=tmp_path / "gate",
        message_of=lambda item: f"{item.subject}\n\nWaypoint: {item.waypoint}\n",
        published=lambda _sha: "PUSHED",
        landing_refusal=judge,
        needs_admission=needs,
    )
    stats = Stats()
    got = {v.key: v for v in traindrive.drive(root, groups, seams, stats)}
    return got, stats, seen


def test_a_group_needing_an_admission_is_judged_on_the_head_the_groups_before_it_landed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """B1: the round ends before group 2, so its judgement reads HEAD at 'card 1', not the start."""
    root = _repo(tmp_path, monkeypatch)
    start = _git(root, "rev-parse", "HEAD").strip()
    got, stats, seen = _train(root, tmp_path, _second_needs_an_admission)
    That([got[k].code for k in ("1", "2", "3")]).equals([0, 0, 0])
    That(stats.rounds).equals(_TWO)
    second = [head for waypoint, head in seen if waypoint == "W2"]
    second = needed(second)
    Having(second).lacks(start)
    That({_git(root, "log", "-1", "--format=%s", head).strip() for head in second}).equals(
        {"card 1"}
    )


def test_with_no_group_needing_an_admission_the_train_is_one_round(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The break costs a round only where a group needs it."""
    root = _repo(tmp_path, monkeypatch)
    got, stats, _seen = _train(root, tmp_path, stackrun.needs_nothing)
    That([got[k].code for k in ("1", "2", "3")]).equals([0, 0, 0])
    That(stats.rounds).equals(1)
