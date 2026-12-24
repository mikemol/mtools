# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Making the plan and recording its verdict: a saved plan and a sealed record (W1854).

⚑ NO PLANFILE IS A REASON, NOT A VERDICT, AND THE VERDICT IS WRITTEN WHATEVER IT WAS: a plan that
produced nothing and a `show` that failed each say why, and the record of a denial is as sealed and
as findable as the record of an admission.
"""

import os
import stat
from dataclasses import dataclass, field
from pathlib import Path

from mikemol.expect import Having, That, holds, instance, needed, present

from mikemol.waldo import planjson, planplan, planverdict
from mikemol.waldo.planconfig import PlanConfig

_TOFU = Path("/usr/bin/tofu")


@dataclass
class _Done:
    returncode: int
    stdout: str = ""
    stderr: str = ""


@dataclass
class _Tofu:
    # A Tools whose `tofu plan` writes the planfile it is told to (or not) and whose `show` answers.
    writes: bool = True
    empty: bool = False
    plan_exit: int = 0
    plan_err: str = ""
    show: _Done = field(default_factory=lambda: _Done(0, '{"format_version": "1"}'))
    calls: list[tuple[str, ...]] = field(default_factory=list)

    def find(self, name: str) -> Path | None:
        self.calls.append(("find", name))
        return _TOFU if name == "tofu" else None

    def run(
        self, tool: Path, *args: str, cwd: Path | None = None, stdin_text: str | None = None
    ) -> _Done:
        self.calls.append((str(tool), str(cwd), str(stdin_text), *args))
        if "plan" in args:
            out = next(a for a in args if a.startswith("-out="))[len("-out=") :]
            if self.writes:
                Path(out).write_bytes(b"" if self.empty else b"PLANBYTES")
            return _Done(self.plan_exit, "", self.plan_err)
        return self.show

    def run_bounded(
        self, tool: Path, *args: str, cwd: Path | None = None, cpu_seconds: int
    ) -> _Done:
        return self.run(tool, *args, cwd=cwd, stdin_text=str(cpu_seconds))


def _config(tmp: Path) -> PlanConfig:
    (tmp / "policy").mkdir(exist_ok=True)
    (tmp / "policy" / "plan.rego").write_text("package luthen.plan\n", encoding="utf-8")
    return PlanConfig(
        root=tmp,
        terraform=tmp / "terraform",
        policy=tmp / "policy",
        rego_package="luthen",
        opa_pin="1.20.2",
        user_state=tmp / "state",
        root_state=tmp / "root_state",
        root_planned=frozenset({"host"}),
        trusted_uid=os.getuid(),
    )


def test_the_flags_spell_replace_then_target_in_order() -> None:
    """Each address becomes its flag, replaces first."""
    That(planplan.plan_flags(("a", "b"), ("c",))).equals(("-replace=a", "-replace=b", "-target=c"))
    That(planplan.plan_flags((), ())).equals(())


def test_an_exclude_is_spelled_last_so_a_plan_without_one_keeps_its_exact_flags() -> None:
    """W2872: -exclude= follows -replace= and -target=, and nothing changes without it."""
    That(planplan.plan_flags(("a",), ("c",), ("x", "y"))).equals(
        ("-replace=a", "-target=c", "-exclude=x", "-exclude=y")
    )
    That(planplan.plan_flags(("a",), ("c",))).equals(planplan.plan_flags(("a",), ("c",), ()))


def test_a_tofu_below_1_9_or_unreadable_is_refused_never_planned_wide() -> None:
    """W2872: -exclude needs v1.9; an older or unreadable tofu fails loudly, a newer one passes."""
    for text, rc, why in (
        ("OpenTofu v1.8.2\non linux_amd64\n", 0, "cannot -exclude"),
        ("OpenTofu v1.9.0\n", 0, ""),
        ("OpenTofu v1.10.6-dev\non linux_amd64\n", 0, ""),
        ("no version here\n", 0, "could not be read"),
        ("OpenTofu v1.10.0\n", 1, "could not be read"),
    ):
        tools = _Tofu(show=_Done(rc, text))
        got = planplan.exclude_refusal(tools, _TOFU)
        That(got is None).is_same((not why), text)
        Having(got or "").contains(why)


_CONFIG: planjson.Json = {
    "root_module": {
        "resources": [{"address": "portage.row"}, {"address": "keyed.res"}],
        "module_calls": {
            "a": {
                "module": {
                    "module_calls": {"b": {"module": {"resources": [{"address": "deep.res"}]}}}
                }
            }
        },
    }
}
_STATE: planjson.Json = {
    "prior_state": {"values": {"root_module": {"resources": [{"address": 'keyed.res["a"]'}]}}},
    "planned_values": {"root_module": {}},
}


def test_an_exclude_must_name_something_the_plan_holds_down_to_the_instance() -> None:
    """W2872: unknown address, unknown nested module, unknown key refused; known ones accepted."""
    plan: planjson.Json = {"configuration": _CONFIG, **_STATE}
    held = ("portage.row", "module.a.module.b.deep.res", "keyed.res", 'keyed.res["a"]')
    That(planplan.unheld_excludes(plan, held)).equals([])
    got = planplan.unheld_excludes(
        plan, ("no.such", "module.zzz.deep.res", "module.a.module.q.deep.res", 'keyed.res["z"]')
    )
    That([line.partition(": ")[0] for line in got]).equals(
        ["no.such", "module.zzz.deep.res", "module.a.module.q.deep.res", 'keyed.res["z"]']
    )
    Having(got[0]).contains("names no resource")
    Having(got[1]).contains("names no module")
    Having(got[2]).contains("names no module")
    Having(got[3]).contains("neither prior_state nor planned_values")


def test_the_state_lock_is_skipped_only_for_state_this_user_cannot_write(tmp_path: Path) -> None:
    """No state, writable state and read-only state."""
    That(planplan.lock_args(tmp_path)).equals([])
    state = tmp_path / "terraform.tfstate"
    state.write_text("{}", encoding="utf-8")
    That(planplan.lock_args(tmp_path)).equals([])
    state.chmod(0o444)
    That(planplan.lock_args(tmp_path)).equals(["-lock=false"])


def test_a_saved_plans_json_comes_back_in_memory_with_the_callers_flags(tmp_path: Path) -> None:
    """The control: plan -out, then show -json, which comes back in memory and is not written."""
    tofu = _Tofu()
    plan = tmp_path / "p.tfplan"
    got = planplan.plan_and_show(tofu, _TOFU, plan, tmp_path / "root", ("-target=a",))
    got = instance(got, planplan.Shown)
    That(planjson.parse_object(got.text)).equals({"format_version": "1"})
    holds(not (tmp_path / "p.json").exists())
    first, second = tofu.calls
    That(first[3:]).equals(
        (
            f"-chdir={tmp_path / 'root'}",
            "plan",
            "-input=false",
            "-no-color",
            "-target=a",
            f"-out={plan}",
        )
    )
    That(second[3:]).equals((f"-chdir={tmp_path / 'root'}", "show", "-json", str(plan)))


def test_no_planfile_or_an_empty_one_is_a_reason_with_the_last_line(tmp_path: Path) -> None:
    """A plan that wrote nothing, and one that wrote an empty file, both say why."""
    plan = tmp_path / "p.tfplan"
    nothing = _Tofu(writes=False, plan_exit=1, plan_err="x\nError: boom\n")
    got = planplan.plan_and_show(nothing, _TOFU, plan, tmp_path)
    That(got).equals("tofu plan produced no planfile (exit 1): Error: boom")
    empty = _Tofu(empty=True)
    Having(str(planplan.plan_and_show(empty, _TOFU, plan, tmp_path))).contains(
        "produced no planfile"
    )
    silent = _Tofu(writes=False)
    Having(str(planplan.plan_and_show(silent, _TOFU, tmp_path / "q.tfplan", tmp_path))).contains(
        "(no output)"
    )


_LOCK_ERROR = (
    "Error: Error acquiring the state lock\n"
    "\n"
    "Lock Info:\n"
    "  ID:        1234-abcd\n"
    "  Path:      terraform.tfstate\n"
    "  Who:       root@host\n"
    "\n"
    "OpenTofu acquires a state lock to protect the state from being written by multiple users\n"
)


def test_a_failed_plan_keeps_the_whole_error_block_not_just_its_last_line(tmp_path: Path) -> None:
    """luthen-observability:W1968: a state-lock failure names the lock and its holder."""
    plan = tmp_path / "p.tfplan"
    locked = _Tofu(writes=False, plan_exit=1, plan_err=_LOCK_ERROR)
    got = str(planplan.plan_and_show(locked, _TOFU, plan, tmp_path))
    Having(got).contains("Error acquiring the state lock")
    Having(got).contains("ID: 1234-abcd")
    Having(got).contains("Who: root@host")
    Having(got).lacks("\n")


def test_lines_before_the_first_error_are_warnings_and_are_dropped() -> None:
    """The failure starts at the first `Error` line; a stderr with no `Error` line is kept whole."""
    That(planplan.plan_failure("Warning: old\nError: boom\nmore\n")).equals("Error: boom / more")
    That(planplan.plan_failure("something odd\nhappened\n")).equals("something odd / happened")
    That(planplan.plan_failure("")).equals("(no output)")


def test_a_very_long_failure_is_cut_from_the_end_and_marked() -> None:
    """The head (the summary) is kept; the cut is shown with an ellipsis."""
    long = "Error: head\n" + "x" * (planplan.PLAN_ERROR_CHARS * 2)
    got = planplan.plan_failure(long)
    needed(got.startswith("Error: head / xxx"))
    needed(got.endswith("..."))
    That(len(got)).equals(planplan.PLAN_ERROR_CHARS + len("..."))
    exact = "Error: " + "y" * (planplan.PLAN_ERROR_CHARS - len("Error: "))
    That(planplan.plan_failure(exact)).equals(exact)


def test_a_failed_show_is_a_reason_with_its_tail(tmp_path: Path) -> None:
    """The last 200 characters of tofu's complaint."""
    tofu = _Tofu(show=_Done(1, "", "e" * 300))
    got = planplan.plan_and_show(tofu, _TOFU, tmp_path / "p.tfplan", tmp_path)
    That(got).equals("tofu show -json failed: " + "e" * 200)


