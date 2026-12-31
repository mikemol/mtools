# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The marks reader: the records of one repo's own ref, closed on every way it cannot say."""

from collections.abc import Sequence
from pathlib import Path

from mikemol.expect import Having, That, instance
from mikemol.procrun.proc import Completed, capture

from mikemol.marks import reader, records, writer

_MORE = 3
_TWO = 2
_REF = writer.REF


def _git(where: Path, *args: str, text: str = "") -> str:
    done = capture(["git", "-C", str(where), *args], input_text=text)
    That(done.returncode).equals(0)
    return done.stdout.strip()


def _repo(root: Path, name: str = "mtools") -> Path:
    where = root / name
    where.mkdir()
    _git(where, "init", "-q", "-b", "main")
    return where


def _ruling(repo: str = "mtools", text: str = "one") -> records.Ruling:
    return records.Ruling(repo=repo, card="github:W454", text=text)


def _put(root: Path, record: records.Ruling) -> str:
    return instance(writer.write(root, record), writer.Written).commit


def _plant(where: Path, blob_text: str, name: str = writer.FILE) -> str:
    # A commit on the repo's marks ref that the writer did not make: any file name, any bytes.
    blob = _git(where, "hash-object", "-w", "--stdin", text=blob_text)
    tree = _git(where, "mktree", text=f"100644 blob {blob}\t{name}\n")
    who = ("-c", "user.name=t", "-c", "user.email=t@invalid")
    tip = capture(["git", "-C", str(where), "rev-parse", "--verify", "--quiet", _REF])
    parents = ["-p", tip.stdout.strip()] if tip.returncode == 0 else []
    commit = _git(where, *who, "commit-tree", tree, *parents, "-m", "planted")
    _git(where, "update-ref", _REF, commit)
    return commit


def _rewrite(where: Path) -> str:
    # Move the ref to a commit that has no history in common with what it named: a rewritten ref.
    who = ("-c", "user.name=t", "-c", "user.email=t@invalid")
    commit = _git(where, *who, "commit-tree", "-m", "rewritten", f"{_REF}^{{tree}}")
    _git(where, "update-ref", _REF, commit)
    return commit


def _refs(where: Path) -> str:
    return _git(where, "for-each-ref", "--format=%(refname) %(objectname)")


def _listed(root: Path, limit: int = _MORE) -> reader.Listed:
    return instance(reader.read(root, "mtools", limit), reader.Listed)


def test_the_newest_marks_come_first_each_with_its_record(tmp_path: Path) -> None:
    """W4386: the commits are listed newest first and each carries the record it states."""
    _repo(tmp_path)
    first = _put(tmp_path, _ruling(text="one"))
    second = _put(tmp_path, _ruling(text="two"))
    listed = _listed(tmp_path)
    That([item.commit for item in listed.marks]).equals([second, first])
    newest = instance(listed.marks[0], reader.Mark)
    That(newest.record).equals(_ruling(text="two"))


def test_a_window_that_holds_exactly_the_limit_is_listed_not_truncated(tmp_path: Path) -> None:
    """W4386: a cut is told only when something older was left out, so equal is complete."""
    _repo(tmp_path)
    first = _put(tmp_path, _ruling(text="one"))
    second = _put(tmp_path, _ruling(text="two"))
    listed = _listed(tmp_path, limit=_TWO)
    That([item.commit for item in listed.marks]).equals([second, first])


def test_more_marks_than_the_limit_is_truncated_to_the_newest_never_listed(tmp_path: Path) -> None:
    """W4386: a bound that cuts silently would let a word be skipped, so the cut is a type."""
    _repo(tmp_path)
    _put(tmp_path, _ruling(text="one"))
    second = _put(tmp_path, _ruling(text="two"))
    third = _put(tmp_path, _ruling(text="three"))
    cut = instance(reader.read(tmp_path, "mtools", _TWO), reader.Truncated)
    That([item.commit for item in cut.marks]).equals([third, second])


def test_a_commit_after_the_last_seen_is_the_only_one_listed(tmp_path: Path) -> None:
    """W4386: a watchdog that has seen a mark reads what arrived since, not the whole history."""
    _repo(tmp_path)
    seen = _put(tmp_path, _ruling(text="one"))
    second = _put(tmp_path, _ruling(text="two"))
    third = _put(tmp_path, _ruling(text="three"))
    listed = instance(reader.read(tmp_path, "mtools", _MORE, reader.After(seen)), reader.Listed)
    That([item.commit for item in listed.marks]).equals([second, third])


