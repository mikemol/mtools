# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for the mutations: typed, all-or-nothing, and honest about the block count."""

from __future__ import annotations

import copy
import re
from pathlib import Path

import pytest
from mikemol.expect import Having, That, holds, needed

from mikemol.pathsforward import ops
from mikemol.pathsforward.model import State, validate

_STATE_PATH = Path("/repo/.claude/paths-forward.json")

Rec = dict[str, object]

_NOW = "2026-09-23T12:00:00Z"
_COUNTER = 3
_MINTED = 4
_OLD_TICKS = 5
_SET_TICKS = 9
_ESCALATE = 16
_QUIET = (3, 5, 15, 17, 32)
_TWO_WEIGHTS = 2


def _wp(sym: str, status: str = "ready", **extra: object) -> Rec:
    """Build a waypoint.

    Returns:
        the waypoint.

    """
    w: Rec = {
        "symbol": sym,
        "title": sym,
        "status": status,
        "blocked_on": [],
        "blocked_kind": None,
        "next_bounded_step": "step",
        "evidence": "",
        "ticks_blocked": 0,
    }
    w.update(extra)
    return w


def _blocked(sym: str, count: int = 0) -> Rec:
    """Build a blocked waypoint.

    Returns:
        the waypoint.

    """
    return _wp(sym, "blocked", blocked_on=["mikemol"], blocked_kind="human", ticks_blocked=count)


def _state(*waypoints: Rec) -> State:
    """Build a state with W3 in residue.

    Returns:
        the state.

    """
    return validate(
        {
            "counter": _COUNTER,
            "heartbeat": "h0",
            "waypoints": list(waypoints) or [_wp("W1"), _wp("W2")],
            "residue": [{"symbol": "W3", "reason": "why", "dropped_at": "d"}],
        },
        _STATE_PATH,
    )


def test_find_resolves_a_live_symbol() -> None:
    """A live symbol resolves to its waypoint."""
    That(ops.find(_state(), "W2")["symbol"]).equals("W2")


def test_find_names_the_residue_reason() -> None:
    """A residue symbol is refused with its reason (skill section 2)."""
    with pytest.raises(ops.RefusedError, match=r"W3 is residue .*why"):
        ops.find(_state(), "W3")


def test_find_refuses_an_unissued_symbol() -> None:
    """A symbol in neither list is refused, never guessed."""
    with pytest.raises(ops.RefusedError, match="in neither"):
        ops.find(_state(), "W9")


@pytest.mark.parametrize(
    "upd",
    [ops.Update(status="bogus"), ops.Update(blocked_kind="robot"), ops.Update(ticks_blocked=-1)],
)
def test_an_out_of_enum_update_is_refused_and_changes_nothing(upd: ops.Update) -> None:
    """`status=bogus` (el-openglo accepted it) and its kin are refused, and nothing changes."""
    state = _state()
    before = copy.deepcopy(state.doc)
    with pytest.raises(ops.RefusedError, match=r"is not one of|is negative"):
        ops.update(state, "W1", upd, _NOW)
    That(state.doc).equals(before)


def test_blocking_without_a_party_is_refused_whole() -> None:
    """A status=blocked with no party is refused, and the next step set beside it is not kept."""
    state = _state()
    with pytest.raises(ops.RefusedError, match="blocked needs"):
        ops.update(state, "W1", ops.Update(status="blocked", next_step="new"), _NOW)
    That(state.waypoints[0]["next_bounded_step"]).equals("step")


def test_the_blocked_refusal_names_the_umbrella_spelling() -> None:
    """After an ATOMIZE split the parent waits on its children; the refusal says how to write it."""
    with pytest.raises(
        ops.RefusedError, match="umbrella split into children: --blocked-on W<child>"
    ):
        ops.update(_state(), "W1", ops.Update(status="blocked"), _NOW)


def test_ready_clears_the_block() -> None:
    """Moving to ready clears blocked_on and blocked_kind, and resets the count."""
    w = ops.update(_state(_blocked("W1", _OLD_TICKS)), "W1", ops.Update(status="ready"), _NOW)
    That((w["blocked_on"], w["blocked_kind"], w["ticks_blocked"])).equals(([], None, 0))


