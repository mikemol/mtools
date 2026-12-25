# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `mikemol-otlp metric`: one sample out, of the kind asked (W1445).

⚑ A PLANTED LOCAL STORE, NOT LUTHEN'S: it records each POST, so the path, the protobuf body and the
kind of metric are read back through the same wheel. Whether the live vmsingle agrees is a witness
that needs the cluster and is not claimed here. The controls: a gauge must NOT arrive as a sum (a
reader that rates it would be wrong), an up-down must arrive as a non-monotonic sum, a store that
refuses is exit 1, and no destination is a usage refusal.
"""

from __future__ import annotations

import io
import sys
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import TYPE_CHECKING, cast

from google.protobuf.json_format import MessageToDict
from mikemol.expect import Having, That, holds, needed
from opentelemetry.proto.collector.metrics.v1.metrics_service_pb2 import (
    ExportMetricsServiceRequest,
)

from mikemol.otlp import cli, endpoints, metriccmd, sender

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path

    import pytest

Doc = dict[str, object]
ACCEPTED = 200
REFUSED = 500


@contextmanager
def _store(status: int = ACCEPTED) -> Iterator[tuple[str, list[tuple[str, bytes]]]]:
    posts: list[tuple[str, bytes]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
            posts.append((self.path, body))
            self.send_response(status)
            self.end_headers()

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", posts
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def _argv(base: str, *extra: str) -> list[str]:
    who = ["--service", "mikemol-commit", "--namespace", "mtools"]
    return ["metric", "--url", base, *who, "--name", "mikemol.commit.queued", *extra]


def _metric(body: bytes) -> Doc:
    doc = MessageToDict(ExportMetricsServiceRequest.FromString(body))
    resource = cast("list[Doc]", doc["resourceMetrics"])[0]
    scope = cast("list[Doc]", resource["scopeMetrics"])[0]
    return cast("list[Doc]", scope["metrics"])[0]


def test_a_gauge_is_posted_to_the_metrics_path_as_a_gauge(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The default kind: the path is luthen's, the metric is a gauge with the value and labels."""
    with _store() as (base, posts):
        argv = _argv(base, "--value", "3", "--field", "repo=mtools")
        That(cli.main(argv)).equals(metriccmd.EXIT_SENT)
    path, body = posts[0]
    That(path).equals(sender.METRICS_PATH)
    sent = _metric(body)
    That(sent["name"]).equals("mikemol.commit.queued")
    Having(sent).contains("gauge")
    Having(sent).lacks("sum")
    point = cast("list[Doc]", cast("Doc", sent["gauge"])["dataPoints"])[0]
    That(point["asInt"]).equals("3")
    Having(capsys.readouterr().out).contains("sent gauge mikemol.commit.queued=3")


def test_an_up_down_sample_arrives_as_a_non_monotonic_sum() -> None:
    """The other kind: a cumulative sum that is allowed to fall."""
    with _store() as (base, posts):
        That(cli.main(_argv(base, "--value", "2", "--kind", "updown"))).equals(metriccmd.EXIT_SENT)
    total = cast("Doc", _metric(posts[0][1])["sum"])
    holds(total.get("isMonotonic", False) is False)
    That(total["aggregationTemporality"]).equals("AGGREGATION_TEMPORALITY_CUMULATIVE")


def test_a_description_rides_on_the_metric_for_both_kinds_and_is_absent_without_the_flag() -> None:
    """W2227: `--description` is the OTLP Metric's own field, on a gauge and on an up-down sum."""
    for kind in ("gauge", "updown"):
        with _store() as (base, posts):
            argv = _argv(base, "--value", "1", "--kind", kind, "--description", "queued commits")
            That(cli.main(argv)).equals(metriccmd.EXIT_SENT)
        That(_metric(posts[0][1])["description"]).equals("queued commits")
    with _store() as (base, posts):
        That(cli.main(_argv(base, "--value", "1"))).equals(metriccmd.EXIT_SENT)
    Having(_metric(posts[0][1])).lacks("description")


