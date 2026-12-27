# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""W4426: the standing-rule hook as an installed console script, failing closed (W2998).

`hooks/bin/mikemol-hook-standing` is a bash launcher that reads this repository's checkout: its
policy at `$root/hooks/policy`, its interpreter at `$root/hooks/.venv`. A pinned install carries the
wheel and neither, so the hook could not run from one. This module does the launcher's three steps
in Python, from what the wheel carries: it gathers the facts (`standing_facts.gather`), reads the
policy from the package's own data (`mikemol/hooks/policy/standing.rego`, through
`importlib.resources`), and asks opa for `data.mtools.hook.decision`.

⚑ FAIL CLOSED, AS THE LAUNCHER'S SHELL DID FOR IT. A hook that cannot run exits 0 with no decision,
or exits 1 with a traceback, and the harness reads either as ALLOW (a non-blocking error). So every
way this can fail is answered with the harness's deny JSON naming why: opa not found, the project
unnamed, a payload that is not JSON, opa exiting nonzero, a policy the install does not carry, and
any other exception of the check, whose traceback goes to stderr so it is not swallowed.

⚑ opa IS A SYSTEM BINARY, NOT A WHEEL: `OPA_BIN` names it, else `opa` on PATH. Its absence is a
refusal, never a pass.
"""

import json
import logging
import os
import shutil
import sys
from importlib import resources
from pathlib import Path
from typing import cast

from mikemol.hooks import runproc, standing_facts
from mikemol.hooks.payload import as_record

logger = logging.getLogger(__name__)

# The decision the policy yields: the harness's deny JSON, or undefined (printed as nothing).
QUERY = "data.mtools.hook.decision"
OPA_ENV = "OPA_BIN"
OPA_NAME = "opa"
PROJECT_ENV = "CLAUDE_PROJECT_DIR"
POLICY_PACKAGE = "mikemol.hooks"
POLICY_FILE = ("policy", "standing.rego")


class UnrunnableError(Exception):
    """The check cannot run; its message is the reason the refusal names."""


def refusal(reason: str) -> str:
    """Return the harness's deny JSON for a hook that could not run.

    Returns:
        one line of JSON denying the tool call, with `reason` in its reason text.

    """
    decision = {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": (
                f"standing-rule hook could not run ({reason}); refusing rather than failing open"
            ),
        }
    }
    return json.dumps(decision) + "\n"


def opa_path() -> str:
    """Find opa: the binary `OPA_BIN` names, else `opa` on PATH.

    Returns:
        the path opa runs from.

    Raises:
        UnrunnableError: when no executable of that name is found.

    """
    found = shutil.which(os.environ.get(OPA_ENV) or OPA_NAME)
    if found is None:
        msg = "opa not on PATH"
        raise UnrunnableError(msg)
    return found


def project_dir() -> Path:
    """Return the project the harness named, whose queue and index the facts read.

    Returns:
        `CLAUDE_PROJECT_DIR` as a path.

    Raises:
        UnrunnableError: when the harness supplied none; a guessed project reads the wrong queue.

    """
    named = os.environ.get(PROJECT_ENV, "")
    if not named:
        msg = f"{PROJECT_ENV} is unset"
        raise UnrunnableError(msg)
    return Path(named)


def opa_input(text: str, project: Path) -> str:
    """Return the policy's input: the harness payload with `facts` added.

    Returns:
        the payload and its facts as one JSON document.

    Raises:
        UnrunnableError: when the payload is not JSON, so no fact is read from a payload unread.

    """
    try:
        raw: object = json.loads(text)
    except ValueError as exc:
        msg = "the facts step failed"
        raise UnrunnableError(msg) from exc
    payload = as_record(raw)
    payload["facts"] = standing_facts.gather(payload, project)
    return json.dumps(payload)


def evaluate(opa: str, policy: Path, document: str) -> str:
    """Ask opa for the decision over `document`, the policy at `policy` loaded as data.

    Returns:
        opa's raw output: the deny JSON, or nothing when the decision is undefined.

    Raises:
        UnrunnableError: when opa exits nonzero, so an eval that errored is never an allow.

    """
    argv = [opa, "eval", "--stdin-input", "--format", "raw", "--data", str(policy), QUERY]
    done = runproc.run(argv, stdin_text=document)
    if done.returncode != 0:
        msg = "opa eval failed"
        raise UnrunnableError(msg)
    return done.stdout


def decide(text: str) -> str:
    """Return what the hook prints for one payload: opa's decision over the payload and its facts.

    ⚑ THE POLICY IS THE PACKAGE'S OWN DATA, read through `importlib.resources`, so a pinned install
    and a checkout read the same file and neither needs the other's layout. `as_file` hands opa a
    real path for the length of the eval.

    Returns:
        the deny JSON, or an empty string when the policy has no decision.

    Raises:
        UnrunnableError: when the check cannot run, with the reason.

    """
    opa = opa_path()
    project = project_dir()
    document = opa_input(text, project)
    source = resources.files(POLICY_PACKAGE).joinpath(*POLICY_FILE)
    with resources.as_file(source) as policy:
        if not policy.is_file():
            msg = f"no policy shipped at {'/'.join(POLICY_FILE)}"
            raise UnrunnableError(msg)
        return evaluate(opa, policy, document)


def main() -> int:
    """Read the payload on stdin and print the decision, or a refusal naming why it cannot.

    Returns:
        0 always: the decision, or the refusal, is on stdout, which is what the harness reads.

    """
    try:
        out = decide(cast("str", sys.stdin.read()))
    except UnrunnableError as exc:
        out = refusal(str(exc))
    except Exception:
        logger.exception("standing hook crashed")
        out = refusal("the check crashed, traceback on stderr")
    sys.stdout.write(out)
    return 0
