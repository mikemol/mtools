# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The line --tick-open prints to start the idle watchdog: beside the writer, own repo, PATH."""

import json
from pathlib import Path

import pytest
from mikemol.expect import Having, That, needed

from mikemol.pathsforward import cli, watchdogcmd

_STATE = Path("/r/.claude/paths-forward.json")
_WRITER = "/w/mikemol-paths-forward"


def _none(_name: str) -> str | None:
    return None


def _own_bin(root: Path) -> Path:
    path = root / "hooks" / ".venv" / "bin"
    path.mkdir(parents=True)
    return path


def test_a_watchdog_on_path_is_used_and_names_the_state_and_the_writer() -> None:
    """The writer that printed the command is the one the watchdog asks."""
    got = watchdogcmd.command(_STATE, _WRITER, lambda _n: "/usr/bin/mikemol-watchdog")
    That(got).equals(f"/usr/bin/mikemol-watchdog --state {_STATE} --writer {_WRITER}")


def test_the_watchdog_beside_the_writer_beats_a_sibling_repos_copy_on_path(tmp_path: Path) -> None:
    """W1898: the host's pinned writer printed another repository's venv because PATH named it.

    The writer's own bin holds a watchdog here and PATH holds a decoy: the writer's wins. The
    control is the same writer with no watchdog beside it, which falls back to PATH as before.
    """
    bin_dir = tmp_path / "pinned" / "bin"
    bin_dir.mkdir(parents=True)
    writer = str(bin_dir / "mikemol-paths-forward")
    decoy = "/sibling/.venv/bin/mikemol-watchdog"
    That(watchdogcmd.command(_STATE, writer, lambda _n: decoy)).equals(
        f"{decoy} --state {_STATE} --writer {writer}"
    )
    own = bin_dir / "mikemol-watchdog"
    own.write_text("", encoding="utf-8")
    That(watchdogcmd.command(_STATE, writer, lambda _n: decoy)).equals(
        f"{own} --state {_STATE} --writer {writer}"
    )


def test_the_installed_script_in_this_repos_own_venv_comes_next(tmp_path: Path) -> None:
    """No PATH entry, but the repository the queue belongs to has the console script."""
    state = tmp_path / "repo" / ".claude" / "paths-forward.json"
    script = _own_bin(tmp_path / "repo") / "mikemol-watchdog"
    script.write_text("", encoding="utf-8")
    got = watchdogcmd.command(state, _WRITER, _none)
    That(got).equals(f"{script} --state {state} --writer {_WRITER}")


def test_this_repos_interpreter_runs_the_module_before_a_venv_is_rebuilt(tmp_path: Path) -> None:
    """The form that works while the console script does not exist yet."""
    state = tmp_path / "repo" / ".claude" / "paths-forward.json"
    python = _own_bin(tmp_path / "repo") / "python"
    python.write_text("", encoding="utf-8")
    got = watchdogcmd.command(state, _WRITER, _none)
    That(got).equals(f"{python} -m mikemol.hooks.watchdog --state {state} --writer {_WRITER}")


def test_another_repos_command_never_reaches_into_a_checkout_under_the_home_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W2382: HOME holds a working mtools venv, and a repo that is not mtools must not use it.

    The old lookup read `~/github/mtools/hooks/.venv`, so a command printed for any repo pointed at
    mtools' live working tree. The control is the same home with the repo's own venv present, which
    is used: the venv under the queue's own root is the one that belongs to it.
    """
    home = tmp_path / "home"
    decoy = _own_bin(home / "github" / "mtools")
    for name in ("python", "mikemol-watchdog"):
        (decoy / name).write_text("", encoding="utf-8")
    monkeypatch.setenv("HOME", str(home))
    state = tmp_path / "other" / ".claude" / "paths-forward.json"
    That(watchdogcmd.command(state, _WRITER, _none)).is_same(None)
    Having(watchdogcmd.tick_line(state, _WRITER, _none)).lacks(str(home))
    own = _own_bin(tmp_path / "other") / "mikemol-watchdog"
    own.write_text("", encoding="utf-8")
    That(watchdogcmd.command(state, _WRITER, _none)).equals(
        f"{own} --state {state} --writer {_WRITER}"
    )


def test_no_watchdog_anywhere_prints_no_command() -> None:
    """A command that cannot run is worse than none."""
    That(watchdogcmd.command(_STATE, _WRITER, _none)).is_same(None)


def test_the_tick_line_names_the_running_writer_by_the_path_it_was_run_as() -> None:
    """The watchdog asks the copy that printed the line, a relative path made absolute."""
    line = watchdogcmd.tick_line(_STATE, "relative/writer", lambda _n: "/bin/wd")
    needed(line.startswith("watchdog: start it in the background: /bin/wd --state "))
    Having(line).contains(f"--writer {Path.cwd() / 'relative' / 'writer'}")


def test_the_writer_path_is_not_resolved_so_a_rebuilt_tree_cannot_swap_it() -> None:
    """A path through `..` stays as typed: resolving would follow links into a bazel output tree."""
    typed = "/repo/.venv/../.venv/bin/mikemol-paths-forward"
    That(watchdogcmd.writer_named(typed, _none)).equals(typed)
    That(str(Path(typed).resolve())).not_equals(typed)


def test_a_bare_writer_name_is_looked_up_on_path_and_kept_when_it_is_not_found() -> None:
    """A name with no slash has no path of its own: PATH answers, else it stays as typed."""
    That(watchdogcmd.writer_named("mikemol-paths-forward", lambda _n: "/p/writer")).equals(
        "/p/writer"
    )
    That(watchdogcmd.writer_named("mikemol-paths-forward", _none)).equals("mikemol-paths-forward")


def test_the_tick_line_says_so_when_no_watchdog_is_found() -> None:
    """A missing watchdog shows up in the opening output instead of hiding."""
    line = watchdogcmd.tick_line(_STATE, "w", _none)
    needed(line.startswith("watchdog: none found"))


def test_tick_open_prints_the_watchdog_line_before_its_closing_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The line a session copies into a background task is part of the opening output."""
    state = tmp_path / "myrepo" / ".claude" / "paths-forward.json"
    state.parent.mkdir(parents=True)
    root = str(state.parent.parent)
    doc: dict[str, object] = {"counter": 0, "waypoints": [], "project_root": root}
    state.write_text(json.dumps(doc), encoding="utf-8")
    That(cli.main(["--state", str(state), "--tick-open", "tester"])).equals(0)
    said = capsys.readouterr().out.splitlines()
    needed(any(line.startswith("watchdog: ") for line in said))
    needed(said[-1].startswith("tick open as tester"))
