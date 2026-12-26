# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The state lock is skipped only for state this user cannot write (W3282, from W2762).

⚑ ROOT DEFEATS A MODE BIT: the first form of this test made the state 0o444 and expected the lock to
be skipped, which holds for an ordinary user and fails for root, who can write any file. A scratch
bazel namespace once mapped the user to root, so the same test read differently there than at the
gate (github-00, 2026-11-19). The rule itself is asked through its own question, `os.access`, with
the answer handed in. The real filesystem is asked once more, and it judges BOTH truths: an ordinary
user gets `-lock=false` for a read-only file, root can write it and so gets the lock (host review,
2026-12-23: a test that refuses to judge as root fails in the very namespace that must stay safe).
"""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from mikemol.expect import That

from mikemol.waldo import planplan

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

_STATE = "terraform.tfstate"
_ROOT = 0


def _unwritable(_path: Path, _mode: int) -> bool:
    """Answer that the file cannot be written, whoever asks.

    Returns:
        False.

    """
    return False


def _writable(_path: Path, _mode: int) -> bool:
    """Answer that the file can be written.

    Returns:
        True.

    """
    return True


def _root() -> int:
    """Answer as root does when asked who is running.

    Returns:
        0.

    """
    return _ROOT


def test_no_state_takes_the_lock_whatever_access_would_say(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With no state file there is nothing to be read-only, so the lock flag is absent."""
    monkeypatch.setattr(os, "access", _unwritable)
    That(planplan.lock_args(tmp_path)).equals([])


def test_state_the_user_can_write_takes_the_lock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The control: writable state plans under the lock."""
    (tmp_path / _STATE).write_text("{}", encoding="utf-8")
    monkeypatch.setattr(os, "access", _writable)
    That(planplan.lock_args(tmp_path)).equals([])


def test_root_asked_about_a_state_it_can_write_takes_the_lock_whoever_runs_the_test(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Root's answers (euid 0, access writable) are handed in, so any user's run judges them."""
    (tmp_path / _STATE).write_text("{}", encoding="utf-8")
    monkeypatch.setattr(os, "geteuid", _root)
    monkeypatch.setattr(os, "access", _writable)
    That(planplan.lock_args(tmp_path)).equals([])


def test_state_the_user_cannot_write_skips_the_lock_as_root_or_not(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The rule, asked through its own question: unwritable state gives -lock=false."""
    (tmp_path / _STATE).write_text("{}", encoding="utf-8")
    monkeypatch.setattr(os, "access", _unwritable)
    That(planplan.lock_args(tmp_path)).equals(["-lock=false"])


def test_a_read_only_state_file_on_the_real_filesystem_is_judged_for_the_user_who_runs_it(
    tmp_path: Path,
) -> None:
    """The real question on a real 0o444 file: root can write it, so only others skip the lock."""
    state = tmp_path / _STATE
    state.write_text("{}", encoding="utf-8")
    state.chmod(0o444)
    expected = [] if os.geteuid() == _ROOT else ["-lock=false"]
    That(planplan.lock_args(tmp_path)).equals(expected)
