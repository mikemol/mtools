# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for the metric builder: what goes on the wire is what luthen's receiver reads (W1410).

⚑ EVERY CHECK ROUND-TRIPS THROUGH THE WIRE: the request is serialised to protobuf bytes, parsed back
by the same published wheel and read as its canonical JSON mapping, so a field the builder forgot to
set is missing there. (protobuf's int64 fields print as strings in that mapping: a value of 3 reads
"3".) The controls are the distinctions a receiver acts on: an up-down counter is a NON-monotonic
cumulative sum (not a gauge), an int reads as `asInt` and a float as `asDouble`, a bool stays a
bool, and the four resource attributes are present.
"""

from __future__ import annotations

import socket
from typing import cast

from google.protobuf.json_format import MessageToDict
from mikemol.expect import Having, That
from opentelemetry.proto.collector.metrics.v1.metrics_service_pb2 import ExportMetricsServiceRequest

from mikemol.otlp import metrics

RESOURCE = metrics.Resource("mikemol-commit", "mtools", "host-1", "0.1.0")
NOW = 1_760_000_000_000_000_000
HALF = 0.5
Doc = dict[str, object]


def _wire(request: ExportMetricsServiceRequest) -> Doc:
    return MessageToDict(ExportMetricsServiceRequest.FromString(request.SerializeToString()))


def _metric(doc: Doc) -> Doc:
    resource = cast("list[Doc]", doc["resourceMetrics"])[0]
    scope = cast("list[Doc]", resource["scopeMetrics"])[0]
    return cast("list[Doc]", scope["metrics"])[0]


def _point(metric: Doc, kind: str) -> Doc:
    return cast("list[Doc]", cast("Doc", metric[kind])["dataPoints"])[0]


def _pairs(attrs: object) -> list[tuple[str, object]]:
    return [(str(a["key"]), a["value"]) for a in cast("list[Doc]", attrs)]


def test_the_host_name_comes_from_the_machine_not_a_literal() -> None:
    """The control: resource_here reads the host's own name, so the stream key matches luthen's."""
    here = metrics.resource_here("svc", "mtools", "abc123")
    That(here.host_name).equals(socket.gethostname())
    That((here.service_name, here.service_namespace, here.service_version)).equals(
        ("svc", "mtools", "abc123")
    )


def test_a_gauge_carries_its_name_unit_time_value_and_labels() -> None:
    """The parsed gauge has the series name, the unit, the point's time, an int value and labels."""
    sample = metrics.Sample("mikemol.commit.depth", 3, NOW, {"repo": "mtools"}, "{commit}")
    metric = _metric(_wire(metrics.gauge(RESOURCE, sample)))
    That((metric["name"], metric["unit"])).equals(("mikemol.commit.depth", "{commit}"))
    point = _point(metric, "gauge")
    That((point["asInt"], point["timeUnixNano"])).equals(("3", str(NOW)))
    That(_pairs(point["attributes"])).equals([("repo", {"stringValue": "mtools"})])


def test_the_four_resource_attributes_are_on_the_wire() -> None:
    """The receiver attributes a series by these; all four arrive, in key order."""
    doc = _wire(metrics.gauge(RESOURCE, metrics.Sample("m", 1, NOW)))
    resource = cast("Doc", cast("list[Doc]", doc["resourceMetrics"])[0]["resource"])
    keys = [key for key, _ in _pairs(resource["attributes"])]
    That(keys).equals(["host.name", "service.name", "service.namespace", "service.version"])


def test_an_up_down_counter_is_a_non_monotonic_cumulative_sum_not_a_gauge() -> None:
    """The control: a counter that can fall must not be sent as monotonic or as a gauge."""
    sample = metrics.Sample("mikemol.commit.inflight", 2, NOW)
    metric = _metric(_wire(metrics.updown_counter(RESOURCE, sample)))
    Having(metric).contains("sum")
    Having(metric).lacks("gauge")
    total = cast("Doc", metric["sum"])
    That(total["aggregationTemporality"]).equals("AGGREGATION_TEMPORALITY_CUMULATIVE")
    Having(total).lacks("isMonotonic")


def test_an_int_is_as_int_a_float_is_as_double_and_a_bool_label_stays_a_bool() -> None:
    """Number kinds are not blurred, and True is not sent as 1."""
    whole = _point(_metric(_wire(metrics.gauge(RESOURCE, metrics.Sample("m", 4, NOW)))), "gauge")
    Having(whole).contains("asInt")
    Having(whole).lacks("asDouble")
    sample = metrics.Sample("m", HALF, NOW, {"ok": True})
    part = _point(_metric(_wire(metrics.gauge(RESOURCE, sample))), "gauge")
    Having(part).lacks("asInt")
    That(str(part["asDouble"])).equals(str(HALF))
    That(_pairs(part["attributes"])).equals([("ok", {"boolValue": True})])


def test_a_described_sample_carries_description_unit_and_facts_on_the_wire() -> None:
    """W1961: description and unit are the Metric's own fields, the facts its point attributes."""
    sample = metrics.Sample(
        "m.x",
        1,
        NOW,
        {"repo": "mtools"},
        unit="1",
        description="a count",
        freshness_class="event_driven",
        freshness_companion="m.alive",
        owner="mtools:W1961",
    )
    expected: list[tuple[str, object]] = [
        ("mikemol.freshness_class", {"stringValue": "event_driven"}),
        ("mikemol.freshness_companion", {"stringValue": "m.alive"}),
        ("mikemol.owner", {"stringValue": "mtools:W1961"}),
        ("repo", {"stringValue": "mtools"}),
    ]
    for built, kind in (
        (metrics.gauge(RESOURCE, sample), "gauge"),
        (metrics.gauges(RESOURCE, [sample]), "gauge"),
        (metrics.updown_counter(RESOURCE, sample), "sum"),
    ):
        metric = _metric(_wire(built))
        That((metric["description"], metric["unit"])).equals(("a count", "1"))
        That(_pairs(_point(metric, kind)["attributes"])).equals(expected)
        Having(metric).lacks("metadata")


def test_a_sample_that_declares_nothing_puts_nothing_extra_on_the_wire() -> None:
    """The control: no description and only its own labels, so existing emitters are unchanged."""
    bare = _metric(_wire(metrics.gauge(RESOURCE, metrics.Sample("m.y", 1, NOW, {"repo": "r"}))))
    Having(bare).lacks("description")
    Having(bare).lacks("metadata")
    That(_pairs(_point(bare, "gauge")["attributes"])).equals([("repo", {"stringValue": "r"})])
