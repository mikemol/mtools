# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Resolve a NAMED endpoint to a URL through the host's own file (W1418; luthen's request).

⚑⚑ NO ADDRESS IS IN MTOOLS. `MIKEMOL_ENDPOINTS` names a JSON file `{"victorialogs-http":
"http://host:port"}` that the host writes (luthen-observability's `user/published_endpoints.json`),
so a port change moves the file and nothing here.

⚑ THE RESOLVER IS SHARED (W1419): `base_url` is `mikemol.endpoints.resolve.base_url`, the one body
that this module and `fence.reading.endpoint_url` (W919) each carried before. Fence keeps its own
copy because it declares no runtime dependencies on purpose (MODULE.bazel), and a parity test pins
the two together.
"""

from collections.abc import Mapping
from urllib.parse import unquote

from mikemol.endpoints.resolve import ENV, base_url

__all__ = ["ENV", "base_url", "otel_url", "resource_identity", "url_for"]

_SIGNAL_PATHS = {"metrics": "/v1/metrics", "logs": "/v1/logs", "traces": "/v1/traces"}
_IDENTITY = {
    "service": "service.name",
    "namespace": "service.namespace",
    "version": "service.version",
}


def url_for(name: str, path: str, environ: Mapping[str, str]) -> str | None:
    """Build the full URL of one signal: the named endpoint's base plus the signal's path.

    Returns:
        the URL, or None when the name does not resolve.

    """
    base = base_url(name, environ)
    return None if base is None else base.rstrip("/") + path


def otel_url(signal: str, environ: Mapping[str, str]) -> str | None:
    """Read the OpenTelemetry standard variables for one signal (W1960).

    ⚑ STANDARD NAMES ONLY, so any OTel tool and collector honours the same routing (operator,
    host line 96489; github-8f). The signal-specific variable
    (`OTEL_EXPORTER_OTLP_METRICS_ENDPOINT`, and LOGS and TRACES) is a COMPLETE URL, used as given;
    the general variable
    `OTEL_EXPORTER_OTLP_ENDPOINT` is a base, and the signal's standard path is appended to it.
    The caller falls back to the endpoints store when this says None.

    Returns:
        the URL to post the signal to, or None when neither variable is set to something.

    """
    specific = environ.get(f"OTEL_EXPORTER_OTLP_{signal.upper()}_ENDPOINT", "").strip()
    if specific:
        return specific
    general = environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", "").strip()
    return general.rstrip("/") + _SIGNAL_PATHS[signal] if general else None


def resource_identity(environ: Mapping[str, str]) -> dict[str, str]:
    """Read the standard resource variables into this tool's three resource fields (W1960).

    ⚑ `OTEL_SERVICE_NAME` BEATS `service.name` IN `OTEL_RESOURCE_ATTRIBUTES`, as the specification
    orders them. The attributes are comma-separated `key=value` pairs whose values are
    percent-decoded; a pair with no `=` or no key is skipped, as the specification discards an
    invalid pair. Only the service's name, namespace and version are read: the resource this tool
    sends has no other slot, and `host.name` is always the machine's own. A flag still wins over
    all of it, which the caller decides.

    Returns:
        `service`, `namespace` and `version`, each present only when set to something.

    """
    pairs: dict[str, str] = {}
    for part in environ.get("OTEL_RESOURCE_ATTRIBUTES", "").split(","):
        key, found, value = part.partition("=")
        if found and key.strip():
            pairs[key.strip()] = unquote(value.strip())
    named = environ.get("OTEL_SERVICE_NAME", "").strip()
    if named:
        pairs["service.name"] = named
    return {field: pairs[key] for field, key in _IDENTITY.items() if pairs.get(key)}
