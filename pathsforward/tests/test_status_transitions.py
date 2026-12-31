# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Every status a card changes is ledgered at the writer's one save point (W1372)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, cast

from mikemol.expect import Having, That, holds, instance, needed

from mikemol.pathsforward import cli, ledger, transitions
from mikemol.pathsforward.model import Json, State

_ROOT = Path("/repo")

if TYPE_CHECKING:
    import pytest

_STAMP = "2026-10-18T12:00:00Z"


def _card(symbol: str, status: str, blocked_on: list[str] | None = None) -> Json:
    return {
        "symbol": symbol,
        "title": f"t{symbol}",
        "status": status,
        "blocked_on": blocked_on or [],
        "blocked_kind": "agent" if blocked_on else None,
        "next_bounded_step": "s",
        "evidence": "",
        "ticks_blocked": 0,
    }


def _state(*cards: Json) -> State:
    return State({}, list(cards), [], len(cards), _ROOT)


def _queue(tmp_path: Path, *cards: Json) -> Path:
    queue = tmp_path / ".claude" / "paths-forward.json"
    queue.parent.mkdir()
    waypoints = cast("list[object]", list(cards))
    doc: dict[str, object] = {"counter": len(cards), "residue": [], "waypoints": waypoints}
    queue.write_text(json.dumps(doc), encoding="utf-8")
    return queue


def _ledger_lines(queue: Path) -> list[str]:
    path = queue.with_suffix(".ledger")
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


def test_a_changed_status_is_found_and_an_unchanged_one_is_not() -> None:
    """The comparison: blocked to ready is one change; the card that stayed is none."""
    before = transitions.snapshot(_state(_card("W1", "blocked", ["W2"]), _card("W2", "ready")))
    after = _state(_card("W1", "ready"), _card("W2", "ready"))
    That(transitions.changes(before, after)).equals([("W1", "blocked", "ready")])


def test_a_minted_card_and_a_dropped_card_are_not_transitions() -> None:
    """A new card has no earlier status; a card gone from the queue is residue, not a status."""
    before = transitions.snapshot(_state(_card("W1", "ready"), _card("W2", "ready")))
    after = _state(_card("W1", "ready"), _card("W3", "ready"))
    holds(not transitions.changes(before, after))


def test_the_line_has_the_agreed_shape_and_parses_back() -> None:
    """Kind status, outcome from>to, mechanism writer, and the ledger reader reads it."""
    before = transitions.snapshot(_state(_card("W1", "working")))
    made = transitions.lines(before, _state(_card("W1", "done")), _STAMP)
    That(len(made)).equals(1)
    parsed = ledger.parse(made[0])
    parsed = instance(parsed, ledger.Parsed)
    entry = parsed.entry
    That((entry.kind, entry.symbol, entry.outcome)).equals(("status", "W1", "working>done"))
    That((entry.mechanism, entry.note)).equals(("writer", "working -> done"))


def test_update_writes_the_transition_through_the_writers_save_point(tmp_path: Path) -> None:
    """Through the CLI: marking a card working leaves one status line for it."""
    queue = _queue(tmp_path, _card("W1", "ready"))
    That(cli.main(["--state", str(queue), "--update", "W1", "--status", "working"])).equals(
        cli.EXIT_OK
    )
    lines = _ledger_lines(queue)
    That(len(lines)).equals(1)
    Having(lines[0]).contains(" status ")
    Having(lines[0]).contains("ready>working")


def test_a_blocker_landing_leaves_a_blocked_to_ready_line(tmp_path: Path) -> None:
    """The case the card names: the prune that frees a card is ledgered as blocked to ready."""
    queue = _queue(tmp_path, _card("W1", "blocked", ["W2"]), _card("W2", "done"))
    That(cli.main(["--state", str(queue), "--prune-landed"])).equals(cli.EXIT_OK)
    lines = [line for line in _ledger_lines(queue) if " status " in line]
    That(len(lines)).equals(1)
    Having(lines[0]).contains("W1")
    Having(lines[0]).contains("blocked>ready")


def test_an_edit_that_changes_no_status_writes_no_line(tmp_path: Path) -> None:
    """A title change moves no status, so the ledger is not touched."""
    queue = _queue(tmp_path, _card("W1", "ready"))
    That(cli.main(["--state", str(queue), "--update", "W1", "--title", "new"])).equals(cli.EXIT_OK)
    holds(not _ledger_lines(queue))


