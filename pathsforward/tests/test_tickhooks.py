# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for the tick hooks: stored whole, run in order, never able to break the tick (W1348).

⚑ THE CONTROLS ARE THE THREE WAYS A HOOK COULD HURT THE TICK: a bad line surfacing mid-tick (it is
refused when stored), a failing command stopping the commands after it (it does not), and a hook
changing the exit status or the lock (it cannot). The process is a recorder except in the tests
that run `echo`, `false` and a missing command for real.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, cast

import pytest
from mikemol.expect import Having, That, holds, needed

from mikemol.pathsforward import cli, tickhooks
from mikemol.pathsforward.model import RefusedError

if TYPE_CHECKING:
    from collections.abc import Sequence

Doc = dict[str, object]
OVER = 25
HERE = Path()


def _runner(codes: dict[str, int], output: str = "") -> tuple[tickhooks.Runner, list[str]]:
    seen: list[str] = []

    def run(argv: Sequence[str], cwd: Path) -> tuple[int, str]:
        del cwd
        seen.append(argv[0])
        return codes.get(argv[0], 0), output

    return run, seen


def _repo(tmp_path: Path) -> Path:
    state = tmp_path / "myrepo" / ".claude" / "paths-forward.json"
    state.parent.mkdir(parents=True)
    doc: Doc = {"counter": 0, "waypoints": [], "project_root": str(tmp_path / "myrepo")}
    state.write_text(json.dumps(doc), encoding="utf-8")
    return state


def _doc(state: Path) -> Doc:
    return cast("Doc", json.loads(state.read_text(encoding="utf-8")))


def test_blank_and_comment_lines_are_skipped_and_the_rest_kept_in_order() -> None:
    """Only commands survive, stripped, in the order written."""
    text = "# the hooks\n\n  git pull  \nnemik-inbound nemik\n   # not this\n"
    That(tickhooks.lines_of(text)).equals(["git pull", "nemik-inbound nemik"])
    That(tickhooks.lines_of("")).equals([])


def test_an_unbalanced_quote_is_refused_when_stored_not_mid_tick() -> None:
    """The control: the line is named in the refusal."""
    with pytest.raises(RefusedError, match="tick hook"):
        tickhooks.lines_of('echo ok\necho "open\n')


def test_stored_reads_only_a_list_of_strings() -> None:
    """Absent, a string, or a list with a number reads as what it validly holds."""
    That(tickhooks.stored({})).equals([])
    That(tickhooks.stored({tickhooks.KEY: "git pull"})).equals([])
    That(tickhooks.stored({tickhooks.KEY: ["git pull", 3, "x"]})).equals(["git pull", "x"])


def test_a_failing_hook_is_reported_and_the_next_still_runs() -> None:
    """The control: `b` exits 3, `c` runs anyway, and each result line names its status."""
    run, seen = _runner({"b": 3})
    said = tickhooks.run_all(["a x", "b", "c"], HERE, run)
    That(seen).equals(["a", "b", "c"])
    That(said[:3]).equals(["HOOK a x exit 0", "HOOK b exit 3", "HOOK c exit 0"])
    That(len(said)).equals(len(["a x", "b", "c"]) + 1)
    needed(said[-1].startswith("slowest: "))


def _meter(readings: list[tuple[float, float]]) -> tickhooks.Meter:
    ticks = iter(readings)
    return lambda: next(ticks)


def test_records_keep_each_hooks_exit_output_and_its_own_read_time() -> None:
    """W2169: one record per hook with the whole output, stamped when THAT hook finished.

    W2260: and the wall and CPU seconds the meter saw across THAT hook, not across the tick.
    """
    run, _ = _runner({"b": 3}, "one\ntwo\n")
    ticks = iter(["2026-10-30T00:00:01Z", "2026-10-30T00:00:09Z"])
    meter = _meter([(0.0, 0.0), (1.5, 0.25), (1.5, 0.25), (4.0, 3.0)])
    found = tickhooks.records(["a x", "b"], HERE, lambda: next(ticks), run, meter)
    That(found).equals(
        [
            {
                "command": "a x",
                "exit": 0,
                "read_at": "2026-10-30T00:00:01Z",
                "output": "one\ntwo\n",
                "wall_s": 1.5,
                "cpu_s": 0.25,
            },
            {
                "command": "b",
                "exit": 3,
                "read_at": "2026-10-30T00:00:09Z",
                "output": "one\ntwo\n",
                "wall_s": 2.5,
                "cpu_s": 2.75,
            },
        ]
    )
    That(tickhooks.records([], HERE, lambda: "unused", run)).equals([])


