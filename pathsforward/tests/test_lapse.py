# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""A working card nothing backs returns to ready once its mark outlasts the bound (W4935).

⚑ THE CONTROLS: a card inside the bound, a card a ref backs, a card whose last work is recent but
whose mark is old (the ledger's mark wins), and the lapse and `--working-stale` over the same
fixture, which must name the same cards. The tick-open lapse is dry until `lapse.ARMED`, a mark is
never refused, and a git that cannot say which refs exist refuses the whole reading.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from mikemol.expect import Having, That, holds, instance, needed

from mikemol.pathsforward import (
    cli,
    keptworking,
    lapse,
    ledger,
    model,
    reconcile,
    reconcilecmd,
    store,
    workingstale,
)
from mikemol.pathsforward.keptworking import Tip
from mikemol.pathsforward.ledger import Entry, Parsed
from mikemol.pathsforward.model import Json, RefusedError, State

_ROOT = Path("/repo")
_NOW = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)
_HELD = {"W3": "refs/wip/pr-w3"}
_BOUND = "bound 48.0h, default (0 marks)"
_LIMIT = keptworking.Bound(2 * 86400.0, 0, learned=False)
_PARKED_AT = int(datetime(2026, 12, 16, 9, 0, tzinfo=UTC).timestamp())


def _card(symbol: str, status: str = "working", **fields: object) -> Json:
    card: Json = {
        "symbol": symbol,
        "title": f"t{symbol}",
        "status": status,
        "blocked_on": [],
        "blocked_kind": None,
        "next_bounded_step": "do the rest",
        "evidence": "",
        "ticks_blocked": 0,
        "issued_at": "2026-10-01T00:00:00Z",
        "last_worked": None,
    }
    card.update(fields)
    return card


def _state(*cards: Json) -> State:
    return State({}, list(cards), [], len(cards), _ROOT)


def _mark(symbol: str, ago: timedelta, now: datetime = _NOW) -> Parsed:
    stamp = (now - ago).strftime("%Y-%m-%dT%H:%M:%SZ")
    parsed = ledger.parse(
        ledger.line(Entry("status", symbol, "ready>working", "writer", "ready -> working"), stamp)
    )
    return instance(parsed, Parsed)


def _judged(
    state: State, held: dict[str, str], parked: dict[str, Tip] | None = None
) -> lapse.Judged:
    found = reconcile.verdicts(state, [], {}, {}, backed=held)
    return lapse.Judged(found, held, parked or {})


def _fixture() -> tuple[State, list[Parsed]]:
    state = _state(_card("W1"), _card("W2"), _card("W3"))
    entries = [
        _mark("W1", timedelta(days=5)),
        _mark("W2", timedelta(hours=1)),
        _mark("W3", timedelta(days=5)),
    ]
    return state, entries


def test_a_card_nothing_backs_lapses_only_once_its_mark_outlasts_the_bound() -> None:
    """W1 is 5 d unbacked; W2 is inside 48 h; W3 is old but a ref backs it. Dry: no write."""
    state, entries = _fixture()
    lines, owed = lapse.run(state, entries, _NOW, _judged(state, _HELD), write=False)
    why = f"no ref, live stack or process backs it; marked 5.0d ago by its ledger; {_BOUND}"
    That(lines).equals(
        [
            f"lapse W1: WOULD SET ready ({why})",
            f"lapse: 3 working, 1 kept, 1 lapsed; {_BOUND} (dry run)",
        ]
    )
    # ⚑ LEARNING WHILE UNARMED: W3's first ref is noted even on a dry run, and no card moves.
    That([(e.kind, e.symbol, e.outcome) for e in owed]).equals([("kept", "W3", "first-ref")])
    That([c["status"] for c in state.waypoints]).equals(["working"] * 3)


def test_a_write_returns_the_card_and_hands_back_the_ledger_lines() -> None:
    """W1 goes ready with the reason in its evidence; W3's first ref and W1's lapse are ledgered."""
    state, entries = _fixture()
    lines, owed = lapse.run(state, entries, _NOW, _judged(state, _HELD), write=True)
    needed(lines[0].startswith("lapse W1: SET ready ("))
    That([c["status"] for c in state.waypoints]).equals(["ready", "working", "working"])
    Having(str(state.waypoints[0]["evidence"])).contains(
        "2026-12-30: lapsed to ready: no ref, live stack or process backs it"
    )
    That([(e.kind, e.symbol, e.outcome) for e in owed]).equals(
        [("kept", "W3", "first-ref"), ("lapse", "W1", "working>ready")]
    )
    That(owed[0].note).equals("refs/wip/pr-w3")


