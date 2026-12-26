# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""`output_bases`: the host's bazel output bases, one per workspace path, read from their markers.

W4601, W3428. A bazel output base is named by the hash of its workspace path, so every gate tree,
presubmit tree, staged tree and scratch worktree is a base of its own, and a repo holds as many
bases as it has paths (the 2026-12-25 census: mtools seven, nemik four, 38 on the host, ten of them
with a workspace that no longer exists). The operator's rule is one base per repo (W3426); this is
how it is SEEN: the count per repo, and which bases are leftovers, as the source of the series
W3429 reads and of the dry run W3424's reclaim prints.

Each base holds a `DO_NOT_BUILD_HERE` marker whose text is the workspace path it was made for. This
stats each workspace path, FOLLOWING LINKS (a dangling link reads as `Gone`, which is right for a
workspace bazel cannot use), opens no file but the marker and removes nothing.

⚑ AN UNKNOWN IS NEVER READ AS AN ABSENCE (host review of W4601, W460's sensor class). The reclaim
deletes from `leftovers`, and a series that reads zero bases goes quiet, so each place the host can
fail to answer is its own variant: a workspace is `Present`, `Gone` (the stat says no such entry) or
`Unknown` (any other error: a permission, a stale mount, an I/O fault); a root that cannot be
listed is `Unreadable`, not an empty list; a base whose marker exists but cannot be read is an
`UnreadableBase`, counted, not skipped. Only a directory with no marker file at all is not a base.
The repo of a workspace is `Repo(name)` or `Unattributed(workspace)`, never a sentinel name.

⚑ THE REPO IS READ FROM THE PATH BY SHAPE, and a path that matches no shape is `Unattributed`
rather than guessed: a gate-fast cut tree under `/tmp` names no repo at all.
"""

import re
import stat
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

MARKER = "DO_NOT_BUILD_HERE"
"""The file bazel writes in an output base, holding the workspace path the base was made for."""

SHAPES = (
    re.compile(r"/github/\.(?P<repo>[a-z0-9-]+?)(?:-gate|-w\d+)-wt$"),
    re.compile(r"/github/(?P<repo>[a-z0-9-]+)$"),
    re.compile(r"/(?P<repo>[a-z0-9-]+)-staged$"),
    re.compile(r"/presubmit/(?P<repo>[a-z0-9-]+)/tree$"),
    re.compile(r"/gate(?:-fast)?/(?P<repo>[a-z0-9-]+)/(?:tree|cut)$"),
    re.compile(r"/(?P<repo>[a-z0-9]+)-scratch/(?P=repo)-[A-Za-z0-9-]+$"),
)
"""Where each kind of tree lives: a worktree, a checkout, a staged tree, a presubmit, a gate."""


@dataclass(frozen=True)
class Present:
    """The workspace path is a directory."""


@dataclass(frozen=True)
class Gone:
    """The stat says there is no such directory: the one verdict a reclaim may act on."""


@dataclass(frozen=True)
class Unknown:
    """The stat failed for another reason, so nothing is known about the workspace."""

    why: str


Presence = Present | Gone | Unknown


@dataclass(frozen=True)
class Base:
    """One output base: its directory name, its workspace path, and what is known of that path."""

    name: str
    workspace: str
    presence: Presence


@dataclass(frozen=True)
class UnreadableBase:
    """A directory whose marker exists but could not be read, so its workspace is not known."""

    name: str
    why: str


@dataclass(frozen=True)
class Bases:
    """The bases under a root that could be listed."""

    found: tuple[Base | UnreadableBase, ...]


@dataclass(frozen=True)
class Unreadable:
    """The root could not be listed, which is a fault and not zero bases."""

    why: str


Reading = Bases | Unreadable


@dataclass(frozen=True)
class Repo:
    """A repo named by the shape of a workspace path."""

    name: str


@dataclass(frozen=True)
class Unattributed:
    """A workspace path that matches no shape, kept whole so it can be looked at."""

    workspace: str


Owner = Repo | Unattributed


@dataclass(frozen=True)
class Marked:
    """A marker that read: the workspace path it names."""

    workspace: str


@dataclass(frozen=True)
class Unmarked:
    """No marker file: the directory is not a base (bazel's own install is one)."""


@dataclass(frozen=True)
class Unmarkable:
    """A marker that exists but did not read, or read empty."""

    why: str


Marker = Marked | Unmarked | Unmarkable


def marker_of(base: Path) -> Marker:
    """Read a base's marker.

    Returns:
        what the marker says: a workspace, no marker file at all, or a marker that failed.

    """
    try:
        text = (base / MARKER).read_text(encoding="utf-8").strip()
    except (FileNotFoundError, NotADirectoryError):
        return Unmarked()
    except OSError as caught:
        return Unmarkable(caught.strerror or type(caught).__name__)
    return Marked(text) if text else Unmarkable("the marker is empty")


def presence_of(workspace: str) -> Presence:
    """Stat a workspace path.

    Returns:
        `Gone` only for no such entry (or an entry that is not a directory); any other failure is
        `Unknown`.

    """
    try:
        mode = Path(workspace).stat().st_mode
    except (FileNotFoundError, NotADirectoryError):
        return Gone()
    except OSError as caught:
        return Unknown(caught.strerror or type(caught).__name__)
    return Present() if stat.S_ISDIR(mode) else Gone()


def read(root: Path) -> Reading:
    """List the bases under one output user root, in name order.

    Returns:
        the bases, each a `Base` or an `UnreadableBase`, or `Unreadable` when the root cannot be
        listed.

    """
    try:
        names = sorted(root.iterdir())
    except OSError as caught:
        return Unreadable(caught.strerror or type(caught).__name__)
    found: list[Base | UnreadableBase] = []
    for path in names:
        marker = marker_of(path)
        if isinstance(marker, Marked):
            found.append(Base(path.name, marker.workspace, presence_of(marker.workspace)))
        elif isinstance(marker, Unmarkable):
            found.append(UnreadableBase(path.name, marker.why))
    return Bases(tuple(found))


def owner_of(workspace: str) -> Owner:
    """Name the repo a workspace path belongs to, by the shape of the path.

    Returns:
        the repo, or the workspace itself as `Unattributed` when no shape matches.

    """
    for shape in SHAPES:
        matched = shape.search(workspace)
        if matched is not None:
            return Repo(matched.group("repo"))
    return Unattributed(workspace)


def bases_of(reading: Bases) -> list[Base]:
    """Pick the bases whose marker read.

    Returns:
        those bases, in the order given.

    """
    return [item for item in reading.found if isinstance(item, Base)]


def unreadable_of(reading: Bases) -> list[UnreadableBase]:
    """Pick the bases whose marker did not read: counted by the series, never dropped.

    Returns:
        those bases, in the order given.

    """
    return [item for item in reading.found if isinstance(item, UnreadableBase)]


def per_repo(reading: Bases) -> Counter[Owner]:
    """Count the readable bases of each owner, the series W3429 alerts on above one.

    Returns:
        the owner to base count, `Unattributed` paths included.

    """
    return Counter(owner_of(base.workspace) for base in bases_of(reading))


def leftovers(reading: Bases) -> list[Base]:
    """Pick the bases whose workspace is known to be gone: the reclaim's candidates.

    Returns:
        those bases, in the order given; an `Unknown` workspace is never among them.

    """
    return [base for base in bases_of(reading) if isinstance(base.presence, Gone)]