def test_a_fractional_value_stays_a_double() -> None:
    """2.5 is not rounded to 2: it arrives as a double point."""
    with _store() as (base, posts):
        That(cli.main(_argv(base, "--value", "2.5"))).equals(metriccmd.EXIT_SENT)
    point = cast("list[Doc]", cast("Doc", _metric(posts[0][1])["gauge"])["dataPoints"])[0]
    Having(point).lacks("asInt")
    That(str(point["asDouble"])).equals("2.5")


def test_a_store_that_refuses_the_sample_is_a_failed_send(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A 500 is exit 1 naming the status."""
    with _store(REFUSED) as (base, _):
        That(cli.main(_argv(base, "--value", "1"))).equals(metriccmd.EXIT_FAILED)
    Having(capsys.readouterr().err).contains("500")


def test_no_destination_is_a_usage_refusal(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """With no --url and no endpoints file the command refuses, naming the endpoint."""
    monkeypatch.delenv("MIKEMOL_ENDPOINTS", raising=False)
    # The resolver falls back to $HOME/.config/mikemol/endpoints.json (W1528): an empty HOME.
    monkeypatch.setenv("HOME", str(tmp_path))
    argv = ["metric", "--service", "s", "--namespace", "n", "--name", "x", "--value", "1"]
    That(cli.main(argv)).equals(cli.EXIT_USAGE)
    Having(capsys.readouterr().err).contains(metriccmd.ENDPOINT)


_WHEN = 1_700_000_000_000_000_000
_BATCH = (
    f'{{"name": "mikemol.gate.target.cpu.seconds", "value": 63.1, "time_ns": {_WHEN}, '
    '"fields": {"target": "//hooks:mutants_1", "kind": "mutants"}}\n'
    f'{{"name": "mikemol.gate.target.wall.seconds", "value": 12, "time_ns": {_WHEN + 5}, '
    '"fields": {"target": "//hooks:mutants_1", "kind": "mutants"}}\n'
    f'{{"name": "mikemol.gate.target.cpu.seconds", "value": 4, "time_ns": {_WHEN + 9}, '
    '"fields": {"target": "//ratchet:mutants", "kind": "mutants"}}\n'
)
_THREE_POINTS = 3
_TWO_METRICS = 2


def _batch_argv(base: str) -> list[str]:
    return ["metrics", "--url", base, "--service", "mikemol-gate", "--namespace", "mtools"]


def _metrics(body: bytes) -> list[Doc]:
    doc = MessageToDict(ExportMetricsServiceRequest.FromString(body))
    resource = cast("list[Doc]", doc["resourceMetrics"])[0]
    scope = cast("list[Doc]", resource["scopeMetrics"])[0]
    return cast("list[Doc]", scope["metrics"])


def test_a_batch_is_one_post_with_a_metric_per_name_and_each_points_own_time(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """W1784: three samples, two names, one request; the times are the lines', not arrival."""
    monkeypatch.setattr(sys, "stdin", io.StringIO(_BATCH))
    with _store() as (base, posts):
        That(cli.main(_batch_argv(base))).equals(metriccmd.EXIT_SENT)
    That(len(posts)).equals(1)
    That(posts[0][0]).equals(sender.METRICS_PATH)
    sent = _metrics(posts[0][1])
    That(len(sent)).equals(_TWO_METRICS)
    cpu = next(m for m in sent if m["name"] == "mikemol.gate.target.cpu.seconds")
    points = cast("list[Doc]", cast("Doc", cpu["gauge"])["dataPoints"])
    That([p["timeUnixNano"] for p in points]).equals([str(_WHEN), str(_WHEN + 9)])
    counted = sum(len(cast("list[Doc]", cast("Doc", m["gauge"])["dataPoints"])) for m in sent)
    That(counted).equals(_THREE_POINTS)
    Having(capsys.readouterr().out).contains("sent 3 gauge samples")


def test_a_bad_line_refuses_the_whole_batch_and_names_it(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """All or nothing: nothing is posted, and the second line is the one named."""
    lines = _BATCH.splitlines()[0] + "\nnot json\n" + _BATCH.splitlines()[1] + "\n"
    monkeypatch.setattr(sys, "stdin", io.StringIO(lines))
    with _store() as (base, posts):
        That(cli.main(_batch_argv(base))).equals(metriccmd.EXIT_FAILED)
    holds(not posts)
    Having(capsys.readouterr().err).contains("line 2")


def test_a_line_without_a_time_is_stamped_with_the_arrival_time() -> None:
    """The default: `time_ns` absent means now, which the caller passes in."""
    samples, why = metriccmd.parse_batch(['{"name": "x", "value": 1}'], _WHEN)
    holds(not why)
    That(samples[0].time_ns).equals(_WHEN)


def test_a_boolean_a_string_value_and_a_non_object_are_not_samples() -> None:
    """The controls: True is not 1, a quoted number is not a number, a list is not a row."""
    for bad in ('{"name": "x", "value": true}', '{"name": "x", "value": "3"}', "[1, 2]"):
        samples, why = metriccmd.parse_batch([bad], _WHEN)
        holds(not samples)
        Having(why).contains("line 1")


def test_an_empty_batch_sends_nothing_and_succeeds(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Blank lines are skipped; nothing to send is a success with no POST."""
    monkeypatch.setattr(sys, "stdin", io.StringIO("\n\n"))
    with _store() as (base, posts):
        That(cli.main(_batch_argv(base))).equals(metriccmd.EXIT_SENT)
    holds(not posts)
    Having(capsys.readouterr().out).contains("sent 0 gauge samples")


def test_a_batch_row_may_describe_its_metric() -> None:
    """W1961: unit, description, freshness class, companion and owner are read from the row."""
    row = (
        '{"name": "m.x", "value": 1, "unit": "1", "description": "d", '
        '"freshness_class": "event_driven", "freshness_companion": "m.alive", '
        '"owner": "mtools:W1"}'
    )
    samples, why = metriccmd.parse_batch([row], 0)
    holds(not why)
    only = samples[0]
    That((only.unit, only.description, only.freshness_class)).equals(("1", "d", "event_driven"))
    That((only.freshness_companion, only.owner)).equals(("m.alive", "mtools:W1"))


def test_an_unusable_description_refuses_the_batch() -> None:
    """A number, an unknown class, an event-driven row with no companion, a companion alone."""
    base = '{"name": "m.x", "value": 1, '
    bad = (
        base + '"owner": 3}',
        base + '"freshness_class": "daily"}',
        base + '"freshness_class": "event_driven"}',
        base + '"freshness_class": "continuous", "freshness_companion": "m.alive"}',
        base + '"freshness_companion": "m.alive"}',
    )
    for line in bad:
        refused, reason = metriccmd.parse_batch([line], 0)
        That(refused).equals([])
        needed(reason)
    fine, why = metriccmd.parse_batch([base + '"freshness_class": "continuous"}'], 0)
    holds(not why)
    That(len(fine)).equals(1)


def test_the_standard_otel_endpoint_routes_a_metric_and_the_flag_still_wins(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """W1960: the signal variable is posted to as given, the general one gets /v1/metrics."""
    monkeypatch.delenv(endpoints.ENV, raising=False)
    who = ["--service", "mikemol-commit", "--namespace", "mtools", "--name", "m.x", "--value", "1"]
    with _store() as (base, posts):
        monkeypatch.setenv("OTEL_EXPORTER_OTLP_METRICS_ENDPOINT", base + "/custom/path")
        That(cli.main(["metric", *who])).equals(metriccmd.EXIT_SENT)
        monkeypatch.delenv("OTEL_EXPORTER_OTLP_METRICS_ENDPOINT")
        monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", base)
        That(cli.main(["metric", *who])).equals(metriccmd.EXIT_SENT)
        monkeypatch.setenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://127.0.0.1:1")
        That(cli.main(["metric", "--url", base, *who])).equals(metriccmd.EXIT_SENT)
    That([path for path, _body in posts]).equals(
        ["/custom/path", "/v1/metrics", sender.METRICS_PATH]
    )
