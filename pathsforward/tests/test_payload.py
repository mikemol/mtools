# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for the payload: budgeted with the marker counted, refused when nothing fits."""

from __future__ import annotations

from pathlib import Path

import pytest
from mikemol.expect import Having, That, holds, needed

from mikemol.pathsforward import payload as pl
from mikemol.pathsforward.digest import v2
from mikemol.pathsforward.model import State, validate

_STATE_PATH = Path("/repo/.claude/paths-forward.json")

Rec = dict[str, object]

_COPY = Path("/scratch/copy/paths-forward.json")
_LIVE = "/home/someone/github/repo/.claude/paths-forward.json"
_NOW = "2026-09-23T00:00:00Z"
_HUGE_STEP = 7000
_MANY = 30
_LONG_TITLE = 100
_LONG_STEP = 400
_LONG_REASON = 300
_SWEEP = range(500, 20000, 211)
_PRE_LINES = 100
_PRE_WIDTH = 80
_BLOCKED = "W22"
_READY = "W24"
_UNIT = "the unit of work this tick needs"
_ELSEWHERE = "pytest"
_RECONCILE = 4
_WIDE_STEP = 2000
_PROG = "mikemol-paths-forward"
_MODULE = "-m mikemol.pathsforward"
_SENTINEL = "never point GIT_* at the real repo"
_STANDING_LINES = 25
_HOST_OS = "host-os-sentinel"
_MANY_DONE = 1500
_HUNDREDS = 450
_NO_BUDGET = 10**6
_LAST_RUNG_TAIL = (
    "dropped=residue,evidence,host,steps-below-1,titles - read state_path for the rest."
)


def _wp(sym: str, status: str = "ready", **extra: object) -> Rec:
    """Build a waypoint.

    Returns:
        the waypoint.

    """
    w: Rec = {
        "symbol": sym,
        "title": f"title of {sym}",
        "status": status,
        "blocked_on": [],
        "blocked_kind": None,
        "next_bounded_step": f"step of {sym}",
        "evidence": f"evidence of {sym}\nsecond line",
        "ticks_blocked": 0,
    }
    w.update(extra)
    return w


def _state(waypoints: list[Rec], **top: object) -> State:
    """Build a state whose `state_path` KEY names a live file, as mtools' did.

    Returns:
        the state.

    """
    doc: Rec = {
        "counter": len(waypoints) + 1,
        "project_root": "/proj",
        "state_path": _LIVE,
        "job_id": "job-7",
        "waypoints": waypoints,
        "residue": [{"symbol": f"W{len(waypoints) + 1}", "reason": "gone for good"}],
    }
    doc.update(top)
    return validate(doc, _STATE_PATH)


def _build(state: State, budget: int = pl.PAYLOAD_BUDGET) -> str:
    """Build a payload from the copy path.

    Returns:
        the payload.

    """
    return pl.build(pl.Request(state, _COPY, _NOW, budget))


def _big() -> State:
    """Build a state far over budget in full, trimmable by the ladder.

    Returns:
        the state.

    """
    return _state(
        [
            _wp(f"W{i}", title="t" * _LONG_TITLE, next_bounded_step="s" * _LONG_STEP)
            for i in range(1, _MANY + 1)
        ]
    )


def test_a_payload_under_budget_is_not_marked_truncated() -> None:
    """A payload that fits whole carries no truncation marker (sre's was always True)."""
    Having(_build(_state([_wp("W1")]))).lacks("truncated")


def test_the_state_path_is_the_path_read_not_the_files_key() -> None:
    """The payload names the path it was built from, never the document's `state_path` key."""
    text = _build(_state([_wp("W1")]))
    That((f"state_path={_COPY}" in text, _LIVE in text)).equals((True, False))


def test_an_oversize_payload_is_refused() -> None:
    """A top step that cannot fit is refused rather than emitted over budget (D4)."""
    with pytest.raises(pl.PayloadOverBudgetError, match="budget is"):
        _build(_state([_wp("W1", next_bounded_step="x" * _HUGE_STEP)]))