def test_the_changes_are_the_sorted_actions_without_no_ops_or_reads() -> None:
    """address:action+action, sorted, leaving out no-op, read and actionless changes."""
    plan: planjson.Json = {
        "resource_changes": [
            {"address": "b.x", "change": {"actions": ["delete", "create"]}},
            {"address": "a.x", "change": {"actions": ["update"]}},
            {"address": "c.x", "change": {"actions": ["no-op"]}},
            {"address": "d.x", "change": {"actions": ["read"]}},
            {"address": "e.x", "change": {"actions": []}},
        ]
    }
    That(planplan.plan_changes(plan)).equals(["a.x:update", "b.x:delete+create"])
    That(planplan.plan_changes({})).equals([])


def test_the_verdict_is_sealed_keyed_by_the_hash_and_readable_back(tmp_path: Path) -> None:
    """A recorded admission loads through planverdict, a denial is recorded and refused there."""
    config = _config(tmp_path)
    plan = tmp_path / "p.tfplan"
    plan.write_bytes(b"PLANBYTES")
    record = planplan.record_verdict(config, plan, (0, [], []), {"root": "stage2", "changes": []})
    That(record).equals(planverdict.verdict_path(config.user_state, planverdict.sha256_of(plan)))
    doc = planverdict.load_verdict(config, plan)
    doc = instance(doc, dict)
    That((doc["exit"], doc["root"], doc["planfile"])).equals((0, "stage2", str(plan)))
    That(doc["policy_sha256"]).equals(planverdict.policy_digest(config))
    That(stat.S_IMODE(record.stat().st_mode)).equals(planplan.RECORD_MODE)
    planplan.record_verdict(config, plan, (1, ["D1"], []), {"root": "stage2"})
    denied = planverdict.load_verdict(config, plan)
    denied = instance(denied, str)
    Having(denied).contains("was not admitted (exit 1)")


