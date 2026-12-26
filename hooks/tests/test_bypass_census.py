# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `bypass_census`: the four ways a repo's tracked files step around the wrapper.

W4599. ⚑ THE CLEAN REPO IS THE POSITIVE CONTROL: a repo whose `tools/bazel` is the wrapper, with no
line that turns the admitter off or names the real client, counts zero, so each count below is the
planted bypass and nothing else. The files are strings the test hands the census; no checkout is
read.
"""

from __future__ import annotations

from mikemol.hooks import bypass_census
from mikemol.hooks.bazel_admit import WRAPPER, WRAPPER_PATH

_WRAPPER = WRAPPER_PATH.as_posix()
_OFF = f"{bypass_census.OPT_OUT_ENV}=0 bazel test //..."
_REAL = "BAZEL_REAL=/usr/bin/bazel"
_EXEMPT_ADMITTER = "hooks/src/mikemol/hooks/bazel_admit.py"
_TWO = 2
_THREE = 3


def _census(files: dict[str, str]) -> bypass_census.Census:
    return bypass_census.census(list(files), files.__getitem__)


def _clean() -> dict[str, str]:
    return {_WRAPPER: WRAPPER, "MODULE.bazel": "module(name = 'x')\n", "README.md": "hello\n"}


def test_a_clean_repo_counts_zero() -> None:
    """The positive control: the wrapper, a bazel root and harmless text count nothing."""
    found = _census(_clean())
    assert found.wrapper == bypass_census.Current()
    assert bypass_census.total(found) == 0


def test_a_wrapper_that_is_not_ours_is_stale_and_counts_one() -> None:
    """An old checkout's `tools/bazel` is a bypass of whatever the wrapper now does."""
    files = {**_clean(), _WRAPPER: "#!/bin/sh\nexec bazel\n"}
    found = _census(files)
    assert found.wrapper == bypass_census.Stale()
    assert bypass_census.total(found) == 1


def test_a_bazel_repo_with_no_wrapper_counts_one() -> None:
    """A repo that builds with bazel and ships no wrapper is outside the rule."""
    files = _clean()
    del files[_WRAPPER]
    found = _census(files)
    assert found.wrapper == bypass_census.Absent()
    assert bypass_census.total(found) == 1


def test_a_repo_with_no_bazel_root_has_nothing_to_wrap() -> None:
    """No MODULE.bazel and no WORKSPACE: no wrapper is not a bypass."""
    found = _census({"README.md": "hello\n"})
    assert found.wrapper == bypass_census.NotBazel()
    assert bypass_census.total(found) == 0


def test_a_workspace_file_is_a_bazel_root_too() -> None:
    """The older root file counts: a WORKSPACE repo with no wrapper is absent, not exempt."""
    found = _census({"WORKSPACE": "\n"})
    assert found.wrapper == bypass_census.Absent()


def test_a_line_that_turns_the_admitter_off_is_counted_per_line() -> None:
    """Each tracked line that sets the opt-out is one bypass."""
    files = {**_clean(), "ci.sh": f"{_OFF}\necho ok\n{_OFF}\n"}
    found = _census(files)
    assert found.admit_off == _TWO
    assert bypass_census.total(found) == _TWO


def test_a_line_naming_the_real_client_is_counted() -> None:
    """The real binary named by its variable or by a bazelisk download path is a bypass."""
    files = {
        **_clean(),
        "run.sh": f"{_REAL}\n",
        "dl.sh": "/home/u/.cache/bazelisk/downloads/bazel-8 test\n",
        "other.sh": "bazel-real build\n",
    }
    found = _census(files)
    assert found.real_binary == _THREE


def test_the_files_that_define_a_bypass_are_not_counted() -> None:
    """The admitter's own text and the queue's notes quote a bypass without being one."""
    files = {
        **_clean(),
        _EXEMPT_ADMITTER: f"{_OFF}\n{_REAL}\n",
        ".claude/notes.md": f"{_OFF}\n{_REAL}\n",
    }
    found = _census(files)
    assert found.admit_off == 0
    assert found.real_binary == 0


def test_a_stale_wrapper_and_planted_lines_add_up() -> None:
    """The total is one for the wrapper plus every counted line."""
    files = {**_clean(), _WRAPPER: "old\n", "a.sh": f"{_OFF}\n{_REAL}\n"}
    assert bypass_census.total(_census(files)) == _THREE


def test_spellings_the_textual_count_cannot_see_count_zero_as_known_holes() -> None:
    """KNOWN HOLES: another spelling of the same bypass passes the census, and is named here."""
    holes = {
        "environ.py": 'os.environ["BAZEL_ADMIT"] = "0"\n',
        "assign.sh": "BAZEL_ADMIT = 0\n",
        "prefix.sh": 'env "$OFF" bazel test //...\n',
        "variable.sh": '"$REAL" test //...\n',
    }
    found = _census({**_clean(), **holes})
    assert found.admit_off == 0
    assert found.real_binary == 0
    assert bypass_census.entries(list(holes), holes.__getitem__) == []


def test_each_bypass_is_one_entry_carrying_its_text_not_its_line_number() -> None:
    """A stale wrapper is one entry and each counted line is one, sorted, with no line number."""
    files = {**_clean(), _WRAPPER: "old\n", "a.sh": f"echo hi\n  {_OFF}\n{_REAL}\n"}
    listed = bypass_census.entries(list(files), files.__getitem__)
    assert listed == [
        f"a.sh: opt-out: {_OFF}",
        f"a.sh: real-client: {_REAL}",
        f"{_WRAPPER}: wrapper stale",
    ]


def test_a_repeated_line_is_a_repeated_entry() -> None:
    """A second copy of a bypass is a rise, so a repeated line is listed each time."""
    files = {**_clean(), "a.sh": f"{_OFF}\n{_OFF}\n"}
    assert bypass_census.entries(list(files), files.__getitem__) == [f"a.sh: opt-out: {_OFF}"] * 2


def test_the_baseline_reads_its_entries_and_skips_blanks_and_comments() -> None:
    """A baseline file's entries are its non-blank lines that do not start with a hash."""
    text = "# debt, W4600\n\nb: x\n  a: y  \n"
    assert bypass_census.baseline_entries(text) == ["a: y", "b: x"]


def test_a_repo_that_matches_its_baseline_holds() -> None:
    """The positive control for the judgement: equal multisets are Held."""
    assert bypass_census.judge(["a", "b", "b"], ["b", "a", "b"]) == bypass_census.Held()


def test_a_new_bypass_is_a_rise_and_a_missing_one_is_a_stale_entry() -> None:
    """Both directions move: a rise names the new entry, a paydown names the entry to delete."""
    assert bypass_census.judge(["a", "c"], ["a"]) == bypass_census.Moved(("c",), ())
    assert bypass_census.judge(["a"], ["a", "b"]) == bypass_census.Moved((), ("b",))


def test_a_second_copy_of_a_listed_bypass_is_new() -> None:
    """The comparison is by multiset: one listed copy does not excuse two."""
    assert bypass_census.judge(["a", "a"], ["a"]) == bypass_census.Moved(("a",), ())
