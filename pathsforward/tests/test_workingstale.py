# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The working cards no live stack names are listed oldest first (W2195).

⚑ THE CONTROLS: a working card with recent work, a working card a live stack names, a ready card
and a card exactly at the bound are not rows; a card never worked falls back to its issue stamp and
a stamp that does not read is listed first with `?`.
"""

import json
from datetime import UTC, datetime
from pathlib import Path

import pytest
from mikemol.expect import Having, That, holds, needed

from mikemol.pathsforward import cli, inflight, keptworking, lapse, model, workingstale

_STATE_PATH = Path("/repo/.claude/paths-forward.json")

Rec = dict[str, object]

_NOW = datetime(2026, 10, 31, 12, 0, tzinfo=UTC)


def _card(symbol: str, status: str, issued: str, worked: str | None) -> Rec:
    return {
        "symbol": symbol,
        "title": f"title of {symbol}",
        "status": status,
        "enables": [],
        "touches": [],
        "blocked_on": [],
        "blocked_kind": None,
        "next_bounded_step": f"step of {symbol}",
        "evidence": "",
        "issued_at": issued,
        "last_worked": worked,
        "ticks_blocked": 0,
    }


def _doc() -> Rec:
    cards = [
        _card("W1", "working", "2026-10-01T00:00:00Z", "2026-10-31T11:00:00Z"),
        _card("W2", "working", "2026-10-01T00:00:00Z", "2026-10-26T12:00:00Z"),
        _card("W3", "working", "2026-10-01T00:00:00Z", "2026-10-01T00:00:00Z"),
        _card("W4", "ready", "2026-10-01T00:00:00Z", None),
        _card("W5", "working", "2026-10-21T12:00:00Z", None),
        _card("W6", "working", "garbage", None),
        _card("W7", "working", "2026-10-01T00:00:00Z", "2026-10-29T12:00:00Z"),
    ]
    return {"counter": 7, "project_root": "/x", "waypoints": cards, "residue": []}


def test_stale_working_cards_are_listed_oldest_first_and_the_controls_are_not() -> None:
    """Bound 2: W6 (unreadable) first, then W5 (10 d from issue), W2 (5 d); W3 is live."""
    state = model.validate(_doc(), _STATE_PATH)
    backs = lapse.Backing({"W3": "refs/wip/w3"}, {})
    That(workingstale.report(state, 2.0, _NOW, backs)).equals(
        [
            "W6 ?d [no ref] step of W6",
            "W5 10.0d [no ref] step of W5",
            "W2 5.0d [no ref] step of W2",
            "# 3 working, none backed, older than 2d (3 no ref, 0 parked)",
        ]
    )


def test_a_card_exactly_at_the_bound_is_not_stale() -> None:
    """W7 was worked 2 d ago: bound 2 leaves it out."""
    state = model.validate(_doc(), _STATE_PATH)
    rows = workingstale.report(state, 2.0, _NOW, lapse.Backing({}, {}))
    holds(not any(row.startswith("W7 ") for row in rows))
    needed(any(row.startswith("W3 ") for row in rows))


def test_a_card_whose_only_ref_went_quiet_is_listed_with_that_ref_and_its_date() -> None:
    """W2 has a ref last touched 2026-10-10: it is a row, marked `parked`, and counted so."""
    state = model.validate(_doc(), _STATE_PATH)
    at = int(datetime(2026, 10, 10, tzinfo=UTC).timestamp())
    parked = {"W2": keptworking.Tip("refs/review/w2-r1", at)}
    backs = lapse.Backing({"W3": "refs/wip/w3"}, parked)
    rows = workingstale.report(state, 2.0, _NOW, backs)
    Having(rows).contains("W2 5.0d [parked refs/review/w2-r1 2026-10-10] step of W2")
    Having(rows).contains("W5 10.0d [no ref] step of W5")
    That(rows[-1]).equals("# 3 working, none backed, older than 2d (2 no ref, 1 parked)")


def _project(tmp_path: Path, live: str) -> Path:
    """Make a project whose count file names `live` as an in-flight stack's card.

    Returns:
        the queue file.

    """
    (tmp_path / ".git" / "mtools").mkdir(parents=True)
    (tmp_path / ".claude").mkdir()
    entry = {"1": {"state": "inflight", "waypoints": [live]}}
    counts = tmp_path / ".git" / "mtools" / "commit.counts"
    counts.write_text(json.dumps(entry), encoding="utf-8")
    state = tmp_path / ".claude" / "paths-forward.json"
    state.write_text(json.dumps(_doc()), encoding="utf-8")
    return state


def test_the_mode_reads_the_live_map_leaves_no_beat_and_refuses_a_bad_bound(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A card the count file names is not a row; no heartbeat is written; `abc` is refused."""
    state = _project(tmp_path, "W2")
    reads = lapse.Reads(refs=lambda _root, _wanted: {}, live=inflight.read, procs=lambda _root: {})
    monkeypatch.setattr(cli, "LAPSE_READS", lambda: reads)
    That(cli.main(["--state", str(state), "--working-stale", "2"])).equals(0)
    lines = capsys.readouterr().out.splitlines()
    holds(not any(line.startswith("W2 ") for line in lines))
    needed(any(line.startswith("W3 ") for line in lines))
    holds(not (tmp_path / ".git" / "mtools" / "heartbeat").exists())
    That(cli.main(["--state", str(state), "--working-stale", "abc"])).not_equals(0)
    Having(capsys.readouterr().err).contains("wants a number of days")