def test_a_done_card_lacks_a_commit_unless_it_holds_a_sha_or_says_why() -> None:
    """W2393: a 7 to 40 hex token or `no commit:` is the proof; only a done card can lack it."""
    bare = _wp("W1", "done", evidence="2026-11-13T00:00:00Z: answered the peer")
    needed(ops.lacks_commit(bare))
    for evidence in (
        "landed as ed818b68",
        "landed as ed818b68c0ffee00112233445566778899aabbcc",
        "No commit: the proof is a message to nemik-b5",
    ):
        holds(not ops.lacks_commit(_wp("W1", "done", evidence=evidence)))
    holds(not ops.lacks_commit(_wp("W1", "ready", evidence="nothing")))
    too_long = _wp("W1", "done", evidence="word " + "a" * 41)
    needed(ops.lacks_commit(too_long))


def test_done_clears_the_next_step() -> None:
    """Moving to done clears the next step to null, the absence a reader can test for."""
    w = ops.update(_state(), "W1", ops.Update(status="done"), _NOW)
    That((w["status"], w["next_bounded_step"])).equals(("done", None))


def test_empty_next_is_null() -> None:
    """An empty --next clears the step to null (linux-sources, 2026-09-26: W64, W69-W71).

    Closing with `--status done --next ""` wrote "", which linux-sources' reconcile check
    refuses on a done waypoint; each occurrence was patched by hand in the JSON.
    """
    w = ops.update(_state(), "W1", ops.Update(status="done", next_step=""), _NOW)
    That(w["next_bounded_step"]).is_same(None)


_VECTOR = "WV:1/R:T/E:Y/C:H/I:N/A:N/X:N/S:C/F:K/W:N"


def test_a_vector_and_its_source_are_stored_as_plain_fields() -> None:
    """A valid vector and its source land as plain fields a reader loads directly (nemik:W107)."""
    w = ops.update(_state(), "W1", ops.Update(vector=_VECTOR, vector_source="agent"), _NOW)
    That((w.get("vector"), w.get("vector_source"))).equals((_VECTOR, "agent"))


def test_a_malformed_vector_is_refused_and_nothing_changes() -> None:
    """A vector outside the grammar is refused at write time, and the waypoint is untouched."""
    state = _state()
    with pytest.raises(ops.RefusedError, match="must start with WV:1"):
        ops.update(state, "W1", ops.Update(vector="CVSS:4.0/AV:N", vector_source="agent"), _NOW)
    Having(state.waypoints[0]).lacks("vector")


def test_a_vector_without_its_source_is_refused() -> None:
    """A vector is written with its provenance or not at all, so every score can be audited."""
    with pytest.raises(ops.RefusedError, match="together"):
        ops.update(_state(), "W1", ops.Update(vector=_VECTOR), _NOW)


def test_empty_next_on_a_blocked_waypoint_is_null() -> None:
    """Clearing the step of a card that is neither ready nor working is the same absence."""
    block = ops.Update(status="blocked", blocked_on=("W9",), blocked_kind="agent", next_step="")
    w = ops.update(_state(), "W1", block, _NOW)
    That((w["status"], w["next_bounded_step"])).equals(("blocked", None))


def test_a_ready_or_working_card_is_refused_an_empty_or_self_symbol_next_step() -> None:
    """W2046: `--next ""` and `--next W1` on W1 are refused; a real step is accepted."""
    for blank in ("", "  ", "W1"):
        with pytest.raises(ops.RefusedError, match="needs a next step"):
            ops.update(_state(), "W1", ops.Update(next_step=blank), _NOW)
    w = ops.update(_state(), "W1", ops.Update(next_step="read the writer"), _NOW)
    That(w["next_bounded_step"]).equals("read the writer")


def test_blocking_resets_the_count() -> None:
    """Blocking a waypoint resets ticks_blocked (sre never reset it)."""
    upd = ops.Update(status="blocked", blocked_on=("agent-2",), blocked_kind="agent")
    w = ops.update(_state(_wp("W1", ticks_blocked=_OLD_TICKS)), "W1", upd, _NOW)
    That((w["ticks_blocked"], w["blocked_on"])).equals((0, ["agent-2"]))


def test_a_new_party_resets_the_count() -> None:
    """Changing who a block is on resets the count; something about it changed."""
    upd = ops.Update(blocked_on=("agent-9",))
    w = ops.update(_state(_blocked("W1", _OLD_TICKS)), "W1", upd, _NOW)
    That(w["ticks_blocked"]).equals(0)


def test_naming_a_blocker_alone_blocks_a_ready_card_with_the_kind_it_had_or_agent() -> None:
    """W2380 (nemik:W2100): `--blocked-on X` alone left the card `ready`, so it read pickable."""
    w = ops.update(_state(), "W1", ops.Update(blocked_on=("agent-9",)), _NOW)
    That((w["status"], w["blocked_on"], w["blocked_kind"])).equals(
        ("blocked", ["agent-9"], "agent")
    )
    human = ops.Update(blocked_on=("operator: act x",), blocked_kind="human")
    That(ops.update(_state(), "W1", human, _NOW)["blocked_kind"]).equals("human")


