# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The marks wake: the witness a waiting card carries, built from what the reader sees."""

import re
from collections.abc import Sequence
from pathlib import Path

from mikemol.expect import Having, That, holds, instance
from mikemol.procrun.proc import Completed, capture

from mikemol.marks import records, wake, writer

_SHA = "63cf1ebcb695d6d8293d004740b1b292edd4c41d"
_FACT = 'input.git_ref["mtools@refs/host/marks"]'


def _git(where: Path, *args: str) -> str:
    done = capture(["git", "-C", str(where), *args])
    That(done.returncode).equals(0)
    return done.stdout.strip()


def _repo(root: Path, name: str = "mtools") -> Path:
    where = root / name
    where.mkdir()
    _git(where, "init", "-q", "-b", "main")
    return where


def _put(root: Path, text: str) -> str:
    record = records.Ruling(repo="mtools", card="github:W454", text=text)
    return instance(writer.write(root, record), writer.Written).commit


def _query(answer: wake.Query | wake.Unwatchable) -> str:
    return instance(answer, wake.Query).text


def test_the_key_is_the_repo_and_the_marks_ref_the_way_nemiks_observer_reads_it() -> None:
    """W4387: the observer splits at the first at-sign and reads the repo as a directory name."""
    key = wake.key_of("luthen-observability")
    That(key).equals("luthen-observability@refs/host/marks")
    repo, sep, rev = key.partition("@")
    That(sep).equals("@")
    That(rev).equals(writer.REF)
    holds(re.fullmatch(r"[\w.-]+", repo) is not None)
    holds(repo not in {".", ".."} and not rev.startswith("-"))


def test_a_query_holds_while_the_ref_exists_and_its_sha_differs_from_the_one_seen() -> None:
    """W4387: both expressions are stated, so a failed read that leaves sha empty cannot wake."""
    That(_query(wake.query_of("mtools", _SHA))).equals(f'{_FACT}.exists; {_FACT}.sha != "{_SHA}"')


def test_a_repo_with_no_marks_waits_for_the_first_one_with_an_empty_seen_sha(
    tmp_path: Path,
) -> None:
    """W4387: no ref reads sha empty at the observer, so exists alone fires on the first mark."""
    _repo(tmp_path)
    Having(_query(wake.watch(tmp_path, "mtools"))).contains('.sha != ""')


def test_the_seen_sha_is_the_newest_mark_and_is_what_git_rev_parse_names(tmp_path: Path) -> None:
    """W4387: the sha compared is the observer's own value, git's answer for the ref."""
    where = _repo(tmp_path)
    _put(tmp_path, "one")
    newest = _put(tmp_path, "two")
    That(_git(where, "rev-parse", "--verify", f"{writer.REF}^{{commit}}")).equals(newest)
    Having(_query(wake.watch(tmp_path, "mtools"))).contains(f'.sha != "{newest}"')


def test_a_mark_that_arrives_after_the_wait_began_is_not_the_seen_sha(tmp_path: Path) -> None:
    """W4387: the wait names the sha at its start, so a later mark makes the query hold."""
    _repo(tmp_path)
    seen = _put(tmp_path, "one")
    query = _query(wake.watch(tmp_path, "mtools"))
    arrived = _put(tmp_path, "two")
    Having(query).contains(f'.sha != "{seen}"')
    holds(arrived != seen and f'"{arrived}"' not in query)


def test_a_repository_the_reader_cannot_open_is_unwatchable_never_an_empty_seen_sha(
    tmp_path: Path,
) -> None:
    """W4387: an unreadable repo read as no marks would wake on a mark that was already there."""
    answer = instance(wake.watch(tmp_path, "mtools"), wake.Unwatchable)
    Having(answer.why).contains("is not a git repository")


def test_a_ref_that_lists_no_commit_is_unwatchable(tmp_path: Path) -> None:
    """W4387: an existing ref with nothing to compare is not read as having no marks."""
    _repo(tmp_path)
    _put(tmp_path, "one")

    def empty(argv: Sequence[str], input_text: str) -> Completed:
        if "log" in argv:
            return Completed(list(argv), 0, "", "")
        return capture(argv, input_text=input_text)

    answer = instance(wake.watch(tmp_path, "mtools", run=empty), wake.Unwatchable)
    Having(answer.why).contains("lists no commit")


def test_a_name_or_a_sha_that_could_end_the_rego_string_is_refused() -> None:
    """W4387: the query is built only from a directory name and a full commit id."""
    for repo in ('a"b', "../x", "", "a b"):
        Having(instance(wake.query_of(repo, ""), wake.Unwatchable).why).contains("directory name")
    for seen in ('x" ; input.now', "63cf1eb", _SHA.upper(), f"{_SHA} "):
        Having(instance(wake.query_of("mtools", seen), wake.Unwatchable).why).contains(
            "full commit id"
        )
