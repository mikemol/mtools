# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The plan-admit-apply flow: every gate stops the apply, and only a whole verdict passes (W1855).

⚑ THE APPLY IS REACHED ONLY THROUGH ITS GATES, AND EACH GATE IS TESTED ALONE: no verdict, a verdict
for another root, a moved resource set, an unproven precondition and a missing terminal each leave
the apply uncalled, while the control applies exactly once. Afterwards a failed apply is recorded
and denied, a witness that cannot run after a success is loud, and an unwritable ledger says the
apply happened.
"""

import json
import os
import sys
from dataclasses import dataclass, field
from pathlib import Path

import pytest
from mikemol.expect import Having, That, holds, instance, needed

from mikemol.waldo import planflow, planinterlock, planjson, planledger, planverdict
from mikemol.waldo.planconfig import PlanConfig

_NOW = "2026-10-23T12:00:00Z"
RUN_ID = "caller-run-7"
_TOOLS = {"tofu", "opa", "git", "probe", "reader"}
_GONE = "tty gone"


def _plan_text(address: str, action: str) -> str:
    change: dict[str, object] = {"actions": [action]}
    resource: dict[str, object] = {"address": address, "change": change}
    doc: dict[str, object] = {"resource_changes": [resource]}
    return json.dumps(doc)


def _held_plan() -> str:
    # A plan whose configuration holds portage.row, so an exclude of it names something real.
    config: dict[str, object] = {"root_module": {"resources": [{"address": "portage.row"}]}}
    doc: dict[str, object] = {"resource_changes": [], "configuration": config}
    return json.dumps(doc)


def _opa_text(deny: list[str], withheld: list[str]) -> str:
    value: dict[str, object] = {"deny": deny, "withheld": withheld}
    expr: dict[str, object] = {"value": value}
    result: dict[str, object] = {"expressions": [expr]}
    doc: dict[str, object] = {"result": [result]}
    return json.dumps(doc)


def _declare_rule(tmp: Path, rule: dict[str, object]) -> None:
    folder = tmp / "policy" / "preconditions"
    folder.mkdir()
    declared: dict[str, object] = {"rules": [rule]}
    (folder / "data.json").write_text(json.dumps(declared), encoding="utf-8")


@dataclass
class _Done:
    returncode: int
    stdout: str = ""
    stderr: str = ""


@dataclass
class _Host:
    # A Tools that plays tofu, opa, git and a witness probe, and records what was run.
    deny: list[str] = field(default_factory=list)
    withheld: list[str] = field(default_factory=list)
    plan_json: str = field(default_factory=lambda: _plan_text("a.x", "create"))
    show_text: str = "Plan: 1 to add\n"
    apply_exit: int = 0
    witness_exit: int = 0
    writes_plan: bool = True
    tofu_version: str = "OpenTofu v1.10.6-dev\non linux_amd64\n"
    applied: int = 0
    readings: list[str] = field(default_factory=list)
    calls: list[tuple[str, tuple[str, ...]]] = field(default_factory=list)
    fed: list[tuple[tuple[str, ...], str | None]] = field(default_factory=list)

    def find(self, name: str) -> Path | None:
        self.calls.append(("find", (name,)))
        return Path("/bin") / name if name in _TOOLS else None

    def _opa(self, args: tuple[str, ...]) -> _Done:
        if args == ("version",):
            return _Done(0, "Version: 1.20.2\n")
        return _Done(0, _opa_text(self.deny, self.withheld))

    def _tofu(self, args: tuple[str, ...]) -> _Done:
        if args == ("version",):
            return _Done(0, self.tofu_version)
        sub = args[1]
        if sub == "plan":
            out = next(a for a in args if a.startswith("-out="))[len("-out=") :]
            if self.writes_plan:
                Path(out).write_bytes(b"PLANBYTES")
            return _Done(0 if self.writes_plan else 1, "", "" if self.writes_plan else "no plan")
        if sub == "apply":
            self.applied += 1
            return _Done(self.apply_exit, "applied\n")
        return _Done(0, self.plan_json if "-json" in args else self.show_text)

    def run(
        self, tool: Path, *args: str, cwd: Path | None = None, stdin_text: str | None = None
    ) -> _Done:
        self.calls.append((tool.name, (*args, str(cwd), str(stdin_text))[: len(args)]))
        if tool.name == "opa":
            self.fed.append((args, stdin_text))
            return self._opa(args)
        if tool.name == "git":
            return _Done(0, "abc123\n")
        if tool.name == "tofu":
            return self._tofu(args)
        if tool.name == "reader":
            return _Done(0, self.readings.pop(0) if self.readings else "")
        return _Done(self.witness_exit)

    def run_bounded(
        self, tool: Path, *args: str, cwd: Path | None = None, cpu_seconds: int
    ) -> _Done:
        return self.run(tool, *args, cwd=cwd, stdin_text=str(cpu_seconds))


@dataclass
class _World:
    tmp: Path
    host: _Host
    out: list[str] = field(default_factory=list)
    interactive: bool = False
    reply: str = "y"
    pre_plan_exit: int | None = None
    fields: dict[str, object] = field(default_factory=dict)
    exits: planflow.ExitCodes = planflow.LUTHEN
    tofu: Path = Path("/bin/tofu")
    opa: Path = Path("/bin/opa")
    config: PlanConfig = field(init=False)
    root: Path = field(init=False)
    plan: Path = field(init=False)

    def __post_init__(self) -> None:
        (self.tmp / "policy").mkdir()
        (self.tmp / "policy" / "plan.rego").write_text("package luthen.plan\n", encoding="utf-8")
        self.root = self.tmp / "terraform" / "stage2"
        (self.root / ".terraform").mkdir(parents=True)
        self.plan = self.tmp / "p.tfplan"
        self.config = PlanConfig(
            root=self.tmp,
            terraform=self.tmp / "terraform",
            policy=self.tmp / "policy",
            rego_package="luthen",
            opa_pin="1.20.2",
            user_state=self.tmp / "state",
            trusted_uid=os.getuid(),
            preconditions_required=False,
        )

    def seams(self) -> planflow.Seams:
        return planflow.Seams(
            tools=self.host,
            config=self.config,
            now=lambda: _NOW,
            euid=os.getuid(),
            out=self.out.append,
            pre_plan=lambda _root: self.pre_plan_exit,
            interactive=self.interactive,
            answer=lambda: self.reply,
            exits=self.exits,
            run_fields=lambda: self.fields,
        )

    def binaries(self) -> tuple[Path, Path]:
        return self.tofu, self.opa

    def judge(self, excludes: tuple[str, ...] = ()) -> int:
        flags = ((), (), excludes)
        return planflow.judge(self.seams(), self.binaries(), self.root, self.plan, flags)

    def apply(self, *, yes: bool = True, run_id: str = RUN_ID) -> int:
        how = planflow.Apply(run_id, yes)
        return planflow.confirm_and_apply(self.seams(), self.tofu, self.root, self.plan, how)

    def declare_witness(self, entry: dict[str, object] | None = None) -> None:
        folder = self.tmp / "policy" / "witnesses"
        folder.mkdir()
        declared: dict[str, object] = {"roots": {"stage2": entry or {"tool": "probe"}}}
        (folder / "data.json").write_text(json.dumps(declared), encoding="utf-8")

    def text(self) -> str:
        return "".join(self.out)


def _world(tmp: Path, host: _Host | None = None) -> _World:
    return _World(tmp, host or _Host())


def test_an_excluded_address_is_planned_around_and_recorded_as_deferred(tmp_path: Path) -> None:
    """W2872: -exclude reaches tofu, the scope file and the sealed verdict, never read as clean."""
    world = _world(tmp_path, _Host(plan_json=_held_plan()))
    That(world.judge(("portage.row",))).equals(planflow.EXIT_OK)
    planned = [args for name, args in world.host.calls if name == "tofu" and "plan" in args]
    needed(any("-exclude=portage.row" in args for args in planned))
    scope = world.plan.with_suffix(".scope.json").read_text(encoding="utf-8")
    Having(scope).contains('"excludes": ["portage.row"]')
    doc = planverdict.load_verdict(world.config, world.plan)
    doc = instance(doc, dict)
    That(doc["deferred"]).equals(["portage.row"])


def test_an_exclude_naming_nothing_the_plan_holds_stops_and_records_no_verdict(
    tmp_path: Path,
) -> None:
    """W2872: a deferral that matches nothing would look like one, so it is refused by name."""
    world = _world(tmp_path, _Host(plan_json=_held_plan()))
    That(world.judge(("no.such",))).equals(world.exits.stopped)
    Having(world.text()).contains("no.such: names no resource of the configuration")
    instance(planverdict.load_verdict(world.config, world.plan), str)


def test_a_tofu_that_cannot_exclude_stops_the_plan_instead_of_planning_wide(tmp_path: Path) -> None:
    """W2872: below v1.9 the plan step fails loudly and no whole plan is made."""
    world = _world(tmp_path, _Host(tofu_version="OpenTofu v1.8.2\n"))
    That(world.judge(("portage.row",))).equals(world.exits.stopped)
    Having(world.text()).contains("cannot -exclude")
    holds(not any("plan" in args for name, args in world.host.calls if name == "tofu"))
    holds(not world.plan.exists())


def test_a_plan_with_no_exclude_never_asks_tofu_its_version(tmp_path: Path) -> None:
    """W2872: the guard costs nothing, and changes nothing, when nothing is excluded."""
    world = _world(tmp_path, _Host(tofu_version="OpenTofu v1.8.2\n"))
    That(world.judge()).equals(planflow.EXIT_OK)
    Having(world.host.calls).lacks(("tofu", ("version",)))


def test_a_clean_plan_is_judged_ok_and_its_verdict_loads(tmp_path: Path) -> None:
    """The control: no denial, no hold, exit 0, a sealed verdict the apply can read back."""
    world = _world(tmp_path)
    That(world.judge()).equals(planflow.EXIT_OK)
    Having(world.text()).contains("0 deny, 0 withheld")
    doc = planverdict.load_verdict(world.config, world.plan)
    doc = instance(doc, dict)
    That((doc["root"], doc["changes"])).equals(("stage2", ["a.x:create"]))


def test_a_denial_is_exit_one_with_its_message_and_is_recorded(tmp_path: Path) -> None:
    """DENY prints the message, records exit 1, and the plan is then refused at apply time."""
    world = _world(tmp_path, _Host(deny=["D1"]))
    That(world.judge()).equals(planflow.EXIT_DENY)
    Having(world.text()).contains("  DENY  D1")
    Having(str(planverdict.load_verdict(world.config, world.plan))).contains(
        "was not admitted (exit 1)"
    )


def test_a_withheld_check_and_an_unproven_precondition_are_exit_three(tmp_path: Path) -> None:
    """HELD lines for opa's withheld and for a precondition that is not proven."""
    world = _world(tmp_path, _Host(withheld=["W1"]))
    before: dict[str, object] = {"kind": "applied", "root": "stage2", "address": "a.before"}
    rule: dict[str, object] = {
        "name": "order",
        "root": "stage2",
        "when": ["a.*"],
        "requires": [before],
    }
    _declare_rule(tmp_path, rule)
    That(world.judge()).equals(planflow.EXIT_WITHHELD)
    Having(world.text()).contains("  HELD  W1")
    Having(world.text()).contains("  HELD  PRECONDITION order:")


