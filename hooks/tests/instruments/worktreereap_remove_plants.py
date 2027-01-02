# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The plants of the W2724 forced-copy device, as a table: what each changes and its verdict.

This is data and its pure checks, with no process run and no file read of its own (W3499, under
W3496). The runner that plants each row in a copy of the device's test module (W3500) and the
bazel targets that give it the committed bytes as a named input (W3501) read this table; neither
carries a plant.

⚑ WHAT A ROW IS. A plant is one defect put into the device's test module
(`test_worktreereap_remove`) by replacing text that occurs EXACTLY ONCE, or by a named transform
of the whole text (a defect that is not one replacement). The module is then run, and the suite
must give the verdict the row expects: KILLED (some test fails), SURVIVED (the device is meant to
be unharmed by it, so a pass is correct), or HUNG (ended by the repository's own absence witness,
never by a timer of the instrument).

⚑ THE TABLE IS BUILT AGAINST ONE FILE, AND SAYS WHICH. `PINNED_BLOB` is the git blob id of the
device's test module the patterns were written against. A runner given other bytes would plant
patterns that match nothing, or the wrong thing, and report it as a verdict, so the pin is checked
first.

⚑ WHICH r6 PATTERNS WERE REPLACED FOR MAIN'S TEXT (9374c7d0c). The instrument was recovered from
the r6 review. Fifteen of its twenty patterns still matched once or were transforms. These did
not, and were rebuilt here: A-M6 and A-M6b (the release is now the close of the write end,
asserted from /proc, no longer a `self.queued = os.write(...)` line), P3 (`_held`'s poll matched
twice, because `_signalled` has the same line), P3b (`_let_go` now has the FileNotFoundError arm
and a suppressed `waitpid`), and R6b (the sweep is `fresh = [...]` in a `while True`). A-M6c, the
leaked duplicate of the write end, is new: the device's docstring names it, and no r6 row planted
it.
"""

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Final

PINNED_BLOB: Final = "3abe9d973f10df6fe2de4071ba677d1cd6781500"

KILLED: Final = "KILLED"
SURVIVED: Final = "SURVIVED"
HUNG: Final = "HUNG"
VERDICTS: Final = frozenset({KILLED, SURVIVED, HUNG})

# The named transforms the runner implements, for the plants that are not one replacement.
PER_TEST_MARK: Final = "per-test-mark-except-argv"
TRANSFORMS: Final = frozenset({PER_TEST_MARK})

_CLOSE_GATE: Final = (
    "        if self.gate >= 0:\n            os.close(self.gate)\n            self.gate = -1\n"
)
_RECORD_ONLY: Final = "        if self.gate >= 0:\n            self.gate = -1\n"
_LEAK_A_DUPLICATE: Final = (
    "        if self.gate >= 0:\n"
    "            self.duplicate = os.dup(self.gate)\n"
    "            os.close(self.gate)\n"
    "            self.gate = -1\n"
)
_WAITPID: Final = (
    '            _SEAM("release")\n'
    "            with contextlib.suppress(ChildProcessError):\n"
    "                os.waitpid(pid, 0)\n"
)
_WAITPID_SPIN: Final = (
    '            _SEAM("release")\n'
    "            while _running(pid):\n"
    "                os.sched_yield()\n"
    "            with contextlib.suppress(ChildProcessError):\n"
    "                os.waitpid(pid, 0)\n"
)
_HOLD_POLL: Final = (
    '        _SEAM("hold")\n        signalled = {fileno for fileno, _event in poller.poll()}\n'
)
_HOLD_SPIN: Final = (
    '        _SEAM("hold")\n'
    "        while not (signalled := {fileno for fileno, _event in poller.poll(0)}):\n"
    "            os.sched_yield()\n"
)
_STRAGGLER: Final = (
    '    "(sh -c \'echo up > \\"{up}\\"; exec sleep 3001 < /dev/null > /dev/null 2>&1\' &)"\n'
)
_STRAGGLER_SETSID: Final = _STRAGGLER.replace("(sh -c", "(setsid sh -c")
# ⚑ THE CHILD OF ITS OWN IS FORCED BY THE LINE'S OWN BARRIER (W4914): the shell writes `up` after
# the fork of its child, and the hook reads it before it signals ready, so the older forced form
# (a marker file and a spin in the hook) is the base line's own mechanism now and is not planted.
_STRAGGLER_FAMILY: Final = (
    '    "(sh -c \'sleep 3001 < /dev/null > /dev/null 2>&1 & echo up > \\"{up}\\"; wait\' &)"\n'
)
_SUBREAPER: Final = "        _set_subreaper(1)\n        self.root"
_COMMIT_ONE: Final = '        git(root, "commit", "-m", "one")\n        held'
_COMMIT_ONE_REAPER_LATE: Final = (
    '        git(root, "commit", "-m", "one")\n        _set_subreaper(1)\n        held'
)
_ENV_STRIP: Final = "    for name in list(os.environ):\n        monkeypatch.delenv(name)\n"
_ENV_STRIP_BY_PREFIX: Final = (
    '    for name in [n for n in os.environ if n.startswith("GIT_")]:\n'
    "        monkeypatch.delenv(name)\n"
)
_CLOSE_IN_FINALLY: Final = "    finally:\n        left = device.close()\n"
_CLOSE_AFTER: Final = "    except ZeroDivisionError:\n        pass\n    left = device.close()\n"
_REAP_FIRST: Final = "        self._let_go()\n        left: list[int] = []\n"
_REAP_EVERY_EXITED: Final = (
    "        self._let_go()\n"
    "        with contextlib.suppress(ChildProcessError):\n"
    "            while os.waitpid(-1, os.WNOHANG)[0]:\n"
    "                pass\n"
    "        left: list[int] = []\n"
)
_SWEEP: Final = "for pid in _children() if pid not in self.bystanders"
_SWEEP_NOTHING: Final = "for pid in [] if pid not in self.bystanders"
_TEMPLATE_ENV: Final = '        _hermetic(tmp_path_factory.mktemp("templateenv"), patch)\n'
_END_OF_SWEEP: Final = "                left.append(pid)\n        os.close(self.ready)"
_SWEEP_BREAKS_OUT: Final = (
    "                left.append(pid)\n            break\n        os.close(self.ready)"
)
_CEILING: Final = '"GIT_CEILING_DIRECTORIES": str(tmp_path.parent),'
_CEILING_LOW: Final = '"GIT_CEILING_DIRECTORIES": str(tmp_path),'
_MARK: Final = 'pytestmark = pytest.mark.usefixtures("_environment")'
_BYSTANDER_FIXTURE: Final = (
    "@pytest.fixture(autouse=True)\n"
    "def _bystander() -> object:\n"
    "    import subprocess\n"
    '    child = subprocess.Popen(["/usr/bin/sleep", "3001"])\n'
    "    yield\n"
    "    child.kill()\n"
    "    child.wait()\n"
)


@dataclass(frozen=True)
class Row:
    """One plant.

    Attributes:
        name: the row's name, unique in the table.
        expected: KILLED, SURVIVED or HUNG.
        edits: the replacements, each `old` occurring exactly once in the device's test module.
        transform: the named whole-text transform, when the plant is not a replacement.
        cited: whether the device's test module cites the row's label.
        note: why the row expects what it does, where that is not the obvious KILLED.

    """

    name: str
    expected: str
    edits: tuple[tuple[str, str], ...] = ()
    transform: str = ""
    cited: bool = False
    note: str = ""


_CONTROL: Final = "R6 unmutated (control)"

ROWS: Final = (
    Row(_CONTROL, SURVIVED, note="the control: no edit, so the suite must pass"),
    Row(
        "M1 GIT_ prefix strip in place of the allowlist",
        KILLED,
        ((_ENV_STRIP, _ENV_STRIP_BY_PREFIX),),
    ),
    Row("M3 no finally", KILLED, ((_CLOSE_IN_FINALLY, _CLOSE_AFTER),), cited=True),
    Row("A-M6 a device that never releases", KILLED, ((_CLOSE_GATE, ""),), cited=True),
    Row(
        "A-M6b the release recorded but not made",
        KILLED,
        ((_CLOSE_GATE, _RECORD_ONLY),),
        cited=True,
        note="r6 recorded HUNG: its device had no /proc check; main asserts the gate's writers",
    ),
    Row("A-M6c a duplicate of the write end leaked", KILLED, ((_CLOSE_GATE, _LEAK_A_DUPLICATE),)),
    Row("A-mark removed", KILLED, ((_MARK, "pytestmark = []"),)),
    Row("A-stragglers never read", KILLED, ((_SWEEP, _SWEEP_NOTHING),)),
    Row("A-subreaper never set", KILLED, ((_SUBREAPER, "        self.root"),)),
    Row(
        "P1 subreaper set after the fork",
        KILLED,
        ((_SUBREAPER, "        self.root"), (_COMMIT_ONE, _COMMIT_ONE_REAPER_LATE)),
    ),
    Row(
        "P2 module mark replaced by per-test marks, argv test omitted",
        KILLED,
        transform=PER_TEST_MARK,
    ),
    Row(
        "P2b template fixture builds outside _hermetic",
        KILLED,
        ((_TEMPLATE_ENV, "        del patch\n"),),
    ),
    Row(
        "P3 _held's poll replaced by a sched_yield spin",
        KILLED,
        ((_HOLD_POLL, _HOLD_SPIN),),
        cited=True,
    ),
    Row(
        "P3b _let_go's waitpid replaced by a sched_yield spin",
        KILLED,
        ((_WAITPID, _WAITPID_SPIN),),
        cited=True,
    ),
    Row(
        "P4 straggler escapes by setsid",
        SURVIVED,
        ((_STRAGGLER, _STRAGGLER_SETSID),),
        note="a subreaper adopts a setsid straggler, so the sweep still finds it",
    ),
    Row("P4b straggler with a child of its own", KILLED, ((_STRAGGLER, _STRAGGLER_FAMILY),)),
    Row(
        "P4c straggler with a child of its own, forced",
        KILLED,
        ((_STRAGGLER, _STRAGGLER_FAMILY),),
        cited=True,
    ),
    Row(
        "P5 a bystander child of the test process",
        SURVIVED,
        ((_MARK + "\n", _MARK + "\n\n\n" + _BYSTANDER_FIXTURE),),
        cited=True,
        note="the device's test says P5 SURVIVES; r6 recorded KILLED, so measuring main decides",
    ),
    Row("R6a ceiling at the case directory", KILLED, ((_CEILING, _CEILING_LOW),)),
    Row("R6b the sweep is one pass", KILLED, ((_END_OF_SWEEP, _SWEEP_BREAKS_OUT),)),
    Row(
        "R6c the sweep takes every child, bystanders too",
        KILLED,
        (("if pid not in self.bystanders and pid not in left]", "if pid not in left]"),),
    ),
    Row("R6d the git major moved", KILLED, (("_GIT_MAJOR = 2 ", "_GIT_MAJOR = 3 "),)),
    Row(
        "R6e the sweep reaps every exited child, a bystander's zombie too",
        KILLED,
        ((_REAP_FIRST, _REAP_EVERY_EXITED),),
        note="W3503, R510 probe Z: P5 and R6c use a live bystander, which this never reaps",
    ),
    Row(
        "W5117 the device runs in the test runner's own process",
        KILLED,
        (("_OWN_PROCESS = True\n", "_OWN_PROCESS = False\n"),),
        note="the old structure: a child the runner starts mid-device is swept as the device's",
    ),
)

# The plants the device's test module makes inside itself, by `monkeypatch`, and kills itself: the
# instrument has no row for them, and says so, so a label cited in the module has one of two homes.
INTERNAL: Final = frozenset({"P2c", "P2d", "P3c", "P3d"})

# Which rows run in which shard (W3501 names one bazel target per shard). Four or five rows each,
# and every row exactly once; the control is in the first, where a bad pin or runner shows first.
SHARDS: Final = (
    (
        _CONTROL,
        "M1 GIT_ prefix strip in place of the allowlist",
        "M3 no finally",
        "A-M6 a device that never releases",
        "A-M6b the release recorded but not made",
    ),
    (
        "A-M6c a duplicate of the write end leaked",
        "A-mark removed",
        "A-stragglers never read",
        "A-subreaper never set",
        "P1 subreaper set after the fork",
    ),
    (
        "P2 module mark replaced by per-test marks, argv test omitted",
        "P2b template fixture builds outside _hermetic",
        "P3 _held's poll replaced by a sched_yield spin",
        "P3b _let_go's waitpid replaced by a sched_yield spin",
    ),
    (
        "P4 straggler escapes by setsid",
        "P4b straggler with a child of its own",
        "P4c straggler with a child of its own, forced",
        "P5 a bystander child of the test process",
        "W5117 the device runs in the test runner's own process",
    ),
    (
        "R6a ceiling at the case directory",
        "R6b the sweep is one pass",
        "R6c the sweep takes every child, bystanders too",
        "R6d the git major moved",
        "R6e the sweep reaps every exited child, a bystander's zombie too",
    ),
)

_SHARD_MIN: Final = 4
_SHARD_MAX: Final = 5
_LABEL: Final = re.compile(r"\b(?:A-)?M\d[a-z]?\b|\bP\d[a-z]?\b")


def blob_id(data: bytes) -> str:
    """Return the git blob id of `data`, as `git hash-object` prints it.

    Args:
        data: the bytes of one file.

    Returns:
        the 40-hex blob id.

    """
    return hashlib.sha1(b"blob %d\0" % len(data) + data, usedforsecurity=False).hexdigest()


def pin_holds(data: bytes) -> bool:
    """Return whether `data` is the file the table was built against.

    Args:
        data: the committed bytes of the device's test module.

    Returns:
        whether their blob id is `PINNED_BLOB`.

    """
    return blob_id(data) == PINNED_BLOB


def cited_labels(text: str) -> frozenset[str]:
    """Return the plant labels the device's test module cites.

    Args:
        text: the device's test module.

    Returns:
        every label of the forms `P3`, `P3b`, `M3`, `A-M6b` that occurs in it.

    """
    return frozenset(found.group(0) for found in _LABEL.finditer(text))


def label_of(row: Row) -> str:
    """Return the label a row answers to in the device's test module.

    Args:
        row: one row.

    Returns:
        its name up to the first space.

    """
    return row.name.split(" ", 1)[0]


def mismatches(text: str) -> list[str]:
    """Return what is wrong between the table and the device's test module.

    Args:
        text: the device's test module.

    Returns:
        one line for each row whose `old` text does not occur exactly once, each cited label that
        is in the table nowhere, and each row that claims a citation the module does not make.

    """
    found: list[str] = []
    for row in ROWS:
        for old, _new in row.edits:
            count = text.count(old)
            if count != 1:
                found.append(f"{row.name}: pattern occurs {count} times, not once: {old[:60]!r}")
    cited = cited_labels(text)
    homes = {label_of(row) for row in ROWS if row.cited} | INTERNAL
    found.extend(f"label {label} is cited and has no row" for label in sorted(cited - homes))
    found.extend(f"label {label} is in the table and not cited" for label in sorted(homes - cited))
    return found


def shard_problems(names: Sequence[str], shards: Sequence[Sequence[str]]) -> list[str]:
    """Return what is wrong between a list of row names and a division of them into shards.

    Args:
        names: every row's name.
        shards: the rows of each shard.

    Returns:
        one line for each row in no shard, each row in more than one, each name no row has, and
        each shard of fewer than four or more than five rows.

    """
    found: list[str] = []
    for name in names:
        homes = [index for index, shard in enumerate(shards) if name in shard]
        if len(homes) != 1:
            found.append(f"{name} is in {len(homes)} shards, not one: {homes}")
    known = set(names)
    for index, shard in enumerate(shards):
        found.extend(
            f"shard {index} names {name}, which is no row" for name in shard if name not in known
        )
        if not _SHARD_MIN <= len(shard) <= _SHARD_MAX:
            found.append(f"shard {index} has {len(shard)} rows, not four or five")
    return found
