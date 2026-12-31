# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The guard readings a slot word takes itself, one typed answer each, and the grant using them."""

import inspect
import re
from collections.abc import Sequence
from pathlib import Path

from mikemol.expect import Having, That, holds, instance
from mikemol.procrun.proc import Completed, capture

from mikemol.marks import grant, guards, records, writer

_COMMIT = "mikemol-commit"
_LIMIT = 4.0
_BELOW = 0.5
_ABOVE = 9.0
_OTHER = "777a9fc4677c1391bef4b34c452ad2f3996c8dbf"
_TREE = "a9cc431237348145c4970ef3469ab8d68b325445"
_PGREP_ERROR = 2
_COMMIT_ERROR = 3
_TWO = 2


def _git(where: Path, *args: str) -> str:
    argv = ["git", "-C", str(where), "-c", "user.name=t", "-c", "user.email=t@invalid", *args]
    done = capture(argv)
    That(done.returncode).equals(0)
    return done.stdout.strip()


def _world(tmp_path: Path) -> tuple[Path, str]:
    # A root holding one queue repository whose origin main is its one commit; returns the base.
    origin = tmp_path / "origin.git"
    origin.mkdir()
    _git(origin, "init", "--bare", "-b", "main")
    root = tmp_path / "root"
    repo = root / "mtools"
    repo.mkdir(parents=True)
    _git(repo, "init", "-b", "main")
    (repo / ".claude").mkdir()
    (repo / ".claude" / "paths-forward.json").write_text("{}")
    _git(repo, "commit", "--allow-empty", "-m", "base")
    _git(repo, "remote", "add", "origin", str(origin))
    _git(repo, "push", "origin", "main")
    return root, _git(repo, "rev-parse", "HEAD")


def _host(*, bazel: int = 1, gate: str = "[]", commit: int = 0) -> writer.Run:
    # The host's two outside tools answer as told; git runs for real.
    def run(argv: Sequence[str], input_text: str) -> Completed:
        if argv[0] == "pgrep":
            running = "1234 bazel test //x\n" if bazel == 0 else ""
            return Completed(list(argv), bazel, running, "")
        if argv[0] == _COMMIT:
            return Completed(list(argv), commit, gate, "")
        return writer.default_run(argv, input_text)

    return run


def _tools(p99: float | None = _BELOW, limit: float = _LIMIT) -> guards.Tools:
    return guards.Tools(_COMMIT, lambda: p99, limit)


def _want(base: str, sha: str = "", ref: str = "refs/heads/main") -> guards.Want:
    return guards.Want("mtools", base, ref, sha or base)


def _held(
    answer: guards.Taken | guards.Held | writer.Written | writer.NotWritten, name: str
) -> guards.Held:
    held = instance(answer, guards.Held)
    That(held.name).equals(name)
    return held


def test_every_guard_clear_takes_five_readings_in_the_order_of_guards(tmp_path: Path) -> None:
    """W4385: the readings are one per guard, in GUARDS order, and say what was read."""
    root, base = _world(tmp_path)
    second = root / "other"
    second.mkdir()
    (second / ".claude").mkdir()
    (second / ".claude" / "paths-forward.json").write_text("{}")
    taken = instance(guards.take(root, _want(base), _tools(), _host()), guards.Taken)
    That([guard.name for guard in taken.guards]).equals(list(records.GUARDS))
    readings = {guard.name: guard.reading for guard in taken.guards}
    That(readings["origin_main"]).equals(base)
    That(readings["ref_equals_sha"]).equals(base)
    Having(readings["in_gate"]).contains(f"empty for {_TWO} queue repositories")
    Having(readings["kine_p99"]).contains("0.50s")


