# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The plan-admission command line: plan, verify, apply, and the one apply line it prints (W1856).

Ported from luthen's `checks/opa_plan.py` (lines 483-537, 574-615, 353-360 and 163-175), behind
`Seams`. A consumer's console script builds its `Seams` and calls `main(argv, seams, command)`,
where `command` is how the consumer's own tool is invoked (what an operator is told to type).

⚑ THE ONLY APPLY LINE PRINTED IS THE VERIFIED ONE, `<command> [--root R] --apply-plan PLANFILE`,
never a bare `tofu apply`, and `--apply-plan` refuses a planfile with no valid verdict. A
root-planned root's line starts with `sudo`, since its planfile is root-owned (luthen, measured
2026-09-24).

⚑ AN EXISTING PLAN IS NEVER OVERWRITTEN: `--planfile P` over an operator's -target plan once
replaced it with an UNTARGETED one that was then applied (luthen W115), so a planfile that already
holds a plan is refused and a new name is asked for. A fresh temp file is empty and fine.

⚑ A DROPPED SSH MUST NOT CUT AN APPLY: `hangup_ignored` ignores SIGHUP for this process and any
child started inside it, then restores it; an ignored disposition is inherited across exec, so
tofu survives too (luthen W353). The consumer passes it as `Seams.guard`.
"""

import argparse
import re
import signal
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import cast

from mikemol.waldo.planconfig import PlanConfig
from mikemol.waldo.planflow import (
    EXIT_OK,
    Apply,
    Seams,
    confirm_and_apply,
    judge,
    preflight,
)
from mikemol.waldo.planverdict import load_verdict

SURVIVE_HINT = (
    "run it under `screen` or `systemd-run --user --scope` so a dropped ssh cannot cut the apply"
)
# ⚑ THE ID'S ALPHABET IS THE STRICTEST CONSUMER'S (W2767): the RFC 3986 unreserved set, because
# nemik mints an IRI path segment from it. A shell metacharacter is outside it, so a placeholder
# that reaches the tool unquoted-by-mistake is refused as an id, never taken for one.
RUN_ID = re.compile(r"[A-Za-z0-9._~-]{1,128}")
# The printed line's id when no id exists yet: QUOTED and LAST, so a pasted line is neither a
# shell redirection nor followed by anything a redirection could take.
PLACEHOLDER = "'<ID>'"


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser, every flag the operator's muscle memory uses.

    Returns:
        the parser.

    """
    parser = argparse.ArgumentParser()
    parser.add_argument("--planfile", type=Path)
    parser.add_argument("--verify", type=Path)
    parser.add_argument("--root", default="", help="a sub-root under the terraform directory")
    parser.add_argument("--apply", action="store_true", help="plan, verify, confirm, apply")
    parser.add_argument("--apply-plan", type=Path, help="apply an already admitted planfile")
    parser.add_argument("--yes", action="store_true", help="do not ask; the verdict still gates")
    parser.add_argument(
        "--run-id",
        default="",
        help="the caller's id for this apply, written to its ledger row; required to apply",
    )
    parser.add_argument(
        "--replace", action="append", default=None, help="resource address to replace (repeatable)"
    )
    parser.add_argument(
        "--target", action="append", default=None, help="resource address to plan (repeatable)"
    )
    parser.add_argument(
        "--exclude",
        action="append",
        default=None,
        help="resource address to DEFER (repeatable): recorded as deferred, never clean (W2872)",
    )
    return parser


@contextmanager
def hangup_ignored() -> Iterator[None]:
    """Ignore SIGHUP for this process and any child started inside, then restore it.

    Yields:
        nothing; the previous disposition comes back on every exit path.

    """
    before = signal.signal(signal.SIGHUP, signal.SIG_IGN)
    try:
        yield
    finally:
        signal.signal(signal.SIGHUP, before)


def pick_planfile(config: PlanConfig, given: Path | None) -> Path | str:
    """Choose the planfile to write; an existing plan is never overwritten.

    Returns:
        the path, or why not.

    """
    if given is None:
        return Path(tempfile.mkstemp(prefix=config.temp_prefix, suffix=".tfplan")[1])
    if given.is_file() and given.stat().st_size > 0:
        return f"{given} already holds a plan; refusing to overwrite it (name a new --planfile)"
    return given


def apply_line(config: PlanConfig, root: Path, planfile: Path, command: str, run_id: str) -> str:
    """Spell the ONE apply command this tool prints: the verified form.

    `run_id` is the text of the flag's argument: the id of an apply that was asked for, or
    `PLACEHOLDER` where none exists yet. It is last, so nothing follows it.

    Returns:
        `[sudo ]<command>[ --root R] --apply-plan PLANFILE --run-id ID`, with sudo for a
        root-planned root.

    """
    sudo = "sudo " if (config.root_custody and root.name in config.root_planned) else ""
    sub = f" --root {root.name}" if root != config.terraform else ""
    return f"{sudo}{command}{sub} --apply-plan {planfile} --run-id {run_id}"


