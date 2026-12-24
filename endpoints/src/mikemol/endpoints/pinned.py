# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Name the pinned install of a fleet tool from luthen's tools manifest (W4365, W3301).

⚑⚑ THE CALLER NAMES THE TOOL AND THE EXECUTABLE. Luthen publishes `manifest.json`,
`{"tools": {<tool>: {"build": ..., "executables": [...]}}}`, and the pinned install of a tool is
`live/<tool>/bin/<executable>` beside it. A manifest key is a published name like an endpoint name,
not host layout. There is no search by executable: two tools (`nemik` and `nemik-pace`) carry the
same executable names, so a search has no single answer and a caller that wants one names its tool.

⚑ THE ANSWER IS ONE OF TWO VARIANTS, NEVER A MAYBE: `Pinned(path)` or `Refused(why)`. A missing or
unreadable manifest, a file that is not the shape above, a tool the manifest does not name, an
executable the tool does not list and a name that carries a path separator each give a `Refused`
that names what was missing. The caller prints `Refused.refusal` and stops; it never reaches for the
working tree, `sys.executable` or `PATH`, because a line that names a build nobody pinned is the
fault this module exists to remove.

⚑ THE MANIFEST IS READ INTO ITS SHAPE ONCE: `{tool: [executable, ...]}`, every entry that is not
that shape holding no executables, so a malformed foreign entry refuses only its own tool.

⚑ THE ANSWER IS A STRING, NEVER READ OR RESOLVED: `live/<tool>` is a link the host moves, and this
module builds the path from the manifest's own directory without following it.

`MIKEMOL_TOOLS_MANIFEST` holds the manifest's PATH; unset, the file luthen publishes under `$HOME`
is read. `HOME` comes from the environment passed in, never from the process.

CONSUMED BY: mikemol-hooks (`beat.restart_command`) and mikemol-pathsforward (`--watchdog-line`).
"""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import NoReturn

ENV = "MIKEMOL_TOOLS_MANIFEST"
HOME_MANIFEST = ".local/share/luthen-tools/manifest.json"
LIVE = "live"
PREFIX = "no pinned bin is named: "

# ⚑ THE SAME ALIAS //grade and //ratchet each carry: a leaf dist cannot import either, so the one
# boundary below reads the parsed file into it and every check after is a narrowing, not a cast.
type Json = bool | int | float | str | list[Json] | dict[str, Json] | None


@dataclass(frozen=True)
class Pinned:
    """The manifest names the tool and lists the executable: its pinned path.

    Attributes:
        path: `live/<tool>/bin/<executable>` beside the manifest, built and never resolved.

    """

    path: str


@dataclass(frozen=True)
class Refused:
    """The manifest does not name a pinned bin for this tool and executable.

    Attributes:
        why: what was missing.

    """

    why: str

    @property
    def refusal(self) -> str:
        """The line a caller prints: the fixed prefix and the reason."""
        return PREFIX + self.why


class _UnnamedError(Exception):
    """Carries the reason up to `pinned_bin`, the one place a `Refused` is made."""

    def __init__(self, why: str) -> None:
        super().__init__(why)
        self.why = why


def _refuse(why: str) -> NoReturn:
    raise _UnnamedError(why)


def _manifest_path(environ: Mapping[str, str]) -> str:
    """Name luthen's manifest file: the variable's path, else the file luthen publishes under HOME.

    Returns:
        the path; with neither the variable nor `HOME` set the call refuses.

    """
    path = environ.get(ENV)
    if path:
        return path
    home = environ.get("HOME")
    if home:
        return str(Path(home) / HOME_MANIFEST)
    return _refuse(f"neither {ENV} nor HOME is set, so no manifest is named")


def _bare(name: str) -> bool:
    return bool(name) and "/" not in name and name not in {".", ".."}


def _executables(entry: Json) -> list[str]:
    """List the executables one tool entry names.

    Returns:
        the strings of its `executables` list; none when the entry is not that shape.

    """
    if not isinstance(entry, dict):
        return []
    listed = entry.get("executables")
    if not isinstance(listed, list):
        return []
    return [name for name in listed if isinstance(name, str)]


def _tools(path: str) -> dict[str, list[str]]:
    """Read the manifest into `{tool: [executable, ...]}`, the one boundary of this module.

    Returns:
        every tool the manifest keys, with the executables it lists.

    """
    try:
        doc: Json = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as caught:
        return _refuse(f"the manifest {path} cannot be read as JSON ({type(caught).__name__})")
    tools = doc.get("tools") if isinstance(doc, dict) else None
    if not isinstance(tools, dict):
        return _refuse(f"the manifest {path} holds no tools object")
    return {name: _executables(entry) for name, entry in tools.items()}


def _locate(tool: str, executable: str, environ: Mapping[str, str]) -> str:
    if not (_bare(tool) and _bare(executable)):
        _refuse(f"{tool!r} and {executable!r} must each be one name, with no separator")
    path = _manifest_path(environ)
    tools = _tools(path)
    if tool not in tools:
        named = ", ".join(sorted(tools))
        _refuse(f"the manifest names no tool {tool} (it names: {named})")
    if executable not in tools[tool]:
        _refuse(f"the tool {tool} lists no executable {executable}")
    return str(Path(path).parent / LIVE / tool / "bin" / executable)


def pinned_bin(tool: str, executable: str, environ: Mapping[str, str]) -> Pinned | Refused:
    """Name `live/<tool>/bin/<executable>` when the manifest names that tool and lists it.

    Returns:
        `Pinned` with the path beside the manifest, or `Refused` saying which of the manifest, the
        tool or the executable is missing.

    """
    try:
        return Pinned(_locate(tool, executable, environ))
    except _UnnamedError as caught:
        return Refused(caught.why)
