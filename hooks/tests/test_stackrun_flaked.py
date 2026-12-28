# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witness of the stack run's default flake seam: it sends no metric and says so (W4112).

⚑ NO TEST CALLED THE DEFAULT: its def-site mutant (`stackrun.py::no_flaked`) survived and was
listed in `hooks/mutants-baseline.txt`. The call itself is the witness: a seam that raised, or said
a metric went out, would be a default that sends metrics.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from mikemol.expect import holds

from mikemol.hooks import stackrun

if TYPE_CHECKING:
    from pathlib import Path


def test_the_default_flake_seam_sends_nothing_and_says_so(tmp_path: Path) -> None:
    """Called with a git directory it answers False: no flake was told to any metric."""
    holds(stackrun.no_flaked(tmp_path / ".git") is False)
