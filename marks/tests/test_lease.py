# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The marks lease check: a submit against the newest slot word, naming the field that differs."""

from dataclasses import replace
from pathlib import Path

import pytest
from mikemol.expect import Having, That, instance
from mikemol.procrun.proc import capture

from mikemol.marks import lease, records, writer

_SHA = "63cf1ebcb695d6d8293d004740b1b292edd4c41d"
_OTHER = "777a9fc4677c1391bef4b34c452ad2f3996c8dbf"
_TREE = "a9cc431237348145c4970ef3469ab8d68b325445"
_BASE = "0123456789abcdef0123456789abcdef01234567"
_TWO = 2
_REF = writer.REF


def _git(where: Path, *args: str, text: str = "") -> str:
    done = capture(["git", "-C", str(where), *args], input_text=text)
    That(done.returncode).equals(0)
    return done.stdout.strip()


def _repo(root: Path) -> Path:
    where = root / "mtools"
    where.mkdir()
    _git(where, "init", "-q", "-b", "main")
    return where


def _word(base: str = _BASE) -> records.Word:
    return records.Word(
        repo="mtools",
        card="W2965",
        ref="refs/wip/w2965-r2",
        tree=_TREE,
        holder="mtools",
        base=base,
        entries=(records.Entry("W2965", _SHA),),
        runs=("pre_gate", "gate"),
        guards=tuple(records.Guard(name, "clear") for name in records.GUARDS),
    )


def _submit(word: records.Word) -> lease.Submit:
    return lease.Submit(word.holder, word.base, word.ref, word.tree, word.entries)


def _put(root: Path, record: records.Record) -> str:
    return instance(writer.write(root, record), writer.Written).commit


def _ruling(text: str = "one") -> records.Ruling:
    return records.Ruling(repo="mtools", card="github:W454", text=text)


def _plant(where: Path, blob_text: str) -> str:
    # A commit on the marks ref that the writer did not make: bytes no record parses from.
    blob = _git(where, "hash-object", "-w", "--stdin", text=blob_text)
    tree = _git(where, "mktree", text=f"100644 blob {blob}\t{writer.FILE}\n")
    who = ("-c", "user.name=t", "-c", "user.email=t@invalid")
    tip = _git(where, "rev-parse", "--verify", _REF)
    commit = _git(where, *who, "commit-tree", tree, "-p", tip, "-m", "planted")
    _git(where, "update-ref", _REF, commit)
    return commit


def test_a_submit_that_repeats_the_newest_word_is_leased_with_that_word(tmp_path: Path) -> None:
    """W4562: holder, base, ref, tree and entries all agree, so the word's commit is the lease."""
    _repo(tmp_path)
    word = _word()
    commit = _put(tmp_path, word)
    leased = instance(lease.check(tmp_path, "mtools", _submit(word)), lease.Leased)
    That(leased.commit).equals(commit)
    That(leased.word).equals(word)


_RIGHT = _submit(_word())
_ENTRY = records.Entry("W2965", _SHA)


@pytest.mark.parametrize(
    ("field", "submit"),
    [
        ("holder", replace(_RIGHT, holder="paperkit")),
        ("base", replace(_RIGHT, base=_OTHER)),
        ("ref", replace(_RIGHT, ref="refs/wip/w2965-r3")),
        ("tree", replace(_RIGHT, tree=_OTHER)),
        ("entries", replace(_RIGHT, entries=(records.Entry("W2965", _OTHER),))),
        ("entries", replace(_RIGHT, entries=(_ENTRY, records.Entry("W2966", _OTHER)))),
    ],
)
def test_a_submit_that_differs_in_one_field_is_refused_naming_that_field(
    tmp_path: Path, field: str, submit: lease.Submit
) -> None:
    """W4562: each of the five fields is compared, so a stack the word never named is refused."""
    _repo(tmp_path)
    _put(tmp_path, _word())
    refused = instance(lease.check(tmp_path, "mtools", submit), lease.Refused)
    That(refused.field).equals(field)
    Having(refused.why).contains(f"the word grants {field}")


