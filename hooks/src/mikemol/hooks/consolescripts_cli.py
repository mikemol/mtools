# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The command line of `consolescripts`: name the launchers a venv rule fails to list (W2713).

    mikemol-console-scripts --build BUILD --gate FILE... --pyproject FILE... [--extra NAME...]

Every input is a path the caller names, so a bazel test hands in its own data and nothing is
searched for. Exit 0 when the venv rule lists every required script, 1 with one `MISSING NAME` line
each when it does not, and 2 when the arguments or a file cannot be read: a check that could not
judge is never a pass.
"""

import sys
from collections.abc import Sequence
from pathlib import Path
from typing import TextIO

from mikemol.hooks import consolescripts

USAGE = (
    "usage: mikemol-console-scripts --build BUILD --gate FILE... --pyproject FILE... "
    "[--extra NAME...]\n"
)
FLAGS = ("--build", "--gate", "--pyproject", "--extra")
EXIT_MISSING = 1
EXIT_UNJUDGED = 2


class UsageError(Exception):
    """The arguments do not name one BUILD file, a gate script and a pyproject."""


def grouped(args: Sequence[str]) -> dict[str, list[str]]:
    """Group the values under the flag that precedes them.

    Returns:
        each flag's values in the order given.

    Raises:
        UsageError: a value before any flag, an unknown flag, or a required flag with no value.

    """
    groups: dict[str, list[str]] = {flag: [] for flag in FLAGS}
    current = ""
    for arg in args:
        if arg.startswith("--"):
            if arg not in groups:
                msg = f"unknown flag {arg}"
                raise UsageError(msg)
            current = arg
        elif not current:
            msg = f"{arg} comes before any flag"
            raise UsageError(msg)
        else:
            groups[current].append(arg)
    if len(groups["--build"]) != 1 or not groups["--gate"] or not groups["--pyproject"]:
        msg = "one --build, and at least one --gate and one --pyproject, are required"
        raise UsageError(msg)
    return groups


def _texts(paths: Sequence[str]) -> list[str]:
    """Read each named file as text.

    Returns:
        the texts, in the order given.

    """
    return [Path(path).read_text(encoding="utf-8") for path in paths]


def main(argv: Sequence[str] | None = None, out: TextIO | None = None) -> int:
    """Print each required console script the BUILD file's venv rule does not list.

    Returns:
        0 when none is missing, 1 when any is, 2 when the check could not judge.

    """
    sink = sys.stdout if out is None else out
    try:
        groups = grouped(list(sys.argv[1:] if argv is None else argv))
        known = consolescripts.declared(_texts(groups["--pyproject"]))
        wanted = consolescripts.tokens(_texts(groups["--gate"]))
        must = consolescripts.required(wanted, known, groups["--extra"])
        absent = consolescripts.missing(_texts(groups["--build"])[0], must)
    except UsageError as error:
        sys.stderr.write(f"mikemol-console-scripts: {error}\n{USAGE}")
        return EXIT_UNJUDGED
    except (OSError, ValueError, SyntaxError, consolescripts.NoVenvRuleError) as error:
        sys.stderr.write(f"mikemol-console-scripts: could not judge: {error}\n")
        return EXIT_UNJUDGED
    for name in absent:
        sink.write(f"MISSING {name}\n")
    sink.write(f"{len(must)} required, {len(absent)} missing\n")
    return EXIT_MISSING if absent else 0


if __name__ == "__main__":
    sys.exit(main())
