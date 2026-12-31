# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The marks writer: one record, one commit on the addressed repo's marks ref, nothing else."""

from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest
from mikemol.expect import Having, That, holds, instance
from mikemol.procrun.proc import Completed, capture

from mikemol.marks import records, writer

_SHA = "63cf1ebcb695d6d8293d004740b1b292edd4c41d"
_TREE = "a9cc431237348145c4970ef3469ab8d68b325445"
_BASE = "777a9fc4677c1391bef4b34c452ad2f3996c8dbf"
_REF = "refs/host/marks"


# W4768: THE FIXTURE'S REPOSITORIES MUST BE UNABLE TO START BACKGROUND WORK. `git commit` (and
# merge, fetch and rebase) runs `git maintenance run --auto`, which takes `objects/maintenance.lock`
# and DETACHES (git 2.55): the commit returns while the lock is held, the detached run packs loose
# objects, and the lock is gone a moment later. A test that snapshots a repository's bytes twice
# then sees `.git/objects/maintenance.lock` in the first and not the second, which is the refusal
# that kept the h1 stack out of main (bazel invocation f7bf033a-e39a-4f35-872c-e850d1e6d384).
# Every git call the fixture makes carries both switches, because any of them may be the one that
# triggers it: `maintenance.auto` for the maintenance run and `gc.auto` for the `gc --auto` it
# replaced.
_NO_BACKGROUND_WORK = ("-c", "maintenance.auto=false", "-c", "gc.auto=0")


def _git(where: Path, *args: str) -> str:
    done = capture(["git", *_NO_BACKGROUND_WORK, "-C", str(where), *args])
    That(done.returncode).equals(0)
    return done.stdout


def _repo(root: Path, name: str) -> Path:
    # A real repository named `name` under `root`, with one commit, one tracked file and one
    # untracked file: the things a writer must leave exactly as it found them.
    where = root / name
    where.mkdir()
    _git(where, "init", "-q", "-b", "main")
    (where / "tracked.txt").write_text("tracked\n", encoding="utf-8")
    _git(where, "add", "tracked.txt")
    identity = ("-c", "user.name=t", "-c", "user.email=t@invalid")
    _git(where, *identity, "commit", "-q", "-m", "first")
    (where / "loose.txt").write_text("loose\n", encoding="utf-8")
    return where


# The environment that FORCES auto-maintenance on and certain to find work, so the plant below does
# not depend on load: one commit is enough, and the detached run leaves `maintenance.lock` and a
# `pack/loose-*` pack behind it. Measured on git 2.55: five of five runs of the unfixed fixture
# differed in `.git/objects/maintenance.lock` and the new pack files.
_FORCED_MAINTENANCE = {
    "gc.auto": "1",
    "maintenance.auto": "true",
    "maintenance.loose-objects.auto": "-1",
    "maintenance.pack-refs.auto": "-1",
    "maintenance.pack-refs.enabled": "true",
    "maintenance.loose-objects.enabled": "true",
}


def test_the_fixture_repos_start_no_background_work_even_when_maintenance_is_forced_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W4768: the environment forces auto-maintenance on, and the fixture's commit starts none."""
    monkeypatch.setenv("GIT_CONFIG_COUNT", str(len(_FORCED_MAINTENANCE)))
    for index, (key, value) in enumerate(_FORCED_MAINTENANCE.items()):
        monkeypatch.setenv(f"GIT_CONFIG_KEY_{index}", key)
        monkeypatch.setenv(f"GIT_CONFIG_VALUE_{index}", value)
    where = _repo(tmp_path, "peer")
    background = [
        name
        for name in _bytes_under(where)
        if name.endswith("maintenance.lock") or name.startswith(".git/objects/pack/")
    ]
    That(background).equals([])


def _ruling(
    repo: str = "mtools", text: str = "the marks code lives in its own dist"
) -> records.Ruling:
    return records.Ruling(repo=repo, card="github:W454", text=text)


def _review() -> records.Review:
    finding = records.Finding(1, "a sentinel")
    return records.Review(
        "mtools", "W2965", "refs/wip/w2965-r1", _SHA, _TREE, "host", "REVISE", 1, (finding,)
    )


def _word() -> records.Word:
    return records.Word(
        repo="mtools",
        card="W2965",
        ref="refs/wip/w2965-r2",
        tree=_TREE,
        holder="mtools",
        base=_BASE,
        entries=(records.Entry("W2965", _SHA),),
        runs=("pre_gate", "gate"),
        guards=tuple(records.Guard(name, "clear") for name in records.GUARDS),
    )