def test_a_plan_that_cannot_be_made_is_exit_two_not_a_verdict(tmp_path: Path) -> None:
    """No planfile: the reason is said and nothing is recorded."""
    world = _world(tmp_path, _Host(writes_plan=False))
    That(world.judge()).equals(planflow.EXIT_STOPPED)
    Having(world.text()).contains("opa_plan A: tofu plan produced no planfile")
    holds(not (tmp_path / "state").exists())


def test_a_consumers_exit_numbers_replace_every_failing_code_and_ok_stays_zero(
    tmp_path: Path,
) -> None:
    """Each failing outcome speaks the consumer's number; success is 0 for everyone (W1858)."""
    mine = planflow.ExitCodes(deny=40, stopped=70, withheld=60, witness=90)
    hosts = {
        "a": _Host(deny=["D1"]),
        "b": _Host(withheld=["W1"]),
        "c": _Host(writes_plan=False),
        "d": _Host(),
        "e": _Host(apply_exit=1),
    }
    worlds: dict[str, _World] = {}
    for name, host in hosts.items():
        (tmp_path / name).mkdir()
        worlds[name] = _world(tmp_path / name, host)
        worlds[name].exits = mine
    That(worlds["a"].judge()).equals(mine.deny)
    That(worlds["b"].judge()).equals(mine.withheld)
    That(worlds["c"].judge()).equals(mine.stopped)
    That(worlds["d"].judge()).equals(planflow.EXIT_OK)
    That(worlds["d"].apply(yes=False)).equals(mine.stopped)
    That(worlds["d"].apply()).equals(mine.witness)
    worlds["e"].judge()
    That(worlds["e"].apply()).equals(mine.deny)