def test_a_stated_status_beats_the_named_blocker_and_no_blocker_changes_nothing() -> None:
    """`--status ready` stays ready beside a blocker, and an empty blocker list does not block."""
    stated = ops.update(_state(), "W1", ops.Update(status="ready", blocked_on=("x",)), _NOW)
    That(stated["status"]).equals("ready")
    That(ops.update(_state(), "W1", ops.Update(blocked_on=()), _NOW)["status"]).equals("ready")


def test_an_unrelated_edit_keeps_the_count() -> None:
    """An edit that does not touch the block keeps the count (positive control for the reset)."""
    w = ops.update(_state(_blocked("W1", _OLD_TICKS)), "W1", ops.Update(next_step="n"), _NOW)
    That((w["ticks_blocked"], w["next_bounded_step"])).equals((_OLD_TICKS, "n"))


def test_an_explicit_count_wins() -> None:
    """An explicit ticks_blocked is set after any reset."""
    w = ops.update(_state(_blocked("W1")), "W1", ops.Update(ticks_blocked=_SET_TICKS), _NOW)
    That(w["ticks_blocked"]).equals(_SET_TICKS)


def test_evidence_is_appended_with_its_date() -> None:
    """Evidence is appended with the writer's own full UTC time (luthen:W1850), clean at first."""
    state = _state()
    ops.update(state, "W1", ops.Update(evidence_append="a"), _NOW)
    w = ops.update(state, "W1", ops.Update(evidence_append="b"), _NOW)
    That(w["evidence"]).equals(f"{_NOW}: a | {_NOW}: b")


@pytest.mark.parametrize(
    "upd",
    [
        ops.Update(status="ready"),
        ops.Update(next_step="n"),
        ops.Update(evidence_append="e"),
        ops.Update(blocked_on=("x",), blocked_kind="agent", status="blocked"),
    ],
)
def test_a_work_update_stamps_last_worked(upd: ops.Update) -> None:
    """Status, blockers, the next step or evidence record work, so they stamp last_worked."""
    That(ops.update(_state(), "W1", upd, _NOW)["last_worked"]).equals(_NOW)


@pytest.mark.parametrize(
    "upd",
    [
        ops.Update(weight=3),
        ops.Update(title="t"),
        ops.Update(enables=()),
        ops.Update(touches=("a",)),
        ops.Update(ticks_blocked=2),
        ops.Update(),
    ],
)
def test_a_metadata_update_leaves_last_worked_alone(upd: ops.Update) -> None:
    """A weight, title, edge or counter write is not work: luthen's 49/49 sync rewrote it."""
    Having(ops.update(_state(), "W1", upd, _NOW)).lacks("last_worked")


def test_add_mints_the_next_symbol() -> None:
    """Adding mints W<counter+1> as ready and advances the counter."""
    state = _state()
    sym = ops.add(state, ops.Draft("new", "first step", ("W1",), ("tag",)), _NOW)
    That((sym, state.doc["counter"], state.waypoints[-1]["enables"])).equals(
        (f"W{_MINTED}", _MINTED, ["W1"])
    )


@pytest.mark.parametrize(
    ("lock", "during"),
    [
        ({"holder": "tick", "taken_at": "2026-09-23T11:50:00Z"}, "tick"),
        ({"holder": "tick", "taken_at": "2026-09-23T11:00:00Z"}, "interrupt"),
        ({"holder": "tick", "taken_at": "unreadable"}, "interrupt"),
        (None, "interrupt"),
    ],
)
def test_add_stamps_minted_during_from_the_lock(lock: Rec | None, during: str) -> None:
    """⚑ A mint under a fresh tick lock reads tick; no lock, a stale or unreadable one, interrupt.

    nemik, 2026-09-25: the tool derives it, so a caller cannot answer it from recall.
    """
    state = _state()
    if lock is not None:
        state.doc["lock"] = lock
    ops.add(state, ops.Draft("new"), _NOW)
    That((state.waypoints[-1]["minted_during"], state.waypoints[-1]["issued_at"])).equals(
        (during, _NOW)
    )


@pytest.mark.parametrize(("ref", "stored"), [("W24", "W24"), ("", None)])
def test_add_records_caused_by(ref: str, stored: str | None) -> None:
    """⚑ The optional cause is recorded on the minted waypoint; absent, it is null."""
    state = _state()
    ops.add(state, ops.Draft("new", caused_by=ref), _NOW)
    That(state.waypoints[-1]["caused_by"]).equals(stored)


