# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for the pre-commit's `cheap_only_requested`: a request stops the hook, else not."""

from __future__ import annotations

import shutil
from pathlib import Path

from mikemol.expect import Having, That

from mikemol.hooks import runproc

ROOT = Path(__file__).parent.parent.parent
GATE = ROOT / ".githooks" / "pre-commit"
RECORDER = ROOT / "refusal_record.sh"
BASH = shutil.which("bash") or "bash"
START = "cheap_only_requested() {"
CALL = (
    "if cheap_only_requested; then\n"
    '  record_requested_stop pre-commit "cheap phase only, as the submission requested"\n'
    "  exit 1\n"
    "fi\n"
)
SCRIPT = (
    "set -euo pipefail\n"
    'say() { printf "pre-commit: %s\\n" "$1" >&2; }\n'
    'record_refusal() { printf "REFUSAL-RECORDED\\n"; }\n'
    'record_requested_stop() { printf "stop-recorded: %s|%s\\n" "$1" "$2"; }\n'
    "{function}\n"
    "{call}"
    'echo "carried on"\n'
)
ROW_FIELDS = 5


def _function() -> str:
    """Slice `cheap_only_requested` out of the pre-commit, from its header to its closing brace.

    Returns:
        the function's text.

    """
    text = GATE.read_text(encoding="utf-8")
    head = text.index(START)
    return text[head : text.index("\n}\n", head) + 2]


def _run(env: dict[str, str]) -> runproc.Result:
    """Run the function and the hook's own call of it under bash, with `env` and nothing else.

    Returns:
        the finished command's result, both streams captured.

    """
    script = SCRIPT.replace("{function}", _function()).replace("{call}", CALL)
    return runproc.run([BASH, "-c", script], env=env)


def test_the_call_the_gate_makes_is_the_one_tested() -> None:
    """The tested call is spelled in the hook verbatim, so a changed call fails here first."""
    Having(GATE.read_text(encoding="utf-8")).contains(CALL)


def test_a_request_for_the_cheap_phase_alone_stops_the_hook_as_a_stop_and_not_a_refusal() -> None:
    """With the variable set the hook exits 1, saying nothing failed, recorded as a stop."""
    done = _run({"MIKEMOL_PRECOMMIT_CHEAP_ONLY": "1"})
    That(done.returncode).equals(1)
    Having(done.stderr).contains("CHEAP PHASE CLEAN")
    Having(done.stderr).contains("nothing is committed")
    Having(done.stdout).contains("stop-recorded: pre-commit|cheap phase only")
    Having(done.stdout).lacks("REFUSAL-RECORDED")


def test_no_request_lets_the_hook_carry_on_to_the_suite_silently() -> None:
    """The control: with the variable absent or empty the call does nothing and the hook goes on."""
    for env in ({}, {"MIKEMOL_PRECOMMIT_CHEAP_ONLY": ""}):
        done = _run(env)
        That(done.returncode).equals(0)
        Having(done.stdout).contains("carried on")
        Having(done.stdout).lacks("stop-recorded")
        That(done.stderr).equals("")


def test_a_requested_stop_is_recorded_in_its_own_file_and_the_refusal_record_is_untouched(
    tmp_path: Path,
) -> None:
    """The count of refusals does not rise: REFUSALS.tsv is byte-identical after the stop."""
    logs = tmp_path / "mtools-gate-logs"
    logs.mkdir()
    refusals = logs / "REFUSALS.tsv"
    refusals.write_text("utc\tsession\tcommitter\thook\tfailed_checks\nrow\n", encoding="utf-8")
    before = refusals.read_bytes()
    script = f'. "{RECORDER}"\nrecord_requested_stop pre-commit "cheap phase only"\n'
    done = runproc.run([BASH, "-c", script], env={"TMPDIR": str(tmp_path), "HOME": str(tmp_path)})
    That(done.returncode).equals(0)
    That(refusals.read_bytes()).equals(before)
    rows = (logs / "REQUESTED_STOPS.tsv").read_text(encoding="utf-8").splitlines()
    That(len(rows)).equals(2)
    That(rows[0].split("\t")[-1]).equals("label")
    That(len(rows[1].split("\t"))).equals(ROW_FIELDS)
    That(rows[1].split("\t")[3:]).equals(["pre-commit", "cheap phase only"])
