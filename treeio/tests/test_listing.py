# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `listing`: the two matchers, their disagreement, and the refusal that names it."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pygit2
import pytest
from mikemol.expect import Having, That, holds, needed, present

from mikemol.treeio.listing import (
    LISTDIR_ORDER,
    AmbiguousPattern,
    AmbiguousPatternError,
    ambiguous_across_sources,
    listdir,
    suffixed,
)
from mikemol.treeio.sources import Rev, WorkingTree

if TYPE_CHECKING:
    from pathlib import Path

_FILES = {
    "d/top.agda": b"x",
    "d/sub/mid.agda": b"x",
    "d/sub/deep/low.agda": b"x",
    "d/sub/other.txt": b"x",
}


def _tree(repo: pygit2.Repository, files: dict[str, bytes]) -> pygit2.Oid:
    """Build the tree object for a mapping of slash-separated paths to bytes.

    Returns:
        The id of the written tree.

    """
    builder = repo.TreeBuilder()
    nested: dict[str, dict[str, bytes]] = {}
    for rel, data in files.items():
        head, sep, rest = rel.partition("/")
        if sep:
            nested.setdefault(head, {})[rest] = data
        else:
            builder.insert(head, repo.create_blob(data), pygit2.enums.FileMode.BLOB)
    for name, sub in nested.items():
        builder.insert(name, _tree(repo, sub), pygit2.enums.FileMode.TREE)
    return builder.write()


def _corpus(root: Path) -> tuple[WorkingTree, Rev]:
    """Commit the corpus and also lay it out on disk, so both sources hold the same files.

    Returns:
        The working tree and the HEAD revision over the same directory.

    """
    repo = pygit2.init_repository(str(root), initial_head="main")
    who = pygit2.Signature("t", "t@t")
    repo.create_commit("HEAD", who, who, "t", _tree(repo, _FILES), [])
    for rel, data in _FILES.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(data)
    return WorkingTree(root), Rev("HEAD", root)


def _disk_files(tree: WorkingTree, pattern: str) -> list[str]:
    """List only the regular files a working-tree listing returned.

    Returns:
        The matching paths that are files, since git holds blobs only.

    """
    return [p for p in listdir(pattern, tree, strict=False) if (tree.root / p).is_file()]


def test_a_glued_double_star_is_ambiguous_and_named() -> None:
    """A double star fused into a segment is a plain star to glob and nothing to fnmatch."""
    reason = ambiguous_across_sources("d/x**/y")
    reason = present(reason)
    needed(reason.startswith("`x**` — `**` is only a segment wildcard when it is a WHOLE segment"))


def test_a_double_star_followed_by_more_is_ambiguous_and_names_the_successor() -> None:
    """The lossy form refuses and names the depth-agnostic spelling that means one thing."""
    reason = ambiguous_across_sources("d/**/*.agda")
    reason = present(reason)
    Having(reason).contains("Use the depth-agnostic `d/**` (+ `--suffix`)")
    Having(reason).contains("/**")


def test_a_star_across_segments_is_ambiguous_and_names_the_successor() -> None:
    """A bare star crosses a slash under fnmatch only, so a multi-segment pattern is refused."""
    reason = ambiguous_across_sources("d/*.agda")
    reason = present(reason)
    Having(reason).contains("selects one depth on disk and every depth at a revision")
    Having(reason).contains("Use `d/**` (+ `--suffix`)")
    Having(reason).contains("`d/*.agda`")


def test_patterns_both_matchers_agree_on_are_not_refused() -> None:
    """An exact path, a trailing double star, and a single-segment star all pass."""
    That(ambiguous_across_sources("d/top.agda")).is_same(None)
    That(ambiguous_across_sources("d/**")).is_same(None)
    That(ambiguous_across_sources("**")).is_same(None)
    That(ambiguous_across_sources("*.md")).is_same(None)
    That(ambiguous_across_sources("")).is_same(None)


def test_the_refusal_is_a_value_error_with_a_compatible_alias() -> None:
    """The renamed error is a ValueError and the old paperkit spelling is the same class."""
    needed(issubclass(AmbiguousPatternError, ValueError))
    That(AmbiguousPattern).is_same(AmbiguousPatternError)


def test_listdir_refuses_an_ambiguous_pattern_at_both_sources_naming_it(tmp_path: Path) -> None:
    """The refusal fires on the working tree too, where the pattern happens to be exact."""
    tree, head = _corpus(tmp_path)
    for source in (tree, head):
        with pytest.raises(AmbiguousPatternError) as caught:
            listdir("d/**/*.agda", source)
        message = str(caught.value)
        needed(
            message.startswith(
                "pattern 'd/**/*.agda' means different things at a WorkingTree and at a Rev: "
            )
        )
        Having(message).contains("Use the depth-agnostic `d/**`")