def test_a_verdict_recorded_with_declarations_loads_with_the_same_declarations(
    tmp_path: Path,
) -> None:
    """The recorded digest covers the consumer's data files, so its own loader admits it (W1859)."""
    config = _config(tmp_path)
    (tmp_path / "endpoints.json").write_text("{}", encoding="utf-8")
    declarations = {"endpoints": "endpoints.json"}
    plan = tmp_path / "p.tfplan"
    plan.write_bytes(b"PLANBYTES")
    planplan.record_verdict(config, plan, (0, [], []), {"root": "stage2"}, declarations)
    doc = planverdict.load_verdict(config, plan, declarations)
    doc = instance(doc, dict)
    That(doc["policy_sha256"]).equals(planverdict.policy_digest(config, declarations))
    That(doc["policy_sha256"]).not_equals(planverdict.policy_digest(config))


def test_a_root_planned_root_gets_its_record_in_the_root_directory_with_open_modes(
    tmp_path: Path,
) -> None:
    """Under custody the host record lands in the root state and its directories are 0755."""
    config = _config(tmp_path)
    plan = tmp_path / "p.tfplan"
    plan.write_bytes(b"PLANBYTES")
    root_state = config.root_state
    root_state = present(root_state)
    closed = root_state / "verdicts"
    closed.mkdir(parents=True)
    closed.chmod(0o700)
    root_state.chmod(0o700)
    record = planplan.record_verdict(config, plan, (0, [], []), {"root": "host"})
    needed(record.is_relative_to(root_state))
    for directory in (record.parent, record.parent.parent):
        That(stat.S_IMODE(directory.stat().st_mode)).equals(planplan.STATE_DIR_MODE)


def test_the_destroy_list_digest_is_recorded_when_there_is_one(tmp_path: Path) -> None:
    """The file's sha256 when it exists, empty when the consumer has none."""
    config = _config(tmp_path)
    plan = tmp_path / "p.tfplan"
    plan.write_bytes(b"PLANBYTES")
    none = planplan.record_verdict(config, plan, (0, [], []), {"root": "stage2"})
    holds(not (planjson.parse_object(none.read_text(encoding="utf-8")) or {})["destroys_sha256"])
    (config.policy / "allowed_destroys").mkdir()
    listed = config.allowed_destroys()
    listed.write_text("{}", encoding="utf-8")
    record = planplan.record_verdict(config, plan, (0, [], []), {"root": "stage2"})
    written = planjson.parse_object(record.read_text(encoding="utf-8")) or {}
    That(written["destroys_sha256"]).equals(planverdict.sha256_of(listed))
