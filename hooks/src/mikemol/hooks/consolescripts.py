# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Which console scripts a repo's venv rule must list for its own gate to run (nemik:W2155).

⚑ A VENV RULE LISTS ITS SCRIPTS; A WHEEL DOES NOT BRING THEM. nemik's `venv_from_hub` writes one
launcher per entry of its `console_scripts` dict and nothing else, so a repo that depends on
`mikemol-hooks` has the modules and none of the scripts until its BUILD names them. A gate script
that calls one then fails at run time, in somebody else's build (read 2026-11-29, nemik
`bazel/venv.bzl` line 163).

⚑ THE REQUIRED SET IS DERIVED, NEVER TYPED. It is the `mikemol-NAME` words the repo's gate scripts
contain, kept only when some dist DECLARES that name in its `[project.scripts]` (so a word that is
prose, or another repo's tool, is not demanded), plus the names the caller adds for scripts the
gate reaches indirectly (the admitter's two). A hand-written list was already wrong when it was
proposed: nemik's own dict outgrew the card's three.

The BUILD text is read as syntax, not searched: Starlark call syntax is Python's, so `ast` finds the
`venv_from_hub` calls and their `console_scripts` keyword whatever the formatting or comments.

CONSUMED BY: `consolescripts_cli` (the `mikemol-console-scripts` command). No repo's gate calls it
yet: wiring it into nemik's is nemik's change.
"""

import ast
import re
import tomllib
from collections.abc import Iterable

VENV_RULE = "venv_from_hub"
"""The rule whose `console_scripts` dict is read."""

DICT_KEYWORD = "console_scripts"
"""The keyword of that rule that lists the launchers."""

_TOKEN = re.compile(r"mikemol-[a-z0-9]+(?:-[a-z0-9]+)*")


class NoVenvRuleError(Exception):
    """The BUILD text holds no `venv_from_hub` call with a literal `console_scripts` dict."""


def _table(value: object) -> dict[str, object]:
    """Read a parsed TOML value as a table.

    Returns:
        the table with string keys, or an empty one when the value is not a table.

    """
    if not isinstance(value, dict):
        return {}
    return {str(key): item for key, item in value.items()}


def declared(pyprojects: Iterable[str]) -> set[str]:
    """Collect the script names that dists declare in `[project.scripts]`.

    Returns:
        every key of every `[project.scripts]` table across the given pyproject texts.

    """
    names: set[str] = set()
    for text in pyprojects:
        loaded: object = tomllib.loads(text)
        project = _table(_table(loaded).get("project"))
        names.update(_table(project.get("scripts")))
    return names


def tokens(gate_texts: Iterable[str]) -> set[str]:
    """Collect the `mikemol-NAME` words in the gate's scripts.

    Returns:
        every distinct such word, whether or not any dist declares it.

    """
    return {str(found.group()) for text in gate_texts for found in _TOKEN.finditer(text)}


def required(wanted: set[str], known: set[str], extra: Iterable[str] = ()) -> set[str]:
    """Narrow the gate's words to the declared scripts, then add the indirect ones.

    Returns:
        the words that are declared scripts, plus `extra` as given.

    """
    return (wanted & known) | set(extra)


def listed(build_text: str) -> set[str]:
    """Read the launcher names a BUILD text's venv rules list.

    Returns:
        the union of the literal keys of every `console_scripts` dict passed to a `venv_from_hub`
        call.

    Raises:
        NoVenvRuleError: no such call carries a literal dict, so nothing can be judged.

    """
    names: set[str] = set()
    found = False
    for node in ast.walk(ast.parse(build_text)):
        if not isinstance(node, ast.Call) or _callee(node) != VENV_RULE:
            continue
        for keyword in node.keywords:
            if keyword.arg == DICT_KEYWORD and isinstance(keyword.value, ast.Dict):
                found = True
                names.update(
                    key.value
                    for key in keyword.value.keys
                    if isinstance(key, ast.Constant) and isinstance(key.value, str)
                )
    if not found:
        msg = f"no {VENV_RULE} call with a literal {DICT_KEYWORD} dict"
        raise NoVenvRuleError(msg)
    return names


def missing(build_text: str, must: set[str]) -> list[str]:
    """Name each required script the BUILD text's venv rules do not list.

    Returns:
        the absent names, sorted; empty when the venv lists them all.

    """
    return sorted(must - listed(build_text))


def _callee(call: ast.Call) -> str:
    """Name what a call invokes.

    Returns:
        the function's bare name, or the empty string for any other callee shape.

    """
    return call.func.id if isinstance(call.func, ast.Name) else ""
