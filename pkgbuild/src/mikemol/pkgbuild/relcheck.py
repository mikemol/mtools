# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Build every dist's sdist and wheel from a PINNED SHA in a clean tree, and check each (W1188).

    mikemol-wheel release-check ROOT SHA OUT

The publish preflight (W1151) needs a fact, not a belief: the artifacts that WOULD be uploaded,
built from exactly the commit that would be tagged, pass the metadata check.

⚑ NOTHING COMES FROM THE WORKING TREE. The sha is `git archive`d into a temp directory and every
dist is built there, so an uncommitted edit, an ignored file or a stale `build/` cannot make an
artifact look better (or worse) than the commit. Each dist is a top-level directory holding a
`pyproject.toml`, built through its own DECLARED PEP 517 backend (`build_sdist` then `build_wheel`),
with no network and nothing installed.

⚑ A DIST THAT FAILS TO BUILD IS A ROW, NOT A CRASH: its `ok` is false and its `build` field says
why, so one broken dist is reported beside the others instead of hiding them.

⚑ FOUR CHECKS, ALL REQUIRED FOR `ok`: the metadata check (`metacheck`, standard library), the
README rendering (`twinecheck`, W1189: `twine check --strict`), the shipped-file privacy judge
(`privacycheck`, W1199: no deny and no unaccepted withheld finding in any file the artifacts carry)
and the tests-carried check (`sdistcomplete`, W1230: every file the commit has under `tests/` is in
the sdist). The twine and privacy checks report `ok`, `failed` or `unavailable`, and `unavailable`
is a failure; the tests check reports `ok` or `failed`.