def test_a_big_state_is_trimmed_under_budget_and_says_so() -> None:
    """A state far over budget in full is trimmed under it, and marked truncated."""
    text = _build(_big())
    That((len(text) <= pl.PAYLOAD_BUDGET, "truncated=true" in text)).equals((True, True))


def test_no_payload_is_ever_over_its_budget() -> None:
    """Across a sweep of budgets every payload fits, marker included, or is refused."""
    outcomes: list[str] = []
    for budget in _SWEEP:
        try:
            text = _build(_big(), budget)
        except pl.PayloadOverBudgetError:
            outcomes.append("refused")
            continue
        holds(len(text) <= budget)
        outcomes.append("fit")
    # the positive control: the sweep exercised both outcomes, so the bound was really tested.
    That(set(outcomes)).equals({"refused", "fit"})


def test_residue_is_dropped_first() -> None:
    """The first rung drops residue reasons, and names it."""
    state = _state([_wp("W1")], residue=[{"symbol": "W2", "reason": "r" * _LONG_REASON}])
    trimmed = _build(state, len(_build(state)) - 1)
    Having(trimmed).contains("truncated=true dropped=residue -")


def test_a_done_waypoint_costs_one_line() -> None:
    """A done waypoint is listed by symbol only."""
    text = _build(_state([_wp("W1"), _wp("W2", "done")]))
    That(("  done (1): W2" in text, "step of W2" in text)).equals((True, False))


def test_a_dropped_status_is_not_shown_live() -> None:
    """A waypoint with status=dropped is not printed as live (summit printed it)."""
    Having(_build(_state([_wp("W1"), _wp("W2", "dropped")]))).lacks("step of W2")


def test_evidence_is_the_first_line_only() -> None:
    """Evidence is carried as its first line."""
    text = _build(_state([_wp("W1")]))
    That(("evidence: evidence of W1" in text, "second line" in text)).equals((True, False))


def test_the_standing_rules_are_emitted_verbatim() -> None:
    """`preamble`, `standing` and `host` are emitted as declared (el-openglo, mtools)."""
    state = _state(
        [_wp("W1")],
        preamble="rule one\nrule two",
        standing=["no swarm"],
        host={"venvs": ["a", "b"], "pandoc": "ok"},
    )
    That(pl.rules(state)).equals(
        [
            "preamble:",
            "  rule one",
            "  rule two",
            "standing:",
            "  - no swarm",
            "host:",
            "  venvs=a,b",
            "  pandoc=ok",
        ]
    )


def test_a_list_preamble_is_accepted() -> None:
    """A preamble stored as a list is emitted line by line."""
    That(pl.rules(_state([_wp("W1")], preamble=["a"]))).equals(["preamble:", "  a"])


def test_no_rules_emit_no_block() -> None:
    """Without the three keys there is no block."""
    That(pl.rules(_state([_wp("W1")]))).equals([])


def test_the_standing_rules_survive_the_last_rung() -> None:
    """On the last rung the standing list is present while host and collapsed lines are gone."""
    standing = [f"{_SENTINEL} {i} " + "x" * _PRE_WIDTH for i in range(_STANDING_LINES)]
    text = _build(_state(_big().waypoints, standing=standing, host={"os": _HOST_OS}))
    # the positive control: this really is the last rung, since host and collapsed were dropped.
    That((f"  - {_SENTINEL} 0 " in text, text.endswith(_LAST_RUNG_TAIL), _HOST_OS in text)).equals(
        (True, True, False)
    )


