# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""A stack is refused at submit when a build file names a source nowhere to be found (W1603)."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from mikemol.expect import That, holds, needed

from mikemol.hooks import commit_counts, stackbuildfiles, stacksnap
from mikemol.hooks.isolated import EnvRunner
from mikemol.hooks.stacksnap import Frozen

_MODE = "100644"
_BZL = "luthen/unit_tests.bzl"
_TEST = "luthen/checks/hook_exec_test.py"
_LISTED = 'unit_test(name = "hook_exec", srcs = ["checks/hook_exec_test.py"])\n'
_NOT_SOURCES = (
    'srcs = glob(["tests/*.py"]) + ["@other//pkg:x.py", "//pkg:y.py", ":z.py", "data.json"]\n'
)
_MISSING = (
    f"W1: {_BZL} names checks/hook_exec_test.py, which neither HEAD nor this entry's or an "
    "earlier entry's or a stack ahead's files carry"
)


def _frozen(path: str, blob: str) -> Frozen:
    return Frozen(path, _MODE, blob)


def _blobs(**texts: str) -> stackbuildfiles.ReadBlob:
    return texts.get


def _never(_path: str) -> bool:
    return False


def _in(*paths: str) -> stackbuildfiles.InHead:
    return lambda path: path in paths


def test_a_listed_source_that_nothing_carries_is_a_finding() -> None:
    """The luthen shape: the .bzl names a test, the file is in no entry and not in HEAD."""
    entries = [("W1", [_frozen(_BZL, "b1")])]
    That(stackbuildfiles.findings(entries, _blobs(b1=_LISTED), _never)).equals([_MISSING])


def test_the_source_in_the_same_entry_is_sound() -> None:
    """One commit carries the build file and the test it lists."""
    entries = [("W1", [_frozen(_BZL, "b1"), _frozen(_TEST, "b2")])]
    That(stackbuildfiles.findings(entries, _blobs(b1=_LISTED), _never)).equals([])


def test_the_source_in_an_earlier_entry_or_head_is_sound() -> None:
    """Landing order puts it first, or HEAD already has it."""
    later = [("W1", [_frozen(_TEST, "b2")]), ("W2", [_frozen(_BZL, "b1")])]
    That(stackbuildfiles.findings(later, _blobs(b1=_LISTED), _never)).equals([])
    only = [("W1", [_frozen(_BZL, "b1")])]
    That(stackbuildfiles.findings(only, _blobs(b1=_LISTED), _in(_TEST))).equals([])


def test_a_source_a_stack_queued_ahead_carries_is_sound_and_otherwise_a_finding() -> None:
    """W1746: what a stack queued ahead holds explains a name.

    This stack lands on a HEAD that includes the stack ahead; the same stack with nothing ahead is
    the control and is still refused.
    """
    entries = [("W1", [_frozen(_BZL, "b1")])]
    That(stackbuildfiles.findings(entries, _blobs(b1=_LISTED), _never, None, [_TEST])).equals([])
    That(stackbuildfiles.findings(entries, _blobs(b1=_LISTED), _never, None, [])).equals([_MISSING])
    That(stackbuildfiles.findings(entries, _blobs(b1=_LISTED), _never)).equals([_MISSING])


def test_a_source_carried_by_a_later_entry_is_still_a_finding() -> None:
    """Order matters: the build file's commit would be broken until entry 2 lands."""
    entries = [("W1", [_frozen(_BZL, "b1")]), ("W2", [_frozen(_TEST, "b2")])]
    That(len(stackbuildfiles.findings(entries, _blobs(b1=_LISTED), _never))).equals(1)


def test_a_path_from_the_repository_root_is_read_as_a_second_base() -> None:
    """A macro's paths are relative to its caller's package, so the root spelling counts too."""
    entries = [("W1", [_frozen(_BZL, "b1"), _frozen("checks/hook_exec_test.py", "b2")])]
    That(stackbuildfiles.findings(entries, _blobs(b1=_LISTED), _never)).equals([])