def test_a_running_bazel_holds_and_an_unreadable_pgrep_holds_too(tmp_path: Path) -> None:
    """W4385: a bazel process holds the word; a pgrep that fails reads nothing, so it holds."""
    root, base = _world(tmp_path)
    running = _held(guards.take(root, _want(base), _tools(), _host(bazel=0)), "bazel_processes")
    Having(running.why).contains("1 bazel test, build or run process")
    broken = _held(
        guards.take(root, _want(base), _tools(), _host(bazel=_PGREP_ERROR)), "bazel_processes"
    )
    Having(broken.why).contains("so nothing was read")


def test_the_bazel_pattern_matches_a_bazel_program_and_no_process_that_only_says_so() -> None:
    """W4385: pgrep reads command lines, so a tail, a shell or an agent naming bazel is no bazel."""
    for line in ("bazel test //x:y", "/usr/bin/bazel build //x", "bazelisk-linux/bazel run //z"):
        holds(re.search(guards.BAZEL, line) is not None, line)
    for line in (
        "tail -f bazel test.log",
        "bash -c bazel build //x",
        "claude --prompt run bazel test and wait",
        "bazel info",
    ):
        holds(re.search(guards.BAZEL, line) is None, line)


def test_anything_in_the_gate_holds_and_an_unreadable_answer_holds_too(tmp_path: Path) -> None:
    """W4385: a non-empty list holds; a failed tool, non-JSON or a non-list is never clear."""
    root, base = _world(tmp_path)
    busy = _held(guards.take(root, _want(base), _tools(), _host(gate='["x"]')), "in_gate")
    Having(busy.why).contains("mtools has 1 in flight or queued")
    failed = _held(guards.take(root, _want(base), _tools(), _host(commit=_COMMIT_ERROR)), "in_gate")
    Having(failed.why).contains("exited 3")
    garbled = _held(guards.take(root, _want(base), _tools(), _host(gate="not json")), "in_gate")
    Having(garbled.why).contains("did not print JSON")
    wrong = _held(guards.take(root, _want(base), _tools(), _host(gate="{}")), "in_gate")
    Having(wrong.why).contains("did not print a list")


def test_a_root_with_no_queue_repository_holds_the_gate_guard(tmp_path: Path) -> None:
    """W4385: nothing under the root to ask is not an empty gate; it is no reading."""
    root, base = _world(tmp_path)
    (root / "mtools" / ".claude" / "paths-forward.json").unlink()
    held = _held(guards.take(root, _want(base), _tools(), _host()), "in_gate")
    Having(held.why).contains("no queue repository")
    nowhere = _held(guards.take(tmp_path / "absent", _want(base), _tools(), _host()), "in_gate")
    Having(nowhere.why).contains("no queue repository")


def test_the_kine_p99_must_be_strictly_under_the_limit_and_a_missing_sample_holds(
    tmp_path: Path,
) -> None:
    """W4385: under the limit is clear, at it and above it hold, and no sample is no reading."""
    root, base = _world(tmp_path)
    instance(guards.take(root, _want(base), _tools(_BELOW), _host()), guards.Taken)
    at = _held(guards.take(root, _want(base), _tools(_LIMIT), _host()), "kine_p99")
    Having(at.why).contains("4.00s is not under the limit 4.00s")
    above = _held(guards.take(root, _want(base), _tools(_ABOVE), _host()), "kine_p99")
    Having(above.why).contains("9.00s is not under the limit 4.00s")
    missing = _held(guards.take(root, _want(base), _tools(None), _host()), "kine_p99")
    Having(missing.why).contains("no p99 sample")


def test_an_origin_main_that_moved_holds_and_a_missing_origin_holds_too(tmp_path: Path) -> None:
    """W4385: origin main must equal the base; a remote that cannot be read is no reading."""
    root, base = _world(tmp_path)
    repo = root / "mtools"
    _git(repo, "commit", "--allow-empty", "-m", "moved")
    _git(repo, "push", "origin", "main")
    moved = _held(guards.take(root, _want(base, base), _tools(), _host()), "origin_main")
    Having(moved.why).contains(f"not the base {base}")
    empty = tmp_path / "empty.git"
    empty.mkdir()
    _git(empty, "init", "--bare", "-b", "main")
    _git(repo, "remote", "set-url", "origin", str(empty))
    bare = _held(guards.take(root, _want(base, base), _tools(), _host()), "origin_main")
    Having(bare.why).contains("ls-remote exited 0")
    _git(repo, "remote", "remove", "origin")
    gone = _held(guards.take(root, _want(base, base), _tools(), _host()), "origin_main")
    Having(gone.why).contains("ls-remote exited")