def test_the_ledgers_mark_sets_the_age_and_last_worked_is_only_the_fallback() -> None:
    """Annotated an hour ago but marked 5 d ago lapses; with no ledger line it stays."""
    recent = (_NOW - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    state = _state(_card("W1", last_worked=recent))
    judged = _judged(state, {})
    marked = {"W1": _NOW - timedelta(days=5)}
    That([x.source for x in lapse.plan(state, judged, marked, _NOW, 2 * lapse.DAY)]).equals(
        ["ledger"]
    )
    That(lapse.plan(state, judged, {}, _NOW, 2 * lapse.DAY)).equals([])


def test_a_card_with_an_open_blocker_goes_to_blocked_and_not_ready() -> None:
    """The reconciler's own proposal: a card that still waits on an open card is blocked."""
    state = _state(_card("W1", blocked_on=["W9"], blocked_kind="agent"), _card("W9", "ready"))
    entries = [_mark("W1", timedelta(days=5))]
    lines, owed = lapse.run(state, entries, _NOW, _judged(state, {}), write=True)
    needed(lines[0].startswith("lapse W1: SET blocked ("))
    That(state.waypoints[0]["status"]).equals("blocked")
    That([(e.kind, e.outcome) for e in owed]).equals([("lapse", "working>blocked")])


def test_a_card_with_no_readable_stamp_lapses_because_unknown_is_not_fresh() -> None:
    """No ledger line and no stamp that reads: the age is unknown, which is past any bound."""
    state = _state(_card("W1", issued_at="garbage"))
    lines, _owed = lapse.run(state, [], _NOW, _judged(state, {}), write=False)
    needed(lines[0].startswith("lapse W1: WOULD SET ready ("))
    Having(lines[0]).contains("marked an unreadable time ago by its last_worked")


def test_the_listing_and_the_lapse_name_the_same_cards() -> None:
    """One criterion: over one fixture `--working-stale` and the lapse list W1 and W4 alike."""
    old = (_NOW - timedelta(days=10)).strftime("%Y-%m-%dT%H:%M:%SZ")
    state = _state(_card("W1"), _card("W2"), _card("W3"), _card("W4", last_worked=old))
    entries = [
        _mark("W1", timedelta(days=5)),
        _mark("W2", timedelta(hours=1)),
        _mark("W3", timedelta(days=3)),
    ]
    judged = _judged(state, _HELD)
    marked = keptworking.marks(entries)
    lapsed = {x.symbol for x in lapse.plan(state, judged, marked, _NOW, 2 * lapse.DAY)}
    backs = lapse.Backing(dict(judged.held), {})
    rows = workingstale.report(state, 2.0, _NOW, backs, marked)
    listed = {row.split()[0] for row in rows if not row.startswith("#")}
    holds(lapsed == listed == {"W1", "W4"})


def test_git_that_cannot_say_which_refs_exist_refuses_the_whole_reading() -> None:
    """None is not no refs: reading it as none would lapse every working card."""
    reads = lapse.Reads(
        refs=lambda _root, _wanted: None, live=lambda _root: frozenset(), procs=lambda _root: {}
    )
    with pytest.raises(RefusedError, match="work refs could not be read"):
        lapse.backing(_ROOT, reads, {"W1"}, bound=_LIMIT, now=_NOW)


def test_the_backing_joins_a_ref_a_live_stack_and_a_process() -> None:
    """Each arm backs its own card."""
    reads = lapse.Reads(
        refs=lambda _root, _wanted: {"W1": Tip("refs/wip/w1", int(_NOW.timestamp()) - 60)},
        live=lambda _root: frozenset({"W2"}),
        procs=lambda _root: {"W3": "process 7"},
    )
    got = lapse.backing(_ROOT, reads, {"W1"}, bound=_LIMIT, now=_NOW)
    That(got.held).equals({"W1": "refs/wip/w1", "W2": "live stack", "W3": "process 7"})
    That(got.parked).equals({})


def _quiet_reads(live: frozenset[str] = frozenset()) -> lapse.Reads:
    """Build readings where W1's only unlanded ref last took a commit on 2026-12-16.

    Returns:
        the readings, with `live` as the cards a live stack names.

    """
    tip = Tip("refs/review/w123-r2", _PARKED_AT)
    return lapse.Reads(
        refs=lambda _root, _wanted: {"W1": tip},
        live=lambda _root: live,
        procs=lambda _root: {},
    )


def test_a_ref_gone_quiet_past_the_bound_is_parked_and_the_card_lapses_naming_it() -> None:
    """A `+` ref alone no longer keeps a card: its newest commit is 14 d old, bound 48 h."""
    state = _state(_card("W1"))
    entries = [_mark("W1", timedelta(days=5))]
    backs = lapse.backing(_ROOT, _quiet_reads(), {"W1"}, bound=_LIMIT, now=_NOW)
    That(backs.held).equals({})
    That(backs.parked).equals({"W1": Tip("refs/review/w123-r2", _PARKED_AT)})
    judged = lapse.Judged(
        reconcile.verdicts(state, [], {}, {}, backed=backs.held), backs.held, backs.parked
    )
    lines, owed = lapse.run(state, entries, _NOW, judged, write=True)
    Having(lines[0]).contains("parked: refs/review/w123-r2, last commit 2026-12-16")
    Having(lines[0]).contains("the bound of an unbacked mark, a stand-in")
    Having(str(state.waypoints[0]["evidence"])).contains(
        "parked: refs/review/w123-r2, last commit 2026-12-16"
    )
    That([(e.kind, e.symbol) for e in owed]).equals([("lapse", "W1")])
    Having(lines[0]).lacks("no ref, live stack")


def test_the_same_quiet_ref_inside_a_live_stack_keeps_the_card() -> None:
    """The stack keeps a card whatever the ref's age, so no lapse and no parked row lapses it."""
    state = _state(_card("W1"))
    entries = [_mark("W1", timedelta(days=5))]
    reads = _quiet_reads(frozenset({"W1"}))
    backs = lapse.backing(_ROOT, reads, {"W1"}, bound=_LIMIT, now=_NOW)
    That(backs.held).equals({"W1": "live stack"})
    judged = lapse.Judged(
        reconcile.verdicts(state, [], {}, {}, backed=backs.held), backs.held, backs.parked
    )
    lines, owed = lapse.run(state, entries, _NOW, judged, write=True)
    That(lines).equals([f"lapse: 1 working, 1 kept, 0 lapsed; {_BOUND}"])
    That([c["status"] for c in state.waypoints]).equals(["working"])
    That(owed).equals([])


def test_a_quiet_ref_with_a_fresh_mark_still_has_its_grace() -> None:
    """Marked an hour ago: the mark is inside the bound, so even a parked ref lapses nothing yet."""
    state = _state(_card("W1"))
    entries = [_mark("W1", timedelta(hours=1))]
    backs = lapse.backing(_ROOT, _quiet_reads(), {"W1"}, bound=_LIMIT, now=_NOW)
    judged = lapse.Judged(
        reconcile.verdicts(state, [], {}, {}, backed=backs.held), backs.held, backs.parked
    )
    lines, _owed = lapse.run(state, entries, _NOW, judged, write=True)
    That(lines).equals([f"lapse: 1 working, 0 kept, 0 lapsed; {_BOUND}"])


def test_a_backed_card_is_kept_before_a_landed_commit_can_close_it() -> None:
    """The control reads LANDED; with a ref behind it the same card stays working."""
    state = _state(_card("W1", next_bounded_step=None))
    commit = reconcile.Commit("abc", "2026-12-29T00:00:00Z", "s\n\nWaypoint: W1\n")
    since = {"W1": "2026-12-01T00:00:00Z"}
    plain = reconcile.verdicts(state, [commit], {}, since)
    kept = reconcile.verdicts(state, [commit], {}, since, backed={"W1": "refs/wip/w1"})
    That([v.kind for v in plain]).equals([reconcile.LANDED])
    That(kept).equals([reconcile.Verdict("W1", reconcile.KEPT, "refs/wip/w1", "")])


def test_a_card_in_the_gate_is_gating_even_when_a_ref_backs_it() -> None:
    """The gate is the freshest fact: GATING still wins over KEPT."""
    state = _state(_card("W1"))
    got = reconcile.verdicts(state, [], {"W1": "177"}, {}, backed={"W1": "refs/wip/w1"})
    That(got).equals([reconcile.Verdict("W1", reconcile.GATING, "177", "")])


def test_the_plan_line_for_a_kept_card_says_it_stays_working() -> None:
    """No `WOULD SET`: a kept card is left alone."""
    verdict = reconcile.Verdict("W1", reconcile.KEPT, "refs/wip/w1", "")
    That(reconcilecmd.plan_line(verdict, write=True)).equals("W1 KEPT refs/wip/w1: left working")


def _queue(tmp_path: Path, *cards: Json) -> Path:
    """Write a queue and a ledger whose only line marks W1 working five days ago.

    Returns:
        the queue file.

    """
    queue = tmp_path / ".claude" / "paths-forward.json"
    queue.parent.mkdir(parents=True)
    doc = {
        "counter": len(cards),
        "project_root": str(tmp_path),
        "residue": [],
        "waypoints": list(cards),
    }
    queue.write_text(json.dumps(doc), encoding="utf-8")
    now = datetime.now(UTC)
    line = _mark("W1", timedelta(days=5), now)
    stamp = line.stamp
    text = ledger.line(Entry("status", "W1", "ready>working", "writer", "ready -> working"), stamp)
    (tmp_path / ".claude" / "paths-forward.ledger").write_text(text + "\n", encoding="utf-8")
    return queue


def _statuses(queue: Path) -> list[str]:
    """Read the queue file back through the store.

    Returns:
        each card's status, in file order.

    """
    return [model.text(card, "status") for card in store.load(queue).waypoints]


def _nothing_backs(monkeypatch: pytest.MonkeyPatch) -> None:
    reads = lapse.Reads(
        refs=lambda _root, _wanted: {}, live=lambda _root: frozenset(), procs=lambda _root: {}
    )

    def judge(
        state: State,
        _root: Path,
        *,
        reads: object = None,
        backed: dict[str, str] | None = None,
    ) -> list[reconcile.Verdict]:
        del reads
        return reconcile.verdicts(state, [], {}, {}, backed=backed)

    monkeypatch.setattr(cli, "LAPSE_READS", lambda: reads)
    monkeypatch.setattr(reconcilecmd, "judge", judge)


def _open(queue: Path, tmp_path: Path) -> int:
    return cli.main(["--state", str(queue), "--root", str(tmp_path), "--tick-open", "tester"])


def test_the_lapse_ships_armed_after_the_host_read_the_dry_listing() -> None:
    """The host read the first dry listing on 2026-12-30 and approved arming."""
    holds(lapse.ARMED)


def test_the_tick_open_lapse_is_dry_until_the_host_arms_it(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Unarmed, the open says what it would do and the card stays working."""
    _nothing_backs(monkeypatch)
    queue = _queue(tmp_path, _card("W1"))
    monkeypatch.setattr(lapse, "ARMED", False)
    That(_open(queue, tmp_path)).equals(cli.EXIT_OK)
    Having(capsys.readouterr().out).contains("lapse W1: WOULD SET ready")
    That(_statuses(queue)).equals(["working"])


def test_an_armed_tick_open_returns_the_card_and_ledgers_the_lapse(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Armed, W1 goes ready; the ledger holds the writer's status line and the lapse line."""
    _nothing_backs(monkeypatch)
    monkeypatch.setattr(lapse, "ARMED", True)
    queue = _queue(tmp_path, _card("W1"))
    That(_open(queue, tmp_path)).equals(cli.EXIT_OK)
    Having(capsys.readouterr().out).contains("lapse W1: SET ready")
    That(_statuses(queue)).equals(["ready"])
    written = (tmp_path / ".claude" / "paths-forward.ledger").read_text(encoding="utf-8")
    parsed = [p for p in map(ledger.parse, written.splitlines()) if isinstance(p, Parsed)]
    kinds = {(p.entry.kind, p.entry.symbol, p.entry.outcome) for p in parsed}
    Having(kinds).contains(("lapse", "W1", "working>ready"))
    Having(kinds).contains(("status", "W1", "working>ready"))


def test_a_mark_is_never_refused_for_want_of_a_ref(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The Stop hook asks for the mark before a ref can exist: nothing backs W2 and it is marked."""
    _nothing_backs(monkeypatch)
    queue = _queue(tmp_path, _card("W1"), _card("W2", "ready"))
    argv = ["--state", str(queue), "--update", "W2", "--status", "working"]
    That(cli.main(argv)).equals(cli.EXIT_OK)
    That(_statuses(queue)).equals(["working", "working"])
