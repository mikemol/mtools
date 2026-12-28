# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses of the shipper core: spool first, drain by name, keep what is refused, replay.

W1177. ⚑ THE FAKE INGEST IS A REAL HTTP SERVER (as in test_vlogsink), so the stream fields are read
from the query the server received. ⚑ THE REFUSING SERVER AND THE UNRESOLVED NAME ARE THE CONTROLS,
and a SECOND `drain_all` after the endpoint "comes back" is the restart: the replay is read from
the spool directory, not from state held by the first call.
"""

from __future__ import annotations

import http.server
import json
import socket
import threading
from contextlib import contextmanager
from typing import TYPE_CHECKING, cast

import pytest
from mikemol.expect import Having, That, holds

from mikemol.hooks import vlogrecord, vlogship

if TYPE_CHECKING:
    from collections.abc import Iterator, Sequence
    from pathlib import Path

_ACCEPTED = 204
_REFUSED = 503
_NOW = "2026-10-14T00:00:00.000000Z"
_TWO = 2
# ⚑ THE FAKE BINDS AN ADDRESS, NOT A NAME, and the client is handed the address and port it reports
# back (W4158): a name is resolved a second time by the client, which may pick the other family.
_LOOPBACK = "127.0.0.1"
_STREAMS = {"tool": "commit", "repo": "mtools"}
Doc = dict[str, object]


class _Server(http.server.ThreadingHTTPServer):
    """A fake ingest: records each POST and answers with a status that can change."""

    def __init__(self, status: int) -> None:
        super().__init__((_LOOPBACK, 0), _Ingest)
        self.status = status
        self.seen: list[tuple[str, bytes]] = []


class _Ingest(http.server.BaseHTTPRequestHandler):
    """Record what arrived and answer with the server's current status."""

    def do_POST(self) -> None:
        server = cast("_Server", self.server)
        body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        server.seen.append((self.path, body))
        self.send_response(server.status)
        self.end_headers()

    def log_message(self, fmt: str, *args: object) -> None:
        """Say nothing: the server's record is `seen`."""


@contextmanager
def _serving(status: int) -> Iterator[_Server]:
    """Serve on a kernel-chosen loopback port until the block ends.

    Yields:
        the running fake ingest.

    """
    server = _Server(status)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def _doc(line: str) -> Doc:
    return cast("Doc", json.loads(line))


def _config(
    tmp_path: Path, address: Sequence[object] | None = None, max_lines: int = 1000
) -> vlogship.Config:
    """Build a config whose resolver prints the fake's base URL (or nothing, with no address).

    `address` is the server's own `server_address`: its host and port are put in the URL as bound.

    Returns:
        the config.

    """
    answer = f"http://{address[0]!s}:{address[1]}" if address is not None else ""
    template = ("resolve-fake", "{name}", answer)
    return vlogship.Config(tmp_path / "spool", "logs", template, max_lines, 1 << 20)


def _resolver(argv: Sequence[str]) -> tuple[int, str]:
    """Answer like a resolver: the last argument is what it prints.

    Returns:
        status 0 and that text.

    """
    return 0, argv[-1]


def _ship(config: vlogship.Config, lines: list[str], streams: dict[str, str] | None = None) -> None:
    vlogship.ship(lines, streams or _STREAMS, vlogrecord.FieldMap(), config, lambda: _NOW)


def test_lines_are_spooled_to_a_file_named_for_the_sorted_stream_keys(tmp_path: Path) -> None:
    """Two key sets make two spools; blank lines are skipped; fields and streams are kept."""
    config = _config(tmp_path)
    _ship(config, ['{"message": "a", "sha": "1"}', "", "plain text"])
    _ship(config, ['{"message": "b"}'], {"zone": "x"})
    names = sorted(p.name for p in (tmp_path / "spool").glob("vlog-*.spool"))
    That(names).equals(
        sorted([vlogship.spool_name(["repo", "tool"]), vlogship.spool_name(["zone"])])
    )
    first = (tmp_path / "spool" / vlogship.spool_name(["tool", "repo"])).read_text(encoding="utf-8")
    records = [_doc(line) for line in first.splitlines()]
    That([r["_msg"] for r in records]).equals(["a", "plain text"])
    That(records[0]["sha"]).equals("1")
    That(records[1]["parse_failure"]).equals("not-json")
    That(records[0]["repo"]).equals("mtools")