def test_standing_plus_first_step_over_budget_is_refused_with_both_sizes() -> None:
    """Standing rules and a first ready step that cannot fit together are refused, sized."""
    standing = [f"rule {i} " + "x" * _PRE_WIDTH for i in range(_PRE_LINES)]
    first = _wp("W1")
    state = _state([first], standing=standing)
    rules_size = len("\n".join(["standing:", *(f"  - {line}" for line in standing)]))
    with pytest.raises(pl.PayloadOverBudgetError) as caught:
        _build(state)
    message = str(caught.value)
    That(
        (
            f"standing rules are {rules_size} characters" in message,
            f"stanza is {len(pl.stanza(first))}" in message,
        )
    ).equals((True, True))


def test_the_scheduler_verbs_come_from_bindings() -> None:
    """A bound capability is named by its binding; an unbound one by its capability."""
    state = _state([_wp("W1")], bindings={"SCHEDULE_CREATE": "CronCreate"})
    line = pl.header(pl.Request(state, _COPY, _NOW))[-1]
    That(("CronCreate" in line, "SCHEDULE_LIST" in line, "job_id=job-7" in line)).equals(
        (True, True, True)
    )


def test_the_header_carries_the_hash_and_the_build_time() -> None:
    """The header carries the v2 hash and the time it was built, not the heartbeat."""
    state = _state([_wp("W1")], heartbeat="2020-01-01T00:00:00Z")
    line = pl.header(pl.Request(state, _COPY, _NOW))[3]
    That(line).equals(f"counter=2 state_hash={v2(state.waypoints)} generated_at={_NOW}")


def test_the_reconcile_line_names_the_divergence_line_not_an_exit_number() -> None:
    """W1297: a refusal and a divergence may share an exit value, so the line is what to read."""
    line = pl.header(pl.Request(_state([_wp("W1")]), _COPY, _NOW))[4]
    Having(line).contains("a `divergence` line in its output means the FILE wins")
    Having(line).lacks("exit 4")


def test_a_bare_string_blocked_on_is_one_party() -> None:
    """`blocked_on="mikemol"` renders as one party, not as characters."""
    first = pl.stanza(_wp("W1", "blocked", blocked_on="mikemol", blocked_kind="human"))
    Having(first.splitlines()[0]).contains("blocked_on=mikemol(human)")


def test_a_long_line_is_clipped() -> None:
    """A collapsed stanza longer than CLIP is clipped to CLIP with an ellipsis."""
    clipped = pl.clip("y" * (pl.CLIP * 2) + "\nnext")
    That((len(clipped), clipped.endswith("..."))).equals((pl.CLIP, True))


def test_a_short_line_is_kept() -> None:
    """A collapsed stanza within CLIP is its first line unchanged."""
    That(pl.clip("short\nnext")).equals("short")


def test_the_ladder_adds_the_host_rung_only_with_a_host() -> None:
    """The host rung exists only with a host block; every ladder ends collapsed, then done-list."""
    with_host = pl.ladder(1, pl.Sections(host=True))
    without = pl.ladder(1, pl.Sections(host=False))
    That(
        (
            len(with_host) - len(without),
            "host" in with_host[-1].dropped,
            "host" in without[-1].dropped,
            without[-2].dropped[-1],
            without[-1].dropped[-1],
            without[-1].done_list,
        )
    ).equals((1, True, False, "titles", "done-list", False))


def test_a_long_done_list_drops_its_symbols_and_keeps_its_count() -> None:
    """A done list that alone overruns the budget is cut to its count, never refused (W377)."""
    done = [_wp(f"W{i}", "done") for i in range(2, _MANY_DONE + 2)]
    state = _state([_wp("W1"), *done])
    whole = _build(state, _NO_BUDGET)
    text = _build(state)
    last = f"W{_MANY_DONE + 1}"
    # the positive control: the whole list carries the symbols and does not fit the budget.
    That(
        (
            last in whole,
            len(whole) > pl.PAYLOAD_BUDGET,
            last in text,
            f"  done ({_MANY_DONE}): symbols in state_path" in text,
            text.endswith("titles,done-list - read state_path for the rest."),
        )
    ).equals((True, True, False, True, True))