@pytest.mark.parametrize(
    ("ref", "stored"), [("luthen-observability:W185", "luthen-observability:W185"), ("", None)]
)
def test_update_corrects_caused_by_in_place(ref: str, stored: str | None) -> None:
    """⚑ A mis-cited cause is fixed on the same symbol; "" clears it (W305, nemik:W136).

    Before, caused_by was settable only at --add, so a wrong repo prefix could be repaired only by
    drop and re-add, which re-mints the symbol and breaks every citation of the old one.
    """
    state = _state()
    ops.add(state, ops.Draft("new", caused_by="luthen:W185"), _NOW)
    sym = state.waypoints[-1]["symbol"]
    ops.update(state, str(sym), ops.Update(caused_by=ref), _NOW)
    That((state.waypoints[-1]["symbol"], state.waypoints[-1]["caused_by"])).equals((sym, stored))


def test_update_refuses_a_caused_by_that_is_not_one_token() -> None:
    """The same one-token rule as --add; a refused update leaves the waypoint as it was."""
    state = _state()
    ops.add(state, ops.Draft("new", caused_by="W1"), _NOW)
    before = dict(state.waypoints[-1])
    with pytest.raises(ops.RefusedError, match="not one token"):
        ops.update(state, str(before["symbol"]), ops.Update(caused_by="two words"), _NOW)
    That(state.waypoints[-1]).equals(before)


def test_correcting_caused_by_is_not_work() -> None:
    """A citation fix is metadata, like --enables: it leaves last_worked alone."""
    state = _state()
    ops.add(state, ops.Draft("new", caused_by="luthen:W185"), _NOW)
    sym = str(state.waypoints[-1]["symbol"])
    ops.update(
        state, sym, ops.Update(caused_by="luthen-observability:W185"), "2026-10-01T00:00:00Z"
    )
    That(state.waypoints[-1]["last_worked"]).is_same(None)


def test_update_stores_rfc5545_times_as_written_and_clears_them() -> None:
    """DTSTART and DUE are stored verbatim once timevalue accepts them; "" clears (W300).

    life's W9 is a fixed time and its W12 a due day: the two shapes this exists for.
    """
    state = _state()
    at = "TZID=America/New_York:20261001T163000"
    ops.update(state, "W1", ops.Update(dtstart=at, due="20261001"), _NOW)
    That((state.waypoints[0]["dtstart"], state.waypoints[0]["due"])).equals((at, "20261001"))
    ops.update(state, "W1", ops.Update(dtstart="", due=""), _NOW)
    That((state.waypoints[0]["dtstart"], state.waypoints[0]["due"])).equals((None, None))


@pytest.mark.parametrize(
    ("field", "upd"),
    [
        ("dtstart", ops.Update(dtstart="20261001T163000")),
        ("due", ops.Update(due="20261001T163000")),
    ],
)
def test_update_refuses_a_floating_time_and_stores_nothing(field: str, upd: ops.Update) -> None:
    """⚑ A time with no Z and no TZID is refused, naming the field; the waypoint is unchanged."""
    state = _state()
    before = dict(state.waypoints[0])
    with pytest.raises(ops.RefusedError, match=f"{field} .*floating time"):
        ops.update(state, "W1", upd, _NOW)
    That(state.waypoints[0]).equals(before)


def test_update_stores_a_recurrence_as_written_and_clears_it() -> None:
    """An RRULE and its EXDATEs are stored verbatim; '' and () clear them (W309, life:W23)."""
    state = _state()
    rule = "FREQ=MONTHLY;BYMONTHDAY=1"
    upd = ops.Update(dtstart="20261101", rrule=rule, exdates=("20261201",))
    ops.update(state, "W1", upd, _NOW)
    That((state.waypoints[0]["rrule"], state.waypoints[0]["exdates"])).equals((rule, ["20261201"]))
    ops.update(state, "W1", ops.Update(rrule="", exdates=()), _NOW)
    That((state.waypoints[0]["rrule"], state.waypoints[0]["exdates"])).equals((None, None))


