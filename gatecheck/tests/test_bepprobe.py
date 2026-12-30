# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses that the BEP probe asks the directory, narrows its answer, and names four outcomes.

W4841. ⚑ THE QUERY PROGRAM IS A FAKE: a script the test writes, started through `mikemol.procrun`
exactly as luthen's is, so what it is handed (the service and the side) and what it may answer (an
address, garbage, a failure) are each shown rather than assumed. ⚑ THE SOCKETS ARE REAL: a listening
port is ACCEPTS, a port that was bound and closed is REFUSED, and a name that cannot resolve is
UNREACHABLE, so the three exit codes are the connect's own, not a stub's.
"""

import socket
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import cast

import pytest
from mikemol.expect import Having, That, instance, needed
from mikemol.procrun.proc import TimeoutExpired

from mikemol.gatecheck import bepprobe

_SCRIPT = (
    "import json, sys\n"
    "answer = {answer}\n"
    "if answer is None:\n"
    "    sys.exit({code})\n"
    "print(answer if isinstance(answer, str) else json.dumps(answer))\n"
)
_ECHO_ARGS = "import json, sys\nprint(json.dumps({'host': ','.join(sys.argv[1:]), 'port': 4242}))\n"
_FAILED = 7
_PORT = 4242


def _query(tmp_path: Path, source: str) -> list[str]:
    program = tmp_path / "query.py"
    program.write_text(source, encoding="utf-8")
    return [sys.executable, str(program)]


def _answering(tmp_path: Path, answer: str, code: int = 0) -> list[str]:
    return _query(tmp_path, _SCRIPT.format(answer=answer, code=code))


def _port(server: socket.socket) -> int:
    return cast("tuple[str, int]", server.getsockname())[1]


def _listener() -> socket.socket:
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen()
    return server


def test_the_service_and_the_side_are_what_the_query_is_handed(tmp_path: Path) -> None:
    """The query is asked for grpc-bes, host side, and its answer is the address."""
    found = bepprobe.directory_address(_query(tmp_path, _ECHO_ARGS))
    That(found).equals(bepprobe.Address("grpc-bes,--side,host", _PORT))


@pytest.mark.parametrize(
    ("answer", "code", "why"),
    [
        ("None", _FAILED, f"the query exited {_FAILED}"),
        ("'not json at all'", 0, "the query's output is not JSON"),
        ("[1, 2]", 0, "the query's answer is not an object"),
        ("{'host': 5, 'port': 1}", 0, "the query's answer has no string host and integer port"),
        ("{'host': 'h', 'port': '1'}", 0, "the query's answer has no string host and integer port"),
        ("{'host': 'h'}", 0, "the query's answer has no string host and integer port"),
    ],
)
def test_a_directory_that_cannot_answer_is_its_own_outcome(
    tmp_path: Path, answer: str, code: int, why: str
) -> None:
    """A failure, non-JSON, a non-object or a wrong shape each come back as Unanswered, named."""
    found = bepprobe.directory_address(_answering(tmp_path, answer, code))
    That(found).equals(bepprobe.Unanswered(why))


def test_an_absent_query_program_is_unanswered_not_a_crash(tmp_path: Path) -> None:
    """A checkout that is not there is the directory failing to answer."""
    found = bepprobe.directory_address([str(tmp_path / "no-such-program")])
    found = instance(found, bepprobe.Unanswered)
    needed(found.why.startswith("the query could not run: "))


def test_a_query_that_times_out_is_unanswered(monkeypatch: pytest.MonkeyPatch) -> None:
    """The bound on the query is procrun's TimeoutExpired, and it too is the directory silent."""

    def slow(_argv: Sequence[str], timeout: float | None = None) -> object:
        raise TimeoutExpired(["q"], timeout or 0.0)

    monkeypatch.setattr(bepprobe, "capture", slow)
    found = bepprobe.directory_address(["q"])
    found = instance(found, bepprobe.Unanswered)
    needed(found.why.startswith("the query could not run: "))


def test_a_listening_port_is_accepts_and_says_where_the_address_came_from(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A stated HOST:PORT that listens exits 0 and says it was stated on the command line."""
    with _listener() as server:
        port = _port(server)
        That(bepprobe.main(["probe", f"127.0.0.1:{port}"])).equals(bepprobe.ACCEPTS)
    said = capsys.readouterr().out
    Having(said).contains(f"BEP sink 127.0.0.1:{port} ACCEPTS (stated on the command line)")


def test_a_closed_port_is_refused(capsys: pytest.CaptureFixture[str]) -> None:
    """A port that was bound and closed exits 1: nothing is listening on it."""
    with _listener() as server:
        port = _port(server)
    That(bepprobe.main(["probe", f"127.0.0.1:{port}"])).equals(bepprobe.REFUSED)
    Having(capsys.readouterr().out).contains("REFUSED (stated on the command line)")


def test_a_name_that_cannot_resolve_is_unreachable_not_refused(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Any other socket error exits 2 and says the route, not the listener, is the subject."""
    That(bepprobe.main(["probe", "256.256.256.256:1"])).equals(bepprobe.UNREACHABLE)
    said = capsys.readouterr().out
    Having(said).contains("UNREACHABLE (stated on the command line)")
    Having(said).contains("not a refusal; the route is the subject")


def test_the_directory_address_is_the_one_probed_when_none_is_stated(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """With no argument the probe asks the directory, then connects to what it answered."""
    with _listener() as server:
        port = _port(server)
        query = _answering(tmp_path, f"{{'host': '127.0.0.1', 'port': {port}}}")
        That(bepprobe.main(["probe"], query)).equals(bepprobe.ACCEPTS)
    Having(capsys.readouterr().out).contains("ACCEPTS (from luthen's endpoint directory)")


def test_a_directory_that_cannot_answer_is_unmeasured_and_names_why(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """With no argument and no answer the exit is 3, the reason is printed, never a refusal."""
    query = _answering(tmp_path, "None", _FAILED)
    That(bepprobe.main(["probe"], query)).equals(bepprobe.UNMEASURED)
    said = capsys.readouterr().out
    Having(said).contains("BEP sink UNMEASURED")
    Having(said).contains(f"the query exited {_FAILED}")
    Having(said).lacks("REFUSED")