def test_the_first_differing_field_is_the_one_named(tmp_path: Path) -> None:
    """W4562: holder is read before base, so a submit wrong in both says holder."""
    _repo(tmp_path)
    word = _word()
    _put(tmp_path, word)
    submit = replace(_submit(word), holder="paperkit", base=_OTHER)
    That(instance(lease.check(tmp_path, "mtools", submit), lease.Refused).field).equals("holder")


def test_the_newest_of_two_words_is_the_lease_not_the_older(tmp_path: Path) -> None:
    """W4562: an old word that matches does not lease a submit the newest word does not."""
    _repo(tmp_path)
    older, newer = _word(), _word(_OTHER)
    _put(tmp_path, older)
    commit = _put(tmp_path, newer)
    refused = instance(lease.check(tmp_path, "mtools", _submit(older)), lease.Refused)
    That(refused.field).equals("base")
    That(instance(lease.check(tmp_path, "mtools", _submit(newer)), lease.Leased).commit).equals(
        commit
    )


def test_a_review_or_ruling_newer_than_the_word_does_not_end_its_lease(tmp_path: Path) -> None:
    """W4562: only a word is read as the lease; other marks above it are passed over."""
    _repo(tmp_path)
    word = _word()
    commit = _put(tmp_path, word)
    _put(tmp_path, _ruling())
    leased = instance(lease.check(tmp_path, "mtools", _submit(word)), lease.Leased)
    That(leased.commit).equals(commit)


def test_an_unparsed_commit_newer_than_the_word_refuses_the_lease(tmp_path: Path) -> None:
    """W4562: a commit the reader could not parse may be a newer word, so it is not skipped."""
    where = _repo(tmp_path)
    word = _word()
    _put(tmp_path, word)
    planted = _plant(where, "this is not json")
    refused = instance(lease.check(tmp_path, "mtools", _submit(word)), lease.Refused)
    That(refused.field).equals("word")
    Having(refused.why).contains(planted)


def test_a_repo_with_no_marks_ref_has_no_lease(tmp_path: Path) -> None:
    """W4562: no ref means no word was granted, and that is a refusal, not a pass."""
    _repo(tmp_path)
    refused = instance(lease.check(tmp_path, "mtools", _submit(_word())), lease.Refused)
    That(refused.field).equals("word")
    Having(refused.why).contains("no word was granted")


def test_marks_that_cannot_be_read_are_a_refusal_naming_why(tmp_path: Path) -> None:
    """W4562: a directory that is no repository is not read as a repository with no word."""
    refused = instance(lease.check(tmp_path, "mtools", _submit(_word())), lease.Refused)
    That(refused.field).equals("word")
    Having(refused.why).contains("the marks cannot be read")


def test_a_ref_with_marks_but_no_word_is_a_refusal(tmp_path: Path) -> None:
    """W4562: rulings and reviews alone grant nothing."""
    _repo(tmp_path)
    _put(tmp_path, _ruling())
    refused = instance(lease.check(tmp_path, "mtools", _submit(_word())), lease.Refused)
    Having(refused.why).contains("no word at all")


def test_a_scan_that_was_cut_before_a_word_says_so_not_that_there_is_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W4562: more marks than the scan with no word among the newest is not 'no word at all'."""
    _repo(tmp_path)
    _put(tmp_path, _word())
    for number in range(_TWO + 1):
        _put(tmp_path, _ruling(str(number)))
    monkeypatch.setattr(lease, "SCAN", _TWO)
    refused = instance(lease.check(tmp_path, "mtools", _submit(_word())), lease.Refused)
    Having(refused.why).contains(f"no word among the newest {_TWO} marks")


def test_checking_a_lease_changes_no_ref(tmp_path: Path) -> None:
    """W4562: the check reads, so answering twice for one word is what the spent mark will end."""
    where = _repo(tmp_path)
    word = _word()
    _put(tmp_path, word)
    before = _git(where, "for-each-ref", "--format=%(refname) %(objectname)")
    first = lease.check(tmp_path, "mtools", _submit(word))
    second = lease.check(tmp_path, "mtools", _submit(word))
    That(second).equals(first)
    That(_git(where, "for-each-ref", "--format=%(refname) %(objectname)")).equals(before)
