# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""An unprivileged user binds a slot over the gate's own paths, and what that costs (W5102).

⚑ THE PROBE OF github:W566 R10.1 AND R8.8, RUN AS THE USER WHO RUNS THE LANDER. The design binds
the slot's directories over the gate's existing paths inside a user and mount namespace the lander
creates itself, so the host's own mount of the slot never moves. Each claim here was UNVERIFIED on
this host until this test read it: that an unprivileged user may create the namespaces, that the
bind is accepted over a path on the host's storage, what the uid map decides, and whether the bind
holds for a program the namespace's process starts after its capabilities are gone.

⚑ THE SLOT IS A STAND-IN: the real one is a root-made mount the lander binds, which an unprivileged
test cannot make. The child mounts a tmpfs of its own inside the namespace and binds that, so the
device the gate path shows changes exactly as it would, and nothing it writes can reach the host.
"""

import json
import os
import sys
from pathlib import Path
from typing import TypedDict, cast

from mikemol.expect import That, holds

from mikemol.hooks import runproc

# ⚑ NO `__file__.resolve()` (rules_py/suite_check.py refuses it): under bazel the test runs from a
# symlink forest and `resolve()` follows the link back to the developer's working tree, so the
# child would be read from disk rather than from what the target declared. The unresolved parent is
# the runfiles path, the same form test_no_verify.py uses.
CHILD = Path(__file__).parent / "instruments" / "slot_namespace_child.py"
NO_CAPABILITIES = "0000000000000000"


class Reading(TypedDict):
    """What the child printed for one process: its ids, capabilities and the gate path's view."""

    uid: int
    gid: int
    cap_eff: str
    dev: int
    owner: int
    entries: list[str]


class Entered(Reading):
    """The entering process's line: its readings, the device before the bind and the slot's."""

    host_dev: int
    slot_dev: int


def _run(style: str, tmp_path: Path) -> tuple[Entered, Reading]:
    """Run the child over a fresh slot and gate directory and return its two reading lines.

    A refusal by the kernel (no user namespace, no bind) is the finding: the child's traceback
    becomes the failure message, so the test names what this host refused.

    Returns:
        the readings before the child started a program, and those of the program it started.

    """
    (tmp_path / "slot").mkdir()
    (tmp_path / "gate").mkdir()
    done = runproc.run(
        [sys.executable, str(CHILD), style, str(tmp_path / "slot"), str(tmp_path / "gate")]
    )
    holds(done.returncode == 0, f"the namespace child failed: {done.stderr}")
    first, second = done.stdout.splitlines()
    return cast("Entered", json.loads(first)), cast("Reading", json.loads(second))


def test_an_unprivileged_user_binds_a_slot_over_its_gate_path_and_keeps_its_own_ids(
    tmp_path: Path,
) -> None:
    """W5102: the bind is accepted as this user, the gate path shows the slot's device, ids stay.

    ⚑ THE DEVICE IS THE WITNESS (R7.3): the gate path's device id inside the namespace is the
    slot's and not the host storage's that it showed before the bind, which is what the lander's
    children will read. The ids stay this user's, so git's ownership check and bazel see no change.
    """
    before, _ = _run("identity", tmp_path)

    That(before["dev"]).equals(before["slot_dev"])
    holds(before["dev"] != before["host_dev"], "the bind left the gate path on the host's device")
    That(before["uid"]).equals(os.getuid())
    That(before["gid"]).equals(os.getgid())
    That(before["entries"]).equals(["slot-marker"])


def test_what_the_namespace_writes_through_the_gate_path_never_reaches_the_host_storage(
    tmp_path: Path,
) -> None:
    """W5102: a file written under the bound gate path leaves nothing under it on the host.

    ⚑ THIS IS THE LANDER'S TEST OF ITS BIND LIST (R10.1): a run that writes nothing under those
    paths on the host's storage while bound. The child writes one file through the gate path; once
    it has exited the host's gate and slot directories are exactly as they were made, empty.
    """
    _, after = _run("identity", tmp_path)

    That(after["entries"]).equals(["slot-marker", "written-inside"])
    That(list((tmp_path / "gate").iterdir())).equals([])
    That(list((tmp_path / "slot").iterdir())).equals([])


def test_the_bind_holds_for_a_program_the_namespace_starts_though_its_capabilities_are_gone(
    tmp_path: Path,
) -> None:
    """W5102: an identity map drops every capability at the exec, and the bind still holds.

    ⚑ R8.8'S READING, MEASURED: with a single-id map that is not root the process holds every
    capability until it execs and none after, so the bind has to be made before the exec and must
    outlive the capabilities. It does: the started program sees the slot's device and the file the
    first process wrote, with an empty capability set.

    ⚑ THE EXEC RULE DEPENDS ON THE UID, SO THE EXPECTATION NAMES IT: a process whose uid inside is
    0 keeps its capabilities across an exec (measured by running this file inside an outer
    root-mapped namespace, as a sandbox that fakes root would), so the identity map gives an empty
    set only to a caller that is not root. The bind is asserted the same in both cases.
    """
    before, after = _run("identity", tmp_path)

    holds(before["cap_eff"] != NO_CAPABILITIES, "the entering process held no capability")
    That(after["cap_eff"]).equals(before["cap_eff"] if os.getuid() == 0 else NO_CAPABILITIES)
    That(after["dev"]).equals(before["slot_dev"])
    That(after["entries"]).equals(["slot-marker", "written-inside"])


def test_a_command_run_under_the_bind_returns_its_own_exit_and_sees_the_users_own_ids(
    tmp_path: Path,
) -> None:
    """W5102: the run mode hands back the command's exit, and the command sees this user's uid.

    ⚑ THE LANDER'S CHILDREN ARE PROGRAMS, NOT READERS: the host's owed reading (git, ssh and
    systemd-run run inside the identity-mapped namespace, each exit recorded) needs a mode that
    runs a command of the caller's choosing and returns its status unchanged. The command here
    exits 7 when it sees this user's uid and 1 otherwise, so the code is the witness; the three
    programs themselves were read by hand and are on the card.
    """
    (tmp_path / "slot").mkdir()
    (tmp_path / "gate").mkdir()
    code = f"import os, sys; sys.exit(7 if os.getuid() == {os.getuid()} else 1)"
    done = runproc.run(
        [
            sys.executable,
            str(CHILD),
            "identity",
            str(tmp_path / "slot"),
            str(tmp_path / "gate"),
            "--run",
            sys.executable,
            "-I",
            "-c",
            code,
        ]
    )

    That(done.returncode).equals(7)


def test_a_root_map_shows_every_owner_as_root_and_keeps_its_capabilities_across_the_exec(
    tmp_path: Path,
) -> None:
    """W5102: the other uid map, and what R8.8 feared of it, read at the program it starts.

    ⚑ WHY THE LANDER DOES NOT TAKE IT: under a root map the started program is root of the
    namespace with every capability, and every file this user owns reads as owned by root, which is
    what git's ownership check, ssh and a user-scope systemd-run notice. The bind works either way;
    the identity map is chosen for what it leaves unchanged, not for what it allows.
    """
    before, after = _run("root", tmp_path)

    That(after["uid"]).equals(0)
    That(after["owner"]).equals(0)
    That(after["cap_eff"]).equals(before["cap_eff"])
    That(after["dev"]).equals(before["slot_dev"])