def test_listdir_accepts_the_agreeing_form_and_returns_sorted_paths(tmp_path: Path) -> None:
    """The depth-agnostic form is not refused, and a revision lists only blobs, sorted."""
    _, head = _corpus(tmp_path)
    That(listdir("d/**", head)).equals(
        ["d/sub/deep/low.agda", "d/sub/mid.agda", "d/sub/other.txt", "d/top.agda"]
    )


def test_a_working_tree_listing_includes_directories_and_is_sorted(tmp_path: Path) -> None:
    """The working-tree branch wraps glob, which also returns the directories it walked."""
    tree, _ = _corpus(tmp_path)
    got = listdir("d/**", tree)
    That(got).equals(sorted(got))
    Having(got).contains("d/sub")
    Having(got).contains("d/sub/deep/low.agda")


def test_every_accepted_pattern_selects_the_same_files_at_both_sources(tmp_path: Path) -> None:
    """The invariant is a relation between the branches, not a pinned listing."""
    tree, head = _corpus(tmp_path)
    for pattern in ("d/**", "d/sub/**", "**", "d/sub/other.txt", "d/top.agda"):
        That(ambiguous_across_sources(pattern)).is_same(None)
        That(_disk_files(tree, pattern)).equals(listdir(pattern, head))


def test_the_comparison_reports_a_real_divergence_for_a_refused_pattern(tmp_path: Path) -> None:
    """The positive control: where the branches disagree, the same comparison goes red."""
    tree, head = _corpus(tmp_path)
    disk = set(_disk_files(tree, "d/*.agda"))
    rev = set(listdir("d/*.agda", head, strict=False))
    That(sorted(disk ^ rev)).equals(["d/sub/deep/low.agda", "d/sub/mid.agda"])


def test_the_lossy_form_at_a_revision_drops_exactly_the_depth_zero_members(tmp_path: Path) -> None:
    """The six-module drop in miniature: a double star followed by a suffix misses depth 0."""
    tree, head = _corpus(tmp_path)
    lossy = set(listdir("d/**/*.agda", head, strict=False))
    full = set(suffixed(listdir("d/**", head), ".agda"))
    That(sorted(full - lossy)).equals(["d/top.agda"])
    Having(listdir("d/**/*.agda", tree, strict=False)).contains("d/top.agda")


def test_a_broken_revision_raises_instead_of_listing_nothing(tmp_path: Path) -> None:
    """An empty list from a bad revision would read as no matches, so it raises."""
    _corpus(tmp_path)
    with pytest.raises(ValueError, match="bad revision"):
        listdir("d/**", Rev("nosuchrev-zzz-9999", tmp_path))


