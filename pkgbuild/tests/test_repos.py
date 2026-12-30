# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses that the dist-to-repository layout is read, defaulted and refused as stated (W1220).

⚑ THE CONTROLS: no file is the current layout; a dist not named gets the default; two owners in one
file stay two places; a malformed table is refused with its reason and never read as the default.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from mikemol.expect import Having, That, instance

from mikemol.pkgbuild import repos

if TYPE_CHECKING:
    from pathlib import Path

_TWO_ORGS = """
[default]
owner = "mikemol"
repo = "mtools"

[dist.atomicwrite]
owner = "mikemol-tools"
repo = "atomicwrite"

[dist.fence]
owner = "other-org"
repo = "fence"
"""


def _layout(text: str) -> repos.Layout:
    parsed = repos.parse(text)
    return instance(parsed, repos.Layout, str(parsed))


def test_no_file_is_the_current_layout() -> None:
    """With no path every dist is in mikemol/mtools."""
    layout = repos.load(None)
    layout = instance(layout, repos.Layout)
    That(layout.place("anything").slug()).equals("mikemol/mtools")


def test_a_dist_is_found_by_name_and_an_unnamed_one_gets_the_default() -> None:
    """Two orgs in one file: each named dist has its own place, the rest the default."""
    layout = _layout(_TWO_ORGS)
    That(layout.place("atomicwrite")).equals(repos.Place("mikemol-tools", "atomicwrite"))
    That(layout.place("fence").slug()).equals("other-org/fence")
    That(layout.place("grade").slug()).equals("mikemol/mtools")


def test_the_distinct_places_are_listed_once_in_first_seen_order() -> None:
    """Four dists, three repositories: the repeated default is listed once."""
    layout = _layout(_TWO_ORGS)
    got = layout.places(["grade", "atomicwrite", "bibparse", "fence"])
    That([p.slug() for p in got]).equals(
        ["mikemol/mtools", "mikemol-tools/atomicwrite", "other-org/fence"]
    )


def test_a_file_without_a_default_table_keeps_the_current_default() -> None:
    """Only exceptions listed: the default is still mikemol/mtools."""
    layout = _layout('[dist.fence]\nowner = "o"\nrepo = "r"\n')
    That(layout.place("grade")).equals(repos.DEFAULT)


def test_a_malformed_file_is_refused_with_its_reason() -> None:
    """Not TOML, a table without a repo, and a non-table dist or default are each refused."""
    Having(str(repos.parse("[[["))).contains("not TOML")
    Having(str(repos.parse('[default]\nowner = "o"\n'))).contains(
        "needs a non-empty owner and repo"
    )
    Having(str(repos.parse('[dist.x]\nowner = ""\nrepo = "r"\n'))).contains("[dist.x]")
    Having(str(repos.parse("dist = 3\n"))).contains("[dist] is not a table")
    Having(str(repos.parse("default = 3\n"))).contains("[default] is not a table")


def test_an_unreadable_file_is_refused_not_defaulted(tmp_path: Path) -> None:
    """A path that does not exist is a reason, never the default layout."""
    got = repos.load(tmp_path / "absent.toml")
    got = instance(got, str)
    Having(got).contains("cannot read")


def test_a_file_is_read_from_disk(tmp_path: Path) -> None:
    """The text of a real file is parsed."""
    source = tmp_path / "repos.toml"
    source.write_text(_TWO_ORGS, encoding="utf-8")
    got = repos.load(source)
    got = instance(got, repos.Layout)
    That(got.place("fence").owner).equals("other-org")