@pytest.mark.parametrize(
    ("setup", "upd", "why"),
    [
        (ops.Update(), ops.Update(rrule="FREQ=DAILY"), "rrule needs a DTSTART"),
        # ⚑ checked on the RESULT: clearing the DTSTART a rule counts from is refused too.
        (ops.Update(dtstart="20261101", rrule="FREQ=DAILY"), ops.Update(dtstart=""), "needs a"),
        (ops.Update(dtstart="20261101"), ops.Update(exdates=("20261102",)), "set --rrule first"),
        (ops.Update(dtstart="20261101"), ops.Update(rrule="FREQ=DAILY;COUNT=0"), "COUNT must"),
        (
            ops.Update(dtstart="20261101", rrule="FREQ=DAILY"),
            ops.Update(exdates=("20261102T000000",)),
            "floating time",
        ),
    ],
)
def test_a_recurrence_the_waypoint_cannot_expand_is_refused(
    setup: ops.Update, upd: ops.Update, why: str
) -> None:
    """⚑ An RRULE needs a DTSTART, an EXDATE an RRULE, and both must parse; nothing changes."""
    state = _state()
    ops.update(state, "W1", setup, _NOW)
    before = dict(state.waypoints[0])
    with pytest.raises(ops.RefusedError, match=f"W1: .*{why}"):
        ops.update(state, "W1", upd, _NOW)
    That(state.waypoints[0]).equals(before)


def _monthly() -> State:
    """Build a state whose W1 recurs on the first of each month from 2026-11-01.

    Returns:
        the state.

    """
    state = _state()
    upd = ops.Update(dtstart="20261101", rrule="FREQ=MONTHLY;BYMONTHDAY=1", exdates=("20270101",))
    ops.update(state, "W1", upd, _NOW)
    return state


def test_completing_one_occurrence_records_it_and_the_missed_one_stays_absent() -> None:
    """Life's model (W310): December done, November missed; the map holds December alone.

    A second completion keeps the first stamp, the waypoint stays live, and reopening removes it.
    """
    state = _monthly()
    ops.update(state, "W1", ops.Update(complete_occurrence="20261201"), _NOW)
    ops.update(state, "W1", ops.Update(complete_occurrence="20261201"), "2026-12-02T09:00:00Z")
    w = state.waypoints[0]
    That((w["occurrences"], w["status"])).equals(({"20261201": "20260923T120000Z"}, "ready"))
    ops.update(state, "W1", ops.Update(reopen_occurrence="20261201"), _NOW)
    That(state.waypoints[0]["occurrences"]).is_same(None)


@pytest.mark.parametrize(
    ("upd", "why"),
    [
        (ops.Update(complete_occurrence="20261001"), "is before DTSTART"),
        (ops.Update(complete_occurrence="20261201T000000Z"), "not the same kind of value"),
        (ops.Update(complete_occurrence="20270101"), "is an EXDATE"),
        (ops.Update(complete_occurrence="20261201T000000"), "floating time"),
        (ops.Update(reopen_occurrence="20261201"), "is not complete, so it cannot reopen"),
    ],
)
def test_an_occurrence_no_expansion_could_produce_is_refused(upd: ops.Update, why: str) -> None:
    """⚑ Before DTSTART, the wrong kind of value, an EXDATE, or unparseable: refused, unchanged."""
    state = _monthly()
    before = dict(state.waypoints[0])
    with pytest.raises(ops.RefusedError, match=f"W1: occurrence .*{why}"):
        ops.update(state, "W1", upd, _NOW)
    That(state.waypoints[0]).equals(before)


def test_a_rule_with_completed_occurrences_cannot_be_cleared() -> None:
    """Clearing the RRULE would orphan the completions, so it is refused until they reopen."""
    state = _monthly()
    ops.update(state, "W1", ops.Update(complete_occurrence="20261201"), _NOW)
    with pytest.raises(ops.RefusedError, match="reopen them before clearing it"):
        ops.update(state, "W1", ops.Update(rrule="", exdates=()), _NOW)


def test_done_stamps_completed_once_and_reopening_clears_it() -> None:
    """COMPLETED is a UTC DATE-TIME stamped at the transition to done, never rewritten (W301)."""
    state = _state()
    ops.update(state, "W1", ops.Update(status="done"), _NOW)
    That(state.waypoints[0]["completed"]).equals("20260923T120000Z")
    ops.update(state, "W1", ops.Update(status="done"), "2026-09-24T08:00:00Z")
    That(state.waypoints[0]["completed"]).equals("20260923T120000Z")
    ops.update(state, "W1", ops.Update(status="ready"), _NOW)
    That(state.waypoints[0]["completed"]).is_same(None)


def test_update_sets_the_whole_alarm_list_and_a_bare_flag_clears_it() -> None:
    """Alarms are SET, not merged: each update states the list; () clears it (W279, life:W23)."""
    state = _state()
    both = ("-PT15M", "RELATED=END:-PT2H")
    timed = ops.Update(dtstart="20261001T200000Z", due="20261001", alarms=both)
    ops.update(state, "W1", timed, _NOW)
    That(state.waypoints[0]["alarms"]).equals(list(both))
    ops.update(state, "W1", ops.Update(alarms=("VALUE=DATE-TIME:20261001T190000Z",)), _NOW)
    That(state.waypoints[0]["alarms"]).equals(["VALUE=DATE-TIME:20261001T190000Z"])
    ops.update(state, "W1", ops.Update(alarms=()), _NOW)
    That(state.waypoints[0]["alarms"]).is_same(None)