def test_an_admitted_plan_applies_once_and_a_passing_witness_is_exit_zero(tmp_path: Path) -> None:
    """The control: judge, apply with assume_yes, witness passes, the ledger holds the apply."""
    world = _world(tmp_path)
    world.declare_witness()
    That(world.judge()).equals(planflow.EXIT_OK)
    That(world.apply()).equals(planflow.EXIT_OK)
    That(world.host.applied).equals(1)
    ledger = planledger.ledger_path(world.config, "stage2")
    entry = planjson.parse_object(ledger.read_text(encoding="utf-8")) or {}
    That((entry["apply_exit"], entry["root"], entry["commit"])).equals((0, "stage2", "abc123"))
    That(entry["witness"]).equals({"status": "pass", "exit": 0, "why": None})
    needed(planledger.ledger_intact(ledger))


_READING: dict[str, object] = {"tool": "reader", "advances": "digest", "fresh_since": "as_of"}


def _reading_json(digest: str, as_of: str = _NOW) -> str:
    reading: dict[str, object] = {"digest": digest, "as_of": as_of}
    return json.dumps(reading)


def test_a_reading_that_advanced_and_is_fresh_makes_the_witness_pass(tmp_path: Path) -> None:
    """Taken before the apply and again after, the digest moved and the timestamp is not stale."""
    world = _world(tmp_path, _Host(readings=[_reading_json("aaa"), _reading_json("bbb")]))
    world.declare_witness({"tool": "probe", "reading": _READING})
    That(world.judge()).equals(planflow.EXIT_OK)
    That(world.apply()).equals(planflow.EXIT_OK)
    Having(world.text()).contains("opa_plan witness: pass")