def test_the_default_source_is_the_working_tree_at_the_current_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With no source the listing happens where the process is standing."""
    _corpus(tmp_path)
    monkeypatch.chdir(tmp_path)
    Having(listdir("d/**")).contains("d/top.agda")


def test_listdir_order_is_named() -> None:
    """The order is a constant a caller can cite instead of an incident of a sort call."""
    That(LISTDIR_ORDER).equals("path-lexicographic, repo-relative, forward-slashed")


_MATCHER_FILES = (
    "d/top.agda",
    "d/sub/mid.agda",
    "d/sub/deep/low.agda",
    "d/.hid.agda",
    "d/.hdir/inner.agda",
    "d/sub/.hid2.txt",
    "d/a1.txt",
    "d/b2.txt",
    "d/ab.txt",
)

# ⚑ EACH ANSWER BELOW IS WHAT `glob.glob(..., recursive=True)` RETURNED OVER THIS TREE when the
# matcher was written (W4806), so the working-tree branch moved off `glob.glob` without moving any
# answer on a tree with no links. A leading dot is matched only by a pattern that spells it, a
# double star spans zero or more segments, and the starting directory is listed when the pattern
# ends in a double star.
_MATCHER_ANSWERS: tuple[tuple[str, list[str]], ...] = (
    ("d/*", ["d/a1.txt", "d/ab.txt", "d/b2.txt", "d/sub", "d/top.agda"]),
    ("d/**/*.agda", ["d/sub/deep/low.agda", "d/sub/mid.agda", "d/top.agda"]),
    ("d/**/deep/*.agda", ["d/sub/deep/low.agda"]),
    ("d/?1.txt", ["d/a1.txt"]),
    ("d/[ab]?.txt", ["d/a1.txt", "d/ab.txt", "d/b2.txt"]),
    ("d/[!a]*.txt", ["d/b2.txt"]),
    ("d/.*", ["d/.hdir", "d/.hid.agda"]),
    ("d/.hdir/*", ["d/.hdir/inner.agda"]),
    ("d/**/.hid2.txt", ["d/sub/.hid2.txt"]),
    ("d/*/*.agda", ["d/sub/mid.agda"]),
    (
        "d/**",
        [
            "d",
            "d/a1.txt",
            "d/ab.txt",
            "d/b2.txt",
            "d/sub",
            "d/sub/deep",
            "d/sub/deep/low.agda",
            "d/sub/mid.agda",
            "d/top.agda",
        ],
    ),
    ("d/nope/**", []),
    ("d/top.agda", ["d/top.agda"]),
    ("d/missing.agda", []),
)


@pytest.mark.parametrize(("pattern", "want"), _MATCHER_ANSWERS)
def test_the_working_tree_matcher_answers_as_glob_did_on_a_tree_with_no_links(
    tmp_path: Path, pattern: str, want: list[str]
) -> None:
    """Each pinned pattern lists what glob listed: hidden files, double star, star, class."""
    for rel in _MATCHER_FILES:
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_bytes(b"x")
    That(listdir(pattern, WorkingTree(tmp_path), strict=False)).equals(want)


def test_a_link_is_listed_as_an_entry_and_never_descended(tmp_path: Path) -> None:
    """The one place the matcher differs from glob: it does not read through a link.

    ⚑ THE LINK IS MADE IN `tmp_path` ONLY TO PROVE THE REFUSAL (the standing no-symlinks ruling
    allows nothing else): `glob.glob` follows it and would list `d/ln/inside.agda`, which is a read
    of whatever the link points at. The link itself is still an entry.
    """
    (tmp_path / "d/real").mkdir(parents=True)
    (tmp_path / "d/real/inside.agda").write_bytes(b"x")
    (tmp_path / "d/ln").symlink_to(tmp_path / "d/real", target_is_directory=True)
    got = listdir("d/**", WorkingTree(tmp_path))
    Having(got).contains("d/ln")
    Having(got).contains("d/real/inside.agda")
    holds("d/ln/inside.agda" not in got)


def _linked_tree(root: Path) -> WorkingTree:
    """Lay out `d/real/inside.agda` with `d/ln` and `top` linking to the directories above it.

    Returns:
        The working tree over the directory.

    """
    (root / "d/real").mkdir(parents=True)
    (root / "d/real/inside.agda").write_bytes(b"x")
    (root / "d/ln").symlink_to(root / "d/real", target_is_directory=True)
    (root / "top").symlink_to(root / "d", target_is_directory=True)
    return WorkingTree(root)


def test_a_link_in_the_fixed_head_of_a_pattern_is_not_descended(tmp_path: Path) -> None:
    """A link named before the first wildcard is not opened, at the end or higher up the head.

    ⚑ THE LINKS ARE MADE IN `tmp_path` ONLY TO PROVE THE REFUSAL, as above. The walk starts at the
    pattern's fixed directory, so a link there would be scanned without this check.
    """
    tree = _linked_tree(tmp_path)
    for pattern in ("d/ln/**", "d/ln/*.agda", "top/real/*.agda", "top/*"):
        That(listdir(pattern, tree, strict=False)).equals([])


def test_a_link_in_a_fixed_path_is_not_resolved_and_the_link_itself_is_listed(
    tmp_path: Path,
) -> None:
    """A fixed path through a link lists nothing; a fixed path that is the link lists the link."""
    tree = _linked_tree(tmp_path)
    That(listdir("d/ln/inside.agda", tree)).equals([])
    That(listdir("top/real/inside.agda", tree)).equals([])
    That(listdir("d/ln", tree)).equals(["d/ln"])
    That(listdir("top", tree)).equals(["top"])


def test_suffixed_filters_by_ending_and_an_empty_suffix_keeps_everything() -> None:
    """A suffix keeps matching endings; an empty one is a no-op, and a miss reports none."""
    paths = ["a.agda", "b.txt", "c/d.agda"]
    That(suffixed(paths, ".agda")).equals(["a.agda", "c/d.agda"])
    That(suffixed(paths, "")).equals(paths)
    That(suffixed(iter(paths), "")).equals(paths)
    That(suffixed(paths, ".nosuchext")).equals([])