CONSUMED BY: `mikemol-wheel release-check` and the publish preflight (W1151).
"""

import contextlib
import importlib
import io
import json
import os
import shutil
import sys
import tarfile
import tempfile
import tomllib
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import cast

from mikemol.procrun import proc

from mikemol.pkgbuild import (
    installguide,
    metacheck,
    privacycheck,
    sdistcomplete,
    twinecheck,
    versionstamp,
)

DEFAULT_BACKEND = "setuptools.build_meta"
GUIDE = "INSTALL.md"
VERSION_FLAG = "--version"
ARGC = 3
BUILD_ERRORS = (OSError, ValueError, RuntimeError, ImportError, KeyError, TypeError, SystemExit)
Row = dict[str, object]
to_stderr = contextlib.redirect_stdout
run_twine = twinecheck.check
run_privacy = privacycheck.check
run_tests_carried = sdistcomplete.verdict
run_guide = installguide.findings
stamp_tree = versionstamp.stamp_tree
version_valid = versionstamp.valid


def checkout(root: Path, sha: str, dest: Path) -> None:
    """Write the tree of `sha` under `dest`, from git's own object, not the working tree.

    ⚑ GIT IS STARTED THROUGH `procrun` (W4062), WHICH DOES NOT RAISE FOR A NON-ZERO STATUS, so the
    refusal is spelled here: an OSError that names the sha and carries what git said, never an
    empty archive read as a tree.

    Raises:
        OSError: when git is not installed, or cannot archive `sha`.

    """
    git = shutil.which("git")
    if git is None:
        msg = "git is not installed"
        raise OSError(msg)
    done = proc.capture_bytes([git, "-C", str(root), "archive", "--format=tar", sha])
    if done.returncode != 0:
        said = done.stderr.decode("utf-8", errors="replace").strip()
        msg = f"git archive {sha} failed: {said}"
        raise OSError(msg)
    with tarfile.open(fileobj=io.BytesIO(done.stdout)) as archive:
        archive.extractall(dest, filter="data")


def dists_in(tree: Path) -> list[Path]:
    """Find the dists of a tree: the top-level directories that hold a `pyproject.toml`.

    Returns:
        their directories, in name order.

    """
    return sorted(p.parent for p in tree.glob("*/pyproject.toml"))


def backend_of(dist: Path) -> str:
    """Read the dist's declared PEP 517 backend.

    Returns:
        `build-system.build-backend`, or setuptools' when none is declared.

    """
    text = (dist / "pyproject.toml").read_text(encoding="utf-8")
    table = cast("dict[str, object]", tomllib.loads(text))
    system = table.get("build-system")
    declared = (
        cast("dict[str, object]", system).get("build-backend") if isinstance(system, dict) else None
    )
    return declared if isinstance(declared, str) else DEFAULT_BACKEND


def build_dist(dist: Path, out: Path) -> tuple[Path, Path]:
    """Build the sdist and then the wheel of one dist into `out`.

    Returns:
        the sdist's path and the wheel's path.

    """
    module = importlib.import_module(backend_of(dist))
    build_sdist = cast("Callable[[str], str]", module.build_sdist)
    build_wheel = cast("Callable[[str], str]", module.build_wheel)
    out.mkdir(parents=True, exist_ok=True)
    cwd = Path.cwd()
    try:
        os.chdir(dist)  # PEP 517 builds the project rooted at the CWD
        # ⚑ A BACKEND PRINTS ITS PROGRESS TO STANDARD OUTPUT, which is this command's machine
        # channel (one JSON line per dist): the noise goes to standard error, or the first real
        # run of this over 34 dists buried 34 result lines in 280 KB of `copying ...`.
        with to_stderr(sys.stderr):
            sdist = out / build_sdist(str(out))
            wheel = out / build_wheel(str(out))
    finally:
        os.chdir(cwd)
        shutil.rmtree(dist / "build", ignore_errors=True)
    return sdist, wheel


def row_of(dist: Path, out: Path, sha: str) -> Row:
    """Build one dist and check both artifacts.

    Returns:
        the dist's row: `dist`, `sha`, `ok`, `build` ("ok" or the reason), the `twine` and `privacy`
        states and the two metadata verdicts.

    """
    try:
        sdist, wheel = build_dist(dist, out / dist.name)
    except BUILD_ERRORS as exc:
        reason = f"{type(exc).__name__}: {exc}"
        return {
            "dist": dist.name,
            "sha": sha,
            "ok": False,
            "build": reason,
            "twine": "not run",
            "privacy": "not run",
            "artifacts": [],
        }
    verdicts = [metacheck.verdict(sdist), metacheck.verdict(wheel)]
    twine, detail = run_twine([sdist, wheel])
    privacy, scan = run_privacy([sdist, wheel])
    tests, lost = run_tests_carried(dist, sdist)
    passed = all(v["ok"] for v in verdicts) and twine == "ok" and privacy == "ok"
    row: Row = {
        "dist": dist.name,
        "sha": sha,
        "ok": passed and tests == "ok",
        "build": "ok",
        "twine": twine,
        "privacy": privacy,
        "tests": tests,
        "artifacts": verdicts,
    }
    if twine != "ok":
        row["twine_detail"] = detail
    if privacy != "ok":
        row["privacy_detail"] = scan
    if tests != "ok":
        row["tests_detail"] = lost
    return row


def guide_rows(tree: Path, sha: str) -> list[Row]:
    """Check the install guide of the tree, when the tree has one.

    ⚑ THE GUIDE IS A ROW BESIDE THE DISTS (W1236): a release cannot go out while INSTALL.md names
    a different set of dists, names or scripts than the tree it is built from. A tree with no
    INSTALL.md has no guide to be wrong, so it adds no row.

    Returns:
        one row named INSTALL.md with its findings, or none.

    """
    guide = tree / GUIDE
    if not guide.is_file():
        return []
    found = run_guide(guide.read_text(encoding="utf-8"), tree)
    return [{"dist": GUIDE, "sha": sha, "ok": not found, "build": "n/a", "guide": found}]


def unstamped_row(dist: Path, sha: str, version: str) -> Row:
    """Say why a dist could not take the release version.

    Returns:
        a failing row whose `build` names the missing static version line.

    """
    reason = f'no static `version = "..."` line under [project] to stamp {version} into'
    return {"dist": dist.name, "sha": sha, "ok": False, "build": reason, "artifacts": []}


def release_check(root: Path, sha: str, out: Path, version: str | None = None) -> list[Row]:
    """Build and check every dist of `sha`, and the install guide.

    ⚑ WITH `version`, THE ARCHIVE IS STAMPED BEFORE THE BUILD (W803): every dist is built as
    that release, from a tree that is a temporary copy, so the committed placeholders stay.

    Returns:
        one row per dist, in name order, then the install guide's row when there is a guide.

    """
    with tempfile.TemporaryDirectory() as scratch:
        tree = Path(scratch)
        checkout(root, sha, tree)
        dists = dists_in(tree)
        bad = set(stamp_tree(dists, version)) if version is not None else set()
        rows = [
            unstamped_row(d, sha, str(version)) if d.name in bad else row_of(d, out, sha)
            for d in dists
        ]
        return [*rows, *guide_rows(tree, sha)]


def run(args: Sequence[str]) -> int:
    """Run `release-check ROOT SHA OUT [--version V]`: one JSON line per dist, exit 1 if any fails.

    Returns:
        0 when every dist built and passed, else 1; 2 for the wrong arguments or a version that is
        not a plain release segment.

    """
    words = list(args)
    version = None
    if VERSION_FLAG in words:
        place = words.index(VERSION_FLAG)
        version = words[place + 1] if place + 1 < len(words) else ""
        del words[place : place + 2]
    if len(words) != ARGC or (version is not None and not version_valid(version)):
        sys.stderr.write("usage: mikemol-wheel release-check ROOT SHA OUT [--version 0.0.N]\n")
        return 2
    rows = release_check(Path(words[0]), words[1], Path(words[2]), version)
    sys.stdout.writelines(json.dumps(r, sort_keys=True) + "\n" for r in rows)
    return 0 if rows and all(r["ok"] for r in rows) else 1
