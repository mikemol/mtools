# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""Witnesses that `publishers` prints the exact form values and writes a resumable worksheet.

W1217. ⚑ THE VALUES COME FROM THE DISTS: the project name is each pyproject's own name, normalized,
and the environment is the index's. ⚑ THE CONTROLS ARE THE REFUSALS: a root with no workflow file
(a renamed workflow would otherwise fail at the first upload), an unknown index, no dist at all and
a dangling flag each exit 2 and write nothing.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING, cast

from mikemol.expect import Having, That, holds

from mikemol.pkgbuild import publishers

if TYPE_CHECKING:
    from pathlib import Path

    import pytest

Row = dict[str, str]
_USAGE = 2
_TWO = 2


def _root(tmp_path: Path, *, workflow: bool = True) -> Path:
    root = tmp_path / "root"
    for folder, name in (("alpha", "Mikemol_Alpha"), ("beta", "mikemol-beta")):
        (root / folder).mkdir(parents=True)
        (root / folder / "pyproject.toml").write_text(
            f'[project]\nname = "{name}"\n', encoding="utf-8"
        )
    if workflow:
        flow = root / ".github" / "workflows"
        flow.mkdir(parents=True)
        (flow / "publish.yml").write_text("name: publish\n", encoding="utf-8")
    return root


def _rows(capsys: pytest.CaptureFixture[str]) -> list[Row]:
    out = capsys.readouterr().out.splitlines()
    return [cast("Row", json.loads(line)) for line in out]


def test_each_dist_gets_the_five_form_values_with_a_normalized_name(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Name normalized, owner and repository fixed, the workflow file, the index's environment."""
    That(publishers.run([str(_root(tmp_path))])).equals(0)
    rows = _rows(capsys)
    That([r["PyPI Project Name"] for r in rows]).equals(["mikemol-alpha", "mikemol-beta"])
    That(rows[0]).equals(
        {
            "PyPI Project Name": "mikemol-alpha",
            "Owner": "mikemol",
            "Repository name": "mtools",
            "Workflow name": "publish.yml",
            "Environment name": "pypi",
        }
    )


def test_a_layout_file_gives_each_dist_its_own_owner_and_repository(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """W1221: two orgs in one file; the dist it names moves, the other keeps the default."""
    layout = tmp_path / "repos.toml"
    layout.write_text('[dist.alpha]\nowner = "mikemol-tools"\nrepo = "alpha"\n', encoding="utf-8")
    That(publishers.run([str(_root(tmp_path)), "--repos", str(layout)])).equals(0)
    first, second = _rows(capsys)
    That((first["Owner"], first["Repository name"])).equals(("mikemol-tools", "alpha"))
    That((second["Owner"], second["Repository name"])).equals(("mikemol", "mtools"))


def test_a_malformed_or_missing_layout_file_exits_two_and_names_the_reason(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The control: a bad layout is never read as the default, which would aim a form wrongly."""
    bad = tmp_path / "repos.toml"
    bad.write_text("[default]\nowner = 'x'\n", encoding="utf-8")
    That(publishers.run([str(_root(tmp_path)), "--repos", str(bad)])).equals(_USAGE)
    That(publishers.run([str(_root(tmp_path / "b")), "--repos", str(tmp_path / "no")])).equals(
        _USAGE
    )
    Having(capsys.readouterr().err).contains("needs a non-empty owner and repo")


def test_the_testpypi_index_changes_only_the_environment(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """The control: the same dists on `--index testpypi` differ in the environment alone."""
    That(publishers.run([str(_root(tmp_path)), "--index", "testpypi"])).equals(0)
    That({r["Environment name"] for r in _rows(capsys)}).equals({"testpypi"})


def test_the_worksheet_has_a_copy_button_per_value_and_a_remembered_box_per_row(
    tmp_path: Path,
) -> None:
    """Five copy buttons and one checkbox per dist, the index's form link, and a done count."""
    page = tmp_path / "sheet.html"
    That(publishers.run([str(_root(tmp_path)), "--html", str(page)])).equals(0)
    text = page.read_text(encoding="utf-8")
    That(text.count("data-copy=")).equals(len(publishers.FIELDS) * _TWO)
    That(text.count('data-key="pypi:mikemol-')).equals(_TWO)
    Having(text).contains("https://pypi.org/manage/account/publishing/")
    Having(text).contains('id="count"')
    Having(text).contains("localStorage")


def test_a_value_is_escaped_in_the_page(tmp_path: Path) -> None:
    """A name with markup in it cannot break out of the attribute or the cell."""
    root = _root(tmp_path)
    (root / "alpha" / "pyproject.toml").write_text('[project]\nname = "a<i>c"\n', encoding="utf-8")
    page = tmp_path / "sheet.html"
    That(publishers.run([str(root), "--html", str(page)])).equals(0)
    text = page.read_text(encoding="utf-8")
    Having(text).lacks("<i>")
    Having(text).contains("&lt;i&gt;")


def test_a_missing_workflow_an_unknown_index_no_dist_and_a_dangling_flag_exit_two(
    tmp_path: Path,
) -> None:
    """Each refusal exits 2 and writes no worksheet."""
    page = tmp_path / "sheet.html"
    bare = _root(tmp_path / "a", workflow=False)
    That(publishers.run([str(bare), "--html", str(page)])).equals(_USAGE)
    That(publishers.run([str(_root(tmp_path / "b")), "--index", "elsewhere"])).equals(_USAGE)
    empty = tmp_path / "empty"
    (empty / ".github" / "workflows").mkdir(parents=True)
    (empty / ".github" / "workflows" / "publish.yml").write_text("x: 1\n", encoding="utf-8")
    That(publishers.run([str(empty)])).equals(_USAGE)
    That(publishers.run([str(_root(tmp_path / "c")), "--html"])).equals(_USAGE)
    holds(not page.exists())