def _reviewed() -> records.Reviewed:
    return records.Reviewed(
        review=_review(),
        retro="mtools:R412",
        file="change-mtools-W2965-1-cold.json",
        file_sha256="ab" * 32,
    )


def _refs(where: Path) -> str:
    return _git(where, "for-each-ref", "--format=%(refname) %(objectname)")


def _bytes_under(where: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(where)): path.read_bytes()
        for path in sorted(where.rglob("*"))
        if path.is_file()
    }


def _unreadable() -> list[tuple[str, records.Record]]:
    # One record of every kind that the reader would refuse, each naming the field that breaks it.
    word = _word()
    broken = tuple(records.Guard(name, "one\ntwo") for name in records.GUARDS)
    return [
        ("ruling", _ruling(text="one\ntwo")),
        ("review", replace(_review(), findings=(records.Finding(1, "one\ntwo"),))),
        ("word entry", replace(word, entries=(records.Entry("W2965", "abc"),))),
        ("word guard", replace(word, guards=broken)),
        ("run mark", records.RunMark("mtools", _SHA, "one\ntwo", (_SHA,), "started")),
    ]


def test_a_record_the_reader_would_refuse_is_not_written_whatever_its_kind(
    tmp_path: Path,
) -> None:
    """W4571: a newline in a free-text field or a guard reading, or a short sha, is not written."""
    where = _repo(tmp_path, "mtools")
    before = _refs(where)
    for kind, record in _unreadable():
        refused = instance(writer.write(tmp_path, record), writer.NotWritten)
        holds("would not read back" in refused.why, f"{kind}: {refused.why}")
    That(_refs(where)).equals(before)
    That(_git(where, "for-each-ref", "refs/host")).equals("")


def test_a_refusal_names_the_field_the_reader_names(tmp_path: Path) -> None:
    """W4571: the word's guard reading is named by its place, as the parser words it."""
    _repo(tmp_path, "mtools")
    broken = tuple(records.Guard(name, "one\ntwo") for name in records.GUARDS)
    refused = instance(writer.write(tmp_path, replace(_word(), guards=broken)), writer.NotWritten)
    Having(refused.why).contains("guard")


def test_a_record_that_would_read_back_as_another_is_not_written(tmp_path: Path) -> None:
    """W4571: a submit given as a list renders as a tuple's text and reads back unequal."""
    where = _repo(tmp_path, "mtools")
    listed = cast("tuple[str, ...]", [_SHA])
    record = records.RunMark("mtools", _SHA, "pre_gate", listed, "started")
    refused = instance(writer.write(tmp_path, record), writer.NotWritten)
    Having(refused.why).contains("another record")
    That(_git(where, "for-each-ref", "refs/host")).equals("")


def test_a_record_is_committed_as_one_file_whose_bytes_are_its_canonical_text(
    tmp_path: Path,
) -> None:
    """W4384: the commit holds exactly record.json and it equals what render wrote."""
    mtools = _repo(tmp_path, "mtools")
    written = instance(writer.write(tmp_path, _ruling()), writer.Written)
    That(written.ref).equals(_REF)
    That(_git(mtools, "cat-file", "-p", f"{written.ref}:record.json")).equals(
        records.render(_ruling())
    )
    That(_git(mtools, "ls-tree", "--name-only", written.ref).splitlines()).equals(["record.json"])
    That(_git(mtools, "rev-parse", written.ref).strip()).equals(written.commit)


def test_each_record_is_a_new_commit_on_the_previous_one_newest_first(tmp_path: Path) -> None:
    """W4384: the ref is a history, so a reader lists newest first and nothing is overwritten."""
    mtools = _repo(tmp_path, "mtools")
    first = instance(writer.write(tmp_path, _ruling(text="one")), writer.Written)
    second = instance(writer.write(tmp_path, _review()), writer.Written)
    third = instance(writer.write(tmp_path, _word()), writer.Written)
    That(_git(mtools, "rev-list", third.ref).split()).equals(
        [third.commit, second.commit, first.commit]
    )
    That(_git(mtools, "log", "--format=%s", third.ref).splitlines()).equals(
        ["WORD mtools W2965", "REVIEW mtools W2965", "RULING mtools github:W454"]
    )


