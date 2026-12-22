# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The cache measure reads where bazel writes, names each base's workspace, and deletes nothing."""

import json
from collections.abc import Sequence
from pathlib import Path
from typing import cast

import pytest
from mikemol.expect import Having, That, holds

from mikemol.buildtel import cachebytes, targetsend

_NOW = "2026-10-18T00:00:00Z"
_NOW_NS = 1_792_281_600_000_000_000
_TEN = 10
_FILE_BYTES = 5000
_CEILING = 100_000


def _fixed(_path: Path) -> int:
    return _TEN


def _base(root: Path, name: str, workspace: str | None) -> Path:
    base = root / name
    (base / "execroot").mkdir(parents=True)
    if workspace is not None:
        (base / cachebytes.NAME_FILE).write_text(workspace + "\n", encoding="utf-8")
    return base


def test_a_base_whose_workspace_is_gone_is_dead_and_one_that_exists_is_live(tmp_path: Path) -> None:
    """A removed worktree leaves its base behind: its recorded workspace no longer exists."""
    here = tmp_path / "ws"
    here.mkdir()
    _base(tmp_path, "aaa", str(here))
    _base(tmp_path, "bbb", str(tmp_path / "removed-worktree"))
    rows = {Path(r.path).name: r.live for r in cachebytes.output_rows(tmp_path, _fixed, _NOW)}
    That(rows).equals({"aaa": True, "bbb": False})


def test_a_base_that_names_no_workspace_is_unknown_never_dead(tmp_path: Path) -> None:
    """No name is no verdict: only a base that names a missing workspace is called dead."""
    _base(tmp_path, "ccc", None)
    (row,) = cachebytes.output_rows(tmp_path, _fixed, _NOW)
    That(row.live).is_same(None)
    holds(not row.workspace)


def test_a_directory_without_an_execroot_is_not_a_base(tmp_path: Path) -> None:
    """The install dir bazel keeps beside the bases is not one of them."""
    (tmp_path / "install").mkdir()
    That(cachebytes.output_rows(tmp_path, _fixed, _NOW)).equals([])


def test_rows_come_largest_first(tmp_path: Path) -> None:
    """The consumer that grew is the first line a reader sees."""
    _base(tmp_path, "small", None)
    _base(tmp_path, "big", None)

    def size(path: Path) -> int:
        return _TEN if path.name == "big" else 1

    names = [Path(r.path).name for r in cachebytes.output_rows(tmp_path, size, _NOW)]
    That(names).equals(["big", "small"])


def test_the_bazelrc_option_is_read_with_the_later_file_winning(tmp_path: Path) -> None:
    """The user's file is read last, as bazel resolves it, and a missing file is skipped."""
    repo = tmp_path / "repo.rc"
    user = tmp_path / "user.rc"
    repo.write_text("startup --output_user_root=/repo/root\nbuild --x=1\n", encoding="utf-8")
    user.write_text("startup --output_user_root=/user/root\n", encoding="utf-8")
    That(cachebytes.option([repo, user], "output_user_root")).equals(Path("/user/root"))
    That(cachebytes.option([repo, tmp_path / "none.rc"], "output_user_root")).equals(
        Path("/repo/root")
    )
    That(cachebytes.option([repo], "disk_cache")).is_same(None)


def test_the_disk_walk_counts_blocks_under_the_root_only(tmp_path: Path) -> None:
    """A file counts by its blocks, a nested one is reached, a missing path is nothing."""
    inside = tmp_path / "tree" / "deep"
    inside.mkdir(parents=True)
    (inside / "f").write_bytes(b"x" * _FILE_BYTES)
    (tmp_path / "outside").write_bytes(b"y" * _CEILING * 5)
    holds(_FILE_BYTES <= cachebytes.disk_bytes(tmp_path / "tree") < _CEILING)
    That(cachebytes.disk_bytes(tmp_path / "missing")).equals(0)


