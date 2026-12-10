# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The ruff and mypy config files a project declares for the edit hook (W3488, nemik:W2524).

⚑ A FILE THAT PASSES THE HOOK CAN FAIL THE GATE when the two read different configs. nemik's edit
hook judged `pyproject.toml` (88 columns, narrower rules) while its gate's ratchets judged
`ruff-house.toml` and `mypy-house.ini` (100 columns, complexity and magic-value rules, no `Any`
expression): six refs passed the hook and failed the gate with 29 ruff and 9 mypy findings.

⚑ OPT-IN, SO NO OTHER REPOSITORY CHANGES. A project declares the pair in its own pyproject:

    [tool.mikemol-hooks.pycheck]
    ruff_config = "ruff-house.toml"
    mypy_config = "mypy-house.ini"

⚑⚑ A DECLARATION THAT DOES NOT RESOLVE IS REFUSED, NEVER FALLEN BACK FROM. Falling back to the
project's own choice is exactly the failure this module closes: the hook judges under the wrong
config and passes what the gate fails, and a one-character typo reaches it. So the default applies
only where the table is ABSENT. Once `[tool.mikemol-hooks.pycheck]` exists, `refusal` names the
first thing wrong with it: an unreadable pyproject, a table or key of the wrong type, a key left
out (the pair is declared whole), a value that is not a non-empty string, a path outside the project
root (absolute, `..`, or a link leading out of it), or a path that is not a file. Reading or
resolving that raises OSError or ValueError (not UTF-8, a NUL in a value, a link loop) is a refusal
too, because a hook that raises exits non-2 and the harness lets the edit through. Any other error
is a bug and propagates.

NOT CLAIMED: `tool = "x"` (the whole `tool` key the wrong type) reads as no declaration, since it
cannot hold the table; a project may declare a weaker pair; an absolute path inside the root is
accepted; the pyproject is read once by `refusal` and again by each chooser.

CONSUMED BY: `pycheck`, `pycheck_clear` and `pycheck_format`, each of which asks `refusal` first.
"""

import tomllib
from pathlib import Path

from mikemol.hooks import payload, project_root

TABLE = "pycheck"
RUFF_KEY = "ruff_config"
MYPY_KEY = "mypy_config"
_KEYS = (RUFF_KEY, MYPY_KEY)
_SECTION = f"[tool.mikemol-hooks.{TABLE}]"


def _document(root: Path) -> tuple[dict[str, object] | None, str | None]:
    # The parsed pyproject (None when the project has none), or the reason it cannot be read.
    marker = root / project_root.MARKER
    try:
        doc: object = tomllib.loads(marker.read_text(encoding="utf-8"))
        return payload.as_record(doc), None
    except Exception as caught:
        if isinstance(caught, FileNotFoundError):
            return None, None
        # ValueError covers TOMLDecodeError and UnicodeDecodeError (a pyproject that is not UTF-8).
        if not isinstance(caught, (OSError, ValueError)):
            raise
        return None, f"{marker}: cannot be read ({caught}), so {_SECTION} cannot be resolved"


def _table(doc: dict[str, object]) -> object | None:
    # The declared table as written, None when the pyproject does not declare one at all.
    tool = payload.as_record(doc.get("tool"))
    hooks = tool.get("mikemol-hooks")
    if not isinstance(hooks, dict):
        return None if hooks is None else {}
    return payload.as_record(hooks).get(TABLE)


def _resolved(root: Path, key: str, named: object) -> tuple[Path | None, str | None]:
    # One declared file, or why it is not one. Containment is judged after links are followed.
    if not isinstance(named, str) or not named:
        return None, f"{_SECTION} {key} must be a non-empty path string"
    found = root / named
    try:
        inside = found.resolve().is_relative_to(root.resolve())
        is_file = found.is_file()
    except Exception as caught:
        # A NUL in the value (ValueError) or a link loop (OSError) is a bad declaration, never a
        # crash: a hook that raises exits non-2, which the harness reads as "allow the edit".
        if not isinstance(caught, (OSError, ValueError)):
            raise
        return None, f"{_SECTION} {key} = {named!r} cannot be resolved ({caught})"
    if not inside:
        return None, f"{_SECTION} {key} = {named!r} is outside the project root {root}"
    if not is_file:
        return None, f"{_SECTION} {key} = {named!r} is not a file under {root}"
    return found, None


def _declared(root: Path) -> tuple[dict[str, Path], str | None]:
    # The declared pair, or the first reason it does not resolve. An absent table is no refusal.
    doc, why = _document(root)
    if doc is None:
        return {}, why
    table = _table(doc)
    if table is None:
        return {}, None
    if not isinstance(table, dict):
        return {}, f"{_SECTION} must be a table naming {RUFF_KEY} and {MYPY_KEY}"
    record = payload.as_record(table)
    found: dict[str, Path] = {}
    for key in _KEYS:
        if key not in record:
            return {}, f"{_SECTION} does not name {key}; declare both {RUFF_KEY} and {MYPY_KEY}"
        path, why = _resolved(root, key, record[key])
        if path is None:
            return {}, why
        found[key] = path
    return found, None


def refusal(root: Path) -> str | None:
    """Say why the declaration in `root`'s pyproject does not resolve.

    Returns:
        the reason naming the key, or None when the table is absent or both files resolve.

    """
    return _declared(root)[1]


def ruff_config(root: Path) -> Path:
    """Choose the ruff config the edit hook judges `root` under.

    Returns:
        the declared `ruff_config` file, else ruff's own choice for the project.

    """
    return _declared(root)[0].get(RUFF_KEY) or project_root.ruff_config_for(root)


def mypy_config(path: str | Path, root: Path) -> Path | None:
    """Choose the mypy config the edit hook judges `path` under.

    Returns:
        the declared `mypy_config` file, else the nearest `mypy.ini` inside the project, else None
        when the project's pyproject governs it.

    """
    return _declared(root)[0].get(MYPY_KEY) or project_root.mypy_config_for(path)
