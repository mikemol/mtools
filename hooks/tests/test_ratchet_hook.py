# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The ratchet-emit block is put into a gate script once, after its anchor (W1928)."""

from __future__ import annotations

import io
from typing import TYPE_CHECKING

from mikemol.expect import Having, That, needed, present

from mikemol.hooks import ratchet_hook

if TYPE_CHECKING:
    from pathlib import Path

_SPEC = ratchet_hook.Spec(
    after="ratchet check",
    tool="$wt/.venv/bin/mikemol-ratchet-emit",
    ratchet="$wt/.venv/bin/mikemol-ratchet",
    name='$(basename "$real_root")',
    tree="$wt",
)
_SCRIPT = "set -e\necho ratchet check\necho later\n"


def _args(script: Path, *extra: str) -> list[str]:
    return [
        str(script),
        "--after",
        _SPEC.after,
        "--tool",
        _SPEC.tool,
        "--ratchet",
        _SPEC.ratchet,
        "--name",
        _SPEC.name,
        "--dir",
        _SPEC.tree,
        *extra,
    ]


def test_the_block_goes_right_after_the_anchor_and_names_the_four_inputs() -> None:
    """The lines after the anchor are the block; the rest of the script is as it was."""
    result = ratchet_hook.insert(_SCRIPT, _SPEC)
    result = present(result)
    lines = result.splitlines()
    That(lines[:2]).equals(["set -e", "echo ratchet check"])
    That(lines[-1]).equals("echo later")
    Having(result).contains('RATCHET_BIN="$wt/.venv/bin/mikemol-ratchet"')
    Having(result).contains('"$(basename "$real_root")" "$wt"')
    needed(result.endswith("\n"))


def test_a_script_that_already_has_the_block_is_left_alone() -> None:
    """Idempotent: the second insert returns the text unchanged."""
    once = ratchet_hook.insert(_SCRIPT, _SPEC)
    once = present(once)
    That(ratchet_hook.insert(once, _SPEC)).equals(once)


def test_an_anchor_in_no_line_is_not_guessed_at() -> None:
    """Never appended where it might follow an exit: the insert answers None."""
    elsewhere = ratchet_hook.Spec("no such line", "t", "r", "n", "d")
    That(ratchet_hook.insert(_SCRIPT, elsewhere)).is_same(None)


def test_the_command_prints_a_dry_run_and_writes_only_with_write(tmp_path: Path) -> None:
    """Without --write the block is shown and the file is unchanged; with it the file gains it."""
    script = tmp_path / "gate.sh"
    script.write_text(_SCRIPT, encoding="utf-8")
    out = io.StringIO()
    That(ratchet_hook.main(_args(script), out)).equals(0)
    Having(out.getvalue()).contains("dry run")
    That(script.read_text(encoding="utf-8")).equals(_SCRIPT)
    That(ratchet_hook.main(_args(script, "--write"), io.StringIO())).equals(0)
    Having(script.read_text(encoding="utf-8")).contains("mikemol-ratchet-emit")
    again = io.StringIO()
    That(ratchet_hook.main(_args(script, "--write"), again)).equals(0)
    Having(again.getvalue()).contains("unchanged")


def test_a_bad_command_line_or_a_missing_anchor_is_refused(tmp_path: Path) -> None:
    """Usage is exit 2; an anchor in no line or an unreadable script is exit 4."""
    script = tmp_path / "gate.sh"
    script.write_text("echo nothing\n", encoding="utf-8")
    That(ratchet_hook.main([str(script)], io.StringIO())).equals(ratchet_hook.EXIT_USAGE)
    That(ratchet_hook.main(_args(script), io.StringIO())).equals(ratchet_hook.EXIT_REFUSED)
    gone = tmp_path / "gone.sh"
    That(ratchet_hook.main(_args(gone), io.StringIO())).equals(ratchet_hook.EXIT_REFUSED)


def test_a_relative_dir_or_an_empty_name_is_refused_and_an_absolute_or_expanded_dir_is_not(
    tmp_path: Path,
) -> None:
    """W2017: `--dir .` names the repository by an empty basename, so nothing is written for it."""
    relative = ratchet_hook.Spec(_SPEC.after, _SPEC.tool, _SPEC.ratchet, _SPEC.name, ".")
    nameless = ratchet_hook.Spec(_SPEC.after, _SPEC.tool, _SPEC.ratchet, "  ", "$wt")
    Having(str(ratchet_hook.unsound_reason(relative))).contains("--dir")
    Having(str(ratchet_hook.unsound_reason(nameless))).contains("--name")
    for tree in ("/abs/path", "$PWD", '"$(pwd)"', "$(pwd)", "~/work"):
        sound = ratchet_hook.Spec(_SPEC.after, _SPEC.tool, _SPEC.ratchet, _SPEC.name, tree)
        That(ratchet_hook.unsound_reason(sound)).is_same(None)
    script = tmp_path / "gate.sh"
    script.write_text(_SCRIPT, encoding="utf-8")
    args = [*_args(script, "--write")]
    args[args.index("--dir") + 1] = "."
    That(ratchet_hook.main(args, io.StringIO())).equals(ratchet_hook.EXIT_REFUSED)
    That(script.read_text(encoding="utf-8")).equals(_SCRIPT)
