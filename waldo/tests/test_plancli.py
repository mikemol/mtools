# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The plan-admission command line: one verified apply line, no overwriting (W1856).

⚑ THE ONLY APPLY LINE IS THE VERIFIED ONE: the line printed after an admission names
`--apply-plan`, a root-planned root's starts with sudo, and a planfile that already holds a plan is
never overwritten. The commands themselves are driven end to end through `main` with a fake host.
"""

import json
import os
import shlex
import signal
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import cast

import pytest
from mikemol.expect import Having, That, holds, instance, needed

from mikemol.waldo import plancli, planflow, planjson, planledger
from mikemol.waldo.planconfig import PlanConfig

_NOW = "2026-10-23T12:00:00Z"
_TOOLS = {"tofu", "opa", "git", "probe"}
_COMMAND = "python -m the.tool"
_ID = "caller-run-9"


def _plan_text() -> str:
    change: dict[str, object] = {"actions": ["create"]}
    resource: dict[str, object] = {"address": "a.x", "change": change}
    held = [{"address": "p.one"}, {"address": "p.two"}]
    config: dict[str, object] = {"root_module": {"resources": held}}
    doc: dict[str, object] = {"resource_changes": [resource], "configuration": config}
    return json.dumps(doc)


def _opa_text() -> str:
    value: dict[str, object] = {"deny": [], "withheld": []}
    expr: dict[str, object] = {"value": value}
    result: dict[str, object] = {"expressions": [expr]}
    doc: dict[str, object] = {"result": [result]}
    return json.dumps(doc)


@dataclass
class _Done:
    returncode: int
    stdout: str = ""
    stderr: str = ""


@dataclass
class _Host:
    # A Tools that plays tofu, opa and git for a clean plan, counting the applies.
    applied: int = 0
    planned_flags: list[tuple[str, ...]] = field(default_factory=list)
    looked_up: list[str] = field(default_factory=list)

    def find(self, name: str) -> Path | None:
        self.looked_up.append(name)
        return Path("/bin") / name if name in _TOOLS else None

    def _tofu(self, args: tuple[str, ...]) -> _Done:
        if args == ("version",):
            return _Done(0, "OpenTofu v1.10.6-dev\n")
        sub = args[1]
        if sub == "plan":
            self.planned_flags.append(
                tuple(a for a in args if a.startswith(("-replace", "-target", "-exclude")))
            )
            out = next(a for a in args if a.startswith("-out="))[len("-out=") :]
            Path(out).write_bytes(b"PLANBYTES")
            return _Done(0)
        if sub == "apply":
            self.applied += 1
            return _Done(0, "applied\n")
        return _Done(0, _plan_text() if "-json" in args else "Plan: 1 to add\n")

    def run(
        self, tool: Path, *args: str, cwd: Path | None = None, stdin_text: str | None = None
    ) -> _Done:
        if tool.name == "opa":
            return _Done(0, "Version: 1.20.2\n" if args == ("version",) else _opa_text())
        if tool.name == "tofu":
            return self._tofu(args)
        return _Done(0, f"abc123 {cwd} {stdin_text}\n")

    def run_bounded(
        self, tool: Path, *args: str, cwd: Path | None = None, cpu_seconds: int
    ) -> _Done:
        return self.run(tool, *args, cwd=cwd, stdin_text=str(cpu_seconds))


@dataclass
class _World:
    tmp: Path
    host: _Host = field(default_factory=_Host)
    out: list[str] = field(default_factory=list)
    declarations: dict[str, str] = field(default_factory=dict)
    config: PlanConfig = field(init=False)

    def __post_init__(self) -> None:
        (self.tmp / "policy").mkdir()
        (self.tmp / "policy" / "plan.rego").write_text("package luthen.plan\n", encoding="utf-8")
        for name in ("stage2", "host"):
            (self.tmp / "terraform" / name / ".terraform").mkdir(parents=True)
        self.config = PlanConfig(
            root=self.tmp,
            terraform=self.tmp / "terraform",
            policy=self.tmp / "policy",
            rego_package="luthen",
            opa_pin="1.20.2",
            user_state=self.tmp / "state",
            root_state=self.tmp / "root_state",
            root_planned=frozenset({"host"}),
            trusted_uid=os.getuid(),
            preconditions_required=False,
            temp_prefix="luthen.",
        )

    def seams(self) -> planflow.Seams:
        return planflow.Seams(
            tools=self.host,
            config=self.config,
            now=lambda: _NOW,
            euid=os.getuid(),
            out=self.out.append,
            declarations=self.declarations,
        )

    def main(self, *argv: str) -> int:
        return plancli.main(list(argv), self.seams(), _COMMAND)

    def text(self) -> str:
        return "".join(self.out)


def test_the_parser_reads_every_flag_the_operator_types() -> None:
    """Repeatable --replace and --target, the booleans, and the paths as paths."""
    args = plancli.build_parser().parse_args(
        ["--apply", "--yes", "--replace", "a", "--replace", "b", "--target", "c", "--root", "s2"]
    )
    That(cast("str", plancli.build_parser().parse_args(["--run-id", "r"]).run_id)).equals("r")
    That(cast("str", plancli.build_parser().parse_args([]).run_id)).equals("")
    needed(cast("bool", args.apply))
    needed(cast("bool", args.yes))
    That(cast("list[str]", args.replace)).equals(["a", "b"])
    That(cast("list[str]", args.target)).equals(["c"])
    That(cast("str", args.root)).equals("s2")
    bare = plancli.build_parser().parse_args([])
    holds(not cast("bool", bare.apply))
    That(cast("object", bare.apply_plan)).is_same(None)
    That(cast("object", bare.verify)).is_same(None)
    That(cast("object", bare.replace)).is_same(None)
    holds(not cast("str", bare.root))


def test_the_apply_line_is_the_verified_form_with_sudo_only_for_a_root_planned_root(
    tmp_path: Path,
) -> None:
    """User root, a sub-root, the host root under custody and the host root without it."""
    config = _World(tmp_path).config
    plan = Path("/x/p.tfplan")
    main_root = config.terraform
    That(plancli.apply_line(config, main_root, plan, _COMMAND, _ID)).equals(
        f"{_COMMAND} --apply-plan /x/p.tfplan --run-id {_ID}"
    )
    stage2 = plancli.apply_line(config, config.terraform / "stage2", plan, _COMMAND, _ID)
    That(stage2).equals(f"{_COMMAND} --root stage2 --apply-plan /x/p.tfplan --run-id {_ID}")
    host = plancli.apply_line(config, config.terraform / "host", plan, _COMMAND, _ID)
    That(host).equals(f"sudo {_COMMAND} --root host --apply-plan /x/p.tfplan --run-id {_ID}")
    open_config = replace(config, root_custody=False)
    spelled = plancli.apply_line(open_config, open_config.terraform / "host", plan, "x", _ID)
    holds(not spelled.startswith("sudo"))


def test_an_existing_plan_is_never_overwritten_and_a_fresh_name_is_fine(tmp_path: Path) -> None:
    """No name gives a temp file with the config's prefix; a named plan with content is refused."""
    config = _World(tmp_path).config
    fresh = plancli.pick_planfile(config, None)
    fresh = instance(fresh, Path)
    needed(fresh.name.startswith("luthen."))
    needed(fresh.name.endswith(".tfplan"))
    full = tmp_path / "full.tfplan"
    full.write_bytes(b"A PLAN")
    refused = plancli.pick_planfile(config, full)
    refused = instance(refused, str)
    Having(refused).contains("refusing to overwrite")
    empty = tmp_path / "empty.tfplan"
    empty.write_bytes(b"")
    That(plancli.pick_planfile(config, empty)).equals(empty)
    That(plancli.pick_planfile(config, tmp_path / "new.tfplan")).equals(tmp_path / "new.tfplan")


