# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""A comparison the `assert` statement would have flagged stays a type error (W4102).

⚑⚑ THE PROPERTY THE RECEIVER FORM EXISTS FOR. Under `strict_equality`, `assert x == "a"` with
`x: int` is a mypy `comparison-overlap` error. `equal[T](actual: T, expected: T)` solves `T` as the
join, `object`, and passes the same mistake silently, across every migrated test. `That(x)` fixes
`T` on the actual value, so `.equals("a")` is an `arg-type` error. This module runs mypy over one
snippet and requires exactly the marked lines to be refused: the refusals so the property cannot
regress, and the accepted lines so a form that refuses everything does not pass.

⚑ ONE MYPY RUN, NOT ONE PER CASE: a cold run costs seconds, and the cases are lines of one file.

⚑⚑ MYPY MUST READ THE SOURCE THIS PROCESS IMPORTED, AND THE TEST PROVES IT DID (W4122). The module
under test is put on `MYPYPATH`, but `mikemol` is a PEP 420 namespace, and mypy prefers an INSTALLED
`mikemol.expect` (a venv's site-packages, or a path a `.pth` names) over a `MYPYPATH` hit: measured
with the real mypy on 2026-12-21, a mutated copy on `MYPYPATH` was ignored while a pristine copy
sat installed in the venv, and the reveal named the pristine annotation. A mutation grid plants a
mutant in a copy of the tree, so a venv carrying the pristine source let six annotation mutants
survive a sandbox that a bare host venv killed. Two defences, because the first is a claim about
mypy and the second is a reading of it. `--no-site-packages` leaves `MYPYPATH` the only place mypy
can look. And each method the six mutants rewrite is revealed and compared with the annotation the
imported module really carries, so a mypy that read some other copy fails here, not passes blind.
"""

from __future__ import annotations

import os
import re
import typing
from pathlib import Path
from typing import TYPE_CHECKING

import mypy.api

from mikemol.expect import Having, That, checks

if TYPE_CHECKING:
    import pytest

_REFUSED = "# refused"
_REVEAL = "# reveal"
_SNIPPET = f"""\
from mikemol.expect import Having, That

number: int = 1
text: str = "a"
maybe: str | None = None
real: float = 1.5
items: list[int] = [1, 2]
names: dict[str, int] = {{}}

That(number).equals(text)  {_REFUSED}
That(number).not_equals(text)  {_REFUSED}
That(number).is_same(text)  {_REFUSED}
That(number).not_same(text)  {_REFUSED}
Having(items).contains(text)  {_REFUSED}
Having(items).lacks(text)  {_REFUSED}
Having(names).contains(number)  {_REFUSED}

That(number).equals(number)
That(maybe).equals("a")
That(real).equals(1)
That(number).equals(True)
That(items).equals([])
That(items).not_equals([1])
Having(items).contains(1)
Having(names).lacks("a")
Having(text).contains("a")

reveal_type(That.equals)  {_REVEAL}
reveal_type(That.not_equals)  {_REVEAL}
reveal_type(That.is_same)  {_REVEAL}
reveal_type(That.not_same)  {_REVEAL}
reveal_type(Having.contains)  {_REVEAL}
reveal_type(Having.lacks)  {_REVEAL}
"""

# The parameter each `reveal_type` line above shows, in the order of those lines.
_PARAMETERS = ("expected", "expected", "expected", "expected", "part", "part")


def _imported() -> list[str]:
    """Read the annotation the imported module declares for each revealed parameter.

    Returns:
        `object` where the parameter takes anything, else `T`, in the snippet's reveal order.

    """
    equals: dict[str, object] = typing.get_type_hints(That.equals)
    not_equals: dict[str, object] = typing.get_type_hints(That.not_equals)
    is_same: dict[str, object] = typing.get_type_hints(That.is_same)
    not_same: dict[str, object] = typing.get_type_hints(That.not_same)
    contains: dict[str, object] = typing.get_type_hints(Having.contains)
    lacks: dict[str, object] = typing.get_type_hints(Having.lacks)
    held = [
        equals["expected"],
        not_equals["expected"],
        is_same["expected"],
        not_same["expected"],
        contains["part"],
        lacks["part"],
    ]
    return ["object" if hint is object else "T" for hint in held]


def _shown(note: str, parameter: str) -> str:
    """Read the annotation a mypy `Revealed type is` note gives a parameter.

    Returns:
        the annotation's name, `builtins.` removed, or an empty string when the note has none.

    """
    found = re.search(rf"\b{parameter}: ([\w.]+)", note)
    if found is None:
        return ""
    name: str = found.group(1)
    return name.removeprefix("builtins.")


def test_a_non_overlapping_comparison_is_refused_and_an_overlapping_one_is_not(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Exactly the marked snippet lines are type errors, in strict mode with strict equality."""
    source = tmp_path / "snippet.py"
    source.write_text(_SNIPPET, encoding="utf-8")
    monkeypatch.setenv("MYPYPATH", str(Path(checks.__file__).parents[2]))
    out, _, _ = mypy.api.run(
        [
            "--strict",
            "--strict-equality",
            "--no-incremental",
            "--no-site-packages",
            "--cache-dir",
            os.devnull,
            "--config-file",
            os.devnull,
            str(source),
        ]
    )
    rows = out.splitlines()
    wrong = {int(row.split(":")[1]) for row in rows if ": error:" in row}
    lines = _SNIPPET.splitlines()
    marked = {n for n, row in enumerate(lines, start=1) if _REFUSED in row}
    revealed = [n for n, row in enumerate(lines, start=1) if _REVEAL in row]
    notes = {int(row.split(":")[1]): row for row in rows if ": note: Revealed type is" in row}
    That(wrong).equals(marked, out)
    That(sorted(notes)).equals(revealed, out)
    shown = [_shown(notes[n], p) for n, p in zip(revealed, _PARAMETERS, strict=True)]
    why = f"mypy read another copy of the module than the one imported:\n{out}"
    That(shown).equals(_imported(), why)