def run_id_refusal(args: argparse.Namespace) -> str:
    """Judge the run id the command line carries, once, before any work (W2767, REV 4).

    ⚑ AN APPLY REQUIRES THE CALLER'S ID AND NOTHING ELSE TAKES ONE: `--apply` and `--apply-plan`
    refuse a missing, empty or malformed id; a plan-only run and `--verify` write no row, so an id
    given to either is refused (line 192984's CALL 2, kept). The id is the caller's: waldo never
    mints one, and a hand-typed one is accepted.

    Returns:
        the refusal, or an empty string when the command line is fine.

    """
    given = cast("str", args.run_id)
    applying = cast("bool", args.apply) or cast("Path | None", args.apply_plan) is not None
    if not applying:
        return (
            "opa_plan: REFUSED -- --run-id is for an apply, which this run is not" if given else ""
        )
    if RUN_ID.fullmatch(given):
        return ""
    return (
        "opa_plan --apply: REFUSED -- an apply needs --run-id with 1 to 128 characters of "
        "A-Z a-z 0-9 . _ ~ -, the caller's own id for the ledger row"
    )


def verify(seams: Seams, planfile: Path) -> int:
    """Admit only a planfile whose recorded verdict was 0 and whose bytes match.

    Returns:
        OK when admitted, STOPPED with the reason otherwise.

    """
    doc = load_verdict(seams.config, planfile, seams.declarations)
    if isinstance(doc, str):
        seams.out(f"opa_plan --verify: {doc}\n")
        return seams.exits.stopped
    seams.out(f"opa_plan --verify: {planfile} admitted and unchanged\n")
    return EXIT_OK


def plan_flow(seams: Seams, args: argparse.Namespace, root: Path, command: str) -> int:
    """Plan, evaluate, record the verdict, print the apply line, and apply when asked.

    Returns:
        the exit code.

    """
    pre = preflight(seams, root)
    if isinstance(pre, int):
        return pre
    planfile = pick_planfile(seams.config, cast("Path | None", args.planfile))
    if isinstance(planfile, str):
        seams.out(f"opa_plan S: REFUSED -- {planfile}\n")
        return seams.exits.stopped
    replace = tuple(cast("list[str] | None", args.replace) or ())
    targets = tuple(cast("list[str] | None", args.target) or ())
    excludes = tuple(cast("list[str] | None", args.exclude) or ())
    if not all(address.strip() for address in excludes):
        seams.out("opa_plan S: REFUSED -- --exclude needs an address, not an empty value\n")
        return seams.exits.stopped
    code = judge(seams, pre, root, planfile, (replace, targets, excludes))
    if code != EXIT_OK:
        return code
    asked = cast("bool", args.apply)
    spelled = cast("str", args.run_id) if asked else PLACEHOLDER
    seams.out("opa_plan: ADMITTED -- apply exactly this plan:\n")
    seams.out(f"  {apply_line(seams.config, root, planfile, command, spelled)}\n")
    seams.out(f"  {SURVIVE_HINT}\n")
    if asked:
        how = Apply(cast("str", args.run_id), cast("bool", args.yes))
        return confirm_and_apply(seams, pre[0], root, planfile, how)
    return code


def apply_existing(seams: Seams, args: argparse.Namespace, root: Path) -> int:
    """Apply a planfile admitted earlier, after the same checks `--apply` makes.

    Returns:
        the exit code.

    """
    tools = preflight(seams, root)
    if isinstance(tools, int):
        return tools
    how = Apply(cast("str", args.run_id), cast("bool", args.yes))
    return confirm_and_apply(seams, tools[0], root, cast("Path", args.apply_plan), how)


def main(argv: list[str] | None, seams: Seams, command: str) -> int:
    """Run one command: verify, apply an admitted plan, or plan (and apply with `--apply`).

    Returns:
        the exit code of whichever ran.

    """
    args = build_parser().parse_args(argv)
    refused = run_id_refusal(args)
    if refused:
        seams.out(refused + "\n")
        return seams.exits.stopped
    config = seams.config
    name = cast("str", args.root)
    root = config.terraform / name if name else config.terraform
    to_verify = cast("Path | None", args.verify)
    if to_verify is not None:
        return verify(seams, to_verify)
    if cast("Path | None", args.apply_plan) is not None:
        return apply_existing(seams, args, root)
    return plan_flow(seams, args, root, command)