def test_sighup_is_ignored_inside_the_guard_and_restored_after() -> None:
    """A dropped ssh must not cut an apply: the disposition is held, then put back."""
    before = signal.getsignal(signal.SIGHUP)
    with plancli.hangup_ignored():
        That(signal.getsignal(signal.SIGHUP)).equals(signal.SIG_IGN)
    That(signal.getsignal(signal.SIGHUP)).equals(before)


def test_a_plan_is_admitted_and_the_verified_apply_line_is_printed(tmp_path: Path) -> None:
    """Exit 0, ADMITTED, the apply line with the planfile, the survive hint, and no apply."""
    world = _World(tmp_path)
    plan = tmp_path / "p.tfplan"
    That(world.main("--root", "stage2", "--planfile", str(plan))).equals(planflow.EXIT_OK)
    text = world.text()
    Having(text).contains("opa_plan: ADMITTED -- apply exactly this plan:")
    Having(text).contains(f"{_COMMAND} --root stage2 --apply-plan {plan} --run-id '<ID>'\n")
    Having(text).contains(plancli.SURVIVE_HINT)
    That(world.host.applied).equals(0)


def test_the_flags_reach_tofu_and_a_planfile_that_holds_a_plan_is_refused(tmp_path: Path) -> None:
    """--replace and --target become tofu flags, and an existing plan is not replaced."""
    world = _World(tmp_path)
    plan = tmp_path / "p.tfplan"
    code = world.main(
        "--root", "stage2", "--planfile", str(plan), "--replace", "a", "--target", "b"
    )
    That(code).equals(planflow.EXIT_OK)
    That(world.host.planned_flags).equals([("-replace=a", "-target=b")])
    That(world.main("--root", "stage2", "--planfile", str(plan))).equals(planflow.EXIT_STOPPED)
    Having(world.text()).contains("already holds a plan")


