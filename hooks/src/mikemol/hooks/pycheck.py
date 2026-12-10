# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""PreToolUse(Edit|Write) — refuse a `.py` edit whose RESULT ruff or mypy flags.

⚑ THE PYTHON SIBLING OF `shellcheck`, and it reuses that hook's halves rather than copying them:
`shellcheck.post_edit_content` renders what the edit will leave on disk, `shellcheck.emit` delivers
the decision. Ported from substrate's `scripts/hook_pycheck.py` and its `pycheck_*` siblings
(letter 2026-09-22); the argv is `checkers.checker_argv`, the ambient directory `checker_context`,
the governing project `project_root` — all already here, and each consumed here for the first time.

⚑⚑ THE BAR IS THE EDITED FILE'S OWN. Config, staging directory, working directory and interpreter
are one decision (`project_root`): the tempfile is staged in the project that governs the file,
ruff is fed on stdin under `--stdin-filename <real path>` so path-keyed config reaches an in-flight
edit, and both checkers run from that project's `.venv`.

⚑⚑⚑ AN ARMED HOOK THAT CANNOT CHECK REFUSES — THE DECISION THIS PORT REVERSES, as `shellcheck`'s
did. The origin failed OPEN and announced once on stderr; stderr is not a decision, so armed and
inert ALLOWED. Here a `None` verdict is a deny naming the repair. That cannot deadlock: the repair
(`uv sync` in the governing project) is a Bash call, which this hook never sees, and a non-`.py`
edit — the harness settings among them — never reaches a checker.

⚑ FOUR STATES, NOT THREE. Unparseable content is decided by `ast.parse` BEFORE any checker runs and
lands on the REFUSING side: the checkers are fine, the file is broken, and the next write repairs
it. A truncated write under ENOSPC is exactly this shape. And the roster is FOLDED
(`compose`), never first-hit: a finding beside a could-not-run refuses AND states the blindness.

⚑⚑ AN ADDED SUPPRESSION IS A FINDING (`suppressions`). ruff honours `# noqa` and mypy honours
`# type: ignore`, so an edit carrying one used to pass while the refusal text promised "no
line-scoped suppression". The file before the edit is compared with the file after, and only a
directive the edit ADDS refuses — existing debt never blocks an unrelated edit.

⚑⚑ THE GRAIN IS ONE WRITE. Every write is judged whole, so an import and its first use split
across two edits are refused twice (F401, then F821). That is correct and is kept; the refusal
names it (`pycheck_message.grain_note`).