def test_a_reading_that_did_not_advance_fails_a_witness_whose_exit_was_zero(
    tmp_path: Path,
) -> None:
    """A no-op or failed apply leaves the digest as it was: exit 0 alone no longer passes."""
    world = _world(tmp_path, _Host(readings=[_reading_json("aaa"), _reading_json("aaa")]))
    world.declare_witness({"tool": "probe", "reading": _READING})
    world.judge()
    That(world.apply()).equals(planflow.EXIT_WITNESS)
    Having(world.text()).contains("did not advance")


def test_a_reading_with_a_when_is_taken_only_for_a_plan_that_touches_its_addresses(
    tmp_path: Path,
) -> None:
    """W1943: a no-advance on an apply that leaves the reading's resources alone is no failure."""
    still = [_reading_json("aaa"), _reading_json("aaa")]
    (tmp_path / "other").mkdir()
    (tmp_path / "touched").mkdir()
    other = _world(tmp_path / "other", _Host(readings=list(still)))
    other.declare_witness(
        {"tool": "probe", "reading": {**_READING, "when": {"plan_touches": ["module.none"]}}}
    )
    other.judge()
    That(other.apply()).equals(planflow.EXIT_OK)
    Having(other.text()).lacks("did not advance")
    touched = _world(tmp_path / "touched", _Host(readings=list(still)))
    touched.declare_witness(
        {"tool": "probe", "reading": {**_READING, "when": {"plan_touches": ["a.x"]}}}
    )
    touched.judge()
    That(touched.apply()).equals(planflow.EXIT_WITNESS)
    Having(touched.text()).contains("did not advance")


def test_a_reading_that_cannot_be_taken_before_the_apply_stops_it(tmp_path: Path) -> None:
    """No reading, no apply: the witness could not be judged afterwards, so nothing is applied."""
    world = _world(tmp_path)
    world.declare_witness({"tool": "probe", "reading": {"tool": "gone", "advances": ""}})
    world.judge()
    That(world.apply()).equals(planflow.LUTHEN.withheld)
    That(world.host.applied).equals(0)
    Having(world.text()).contains("reading tool 'gone' not found")