def test_a_ready_waypoint_is_listed_above_a_blocked_one() -> None:
    """A ready W24 is listed above a blocked W22 that precedes it in the file (skill section 3)."""
    blocked = _wp(_BLOCKED, "blocked", blocked_on=["mikemol"], blocked_kind="human")
    text = _build(_state([blocked, _wp(_READY)]))
    holds(text.index(f"  {_READY} [") < text.index(f"  {_BLOCKED} ["))


def test_the_first_ready_step_survives_steps_below_1() -> None:
    """At steps-below-1 the first ready waypoint's step is kept whole below two working ones."""
    ws = [
        _wp(f"W{i}", title="t" * _LONG_TITLE, next_bounded_step="s" * _LONG_STEP)
        for i in range(1, _MANY + 1)
    ]
    ws[0]["status"], ws[1]["status"] = "working", "working"
    ws[1]["next_bounded_step"] = "w" * _WIDE_STEP
    ws[2]["next_bounded_step"] = _UNIT
    text = _build(_state(ws))
    That(("steps-below-1" in text, f"next: {_UNIT}" in text)).equals((True, True))


def test_the_last_rung_still_names_every_live_waypoint() -> None:
    """At the titles rung every live waypoint is still named, by symbol and status.

    ⚑⚑ el-openglo:W97 (mtools:W524): the last rungs once left the lower waypoints out entirely,
    so a payload-only tick believed live ready work did not exist (el-openglo's W188 and W200;
    mtools' W520 on 2026-10-03). The positive control is that this IS the titles rung.
    """
    standing = [f"{_SENTINEL} {i} " + "x" * _PRE_WIDTH for i in range(_STANDING_LINES)]
    state = _state(_big().waypoints, standing=standing)
    text = _build(state)
    missing = [
        str(w["symbol"])
        for w in state.waypoints
        if f"  {w['symbol']} [" not in text and f"{w['symbol']}[ready]" not in text
    ]
    That(("steps-below-1,titles" in text, missing)).equals((True, []))


def test_hundreds_of_blocked_cards_are_counted_not_listed_and_the_ready_one_is_named() -> None:
    """W973: el-openglo's shape, 2 open behind 450 blocked, fits the budget and keeps the open.

    ⚑ The control is the same state with the budget lifted: the listing is over the budget, which
    is the refusal el-openglo measured (7,258 characters against 6,000).
    """
    blocked = [
        _wp(f"W{i}", "blocked", blocked_on=["W1"], blocked_kind="agent")
        for i in range(2, _HUNDREDS + 2)
    ]
    state = _state([_wp("W1"), _wp("W2000", "working"), *blocked])
    text = _build(state)
    holds(len(text) <= pl.PAYLOAD_BUDGET)
    Having(text).contains(f"+{_HUNDREDS} blocked (read state_path)")
    needed("W2000[working]" in text or "  W2000 [" in text)
    Having(text).contains("  W1 [")
    Having(text).lacks("W2[blocked]")
    holds(len(_build(state, _NO_BUDGET)) > pl.PAYLOAD_BUDGET)


def test_a_few_blocked_cards_are_still_named() -> None:
    """W973: a small queue keeps its `also live` line exactly as before."""
    state = _state([_wp("W1"), _wp("W2", "blocked", blocked_on=["W1"], blocked_kind="agent")])
    text = _build(state)
    Having(text).lacks("blocked (read state_path)")
    Having(text).contains("W2")


def test_a_first_ready_step_that_cannot_fit_is_refused() -> None:
    """A first ready step too big for the budget is refused, never collapsed away (D4)."""
    ws = [_wp("W1", "working"), _wp("W2", next_bounded_step="x" * _HUGE_STEP)]
    with pytest.raises(pl.PayloadOverBudgetError, match="budget is"):
        _build(_state(ws))


