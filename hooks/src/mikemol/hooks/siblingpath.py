# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Print the `src` roots of a dist's siblings in a tip tree, as a `PYTHONPATH` fragment (W4846).

The pre-commit runs each distribution's pytest with the distribution's LIVE venv, whose directory
dependencies are non-editable copies synced from live sources at the last sync. A stack that adds a
function to a sibling and calls it from the consumer in one gate therefore cannot pass: the
consumer's tests import the old copy. Stack B4 (W3360, W4277, W4805) was refused for exactly this,
before the suite started, with `cannot import name 'spawn_logged'`.

⚑ THE SIBLINGS COME FROM THE TREE BEING COMMITTED, NOT FROM THE VENV: `stacktypes.sibling_sources`
already answers which sibling `src` directories a dist's `[tool.uv.sources]` path entries name,
closed over their own entries, nearest first, and the type check at submit (W3984) uses it for the
same reason. This module is only its front for a shell: the roots, colon-joined, on stdout, so the
caller can put them AFTER the dist's own `src` and BEFORE the venv's site-packages on `PYTHONPATH`.
`mikemol` is a PEP 420 namespace split across those roots, which compose.

⚑ A SIBLING THAT CANNOT BE READ IS REFUSED BY NAME, NEVER LEFT OUT: a path that leaves the tree, a
sibling directory the tree lacks, a sibling with no `src` and a pyproject that cannot be read are
each printed to stderr, one line each, and the exit status is 7 (the exit table's UNREADABLE),
with nothing on stdout. A dist
that names no sibling prints an empty line and exits 0.

CONSUMED BY: `.githooks/pre-commit`, under an isolated commit, as
`PYTHONPATH=$root/hooks/src hooks/.venv/bin/python3 -m mikemol.hooks.siblingpath "$root" "$dist"`.
"""

import os
import sys
from collections.abc import Sequence
from pathlib import Path

from mikemol.hooks.stacktypes import sibling_sources

EXIT_OK = 0
EXIT_UNREADABLE = 7
EXIT_USAGE = 2
_ARGUMENTS = 2


def fragment(root: Path, dist: str) -> tuple[str, list[str]]:
    """Join the `src` roots of `dist`'s siblings in the tree at `root`.

    Returns:
        the roots joined with the path separator, nearest sibling first, and the problems that
        stop a sibling being read, each naming the dist and the sibling.

    """
    sources, problems = sibling_sources(root, dist)
    return os.pathsep.join(str(source) for source in sources), problems


def main(argv: Sequence[str]) -> int:
    """Print the fragment for `argv`'s tree root and dist, or the problems that stop it.

    Returns:
        EXIT_OK with the fragment on stdout, EXIT_UNREADABLE with the problems on stderr, or
        EXIT_USAGE when the arguments are not a root and a dist.

    """
    if len(argv) != _ARGUMENTS:
        sys.stderr.write("usage: siblingpath ROOT DIST\n")
        return EXIT_USAGE
    joined, problems = fragment(Path(argv[0]), argv[1])
    if problems:
        sys.stderr.write("".join(f"{problem}\n" for problem in problems))
        return EXIT_UNREADABLE
    sys.stdout.write(f"{joined}\n")
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