def test_nothing_after_the_tip_is_an_empty_list_because_the_ref_was_read(tmp_path: Path) -> None:
    """W4386: after the newest mark there is nothing new, an answer only a read ref can give."""
    _repo(tmp_path)
    tip = _put(tmp_path, _ruling())
    listed = instance(reader.read(tmp_path, "mtools", _MORE, reader.After(tip)), reader.Listed)
    That(listed.marks).equals(())


def test_a_window_longer_than_the_limit_is_truncated_keeping_the_oldest_arrivals(
    tmp_path: Path,
) -> None:
    """W4386: after a last-seen commit the cut keeps the oldest, so a cursor never skips one."""
    _repo(tmp_path)
    seen = _put(tmp_path, _ruling(text="one"))
    second = _put(tmp_path, _ruling(text="two"))
    third = _put(tmp_path, _ruling(text="three"))
    _put(tmp_path, _ruling(text="four"))
    cut = instance(reader.read(tmp_path, "mtools", _TWO, reader.After(seen)), reader.Truncated)
    That([item.commit for item in cut.marks]).equals([second, third])


def test_a_cursor_stepped_to_the_last_mark_read_drains_every_mark_exactly_once(
    tmp_path: Path,
) -> None:
    """W4386: a window of limit + 2 read twice by advancing the cursor yields each mark once."""
    _repo(tmp_path)
    seen = _put(tmp_path, _ruling(text="seen"))
    sent = [_put(tmp_path, _ruling(text=str(number))) for number in range(_TWO + 2)]
    got: list[str] = []
    cursor = seen
    while True:
        answer = reader.read(tmp_path, "mtools", _TWO, reader.After(cursor))
        if isinstance(answer, reader.Listed):
            got += [item.commit for item in answer.marks]
            break
        cut = instance(answer, reader.Truncated)
        got += [item.commit for item in cut.marks]
        cursor = cut.marks[-1].commit
    That(got).equals(sent)


def test_a_last_seen_that_is_no_ancestor_is_unreadable_never_nothing_new(tmp_path: Path) -> None:
    """W4386: a rewritten ref would read as quiet if the missing ancestor were an empty window."""
    where = _repo(tmp_path)
    seen = _put(tmp_path, _ruling())
    _rewrite(where)
    unreadable = instance(
        reader.read(tmp_path, "mtools", _MORE, reader.After(seen)), reader.Unreadable
    )
    Having(unreadable.why).contains("not an ancestor")
    Having(unreadable.why).contains("rewritten")


def test_a_ref_gone_since_a_mark_was_seen_is_unreadable_not_no_marks(tmp_path: Path) -> None:
    """W4386: a caller that saw a mark and finds no ref has seen it removed, not nothing arrive."""
    where = _repo(tmp_path)
    seen = _put(tmp_path, _ruling())
    _git(where, "update-ref", "-d", _REF)
    unreadable = instance(
        reader.read(tmp_path, "mtools", _MORE, reader.After(seen)), reader.Unreadable
    )
    Having(unreadable.why).contains("is gone since")


def test_a_last_seen_that_is_no_commit_id_is_refused_before_git_is_asked(tmp_path: Path) -> None:
    """W4386: the commit becomes part of a revision range, so only a full id is accepted."""
    _repo(tmp_path)
    _put(tmp_path, _ruling())
    for text in ("", "main", "--all", "abc", "HEAD~1"):
        answer = instance(
            reader.read(tmp_path, "mtools", _MORE, reader.After(text)), reader.Unreadable
        )
        Having(answer.why).contains("is not a full commit id")


def test_a_failing_ancestor_check_is_unreadable_naming_the_step(tmp_path: Path) -> None:
    """W4386: an error other than not-an-ancestor is a failure to read, never an empty window."""
    _repo(tmp_path)
    seen = _put(tmp_path, _ruling())

    def failing(argv: Sequence[str], input_text: str) -> Completed:
        if "merge-base" in argv:
            return Completed(list(argv), 128, "", "fatal: planted merge-base failure\n")
        return capture(argv, input_text=input_text)

    unreadable = instance(
        reader.read(tmp_path, "mtools", _MORE, reader.After(seen), run=failing), reader.Unreadable
    )
    Having(unreadable.why).contains("merge-base failed")


def test_a_record_for_another_repo_is_never_listed_as_this_repos(tmp_path: Path) -> None:
    """W4386: marks are read from the asked repo's own store only, so another's never mix in."""
    _repo(tmp_path)
    _repo(tmp_path, "luthen")
    mine = _put(tmp_path, _ruling("mtools"))
    _put(tmp_path, _ruling("luthen"))
    That([item.commit for item in _listed(tmp_path).marks]).equals([mine])