def test_two_excludes_reach_the_plan_in_order_after_replace_and_target(tmp_path: Path) -> None:
    """W2872: --exclude is repeatable and spelled last, so the operator-facing flag is pinned."""
    world = _World(tmp_path)
    plan = tmp_path / "p.tfplan"
    code = world.main(
        "--root",
        "stage2",
        "--planfile",
        str(plan),
        "--exclude",
        "p.one",
        "--target",
        "b",
        "--exclude",
        "p.two",
        "--replace",
        "a",
    )
    That(code).equals(planflow.EXIT_OK)
    That(world.host.planned_flags).equals(
        [("-replace=a", "-target=b", "-exclude=p.one", "-exclude=p.two")]
    )
    parsed = plancli.build_parser().parse_args(["--exclude", "x", "--exclude", "y"])
    That(cast("list[str]", parsed.exclude)).equals(["x", "y"])
    That(cast("object", plancli.build_parser().parse_args([]).exclude)).is_same(None)


def test_an_empty_exclude_is_refused_before_anything_is_planned(tmp_path: Path) -> None:
    """W2872: an empty address would defer nothing and look like a deferral."""
    world = _World(tmp_path)
    plan = tmp_path / "p.tfplan"
    code = world.main("--root", "stage2", "--planfile", str(plan), "--exclude", " ")
    That(code).equals(planflow.EXIT_STOPPED)
    Having(world.text()).contains("--exclude needs an address")
    That(world.host.planned_flags).equals([])
    holds(not plan.exists())


def test_a_plan_made_under_declarations_verifies_under_them(tmp_path: Path) -> None:
    """The recorded digest covers the consumer's data files, or its own --verify refuses (W1859)."""
    world = _World(tmp_path)
    (tmp_path / "endpoints.json").write_text("{}", encoding="utf-8")
    world.declarations["endpoints"] = "endpoints.json"
    plan = tmp_path / "p.tfplan"
    That(world.main("--root", "stage2", "--planfile", str(plan))).equals(planflow.EXIT_OK)
    That(world.main("--verify", str(plan))).equals(planflow.EXIT_OK)
    Having(world.text()).contains("admitted and unchanged")


def test_apply_plan_applies_an_admitted_plan_and_verify_confirms_it(tmp_path: Path) -> None:
    """--verify admits the planfile, --apply-plan --yes applies exactly it, once."""
    world = _World(tmp_path)
    plan = tmp_path / "p.tfplan"
    world.main("--root", "stage2", "--planfile", str(plan))
    That(world.main("--verify", str(plan))).equals(planflow.EXIT_OK)
    Having(world.text()).contains("admitted and unchanged")
    world.main("--root", "stage2", "--apply-plan", str(plan), "--yes", "--run-id", _ID)
    That(world.host.applied).equals(1)


def test_verify_refuses_a_planfile_whose_bytes_moved(tmp_path: Path) -> None:
    """The moved planfile has no verdict, so it is not admitted."""
    world = _World(tmp_path)
    plan = tmp_path / "p.tfplan"
    world.main("--root", "stage2", "--planfile", str(plan))
    plan.write_bytes(b"MOVED")
    That(world.main("--verify", str(plan))).equals(planflow.EXIT_STOPPED)
    Having(world.text()).contains("never judged here")


def test_apply_plans_then_applies_in_one_command(tmp_path: Path) -> None:
    """--apply --yes is plan, verify, apply: one command, the same gates."""
    world = _World(tmp_path)
    plan = tmp_path / "p.tfplan"
    world.main("--root", "stage2", "--planfile", str(plan), "--apply", "--yes", "--run-id", _ID)
    That(world.host.applied).equals(1)
    ledger = planledger.ledger_path(world.config, "stage2")
    entry = planjson.parse_object(ledger.read_text(encoding="utf-8")) or {}
    That(entry["run_id"]).equals(_ID)
    Having(world.text()).contains(f"--apply-plan {plan} --run-id {_ID}\n")