def test_a_path_from_a_directory_between_the_build_file_and_the_root_is_a_base() -> None:
    """A generated site names `tests/x.py` from its dist, two levels above the site's package."""
    site = "luthen/sites/src/pkg/mod/BUILD.bazel"
    entries = [("W1", [_frozen(site, "b1"), _frozen("luthen/tests/x_test.py", "b2")])]
    listed = _blobs(b1='tests = "tests/x_test.py"\n')
    That(stackbuildfiles.findings(entries, listed, _never)).equals([])
    elsewhere = [("W1", [_frozen(site, "b1"), _frozen("other/tests/x_test.py", "b2")])]
    That(len(stackbuildfiles.findings(elsewhere, listed, _never))).equals(1)


def test_globs_labels_and_non_python_names_are_never_findings() -> None:
    """Only a plain quoted .py path is a named source."""
    entries = [("W1", [_frozen("d/BUILD.bazel", "b1")])]
    That(stackbuildfiles.findings(entries, _blobs(b1=_NOT_SOURCES), _never)).equals([])


def test_only_build_files_and_bzl_files_are_read() -> None:
    """A Python file that happens to quote a path is not a build file."""
    entries = [("W1", [_frozen("d/src/pkg/mod.py", "b1")])]
    That(stackbuildfiles.findings(entries, _blobs(b1=_LISTED), _never)).equals([])
    needed(stackbuildfiles.is_build_file("d/BUILD"))
    needed(stackbuildfiles.is_build_file("d/BUILD.bazel"))
    needed(stackbuildfiles.is_build_file("d/x.bzl"))
    holds(not stackbuildfiles.is_build_file("d/BUILDER.py"))


def test_a_literal_path_inside_a_glob_is_optional_and_never_a_finding() -> None:
    """A glob with allow_empty names no missing source, as buildtel's conftest glob shows."""
    optional = 'srcs = [src] + glob(["tests/conftest.py"], allow_empty = True)\n'
    entries = [("W1", [_frozen("buildtel/BUILD.bazel", "b1")])]
    That(stackbuildfiles.findings(entries, _blobs(b1=optional), _never)).equals([])
    That(stackbuildfiles.named_sources(optional)).equals([])
    That(stackbuildfiles.named_sources(optional + 'x = "real.py"\n')).equals(["real.py"])


_DOCSTRING_EXAMPLE = (
    '"""A gate.\n\n    stages = {"census": ("scripts/census.py", ["--quiet"])}\n"""\n'
    'srcs = ["real.py"]\n'
)
_MEMBERSHIP_TEST = (
    'if "paperkit/gate.py" not in engine_files:\n    fail("no gate")\n'
    'if "other/gate.py" in engine_files:\n    pass\nsrcs = ["real.py"]\n'
)


def test_a_quoted_name_in_a_docstring_is_an_example_and_never_a_named_source() -> None:
    """A triple-quoted example is not a file the stack must carry, as gate.bzl's docstring shows."""
    That(stackbuildfiles.named_sources(_DOCSTRING_EXAMPLE)).equals(["real.py"])
    entries = [("W1", [_frozen("rules_py/gate.bzl", "b1")])]
    flagged = stackbuildfiles.findings(entries, _blobs(b1=_DOCSTRING_EXAMPLE), _never)
    That(len(flagged)).equals(1)
    holds("names real.py," in flagged[0])


def test_a_name_tested_with_in_is_a_file_of_another_repository_and_never_a_named_source() -> None:
    """A pinned engine's file list is checked with `in`: its names are not sources here."""
    That(stackbuildfiles.named_sources(_MEMBERSHIP_TEST)).equals(["real.py"])


def test_a_name_in_a_call_argument_is_still_a_named_source_beside_docstrings() -> None:
    """Narrowing keeps the refusal: a missing test source passed to a rule is still found."""
    call = 'py_test(name = "t", srcs = ["tests/test_x.py"])\n'
    That(stackbuildfiles.named_sources(_DOCSTRING_EXAMPLE + call)).equals(
        ["real.py", "tests/test_x.py"]
    )


