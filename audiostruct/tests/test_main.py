# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses for `mikemol-audio`: parent and children, end to end, over fakes and real files.

The subprocess runner is a fake that runs each child as `main(...)` in this process, and the
pipeline factory is a fake. So the handoff files, the parsing and the rendering are all real, and
no model, GPU or membudget is touched.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import TYPE_CHECKING

from mikemol.expect import Having, That, holds, needed

from mikemol.audiostruct.cli import LEDGER_ENV
from mikemol.audiostruct.main import main, parse_sources
from mikemol.audiostruct.stages import Pipeline

if TYPE_CHECKING:
    from collections.abc import Mapping

    import pytest

    from mikemol.audiostruct.whisperx_site import Settings

# The exit code the stand-in membudget script ends with when it sees what it should.
_SCRIPT_EXIT = 7

_SEGMENT: dict[str, object] = {"start": 0.0, "end": 1.0, "text": " hello", "speaker": "SPEAKER_00"}
# membudget's exit code when admission refuses a lease.
_REFUSED = 3
# main's exit code for bad sources, argparse's usage code.
_USAGE = 2
_BATCH = 4
# Any executable stands in for membudget: the fake runner never runs it.
_MEMBUDGET = sys.executable


def _result(_clip: object, *_rest: object) -> dict[str, object]:
    return {"segments": [dict(_SEGMENT)]}


def _fake(settings: Settings) -> Pipeline:
    """Build a pipeline whose every stage answers one fixed segment, checking the settings arrived.

    Returns:
        the fake pipeline.

    """
    That(settings.batch_size).equals(_BATCH)
    return Pipeline(
        load_audio=lambda path: f"clip:{path}",
        transcriber=lambda: _result,
        aligner=lambda: _result,
        diarizer=lambda _token: _result,
        token=lambda: "hf_unused",
        release=lambda: None,
    )


def _argv(tmp_path: Path, *sources: str, membudget: str = _MEMBUDGET) -> list[str]:
    return [
        "--membudget",
        membudget,
        "--ledger",
        str(tmp_path / "gpu.ledger"),
        "--workdir",
        str(tmp_path / "work"),
        "--out",
        str(tmp_path / "out"),
        "--model",
        "large-v3",
        "--device",
        "cuda",
        "--compute-type",
        "float16",
        "--batch-size",
        "4",
        "--language",
        "en",
        "--token-file",
        str(tmp_path / "token"),
        *sources,
    ]


def test_the_parent_runs_three_children_and_writes_one_transcript_per_label(
    tmp_path: Path,
) -> None:
    """Each stage runs as a child under membudget; the handoffs chain; each label gets its .md."""
    (tmp_path / "work").mkdir()
    held: list[str] = []
    programs: list[str] = []

    def run(argv: list[str], _env: Mapping[str, str]) -> int:
        That(argv[:3]).equals([_MEMBUDGET, "hold", "1"])
        held.append(argv[3])
        programs.append(argv[5])
        return main(argv[6:], make=_fake)

    argv = _argv(tmp_path, "call a=a.wav", "call b=b.wav")
    That(main(argv, run=run, make=_fake, program="/opt/audio/bin/mikemol-audio")).equals(0)
    That(held).equals(["audiostruct-transcribe", "audiostruct-align", "audiostruct-diarize"])
    # ⚑ W295: every child is the parent's own program by absolute path, never a bare name.
    That(programs).equals(["/opt/audio/bin/mikemol-audio"] * 3)
    That(sorted(p.name for p in (tmp_path / "work").iterdir())).equals(
        ["align.json", "diarize.json", "transcribe.json"]
    )
    for label in ("call a", "call b"):
        text = (tmp_path / "out" / f"{label}.md").read_text(encoding="utf-8")
        needed(text.startswith(f"# Transcript: {label}\n"))
        Having(text).contains("SPEAKER_00")
        Having(text).contains("hello")


def test_the_default_program_is_this_process_by_absolute_path(tmp_path: Path) -> None:
    """With no `program`, the children re-invoke sys.argv[0] made absolute, so no PATH is needed.

    ⚑ Measured (W295): a bare `mikemol-audio` is on no PATH here, so the first real GPU runs
    needed audiostruct/.venv/bin put on PATH by hand.
    """
    (tmp_path / "work").mkdir()
    programs: list[str] = []

    def run(argv: list[str], _env: Mapping[str, str]) -> int:
        programs.append(argv[5])
        return main(argv[6:], make=_fake)

    That(main(_argv(tmp_path, "a=a.wav"), run=run, make=_fake)).equals(0)
    programs = needed(programs)
    needed(all(Path(p).is_absolute() and p == programs[0] for p in programs))


