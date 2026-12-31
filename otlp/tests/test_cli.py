# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `mikemol-otlp log`: stdin lines arrive as OTLP records with the nonce (W1418).

⚑ THE ENDPOINT IS A PLANTED LOOPBACK SERVER; each request it records is parsed back by the same
published wheel, so what the CLI built is what was read. The controls are the refusals: no URL and
a malformed `--field` are exit 2 with nothing sent, blank lines are skipped, and an unreachable
endpoint is exit 1 with the reason and how many records were sent before it.
"""

from __future__ import annotations

import io
import json
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import TYPE_CHECKING, cast

from google.protobuf.json_format import MessageToDict
from mikemol.expect import Having, That
from opentelemetry.proto.collector.logs.v1.logs_service_pb2 import ExportLogsServiceRequest

from mikemol.otlp import cli, endpoints, sender

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    import pytest

Doc = dict[str, object]
Bodies = list[bytes]
_USAGE = 2
_FAILED = 1
_TWO = 2


@contextmanager
def _endpoint() -> Iterator[tuple[str, Bodies]]:
    # A one-purpose local receiver that records each POST body and answers 204.
    bodies: Bodies = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            bodies.append(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
            self.send_response(204)
            self.end_headers()

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}{sender.LOGS_PATH}", bodies
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def _record(body: bytes) -> Doc:
    doc = MessageToDict(ExportLogsServiceRequest.FromString(body))
    resource = cast("list[Doc]", doc["resourceLogs"])[0]
    scope = cast("list[Doc]", resource["scopeLogs"])[0]
    return cast("list[Doc]", scope["logRecords"])[0]


def _attrs(record: Doc) -> dict[str, object]:
    return {str(a["key"]): a["value"] for a in cast("list[Doc]", record["attributes"])}


def test_each_non_blank_line_arrives_with_its_fields_severity_and_one_shared_nonce(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Two lines and a blank: two records, the same nonce, the field and the severity text."""
    argv = ["log", "--service", "svc", "--namespace", "mtools", "--field", "sha=abc"]
    with _endpoint() as (url, bodies):
        code = cli.main([*argv, "--url", url, "--severity", "WARN"], io.StringIO("one\n\ntwo\n"))
    That(code).equals(cli.EXIT_SENT)
    records = [_record(b) for b in bodies]
    That([cast("Doc", r["body"])["stringValue"] for r in records]).equals(["one", "two"])
    first, second = (_attrs(r) for r in records)
    That(first["otlp_log_nonce"]).equals(second["otlp_log_nonce"])
    That(first["sha"]).equals({"stringValue": "abc"})
    That(records[0]["severityText"]).equals("WARN")
    Having(capsys.readouterr().out).contains(
        f"nonce={cast('Doc', first['otlp_log_nonce'])['stringValue']}"
    )


