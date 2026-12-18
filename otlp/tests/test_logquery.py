# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""`query` prints a log store's records as JSON lines, and an outage is never an empty result."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from mikemol.otlp import cli, logquery, sender

if TYPE_CHECKING:
    from pathlib import Path

BASE = "http://logs:9428"
_OK = 200
_BAD_REQUEST = 400
_BAD_GATEWAY = 502
_LINE_SEPARATOR = chr(0x2028)


def _answer(status: int, text: str) -> logquery.Get:
    def get(_url: str) -> tuple[int, str]:
        return status, text

    return get


def test_the_url_carries_the_query_the_limit_and_only_the_bounds_given() -> None:
    """LogsQL is URL-encoded; an empty bound is left out."""
    bare = logquery.query_url(BASE + "/", "error AND app:x", 5, ("", ""))
    assert bare == f"{BASE}/select/logsql/query?query=error+AND+app%3Ax&limit=5"
    bounded = logquery.query_url(BASE, "x", 5, ("1", ""))
    assert bounded == f"{BASE}/select/logsql/query?query=x&limit=5&start=1"


def test_each_record_is_one_json_line_and_blank_lines_are_skipped() -> None:
    """The store streams objects, one a line; keys come out sorted."""
    code, lines, said = logquery.run(BASE, _answer(_OK, '{"b":1,"a":2}\n\n{"c":3}\n'))
    assert (code, said) == (logquery.EXIT_OK, "")
    assert lines == ['{"a": 2, "b": 1}', '{"c": 3}']


def test_no_records_is_an_answer() -> None:
    """Nothing matched is exit 0 and no lines."""
    assert logquery.run(BASE, _answer(_OK, "")) == (logquery.EXIT_OK, [], "")


def _down(_url: str) -> tuple[int, str]:
    message = "connection refused"
    raise sender.SendError(message)


def test_a_store_that_did_not_answer_is_exit_three_never_empty() -> None:
    """A refused connection, an error page and a torn line are all exit 3."""
    code, lines, said = logquery.run(BASE, _down)
    assert (code, lines) == (logquery.EXIT_UNREACHABLE, [])
    assert "did not answer" in said
    page_code, page_lines, _ = logquery.run(BASE, _answer(_BAD_GATEWAY, "<html></html>"))
    assert (page_code, page_lines) == (logquery.EXIT_UNREACHABLE, [])
    torn_code, torn_lines, _ = logquery.run(BASE, _answer(_OK, '{"a":1}\n{"b":'))
    assert (torn_code, torn_lines) == (logquery.EXIT_UNREACHABLE, [])


@pytest.mark.parametrize("body", ["", '{"error":"down"}'])
def test_a_status_other_than_ok_is_never_read_as_an_empty_answer(body: str) -> None:
    """A 503 with nothing, or with an object, parses cleanly and is still exit 3."""
    code, lines, _ = logquery.run(BASE, _answer(_BAD_GATEWAY, body))
    assert (code, lines) == (logquery.EXIT_UNREACHABLE, [])


def _refused(url: str) -> tuple[int, str]:
    message = f"cannot reach {url}"
    raise sender.SendError(message) from ConnectionRefusedError()


def test_an_unreachable_store_names_the_cause_and_never_the_url() -> None:
    """The URL holds the host and the whole query, so neither reaches stderr."""
    code, _, said = logquery.run(f"{BASE}/x?query=secret", _refused)
    assert code == logquery.EXIT_UNREACHABLE
    assert "ConnectionRefusedError" in said
    assert "secret" not in said
    assert "logs:9428" not in said
    bad = logquery.run("http://logs:port/q", sender.get)
    assert bad[0] == logquery.EXIT_UNREACHABLE


def test_a_record_holding_a_line_separator_stays_one_record() -> None:
    """U+2028 is legal raw inside a JSON string and does not end a line of the reply."""
    reply = f'{{"m":"a{_LINE_SEPARATOR}b"}}\n'
    code, lines, _ = logquery.run(BASE, _answer(_OK, reply))
    assert code == logquery.EXIT_OK
    assert len(lines) == 1


def test_the_verb_prints_the_records_and_says_when_the_limit_cut_them(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """--url, --limit and the window reach the URL; a full page is said on stderr."""
    asked: list[str] = []

    def answered(url: str) -> tuple[int, list[str], str]:
        asked.append(url)
        return logquery.EXIT_OK, ['{"a": 1}'], ""

    monkeypatch.setattr(logquery, "run", answered)
    argv = ["query", "x", "--url", BASE, "--limit", "1", "--start", "5", "--end", "9"]
    assert cli.main(argv) == logquery.EXIT_OK
    assert asked == [f"{BASE}/select/logsql/query?query=x&limit=1&start=5&end=9"]
    shown = capsys.readouterr()
    assert shown.out == '{"a": 1}\n'
    assert "--limit 1" in shown.err


def test_a_limit_below_one_is_a_usage_refusal() -> None:
    """Zero may mean no bound at the store, so it is not sent."""
    assert cli.main(["query", "x", "--url", BASE, "--limit", "0"]) == cli.EXIT_USAGE


def test_a_query_the_store_rejects_is_exit_four_with_its_reason() -> None:
    """A LogsQL typo reads differently from a dead store."""
    code, lines, said = logquery.run(BASE, _answer(_BAD_REQUEST, "cannot parse query\n"))
    assert (code, lines) == (logquery.EXIT_REJECTED, [])
    assert said.endswith("cannot parse query")


def test_the_verb_exits_three_when_no_endpoint_is_named(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    """No --url and a missing endpoints file is unknown: said on stderr, nothing on stdout.

    The variable is SET, not unset: unset falls back to the host's own file and asks its store.
    """
    monkeypatch.setenv("MIKEMOL_ENDPOINTS", str(tmp_path / "absent"))
    assert cli.main(["query", "error"]) == logquery.EXIT_UNREACHABLE
    shown = capsys.readouterr()
    assert not shown.out
    assert "victorialogs-http" in shown.err