def test_a_drain_posts_each_spool_with_its_own_stream_fields_and_empties_it(
    tmp_path: Path,
) -> None:
    """The query carries the keys read back from the file name; nothing is left."""
    with _serving(_ACCEPTED) as server:
        config = _config(tmp_path, server.server_address)
        _ship(config, ['{"message": "a"}', '{"message": "b"}'])
        got = vlogship.drain_all(config, resolver=_resolver)
    That((got.sent, got.left, got.reason)).equals((_TWO, 0, ""))
    path, body = server.seen[0]
    Having(path).contains("_stream_fields=repo,tool")
    That([_doc(line)["_msg"] for line in body.decode().splitlines()]).equals(["a", "b"])


def test_a_refusing_ingest_leaves_the_spool_and_a_restart_replays_it_in_order(
    tmp_path: Path,
) -> None:
    """503: nothing is lost and the reason names the status; the next drain sends it all."""
    with _serving(_REFUSED) as server:
        config = _config(tmp_path, server.server_address)
        _ship(config, ['{"message": "a"}', '{"message": "b"}'])
        refused = vlogship.drain_all(config, resolver=_resolver)
        That((refused.sent, refused.left)).equals((0, _TWO))
        Having(refused.reason).contains(str(_REFUSED))
        server.status = _ACCEPTED
        replayed = vlogship.drain_all(config, resolver=_resolver)
    That((replayed.sent, replayed.left)).equals((_TWO, 0))
    last_body = server.seen[-1][1].decode().splitlines()
    That([_doc(line)["_msg"] for line in last_body]).equals(["a", "b"])


def test_a_listener_on_the_same_port_of_the_other_loopback_family_cannot_answer(
    tmp_path: Path,
) -> None:
    """A listener on ::1 at the fake's port never answers: the client dials the bound address.

    ⚑ W4158: the fake bound IPv4 and the client dialled `localhost`, which tries ::1 first, so
    whatever else listened on that port number on ::1 (a Go h2c server did, in a gate run) answered
    in its place and the 503 never arrived.
    """
    with _serving(_REFUSED) as server:
        port = server.server_address[1]
        foreign = socket.socket(socket.AF_INET6, socket.SOCK_STREAM)
        try:
            foreign.bind(("::1", port))
        except OSError:
            foreign.close()
            pytest.skip("no IPv6 loopback listener can take the fake's port")
        foreign.listen()
        answering = threading.Thread(target=_garble, args=(foreign,))
        answering.start()
        try:
            config = _config(tmp_path, server.server_address)
            _ship(config, ['{"message": "a"}'])
            refused = vlogship.drain_all(config, resolver=_resolver)
        finally:
            foreign.shutdown(socket.SHUT_RDWR)
            foreign.close()
            answering.join()
    Having(refused.reason).contains(str(_REFUSED))


def _garble(listener: socket.socket) -> None:
    """Answer the first connection with an HTTP/2 SETTINGS frame, as a foreign server would."""
    try:
        peer, _ = listener.accept()
    except OSError:
        return
    with peer:
        peer.sendall(b"\x00\x00\x12\x04\x00\x00\x00\x00\x00")


def test_no_service_or_an_unresolved_name_leaves_the_spool_and_says_no_destination(
    tmp_path: Path,
) -> None:
    """The caller named nothing, then the resolver gave nothing: both keep every line."""
    unnamed = vlogship.Config(tmp_path / "spool", None, (), 1000, 1 << 20)
    _ship(unnamed, ['{"message": "a"}'])
    first = vlogship.drain_all(unnamed, resolver=_resolver)
    That((first.sent, first.left)).equals((0, 1))
    Having(first.reason).contains("no destination")
    blank = _config(tmp_path)
    second = vlogship.drain_all(blank, resolver=_resolver)
    That((second.sent, second.left)).equals((0, 1))
    Having(second.reason).contains("no destination")


def _holding(tmp_path: Path, max_lines: int) -> vlogship.Config:
    """Build a config whose spool holds at most `max_lines` and whose policy is `hold`.

    Returns:
        the config.

    """
    return vlogship.Config(tmp_path / "spool", None, (), max_lines, 1 << 20, "hold")


def _held(config: vlogship.Config, lines: list[str]) -> vlogship.Shipped:
    return vlogship.ship(lines, _STREAMS, vlogrecord.FieldMap(), config, lambda: _NOW)