def test_an_interlock_the_consumer_hands_in_is_recorded_beside_the_apply_it_gated(
    tmp_path: Path,
) -> None:
    """The ledger entry carries the gate's kind, a hash of its facts and its result (W1867)."""
    world = _world(tmp_path)
    world.declare_witness()
    facts: dict[str, object] = {"zone": "example.com", "secret": "hunter2"}
    world.fields = planinterlock.ledger_field("dns_zone", facts, [])
    world.judge()
    world.apply()
    ledger = planledger.ledger_path(world.config, "stage2")
    entry = planjson.parse_object(ledger.read_text(encoding="utf-8")) or {}
    recorded = planjson.as_object(entry["interlock"])
    That((recorded["kind"], recorded["met"], recorded["defer"])).equals(("dns_zone", True, []))
    Having(ledger.read_text(encoding="utf-8")).lacks("hunter2")


def test_a_witness_that_cannot_run_after_a_success_is_exit_four_and_loud(tmp_path: Path) -> None:
    """No witness declared for the root: the apply happened, and that is said."""
    world = _world(tmp_path)
    world.judge()
    That(world.apply()).equals(planflow.EXIT_WITNESS)
    Having(world.text()).contains("THE APPLY HAPPENED but its witness did not pass")


def _stepping_seams(world: _World) -> tuple[planflow.Seams, list[str]]:
    # A clock that moves on every read and notes each reading: every call to now() is a later
    # second than the one before, so a stamp can be told from a fresh read of the clock.
    stamps: list[str] = []
    clock = iter(f"2026-10-23T12:00:{second:02d}Z" for second in range(60))

    def now() -> str:
        stamps.append(next(clock))
        return stamps[-1]

    seams = planflow.Seams(
        tools=world.host,
        config=world.config,
        now=now,
        euid=os.getuid(),
        out=world.out.append,
    )
    return seams, stamps


def test_an_entry_records_when_the_apply_began_before_when_it_was_written(tmp_path: Path) -> None:
    """W2456: `started` is the Prior stamp, the first clock read, and `when` is the last one."""
    world = _world(tmp_path)
    world.declare_witness()
    world.judge()
    seams, stamps = _stepping_seams(world)
    how = planflow.Apply(RUN_ID, assume_yes=True)
    code = planflow.confirm_and_apply(seams, world.tofu, world.root, world.plan, how)
    That(code).equals(planflow.EXIT_OK)
    ledger = planledger.ledger_path(world.config, "stage2")
    entry = planjson.parse_object(ledger.read_text(encoding="utf-8")) or {}
    That(entry["started"]).equals(stamps[0])
    That(entry["when"]).equals(stamps[-1])
    holds(stamps[0] < stamps[-1])


def test_a_failed_apply_records_when_it_began_too(tmp_path: Path) -> None:
    """The attempt is in the ledger with its start: a failed apply began, whatever its exit."""
    world = _world(tmp_path, _Host(apply_exit=1))
    world.declare_witness()
    world.judge()
    seams, stamps = _stepping_seams(world)
    how = planflow.Apply(RUN_ID, assume_yes=True)
    code = planflow.confirm_and_apply(seams, world.tofu, world.root, world.plan, how)
    That(code).equals(planflow.EXIT_DENY)
    ledger = planledger.ledger_path(world.config, "stage2")
    entry = planjson.parse_object(ledger.read_text(encoding="utf-8")) or {}
    That(entry["started"]).equals(stamps[0])
    That(entry["when"]).equals(stamps[-1])
    holds(stamps[0] < stamps[-1])


def test_a_failed_apply_is_exit_one_recorded_with_no_witness_run(tmp_path: Path) -> None:
    """The attempt is in the ledger, the witness is not-run, the exit is DENY."""
    world = _world(tmp_path, _Host(apply_exit=1))
    world.declare_witness()
    world.judge()
    That(world.apply()).equals(planflow.EXIT_DENY)
    ledger = planledger.ledger_path(world.config, "stage2")
    entry = planjson.parse_object(ledger.read_text(encoding="utf-8")) or {}
    That(entry["apply_exit"]).equals(1)
    That(planjson.as_object(entry["witness"])["status"]).equals("not-run")


