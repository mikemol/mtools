# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Name the installed files of a directory dependency that differ from their source (W4903).

⚑ A DIRECTORY DEPENDENCY AT AN UNCHANGED VERSION CAN GO STALE WITHOUT A WORD. Measured 2026-12-27:
`uv sync --frozen --offline --inexact --no-install-project` repointed mikemol-procrun and
mikemol-expect to the live paths and kept uv's cached wheel for the unchanged version 0.1.0, so the
installed procrun lacked `spawn_detached` and a module importing it would not load. The version
never moved, so nothing in the lock or the sync said the install differed from its source.

⚑ THE COMPARE IS OF FILES, NOT OF VERSIONS. A directory dependency's package files live under its
`src` directory and install to the same relative paths in site-packages, so each source file is
hashed against the installed one at that path. A file that is missing from the install differs; an
installed file with no source counterpart does not (a wheel may add metadata of its own). A package
whose source is not a directory (a registry wheel, the editable project) is not compared: its
version is its identity. The lock is read as text and a directory is named by normalising the lock's
relative path, never by resolving it, so no link is followed.

⚑ A COMPARE OVER NO FILES IS NOT A CLEAN ONE. A directory dependency that has no directory, no `src`
under it (a flat layout, a directory moved or deleted, a lock path that no longer resolves) or a
`src` with no source file gives the compare nothing to read, and "installed unchanged" over nothing
read is the empty answer posing as the good one. Such a package is a third outcome, `NotJudged`,
named with its reason, beside `Drift`; it is never folded into "no drift".

CONSUMED BY: nothing yet; the sync verb of W4904 reads it.
"""

import hashlib
import os
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, cast

from mikemol.hooks.payload import as_record, text_of

if TYPE_CHECKING:
    from collections.abc import Sequence

SOURCE_DIR = "src"
"""Where a dependency's package files sit under its directory."""

NO_DIRECTORY = "the dependency's directory is not there"
NO_SOURCE_DIR = "there is no src directory under the dependency"
NO_SOURCE_FILE = "the src directory under the dependency holds no source file"

_SKIPPED_PARTS = frozenset({"__pycache__"})
_BUILD_SUFFIX = ".egg-info"


class NotJudgedError(Exception):
    """A directory dependency whose source could not be read, with the reason as its message."""


@dataclass(frozen=True, slots=True)
class Drift:
    """One package whose installed files differ from its source, with the differing paths."""

    package: str
    files: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class NotJudged:
    """One package whose source held nothing to compare, with why."""

    package: str
    why: str


def directory_packages(lock_text: str, base: Path) -> dict[str, Path]:
    """Read the packages of a uv lock whose source is a directory.

    Returns:
        each such package's name and its directory, the lock's relative path joined to `base` and
        normalised without touching the filesystem.

    """
    record = as_record(cast("object", tomllib.loads(lock_text)))
    listed = record.get("package")
    entries = cast("Sequence[object]", listed) if isinstance(listed, list) else ()
    found: dict[str, Path] = {}
    for entry in entries:
        package = as_record(entry)
        where = as_record(package.get("source")).get("directory")
        if isinstance(where, str):
            found[text_of(package.get("name"))] = Path(os.path.normpath(base / where))
    return found


def _is_build_output(relative: Path) -> bool:
    return bool(_SKIPPED_PARTS & set(relative.parts)) or any(
        part.endswith(_BUILD_SUFFIX) for part in relative.parts
    )


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _sources(directory: Path) -> tuple[Path, ...]:
    """List the source files under a dependency's `src`, bytecode and `.egg-info` left out.

    Returns:
        the files, sorted.

    Raises:
        NotJudgedError: the directory, its `src` or the source files are not there; the message is
            one of the `NO_` reasons.

    """
    root = directory / SOURCE_DIR
    if not directory.is_dir():
        raise NotJudgedError(NO_DIRECTORY)
    if not root.is_dir():
        raise NotJudgedError(NO_SOURCE_DIR)
    found = tuple(
        source
        for source in sorted(root.rglob("*"))
        if source.is_file() and not _is_build_output(source.relative_to(root))
    )
    if not found:
        raise NotJudgedError(NO_SOURCE_FILE)
    return found


def differing(directory: Path, site: Path) -> tuple[str, ...]:
    """Name the files under a dependency's source that are missing or different in site-packages.

    A dependency with no source file to compare raises `NotJudgedError` out of `_sources`, so an
    empty answer here always means every source file was read and installed unchanged.

    Returns:
        the differing paths relative to the source root, sorted; empty when every source file is
        installed unchanged. Bytecode and `.egg-info` build output are not compared.

    """
    root = directory / SOURCE_DIR
    named: list[str] = []
    for source in _sources(directory):
        relative = source.relative_to(root)
        installed = site / relative
        if not installed.is_file() or _digest(installed) != _digest(source):
            named.append(relative.as_posix())
    return tuple(named)


def drift(lock: Path, site: Path) -> tuple[Drift | NotJudged, ...]:
    """Compare every directory dependency of a lock with its install.

    Returns:
        one `Drift` per package that differs and one `NotJudged` per package with nothing to
        compare, by package name; empty only when every package was compared and none differs.

    """
    packages = directory_packages(lock.read_text(encoding="utf-8"), lock.parent)
    verdicts: list[Drift | NotJudged] = []
    for name, directory in sorted(packages.items()):
        try:
            files = differing(directory, site)
        except NotJudgedError as error:
            verdicts.append(NotJudged(name, str(error)))
        else:
            if files:
                verdicts.append(Drift(name, files))
    return tuple(verdicts)
