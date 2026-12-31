# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Refuse a stack at submit when its tip executes a program outside the seams (W4895, W4661).

The one-seam finder (`oneseam`, W4819) answers which python files start a process outside the two
seams; the baseline (`.claude/one-seam-baseline.txt`, W4894) names those that do today. This runs
the finder over the snapshot of the stack's tip before a gate slot is taken: a file outside the
seams that is not baselined is a NEW site and the stack is refused naming it, and a baseline line
whose file has no site left is STALE and is refused too, so the baseline can only fall.

⚑ THE WHOLE TREE IS JUDGED, NOT THE TOUCHED DISTS. A site can enter by a file in a dist the stack
touches or by a top-level script, and a baseline line goes stale when its file is paid in any
entry, so the dists the lander names are ignored and every python file of the snapshot is read.
The walk is an AST parse of about two thousand files, seconds, and it needs no interpreter of the
tip: it is the finder this checkout's own `hooks` carries.

⚑ ONLY A REPOSITORY THAT CARRIES THE FINDER IS JUDGED (`FINDER_FILE`, the lesson of stackgraph's
`graph.json`): the lander runs in every repository of the fleet, and a repository with no
`oneseam.py` has no baseline and no seams of this naming, so it passes without either, and a
temporary repository of a test is not refused for lacking a file it never had.

⚑ IN THAT REPOSITORY A MISSING BASELINE IS NAMED, AND EVERY SITE THEN READS AS NEW: a stack that
deletes the file would otherwise hide the debt it records, and a check that cannot read its
input is not a pass.

⚑ WHAT IS READ: regular `.py` files outside `.git`, `.venv` and `node_modules`, decoded with
replacement (a file that is not text still parses or does not, and `oneseam.sites` answers no site
for what does not parse). A directory named like a python file is not read.

CONSUMED BY: `stackrun.run_stack` through `Seams.lint`, chained with the mutant lint, the type
check and the graph check by `stackmutants.chain`; `commit_kata` supplies `real_seam`.
"""

from collections.abc import Sequence
from pathlib import Path

from mikemol.hooks import oneseam
from mikemol.hooks.stackmutants import Lint

BASELINE_FILE = ".claude/one-seam-baseline.txt"
FINDER_FILE = "hooks/src/mikemol/hooks/oneseam.py"
_SKIPPED = frozenset({".git", ".venv", "node_modules"})
_MISSING = f"{BASELINE_FILE} is missing: every execution site outside the seams reads as new"


def python_sources(snapshot: Path) -> dict[str, str]:
    """Read every python file of a snapshot, keyed by its path from the snapshot root.

    Returns:
        path to text, for each regular `.py` file outside a skipped directory, in sorted order.

    """
    found: dict[str, str] = {}
    for path in sorted(snapshot.rglob("*.py")):
        relative = path.relative_to(snapshot)
        if _SKIPPED & set(relative.parts) or not path.is_file():
            continue
        found[relative.as_posix()] = path.read_text(encoding="utf-8", errors="replace")
    return found


def real_seam() -> Lint:
    """Build the lint that judges a snapshot's whole tree against its one-seam baseline.

    Returns:
        a lint that names the missing baseline, each new execution site and each stale line,
        and answers nothing for a snapshot that does not carry the finder.

    """

    def lint(snapshot: Path, _dists: Sequence[str]) -> list[str]:
        if not (snapshot / FINDER_FILE).is_file():
            return []
        baseline = snapshot / BASELINE_FILE
        present = baseline.is_file()
        text = baseline.read_text(encoding="utf-8") if present else ""
        missing = [] if present else [_MISSING]
        files = python_sources(snapshot)
        return [*missing, *oneseam.findings(files, oneseam.baseline_paths(text))]

    return lint
