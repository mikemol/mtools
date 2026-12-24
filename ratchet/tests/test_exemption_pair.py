# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Both exemption counts only fall, and a rise in the expanded one is refused (W2481)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from mikemol.expect import That, needed
from mikemol.procrun.proc import capture

from mikemol.ratchet import fleetcensus, rebaseline

if TYPE_CHECKING:
    from pathlib import Path

_KEYS = (
    "[tool.ruff.lint.per-file-ignores]\n"
    '"tests/a.py" = ["assert", "S101"]\n'
    '"tests/b.py" = ["assert", "S101"]\n'
    '"tests/c.py" = ["assert", "S101"]\n'
)
_GLOB = '[tool.ruff.lint.per-file-ignores]\n"tests/*.py" = ["assert", "S101"]\n'
_FILES = ("a", "b", "c", "d", "e")
_PLAIN = "pyproject.toml"
_EXPANDED = "pyproject.toml#exemption-expanded"
_SIX = 6
_FOUR = 4
_TWO = 2
_TEN = 10


def _repo(root: Path, pyproject: str) -> Path:
    repo = root / "alpha"
    repo.mkdir()
    (repo / "pyproject.toml").write_text(pyproject, encoding="utf-8")
    (repo / "tests").mkdir()
    for name in _FILES:
        (repo / "tests" / f"{name}.py").write_text("x = 1\n", encoding="utf-8")
    capture(["git", "init", "-q", "."], cwd=repo)
    capture(["git", "add", "--", "tests"], cwd=repo)
    return repo


def _values(repo: Path) -> dict[str, int | None]:
    # The ratchet values of a checkout, with the files git lists for it.
    return rebaseline.values(fleetcensus.Tree(repo, fleetcensus.listing_of_index(repo)))


def test_the_two_exemption_rows_are_two_keys_and_neither_hides_the_other(tmp_path: Path) -> None:
    """The plain count and the expanded count of one pyproject are measured side by side."""
    measured = _values(_repo(tmp_path, _KEYS))
    That((measured[_PLAIN], measured[_EXPANDED])).equals((_SIX, _SIX))


def test_collapsing_keys_into_a_glob_lowers_the_plain_count_and_the_expanded_rise_is_refused(
    tmp_path: Path,
) -> None:
    """github-cb's rule: plain falls 6 to 2, expanded rises 6 to 10 (the glob matches five files).

    That is debt moved, not paid, so the rise of the expanded count is refused although the plain
    count fell, and only the expanded count is named.
    """
    repo = _repo(tmp_path, _KEYS)
    before = _values(repo)
    (repo / "pyproject.toml").write_text(_GLOB, encoding="utf-8")
    after = _values(repo)
    That((after[_PLAIN], after[_EXPANDED])).equals((_TWO, _TEN))
    found = rebaseline.refusals(before, after, [])
    That(len(found)).equals(1)
    needed(found[0].startswith(f"{_EXPANDED}: rose {_SIX} to {_TEN}"))


def test_a_fall_in_both_counts_needs_nothing(tmp_path: Path) -> None:
    """The control: dropping a key lowers both rows and the gate says nothing."""
    repo = _repo(tmp_path, _KEYS)
    before = _values(repo)
    fewer = _KEYS.replace('"tests/c.py" = ["assert", "S101"]\n', "")
    (repo / "pyproject.toml").write_text(fewer, encoding="utf-8")
    after = _values(repo)
    That((before[_PLAIN], before[_EXPANDED])).equals((_SIX, _SIX))
    That((after[_PLAIN], after[_EXPANDED])).equals((_FOUR, _FOUR))
    That(rebaseline.refusals(before, after, [])).equals([])
