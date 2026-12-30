# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The `mikemol-marks` command: write one host mark read from standard input (W4400).

    mikemol-marks write --state <queue file>   < record.json

⚑ ONE FACT NAMES WHERE THE MARK GOES: the queue file, as the writer and the watchdog already take
it (host ruling 2026-12-24, github:W454). The record names the repository it is addressed to
(`repo`), and the repositories sit side by side under one directory, so the command reads the git
top of the queue file's own directory (`git rev-parse --show-toplevel`) and hands `write` the
directory that holds that top. No second path is configured and none is guessed: a queue file
outside any repository is `NotWritten`, and the writer itself still refuses a name that is no
repository's top. (The 2026-12-24 ruling spoke of one host repository; the 2026-12-25 ruling that
the mark lives in the ADDRESSED repository moved what `write` takes from a host top to the
directory of repositories, and this is that directory, read from the same queue path. Measured
2026-12-27: the host queue's git top is its own `.claude`, and that top's parent is the directory
the fleet's repositories sit in.)

⚑ THE ANSWER IS THE EXIT CODE AND ONE LINE: 0 and `Written <ref> <commit>` on standard output, or 1
and `NotWritten: <why>` on standard error, for a record that does not parse as well as for a git
step that failed, so a caller that only checks the status is never told a refused record was
written. Anything that is not the verb and its one flag is a usage error, 2, and writes nothing.

⚑ NOTHING IS READ FROM THE ENVIRONMENT BUT WHAT GIT NEEDS: the writer removes every `GIT_*` variable
before it starts git, so a hook that runs this cannot send the write to the repository it is in.

CONSUMED BY: the host's session, the guard readings a word takes (W4385) and the reader (W4386).
"""

import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO, cast

from mikemol.marks import writer
from mikemol.marks.records import Refused, parse

VERB = "write"
STATE_FLAG = "--state"
USAGE = f"usage: mikemol-marks {VERB} {STATE_FLAG} <queue file>   (the record as JSON on stdin)\n"
EXIT_WRITTEN = 0
EXIT_NOT_WRITTEN = 1
EXIT_USAGE = 2
_WITH_VALUE = f"{STATE_FLAG}="


@dataclass(frozen=True)
class Usage:
    """The arguments are not the verb with one `--state`.

    Attributes:
        why: what was wrong with them: no verb, another verb, no flag, no value or an extra word.

    """

    why: str


def _value_of(rest: Sequence[str]) -> Path | Usage:
    # What follows the verb: `--state PATH` or `--state=PATH`, and nothing after it.
    if not rest:
        return Usage(f"{STATE_FLAG} is missing")
    head, *tail = rest
    if head.startswith(_WITH_VALUE):
        value, extra = head.removeprefix(_WITH_VALUE), tail
    elif head == STATE_FLAG:
        if not tail:
            return Usage(f"{STATE_FLAG} has no value")
        value, extra = tail[0], tail[1:]
    else:
        return Usage(f"{head!r} is not {STATE_FLAG}")
    if not value:
        return Usage(f"the value of {STATE_FLAG} is empty")
    if extra:
        return Usage(f"extra argument {extra[0]!r}")
    return Path(value)


def state_of(args: Sequence[str]) -> Path | Usage:
    """Read the queue file path from the arguments.

    Returns:
        the path, or a `Usage` saying what was wrong when the arguments are not the verb with
        exactly one `--state` (either as `--state PATH` or `--state=PATH`) and nothing else.

    """
    if not args:
        return Usage(f"no verb given, the only verb is {VERB}")
    if args[0] != VERB:
        return Usage(f"{args[0]!r} is not a verb, the only verb is {VERB}")
    return _value_of(args[1:])


def root_of(state: Path, run: writer.Run) -> Path | writer.NotWritten:
    """Find the directory that holds the repository the queue file lives in.

    ⚑ THE GIT TOP OF THE FILE'S OWN DIRECTORY, not of the working directory: the command may run
    from anywhere, and the queue file is the one fact that names the host.

    Returns:
        the parent of that repository's top; `NotWritten` when the file's directory is in none.

    """
    folder = state.resolve().parent
    found = run(["git", "-C", str(folder), "rev-parse", "--show-toplevel"], "")
    if found.returncode != 0 or not found.stdout.strip():
        return writer.NotWritten(f"{folder} is not inside a git repository")
    return Path(found.stdout.strip()).parent


def run_command(state: Path, text: str, run: writer.Run, out: TextIO, err: TextIO) -> int:
    """Write the record `text` to the marks ref its `repo` names, under the queue file `state`.

    Returns:
        EXIT_WRITTEN with the ref and commit on `out`; EXIT_NOT_WRITTEN with the reason on `err`.

    """
    record = parse(text)
    if isinstance(record, Refused):
        err.write(f"NotWritten: the record is refused: {record.why}\n")
        return EXIT_NOT_WRITTEN
    root = root_of(state, run)
    if isinstance(root, writer.NotWritten):
        err.write(f"NotWritten: {root.why}\n")
        return EXIT_NOT_WRITTEN
    answer = writer.write(root, record, run)
    if isinstance(answer, writer.NotWritten):
        err.write(f"NotWritten: {answer.why}\n")
        return EXIT_NOT_WRITTEN
    out.write(f"Written {answer.ref} {answer.commit}\n")
    return EXIT_WRITTEN


def main(argv: Sequence[str]) -> int:
    """Run the command on `argv`, the arguments without the program name.

    ⚑ STANDARD INPUT IS NOT READ FOR A COMMAND THAT IS NOT UNDERSTOOD: a usage error says what was
    wrong and returns before the first read, so a caller that typed the wrong arguments is not left
    waiting on its own pipe.

    Returns:
        EXIT_USAGE for arguments that are not understood, else the exit code from `run_command`.

    """
    state = state_of(argv)
    if isinstance(state, Usage):
        sys.stderr.write(f"mikemol-marks: {state.why}\n{USAGE}")
        return EXIT_USAGE
    # `sys.stdin` is typed `TextIO | Any`; the cast is where that is stated, as in the otlp dist.
    text = cast("TextIO", sys.stdin).read()
    return run_command(state, text, writer.default_run, sys.stdout, sys.stderr)


def entry() -> int:
    """Run the command on the process's own arguments, the console script's entry.

    Returns:
        the exit code from `main`.

    """
    return main(sys.argv[1:])


if __name__ == "__main__":
    sys.exit(entry())
