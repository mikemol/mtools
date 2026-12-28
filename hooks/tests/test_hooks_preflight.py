# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `mikemol-hooks-preflight`: rebuild first, and a failed rebuild is not clean."""

from __future__ import annotations

import shutil
from pathlib import Path

from mikemol.expect import Having, That, holds

from mikemol.hooks import runproc

SCRIPT = Path(__file__).parent.parent / "bin" / "mikemol-hooks-preflight"
NOT_CHECKED = 7


def test_a_rebuild_that_cannot_run_is_not_checked_and_never_a_clean_exit(tmp_path: Path) -> None:
    """With no bazel on PATH the script exits 7 and says the venv did not build."""
    bash = shutil.which("bash") or "bash"
    done = runproc.run([bash, str(SCRIPT)], env={"PATH": str(tmp_path)})
    That(done.returncode).equals(NOT_CHECKED)
    Having(done.stderr).contains("did not build")
    Having(done.stderr).contains("not checked")


def test_the_script_rebuilds_before_it_asks_for_the_verdict() -> None:
    """The rebuild line precedes the verdict line: a verdict before it would judge stale code."""
    text = SCRIPT.read_text(encoding="utf-8")
    holds(text.index("bazel build //hooks:.venv") < text.index("mikemol-pycheck"))
    Having(text).contains("--changed")
    holds(text.index("mikemol-pycheck") < text.index('bazel test "${targets[@]}"'))
    Having(text).contains("//$top:all")
    Having(text).contains("'^dist_checks()'")
    Having(text).contains("diff --name-only HEAD")
    Having(text).contains("ls-files --others")