def test_a_reviewed_is_committed_under_its_own_kind_and_the_card_it_reviews(tmp_path: Path) -> None:
    """W3283: the subject names the kind, repo and card; the bytes are the canonical text."""
    mtools = _repo(tmp_path, "mtools")
    written = instance(writer.write(tmp_path, _reviewed()), writer.Written)
    That(_git(mtools, "log", "--format=%s", written.ref).splitlines()).equals(
        ["REVIEWED mtools W2965"]
    )
    That(_git(mtools, "cat-file", "-p", f"{written.ref}:record.json")).equals(
        records.render(_reviewed())
    )


def test_a_run_mark_is_committed_with_its_run_and_status_in_the_subject(tmp_path: Path) -> None:
    """W4563: a run is a record like the others, and its commit names the run and its status."""
    mtools = _repo(tmp_path, "mtools")
    started = records.RunMark("mtools", _SHA, "gate", (_BASE, _SHA), "started")
    passed = replace(started, status="passed")
    instance(writer.write(tmp_path, started), writer.Written)
    last = instance(writer.write(tmp_path, passed), writer.Written)
    That(_git(mtools, "log", "--format=%s", last.ref).splitlines()).equals(
        ["RUN mtools gate passed", "RUN mtools gate started"]
    )
    That(_git(mtools, "cat-file", "-p", f"{last.ref}:record.json")).equals(records.render(passed))


def test_a_record_goes_into_the_repository_it_names_and_no_other(tmp_path: Path) -> None:
    """W4384: the repository is picked by the record's repo, so one repo's marks never mix."""
    mine = _repo(tmp_path, "mtools")
    theirs = _repo(tmp_path, "luthen")
    instance(writer.write(tmp_path, _ruling("mtools")), writer.Written)
    That(_git(mine, "rev-list", "--count", _REF).strip()).equals("1")
    That(_git(theirs, "for-each-ref", "refs/host").strip()).equals("")


def test_a_write_changes_only_objects_and_the_one_ref_never_a_tree_branch_or_the_index(
    tmp_path: Path,
) -> None:
    """W4384: refs, HEAD, the working tree and the index are identical but for the marks ref."""
    mtools = _repo(tmp_path, "mtools")
    refs, head = _refs(mtools), _git(mtools, "rev-parse", "HEAD")
    status = _git(mtools, "status", "--porcelain")
    tree_bytes = {k: v for k, v in _bytes_under(mtools).items() if not k.startswith(".git/")}
    index = (mtools / ".git" / "index").read_bytes()
    written = instance(writer.write(tmp_path, _ruling()), writer.Written)
    That(_refs(mtools)).equals(f"{refs}{written.ref} {written.commit}\n")
    That(_git(mtools, "rev-parse", "HEAD")).equals(head)
    That(_git(mtools, "status", "--porcelain")).equals(status)
    That({k: v for k, v in _bytes_under(mtools).items() if not k.startswith(".git/")}).equals(
        tree_bytes
    )
    That((mtools / ".git" / "index").read_bytes()).equals(index)


def test_a_peers_directory_is_byte_identical_after_a_write(tmp_path: Path) -> None:
    """W4384: a write touches the addressed repository only, so a peer beside it is untouched."""
    _repo(tmp_path, "mtools")
    peer = _repo(tmp_path, "peer")
    before = _bytes_under(peer)
    instance(writer.write(tmp_path, _ruling("mtools")), writer.Written)
    That(_bytes_under(peer)).equals(before)


def test_a_repo_that_is_not_a_repository_is_refused_and_left_empty(tmp_path: Path) -> None:
    """W4384: the writer never makes a repository, so a wrong name creates nothing."""
    empty = tmp_path / "mtools"
    empty.mkdir()
    refused = instance(writer.write(tmp_path, _ruling()), writer.NotWritten)
    Having(refused.why).contains("is not a git repository")
    That(sorted(empty.iterdir())).equals([])


def test_a_repo_that_does_not_exist_under_the_root_is_refused_and_nothing_is_made(
    tmp_path: Path,
) -> None:
    """W4384: a record addressed to a directory that is not there creates no directory."""
    refused = instance(writer.write(tmp_path, _ruling()), writer.NotWritten)
    Having(refused.why).contains("is not a git repository")
    That(sorted(tmp_path.iterdir())).equals([])


