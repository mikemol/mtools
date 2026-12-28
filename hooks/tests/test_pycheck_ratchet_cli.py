# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""`mikemol-pycheck --ratchet ROOT` is not checked when a tool crashes, and says which."""

from pathlib import Path

import pytest
from mikemol.expect import Having, That

from mikemol.hooks import pycheck_cli, pycheck_ratchet, pycheck_ratchet_run


def test_a_crashed_tool_judges_nothing_names_it_and_cannot_run(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A tool that exits neither clean nor with findings is named, and the stage is not checked."""
    (tmp_path / pycheck_ratchet.RUFF_BASELINE).write_text("{}", encoding="utf-8")
    (tmp_path / pycheck_ratchet.MYPY_BASELINE).write_text("{}", encoding="utf-8")

    def crashed(_root: Path) -> str:
        message = "ruff exited 2"
        raise pycheck_ratchet_run.ToolFailedError(message)

    tools = pycheck_ratchet.Tools(crashed, crashed, pycheck_ratchet_run.disk)
    monkeypatch.setattr(pycheck_ratchet_run, "real", lambda: tools)
    That(pycheck_cli.main(["--ratchet", str(tmp_path)])).equals(pycheck_ratchet.EXIT_NOT_CHECKED)
    Having(capsys.readouterr().err).contains("ruff exited 2; nothing judged")


def test_init_then_write_through_the_flags_make_and_keep_the_baselines(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--init` writes both files once, a second `--init` refuses, and `--write` keeps them."""
    tools = pycheck_ratchet.Tools(lambda _root: "[]", lambda _root: "", pycheck_ratchet_run.disk)
    monkeypatch.setattr(pycheck_ratchet_run, "real", lambda: tools)
    root = str(tmp_path)
    That(pycheck_cli.main(["--ratchet", root, "--init"])).equals(0)
    That((tmp_path / pycheck_ratchet.RUFF_BASELINE).read_text(encoding="utf-8")).equals("{}\n")
    That(pycheck_cli.main(["--ratchet", root, "--init"])).equals(1)
    That(pycheck_cli.main(["--ratchet", root, "--write"])).equals(0)
    That(pycheck_cli.main(["--ratchet", root])).equals(0)
