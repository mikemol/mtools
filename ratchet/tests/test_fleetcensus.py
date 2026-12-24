# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 Mike Mol
"""The census walks every repository under a root and lists each ratchet file it holds (W1907)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from mikemol.expect import Having, That, holds, needed

from mikemol.ratchet import cli, fleetcensus

if TYPE_CHECKING:
    from pathlib import Path

    import pytest


def _put(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _fleet(root: Path) -> None:
    _put(root / "alpha" / "baselines" / "ruff-baseline.json", '{"a.py": {"D103": 2}}')
    _put(root / "alpha" / ".claude" / "debt-ledger.json", "{}")
    _put(root / "alpha" / "notes" / "baseline.md", "prose about a baseline")
    _put(root / "beta" / "ratchet-preview.txt", "k1\nk2\n")
    _put(root / "beta" / "broken-baseline.json", "{nope")


def test_each_ratchet_file_is_listed_with_repo_path_kind_value_and_floor(tmp_path: Path) -> None:
    """Both repositories, the dot-directory ledger, the unread file; prose is not a ratchet."""
    _fleet(tmp_path)
    lines = [row.line() for row in fleetcensus.census(tmp_path, lister=lambda _repo: [])]
    That(lines).equals(
        [
            "alpha .claude/debt-ledger.json debt value=0 floor=0 guessed=1",
            "alpha baselines/ruff-baseline.json baseline value=1 floor=0 sum=2 guessed=1",
            "beta broken-baseline.json baseline value=UNREAD floor=0 guessed=1",
            "beta ratchet-preview.txt preview value=2 floor=0 guessed=1",
        ]
    )


def test_clones_worktrees_and_build_trees_are_not_counted_twice(tmp_path: Path) -> None:
    """A -bak clone, a hidden gate worktree, agent worktrees and a bazel-* tree are skipped."""
    _fleet(tmp_path)
    for skipped in ("alpha-bak2", ".alpha-gate-wt"):
        _put(tmp_path / skipped / "ruff-baseline.json", '{"x": 1}')
    _put(tmp_path / "alpha" / ".claude" / "worktrees" / "a1" / "debt.json", '{"x": 1}')
    _put(tmp_path / "alpha" / "bazel-bin" / "out-baseline.json", '{"x": 1}')
    _put(tmp_path / "alpha" / "a" / "b" / "c" / "d" / "e" / "deep-baseline.json", '{"x": 1}')
    rows = fleetcensus.census(tmp_path, lister=lambda _repo: [])
    paths = {row.ratchet for row in rows}
    That({row.repo for row in rows}).equals({"alpha", "beta"})
    holds(not any("worktrees" in p or "bazel-bin" in p or "deep-baseline" in p for p in paths))


def test_staging_and_archive_directories_hold_no_ratchets_and_are_not_repositories(
    tmp_path: Path,
) -> None:
    """W1956: scratch, tmp and a session export add nothing; the real rows are unchanged."""
    _fleet(tmp_path)
    before = [row.line() for row in fleetcensus.census(tmp_path, lister=lambda _repo: [])]
    before = needed(before)
    _put(tmp_path / "tmp" / "cone_vm" / "tests" / "repl_baseline.txt", "a\nb\n")
    _put(tmp_path / "gamma" / "scratch" / "eliza" / "baseline_5KB.json", '{"x": 1}')
    archive = tmp_path / "cotype" / "cotype_session_export_1" / "cotype_working"
    _put(archive / "c_eps_01_baseline.json", '{"x": 1}')
    _put(tmp_path / "gamma" / "debt-resolutions.json", '{"mod": "file.py", "other": "x.py"}')
    _put(tmp_path / "old_session_export_2" / "m_baseline.json", '{"x": 1}')
    That([row.line() for row in fleetcensus.census(tmp_path, lister=lambda _repo: [])]).equals(
        before
    )


def test_a_gate_censuses_its_own_repository_and_reads_no_sibling(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """W1923: `census --repo DIR` lists DIR alone, never the repositories beside it."""
    _fleet(tmp_path)
    lines = [row.line() for row in fleetcensus.census_repo(tmp_path / "beta", [])]
    That(lines).equals(
        [
            "beta broken-baseline.json baseline value=UNREAD floor=0 guessed=1",
            "beta ratchet-preview.txt preview value=2 floor=0 guessed=1",
        ]
    )
    That(cli.census_main(["--repo", str(tmp_path / "beta")], lister=lambda _repo: [])).equals(0)
    out = capsys.readouterr().out.splitlines()
    holds(not any(line.startswith("alpha ") for line in out))
    That(out[-1]).equals("# 2 ratchet file(s), 1 unread")


def test_the_command_prints_the_rows_and_the_counts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """`census ROOT` lists the rows and ends with how many files and how many were unread."""
    _fleet(tmp_path)
    That(cli.census_main([str(tmp_path)], lister=lambda _repo: [])).equals(0)
    out = capsys.readouterr().out.splitlines()
    That(out[-1]).equals("# 4 ratchet file(s), 1 unread")
    Having(out).contains("beta ratchet-preview.txt preview value=2 floor=0 guessed=1")


_CLEAN = "[tool.ruff]\nline-length = 100\n"
_EXEMPT = '[tool.ruff.lint.per-file-ignores]\n"a.py" = ["x"]\n'


def _total(root: Path) -> int:
    return sum(
        row.value or 0
        for row in fleetcensus.census(root, lister=lambda _repo: [])
        if row.kind != fleetcensus.EXPANDED
    )


def test_a_pyproject_is_listed_as_an_exemption_row_and_unreadable_is_not_zero(
    tmp_path: Path,
) -> None:
    """W2139: one `exemption` row per pyproject; a broken one reads UNREAD, a clean one 0.

    Each is followed by its expanded row, which is always there now that the listing is required.
    """
    _put(tmp_path / "alpha" / "pyproject.toml", _EXEMPT)
    _put(tmp_path / "beta" / "pyproject.toml", "[tool.ruff")
    _put(tmp_path / "gamma" / "pyproject.toml", _CLEAN)
    lines = [row.line() for row in fleetcensus.census(tmp_path, lister=lambda _repo: [])]
    That(lines).equals(
        [
            "alpha pyproject.toml exemption value=1 floor=0",
            "alpha pyproject.toml exemption-expanded value=1 floor=0",
            "beta pyproject.toml exemption value=UNREAD floor=0",
            "beta pyproject.toml exemption-expanded value=UNREAD floor=0",
            "gamma pyproject.toml exemption value=0 floor=0",
            "gamma pyproject.toml exemption-expanded value=0 floor=0",
        ]
    )


def test_an_allowlist_entry_moved_to_per_file_ignores_reads_unchanged_never_paydown(
    tmp_path: Path,
) -> None:
    """W2139: the entry leaves the counted preview and the same debt appears as an exemption."""
    _put(tmp_path / "alpha" / "ratchet-preview.txt", "k1\nk2\n")
    _put(tmp_path / "alpha" / "pyproject.toml", _CLEAN)
    before = _total(tmp_path)
    _put(tmp_path / "alpha" / "ratchet-preview.txt", "k1\n")
    _put(tmp_path / "alpha" / "pyproject.toml", _EXEMPT)
    That(_total(tmp_path)).equals(before)
    _put(tmp_path / "alpha" / "pyproject.toml", _CLEAN)
    holds(_total(tmp_path) < before)


def test_python_sources_report_one_suppression_row_and_a_broken_one_is_unread(
    tmp_path: Path,
) -> None:
    """W2140: the row sums the sources' suppression comments; none for a repo without Python."""
    _put(tmp_path / "alpha" / "a.py", "x = 1  # " + "noqa: E501\n")
    _put(tmp_path / "alpha" / "pkg" / "b.py", "y = 2\n")
    _put(tmp_path / "beta" / "notes.txt", "no python here")
    _put(tmp_path / "gamma" / "c.py", "z = (1,\n")
    lines = [
        row.line()
        for row in fleetcensus.census(tmp_path, lister=lambda _repo: [])
        if row.kind == "suppression"
    ]
    That(lines).equals(
        ["alpha *.py suppression value=1 floor=0", "gamma *.py suppression value=UNREAD floor=0"]
    )