def test_a_blob_that_cannot_be_read_is_skipped() -> None:
    """The gate says why; the check never refuses on what it cannot read."""
    entries = [("W1", [_frozen(_BZL, "gone")])]
    That(stackbuildfiles.findings(entries, _blobs(), _never)).equals([])


_ROOT_BUILD = "BUILD.bazel"
_BARE = 'scripts = ["mutate_runner.py"]\n'


def _names(*names: str) -> stackbuildfiles.HeadNames:
    return lambda: frozenset(names)


def test_a_bare_name_is_present_wherever_head_holds_a_file_of_that_name() -> None:
    """W1886: the root BUILD.bazel lists atoms' scripts by bare name, and they live elsewhere."""
    entries = [("W1", [_frozen(_ROOT_BUILD, "b1")])]
    blobs = _blobs(b1=_BARE)
    That(len(stackbuildfiles.findings(entries, blobs, _never))).equals(1)
    That(stackbuildfiles.findings(entries, blobs, _never, _names("mutate_runner.py"))).equals([])
    That(len(stackbuildfiles.findings(entries, blobs, _never, _names("other.py")))).equals(1)


def test_a_bare_name_is_present_wherever_the_stack_holds_a_file_of_that_name() -> None:
    """W1886: a file of that basename in any entry counts, in any directory."""
    carried = [_frozen(_ROOT_BUILD, "b1"), _frozen("check_mutants/mutate_runner.py", "b2")]
    entries = [("W1", carried)]
    That(stackbuildfiles.findings(entries, _blobs(b1=_BARE), _never)).equals([])


def test_a_name_with_a_directory_is_still_judged_as_a_path() -> None:
    """W1886: the basename rule is for bare names only, so luthen's finding stands."""
    entries = [("W1", [_frozen(_BZL, "b1")])]
    That(
        stackbuildfiles.findings(entries, _blobs(b1=_LISTED), _never, _names("hook_exec_test.py"))
    ).equals([_MISSING])


@dataclass
class _Done:
    returncode: int
    stdout: str
    stderr: str = ""


def _git_without_head(blobs: dict[str, str]) -> EnvRunner:
    # The one git a refusal asks: `cat-file blob` reads a frozen blob, and HEAD holds nothing.
    def run(args: Sequence[str], _env: Mapping[str, str], _root: Path) -> _Done:
        if args[:2] == ["cat-file", "blob"] and args[2] in blobs:
            return _Done(0, blobs[args[2]])
        return _Done(1, "")

    return run


def _submitted(ledger: Path, key: str, path: str, blob: str, *, live: bool) -> str:
    snap = ledger / f"stack-{key}.snap"
    stacksnap.dump(snap, [[_frozen(path, blob)]])
    if live:
        commit_counts.transition(ledger / "commit.counts", key, commit_counts.QUEUED)
    return str(snap)


def test_refusal_reads_the_files_a_live_stack_ahead_carries(tmp_path: Path) -> None:
    """W4271: the submit-time refusal asks what is ahead, so a queued stack's test explains a name.

    The control is the same snapshot with nothing live ahead: the finding stands. A refusal that
    never asked what was ahead would refuse every stack queued behind the one that adds the file.
    """
    stack = tmp_path / "stack.json"
    entry: dict[str, object] = {"waypoint": "W1", "subject": "s", "paths": [_BZL]}
    entries: list[dict[str, object]] = [entry]
    stack.write_text(json.dumps(entries), encoding="utf-8")
    run = _git_without_head({"b1": _LISTED})
    alone = tmp_path / "alone"
    alone.mkdir()
    mine = _submitted(alone, "2000", _BZL, "b1", live=True)
    That(stackbuildfiles.refusal(tmp_path, stack, mine, run)).equals(_MISSING)
    queued = tmp_path / "queued"
    queued.mkdir()
    _submitted(queued, "1000", _TEST, "b2", live=True)
    behind = _submitted(queued, "2000", _BZL, "b1", live=True)
    That(stackbuildfiles.refusal(tmp_path, stack, behind, run)).is_same(None)
