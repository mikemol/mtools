# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""`bypass_census`: how many ways one repo's tracked files step around the bazel wrapper.

W4599, W3428. The wrapper `tools/bazel` (`bazel_admit.WRAPPER`) is where a repo's bazel runs are
admitted, and where the one output base per repo (W3426) will be set, so a run that does not go
through it is a run the rule does not reach. This counts the four ways a repo's own tracked files
do that, as numbers that may only fall:

  * a `tools/bazel` that is not the wrapper this module writes (STALE: an old checkout's wrapper);
  * a repo that builds with bazel (a `MODULE.bazel` or `WORKSPACE`) and has no `tools/bazel`;
  * a line that sets the admitter's old opt-out variable (`BAZEL_ADMIT=0`); the admitter has no
    opt-out any more (W4602), so such a line is a belief that a bypass exists, and a repo that
    keeps one has not read what the admitter does;
  * a line that names the real bazel binary (`BAZEL_REAL=` or a bazelisk download path), which
    reaches the client without the wrapper.

⚑ WHAT THIS CANNOT SEE: a process that runs bazel from a shell, and a base made by a tree whose
files are not tracked. Those are the host's live bases, read by `output_bases` (W4601). This is the
tracked half only, so a tracked bypass cannot be added without a count rising.

⚑ THE COUNTS ARE TEXTUAL, SO THE RATCHET STOPS A KNOWN SPELLING COMING BACK AND NOTHING MORE (host
review of W4599). These spellings of the same bypass count ZERO today, each planted in
`test_bypass_census` as a KNOWN HOLE so it is named and not assumed: `os.environ["BAZEL_ADMIT"] =
"0"`, a variable assignment `BAZEL_ADMIT = 0` (spaces around the sign), an `env` prefix through a
variable (`env "$OFF" bazel test`), and a real client named by a variable (`"$REAL" test`). A repo
that adopts one passes the census; what catches it is review and the host's live bases, not a count.

The module reads nothing itself: it takes the repo's tracked paths and a reader, so a test hands it
files and the CLI (W4600) hands it `git ls-files`. The files that DEFINE or describe a bypass (the
admitter, its test and warrants, this module and its test, and the queue and design notes under
`.claude/`) are not counted, by path, never by a comment in the file.
"""

import re
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from mikemol.hooks.bazel_admit import WRAPPER, WRAPPER_PATH

OPT_OUT_ENV = "BAZEL_ADMIT"
"""The variable that once switched the admitter off; the census counts a line that sets it to 0."""

BUILD_ROOTS = ("MODULE.bazel", "WORKSPACE", "WORKSPACE.bazel")
"""A tracked file at the top of a repo that says it builds with bazel."""

EXEMPT_PATHS = (
    "hooks/src/mikemol/hooks/bazel_admit.py",
    "hooks/tests/test_bazel_admit.py",
    "hooks/src/mikemol/hooks/bypass_census.py",
    "hooks/tests/test_bypass_census.py",
    "hooks/warrants.bib",
)
"""The files that define or describe a bypass: neither counted nor refused."""

EXEMPT_PREFIXES = (".claude/",)
"""The queue, its ledger and the design notes quote a bypass without being one."""

REAL_BINARY = re.compile(r"BAZEL_REAL=|/bazelisk/downloads/|bazel-real")
"""A line that names the client the wrapper stands in front of."""

Read = Callable[[str], str]
"""Reads one tracked file's text."""


@dataclass(frozen=True)
class Current:
    """`tools/bazel` is the wrapper this module writes."""


@dataclass(frozen=True)
class Stale:
    """`tools/bazel` exists and differs from the wrapper this module writes."""


@dataclass(frozen=True)
class Absent:
    """The repo builds with bazel and has no `tools/bazel`."""


@dataclass(frozen=True)
class NotBazel:
    """The repo has no bazel root file, so there is nothing to wrap."""


Wrapper = Current | Stale | Absent | NotBazel


@dataclass(frozen=True)
class Census:
    """One repo's bypasses: the wrapper's state and the counted lines."""

    wrapper: Wrapper
    admit_off: int
    real_binary: int


def wrapper_of(files: Sequence[str], read: Read) -> Wrapper:
    """Say what the repo's `tools/bazel` is.

    Returns:
        `Current` when it is the wrapper, `Stale` when it is something else, `Absent` when the repo
        builds with bazel and has none, `NotBazel` when it has no bazel root file.

    """
    path = WRAPPER_PATH.as_posix()
    if path in files:
        return Current() if read(path) == WRAPPER else Stale()
    if any(root in files for root in BUILD_ROOTS):
        return Absent()
    return NotBazel()


def counted(files: Sequence[str]) -> list[str]:
    """Pick the files whose lines are counted: every tracked file but the exempt ones.

    Returns:
        the paths, in the order given.

    """
    return [
        path for path in files if path not in EXEMPT_PATHS and not path.startswith(EXEMPT_PREFIXES)
    ]


def lines_matching(files: Sequence[str], read: Read, wanted: Callable[[str], bool]) -> int:
    """Count the lines of the counted files for which `wanted` holds.

    Returns:
        the number of such lines.

    """
    return sum(1 for path in counted(files) for line in read(path).splitlines() if wanted(line))


def is_opt_out(line: str) -> bool:
    """Say whether a line sets the admitter's old opt-out variable to 0.

    Returns:
        True for a line holding `BAZEL_ADMIT=0`.

    """
    return f"{OPT_OUT_ENV}=0" in line


def is_real_client(line: str) -> bool:
    """Say whether a line names the real bazel client the wrapper stands in front of.

    Returns:
        True for `BAZEL_REAL=`, a bazelisk download path or `bazel-real`.

    """
    return REAL_BINARY.search(line) is not None


def census(files: Sequence[str], read: Read) -> Census:
    """Count one repo's bypasses from its tracked paths.

    Returns:
        the wrapper's state and the two counted-line totals.

    """
    return Census(
        wrapper=wrapper_of(files, read),
        admit_off=lines_matching(files, read, is_opt_out),
        real_binary=lines_matching(files, read, is_real_client),
    )


def total(found: Census) -> int:
    """Add the bypasses up: one for a stale or absent wrapper, plus each counted line.

    Returns:
        the number that may only fall.

    """
    broken = 1 if isinstance(found.wrapper, Stale | Absent) else 0
    return broken + found.admit_off + found.real_binary


@dataclass(frozen=True)
class Held:
    """The repo's bypasses are exactly its baseline's."""


@dataclass(frozen=True)
class Moved:
    """The repo's bypasses differ from its baseline: `new` have risen, `paid` are gone."""

    new: tuple[str, ...]
    paid: tuple[str, ...]


Verdict = Held | Moved


def entries(files: Sequence[str], read: Read) -> list[str]:
    """List every bypass as one text line, so a baseline can name each one.

    ⚑ AN ENTRY CARRIES ITS TEXT, NEVER ITS LINE NUMBER: a number moves when the file above it is
    edited, and a baseline keyed on it would call an unmoved bypass new. A repeated line is
    repeated, so a second copy of a bypass is a rise.

    Returns:
        the entries, sorted: one for a stale or absent wrapper, and one per counted line.

    """
    found: list[str] = []
    wrapper = wrapper_of(files, read)
    if isinstance(wrapper, Stale | Absent):
        found.append(f"{WRAPPER_PATH.as_posix()}: wrapper {type(wrapper).__name__.lower()}")
    for path in counted(files):
        for line in read(path).splitlines():
            if is_opt_out(line):
                found.append(f"{path}: opt-out: {line.strip()}")
            if is_real_client(line):
                found.append(f"{path}: real-client: {line.strip()}")
    return sorted(found)


def baseline_entries(text: str) -> list[str]:
    """Read a baseline file's entries: its non-blank lines that are not `#` comments.

    Returns:
        the entries, sorted.

    """
    lines = (line.strip() for line in text.splitlines())
    return sorted(line for line in lines if line and not line.startswith("#"))


def judge(found: Sequence[str], baseline: Sequence[str]) -> Verdict:
    """Compare a repo's bypasses with its baseline, as multisets.

    ⚑ A RISE AND A STALE ENTRY ARE BOTH REFUSED, like a mutation baseline: a bypass the baseline
    does not list is new, and an entry whose bypass is gone must be deleted, which is how the count
    only falls.

    Returns:
        `Held` when the two are equal, else `Moved` naming the new and the paid entries.

    """
    now, then = Counter(found), Counter(baseline)
    new, paid = tuple(sorted((now - then).elements())), tuple(sorted((then - now).elements()))
    return Moved(new, paid) if new or paid else Held()