def test_the_reconcile_command_is_the_running_script(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Run as the console script, the reconcile line names it by its resolved absolute path."""
    script = tmp_path / _PROG
    script.write_text("", encoding="utf-8")
    monkeypatch.setattr("sys.argv", [str(script)])
    line = pl.header(pl.Request(_state([_wp("W1")]), _COPY, _NOW))[_RECONCILE]
    needed(line.startswith(f"Reconcile first: `{script.resolve()} --state {_COPY} --verify "))


def test_the_reconcile_command_is_absolute_when_run_otherwise(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Run by pytest, the command is the venv's script or `<python> -m`, and absolute either way."""
    monkeypatch.setattr("sys.argv", [_ELSEWHERE])
    line = pl.header(pl.Request(_state([_wp("W1")]), _COPY, _NOW))[_RECONCILE]
    command = line.split("`")[1].split(" --state ")[0]
    first = Path(command.split()[0])
    That((first.is_absolute(), first.name == _PROG or command.endswith(_MODULE))).equals(
        (True, True)
    )


def test_header_carries_one_overlap_line_per_shared_tag() -> None:
    """Two live items sharing a touches tag put an OVERLAP line in the header (W123)."""
    state = _state([_wp("W1", touches=["t"]), _wp("W2", touches=["t"]), _wp("W3", touches=["u"])])
    lines = pl.header(pl.Request(state, _COPY, _NOW))
    That([ln for ln in lines if ln.startswith("OVERLAP")]).equals(["OVERLAP t: W1,W2"])


def test_stanza_carries_the_witness_only_when_set() -> None:
    """A witnessed waypoint shows its query line; an unwitnessed one is unchanged (W131)."""
    query = 'data.nemik.merged["W5"]'
    lines = pl.stanza(_wp("W5", witness=query)).splitlines()
    That((lines[2], len(pl.stanza(_wp("W5")).splitlines()))).equals((f"      witness: {query}", 3))


def test_stanza_carries_the_rfc5545_times_only_when_set() -> None:
    """A dated waypoint shows a when line for the next tick; an undated one is unchanged (W300)."""
    lines = pl.stanza(_wp("W5", dtstart="20261001T203000Z", due="20261002")).splitlines()
    That((lines[2], len(pl.stanza(_wp("W5")).splitlines()))).equals(
        ("      when: dtstart=20261001T203000Z due=20261002", 3)
    )


def test_a_stanza_names_a_long_blocker_list_up_to_the_cap_and_counts_the_rest() -> None:
    """W1041: hundreds of blockers print LIST_CAP symbols and `(+N more)`; a short list is whole."""
    many = [f"W{n}" for n in range(1, _HUNDREDS + 1)]
    line = pl.stanza(_wp("W5", "blocked", blocked_on=many, blocked_kind="agent")).splitlines()[0]
    listed = line.split("blocked_on=")[1].split("(agent)")[0]
    That(listed).equals(",".join(many[: pl.LIST_CAP]) + f"(+{_HUNDREDS - pl.LIST_CAP} more)")
    short = pl.stanza(_wp("W5", "blocked", blocked_on=["W1", "W2"], blocked_kind="agent"))
    Having(short).contains("blocked_on=W1,W2(agent)")


def test_a_list_exactly_at_the_cap_is_not_marked() -> None:
    """The boundary: LIST_CAP symbols print whole, and one more prints `(+1 more)`."""
    at = [f"W{n}" for n in range(pl.LIST_CAP)]
    That(pl.capped(at)).equals(",".join(at))
    needed(pl.capped([*at, "W99"]).endswith("(+1 more)"))


def test_stanza_carries_each_alarm_on_the_when_line() -> None:
    """The next tick sees every alarm beside the time it counts from (W279)."""
    w = _wp("W5", due="20261002", alarms=["RELATED=END:-PT2H", "VALUE=DATE-TIME:20261001T190000Z"])
    That(pl.stanza(w).splitlines()[2]).equals(
        "      when: due=20261002 alarm=RELATED=END:-PT2H alarm=VALUE=DATE-TIME:20261001T190000Z"
    )