def test_a_commit_whose_record_names_another_repo_is_listed_unparsed_naming_both(
    tmp_path: Path,
) -> None:
    """W4386: a misaddressed record on this ref is not returned as a mark of this repo."""
    where = _repo(tmp_path)
    planted = _plant(where, records.render(_ruling("luthen")))
    item = instance(_listed(tmp_path).marks[0], reader.Unparsed)
    That(item.commit).equals(planted)
    Having(item.why).contains("addressed to luthen, not mtools")


def test_a_commit_that_is_not_a_record_is_listed_unparsed_never_dropped(tmp_path: Path) -> None:
    """W4386: text that does not parse, and a commit with no record file, stay in the list."""
    where = _repo(tmp_path)
    garbled = _plant(where, "this is not json")
    absent = _plant(where, "{}", name="other.json")
    listed = _listed(tmp_path)
    That([item.commit for item in listed.marks]).equals([absent, garbled])
    Having(instance(listed.marks[0], reader.Unparsed).why).contains("cat-file")
    Having(instance(listed.marks[1], reader.Unparsed).why).contains("JSON")


def test_a_repo_with_no_marks_ref_is_no_marks_not_an_empty_list(tmp_path: Path) -> None:
    """W4386: an absent ref answers NoMarks naming the ref, so it cannot be read as a read list."""
    _repo(tmp_path)
    That(reader.read(tmp_path, "mtools", _MORE)).equals(reader.NoMarks(_REF))


def test_a_ref_that_cannot_be_read_is_unreadable_not_no_marks(tmp_path: Path) -> None:
    """W4386: an error reading the tip is not an absent ref, or a failure would read as quiet."""
    _repo(tmp_path)
    _put(tmp_path, _ruling())

    def failing(argv: Sequence[str], input_text: str) -> Completed:
        if "--verify" in argv:
            return Completed(list(argv), 128, "", "fatal: planted rev-parse failure\n")
        return capture(argv, input_text=input_text)

    unreadable = instance(reader.read(tmp_path, "mtools", _MORE, run=failing), reader.Unreadable)
    Having(unreadable.why).contains("rev-parse")
    Having(unreadable.why).contains("planted rev-parse failure")


def test_a_log_that_fails_is_unreadable_naming_the_step(tmp_path: Path) -> None:
    """W4386: a failing walk of the ref answers Unreadable, never a shorter list."""
    _repo(tmp_path)
    _put(tmp_path, _ruling())

    def failing(argv: Sequence[str], input_text: str) -> Completed:
        if "log" in argv:
            return Completed(list(argv), 128, "", "fatal: planted log failure\n")
        return capture(argv, input_text=input_text)

    unreadable = instance(reader.read(tmp_path, "mtools", _MORE, run=failing), reader.Unreadable)
    Having(unreadable.why).contains("log failed")


def test_a_repo_that_is_not_a_repository_top_is_unreadable(tmp_path: Path) -> None:
    """W4386: a directory below a top, or no repository at all, is not read as having no marks."""
    outer = _repo(tmp_path, "outer")
    (outer / "mtools").mkdir()
    Having(instance(reader.read(outer, "mtools", _MORE), reader.Unreadable).why).contains(
        "is not the top of its git repository"
    )
    (tmp_path / "mtools").mkdir()
    Having(instance(reader.read(tmp_path, "mtools", _MORE), reader.Unreadable).why).contains(
        "is not a git repository"
    )


def test_a_name_that_is_no_repository_directory_is_refused_before_git_runs(
    tmp_path: Path,
) -> None:
    """W4386: the repo becomes a path under the root, so a path-like name is refused untried."""
    ran: list[str] = []

    def spy(argv: Sequence[str], input_text: str) -> Completed:
        ran.extend(argv)
        return capture(argv, input_text=input_text)

    for name in ("../x", "a/b", "", ".hidden"):
        answer = instance(reader.read(tmp_path, name, _MORE, run=spy), reader.Unreadable)
        Having(answer.why).contains("is not a repository directory name")
    That(ran).equals([])


def test_a_limit_below_one_is_refused_not_read_as_nothing(tmp_path: Path) -> None:
    """W4386: reading no commit would answer an empty list for a ref that has marks."""
    _repo(tmp_path)
    _put(tmp_path, _ruling())
    for limit in (0, -1):
        answer = instance(reader.read(tmp_path, "mtools", limit), reader.Unreadable)
        Having(answer.why).contains("reads no commit")


def test_reading_changes_no_ref(tmp_path: Path) -> None:
    """W4386: the reader moves nothing, so the refs are identical after any read."""
    where = _repo(tmp_path)
    _repo(tmp_path, "luthen")
    seen = _put(tmp_path, _ruling())
    before = _refs(where)
    _listed(tmp_path)
    reader.read(tmp_path, "luthen", _MORE)
    reader.read(tmp_path, "mtools", _MORE, reader.After(seen))
    That(_refs(where)).equals(before)