def test_a_failing_stage_writes_no_transcript(tmp_path: Path) -> None:
    """A refused lease returns membudget's code, and the parent renders nothing."""
    (tmp_path / "work").mkdir()

    def run(argv: list[str], _env: Mapping[str, str]) -> int:
        return _REFUSED if argv[3] == "audiostruct-align" else main(argv[6:], make=_fake)

    That(main(_argv(tmp_path, "call a=a.wav"), run=run, make=_fake)).equals(_REFUSED)
    holds(not (tmp_path / "out").exists())


def test_bad_sources_exit_2_before_any_stage(tmp_path: Path) -> None:
    """A source with no label, or a label given twice, stops the run before anything starts."""
    ran: list[list[str]] = []

    def run(argv: list[str], _env: Mapping[str, str]) -> int:
        ran.append(argv)
        return 0

    That(main(_argv(tmp_path, "a.wav"), run=run, make=_fake)).equals(_USAGE)
    That(main(_argv(tmp_path, "x=a.wav", "x=b.wav"), run=run, make=_fake)).equals(_USAGE)
    That(ran).equals([])


def test_a_membudget_that_cannot_run_is_refused_before_any_stage(tmp_path: Path) -> None:
    """A missing or non-executable membudget exits 2 with no stage started.

    ⚑ Measured on the real GPU: a bare `mikemol-membudget` on no PATH died as exit 127 inside
    the first stage. The parent now refuses up front, naming the path it was given.
    """
    ran: list[list[str]] = []

    def run(argv: list[str], _env: Mapping[str, str]) -> int:
        ran.append(argv)
        return 0

    absent = str(tmp_path / "no-such-membudget")
    That(main(_argv(tmp_path, "a=a.wav", membudget=absent), run=run, make=_fake)).equals(_USAGE)
    That(ran).equals([])


def test_a_missing_workdir_is_created_before_any_stage(tmp_path: Path) -> None:
    """A --workdir that does not exist yet is created by the parent, so the first handoff lands.

    ⚑ Measured on the real GPU (W522): with the directory absent, transcribe ran to the end and
    then died with FileNotFoundError writing transcribe.json. Every other test here creates the
    workdir first, which is how the defect went unseen.
    """

    def run(argv: list[str], _env: Mapping[str, str]) -> int:
        return main(argv[6:], make=_fake)

    holds(not (tmp_path / "work").exists())
    That(main(_argv(tmp_path, "a=a.wav"), run=run, make=_fake)).equals(0)
    needed((tmp_path / "work" / "diarize.json").is_file())


def test_the_default_runner_adds_the_ledger_to_the_environment_and_returns_the_exit_code(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The one test that starts a child: a script standing for membudget reads what it was given.

    It exits 7 only when it sees the ledger the parent added and a variable the parent's own
    environment already held, so a runner that drops either, or the exit code, is seen.
    """
    membudget = tmp_path / "membudget"
    membudget.write_text(
        "#!/bin/sh\n"
        f'[ "${LEDGER_ENV}" = "{tmp_path / "gpu.ledger"}" ] || exit 1\n'
        '[ "$AUDIOSTRUCT_INHERITED" = yes ] || exit 1\n'
        "exit 7\n",
        encoding="utf-8",
    )
    membudget.chmod(0o700)
    monkeypatch.setenv("AUDIOSTRUCT_INHERITED", "yes")

    argv = _argv(tmp_path, "a=a.wav", membudget=str(membudget))
    That(main(argv, make=_fake)).equals(_SCRIPT_EXIT)


def test_the_default_runner_leaves_the_childs_streams_where_the_parent_has_them(
    tmp_path: Path, capfd: pytest.CaptureFixture[str]
) -> None:
    """A stage's own output, and its error text, reach the operator's terminal and are not held.

    The stage child is long-running and prints its progress and its failures; a runner that
    captured them would show nothing until it ended, and one that discarded them would lose the
    only account of why a stage failed. The script writes one line to each stream and exits with
    the marker code, so the exit code is read at the same time.
    """
    membudget = tmp_path / "membudget"
    membudget.write_text(
        "#!/bin/sh\necho from-the-child-out\necho from-the-child-err >&2\nexit 7\n",
        encoding="utf-8",
    )
    membudget.chmod(0o700)

    argv = _argv(tmp_path, "a=a.wav", membudget=str(membudget))
    That(main(argv, make=_fake)).equals(_SCRIPT_EXIT)
    seen = capfd.readouterr()
    Having(seen.out).contains("from-the-child-out")
    Having(seen.err).contains("from-the-child-err")


def test_sources_keep_their_order_and_their_labels() -> None:
    """LABEL=PATH pairs come back in order, a path's own '=' kept."""
    That(parse_sources(["b=2.wav", "a=x=y.wav"])).equals([("b", "2.wav"), ("a", "x=y.wav")])
