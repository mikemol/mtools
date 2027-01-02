# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Enter a user and a mount namespace as the caller, bind a stand-in slot over a gate path (W5102).

⚑ THE CHILD OF test_slot_namespace, A PROCESS OF ITS OWN: `unshare(CLONE_NEWUSER)` fails with
EINVAL in a process that has a second thread, and pytest's runner has one (the faulthandler
watchdog). Run as a fresh interpreter, this file is single-threaded: the one import it makes,
`runproc`, reads only the standard library and starts no thread.

⚑ IT STARTS ITS PROGRAMS THROUGH `runproc.run`, THE DISTRIBUTION'S ONE EXECUTION SEAM: a file of
its own that called `os.posix_spawn` would be a new offender of the one-seam census (W4894), which
the lander refuses. The seam captures the program's streams, so they are written out again here.
It is run WITHOUT `-I`, so the test's own environment (the runfiles' path under bazel) reaches it.

Usage:
    slot_namespace_child.py MAP SLOT GATE               enter, bind, print readings, run a reader
    slot_namespace_child.py MAP SLOT GATE --run CMD...  the same, then run CMD and return its exit
    slot_namespace_child.py --readings GATE             print this process's own readings

MAP is `identity` (the caller's uid and gid map to themselves) or `root` (they map to 0). SLOT is a
directory the child mounts a tmpfs on, standing in for the host's slot filesystem (the real one is
a root-made mount, bound by the lander); GATE is the directory the slot is bound over. The first
line printed is the process before the program starts, the second a program the namespace's process
started after it: a single-id map that is not root loses its capabilities at an exec, and the bind
is the test of whether it holds for what the lander's children run.
"""

import ctypes
import json
import os
import sys
from collections.abc import Callable
from pathlib import Path
from typing import TypedDict, cast

from mikemol.hooks import runproc

MS_BIND = 4096
MS_REC = 16384
ROOT = "root"
TMPFS_SIZE = b"size=1m"
CAP_EFF = "CapEff:"
READINGS = "--readings"
RUN = "--run"

_Mount = Callable[[bytes, bytes, bytes | None, int, bytes | None], int]
_LIBC = ctypes.CDLL(None, use_errno=True)
_MOUNT = cast("_Mount", _LIBC.mount)


class Readings(TypedDict):
    """What one process sees: its ids and capabilities, and the gate path's device and contents."""

    uid: int
    gid: int
    cap_eff: str
    dev: int
    owner: int
    entries: list[str]


class Entered(Readings):
    """The readings of the entering process, with the device before the bind and the slot's own."""

    host_dev: int
    slot_dev: int


def _mount(
    source: bytes,
    target: bytes,
    fstype: bytes | None,
    flags: int,
    data: bytes | None,
) -> None:
    """Call mount(2) and raise OSError with its errno when it refuses.

    Raises:
        OSError: the kernel refused the mount, with its errno.

    """
    if _MOUNT(source, target, fstype, flags, data) != 0:
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code), target.decode())


def _map_ids(style: str, uid: int, gid: int) -> None:
    """Write the single-id maps of the new user namespace: the caller's own ids, or root.

    ⚑ THE IDS ARE READ BEFORE THE UNSHARE AND PASSED IN: until its maps are written the new
    namespace shows every id as the overflow id 65534, and a map naming that id is refused.
    """
    inside_uid, inside_gid = (0, 0) if style == ROOT else (uid, gid)
    Path("/proc/self/setgroups").write_text("deny", encoding="utf-8")
    Path("/proc/self/gid_map").write_text(f"{inside_gid} {gid} 1", encoding="utf-8")
    Path("/proc/self/uid_map").write_text(f"{inside_uid} {uid} 1", encoding="utf-8")


def _readings(gate: Path) -> Readings:
    """Read this process's ids, effective capabilities, and the gate path's device and entries.

    Returns:
        the readings of this process.

    """
    status = Path("/proc/self/status").read_text(encoding="utf-8")
    cap = next(line.split()[1] for line in status.splitlines() if line.startswith(CAP_EFF))
    seen = gate.stat()
    return {
        "uid": os.getuid(),
        "gid": os.getgid(),
        "cap_eff": cap,
        "dev": seen.st_dev,
        "owner": seen.st_uid,
        "entries": sorted(entry.name for entry in gate.iterdir()),
    }


def _enter(style: str, slot: Path, gate: Path) -> None:
    """Enter the namespaces, mount the stand-in slot, bind it over the gate, and print readings.

    The line printed carries this process's readings, the device the gate showed before the bind,
    and the stand-in slot's device. A file written through the gate lands in the slot, not on the
    host's storage under the gate path.
    """
    host_dev = gate.stat().st_dev
    uid, gid = os.getuid(), os.getgid()
    os.unshare(os.CLONE_NEWUSER | os.CLONE_NEWNS)
    _map_ids(style, uid, gid)
    _mount(b"tmpfs", bytes(slot), b"tmpfs", 0, TMPFS_SIZE)
    (slot / "slot-marker").write_text("slot", encoding="utf-8")
    _mount(bytes(slot), bytes(gate), None, MS_BIND | MS_REC, None)
    report: Entered = {
        **_readings(gate),
        "host_dev": host_dev,
        "slot_dev": slot.stat().st_dev,
    }
    (gate / "written-inside").write_text("x", encoding="utf-8")
    sys.stdout.write(json.dumps(report) + "\n")
    sys.stdout.flush()


def main(argv: list[str]) -> int:
    """Print the JSON line of the mode the arguments name, then run a program in the entered mode.

    Returns:
        the exit code of the program the entered mode ran, or 0 for the readings mode.

    """
    if argv[:1] == [READINGS]:
        sys.stdout.write(json.dumps(_readings(Path(argv[1]))) + "\n")
        return 0
    style, slot, gate, *rest = argv
    _enter(style, Path(slot), Path(gate))
    command = rest[1:] if rest[:1] == [RUN] else [sys.executable, __file__, READINGS, gate]
    done = runproc.run(command)
    sys.stdout.write(done.stdout)
    sys.stderr.write(done.stderr)
    return done.returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
