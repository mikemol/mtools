# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses that a named tool and executable resolve to their live path and nothing else (W4365).

⚑ THE CONTROL IS THE ANSWER: a manifest that names the tool and lists the executable resolves to
the path beside it, and two tools that carry the same executable each resolve to their own; every
other shape (no manifest, unreadable, not JSON, not an object of tools, an unnamed tool, an
unlisted executable, a name with a separator) is a `Refused` that says what was missing.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from mikemol.expect import Having, That, holds, instance

from mikemol.endpoints import pinned

if TYPE_CHECKING:
    from collections.abc import Mapping
    from pathlib import Path

TWO_TOOLS = (
    '{"tools": {'
    '"nemik": {"build": "by-sha/a/nemik", "executables": ["mikemol-watchdog", "python"]},'
    '"nemik-pace": {"build": "by-sha/b/nemik", "executables": ["mikemol-watchdog"]}'
    "}}"
)


def _env(tmp_path: Path, text: str) -> dict[str, str]:
    path = tmp_path / "manifest.json"
    path.write_text(text, encoding="utf-8")
    return {pinned.ENV: str(path)}


def _pinned(tool: str, executable: str, env: Mapping[str, str]) -> pinned.Pinned:
    return instance(pinned.pinned_bin(tool, executable, env), pinned.Pinned)


def _refused(tool: str, executable: str, env: Mapping[str, str]) -> pinned.Refused:
    return instance(pinned.pinned_bin(tool, executable, env), pinned.Refused)


def test_a_named_tool_and_executable_resolve_beside_the_manifest(tmp_path: Path) -> None:
    """The positive control: the answer is live/<tool>/bin/<executable> beside the manifest."""
    found = _pinned("nemik", "mikemol-watchdog", _env(tmp_path, TWO_TOOLS))
    That(found.path).equals(str(tmp_path / "live" / "nemik" / "bin" / "mikemol-watchdog"))


def test_two_tools_with_one_executable_name_each_answer_their_own(tmp_path: Path) -> None:
    """Naming the tool keeps nemik and nemik-pace apart; the executable alone answers neither."""
    pace = _pinned("nemik-pace", "mikemol-watchdog", _env(tmp_path, TWO_TOOLS))
    That(pace.path).equals(str(tmp_path / "live" / "nemik-pace" / "bin" / "mikemol-watchdog"))


def test_the_answer_is_not_read_through_the_link(tmp_path: Path) -> None:
    """No `live/<tool>` exists beside the manifest; the path is answered, only built."""
    env = _env(tmp_path, TWO_TOOLS)
    holds(not (tmp_path / "live").exists())
    That(_pinned("nemik", "python", env).path).equals(
        str(tmp_path / "live" / "nemik" / "bin" / "python")
    )


def test_an_unlisted_executable_is_refused_naming_the_tool(tmp_path: Path) -> None:
    """The tool is named but does not list the executable: the reason names both."""
    found = _refused("nemik-pace", "python", _env(tmp_path, TWO_TOOLS))
    Having(found.why).contains("the tool nemik-pace lists no executable python")
    That(found.refusal).equals(pinned.PREFIX + found.why)


def test_an_unnamed_tool_is_refused_naming_what_the_manifest_does_name(tmp_path: Path) -> None:
    """A tool the manifest does not key is refused, and the reason lists the keys that are."""
    found = _refused("drum-x", "python", _env(tmp_path, TWO_TOOLS))
    Having(found.why).contains("names no tool drum-x")
    Having(found.why).contains("nemik, nemik-pace")


def test_a_manifest_that_is_not_a_tools_object_is_refused(tmp_path: Path) -> None:
    """Malformed JSON, a top-level list, no tools key and a tools list each refuse; none raises."""
    for text in ("{not json", '["nemik"]', '{"other": {}}', '{"tools": ["nemik"]}'):
        found = _refused("nemik", "python", _env(tmp_path, text))
        Having(found.refusal).contains(pinned.PREFIX + "the manifest ")


def test_a_tool_without_an_executables_list_lists_nothing(tmp_path: Path) -> None:
    """An entry that is not an object, or whose executables is not a list, lists nothing."""
    for text in ('{"tools": {"nemik": 7}}', '{"tools": {"nemik": {"executables": "python"}}}'):
        found = _refused("nemik", "python", _env(tmp_path, text))
        Having(found.why).contains("the tool nemik lists no executable python")


def test_one_malformed_tool_refuses_only_its_own_name(tmp_path: Path) -> None:
    """A foreign entry that is not the shape does not refuse a tool that is."""
    text = '{"tools": {"junk": 7, "nemik": {"executables": ["python", 3]}}}'
    That(_pinned("nemik", "python", _env(tmp_path, text)).path).equals(
        str(tmp_path / "live" / "nemik" / "bin" / "python")
    )


def test_no_manifest_named_and_no_file_are_refused(tmp_path: Path) -> None:
    """An unset variable with no HOME, an empty variable, and a path with no file each refuse."""
    absent = _refused("nemik", "python", {})
    Having(absent.why).contains("neither MIKEMOL_TOOLS_MANIFEST nor HOME is set")
    _refused("nemik", "python", {pinned.ENV: ""})
    missing = {pinned.ENV: str(tmp_path / "absent.json")}
    Having(_refused("nemik", "python", missing).why).contains("cannot be read")


def test_a_name_with_a_separator_is_refused_before_any_read(tmp_path: Path) -> None:
    """A tool or executable that climbs out of live/<tool>/bin is not a name, whatever is listed."""
    text = (
        '{"tools": {"../x": {"executables": ["python"]}, "nemik": {"executables": ["../python"]}}}'
    )
    env = _env(tmp_path, text)
    _refused("../x", "python", env)
    _refused("nemik", "../python", env)
    _refused("nemik", "", env)
    _refused("", "python", env)


def _home_manifest(tmp_path: Path) -> dict[str, str]:
    path = tmp_path / pinned.HOME_MANIFEST
    path.parent.mkdir(parents=True)
    path.write_text(TWO_TOOLS, encoding="utf-8")
    return {"HOME": str(tmp_path)}


def test_an_unset_variable_falls_back_to_the_manifest_under_home(tmp_path: Path) -> None:
    """A session with no MIKEMOL_TOOLS_MANIFEST reads the file luthen publishes under HOME."""
    got = _pinned("nemik", "python", _home_manifest(tmp_path))
    That(got.path).equals(str(tmp_path / ".local/share/luthen-tools/live/nemik/bin/python"))


def test_the_variable_wins_over_the_manifest_under_home(tmp_path: Path) -> None:
    """A named path is never overridden by the default, even when the default would answer."""
    other = tmp_path / "other"
    other.mkdir()
    env = {**_home_manifest(tmp_path), **_env(other, '{"tools": {"nemik": {"executables": []}}}')}
    _refused("nemik", "python", env)