@pytest.mark.parametrize(("exit_code", "mine"), [(0, "caller-ok"), (1, "caller-failed")])
def test_the_row_carries_the_run_id_the_caller_passed_applied_or_failed(
    tmp_path: Path, exit_code: int, mine: str
) -> None:
    """W2767: the id rides the apply path into the row, for a success and for a failed apply."""
    world = _world(tmp_path, _Host(apply_exit=exit_code))
    world.declare_witness()
    world.judge()
    world.apply(run_id=mine)
    ledger = planledger.ledger_path(world.config, "stage2")
    entry = planjson.parse_object(ledger.read_text(encoding="utf-8")) or {}
    That(entry["run_id"]).equals(mine)


def test_the_callers_id_overwrites_one_the_consumers_own_fields_carry(tmp_path: Path) -> None:
    """W2767, REV 4 clause B: written after `run_fields`, never compared with it, one key once."""
    world = _world(tmp_path)
    world.declare_witness()
    world.fields = {"run_id": "minted-by-the-consumer", "kind": "kept"}
    world.judge()
    world.apply(run_id="the-callers")
    ledger = planledger.ledger_path(world.config, "stage2")
    text = ledger.read_text(encoding="utf-8")
    entry = planjson.parse_object(text) or {}
    That((entry["run_id"], entry["kind"])).equals(("the-callers", "kept"))
    Having(text).lacks("minted-by-the-consumer")


def test_an_unwritable_ledger_is_loud_after_a_success(tmp_path: Path) -> None:
    """The ledger directory cannot be made: NOT WRITTEN, THE APPLY HAPPENED, exit witness."""
    world = _world(tmp_path)
    world.declare_witness()
    world.judge()
    (tmp_path / "state" / "apply-ledger.jsonl").mkdir()
    That(world.apply()).equals(planflow.EXIT_WITNESS)
    Having(world.text()).contains("NOT WRITTEN")


def test_no_verdict_or_another_roots_verdict_never_reaches_the_apply(tmp_path: Path) -> None:
    """A planfile never judged, and one judged for another root, are refused with exit two."""
    world = _world(tmp_path)
    world.plan.write_bytes(b"PLANBYTES")
    That(world.apply()).equals(planflow.EXIT_STOPPED)
    That(world.host.applied).equals(0)
    world.judge()
    other = world.tmp / "terraform" / "other"
    (other / ".terraform").mkdir(parents=True)
    how = planflow.Apply(RUN_ID, assume_yes=True)
    got = planflow.confirm_and_apply(world.seams(), world.tofu, other, world.plan, how)
    That(got).equals(planflow.EXIT_STOPPED)
    Having(world.text()).contains("judged for root 'stage2', not 'other'")
    That(world.host.applied).equals(0)


def test_a_moved_resource_set_is_refused_before_the_apply(tmp_path: Path) -> None:
    """If the planfile now acts on other resources than the judged set, nothing is applied."""
    world = _world(tmp_path)
    world.judge()
    world.host.plan_json = _plan_text("b.y", "delete")
    That(world.apply()).equals(planflow.EXIT_STOPPED)
    Having(world.text()).contains("is not the judged set")
    That(world.host.applied).equals(0)


def test_an_unproven_precondition_at_apply_time_is_exit_three_and_not_applied(
    tmp_path: Path,
) -> None:
    """The precondition may have moved since the plan: it is checked again before applying."""
    world = _world(tmp_path)
    probe: dict[str, object] = {"kind": "witness", "tool": "probe"}
    rule: dict[str, object] = {
        "name": "order",
        "root": "stage2",
        "when": ["a.*"],
        "requires": [probe],
    }
    _declare_rule(tmp_path, rule)
    That(world.judge()).equals(planflow.EXIT_OK)
    world.host.witness_exit = 1
    That(world.apply()).equals(planflow.EXIT_WITHHELD)
    Having(world.text()).contains("a declared precondition is not proven")
    That(world.host.applied).equals(0)