def test_main_prints_a_row_per_consumer_and_the_dead_total(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Rows, then one summary whose bytes are the dead bases only."""
    monkeypatch.setenv("HOME", str(tmp_path / "nohome"))
    root = tmp_path / "bases"
    _base(root, "dead", str(tmp_path / "gone"))
    _base(root, "live", str(tmp_path))
    (tmp_path / ".bazelrc").write_text(f"startup --output_user_root={root}\n", encoding="utf-8")

    def unknown(_path: Path) -> int | None:
        return None

    That(cachebytes.main([str(tmp_path)], _fixed, unknown)).equals(0)
    lines = capsys.readouterr().out.splitlines()
    rows = [cast("dict[str, object]", json.loads(line)) for line in lines]
    That(rows[-1]["kind"]).equals("dead_output_bases")
    That(rows[-1]["bytes"]).equals(_TEN)
    That({r["live"] for r in rows[:-1]}).equals({True, False})
    That(cachebytes.main(["--x"])).equals(cachebytes.EXIT_USAGE)


def _row(*, live: bool | None = None, exclusive: int | None = None) -> cachebytes.Row:
    return cachebytes.Row("output_base", "/c/aaa", "/w", live, _TEN, _NOW, exclusive)


def test_a_sample_carries_the_walks_time_and_labels_and_says_unknown_for_no_workspace() -> None:
    """The time is the walk's, not the send's; exclusive bytes are a second series where known."""
    lines = cachebytes.metric_lines([_row(), _row(live=False, exclusive=1)]).splitlines()
    samples = [cast("dict[str, object]", json.loads(line)) for line in lines]
    That([(s["name"], s["value"]) for s in samples]).equals(
        [
            ("mikemol.cache.bytes", _TEN),
            ("mikemol.cache.bytes", _TEN),
            ("mikemol.cache.exclusive_bytes", 1),
        ]
    )
    That(samples[0]["time_ns"]).equals(_NOW_NS)
    That(samples[0]["unit"]).equals("By")
    That(samples[0]["owner"]).equals("mtools")
    That(samples[0]["fields"]).equals(
        {"kind": "output_base", "path": "/c/aaa", "workspace": "/w", "live": "unknown"}
    )
    That(cast("dict[str, str]", samples[1]["fields"])["live"]).equals("false")
    That(samples[0]["description"]).not_equals(samples[2]["description"])


def test_nothing_to_send_starts_no_emitter_and_a_refused_send_exits_three(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """An unsent sample is never reported as sent."""
    monkeypatch.setenv(targetsend.BIN_ENV, "/absent/mikemol-otlp")
    calls: list[Sequence[str]] = []

    def refuse(argv: Sequence[str], _body: str) -> int:
        calls.append(argv)
        return 1

    That(cachebytes.push([], "repo", refuse)).equals(0)
    That(calls).equals([])
    That(cachebytes.push([_row()], "repo", refuse)).equals(cachebytes.EXIT_NOT_SENT)
    That(calls).equals(
        [
            [
                "/absent/mikemol-otlp",
                "metrics",
                "--service",
                "mikemol-cachebytes",
                "--namespace",
                "repo",
            ]
        ]
    )
    Having(capsys.readouterr().err).contains("exited 1")

    def no_emitter(_env: object) -> str | None:
        return None

    monkeypatch.setattr(targetsend, "emitter", no_emitter)
    That(cachebytes.push([_row()], "repo", refuse)).equals(cachebytes.EXIT_NOT_SENT)
    That(len(calls)).equals(1)
    Having(capsys.readouterr().err).contains("no mikemol-otlp")


def test_main_sends_only_when_asked(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A run that only measures writes to no store."""
    monkeypatch.setenv("HOME", str(tmp_path / "nohome"))
    monkeypatch.setenv(targetsend.BIN_ENV, "/absent/mikemol-otlp")
    root = tmp_path / "bases"
    _base(root, "live", str(tmp_path))
    (tmp_path / ".bazelrc").write_text(f"startup --output_user_root={root}\n", encoding="utf-8")
    bodies: list[str] = []

    def take(_argv: Sequence[str], body: str) -> int:
        bodies.append(body)
        return 0

    def unknown(_path: Path) -> int | None:
        return None

    That(cachebytes.main([str(tmp_path)], _fixed, unknown, take)).equals(0)
    That(bodies).equals([])
    That(cachebytes.main(["--send", str(tmp_path)], _fixed, unknown, take)).equals(0)
    That(len(bodies)).equals(1)
    Having(bodies[0]).contains(str(root / "live"))
    Having(bodies[0]).contains("mikemol.cache.bytes")
    Having(capsys.readouterr().out).lacks("mikemol.cache.bytes")
