# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses that `runproc.detach` starts a child in its own session with no streams (W2219).

⚑ NO REAL PROCESS: `Popen` is replaced by a recorder, so what the child WOULD have been given is
read back here exactly, and a test never waits on a child that is meant not to be waited for.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from mikemol.expect import That, holds

from mikemol.hooks import runproc

if TYPE_CHECKING:
    from collections.abc import Sequence

    import pytest

_ARGV = ["/bin/telemetry", "--drain"]
_DEVNULL = -3  # subprocess.DEVNULL, spelled out so this test needs no subprocess import
_DESCRIPTOR = 7


class _Recorder:
    """Stands in for `subprocess.Popen`: keeps the argv and every keyword it was given."""

    def __init__(self) -> None:
        self.argv: list[str] = []
        self.given: dict[str, object] = {}

    def __call__(self, argv: Sequence[str], **given: object) -> None:
        self.argv = list(argv)
        self.given = given


def test_a_detached_child_has_no_streams_and_its_own_session(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Standard input, output and error are all discarded, and the child leads a new session."""
    seen = _Recorder()
    monkeypatch.setattr("subprocess.Popen", seen)
    runproc.detach(_ARGV)
    That(seen.argv).equals(_ARGV)
    That(seen.given).equals(
        {"stdin": _DEVNULL, "stdout": _DEVNULL, "stderr": _DEVNULL, "start_new_session": True}
    )


def test_a_descriptor_the_caller_hands_over_is_the_childs_standard_input(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Only standard input changes; output stays discarded and the session stays its own."""
    seen = _Recorder()
    monkeypatch.setattr("subprocess.Popen", seen)
    runproc.detach(_ARGV, stdin=_DESCRIPTOR)
    That(seen.given["stdin"]).equals(_DESCRIPTOR)
    That(seen.given["stdout"]).equals(_DEVNULL)
    holds(seen.given["start_new_session"] is True)
