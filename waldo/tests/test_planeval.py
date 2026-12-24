# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Judging a plan: each refusal is a reason, the evaluation reads deny and withheld (W1851).

⚑ EVERY REFUSAL STOPS AND SAYS WHY, AND THE CONTROL PASSES: the tools, the init, the policy
directory and the root-planned-as-root rule each refuse alone, and the all-present case returns
the two binaries.
"""

import json
from dataclasses import dataclass, replace
from pathlib import Path

from mikemol.expect import Having, That, holds, present

from mikemol.waldo import planeval, planjson
from mikemol.waldo.planconfig import PlanConfig

_OPA = Path("/usr/bin/opa")
_TOFU = Path("/usr/bin/tofu")
_PIN = "1.20.2"
_HINT = "sudo python -m the.tool --root host"


@dataclass
class _Done:
    returncode: int
    stdout: str
    stderr: str = ""


class _Tools:
    # A Tools: the binaries it knows, opa's version, and a canned reply to `opa eval`.
    def __init__(self, *, tofu: bool = True, opa: bool = True, version: str = _PIN) -> None:
        self._found = {"tofu": _TOFU if tofu else None, "opa": _OPA if opa else None}
        self._version = version
        self.reply = _Done(0, "")
        self.calls: list[tuple[Path, tuple[str, ...], Path | None, str | None]] = []

    def find(self, name: str) -> Path | None:
        return self._found.get(name)

    def run(
        self, tool: Path, *args: str, cwd: Path | None = None, stdin_text: str | None = None
    ) -> _Done:
        self.calls.append((tool, args, cwd, stdin_text))
        if args == ("version",):
            return _Done(0, f"Version: {self._version}\n")
        return self.reply

    def run_bounded(
        self, tool: Path, *args: str, cwd: Path | None = None, cpu_seconds: int
    ) -> _Done:
        self.calls.append((tool, (*args, str(cpu_seconds)), cwd, None))
        return self.reply


def _config(tmp: Path) -> PlanConfig:
    (tmp / "policy").mkdir()
    return PlanConfig(
        root=tmp,
        terraform=tmp / "terraform",
        policy=tmp / "policy",
        rego_package="luthen",
        opa_pin=_PIN,
        user_state=tmp / "state",
        root_state=tmp / "root_state",
        root_planned=frozenset({"host"}),
    )


def _root(tmp: Path, name: str = "stage2") -> Path:
    root = tmp / "terraform" / name
    (root / ".terraform").mkdir(parents=True)
    return root


def _refuse(tools: _Tools, config: PlanConfig, root: Path, euid: int = 1000) -> object:
    return planeval.refuse_unless(tools, config, root, euid=euid, rerun_hint=_HINT)


def _opa_says(value: object) -> str:
    expr: dict[str, object] = {"value": value}
    result: dict[str, object] = {"expressions": [expr]}
    doc: dict[str, object] = {"result": [result]}
    return json.dumps(doc)


def _read(path: Path) -> object:
    return planjson.parse(path.read_text(encoding="utf-8"))


def test_with_everything_present_the_two_binaries_come_back(tmp_path: Path) -> None:
    """The control: tofu and the pinned opa, an initialised root and a policy directory pass."""
    That(_refuse(_Tools(), _config(tmp_path), _root(tmp_path))).equals((_TOFU, _OPA))


def test_each_missing_piece_refuses_with_its_reason(tmp_path: Path) -> None:
    """No tofu, no opa, the wrong opa, an uninitialised root and no policy directory each stop."""
    config = _config(tmp_path)
    root = _root(tmp_path)
    That(_refuse(_Tools(tofu=False), config, root)).equals("tofu is not installed")
    That(_refuse(_Tools(opa=False), config, root)).equals(f"opa {_PIN} is not installed")
    That(_refuse(_Tools(version="1.0.0"), config, root)).equals(f"opa {_PIN} is not installed")
    bare = tmp_path / "terraform" / "bare"
    bare.mkdir()
    Having(str(_refuse(_Tools(), config, bare))).contains("is not initialised")
    other = replace(config, policy=tmp_path / "nowhere")
    Having(str(_refuse(_Tools(), other, root))).contains("does not exist")


def test_a_root_planned_root_needs_root_unless_custody_is_off(tmp_path: Path) -> None:
    """The host root run by a non-root user is refused with the rerun hint, the user root is not."""
    config = _config(tmp_path)
    host = _root(tmp_path, "host")
    got = str(_refuse(_Tools(), config, host))
    Having(got).contains("reads root-only targets")
    Having(got).contains(_HINT)
    That(_refuse(_Tools(), config, host, euid=0)).equals((_TOFU, _OPA))
    That(_refuse(_Tools(), replace(config, root_custody=False), host)).equals((_TOFU, _OPA))


def test_a_service_principal_replaces_root_as_the_trusted_uid(tmp_path: Path) -> None:
    """With trusted_uid set, that uid plans a root-planned root and root is refused, by name."""
    base = _config(tmp_path)
    config = replace(base, trusted_uid=4242)
    host = _root(tmp_path, "host")
    That(_refuse(_Tools(), config, host, euid=4242)).equals((_TOFU, _OPA))
    got = str(_refuse(_Tools(), config, host, euid=0))
    Having(got).contains("Plan it as uid 4242")
    Having(str(_refuse(_Tools(), base, host))).contains("Plan it as root")


def test_the_scope_file_lists_the_targets_beside_the_plan(tmp_path: Path) -> None:
    """An empty target list is written as empty (untargeted), a set is written as given."""
    plan = tmp_path / "p.json"
    empty = planeval.scope_file(plan, ())
    That(empty).equals(tmp_path / "p.scope.json")
    That(_read(empty)).equals({"plan_scope": {"targets": [], "excludes": []}})
    planeval.scope_file(plan, ("a.b", "c.d"))
    That(_read(empty)).equals({"plan_scope": {"targets": ["a.b", "c.d"], "excludes": []}})


def test_the_scope_file_always_names_the_excludes_empty_when_there_are_none(tmp_path: Path) -> None:
    """W2872: absence must not be ambiguous: an empty list says nothing was deferred."""
    plan = tmp_path / "p.json"
    path = planeval.scope_file(plan, ("t",), ("portage.row",))
    That(_read(path)).equals({"plan_scope": {"targets": ["t"], "excludes": ["portage.row"]}})
    planeval.scope_file(plan, ("t",), ())
    That(_read(path)).equals({"plan_scope": {"targets": ["t"], "excludes": []}})


def test_the_evaluation_returns_deny_and_withheld_and_runs_the_consumers_query(
    tmp_path: Path,
) -> None:
    """Opa gets the plan, the policy, the scope and the extra data, in order, then the query."""
    config = _config(tmp_path)
    tools = _Tools()
    tools.reply = _Done(0, _opa_says({"deny": ["D1"], "withheld": ["H1", "H2"]}))
    plan = tmp_path / "p.json"
    data = tmp_path / "data"
    got = planeval.evaluate(tools, config, _OPA, planeval.Evidence(plan, ("t",), (data,)))
    That(got).equals((["D1"], ["H1", "H2"]))
    (_, args, _, _) = tools.calls[-1]
    That(args[:4]).equals(("eval", "-f", "json", "-i"))
    That(args[4:]).equals(
        (
            str(plan),
            "-d",
            str(config.policy),
            "-d",
            str(tmp_path / "p.scope.json"),
            "-d",
            str(data),
            "data.luthen.plan",
        )
    )


def test_no_evaluation_document_is_written_and_a_saved_one_is_still_read(tmp_path: Path) -> None:
    """W3395: opa's output holds plan values; `reported_of` reads only what a caller saved."""
    tools = _Tools()
    tools.reply = _Done(0, _opa_says({"deny": [], "withheld": [], "reported": ["R"]}))
    plan = tmp_path / "p.json"
    got = planeval.judged_sets(tools, _config(tmp_path), _OPA, planeval.Evidence(plan))
    That(got).equals(([], [], ["R"]))
    holds(not (tmp_path / "p.eval.json").exists())
    (tmp_path / "p.eval.json").write_text(tools.reply.stdout, encoding="utf-8")
    That(planeval.reported_of(plan)).equals(["R"])


