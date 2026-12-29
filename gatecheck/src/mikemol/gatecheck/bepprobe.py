# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Is the Build Event Protocol sink accepting a connection? One TCP connect, four outcomes.

    python3 bep_probe.py              # ask the directory, then connect
    python3 bep_probe.py HOST:PORT    # connect to a stated address (a control, or a peer's claim)

The root `bep_probe.py` is the launcher; this is the code (W4841). ⚑ THE QUERY MOVED HERE SO ITS
CHILD IS STARTED THROUGH `mikemol.procrun` AND TESTED WITH A FAKE QUERY PROGRAM: the root script ran
it through `subprocess` under two per-file exemptions and had no test.

⚑⚑⚑ THE ADDRESS IS ASKED FOR AT PROBE TIME, NEVER WRITTEN HERE. The first version carried
`127.0.0.1:31985` as a constant. On 2026-09-20 the operator retired every loopback NodePort on the
cluster ("Services not NodePorts"), every service became a ClusterIP reached BY NAME through a
systemd dns-delegate on this host, and this probe reported REFUSED for a sink that was UP — a
stale written address read as authoritative, which is exactly how luthen said it would fail.
So the name and port come from luthen's endpoint directory (`checks/endpoints_query.py`), which
carries an `as_of`, and a directory that cannot answer is its own outcome rather than a refusal.

⚑⚑ TCP CONNECT, NOT curl. The sink speaks gRPC, and `curl` returns `http_code=000` to a gRPC
listener WHETHER IT IS HEALTHY OR ABSENT — measured on 2026-09-13, both directions. curl is void
on this port. A connect is the one cheap thing that distinguishes *listening* from *not*.

⚑ AND IT SAYS WHICH OF FOUR, because a probe collapsing outcomes into pass/fail has already
discarded the discriminating bit. `exit 7` (refused) and `exit 1` (reached, wrong protocol) were
different claims on 2026-09-13 and the difference is what settled a three-tick hold.
"""

import json
import socket
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from mikemol.procrun.proc import TimeoutExpired, capture

_LUTHEN = Path("/home/mikemol/github/luthen-observability")
QUERY = (str(_LUTHEN / ".venv/bin/python"), str(_LUTHEN / "checks/endpoints_query.py"))
"""The program that answers the directory query: luthen's interpreter and its query script."""
SERVICE = "grpc-bes"
ACCEPTS = 0
REFUSED = 1
UNREACHABLE = 2
UNMEASURED = 3
_QUERY_S = 20.0
_CONNECT_S = 3.0


@dataclass(frozen=True, slots=True)
class Address:
    """A host and port the sink is to be probed at."""

    host: str
    port: int


@dataclass(frozen=True, slots=True)
class Unanswered:
    """The directory did not give an address, and why: its own outcome, never a refusal."""

    why: str


def _say(line: str) -> None:
    """Write one outcome line; the outcome IS this probe's output, so it goes to stdout."""
    sys.stdout.write(f"{line}\n")


def directory_address(query: Sequence[str] = QUERY) -> Address | Unanswered:
    """Ask luthen's endpoint directory for the BES gRPC address, host side.

    ⚑ THE ANSWER IS NARROWED, NOT TRUSTED: the directory is another repository's program, and a
    shape it did not promise is the directory failing to answer rather than an address.

    Args:
        query: The program and its leading arguments; the service and the side are appended.

    Returns:
        The address as the directory answers it now, or an Unanswered naming why it cannot: an
        absent checkout, a program that timed out or exited non-zero, or unparseable output.

    """
    try:
        done = capture([*query, SERVICE, "--side", "host"], timeout=_QUERY_S)
    except (OSError, TimeoutExpired) as error:
        return Unanswered(f"the query could not run: {error}")
    if done.returncode != 0:
        return Unanswered(f"the query exited {done.returncode}")
    try:
        answer: object = json.loads(done.stdout)
    except ValueError:
        return Unanswered("the query's output is not JSON")
    if not isinstance(answer, dict):
        return Unanswered("the query's answer is not an object")
    entries = cast("dict[str, object]", answer)
    host = entries.get("host")
    port = entries.get("port")
    if not isinstance(host, str) or not isinstance(port, int):
        return Unanswered("the query's answer has no string host and integer port")
    return Address(host, port)


def main(argv: Sequence[str], query: Sequence[str] = QUERY) -> int:
    """Try one connection and report the outcome by name.

    Args:
        argv: The program name, then an optional `HOST:PORT` to probe instead of asking.
        query: The directory query program, replaceable so a test supplies a fake.

    Returns:
        0 when the sink accepts, 1 when refused, 2 on any other socket error, 3 when the
        directory could not supply an address and none was given.

    """
    if len(argv) > 1:
        host, _, port_text = argv[1].rpartition(":")
        target: Address | Unanswered = Address(host, int(port_text))
        origin = "stated on the command line"
    else:
        target = directory_address(query)
        origin = "from luthen's endpoint directory"
    if isinstance(target, Unanswered):
        _say(
            "BEP sink UNMEASURED — the endpoint directory gave no address "
            f"({' '.join(query)} {SERVICE} --side host: {target.why}); pass HOST:PORT to probe one"
        )
        return UNMEASURED
    where = f"{target.host}:{target.port}"
    try:
        with socket.create_connection((target.host, target.port), timeout=_CONNECT_S):
            _say(
                f"BEP sink {where} ACCEPTS ({origin}) — something is listening "
                "(not proof it is ready)"
            )
            return ACCEPTS
    except ConnectionRefusedError:
        _say(f"BEP sink {where} REFUSED ({origin}) — nothing is listening on the port")
        return REFUSED
    except OSError as error:
        _say(
            f"BEP sink {where} UNREACHABLE ({origin}) — {error} "
            "(not a refusal; the route is the subject)"
        )
        return UNREACHABLE


if __name__ == "__main__":
    sys.exit(main(sys.argv))
