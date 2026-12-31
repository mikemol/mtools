# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Find the python files that execute a program outside the two seams (W4819, W4661).

⚑ ONE SEAM PER LANE, NAMED: `hooks/src/mikemol/hooks/runproc.py` (hooks has no procrun edge, W4892)
and `procrun/src/mikemol/procrun/proc.py` (the fleet's seam). Every other file that can start a
process is a finding, so a new one cannot be added without the check saying so (host ruling
2026-12-28, W4661: the one-seam check is built here first, as a lander lint).

⚑ THE POPULATION IS EXECUTION, NOT ONE SPELLING, AND THE WALK IS AN AST WALK. `import subprocess`
is one form; `from subprocess import run`, `os.system`, `os.popen`, `os.exec*`, `os.spawn*` and
`os.posix_spawn*` are the same act with other names (luthen-observability's `execution_sites` is
the prior art, whose narrow form this is). A substring census saw only the spelling and, measured
there, found its own docstring; a docstring that names `subprocess` here is not a site.
`shutil.which` is not in this form (107 sites, a probe and not an execution): its own card
if wanted.

⚑ A BASELINE, NOT A WAIVER: the files that execute today and are not yet paid through the seam are
named in a committed baseline, one path per line. A file outside the seams that is not in it is a
NEW finding; a line naming a file with no site left is STALE and is refused too, so the baseline
can only fall (the file to delete the line from is named).

CONSUMED BY: `stackseam.real_seam`, the lander's cheap phase (W4895), which judges a stack's
tip tree against the baseline.
"""

import ast
from collections.abc import Collection, Iterable, Mapping

SEAMS = frozenset({"hooks/src/mikemol/hooks/runproc.py", "procrun/src/mikemol/procrun/proc.py"})
EXEC_MODULES = frozenset({"subprocess"})
OS_PREFIXES = ("system", "popen", "exec", "spawn", "posix_spawn")


def sites(source: str) -> list[str]:
    """Name every way the python `source` could execute a program.

    Returns:
        one label per site, in walk order: `import subprocess`, `from subprocess import ...` or
        `os.<name>`; empty when none, and empty when the source does not parse.

    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.extend(f"import {a.name}" for a in node.names if a.name in EXEC_MODULES)
        elif isinstance(node, ast.ImportFrom) and node.module in EXEC_MODULES:
            found.append(f"from {node.module} import ...")
        elif (
            isinstance(node, ast.Attribute)
            and isinstance(node.value, ast.Name)
            and node.value.id == "os"
            and node.attr.startswith(OS_PREFIXES)
        ):
            found.append(f"os.{node.attr}")
    return found


def offenders(files: Mapping[str, str]) -> dict[str, list[str]]:
    """Collect the sites of every file that is not a seam.

    Returns:
        path to its sites, only for the files with at least one site outside the seams.

    """
    found = {path: sites(text) for path, text in files.items() if path not in SEAMS}
    return {path: labels for path, labels in found.items() if labels}


def baseline_paths(text: str) -> frozenset[str]:
    """Read a baseline file: one path per line, blank lines and `#` comment lines free.

    Returns:
        the paths it names.

    """
    lines = (line.strip() for line in text.splitlines())
    return frozenset(line for line in lines if line and not line.startswith("#"))


def findings(files: Mapping[str, str], baseline: Collection[str]) -> list[str]:
    """Judge a tree's files against the baseline.

    Returns:
        one line per NEW offender (a file outside the seams with a site, not in the baseline) and
        one per STALE line (in the baseline, no site left or a seam), sorted; empty when clean.

    """
    found = offenders(files)
    new = [
        f"{path}: executes a program outside the seams ({', '.join(labels)}); "
        "go through runproc or procrun"
        for path, labels in sorted(found.items())
        if path not in baseline
    ]
    stale = [
        f"{path}: in the one-seam baseline but has no execution site left; delete the line"
        for path in sorted(set(baseline) - found.keys())
    ]
    return [*new, *stale]


def python_files(paths: Iterable[str]) -> list[str]:
    """Pick the python files out of a tree's paths.

    Returns:
        the paths ending in `.py`, in the order given.

    """
    return [path for path in paths if path.endswith(".py")]