def test_hold_spools_what_fits_reports_the_rest_and_counts_input_lines_consumed(
    tmp_path: Path,
) -> None:
    """Five lines with a blank, room for two: a and b go, c and d are held, three were consumed."""
    got = _held(_holding(tmp_path, _TWO), ["a", "", "b", "c", "d"])
    That((got.spooled, got.dropped, got.held, got.consumed)).equals((_TWO, 0, _TWO, 3))
    spool = vlogship.spool_for(_holding(tmp_path, _TWO), list(_STREAMS))
    kept: list[str] = []

    def take(lines: list[str]) -> bool:
        kept.extend(lines)
        return True

    spool.drain(take)
    That([_doc(line)["_msg"] for line in kept]).equals(["a", "b"])


def _source_config(tmp_path: Path, source: str, cap: int) -> vlogship.Config:
    """Build a hold-policy config for one source whose own cap is `cap` lines.

    Returns:
        the config.

    """
    return vlogship.Config(tmp_path / "spool", None, (), cap, 1 << 20, "hold", source)


def _ship_source(
    config: vlogship.Config, lines: list[str], streams: dict[str, str]
) -> vlogship.Shipped:
    return vlogship.ship(lines, streams, vlogrecord.FieldMap(), config, lambda: _NOW)


def test_a_volume_source_at_its_cap_does_not_starve_a_small_one(tmp_path: Path) -> None:
    """W1213: each source has its own spool file, so one filling its cap leaves the other room.

    ⚑ BEFORE: the file was named for the stream KEYS only, so two sources that stream the same keys
    (a `stream` and a `file` field) shared one file and one ceiling; the volume source filled it.
    """
    cap, flood_lines = _TWO + 1, _TWO * 5
    streams = {"stream": "volume", "file": "/x"}
    big = _source_config(tmp_path, "volume", cap)
    small = _source_config(tmp_path, "small", cap)
    flood = _ship_source(big, [f"l{n}" for n in range(flood_lines)], streams)
    few = _ship_source(small, ["a", "b"], {**streams, "stream": "small"})
    That((flood.spooled, flood.held)).equals((cap, flood_lines - cap))
    That((few.spooled, few.held)).equals((_TWO, 0))
    names = sorted(p.name for p in (tmp_path / "spool").glob("vlog-*.spool"))
    That(names).equals(
        sorted(
            [
                vlogship.spool_name(list(streams), "volume"),
                vlogship.spool_name(list(streams), "small"),
            ]
        )
    )


def test_the_source_is_in_the_name_but_not_in_the_keys(tmp_path: Path) -> None:
    """`keys_of` reads the keys back whatever the source, and an `@` in a name stays a name."""
    plain = vlogship.spool_name(["tool", "repo"])
    named = vlogship.spool_name(["tool", "repo"], "a@b,c")
    That(plain).not_equals(named)
    holds(vlogship.keys_of(named) == ["repo", "tool"] == vlogship.keys_of(plain))
    That(named.count("@")).equals(1)
    opened = vlogship.spool_for(_source_config(tmp_path, "a@b,c", 1), ["repo"])
    That(opened.path.name.count("@")).equals(1)


def test_hold_with_room_for_everything_consumes_every_input_line(tmp_path: Path) -> None:
    """The control: nothing is held, and a trailing blank line counts as consumed."""
    got = _held(_holding(tmp_path, 10), ["a", "b", ""])
    That((got.spooled, got.held, got.consumed)).equals((_TWO, 0, _TWO + 1))


def test_hold_into_a_full_spool_consumes_nothing(tmp_path: Path) -> None:
    """No room at all: nothing spooled, everything held, zero lines consumed, no gap record."""
    config = _holding(tmp_path, 1)
    _held(config, ["first"])
    got = _held(config, ["x", "y"])
    That((got.spooled, got.held, got.consumed, got.dropped)).equals((0, _TWO, 0, 0))


def test_a_ceiling_that_dropped_lines_is_itself_recorded(tmp_path: Path) -> None:
    """Four lines into a spool of two: two are dropped and one record says how many, once."""
    config = _config(tmp_path, max_lines=_TWO + 1)
    shipped = vlogship.ship(
        ["1", "2", "3", "4"], _STREAMS, vlogrecord.FieldMap(), config, lambda: _NOW
    )
    That(shipped.dropped).equals(1)
    spool = vlogship.spool_for(config, list(_STREAMS))
    kept: list[str] = []

    def take(lines: list[str]) -> bool:
        kept.extend(lines)
        return True

    spool.drain(take)
    gap = [d for d in (_doc(line) for line in kept) if "dropped" in d]
    That(len(gap)).equals(1)
    That(gap[0]["dropped"]).equals(1)
    That(gap[0]["repo"]).equals("mtools")
