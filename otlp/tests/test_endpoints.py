# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for resolving a named endpoint through the host's file (W1418, luthen's request).

⚑ THE CONTROLS ARE EVERY WAY THE ANSWER IS "NONE": an unset variable, a missing file, a file that
is not a JSON object, an absent name and a value whose scheme is not http(s) all give None, never
an exception, and a `file:` value is never returned. The answered cases prove the resolver can say
yes, with the path joined to the base exactly once whatever the base ends with.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from mikemol.expect import That

from mikemol.otlp import endpoints

if TYPE_CHECKING:
    from pathlib import Path

NAME = "victorialogs-http"
PATH = "/insert/opentelemetry/v1/logs"


def _file(tmp_path: Path, doc: object) -> dict[str, str]:
    path = tmp_path / "endpoints.json"
    path.write_text(json.dumps(doc), encoding="utf-8")
    return {endpoints.ENV: str(path)}


def test_a_named_endpoint_resolves_to_its_base_and_joins_the_path_once(tmp_path: Path) -> None:
    """The base comes back as written; a trailing slash on it does not double the path's."""
    plain = _file(tmp_path, {NAME: "http://logs:9428"})
    That(endpoints.base_url(NAME, plain)).equals("http://logs:9428")
    That(endpoints.url_for(NAME, PATH, plain)).equals("http://logs:9428" + PATH)
    slashed = _file(tmp_path, {NAME: "http://logs:9428/"})
    That(endpoints.url_for(NAME, PATH, slashed)).equals("http://logs:9428" + PATH)


def test_every_way_of_not_knowing_is_none_not_an_exception(tmp_path: Path) -> None:
    """Unset variable, missing file, non-object file, absent name: all None."""
    That(endpoints.base_url(NAME, {})).is_same(None)
    That(endpoints.base_url(NAME, {endpoints.ENV: str(tmp_path / "absent.json")})).is_same(None)
    That(endpoints.base_url(NAME, _file(tmp_path, ["not", "an", "object"]))).is_same(None)
    That(endpoints.base_url(NAME, _file(tmp_path, {"other": "http://x"}))).is_same(None)
    That(endpoints.url_for(NAME, PATH, {})).is_same(None)


def test_a_file_scheme_or_a_non_string_value_is_refused(tmp_path: Path) -> None:
    """The control: a host-supplied file is data, so file: and a number never become a URL."""
    That(endpoints.base_url(NAME, _file(tmp_path, {NAME: "file:///etc/passwd"}))).is_same(None)
    That(endpoints.base_url(NAME, _file(tmp_path, {NAME: 9428}))).is_same(None)


def test_the_standard_otel_variables_give_a_signal_its_url_by_the_specs_precedence() -> None:
    """W1960: the signal variable is a complete URL, the general one a base plus the path."""
    both = {
        "OTEL_EXPORTER_OTLP_METRICS_ENDPOINT": "http://m:1/custom",
        "OTEL_EXPORTER_OTLP_ENDPOINT": "http://g:2/",
    }
    That(endpoints.otel_url("metrics", both)).equals("http://m:1/custom")
    That(endpoints.otel_url("logs", both)).equals("http://g:2/v1/logs")
    That(endpoints.otel_url("traces", {"OTEL_EXPORTER_OTLP_ENDPOINT": "http://g:2"})).equals(
        "http://g:2/v1/traces"
    )


def test_unset_or_blank_standard_variables_say_none() -> None:
    """The control: nothing set, or only whitespace, is not a route, so the store is asked."""
    That(endpoints.otel_url("metrics", {})).is_same(None)
    blank = {"OTEL_EXPORTER_OTLP_METRICS_ENDPOINT": "  ", "OTEL_EXPORTER_OTLP_ENDPOINT": ""}
    That(endpoints.otel_url("metrics", blank)).is_same(None)


def test_the_service_name_variable_beats_the_attribute_and_values_are_percent_decoded() -> None:
    """W1960: OTEL_SERVICE_NAME outranks service.name; values are decoded and trimmed."""
    env = {
        "OTEL_SERVICE_NAME": "named",
        "OTEL_RESOURCE_ATTRIBUTES": (
            "service.name=attr, service.namespace=a%2Fb ,service.version=1,x=y"
        ),
    }
    That(endpoints.resource_identity(env)).equals(
        {"service": "named", "namespace": "a/b", "version": "1"}
    )
    attributes_only = {"OTEL_RESOURCE_ATTRIBUTES": env["OTEL_RESOURCE_ATTRIBUTES"]}
    That(endpoints.resource_identity(attributes_only)["service"]).equals("attr")


def test_unset_blank_or_malformed_resource_variables_name_nobody() -> None:
    """W1960: no variable, blank ones and pairs with no `=` or key or value give nothing."""
    That(endpoints.resource_identity({})).equals({})
    blank = {
        "OTEL_SERVICE_NAME": "  ",
        "OTEL_RESOURCE_ATTRIBUTES": "noequals,=novalue,service.name=,",
    }
    That(endpoints.resource_identity(blank)).equals({})