def test_no_url_and_a_malformed_field_are_usage_refusals_that_send_nothing(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The control: exit 2 for a missing URL and for a `--field` with no `=`; nothing is sent."""
    monkeypatch.delenv(cli.URL_ENV, raising=False)
    # ⚑ HERMETIC AGAINST THE HOST (found 2026-10-17): with MIKEMOL_ENDPOINTS in the caller's
    # environment this test resolved the real logs store, SENT a record to it and failed.
    # ⚑ AND AGAINST THE HOST'S FILE (W1528, 2026-10-18): with the variable unset the resolver reads
    # $HOME/.config/mikemol/endpoints.json, so HOME is an empty directory here.
    monkeypatch.delenv(endpoints.ENV, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    base = ["log", "--service", "svc", "--namespace", "mtools"]
    That(cli.main(base, io.StringIO("x\n"))).equals(_USAGE)
    That(
        cli.main([*base, "--url", "http://127.0.0.1:1", "--field", "bad"], io.StringIO("x"))
    ).equals(_USAGE)
    Having(capsys.readouterr().err).contains("need --url")


def test_the_url_may_come_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """MIKEMOL_OTLP_LOGS_URL stands in for --url."""
    with _endpoint() as (url, bodies):
        monkeypatch.setenv(cli.URL_ENV, url)
        code = cli.main(["log", "--service", "s", "--namespace", "n"], io.StringIO("hello\n"))
    That((code, len(bodies))).equals((cli.EXIT_SENT, 1))


def test_the_standard_otel_logs_endpoint_routes_a_record_below_the_legacy_url(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """W1960: the logs variable is posted to as given, and MIKEMOL_OTLP_LOGS_URL still wins."""
    monkeypatch.delenv(endpoints.ENV, raising=False)
    monkeypatch.setenv("HOME", str(tmp_path))
    argv = ["log", "--service", "s", "--namespace", "n"]
    with _endpoint() as (url, bodies):
        monkeypatch.delenv(cli.URL_ENV, raising=False)
        monkeypatch.setenv("OTEL_EXPORTER_OTLP_LOGS_ENDPOINT", url)
        That(cli.main(argv, io.StringIO("by the standard variable\n"))).equals(cli.EXIT_SENT)
        That(len(bodies)).equals(1)
        monkeypatch.setenv("OTEL_EXPORTER_OTLP_LOGS_ENDPOINT", "http://127.0.0.1:1")
        monkeypatch.setenv(cli.URL_ENV, url)
        That(cli.main(argv, io.StringIO("legacy url wins\n"))).equals(cli.EXIT_SENT)
        That(len(bodies)).equals(_TWO)


def _publish(path: Path, base: str) -> None:
    # The host's endpoints file with the one name this CLI resolves.
    doc: dict[str, str] = {"victorialogs-http": base}
    path.write_text(json.dumps(doc), encoding="utf-8")


def test_the_named_endpoint_resolves_through_the_hosts_file_and_the_full_url_still_wins(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Luthen's route: MIKEMOL_ENDPOINTS names the base and the path is appended; a URL wins."""
    with _endpoint() as (url, bodies):
        base = url.removesuffix(sender.LOGS_PATH)
        names = tmp_path / "endpoints.json"
        _publish(names, base)
        monkeypatch.delenv(cli.URL_ENV, raising=False)
        monkeypatch.setenv(endpoints.ENV, str(names))
        argv = ["log", "--service", "s", "--namespace", "n"]
        That(cli.main(argv, io.StringIO("by name\n"))).equals(cli.EXIT_SENT)
        That(len(bodies)).equals(1)
        _publish(names, "http://127.0.0.1:1")
        monkeypatch.setenv(cli.URL_ENV, url)
        That(cli.main(argv, io.StringIO("full url wins\n"))).equals(cli.EXIT_SENT)
        That(len(bodies)).equals(_TWO)


def test_a_protocol_other_than_http_protobuf_is_refused_before_anything_is_sent(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """W1960: the refusal names the variable; a signal's own setting overrides the general one."""
    for name in ("OTEL_EXPORTER_OTLP_PROTOCOL", "OTEL_EXPORTER_OTLP_LOGS_PROTOCOL"):
        monkeypatch.delenv(name, raising=False)
    with _endpoint() as (url, bodies):
        argv = ["log", "--service", "s", "--namespace", "n", "--url", url]
        monkeypatch.setenv("OTEL_EXPORTER_OTLP_PROTOCOL", "grpc")
        That(cli.main(argv, io.StringIO("x\n"))).equals(cli.EXIT_USAGE)
        That(bodies).equals([])
        Having(capsys.readouterr().err).contains("OTEL_EXPORTER_OTLP_PROTOCOL=grpc")

        monkeypatch.setenv("OTEL_EXPORTER_OTLP_LOGS_PROTOCOL", "http/protobuf")
        That(cli.main(argv, io.StringIO("the signal's own wins\n"))).equals(cli.EXIT_SENT)

        monkeypatch.setenv("OTEL_EXPORTER_OTLP_PROTOCOL", "http/protobuf")
        monkeypatch.setenv("OTEL_EXPORTER_OTLP_LOGS_PROTOCOL", "http/json")
        That(cli.main(argv, io.StringIO("x\n"))).equals(cli.EXIT_USAGE)
        Having(capsys.readouterr().err).contains("OTEL_EXPORTER_OTLP_LOGS_PROTOCOL=http/json")
    That(len(bodies)).equals(1)


def test_every_exporting_verb_refuses_its_own_signals_protocol_setting(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """W1960: trace, metric and metrics each honour their own signal's variable."""
    cases: tuple[tuple[str, str, tuple[str, ...]], ...] = (
        ("trace", "TRACES", ("--name", "x")),
        ("metric", "METRICS", ("--name", "m", "--value", "1")),
        ("metrics", "METRICS", ()),
    )
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_PROTOCOL", raising=False)
    for _, signal, _ in cases:
        monkeypatch.delenv(f"OTEL_EXPORTER_OTLP_{signal}_PROTOCOL", raising=False)
    with _endpoint() as (url, bodies):
        base = url.removesuffix(sender.LOGS_PATH)
        for verb, signal, extra in cases:
            name = f"OTEL_EXPORTER_OTLP_{signal}_PROTOCOL"
            argv = [verb, "--service", "s", "--namespace", "n", "--url", base, *extra]
            monkeypatch.setattr("sys.stdin", io.StringIO('{"name": "m", "value": 1}\n'))
            with monkeypatch.context() as scoped:
                scoped.setenv(name, "grpc")
                That(cli.main(argv)).equals(cli.EXIT_USAGE, verb)
            Having(capsys.readouterr().err).contains(f"{name}=grpc", verb)
    That(bodies).equals([])


def test_an_unreachable_endpoint_is_exit_one_naming_the_reason_and_the_count_sent(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A closed port fails the first line: exit 1, `0 sent before it`, the cause on stderr."""
    with _endpoint() as (url, _):
        pass
    code = cli.main(["log", "--service", "s", "--namespace", "n", "--url", url], io.StringIO("x\n"))
    That(code).equals(_FAILED)
    Having(capsys.readouterr().err).contains("0 sent before it")


def _speaker(body: bytes) -> dict[str, str]:
    # The service.* resource attributes of one sent log request, by key.
    doc = MessageToDict(ExportLogsServiceRequest.FromString(body))
    resource = cast("Doc", cast("list[Doc]", doc["resourceLogs"])[0]["resource"])
    pairs = cast("list[Doc]", resource["attributes"])
    return {
        str(a["key"]): str(cast("Doc", a["value"])["stringValue"])
        for a in pairs
        if str(a["key"]).startswith("service.")
    }


def test_the_standard_resource_variables_fill_the_speaker_and_a_flag_wins(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """W1960: the standard variables name who speaks, and each flag beats them."""
    monkeypatch.delenv(cli.URL_ENV, raising=False)
    monkeypatch.setenv("OTEL_SERVICE_NAME", "from-env")
    monkeypatch.setenv("OTEL_RESOURCE_ATTRIBUTES", "service.namespace=repo%2Fx,service.version=v9")
    with _endpoint() as (url, bodies):
        That(cli.main(["log", "--url", url], io.StringIO("a\n"))).equals(cli.EXIT_SENT)
        flagged = ["log", "--url", url, "--service", "flag", "--namespace", "flagns"]
        That(cli.main(flagged, io.StringIO("b\n"))).equals(cli.EXIT_SENT)
    first, second = (_speaker(b) for b in bodies)
    That(first).equals(
        {"service.name": "from-env", "service.namespace": "repo/x", "service.version": "v9"}
    )
    That(second).equals(
        {"service.name": "flag", "service.namespace": "flagns", "service.version": "v9"}
    )


def test_no_flag_and_no_standard_variable_is_a_usage_refusal_naming_both(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """W1960: a missing service or namespace names the flag and the variable; nothing is sent."""
    for name in ("OTEL_SERVICE_NAME", "OTEL_RESOURCE_ATTRIBUTES"):
        monkeypatch.delenv(name, raising=False)
    with _endpoint() as (url, bodies):
        That(cli.main(["log", "--url", url, "--namespace", "n"], io.StringIO("x\n"))).equals(_USAGE)
        That(cli.main(["log", "--url", url, "--service", "s"], io.StringIO("x\n"))).equals(_USAGE)
    err = capsys.readouterr().err
    Having(err).contains("need --service or OTEL_SERVICE_NAME")
    Having(err).contains("need --namespace or service.namespace in OTEL_RESOURCE_ATTRIBUTES")
    That(bodies).equals([])
