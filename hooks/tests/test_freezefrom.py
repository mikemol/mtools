# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""`--freeze-from DIR` is read only in its one form; another repository's directory is refused.

⚑ THE CONTROLS: a plain stack form is not a freeze-from form, a flag in any other place is not the
form, and the same-repository judgement fails closed when either common directory is unknown.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from mikemol.hooks import freezefrom, stacksnap

_FROM = ["/r", "--stack", "s.json", "--freeze-from", "/scratch/mtools-W9"]


def test_the_five_word_form_gives_the_directory_and_no_other_arrangement_does() -> None:
    """Only `REPO --stack FILE --freeze-from DIR` yields a directory."""
    assert freezefrom.parse(_FROM) == Path("/scratch/mtools-W9")
    assert freezefrom.parse(["/r", "--stack", "s.json"]) is None
    assert freezefrom.parse(["/r", "--stack", "s.json", "--freeze-from"]) is None
    assert freezefrom.parse(["/r", "--freeze-from", "d", "--stack", "s.json"]) is None
    assert freezefrom.parse(["/r", "--stack", "s.json", "--other", "d"]) is None


def test_both_stack_forms_are_stack_forms_and_a_commit_or_a_stray_flag_is_not() -> None:
    """The plain form and the freeze-from form are stacks; a message commit is not."""
    assert freezefrom.form_is_stack(["/r", "--stack", "s.json"])
    assert freezefrom.form_is_stack(_FROM)
    assert not freezefrom.form_is_stack(["/r", "-m", "subject"])
    assert not freezefrom.form_is_stack(["/r", "--stack", "s.json", "--freeze-from"])


def test_the_same_common_dir_is_admitted_and_another_or_an_unknown_one_is_refused(
    tmp_path: Path,
) -> None:
    """The scratch worktree shares the main repository's common dir; a stranger does not."""
    main = tmp_path / "repo" / ".git"
    given = tmp_path / "scratch"
    assert freezefrom.refusal(main, main, given) is None
    stranger = tmp_path / "other" / ".git"
    text = freezefrom.refusal(main, stranger, given)
    assert text is not None
    assert "another repository" in text
    assert str(given) in text
    assert "not a directory git can read" in str(freezefrom.refusal(None, main, given))
    assert "not a directory git can read" in str(freezefrom.refusal(main, None, given))


_AT = ["/r", "--stack", "s.json", "--freeze-ref", "review/x"]


def test_the_ref_form_is_a_stack_and_only_that_arrangement_gives_a_ref() -> None:
    """`REPO --stack FILE --freeze-ref REF`; the directory form gives no ref and the reverse."""
    assert freezefrom.parse_ref(_AT) == "review/x"
    assert freezefrom.form_is_stack(_AT)
    assert freezefrom.parse(_AT) is None
    assert freezefrom.parse_ref(_FROM) is None
    assert freezefrom.parse_ref(["/r", "--freeze-ref", "x", "--stack", "s.json"]) is None


@dataclass
class _Done:
    returncode: int
    stdout: str
    stderr: str = ""


def _resolving(args: Sequence[str], _env: Mapping[str, str], _cwd: Path) -> _Done:
    if args[-1] == "review/x^{commit}":
        return _Done(0, "abc123\n")
    return _Done(1, "")


def test_a_ref_is_pinned_to_its_commit_and_an_unknown_one_is_refused_and_never_dropped() -> None:
    """The record holds the commit, a stale one is cleared, and a lost ref still names itself."""
    root = Path("/r")
    env = {stacksnap.REF_ENV: "left over"}
    freezefrom.pin(env, root, ["/r", "--stack", "s.json"], _resolving)
    assert stacksnap.REF_ENV not in env
    freezefrom.pin(env, root, _AT, _resolving)
    assert env[stacksnap.REF_ENV] == "abc123"
    gone = [*_AT[:4], "review/gone"]
    freezefrom.pin(env, root, gone, _resolving)
    assert env[stacksnap.REF_ENV] == "review/gone"
    assert freezefrom.ref_refusal(root, _AT, _resolving) is None
    assert "review/gone" in str(freezefrom.ref_refusal(root, gone, _resolving))
