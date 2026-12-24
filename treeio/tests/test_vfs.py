# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `vfs`: the old one-module surface re-exports the split modules' own objects."""

from __future__ import annotations

from typing import TYPE_CHECKING

from mikemol.expect import That, holds

from mikemol.treeio import census, listing, presence, read, result, sources, vfs, write

if TYPE_CHECKING:
    from pathlib import Path

_EXPORTED = [
    "AmbiguousPattern",
    "AmbiguousPatternError",
    "LISTDIR_ORDER",
    "Presence",
    "Result",
    "Rev",
    "WorkingTree",
    "ambiguous_across_sources",
    "census",
    "compare",
    "listdir",
    "read",
    "read_text",
    "suffixed",
    "write",
]


def test_every_exported_name_is_the_split_modules_own_object() -> None:
    """A repointed caller gets the very objects, not copies, so isinstance checks agree."""
    That(vfs.Presence).is_same(presence.Presence)
    That(vfs.Result).is_same(result.Result)
    That(vfs.Rev).is_same(sources.Rev)
    That(vfs.WorkingTree).is_same(sources.WorkingTree)
    That(vfs.read).is_same(read.read)
    That(vfs.read_text).is_same(read.read_text)
    That(vfs.write).is_same(write.write)
    That(vfs.listdir).is_same(listing.listdir)
    That(vfs.suffixed).is_same(listing.suffixed)
    That(vfs.ambiguous_across_sources).is_same(listing.ambiguous_across_sources)
    That(vfs.AmbiguousPattern).is_same(listing.AmbiguousPatternError)
    That(vfs.AmbiguousPatternError).is_same(listing.AmbiguousPatternError)
    That(vfs.LISTDIR_ORDER).is_same(listing.LISTDIR_ORDER)
    That(vfs.census).is_same(census.census)
    That(vfs.compare).is_same(census.compare)


def test_all_lists_exactly_the_exported_names_and_omits_dry_run() -> None:
    """The public surface is the list, and DRY_RUN is absent so it cannot be assigned here."""
    That(sorted(vfs.__all__)).equals(sorted(_EXPORTED))
    holds(not hasattr(vfs, "DRY_RUN"))


def test_the_old_call_shape_works_end_to_end(tmp_path: Path) -> None:
    """Write through the facade and read it back with the three-valued verdict."""
    tree = vfs.WorkingTree(tmp_path)
    vfs.write("a.txt", "café", tree)
    found = vfs.read("a.txt", tree)
    That(found.presence).is_same(vfs.Presence.PRESENT)
    That(found.text()).equals("café")
    That(vfs.read("gone.txt", tree).presence).is_same(vfs.Presence.ABSENT)