@pytest.mark.parametrize("flags", [["--apply"], ["--apply-plan", "P"]])
@pytest.mark.parametrize(
    "bad",
    ["", " ", "a b", "x;y", "a/b", "'<ID>'", "<ID>", "id\n", "é", "a" * 129],
)
def test_an_apply_without_a_well_formed_id_is_refused_before_anything_runs(
    tmp_path: Path, flags: list[str], bad: str
) -> None:
    """W2767: nothing is planned, applied or recorded, and the refusal says what an id is."""
    world = _World(tmp_path)
    plan = tmp_path / "p.tfplan"
    world.main("--root", "stage2", "--planfile", str(plan))
    before = len(world.host.planned_flags)
    argv = [str(plan) if flag == "P" else flag for flag in flags]
    code = world.main("--root", "stage2", *argv, "--yes", "--run-id", bad)
    That(code).equals(planflow.EXIT_STOPPED)
    Having(world.text()).contains("an apply needs --run-id")
    That((world.host.applied, len(world.host.planned_flags))).equals((0, before))
    holds(not planledger.ledger_path(world.config, "stage2").exists())


def test_an_apply_with_no_id_flag_at_all_is_refused_the_same_way(tmp_path: Path) -> None:
    """The flag absent is the empty id: the apply path has no default."""
    world = _World(tmp_path)
    plan = tmp_path / "p.tfplan"
    world.main("--root", "stage2", "--planfile", str(plan))
    That(world.main("--root", "stage2", "--apply-plan", str(plan), "--yes")).equals(
        planflow.EXIT_STOPPED
    )
    That(world.host.applied).equals(0)


@pytest.mark.parametrize("good", ["a", "A-z_0.9~", "1234567890" * 12 + "12345678"])
def test_an_id_in_the_alphabet_is_taken_as_given(tmp_path: Path, good: str) -> None:
    """1 to 128 characters of A-Z a-z 0-9 . _ ~ -: the strictest consumer's set, nothing minted."""
    world = _World(tmp_path)
    plan = tmp_path / "p.tfplan"
    world.main("--root", "stage2", "--planfile", str(plan))
    world.main("--root", "stage2", "--apply-plan", str(plan), "--yes", "--run-id", good)
    ledger = planledger.ledger_path(world.config, "stage2")
    entry = planjson.parse_object(ledger.read_text(encoding="utf-8")) or {}
    That(entry["run_id"]).equals(good)


@pytest.mark.parametrize("flags", [[], ["--planfile", "P"], ["--verify", "P"]])
def test_an_id_given_to_a_run_that_applies_nothing_is_refused(
    tmp_path: Path, flags: list[str]
) -> None:
    """W2767, CALL 2: plan-only and --verify write no row, so an id there is a usage refusal."""
    world = _World(tmp_path)
    plan = tmp_path / "p.tfplan"
    argv = [str(plan) if flag == "P" else flag for flag in flags]
    code = world.main(*argv, "--run-id", _ID)
    That(code).equals(planflow.EXIT_STOPPED)
    Having(world.text()).contains("--run-id is for an apply")
    That(world.host.planned_flags).equals([])
    holds(not plan.exists())


def test_the_printed_placeholder_line_lexes_as_one_quoted_last_argument_the_tool_refuses(
    tmp_path: Path,
) -> None:
    """W2767, host fold (a): the printed line, lexed as a shell lexes it, ends in ONE argument.

    The placeholder is quoted and last, so a shell takes `<ID>` as one word and makes no
    redirection (an unquoted `<ID>` lexes as `<`, `ID`, `>`); fed back as the argv the tool
    receives, it is refused as an id and nothing is applied. `shlex` in its shell mode lexes the
    line: no subprocess is run, so this does not claim what `sh` itself does.
    """
    world = _World(tmp_path)
    plan = tmp_path / "p.tfplan"
    world.main("--root", "stage2", "--planfile", str(plan))
    line = next(row for row in world.text().splitlines() if "--apply-plan" in row).strip()
    lexer = shlex.shlex(line, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    words = list(lexer)
    That(words[-1]).equals("<ID>")
    holds(not any(set(word) <= set("<>|&;()") for word in words))
    argv = words[len(shlex.split(_COMMAND)) :]
    code = world.main(*argv)
    That(code).equals(planflow.EXIT_STOPPED)
    Having(world.text()).contains("an apply needs --run-id")
    That(world.host.applied).equals(0)