@pytest.mark.parametrize(
    ("setup", "upd", "why"),
    [
        (ops.Update(), ops.Update(alarms=("-PT15M",)), "relative to DTSTART, which is unset"),
        (ops.Update(), ops.Update(alarms=("RELATED=END:-PT1H",)), "relative to DUE, which is"),
        # ⚑ checked on the RESULT: clearing the time an alarm counts from is refused too.
        (
            ops.Update(dtstart="20261001", alarms=("-PT15M",)),
            ops.Update(dtstart=""),
            "relative to DTSTART",
        ),
        (ops.Update(), ops.Update(alarms=("-15M",)), "not an RFC 5545 TRIGGER"),
    ],
)
def test_an_alarm_the_waypoint_cannot_place_is_refused(
    setup: ops.Update, upd: ops.Update, why: str
) -> None:
    """⚑ A relative TRIGGER needs its anchor on the saved waypoint; refusal changes nothing."""
    state = _state()
    ops.update(state, "W1", setup, _NOW)
    before = dict(state.waypoints[0])
    with pytest.raises(ops.RefusedError, match=f"W1: alarm .*{why}"):
        ops.update(state, "W1", upd, _NOW)
    That(state.waypoints[0]).equals(before)


@pytest.mark.parametrize(
    "draft",
    [
        ops.Draft("  "),
        ops.Draft("t", enables=("mikemol",)),
        # ⚑ nemik 2026-09-25: el-openglo W49/W50/W52/W59 stored "W46,W35" as ONE edge that
        # resolved to nothing. Refused here, never stored.
        ops.Draft("t", enables=("W46,W35",)),
        ops.Draft("t", caused_by="two words"),
    ],
)
def test_a_refused_add_mints_nothing(draft: ops.Draft) -> None:
    """A refused add leaves the counter and the list untouched (validate before minting)."""
    state = _state()
    with pytest.raises(ops.RefusedError, match="nothing minted"):
        ops.add(state, draft, _NOW)
    That((state.doc["counter"], [w["symbol"] for w in state.waypoints])).equals(
        (_COUNTER, ["W1", "W2"])
    )


@pytest.mark.parametrize("where", ["waypoints", "residue"])
def test_add_never_re_mints_a_claimed_symbol(where: str) -> None:
    """⚑⚑ A counter lagging a claimed symbol refuses the add; the symbol is never issued twice.

    Measured on HEAD 2026-09-25 (nemik: rosettapkg W6): counter=5 with W6 in residue minted a
    live W6, a symbol both live and in residue.
    """
    state = _state()
    claimed = f"W{_COUNTER + 1}"
    if where == "residue":
        state.residue.append({"symbol": claimed, "reason": "old", "dropped_at": "d"})
    else:
        state.waypoints.append(_wp(claimed))
    before = copy.deepcopy(state.doc)
    with pytest.raises(ops.RefusedError, match=rf"nothing minted.*{claimed}.*--check"):
        ops.add(state, ops.Draft("new"), _NOW)
    That(state.doc).equals(before)


def test_drop_moves_to_residue_with_the_reason() -> None:
    """Dropping moves a waypoint to residue with its reason."""
    state = _state()
    ops.drop(state, "W1", "superseded", _NOW)
    That(([w["symbol"] for w in state.waypoints], state.residue[-1]["reason"])).equals(
        (["W2"], "superseded")
    )


def test_drop_refuses_a_blank_reason() -> None:
    """A drop without a reason is refused."""
    with pytest.raises(ops.RefusedError, match="reason is required"):
        ops.drop(_state(), "W1", " ", _NOW)


def test_drop_refuses_residue() -> None:
    """Dropping a symbol that is already residue is refused."""
    with pytest.raises(ops.RefusedError, match="is residue"):
        ops.drop(_state(), "W3", "again", _NOW)


@pytest.mark.parametrize("count", ops.NUDGE_TICKS)
def test_the_backoff_ticks_nudge(count: int) -> None:
    """Ticks 1, 2, 4 and 8 nudge."""
    That(ops.action_for(count)).is_same(ops.Action.NUDGE)


def test_tick_sixteen_escalates() -> None:
    """Tick 16 escalates, once."""
    That(ops.action_for(_ESCALATE)).is_same(ops.Action.ESCALATE)


