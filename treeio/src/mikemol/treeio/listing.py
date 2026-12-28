# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""List the paths matching a glob at a source, REFUSING a pattern that means two things.

Ported from paperkit's `tools/vfs.py`. For a working tree it selects as `glob` selects (W4806: a
`glob.translate` filter over a walk that does not follow links); for a revision it walks the git
tree and applies `fnmatch`. The two matchers disagree in BOTH directions and neither
listing contains the other:

    pattern                working tree        at a revision (fnmatch)
    d/**/*.ext             EXACT               MISSES every depth-0 member
    d/*.ext                depth 0 only        EVERY depth (a star crosses a slash)
    d/**                   EXACT               EXACT: the agreeing form

The defect was never that one branch is wrong. It was that ONE CALLER'S PATTERN IS EXACT AGAINST
ONE SOURCE AND LOSSY AGAINST THE OTHER, with nothing that could tell them apart: a silent six-module
drop reads as a smaller repo, not as a broken query. So the fix is not to pick a winner. Making the
branches agree would still leave `d/**/*.ext` dropping depth 0 on BOTH, which is agreement without
correctness. Instead the ambiguity is REFUSED, and the refusal names the depth-agnostic form that
means one thing.

The refusal is source-independent on purpose: it fires on the working tree too, where the pattern
happens to be exact. A check that only fired on the lossy branch would let the trap be armed by a
caller who only ever tested against disk, which is exactly how the six-module drop shipped.

Measured against a working tree, `glob` DOES let a `**/` match zero segments, so `d/**/*.ext` finds
depth 0 on disk while `fnmatch` cannot. The refusal is right; the explanatory clause in its message
saying a `**/` cannot match zero segments "in either matcher" is not, and is kept as paperkit wrote
it because it is another item's live text.
"""

import fnmatch
import glob
import os
import re
from collections.abc import Iterable
from pathlib import Path

import pygit2

from mikemol.treeio.read import relpath
from mikemol.treeio.sources import Rev, Source, WorkingTree

_WILDCARDS = frozenset("*?[")

LISTDIR_ORDER = "path-lexicographic, repo-relative, forward-slashed"
"""The order `listdir` returns, NAMED rather than discarded: a plain sorted list would pay for
the sort and then make what it bought unsayable, so no caller could state what it relies on."""


class AmbiguousPatternError(ValueError):
    """Raised by `listdir` for a pattern whose meaning depends on the source.

    THE REFUSAL NAMES ITS SUCCESSOR. A refusal that only says no re-creates the problem one layer
    up: the caller picks whichever spelling silences it. Paperkit named this `AmbiguousPattern`,
    which stays as an alias.
    """


AmbiguousPattern = AmbiguousPatternError


def _glued_double_star(segs: list[str]) -> str | None:
    """Find a segment that glues a double star to other characters.

    Returns:
        The refusal for the first such segment, or None when there is none.

    """
    for seg in segs:
        if "**" in seg and seg != "**":
            return (
                f"`{seg}` — `**` is only a segment wildcard when it is a WHOLE segment; "
                "glob reads it as a plain `*` here, fnmatch has no `**` at all"
            )
    return None


def _lossy_double_star(segs: list[str]) -> str | None:
    """Find a double star segment that is followed by more segments.

    Returns:
        The refusal naming the depth-agnostic successor, or None when the pattern has none.

    """
    if "**" in segs and segs[-1] != "**":
        successor = "/".join(segs[: segs.index("**") + 1])
        return (
            "`**/` cannot match ZERO segments in either matcher, so every depth-0 "
            "path is dropped — silently, because the drop looks like a smaller "
            f"corpus. Use the depth-agnostic `{successor}` (+ `--suffix`), which both "
            "matchers read identically."
        )
    return None


def _separator_crossing_star(pattern: str, segs: list[str]) -> str | None:
    """Find a bare star or question mark across several segments.

    A bare star is separator-RESPECTING under glob and separator-CROSSING under fnmatch. It is
    harmless only when the pattern cannot span a slash anyway, that is, when it is one segment.

    Returns:
        The refusal naming the depth-agnostic successor, or None when the pattern is safe.

    """
    if "**" not in segs and len(segs) > 1 and any("*" in s or "?" in s for s in segs):
        successor = "/".join(segs[:-1])
        return (
            "`*`/`?` crosses `/` under the Rev matcher (fnmatch) but not under "
            f"the working-tree matcher (glob), so `{pattern}` selects one depth on disk "
            f"and every depth at a revision. Use `{successor}/**` (+ `--suffix`)."
        )
    return None


def ambiguous_across_sources(pattern: str) -> str | None:
    """Give the reason `pattern` means different things at different sources, or None.

    This is a property of the PATTERN ALONE: no filesystem, no revision. That is what makes it
    checkable without a corpus, and what makes the refusal deterministic rather than a function of
    what happens to be on disk.

    Returns:
        The reason, naming the successor spelling, or None for a pattern both matchers agree on.

    """
    segs = pattern.split("/")
    return (
        _glued_double_star(segs)
        or _lossy_double_star(segs)
        or _separator_crossing_star(pattern, segs)
    )


def _walk(tree: pygit2.Tree, prefix: str, pattern: str, found: list[str]) -> None:
    """Collect every blob path under `tree` that `fnmatch` accepts, depth first."""
    for entry in tree:
        full = prefix + (entry.name or "")
        if isinstance(entry, pygit2.Tree):
            _walk(entry, full + "/", pattern, found)
        elif fnmatch.fnmatch(full, pattern):
            found.append(full)


def _list_rev(pattern: str, source: Rev) -> list[str]:
    """List the blob paths of a revision that `fnmatch` accepts.

    An empty listing from a BROKEN source would read as "the revision contains no matches", the
    same absent/broken collapse `read` exists to remove, so this RAISES instead of returning none.

    Returns:
        The matching paths, sorted.

    """
    tree, err = source.resolve()
    if tree is None:
        raise err or RuntimeError(f"cannot resolve {source.rev!r}")
    found: list[str] = []
    _walk(tree, "", pattern, found)
    return sorted(found)


def _literal_head(segs: list[str]) -> int:
    """Count the leading pattern segments that hold no wildcard.

    Returns:
        How many segments name one fixed directory, so the walk can start there.

    """
    count = 0
    for seg in segs:
        if _WILDCARDS.intersection(seg):
            break
        count += 1
    return count


def _selects(matcher: re.Pattern[str], path: str, *, is_dir: bool) -> bool:
    """Say whether the glob matcher selects an entry; a directory is also offered as `path/`.

    `glob.glob` spells a directory with a trailing slash when the pattern ends in `**` or in a
    slash, so a directory is tried both ways. `path` is `dir/` itself for the walk's start, which
    is tried as given.

    Returns:
        True when the entry is selected.

    """
    if matcher.fullmatch(path):
        return True
    return is_dir and bool(path) and not path.endswith("/") and bool(matcher.fullmatch(path + "/"))


def _head_link(segs: list[str], head: int, root: Path) -> list[str]:
    """Find the first link among the directories the pattern names before its first wildcard.

    Every prefix is looked at with `lstat`, so a link at the top, in the middle or at the end of
    the fixed head is found, and nothing under it is ever opened.

    Returns:
        The link's repo-relative spelling as the one item, or an empty list when there is none.

    """
    fixed = [seg for seg in segs[:head] if seg]
    for count in range(1, len(fixed) + 1):
        if root.joinpath(*fixed[:count]).is_symlink():
            return ["/".join(fixed[:count])]
    return []


def _list_tree(pattern: str, root: Path) -> list[str]:
    """List the entries under `root` that the glob `pattern` selects, WITHOUT following a link.

    ⚑ THE WORKING-TREE MATCHER, `glob.translate` OVER `os.walk(followlinks=False)`. It selects what
    `glob.glob` selects on a tree with no links: a star stays inside a segment, a double star
    spans any number of segments including none, and a leading dot is matched only by a pattern
    that spells it. It differs on exactly one thing, on purpose: a link, whether met on the walk
    or named in the pattern's fixed leading directories, is listed as the entry it is when the
    pattern selects it and never descended, because a listing that reads through a link reads
    whatever the link points at, inside the tree or not (the standing no-symlinks ruling).

    Returns:
        The matching repo-relative paths, forward-slashed, unsorted.

    """
    segs = pattern.split("/")
    head = _literal_head(segs)
    matcher = re.compile(glob.translate(pattern, recursive=True, include_hidden=False))
    links = _head_link(segs, head, root)
    if links:
        return [link for link in links if matcher.fullmatch(link)]
    if head == len(segs):
        exists = os.path.isdir if pattern.endswith("/") else os.path.lexists
        return [pattern.rstrip("/")] if exists(root / pattern) else []
    bounded = "**" not in segs
    reach = len(segs) - head
    walk_hidden = any(seg.startswith(".") for seg in segs)
    start = root.joinpath(*segs[:head])
    found: list[str] = []
    for top, dirs, files in os.walk(start, followlinks=False):
        rel_top = relpath(top, root)
        prefix = "" if rel_top == "." else rel_top + "/"
        if top == str(start) and _selects(matcher, prefix, is_dir=True):
            found.append(rel_top)
        found.extend(prefix + n for n in dirs if _selects(matcher, prefix + n, is_dir=True))
        found.extend(prefix + n for n in files if _selects(matcher, prefix + n, is_dir=False))
        depth = (0 if rel_top == "." else len(rel_top.split("/"))) - head
        if bounded and depth + 1 >= reach:
            dirs.clear()
        elif not walk_hidden:
            dirs[:] = [name for name in dirs if not name.startswith(".")]
    return found


def listdir(pattern: str, source: Source | None = None, strict: bool = True) -> list[str]:
    """List repo-relative paths matching a glob at `source`, in `LISTDIR_ORDER`.

    REFUSES (`AmbiguousPatternError`) a pattern that would mean different things at a WorkingTree
    and at a Rev. `strict=False` opts out for a caller who has ESTABLISHED it only ever reads one
    source: it is not a way to make the pattern portable. For a WorkingTree it selects as `glob`
    does but never reads through a link; it does not become a new file-discovery authority. Both
    sources are ordered by the SAME key, which is what makes a working-tree listing and a
    revision listing comparable at all.

    Returns:
        The matching paths, sorted.

    Raises:
        AmbiguousPatternError: when strict and the pattern is source-dependent.

    """
    chosen = WorkingTree() if source is None else source
    if strict:
        why = ambiguous_across_sources(pattern)
        if why is not None:
            msg = f"pattern {pattern!r} means different things at a WorkingTree and at a Rev: {why}"
            raise AmbiguousPatternError(msg)
    if isinstance(chosen, Rev):
        return _list_rev(pattern, chosen)
    return sorted(_list_tree(pattern, chosen.root))


def suffixed(paths: Iterable[str], suffix: str) -> list[str]:
    """Filter paths to those ending in `suffix`, or keep them all when it is falsy.

    This is not sugar for a better glob: NO GLOB EXPRESSES IT, which is a measured fact about the
    two matchers. `d/**/*.ext` drops every depth-0 module on a revision and `d/*.ext` selects
    every depth there but only depth 0 on disk. The pattern to pair this with is `d/**`, which is
    depth-agnostic on BOTH matchers.

    Returns:
        The kept paths, in their given order.

    """
    return [p for p in paths if p.endswith(suffix)] if suffix else list(paths)