def test_the_slowest_line_names_the_hook_with_the_largest_wall_time() -> None:
    """W2260: one line, the largest wall (not CPU), and nothing for an uncosted record."""
    found: list[Doc] = [
        {"command": "a", "wall_s": 1.0, "cpu_s": 0.5},
        {"command": "b", "wall_s": 5.0, "cpu_s": 0.1},
        {"command": "c", "wall_s": 2.0, "cpu_s": 9.0},
    ]
    That(tickhooks.slowest(found)).equals("slowest: b wall 5.0s cpu 0.1s")
    holds(not tickhooks.slowest([{"command": "old", "exit": 0}]))
    holds(not tickhooks.slowest([]))


def test_long_output_is_capped_with_a_count_of_the_rest() -> None:
    """Twenty-five lines show twenty indented and say how many were left out."""
    run, _ = _runner({}, "".join(f"line {n}\n" for n in range(OVER)))
    said = tickhooks.run_all(["noisy"], HERE, run)
    That(said[0]).equals("HOOK noisy exit 0")
    That(len(said)).equals(1 + tickhooks.SHOWN + 1 + 1)
    That(said[1]).equals("  line 0")
    That(said[-2]).equals(f"  ... {OVER - tickhooks.SHOWN} more line(s)")
    needed(said[-1].startswith("slowest: noisy wall "))


def test_the_real_runner_captures_output_and_reports_a_missing_command(tmp_path: Path) -> None:
    """Echo answers with its words; a command that is not there is 127 with the reason."""
    That(tickhooks.run_process(["echo", "hi"], tmp_path)).equals((0, "hi\n"))
    code, why = tickhooks.run_process(["no-such-tick-hook-command"], tmp_path)
    That(code).equals(tickhooks.NOT_FOUND)
    Having(why).contains("no-such-tick-hook-command")


def test_set_stores_whole_and_an_empty_file_clears(tmp_path: Path) -> None:
    """`--tick-hooks-set` replaces the list; a file with no commands that retires each is none."""
    state = _repo(tmp_path)
    source = tmp_path / "hooks.txt"
    source.write_text("echo one\n# c\necho two\n", encoding="utf-8")
    That(cli.main(["--state", str(state), "--tick-hooks-set", str(source)])).equals(0)
    That(_doc(state)[tickhooks.KEY]).equals(["echo one", "echo two"])
    source.write_text("# retires: echo one\n# retires: echo two\n", encoding="utf-8")
    That(cli.main(["--state", str(state), "--tick-hooks-set", str(source)])).equals(0)
    That(_doc(state)[tickhooks.KEY]).equals([])


def test_tick_open_runs_the_stored_hooks_and_a_failing_one_changes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Real echo and false: both reported, the exit status and the held lock are the tick's own."""
    state = _repo(tmp_path)
    source = tmp_path / "hooks.txt"
    source.write_text("echo hello\nfalse\necho after\n", encoding="utf-8")
    That(cli.main(["--state", str(state), "--tick-hooks-set", str(source)])).equals(0)
    capsys.readouterr()
    That(cli.main(["--state", str(state), "--tick-open", "tester"])).equals(0)
    said = capsys.readouterr().out.splitlines()
    Having(said).contains("HOOK echo hello exit 0")
    Having(said).contains("  hello")
    Having(said).contains("HOOK false exit 1")
    Having(said).contains("HOOK echo after exit 0")
    needed(said[-1].startswith("tick open as tester"))
    needed(_doc(state)["lock"])


def test_tick_open_json_prints_one_document_with_each_hooks_utc_record(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """W2169: one JSON object; hooks carry exit, output and a UTC stamp; the text stays in lines."""
    state = _repo(tmp_path)
    source = tmp_path / "hooks.txt"
    source.write_text("echo hello\nfalse\n", encoding="utf-8")
    That(cli.main(["--state", str(state), "--tick-hooks-set", str(source)])).equals(0)
    capsys.readouterr()
    That(cli.main(["--state", str(state), "--tick-open", "tester", "--json"])).equals(0)
    document = cast("Doc", json.loads(capsys.readouterr().out))
    That(document["holder"]).equals("tester")
    That(document["exit"]).equals(0)
    hooks = cast("list[Doc]", document["hooks"])
    That([(h["command"], h["exit"]) for h in hooks]).equals([("echo hello", 0), ("false", 1)])
    That(hooks[0]["output"]).equals("hello\n")
    stamp = "2026-10-30T00:00:00Z"
    for hook in hooks:
        read_at = str(hook["read_at"])
        That(len(read_at)).equals(len(stamp))
        needed(read_at.endswith("Z"))
        That(read_at[4]).equals("-")
        That(read_at[10]).equals("T")
    lines = cast("list[str]", document["lines"])
    Having(lines).contains("HOOK echo hello exit 0")
    needed(lines[-1].startswith("tick open as tester"))