@pytest.mark.parametrize("count", _QUIET)
def test_other_ticks_are_quiet(count: int) -> None:
    """Every other tick is quiet, including after the escalation."""
    That(ops.action_for(count)).is_same(ops.Action.QUIET)


def test_bump_counts_only_blocked_and_not_excluded() -> None:
    """Bumping counts every blocked waypoint not excluded, and nothing else."""
    state = _state(_blocked("W1"), _blocked("W2"), _wp("W4"))
    nudges = ops.bump_blocked(state, frozenset({"W2"}))
    That(
        (
            [(n.symbol, n.ticks, n.action) for n in nudges],
            [w["ticks_blocked"] for w in state.waypoints],
        )
    ).equals(([("W1", 1, ops.Action.NUDGE)], [1, 0, 0]))


def test_bump_does_not_touch_the_heartbeat() -> None:
    """Bumping leaves heartbeat alone (sre rewrote it)."""
    state = _state(_blocked("W1"))
    ops.bump_blocked(state, frozenset())
    That(state.doc["heartbeat"]).equals("h0")


def test_arm_records_job_and_heartbeat() -> None:
    """Arming records the job id and the heartbeat."""
    state = _state()
    ops.arm(state, "job-9", _NOW)
    That((state.doc["job_id"], state.doc["heartbeat"])).equals(("job-9", _NOW))


def test_arm_keeps_the_outgoing_job_as_predecessor() -> None:
    """Re-arming records the outgoing job_id as predecessor_job_id before overwriting it."""
    old, new = "job-old", "job-new"
    state = _state()
    state.doc["job_id"] = old
    ops.arm(state, new, _NOW)
    That((state.doc.get("predecessor_job_id"), state.doc["job_id"])).equals((old, new))


def test_arm_refuses_an_empty_job() -> None:
    """An empty job id is refused."""
    with pytest.raises(ops.RefusedError, match="job id is empty"):
        ops.arm(_state(), "", _NOW)


def test_the_preamble_is_set_and_cleared() -> None:
    """A preamble is stored, and clearing it reports how many lines went."""
    state = _state()
    ops.set_preamble(state, ["a", "b"])
    stored = state.doc["preamble"]
    That((stored, ops.clear_preamble(state), "preamble" in state.doc)).equals(
        (["a", "b"], 2, False)
    )


def test_a_blank_preamble_is_refused() -> None:
    """A preamble of blank lines is refused."""
    with pytest.raises(ops.RefusedError, match="0 non-blank"):
        ops.set_preamble(_state(), ["", " "])


_FOREIGN_EDGE = "luthen-observability:W55"


def test_an_edge_may_name_another_repos_waypoint() -> None:
    """⚑⚑ `repo:W<n>` is a legal edge for --add and --update (nemik, 2026-09-25)."""
    state = _state()
    ops.add(state, ops.Draft("new", enables=("W1", _FOREIGN_EDGE)), _NOW)
    ops.update(state, "W2", ops.Update(enables=(_FOREIGN_EDGE,)), _NOW)
    That((state.waypoints[-1]["enables"], state.waypoints[1]["enables"])).equals(
        (["W1", _FOREIGN_EDGE], [_FOREIGN_EDGE])
    )


@pytest.mark.parametrize("edge", [":W5", "repo:", "repo:X5", "repo:W0", "a b:W5", "repo:W5,W6"])
def test_a_malformed_foreign_edge_is_refused(edge: str) -> None:
    """An empty repo, a missing or zero symbol, a space, or a comma-joined pair is refused."""
    with pytest.raises(ops.RefusedError, match="not W<n>"):
        ops.update(_state(), "W1", ops.Update(enables=(edge,)), _NOW)


@pytest.mark.parametrize(
    ("raw", "why"),
    [
        ({"W1": 1}, "a JSON list"),
        (["W1"], "weights[0] is not an object"),
        ([{"weight": 1}], "weights[0] has no string symbol"),
        ([{"symbol": "W1", "weight": "1"}], "weights[0] W1: weight '1' is not an integer"),
        ([{"symbol": "W1", "weight": True}], "weights[0] W1: weight True is not an integer"),
        (
            [{"symbol": "W1", "weight": 1}, {"symbol": "W1", "weight": 2}],
            "weights name W1 more than once",
        ),
    ],
)
def test_a_malformed_weights_file_is_refused(raw: object, why: str) -> None:
    """A non-list, a bad record or a repeated symbol refuses the whole file, naming why."""
    with pytest.raises(ops.RefusedError, match=re.escape(why)):
        ops.weights_from(raw)


