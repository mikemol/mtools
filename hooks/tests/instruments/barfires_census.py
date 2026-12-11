# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""W3505, under W3487: which tests of test_bar_fires reach a path outside the distribution.

The audit tests of `test_bar_fires.py` read the repository ABOVE the distribution (`_DIST.parent`:
the pre-commit gate, shell scripts, settings, other distributions). The tests that do not stay
inside the distribution. The split is the input of the move W3507 makes, and a count in a card is
a claim about it; this module makes it a reading anyone can rerun.

⚑ THE RULE. A module-level name REACHES OUTSIDE when its definition mentions `_DIST.parent`, or
mentions a module-level name that reaches outside; a test reaches outside when it is such a name.
The walk follows names only, by their identifier: a name bound inside a function that shadows a
module-level one is read as the module-level one, which can only add tests to the moves-out side.

⚑ WHAT IT DOES NOT SEE (the move W3507 makes carries its own witness for each). A constant bound
by an annotated, augmented or tuple-target assignment is not a definition here, so a reach
through one is missed (none occurs in test_bar_fires.py today). A fixture parameter is followed
only when the test body names it.
"""

import ast
from dataclasses import dataclass

ROOT_NAME = "_DIST"
ROOT_ATTR = "parent"
TEST_PREFIX = "test_"


@dataclass(frozen=True)
class Reading:
    """One test, and whether it reaches outside the distribution.

    Attributes:
        name: the test's name.
        outside: whether it reaches a path above the distribution.
        via: the module-level names its reach runs through, empty when it names the root itself.

    """

    name: str
    outside: bool
    via: tuple[str, ...]


def _loads(node: ast.AST) -> set[str]:
    """Return every identifier a node reads.

    Args:
        node: the tree to read.

    Returns:
        the names loaded anywhere under it.

    """
    return {sub.id for sub in ast.walk(node) if isinstance(sub, ast.Name)}


def _names_root(node: ast.AST) -> bool:
    """Say whether a tree spells `_DIST.parent`.

    Args:
        node: the tree to read.

    Returns:
        True when it holds that attribute access.

    """
    return any(
        isinstance(sub, ast.Attribute)
        and sub.attr == ROOT_ATTR
        and isinstance(sub.value, ast.Name)
        and sub.value.id == ROOT_NAME
        for sub in ast.walk(node)
    )


def _definitions(tree: ast.Module) -> dict[str, ast.AST]:
    """Return the module's top-level functions, classes and assigned names.

    Args:
        tree: the parsed module.

    Returns:
        each such name with its defining node; a later definition of a name replaces an earlier.

    """
    defs: dict[str, ast.AST] = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            defs[node.name] = node
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    defs[target.id] = node
    return defs


def _reaches(defs: dict[str, ast.AST]) -> dict[str, tuple[str, ...]]:
    """Find every module-level name that reaches outside, and one chain of names that carries it.

    A fixpoint, so the answer for a name does not depend on the order the names are walked in, and
    a cycle of names settles on what its members reach between them.

    Args:
        defs: the module's definitions.

    Returns:
        each name that reaches outside, with the names between it and the root (empty when its
        own definition names the root).

    """
    reach: dict[str, tuple[str, ...]] = {
        name: () for name, node in defs.items() if _names_root(node)
    }
    changed = True
    while changed:
        changed = False
        for name, node in defs.items():
            if name in reach:
                continue
            for other in sorted(_loads(node) - {name}):
                if other in reach:
                    reach[name] = (other, *reach[other])
                    changed = True
                    break
    return reach


def census(source: str) -> list[Reading]:
    """Read every test of a module as reaching outside the distribution or staying inside.

    Args:
        source: the text of the test module.

    Returns:
        one reading for each top-level `test_` function, in the order the module defines them.

    """
    tree = ast.parse(source)
    defs = _definitions(tree)
    reach = _reaches(defs)
    return [
        Reading(node.name, node.name in reach, reach.get(node.name, ()))
        for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name.startswith(TEST_PREFIX)
    ]