def test_a_ref_that_is_not_the_tip_holds_and_a_missing_ref_holds_too(tmp_path: Path) -> None:
    """W4385: the stack's ref must be exactly its tip sha, and must exist."""
    root, base = _world(tmp_path)
    other = _held(guards.take(root, _want(base, _OTHER), _tools(), _host()), "ref_equals_sha")
    Having(other.why).contains(f"not the tip {_OTHER}")
    ref = "refs/wip/absent"
    absent = _held(guards.take(root, _want(base, ref=ref), _tools(), _host()), "ref_equals_sha")
    Having(absent.why).contains("does not exist")


def test_the_first_guard_not_clear_is_the_answer_and_later_readers_never_run(
    tmp_path: Path,
) -> None:
    """W4385: bazel before kine in GUARDS order, and the kine reader is not asked."""
    root, base = _world(tmp_path)
    asked: list[str] = []

    def p99() -> float | None:
        asked.append("p99")
        return _ABOVE

    tools = guards.Tools(_COMMIT, p99, _LIMIT)
    _held(guards.take(root, _want(base), tools, _host(bazel=0)), "bazel_processes")
    That(asked).equals([])
    _held(guards.take(root, _want(base), tools, _host()), "kine_p99")
    That(asked).equals(["p99"])


def _draft(base: str, entries: tuple[records.Entry, ...] | None = None) -> grant.Draft:
    covered = entries if entries is not None else (records.Entry("W4385", base),)
    return grant.Draft(
        repo="mtools",
        card="W4385",
        ref="refs/heads/main",
        tree=_TREE,
        holder="mtools",
        base=base,
        entries=covered,
        runs=("pre_gate", "gate"),
    )


def test_a_grant_writes_the_word_with_the_guards_it_took_itself(tmp_path: Path) -> None:
    """W4385: the committed word carries the readings take made, in GUARDS order."""
    root, base = _world(tmp_path)
    entries = (records.Entry("W4195", _OTHER), records.Entry("W4385", base))
    draft = _draft(base, entries)
    written = instance(grant.grant(root, draft, _tools(), _host()), writer.Written)
    text = _git(root / "mtools", "cat-file", "-p", f"{written.ref}:record.json")
    word = instance(records.parse(text), records.Word)
    That([guard.name for guard in word.guards]).equals(list(records.GUARDS))
    That(word.base).equals(base)
    That(word.tip.sha).equals(base)


def test_a_grant_with_a_guard_held_writes_nothing_and_names_the_guard(tmp_path: Path) -> None:
    """W4385: a held guard leaves no marks ref, and an empty draft is refused before any read."""
    root, base = _world(tmp_path)
    held = _held(grant.grant(root, _draft(base), _tools(_ABOVE), _host()), "kine_p99")
    Having(held.why).contains("not under the limit")
    That(_git(root / "mtools", "for-each-ref", "refs/host")).equals("")
    empty = instance(grant.grant(root, _draft(base, ()), _tools(), _host()), writer.NotWritten)
    Having(empty.why).contains("entries is empty")
    That(_git(root / "mtools", "for-each-ref", "refs/host")).equals("")


def test_a_draft_has_no_field_for_guard_text() -> None:
    """W4385: the one path that builds a word takes no guard line from the requester."""
    names = sorted(inspect.signature(grant.Draft).parameters)
    That(names).equals(["base", "card", "entries", "holder", "ref", "repo", "runs", "tree"])
