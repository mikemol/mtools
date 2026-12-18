# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""`mikemol-otlp query LOGSQL`: read VictoriaLogs records as JSON lines (W1652).

A session that can send a log record could not read one back. This asks the store named
`victorialogs-http` in the host's endpoints file (or `--url`, a base) at `/select/logsql/query`
and prints each record the store answers, one JSON object a line.

⚑ THE WRITE SIDE'S FULL URLS ARE NOT USED: `MIKEMOL_OTLP_LOGS_URL` and the OpenTelemetry variables
name where records are POSTed, and no query path can be derived from them.

⚑ UNREACHABLE IS NEVER EMPTY, as in `query_metrics`: a store that did not answer, an endpoint name
the host's file does not hold and a reply that is not JSON objects are exit 3 with the reason. A
store that answered with no records is an answer: exit 0 and no lines. A query the store rejects
(HTTP 400, its reason as text) is exit 4.

Exit codes: 0 answered; 2 usage; 3 store unreachable or unknown; 4 the store rejected the query.
"""

import json
from collections.abc import Callable, Mapping
from http.client import HTTPException
from typing import cast
from urllib.parse import urlencode

from mikemol.otlp import endpoints, sender

ENDPOINT = "victorialogs-http"
QUERY_PATH = "/select/logsql/query"
EXIT_OK = 0
EXIT_UNREACHABLE = 3
EXIT_REJECTED = 4
HTTP_OK = 200
HTTP_BAD_REQUEST = 400
_SAID = 300
Get = Callable[[str], tuple[int, str]]


def query_url(base: str, query: str, limit: int, window: tuple[str, str]) -> str:
    """Build the query URL; a bound of the window left empty is not sent.

    Returns:
        the URL.

    """
    args = {"query": query, "limit": str(limit)}
    args.update({key: value for key, value in zip(("start", "end"), window, strict=True) if value})
    return f"{base.rstrip('/')}{QUERY_PATH}?{urlencode(args)}"


def _record(line: str) -> str | None:
    # One reply line as canonical JSON, or None when it is not a JSON object.
    try:
        parsed = cast("object", json.loads(line))
    except ValueError:
        return None
    return json.dumps(parsed, sort_keys=True) if isinstance(parsed, dict) else None


def run(url: str, get: Get = sender.get) -> tuple[int, list[str], str]:
    """Run one query URL against the store.

    Returns:
        the exit code, the JSON lines to print (one per record) and the sentence for stderr (empty
        on success).

    """
    try:
        status, text = get(url)
    except (sender.SendError, ValueError, HTTPException) as unreachable:
        # The class of the failure only: its text carries the URL, so the host and the query.
        kind = type(unreachable.__cause__ or unreachable).__name__
        return EXIT_UNREACHABLE, [], f"the store did not answer ({kind})"
    if status == HTTP_BAD_REQUEST:
        return EXIT_REJECTED, [], f"the store rejected the query: {text.strip()[:_SAID]}"
    # Split on newline ONLY: JSON allows U+2028 and its kin raw inside a string.
    records = [_record(line) for line in text.split("\n") if line.strip()]
    found = [record for record in records if record is not None]
    if status != HTTP_OK or len(found) != len(records):
        return EXIT_UNREACHABLE, [], f"the store's reply was not a query answer (HTTP {status})"
    return EXIT_OK, found, ""


def base_for(url: str, environ: Mapping[str, str]) -> str | None:
    """Pick the store's base URL: the one given, else the host's file's `victorialogs-http`.

    Returns:
        the base URL, or None when neither names one.

    """
    return url or endpoints.base_url(ENDPOINT, environ)