def test_without_assume_yes_it_needs_a_terminal_and_a_yes(tmp_path: Path) -> None:
    """No terminal is exit two, a no is exit two, a yes applies; assume_yes replaces the human."""
    world = _world(tmp_path)
    world.judge()
    That(world.apply(yes=False)).equals(planflow.EXIT_STOPPED)
    Having(world.text()).contains("no terminal to confirm on")
    world.interactive, world.reply = True, "n"
    That(world.apply(yes=False)).equals(planflow.EXIT_STOPPED)
    Having(world.text()).contains("not applied")
    That(world.host.applied).equals(0)
    world.reply = "y"
    world.apply(yes=False)
    That(world.host.applied).equals(1)


def test_a_plan_of_no_ops_is_nothing_to_apply_and_asks_nothing(tmp_path: Path) -> None:
    """A plan whose every action is a no-op is exit zero with no apply and no question."""
    world = _world(tmp_path, _Host(plan_json=_plan_text("a.x", "no-op")))
    world.judge()
    That(world.apply(yes=False)).equals(planflow.EXIT_OK)
    Having(world.text()).contains("nothing to apply")
    That(world.host.applied).equals(0)


def test_rendered_text_saying_no_changes_does_not_skip_a_plan_with_real_creates(
    tmp_path: Path,
) -> None:
    """W2765: `tofu show` renders a planned file's content, so the phrase can be in a real plan."""
    world = _world(tmp_path, _Host(show_text='  + content = "No changes."\nPlan: 1 to add\n'))
    world.declare_witness()
    world.judge()
    That(world.apply()).equals(planflow.EXIT_OK)
    That(world.host.applied).equals(1)
    Having(world.text()).lacks("nothing to apply")


def test_an_output_only_change_is_applied(tmp_path: Path) -> None:
    """A plan with no resource action and one changed output still has work."""
    output: dict[str, object] = {"actions": ["create"]}
    plan: dict[str, object] = {"resource_changes": [], "output_changes": {"o": output}}
    world = _world(tmp_path, _Host(plan_json=json.dumps(plan)))
    world.declare_witness()
    world.judge()
    That(world.apply()).equals(planflow.EXIT_OK)
    That(world.host.applied).equals(1)


def test_a_plan_with_no_resource_changes_list_is_refused_not_read_as_empty(
    tmp_path: Path,
) -> None:
    """W2765: a JSON that cannot be decided from is stopped, never `nothing to apply`."""
    bare: dict[str, object] = {"format_version": "1.2"}
    world = _world(tmp_path, _Host(plan_json=json.dumps(bare)))
    world.judge()
    That(world.apply()).equals(planflow.EXIT_STOPPED)
    Having(world.text()).contains("no resource_changes list")
    Having(world.text()).lacks("nothing to apply")
    That(world.host.applied).equals(0)


def test_preflight_returns_the_binaries_or_the_code_that_stops_the_run(tmp_path: Path) -> None:
    """Tools and a pre-plan check: refused is two, a held pre-plan is its code, none passes."""
    world = _world(tmp_path)
    That(planflow.preflight(world.seams(), world.root)).equals(world.binaries())
    world.pre_plan_exit = planflow.EXIT_WITHHELD
    That(planflow.preflight(world.seams(), world.root)).equals(planflow.EXIT_WITHHELD)
    bare = tmp_path / "terraform" / "bare"
    bare.mkdir()
    That(planflow.preflight(world.seams(), bare)).equals(planflow.EXIT_STOPPED)
    Having(world.text()).contains("opa_plan S: REFUSED")


class _Dead:
    # A stdout that has gone away, as after an ssh drop.
    @staticmethod
    def write(_text: str) -> int:
        raise OSError(_GONE)

    @staticmethod
    def flush() -> None:
        raise OSError(_GONE)


def test_the_default_seams_run_no_pre_plan_check_and_answer_nothing(tmp_path: Path) -> None:
    """A consumer that supplies neither gets the binaries from preflight and a no at the prompt."""
    world = _world(tmp_path)
    plain = planflow.Seams(
        tools=world.host, config=world.config, now=lambda: _NOW, euid=os.getuid(), interactive=True
    )
    That(planflow.preflight(plain, world.root)).equals(world.binaries())
    That(plain.pre_plan(world.root)).is_same(None)
    instance(plain.answer(), str)
    holds(not plain.answer())
    holds(not plain.rerun_hint)