⚑⚑ KNOWN BOUND: THE GATE'S REACH STOPS AT THE EDIT TOOLS. A file that arrives by any other route —
`mv x.staged x.py`, `cp`, `git checkout`, a codemod run through Bash — is never seen. This is
deliberate, not pending: build-under-another-suffix-then-move is the documented escape when the
guard itself is unrepairable (summit's `ask-a-move-reaches-the-edit-gate`, ranked last by
substrate's triage). The commit-time ruff/mypy gate is what covers the moved file.

CONSUMED BY: the `mikemol-hook-pycheck` console script.
"""

import ast
import contextlib
import json
import os
import re
import sys
import tempfile
from collections.abc import Sequence
from pathlib import Path

from mikemol.hooks import (
    checker_context,
    checkers,
    mypy_mirror,
    payload,
    project_root,
    pycheck_config,
    shellcheck,
    suppressions,
    worktree_venv,
)
from mikemol.hooks.pycheck_message import render
from mikemol.hooks.verdict import Verdict, run_checker

# The switch this hook answers to; `payload.armed` falls back to the shared one when it is unset.
OWN_SWITCH = "PYCHECK_HOOK_BLOCK"

# ⚑ A PYTHON SHEBANG, as `shellcheck._SHEBANG` is the shell one: an extensionless entry point
# (`#!/usr/bin/env python3`) is Python though no suffix says so (linux-sources:W140).
_PY_SHEBANG = re.compile(r"^#!\s*(?:/usr/bin/env\s+)?(?:\S*/)?python[0-9.]*\b")
_PY_SUFFIX = ".py"
_BOM = "﻿"


def is_python(path: str, content: str) -> bool:
    """Report whether the post-edit `content` at `path` is Python this hook judges.

    ⚑ OR-WITH-SUFFIX, NOT SHELLCHECK'S PRECEDENCE. `shellcheck.shell_dialect` lets any shebang
    settle the question because the suffix there is a weak guess (`.sh`); here `.py` is a firm
    declaration, so a `.py` file stays Python whatever its first line, and a file with any other
    name (a `.sh` included) is Python iff its shebang says so. The shebang is read from the
    POST-EDIT content with the BOM stripped, so a brand-new extensionless Write is judged the
    first time.

    Returns:
        True for a `.py` path or a python shebang.

    """
    return path.endswith(_PY_SUFFIX) or _PY_SHEBANG.match(content.lstrip(_BOM)) is not None


# The tools this hook gates. Anything else is out of scope and allowed.
_EDIT_TOOLS = frozenset(("Write", "Edit"))

# File modes staged by content: a shebang is an executable (EXE001/EXE002 read true).
_MODE_SCRIPT = 0o755
_MODE_MODULE = 0o644

_INERT = (
    "pycheck: this hook is ARMED and cannot render a verdict for {path} — {why}.\n"
    "  An armed gate that checks nothing must not read as a passing one, so this is a refusal.\n"
    "  Resolve it, in order of preference:\n"
    "    - give the governing project its checkers:  uv sync   (in {root}; ruff and mypy must\n"
    "      be in its dev group). Bash is not gated by this hook, so the repair is reachable.\n"
    "    - or have the operator stand THIS hook down (PYCHECK_HOOK_BLOCK=0 on its command line\n"
    "      in the harness settings; a running session re-reads settings only on restart).\n"
    "  Edits to non-.py files are unaffected: they never reach a checker.\n"
)


def syntax_error(content: str, path: str) -> str:
    """Return a one-line description of `content`'s syntax error, or "" when it parses.

    Returns:
        the reason, or the empty string for parseable source.

    """
    try:
        ast.parse(content, filename=path or "<the edited file>")
    except SyntaxError as err:
        where = f"line {err.lineno}" if err.lineno is not None else "an unknown line"
        return f"{err.msg} ({where})"
    except ValueError as err:
        return f"source cannot be parsed: {err}"
    return ""


def compose(outcomes: list[tuple[str, Verdict]]) -> Verdict:
    """Fold per-checker outcomes into one verdict, independent of roster order.

    Returns:
        False with every finding (and the blindness) when any checker objected; None when none
        objected and any could not run, or the roster is empty; True only on full coverage.

    """
    findings = [report for _name, (ok, report) in outcomes if ok is False]
    unknown = [report for _name, (ok, report) in outcomes if ok is None]
    if findings:
        blind = "".join(f"\n    - {u}" for u in unknown)
        note = f"\n--- coverage ---\n  ⚑ PARTIAL — these did not run:{blind}" if unknown else ""
        return False, "\n".join(findings) + note
    if unknown:
        return None, "; ".join(unknown)
    if not outcomes:
        return None, "no checker was configured to run"
    return True, ""


def before_edit(path: str) -> str:
    """Return the file's text as it stands before the edit, or "" for a file that does not exist.

    ⚑ AN UNREADABLE FILE COUNTS AS EMPTY, so every directive in the edit reads as added — the
    conservative side for a gate whose failure mode is letting a suppression through.

    Returns:
        the pre-edit text.

    """
    try:
        return Path(path).read_text(encoding="utf-8")
    except Exception as caught:
        if not isinstance(caught, (OSError, UnicodeDecodeError)):
            raise
        return ""


_LINE_LENGTH = re.compile(r"^\s*line-length\s*=\s*(\d+)", re.MULTILINE)


def config_note(cfg: Path) -> str:
    """Name the ruff config that drove a refusal and the width it set (W1596).

    Returns:
        one line naming the file and its line-length, or `default` when it sets none.

    """
    try:
        found = _LINE_LENGTH.search(cfg.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        found = None
    width = found.group(1) if found else "default"
    return f"ruff config: {cfg} (line-length {width})"


def analyze(content: str, path: str, *, mypy_flags: Sequence[str] = ()) -> Verdict:
    """Return the verdict for post-edit `.py` content at `path`, under ITS project's bar.

    `mypy_flags`, when given, are added to mypy's command line and override the project's config
    for that run (W1537), so the census can judge by the house flags; the edit gate passes none.

    Returns:
        the composed verdict; None names why no verdict could be rendered.

    """
    root = project_root.project_for(path)
    if root is None:
        return True, ""
    declared = pycheck_config.refusal(root)
    if declared is not None:
        return False, declared  # a broken declaration is never judged under the default config
    # ⚑ W553: a linked worktree has no untracked `.venv`; the main tree's, for the SAME
    # distribution, supplies the tools only. Staging, config and cwd stay the worktree's.
    venv_py = project_root.venv_python_for(path) or worktree_venv.main_tree_venv_python(root)
    if venv_py is None:
        return None, f"{root} has no .venv/bin/python3 to run ruff and mypy from"
    broken = syntax_error(content, path)
    if broken:
        return False, f"--- syntax ---\n{path}: error: {broken}  [syntax]"
    fd, tmp_name = tempfile.mkstemp(suffix=".py", dir=root)
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(content)
        tmp.chmod(_MODE_SCRIPT if content.startswith("#!") else _MODE_MODULE)
        outcomes: list[tuple[str, Verdict]] = []
        # ⚑ RUFF AND MYPY EACH GET THEIR OWN CONFIG (W1093): ruff's by its own precedence,
        # mypy's the nearest mypy.ini or else the project's pyproject, never a ruff-only file.
        cfg = pycheck_config.ruff_config(root)
        mypy_cfg = pycheck_config.mypy_config(path, root) or root / project_root.MARKER
        roster = checkers.checker_argv(tmp, path, venv_py, cfg, mypy_cfg)
        for name, argv, reads_stdin in roster:
            command = checkers.with_flags(argv, mypy_flags) if name == "mypy" else argv
            # ⚑ W482: mypy under an atom's `mypy.ini` runs FROM the atom, as the gate's target
            # does, so its sibling imports resolve; ruff keeps the project root.
            # ⚑ W1628: a file NEW on disk under a config with mypy overrides is judged through a
            # mirror at its real relative path, so the override for its module applies.
            with (
                mypy_mirror.judged(
                    command,
                    mypy_cfg.parent if name == "mypy" and mypy_cfg is not None else root,
                    path,
                    content,
                    mypy_cfg if name == "mypy" else None,
                ) as (run, where, shown),
                checker_context.in_project(where),
            ):
                ok, report = run_checker(name, run, content if reads_stdin else None)
            if ok is False:
                report = report.replace(str(tmp), path).replace(tmp.name, path)
                if shown:
                    report = report.replace(shown, path)
                if name.startswith("ruff"):
                    report += "\n" + config_note(cfg)
            outcomes.append((name, (ok, report)))
        new = suppressions.added(before_edit(path), content)
        if new:
            outcomes.append(("suppression", (False, suppressions.report(path, new))))
        return compose(outcomes)
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink()


def main() -> int:
    """Read the PreToolUse payload from stdin and refuse or allow the edit.

    Returns:
        0 always — the decision travels in the payload, never the status.

    """
    try:
        raw: object = json.load(sys.stdin)
    except Exception as caught:
        if not isinstance(caught, (json.JSONDecodeError, ValueError, UnicodeDecodeError, OSError)):
            raise
        return 0
    record = payload.as_record(raw)
    tool = payload.text_of(record.get("tool_name"))
    if tool not in _EDIT_TOOLS:
        return 0
    path, content = shellcheck.post_edit_content(tool, payload.as_record(record.get("tool_input")))
    if content is None or not is_python(path, content):
        return 0
    ok, report = analyze(content, path)
    armed = payload.armed(OWN_SWITCH)
    if ok is None:
        root = project_root.project_for(path)
        return shellcheck.emit(_INERT.format(path=path, why=report, root=root), armed=armed)
    if ok:
        return 0
    return shellcheck.emit(render(report, path), armed=armed)