def test_uvs_temporary_venv_directories_are_not_the_repositorys_own_sources(
    tmp_path: Path,
) -> None:
    """W2283 (nemik:W1568): a `.venv.uv-*` directory is pruned like `.venv`, so it adds no count.

    The control is a source that really is the repository's own, which still counts.
    """
    marked = "x = 1  # " + "noqa: E501\n"
    _put(tmp_path / "alpha" / "own.py", marked)
    _put(tmp_path / "alpha" / ".venv.uv-abc123" / "lib" / "dep.py", marked)
    _put(tmp_path / "alpha" / ".venv" / "lib" / "dep.py", marked)
    [row] = [
        r for r in fleetcensus.census(tmp_path, lister=lambda _repo: []) if r.kind == "suppression"
    ]
    That(row.line()).equals("alpha *.py suppression value=1 floor=0")


def test_a_source_listed_by_the_walk_and_gone_by_the_read_is_skipped_not_fatal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W2290 (nemik:W1108): a worktree removed between listing and reading crashed the census.

    The walk is made to list a path that does not exist, beside a real source that still counts.
    """
    own = tmp_path / "alpha" / "own.py"
    _put(own, "x = 1  # " + "noqa: E501\n")
    gone = tmp_path / "alpha" / "gone" / "gate_ledger.py"

    def listing(_repo: Path) -> list[Path]:
        return [gone, own]

    monkeypatch.setattr("mikemol.ratchet.fleetcensus._walk", listing)
    [row] = fleetcensus.suppression_rows(tmp_path / "alpha")
    That(row.line()).equals("alpha *.py suppression value=1 floor=0")


def test_a_pyproject_listed_by_the_walk_and_gone_by_the_read_adds_no_exemption_row(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """W2290: the same vanished-file hazard in the exemption rows, beside a readable pyproject."""
    own = tmp_path / "alpha" / "pyproject.toml"
    _put(own, "[tool.ruff]\n")
    gone = tmp_path / "alpha" / "gone" / "pyproject.toml"

    def listing(_repo: Path) -> list[Path]:
        return [gone, own]

    monkeypatch.setattr("mikemol.ratchet.fleetcensus._walk", listing)
    lines = [r.line() for r in fleetcensus.exemption_rows(tmp_path / "alpha", [])]
    That([line for line in lines if " exemption " in line]).equals(
        ["alpha pyproject.toml exemption value=0 floor=0"]
    )