def test_set_weights_writes_nothing_when_one_symbol_is_unknown() -> None:
    """An unknown symbol anywhere refuses before the first write: W1 keeps no weight."""
    state = _state()
    before = copy.deepcopy(state.waypoints)
    with pytest.raises(ops.RefusedError, match="W9"):
        ops.set_weights(state, [("W1", 5), ("W9", 1)], _NOW)
    That(state.waypoints).equals(before)


def test_set_weights_stores_every_weight_and_is_not_work() -> None:
    """Every named waypoint gets its weight, and none is stamped as worked (W117)."""
    state = _state()
    That(ops.set_weights(state, [("W1", 5), ("W2", -1)], _NOW)).equals(_TWO_WEIGHTS)
    stored = {str(w["symbol"]): (w.get("weight"), "last_worked" in w) for w in state.waypoints}
    That(stored).equals({"W1": (5, False), "W2": (-1, False)})


def test_prune_done_frees_a_parent_whose_local_blockers_are_all_done() -> None:
    """Every local blocker done: the item returns to ready (W125, nemik:W55)."""
    state = _state(
        _wp("W4", "done"),
        _wp("W5", "blocked", blocked_on=["W4"], blocked_kind="agent", ticks_blocked=_OLD_TICKS),
    )
    That(ops.prune_done(state)).equals(["W5"])
    w5 = state.waypoints[-1]
    That((w5["status"], w5["blocked_on"], w5["blocked_kind"], w5["ticks_blocked"])).equals(
        ("ready", [], None, 0)
    )


def test_prune_done_keeps_live_foreign_and_agent_blockers() -> None:
    """Only a done LOCAL symbol is pruned; the rest keep the item blocked (W125)."""
    on = ["W1", "W4", "nemik:W4", "nemik-45"]
    state = _state(_wp("W4", "done"), _wp("W5", "blocked", blocked_on=on, blocked_kind="agent"))
    That(ops.prune_done(state)).equals([])
    w5 = state.waypoints[-1]
    That((w5["status"], w5["blocked_on"])).equals(("blocked", ["W1", "nemik:W4", "nemik-45"]))


def test_witness_is_stored_verbatim_and_is_not_work() -> None:
    """--add and --update store the query unread; the update leaves last_worked alone (W131)."""
    query = 'input.pr.merged == true; input.pr.repo == "nemik"'
    state = _state()
    sym = ops.add(state, ops.Draft("t", witness=query, witness_lang="rego"), _NOW)
    ops.update(state, "W1", ops.Update(witness=query, witness_lang="rego"), _NOW)
    added, w1 = ops.find(state, sym), ops.find(state, "W1")
    That((added["witness"], w1["witness"], "last_worked" in w1)).equals((query, query, False))
    That((added["witness_lang"], w1["witness_lang"])).equals(("rego", "rego"))


def test_a_witness_needs_its_declared_language_and_a_language_needs_its_witness() -> None:
    """W1260: a witness with no language, an unknown one, and a language alone are each refused."""
    state = _state()
    with pytest.raises(ops.RefusedError, match="needs its language"):
        ops.update(state, "W1", ops.Update(witness="up == 1"), _NOW)
    with pytest.raises(ops.RefusedError, match="not one of rego, promql"):
        ops.update(state, "W1", ops.Update(witness="up == 1", witness_lang="sql"), _NOW)
    with pytest.raises(ops.RefusedError, match="give --witness with it"):
        ops.update(state, "W1", ops.Update(witness_lang="promql"), _NOW)
    with pytest.raises(ops.RefusedError, match="needs its language"):
        ops.add(state, ops.Draft("t", witness="up == 1"), _NOW)
    Having(ops.find(state, "W1")).lacks("witness")


def test_each_declared_language_is_stored_as_given() -> None:
    """Both languages are accepted and recorded; a card with no witness carries no language."""
    state = _state()
    ops.update(state, "W1", ops.Update(witness="up == 1", witness_lang="promql"), _NOW)
    other = ops.add(state, ops.Draft("t"), _NOW)
    That(ops.find(state, "W1")["witness_lang"]).equals("promql")
    Having(ops.find(state, other)).lacks("witness_lang")


@pytest.mark.parametrize("query", ["", "  ", "a\nb"])
def test_witness_refuses_blank_or_multiline(query: str) -> None:
    """A witness is one non-blank line; the Rego inside it is never parsed (W131)."""
    state = _state()
    with pytest.raises(ops.RefusedError, match="witness"):
        ops.update(state, "W1", ops.Update(witness=query), _NOW)