def test_a_repo_below_a_repositorys_top_is_refused_not_resolved_upward(tmp_path: Path) -> None:
    """W4384: a name inside another repository would write to the one above, so it is refused."""
    outer = _repo(tmp_path, "outer")
    inner = outer / "mtools"
    inner.mkdir()
    refused = instance(writer.write(outer, _ruling()), writer.NotWritten)
    Having(refused.why).contains("is not the top of its git repository")
    That(_git(outer, "for-each-ref", "refs/host").strip()).equals("")


def test_a_caller_environment_that_names_another_repository_does_not_redirect_the_write(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W4384: GIT_DIR and GIT_INDEX_FILE of a hook that runs this are scrubbed, not followed."""
    mtools = _repo(tmp_path, "mtools")
    other = _repo(tmp_path, "other")
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    monkeypatch.setenv("GIT_INDEX_FILE", str(other / ".git" / "index"))
    before = _refs(other)
    written = instance(writer.write(tmp_path, _ruling()), writer.Written)
    monkeypatch.delenv("GIT_DIR")
    monkeypatch.delenv("GIT_INDEX_FILE")
    That(_refs(other)).equals(before)
    That(_git(mtools, "rev-parse", written.ref).strip()).equals(written.commit)


def test_a_ref_that_moves_between_the_read_and_the_update_is_refused_not_overwritten(
    tmp_path: Path,
) -> None:
    """W4384: update-ref is a compare-and-swap on the tip read, so a racing writer is never lost."""
    mtools = _repo(tmp_path, "mtools")
    instance(writer.write(tmp_path, _ruling(text="one")), writer.Written)
    who = ("-c", "user.name=t", "-c", "user.email=t@invalid")
    racer = _git(mtools, *who, "commit-tree", "-m", "racer", f"{_REF}^{{tree}}").strip()

    def racing(argv: Sequence[str], input_text: str) -> Completed:
        if "update-ref" in argv:
            _git(mtools, "update-ref", _REF, racer)
        return capture(argv, input_text=input_text)

    refused = instance(writer.write(tmp_path, _ruling(text="two"), run=racing), writer.NotWritten)
    Having(refused.why).contains(_REF)
    That(_git(mtools, "rev-parse", _REF).strip()).equals(racer)


def test_a_record_that_will_not_commit_is_refused_naming_the_step(tmp_path: Path) -> None:
    """W4384: a failing git step answers a typed refusal with git's own line, never a crash."""
    mtools = _repo(tmp_path, "mtools")

    def failing(argv: Sequence[str], input_text: str) -> Completed:
        if "mktree" in argv:
            return Completed(list(argv), 128, "", "fatal: planted mktree failure\n")
        return capture(argv, input_text=input_text)

    refused = instance(writer.write(tmp_path, _ruling(), run=failing), writer.NotWritten)
    Having(refused.why).contains("mktree")
    Having(refused.why).contains("planted mktree failure")
    That(_git(mtools, "for-each-ref", "refs/host").strip()).equals("")


def test_a_tip_that_cannot_be_read_is_refused_not_taken_for_a_ref_that_does_not_exist(
    tmp_path: Path,
) -> None:
    """W4384: an error reading the tip is not an absent ref, or the history would be forked."""
    mtools = _repo(tmp_path, "mtools")
    instance(writer.write(tmp_path, _ruling(text="one")), writer.Written)
    before = _refs(mtools)

    def unreadable(argv: Sequence[str], input_text: str) -> Completed:
        if "--verify" in argv:
            return Completed(list(argv), 128, "", "fatal: planted rev-parse failure\n")
        return capture(argv, input_text=input_text)

    refused = instance(
        writer.write(tmp_path, _ruling(text="two"), run=unreadable), writer.NotWritten
    )
    Having(refused.why).contains("rev-parse")
    That(_refs(mtools)).equals(before)


def test_the_committer_is_the_marks_identity_not_the_repos_git_config(tmp_path: Path) -> None:
    """W4384: a commit names the marks writer, so no personal address is ever written into a ref."""
    mtools = _repo(tmp_path, "mtools")
    written = instance(writer.write(tmp_path, _ruling()), writer.Written)
    That(_git(mtools, "log", "-1", "--format=%an <%ae> %cn <%ce>", written.ref).strip()).equals(
        "mikemol-marks <marks@invalid> mikemol-marks <marks@invalid>"
    )