def test_a_ledger_that_cannot_be_written_never_fails_the_edit(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The ledger path is a directory: the status change is saved and the gap is said."""
    queue = _queue(tmp_path, _card("W1", "ready"))
    queue.with_suffix(".ledger").mkdir()
    That(cli.main(["--state", str(queue), "--update", "W1", "--status", "working"])).equals(
        cli.EXIT_OK
    )
    document = cast("dict[str, object]", json.loads(queue.read_text(encoding="utf-8")))
    cards = cast("list[dict[str, object]]", document["waypoints"])
    That(cards[0]["status"]).equals("working")
    Having(capsys.readouterr().err).contains("not ledgered")


def test_a_transition_names_the_actor_when_one_is_given() -> None:
    """W1790: every status line of an invocation carries the actor the caller names."""
    before = {"W1": "blocked"}
    done = _state(_card("W1", "done"))
    Having(transitions.lines(before, done, _STAMP, "operator")[0]).contains("actor=operator")
    Having(transitions.lines(before, done, _STAMP)[0]).lacks("actor=")


_SESSION = "0709aae6-1dba-4fe5-bfbe-24d21edd31e0"
_FORM = f'{_STAMP}  status W1   working>done writer    "working -> done"  session={_SESSION}'


def test_the_writers_line_form_is_the_one_the_reader_reads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """W3222: the writer's line is the exact form nemik parses, so a change to it fails here."""
    monkeypatch.setenv(ledger.SESSION_ENV, _SESSION)
    before = transitions.snapshot(_state(_card("W1", "working")))
    That(transitions.lines(before, _state(_card("W1", "done")), _STAMP)).equals([_FORM])
    That(transitions.records([ledger.parse(_FORM)])).equals(
        [
            {
                "at": _STAMP,
                "card": "W1",
                "from": "working",
                "to": "done",
                "writer": "writer",
                "session": _SESSION,
            }
        ]
    )


def test_a_status_line_naming_no_session_reads_with_an_empty_one() -> None:
    """A line written outside a session has no `session=`; its record says so, never omits it."""
    bare = ledger.parse(f'{_STAMP}  status W2   ready>working writer    "ready -> working"')
    That([r["session"] for r in transitions.records([bare])]).equals([""])


def test_only_status_lines_of_the_writer_with_a_from_to_outcome_are_records() -> None:
    """A tick line, another mechanism, a bad outcome and a legacy line are all skipped."""
    entries = [
        ledger.parse(f'{_STAMP}  tick  W1   advanced  unblock   "work"'),
        ledger.parse(f'{_STAMP}  status W1   ready>working hand      "ready -> working"'),
        ledger.parse(f'{_STAMP}  status W1   working   writer    "no arrow"'),
        ledger.parse(f'{_STAMP}  status W1   working>  writer    "empty target"'),
        ledger.parse(f'{_STAMP}  status W1   >working  writer    "empty source"'),
        ledger.parse(f'{_STAMP}  tick  W1   advanced  writer    "work"'),
        ledger.parse(f'{_STAMP}  tick  W1   ready>working writer    "work"'),
        ledger.parse("a legacy free-text line"),
        ledger.parse(f'{_STAMP}  status W3   ready>working writer    "ready -> working"'),
    ]
    That([r["card"] for r in transitions.records(entries)]).equals(["W3"])


def test_since_keeps_the_lines_stamped_at_or_after_it() -> None:
    """The stamp order is the time order, and the boundary instant itself is kept."""
    early = "2026-10-18T11:59:59Z"
    entries = [
        ledger.parse(f'{early}  status W1   ready>working writer    "ready -> working"'),
        ledger.parse(f'{_STAMP}  status W2   ready>working writer    "ready -> working"'),
    ]
    That([r["card"] for r in transitions.records(entries, _STAMP)]).equals(["W2"])
    That([r["card"] for r in transitions.records(entries, early)]).equals(["W1", "W2"])
    That([r["card"] for r in transitions.records(entries)]).equals(["W1", "W2"])


def test_the_status_lines_mode_prints_one_json_record_per_status_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Through the CLI: two transitions come back as two JSON lines, in the order written."""
    queue = _queue(tmp_path, _card("W1", "ready"), _card("W2", "ready"))
    That(cli.main(["--state", str(queue), "--update", "W1", "--status", "working"])).equals(
        cli.EXIT_OK
    )
    That(cli.main(["--state", str(queue), "--update", "W2", "--status", "working"])).equals(
        cli.EXIT_OK
    )
    capsys.readouterr()
    That(cli.main(["--state", str(queue), "--status-lines"])).equals(cli.EXIT_OK)
    said = capsys.readouterr().out.splitlines()
    records = [cast("dict[str, str]", json.loads(row)) for row in said]
    That([(r["card"], r["from"], r["to"], r["writer"]) for r in records]).equals(
        [("W1", "ready", "working", "writer"), ("W2", "ready", "working", "writer")]
    )
    needed(all(set(r) == {"at", "card", "from", "to", "writer", "session"} for r in records))


def test_the_status_lines_mode_with_since_drops_the_earlier_lines(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`--since` is read against the line's own stamp, not the clock of the reading."""
    queue = _queue(tmp_path)
    ledger_path = queue.with_suffix(".ledger")
    old = "2026-10-18T11:00:00Z"
    ledger_path.write_text(
        f'{old}  status W1   ready>working writer    "ready -> working"\n'
        f'{_STAMP}  status W2   ready>working writer    "ready -> working"\n',
        encoding="utf-8",
    )
    That(cli.main(["--state", str(queue), "--status-lines", "--since", _STAMP])).equals(cli.EXIT_OK)
    said = capsys.readouterr().out.splitlines()
    records = [cast("dict[str, str]", json.loads(row)) for row in said]
    That([r["card"] for r in records]).equals(["W2"])


def test_the_status_lines_mode_refuses_a_since_that_is_not_a_stamp(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """A date alone would be compared as text against stamps and silently drop a day's lines."""
    queue = _queue(tmp_path)
    That(cli.main(["--state", str(queue), "--status-lines", "--since", "2026-10-18"])).equals(
        cli.EXIT_REFUSED
    )
    captured = capsys.readouterr()
    holds(not captured.out)
    Having(captured.err).contains("not YYYY-MM-DDTHH:MM:SSZ")


def test_the_status_lines_mode_on_a_queue_with_no_ledger_prints_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """No ledger file is no history, not an error."""
    queue = _queue(tmp_path)
    That(cli.main(["--state", str(queue), "--status-lines"])).equals(cli.EXIT_OK)
    holds(not capsys.readouterr().out)


def test_since_is_refused_by_a_mode_that_does_not_read_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`--since` belongs to `--status-lines` alone: another mode would accept and ignore it."""
    queue = _queue(tmp_path, _card("W1", "ready"))
    code = cli.main(["--state", str(queue), "--show", "W1", "--since", _STAMP])
    That(code).not_equals(cli.EXIT_OK)
    Having(capsys.readouterr().err).contains("--since")