def test_say_writes_and_flushes_and_survives_a_gone_terminal(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """The apply and its ledger line must not die when stdout is a dead tty or closed pipe."""
    planflow.say("hello\n")
    That(capsys.readouterr().out).equals("hello\n")
    monkeypatch.setattr("sys.stdout", _Dead())
    planflow.say("lost\n")


_CANARY = "CANARY-PLAN-VALUE"


@dataclass
class _Spy:
    # Every path opened for writing while `paths` is a list. An audit hook cannot be removed, so
    # it is added once and stays silent while the list is None.
    paths: list[Path] | None = None

    def hear(self, event: str, args: tuple[object, ...]) -> None:
        if self.paths is None or event != "open":
            return
        path, mode, flags = args
        writing = isinstance(mode, str) and bool(set("wax+") & set(mode))
        writing = writing or (isinstance(flags, int) and bool(flags & (os.O_WRONLY | os.O_RDWR)))
        if writing and isinstance(path, str | bytes):
            self.paths.append(Path(os.fsdecode(path)))


_SPY = _Spy()
sys.addaudithook(_SPY.hear)


def _canary_plan() -> str:
    after: dict[str, object] = {"result": _CANARY}
    change: dict[str, object] = {"actions": ["create"], "after": after}
    row: dict[str, object] = {"address": "a.x", "change": change}
    document: dict[str, object] = {"format_version": "1.2", "resource_changes": [row]}
    return json.dumps(document)


def _interrupted(_args: tuple[str, ...]) -> _Done:
    raise KeyboardInterrupt


def _opa_fails(_args: tuple[str, ...]) -> _Done:
    return _Done(2, _CANARY, "boom " + "x")


@pytest.mark.parametrize("path", ["admitted", "denied", "opa-failed", "unheld", "interrupted"])
def test_no_file_the_judging_writes_holds_anything_of_the_plan(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    """W3395: every open for writing under `judge` is spied, on every way out of it."""
    host = _Host(plan_json=_canary_plan(), deny=["no"] if path == "denied" else [])
    world = _world(tmp_path, host)
    if path == "opa-failed":
        monkeypatch.setattr(world.host, "_opa", _opa_fails)
    if path == "interrupted":
        monkeypatch.setattr(world.host, "_opa", _interrupted)
    excludes = ("module.nope",) if path == "unheld" else ()
    _SPY.paths = []
    try:
        if path == "interrupted":
            with pytest.raises(KeyboardInterrupt):
                world.judge(excludes)
        else:
            world.judge(excludes)
    finally:
        written, _SPY.paths = set(_SPY.paths), None
    # The fake tofu writes the planfile, so the spy is known to hear a write.
    Having(written).contains(world.plan)
    allowed = {world.plan, world.plan.with_suffix(".scope.json")}
    others = {p for p in written - allowed if not p.is_relative_to(world.config.user_state)}
    holds(not others)
    # Every file left under the test tree is read too: a write renamed into place is not
    # opened under its final name.
    left = written | set(tmp_path.rglob("*"))
    held = [p for p in left if p.is_file() and _CANARY.encode() in p.read_bytes()]
    That(held).equals([])


def test_opa_is_fed_the_plan_on_stdin_and_names_no_input_file(tmp_path: Path) -> None:
    """W3395: the evaluation reads the text held in memory, not a path nothing was written to."""
    world = _world(tmp_path, _Host(plan_json=_canary_plan()))
    world.judge()
    [(args, stdin_text)] = [(a, s) for a, s in world.host.fed if a[0] == "eval"]
    Having(args).contains("-I")
    Having(args).lacks("-i")
    That(stdin_text).equals(_canary_plan())


@pytest.mark.parametrize("said", ["", " \n"])
def test_a_show_that_prints_nothing_is_refused_before_any_evaluation(
    tmp_path: Path, said: str
) -> None:
    """W3395: an empty `show -json` is a stop, with no verdict recorded and opa not asked."""
    world = _world(tmp_path, _Host(plan_json=said))
    That(world.judge()).equals(planflow.LUTHEN.stopped)
    holds(not any(args[0] == "eval" for args, _fed in world.host.fed))
    holds(not list(world.config.user_state.rglob("*.json")))
    needed(any("tofu show -json printed nothing" in line for line in world.out))