def test_a_failed_evaluation_gives_opas_last_line_and_keeps_nothing(tmp_path: Path) -> None:
    """A non-zero opa gives its last stderr line, and nothing of it is kept."""
    tools = _Tools()
    tools.reply = _Done(2, "", "first\nrego_parse_error: boom\n")
    plan = tmp_path / "p.json"
    got = planeval.evaluate(tools, _config(tmp_path), _OPA, planeval.Evidence(plan))
    That(got).equals("opa eval failed: rego_parse_error: boom")
    holds(not (tmp_path / "p.eval.json").exists())


def test_a_plan_held_in_memory_is_fed_on_stdin_and_the_query_asks_that_it_arrived(
    tmp_path: Path,
) -> None:
    """W3395: no -i, the text on stdin, and a query that is undefined without input."""
    tools = _Tools()
    tools.reply = _Done(0, _opa_says({"deny": ["d"], "withheld": []}))
    evidence = planeval.Evidence(tmp_path / "p.json", plan_text="PLAN")
    That(planeval.evaluate(tools, _config(tmp_path), _OPA, evidence)).equals((["d"], []))
    [(_tool, args, _cwd, stdin_text)] = tools.calls
    Having(args).contains("-I")
    Having(args).lacks("-i")
    That(args[-1]).equals("data.luthen.plan; input.format_version")
    That(stdin_text).equals("PLAN")
    holds(not (tmp_path / "p.json").exists())


def test_output_in_another_shape_is_a_reason_and_reported_is_empty(tmp_path: Path) -> None:
    """Not JSON, no result and a non-object value are the unexpected shape, never a pass."""
    plan = tmp_path / "p.json"
    config = _config(tmp_path)
    for text in ("not json", "{}", _opa_says(3)):
        tools = _Tools()
        tools.reply = _Done(0, text)
        got = planeval.evaluate(tools, config, _OPA, planeval.Evidence(plan))
        That(got).equals("opa output not in the expected shape")
        That(planeval.reported_of(plan)).equals([])


def test_reported_of_a_missing_evaluation_is_empty(tmp_path: Path) -> None:
    """No eval file reads as no reports."""
    That(planeval.reported_of(tmp_path / "never.json")).equals([])


def test_an_empty_held_plan_is_still_fed_on_stdin_and_still_asks_that_it_arrived(
    tmp_path: Path,
) -> None:
    """W3395: empty text is held text: no -i path, and the proof stays on the query."""
    tools = _Tools()
    tools.reply = _Done(0, "{}")
    evidence = planeval.Evidence(tmp_path / "p.json", plan_text="")
    got = planeval.evaluate(tools, _config(tmp_path), _OPA, evidence)
    That(got).equals("opa output not in the expected shape")
    [(_tool, args, _cwd, stdin_text)] = tools.calls
    Having(args).contains("-I")
    That(args[-1]).equals("data.luthen.plan; input.format_version")
    stdin_text = present(stdin_text)
    holds(not stdin_text)
